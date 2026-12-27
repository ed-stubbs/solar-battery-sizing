"""Optimise one day of power flows in a home with solar and a battery."""

import contextlib
import functools
import math
import threading
from collections.abc import Generator, Sequence
from dataclasses import dataclass
from unittest import mock

import highspy
import linopy
import pandas as pd
from linopy.solvers import Highs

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
# A kept model is changed in place, so one solve at a time.
_SOLVE_LOCK = threading.Lock()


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
    # One meter cannot import and export at once. That only pays where export is
    # worth more than import, so only those steps need the either/or choice.
    export_pays_more_steps = steps[
        step_price_gbp_per_kwh.lt(export.price_gbp_per_kwh).to_numpy()
    ]
    with _SOLVE_LOCK:
        return _day_model(tuple(export_pays_more_steps)).solve(
            step_load_kw, step_price_gbp_per_kwh, step_solar_kw, battery, export, ev
        )


class _DayModel:
    """The linear model of a day, kept so that later solves only change values.

    Building it takes far longer than solving it. Its variables and constraints
    depend only on which steps need the import or export choice.
    """

    def __init__(self, export_pays_more_steps: tuple[int, ...]) -> None:
        steps = pd.RangeIndex(STEPS_PER_DAY, name="step")
        self.export_pays_more_steps = pd.Index(export_pays_more_steps, name="step")
        self.solver: Highs | None = None
        model = self.model = linopy.Model()

        # Bounds, coefficients and right-hand sides that depend on the inputs are
        # placeholders here: `solve` sets them before every solve.
        def add_power(name: str) -> linopy.Variable:
            return model.add_variables(lower=0, coords=[steps], name=name)

        self.grid_import_kw = add_power("grid_import_kw")
        self.solar_used_kw = add_power("solar_used_kw")
        self.grid_export_kw = add_power("grid_export_kw")
        self.charge_kw = add_power("charge_kw")
        self.discharge_kw = add_power("discharge_kw")
        self.stored_kwh = add_power("stored_kwh")
        self.ev_charge_kw = add_power("ev_charge_kw")

        model.add_constraints(
            self.ev_charge_kw.sum() * STEP_HOURS == 0, name="ev_energy"
        )
        model.add_constraints(
            self.grid_import_kw
            + self.solar_used_kw
            + self.discharge_kw
            - self.charge_kw
            - self.ev_charge_kw
            == 0,
            name="balance",
        )
        # Only solar is exported, though the battery may run the home while it is
        # sold.
        model.add_constraints(
            self.solar_used_kw + self.grid_export_kw <= 0, name="solar_split"
        )
        if export_pays_more_steps:
            self.exporting = model.add_variables(
                binary=True, coords=[self.export_pays_more_steps], name="exporting"
            )
            model.add_constraints(
                self.grid_import_kw.sel(step=self.export_pays_more_steps)
                + self.exporting
                <= 0,
                name="import_or_export",
            )
            model.add_constraints(
                self.grid_export_kw.sel(step=self.export_pays_more_steps)
                - self.exporting
                <= 0,
                name="export_only_if_exporting",
            )
        # `stored_kwh` is the level at the end of each step. Rolling it round makes
        # the first step follow the last, so the day ends at the level it started
        # with.
        model.add_constraints(
            self.stored_kwh
            - self.stored_kwh.roll(step=1)
            - self.charge_kw * (ONE_WAY_EFFICIENCY * STEP_HOURS)
            + self.discharge_kw * (STEP_HOURS / ONE_WAY_EFFICIENCY)
            == 0,
            name="storage",
        )
        self.charge_unevenness = _Unevenness(model, self.charge_kw)
        self.ev_unevenness = _Unevenness(model, self.ev_charge_kw)

    def solve(
        self,
        step_load_kw: pd.Series,
        step_price_gbp_per_kwh: pd.Series,
        step_solar_kw: pd.Series,
        battery: Battery,
        export: Export,
        ev: EvCharging,
    ) -> DayResult:
        model = self.model
        default_kw = battery.capacity_kwh * POWER_KW_PER_KWH
        max_charge_kw = default_kw if battery.charge_kw is None else battery.charge_kw
        max_discharge_kw = (
            default_kw if battery.discharge_kw is None else battery.discharge_kw
        )
        step_max_ev_kw = pd.Series(0.0, index=step_load_kw.index)
        step_max_ev_kw.iloc[list(EV_WINDOW_STEPS)] = ev.charge_kw

        self.solar_used_kw.update(upper=step_solar_kw)
        self.grid_export_kw.update(upper=export.limit_kw)
        self.charge_kw.update(upper=max_charge_kw)
        self.discharge_kw.update(upper=max_discharge_kw)
        self.stored_kwh.update(upper=battery.capacity_kwh)
        self.ev_charge_kw.update(upper=step_max_ev_kw)
        model.constraints["ev_energy"].update(rhs=ev.energy_kwh)
        model.constraints["balance"].update(rhs=step_load_kw)
        model.constraints["solar_split"].update(rhs=step_solar_kw)
        choice_steps = self.export_pays_more_steps
        if len(choice_steps) > 0:
            max_import_kw = (
                step_load_kw[choice_steps]
                + max_charge_kw
                + step_max_ev_kw[choice_steps]
            )
            model.constraints["import_or_export"].update(
                self.grid_import_kw.sel(step=choice_steps)
                + self.exporting * max_import_kw
                <= max_import_kw
            )
            model.constraints["export_only_if_exporting"].update(
                self.grid_export_kw.sel(step=choice_steps)
                - self.exporting * export.limit_kw
                <= 0
            )
        self.charge_unevenness.set_max_kw(max_charge_kw)
        self.ev_unevenness.set_max_kw(ev.charge_kw)

        import_cost_gbp = (
            self.grid_import_kw * (step_price_gbp_per_kwh * STEP_HOURS)
        ).sum()
        wear_cost_gbp = self.discharge_kw.sum() * (
            battery.wear_cost_gbp_per_kwh * STEP_HOURS
        )
        tie_break_gbp = self.grid_import_kw.sum() * (
            IMPORT_TIE_BREAK_GBP_PER_KWH * STEP_HOURS
        )
        export_income_gbp = self.grid_export_kw.sum() * (
            export.price_gbp_per_kwh * STEP_HOURS
        )
        unevenness = self.charge_unevenness.score + self.ev_unevenness.score
        model.add_objective(
            import_cost_gbp
            - export_income_gbp
            + wear_cost_gbp
            + tie_break_gbp
            + unevenness * SMOOTHING_WEIGHT_GBP,
            overwrite=True,
        )
        self._run_solver()

        return DayResult(
            # Not the objective value: that also holds the wear cost and tie-break.
            import_cost_gbp=float(import_cost_gbp.solution),
            export_income_gbp=float(export_income_gbp.solution),
            grid_import_kw=_values(self.grid_import_kw),
            grid_export_kw=_values(self.grid_export_kw),
            solar_used_kw=_values(self.solar_used_kw),
            charge_kw=_values(self.charge_kw),
            discharge_kw=_values(self.discharge_kw),
            ev_charge_kw=_values(self.ev_charge_kw),
            stored_kwh=_values(self.stored_kwh),
        )

    def _run_solver(self) -> None:
        """Hand the solver what has changed since the last solve, and run it."""
        with _quiet_highs():
            if self.solver is None:
                self.solver = Highs.from_model(
                    self.model,
                    io_api="direct",
                    track_updates=True,
                    # Where there is an either/or choice, solve it exactly.
                    options={"output_flag": False, "mip_rel_gap": 0.0},
                )
            else:
                self.solver.update(self.model)
        # Start afresh, so that which of several equally cheap schedules comes
        # back does not depend on what was solved before.
        self.solver.solver_model.clearSolver()
        result = self.solver.solve(assign=True)
        if not result.status.is_ok:
            raise RuntimeError(
                "solver did not find an optimum: "
                f"{result.status.termination_condition.value}"
            )


@functools.lru_cache(maxsize=8)
def _day_model(export_pays_more_steps: tuple[int, ...]) -> _DayModel:
    return _DayModel(export_pays_more_steps)


class _SilentHighs(highspy.Highs):
    def __init__(self) -> None:
        super().__init__()
        self.setOptionValue("output_flag", False)


@contextlib.contextmanager
def _quiet_highs() -> Generator[None]:
    """Stop HiGHS printing its banner while linopy builds it.

    linopy applies its options only after adding the variables, which is when
    HiGHS prints.
    """
    with mock.patch.object(highspy, "Highs", _SilentHighs):
        yield


class _Unevenness:
    """A score that is lower the more evenly the same energy is spread.

    It is the sum of each step's power squared, drawn as straight pieces to keep
    the model linear, plus the peak power, which makes a level schedule exact.
    """

    def __init__(self, model: linopy.Model, power_kw: linopy.Variable) -> None:
        name = power_kw.name
        self.power_kw = power_kw
        self.max_kw: float | None = None
        self.square = model.add_variables(
            lower=0, coords=[power_kw.indexes["step"]], name=f"{name}_square"
        )
        pieces = pd.RangeIndex(SMOOTHING_PIECES, name="piece")
        self.piece_share = pd.Series(
            [(piece + 1) / SMOOTHING_PIECES for piece in pieces], index=pieces
        ).to_xarray()
        self.tangents = model.add_constraints(
            self.square - power_kw * (2 * self.piece_share) >= 0,
            name=f"{name}_square_tangents",
        )
        peak_kw = model.add_variables(lower=0, name=f"{name}_peak")
        model.add_constraints(power_kw - peak_kw <= 0, name=f"{name}_below_peak")
        self.score = self.square.sum() + peak_kw

    def set_max_kw(self, max_kw: float) -> None:
        # Rewriting the constraints is slow, and the charger's power rarely changes.
        if max_kw == self.max_kw:
            return
        self.max_kw = max_kw
        # Each tangent to the curve is a lower bound, and the highest one applies.
        tangent_kw = self.piece_share * max_kw
        self.tangents.update(
            self.square - self.power_kw * (2 * tangent_kw) >= -(tangent_kw**2)
        )


def _values(variable: linopy.Variable) -> tuple[float, ...]:
    return tuple(variable.solution.values.tolist())
