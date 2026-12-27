"""Optimise one day of power flows in a home with solar and a battery."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

import linopy
import pandas as pd

STEPS_PER_DAY = 48
STEP_HOURS = 24 / STEPS_PER_DAY
ROUND_TRIP_EFFICIENCY = 0.9
# The losses are split evenly between charging and discharging.
ONE_WAY_EFFICIENCY = math.sqrt(ROUND_TRIP_EFFICIENCY)
POWER_KW_PER_KWH = 0.5
# The EV can charge from 23:00 to 07:00. Step 0 starts at midnight.
EV_WINDOW_STEPS = (*range(14), 46, 47)
# Far too small to change what is worth doing. It only makes solar win over grid
# import that costs nothing.
IMPORT_TIE_BREAK_GBP_PER_KWH = 1e-6
# Likewise far too small to matter to the bill. It chooses the smoothest charging
# among schedules that cost the same.
SMOOTHING_WEIGHT_GBP = 1e-5
# How finely charging power is levelled: this many pieces up to the maximum.
SMOOTHING_PIECES = 50


@dataclass(frozen=True)
class Battery:
    """A battery. A power limit left unset is 0.5 kW per kWh of capacity.

    The wear cost is charged per kWh discharged, measured on the home side. It
    steers when the battery cycles and is not part of any bill.
    """

    capacity_kwh: float
    charge_kw: float | None = None
    discharge_kw: float | None = None
    wear_cost_gbp_per_kwh: float = 0.02


@dataclass(frozen=True)
class Solar:
    """A solar array: its size, and the output of each kWp in each half hour."""

    size_kwp: float
    output_kw_per_kwp: Sequence[float]


@dataclass(frozen=True)
class Export:
    """Grid export: a flat payment per kWh, and a limit on the power exported."""

    price_gbp_per_kwh: float
    limit_kw: float


@dataclass(frozen=True)
class EvCharging:
    """EV charging: the energy the car needs each day, and the charger's power."""

    energy_kwh: float
    charge_kw: float = 7.0


@dataclass(frozen=True)
class DayResult:
    """The best day found. Each tuple has one value per step.

    `solar_used_kw` is the solar that supplies the load or charges the battery;
    any generation above that and `grid_export_kw` goes unused. Charge and
    discharge are measured on the home side of the battery, and `stored_kwh` is
    the level at the end of each step.
    """

    import_cost_gbp: float
    export_income_gbp: float
    grid_import_kw: tuple[float, ...]
    grid_export_kw: tuple[float, ...]
    solar_used_kw: tuple[float, ...]
    charge_kw: tuple[float, ...]
    discharge_kw: tuple[float, ...]
    ev_charge_kw: tuple[float, ...]
    stored_kwh: tuple[float, ...]


def solve_day(
    load_kw: Sequence[float],
    import_price_gbp_per_kwh: Sequence[float],
    battery: Battery,
    *,
    solar: Solar | None = None,
    export: Export | None = None,
    ev: EvCharging | None = None,
) -> DayResult:
    """Meet the home load and charge the EV at the lowest cost of running the day.

    That cost is import cost, less export income, plus battery wear cost. Only
    solar can be exported, though the battery may supply the load while it is;
    with no `export`, none is.

    The EV gets its full energy between 23:00 and 07:00.

    All profiles hold one value per half hour of the day, starting at midnight,
    and the day repeats: the battery ends at the charge level it started with.
    """
    if not len(load_kw) == len(import_price_gbp_per_kwh) == STEPS_PER_DAY:
        raise ValueError(
            f"each profile needs {STEPS_PER_DAY} half-hour values, got "
            f"{len(load_kw)} loads and {len(import_price_gbp_per_kwh)} prices"
        )
    # A negative price would pay the battery to waste energy by charging and
    # discharging at once, which this linear model cannot rule out.
    if any(price < 0 for price in import_price_gbp_per_kwh):
        raise ValueError("import prices must not be negative")
    # Likewise, a negative wear cost would pay the battery to cycle for nothing.
    if battery.wear_cost_gbp_per_kwh < 0:
        raise ValueError("the wear cost must not be negative")
    if solar is None:
        solar = Solar(size_kwp=0.0, output_kw_per_kwp=[0.0] * STEPS_PER_DAY)
    if len(solar.output_kw_per_kwp) != STEPS_PER_DAY:
        raise ValueError(
            f"the solar profile needs {STEPS_PER_DAY} half-hour values, got "
            f"{len(solar.output_kw_per_kwp)}"
        )
    if solar.size_kwp < 0 or any(
        kw_per_kwp < 0 for kw_per_kwp in solar.output_kw_per_kwp
    ):
        raise ValueError("solar size and output must not be negative")
    if export is None:
        export = Export(price_gbp_per_kwh=0.0, limit_kw=0.0)
    if export.price_gbp_per_kwh < 0 or export.limit_kw < 0:
        raise ValueError("the export price and limit must not be negative")
    if ev is None:
        ev = EvCharging(energy_kwh=0.0)
    if ev.energy_kwh < 0 or ev.charge_kw < 0:
        raise ValueError("the EV energy and charger power must not be negative")
    window_kwh = ev.charge_kw * len(EV_WINDOW_STEPS) * STEP_HOURS
    if ev.energy_kwh > window_kwh:
        raise ValueError(
            f"the EV can take at most {window_kwh:g} kWh between 23:00 and 07:00, "
            f"got {ev.energy_kwh:g}"
        )
    steps = pd.RangeIndex(STEPS_PER_DAY, name="step")
    step_load_kw = pd.Series(list(load_kw), index=steps)
    step_price_gbp_per_kwh = pd.Series(list(import_price_gbp_per_kwh), index=steps)

    step_solar_kw = (
        pd.Series(list(solar.output_kw_per_kwp), index=steps) * solar.size_kwp
    )

    model = linopy.Model()
    grid_import_kw = model.add_variables(lower=0, coords=[steps], name="grid_import_kw")
    default_kw = battery.capacity_kwh * POWER_KW_PER_KWH
    max_charge_kw = default_kw if battery.charge_kw is None else battery.charge_kw
    max_discharge_kw = (
        default_kw if battery.discharge_kw is None else battery.discharge_kw
    )
    solar_used_kw = model.add_variables(
        lower=0, upper=step_solar_kw, coords=[steps], name="solar_used_kw"
    )
    grid_export_kw = model.add_variables(
        lower=0, upper=export.limit_kw, coords=[steps], name="grid_export_kw"
    )
    charge_kw = model.add_variables(
        lower=0, upper=max_charge_kw, coords=[steps], name="charge_kw"
    )
    discharge_kw = model.add_variables(
        lower=0, upper=max_discharge_kw, coords=[steps], name="discharge_kw"
    )
    stored_kwh = model.add_variables(
        lower=0, upper=battery.capacity_kwh, coords=[steps], name="stored_kwh"
    )

    step_max_ev_kw = pd.Series(0.0, index=steps)
    step_max_ev_kw.iloc[list(EV_WINDOW_STEPS)] = ev.charge_kw
    ev_charge_kw = model.add_variables(
        lower=0, upper=step_max_ev_kw, coords=[steps], name="ev_charge_kw"
    )
    model.add_constraints(
        ev_charge_kw.sum() * STEP_HOURS == ev.energy_kwh, name="ev_energy"
    )

    model.add_constraints(
        grid_import_kw + solar_used_kw + discharge_kw - charge_kw - ev_charge_kw
        == step_load_kw,
        name="balance",
    )
    # Only solar is exported, though the battery may run the home while it is sold.
    model.add_constraints(
        solar_used_kw + grid_export_kw <= step_solar_kw, name="solar_split"
    )
    # One meter cannot import and export at once. That only pays where export is
    # worth more than import, so only those steps need the either/or choice.
    export_pays_more_steps = steps[
        step_price_gbp_per_kwh.lt(export.price_gbp_per_kwh).to_numpy()
    ]
    if len(export_pays_more_steps) > 0:
        exporting = model.add_variables(
            binary=True, coords=[export_pays_more_steps], name="exporting"
        )
        max_import_kw = (
            step_load_kw[export_pays_more_steps]
            + max_charge_kw
            + step_max_ev_kw[export_pays_more_steps]
        )
        model.add_constraints(
            grid_import_kw.sel(step=export_pays_more_steps) + exporting * max_import_kw
            <= max_import_kw,
            name="import_or_export",
        )
        model.add_constraints(
            grid_export_kw.sel(step=export_pays_more_steps)
            - exporting * export.limit_kw
            <= 0,
            name="export_only_if_exporting",
        )
    # `stored_kwh` is the level at the end of each step. Rolling it round makes the
    # first step follow the last, so the day ends at the level it started with.
    model.add_constraints(
        stored_kwh
        - stored_kwh.roll(step=1)
        - charge_kw * (ONE_WAY_EFFICIENCY * STEP_HOURS)
        + discharge_kw * (STEP_HOURS / ONE_WAY_EFFICIENCY)
        == 0,
        name="storage",
    )
    import_cost_gbp = (grid_import_kw * (step_price_gbp_per_kwh * STEP_HOURS)).sum()
    wear_cost_gbp = discharge_kw.sum() * (battery.wear_cost_gbp_per_kwh * STEP_HOURS)
    tie_break_gbp = grid_import_kw.sum() * (IMPORT_TIE_BREAK_GBP_PER_KWH * STEP_HOURS)
    export_income_gbp = grid_export_kw.sum() * (export.price_gbp_per_kwh * STEP_HOURS)
    objective = import_cost_gbp - export_income_gbp + wear_cost_gbp + tie_break_gbp
    for power_kw, max_kw in (
        (charge_kw, max_charge_kw),
        (ev_charge_kw, ev.charge_kw),
    ):
        if max_kw > 0:
            objective += _unevenness(model, power_kw, max_kw) * SMOOTHING_WEIGHT_GBP
    model.add_objective(objective)

    # Via an LP file: linopy's "direct" route prints HiGHS's banner before it
    # applies `output_flag`.
    status, condition = model.solve(
        solver_name="highs",
        io_api="lp",
        progress=False,
        output_flag=False,
        # Where there is an either/or choice, solve it exactly.
        mip_rel_gap=0.0,
    )
    if status != "ok":
        raise RuntimeError(f"solver did not find an optimum: {condition}")

    return DayResult(
        # Not the objective value: that also holds the wear cost and tie-break.
        import_cost_gbp=float(import_cost_gbp.solution),
        export_income_gbp=float(export_income_gbp.solution),
        grid_import_kw=_values(grid_import_kw),
        grid_export_kw=_values(grid_export_kw),
        solar_used_kw=_values(solar_used_kw),
        charge_kw=_values(charge_kw),
        discharge_kw=_values(discharge_kw),
        ev_charge_kw=_values(ev_charge_kw),
        stored_kwh=_values(stored_kwh),
    )


def _unevenness(
    model: linopy.Model, power_kw: linopy.Variable, max_kw: float
) -> linopy.LinearExpression:
    """A score that is lower the more evenly the same energy is spread.

    It is the sum of each step's power squared, drawn as straight pieces to keep
    the model linear, plus the peak power, which makes a level schedule exact.
    """
    name = power_kw.name
    square = model.add_variables(
        lower=0, coords=[power_kw.indexes["step"]], name=f"{name}_square"
    )
    # Each tangent to the curve is a lower bound, and the highest one applies.
    tangent_kw = pd.Series(
        [max_kw * piece / SMOOTHING_PIECES for piece in range(1, SMOOTHING_PIECES + 1)],
        index=pd.RangeIndex(SMOOTHING_PIECES, name="piece"),
    ).to_xarray()
    model.add_constraints(
        square - power_kw * (2 * tangent_kw) >= -(tangent_kw**2),
        name=f"{name}_square_tangents",
    )
    peak_kw = model.add_variables(lower=0, name=f"{name}_peak")
    model.add_constraints(power_kw - peak_kw <= 0, name=f"{name}_below_peak")
    return square.sum() + peak_kw


def _values(variable: linopy.Variable) -> tuple[float, ...]:
    return tuple(variable.solution.values.tolist())
