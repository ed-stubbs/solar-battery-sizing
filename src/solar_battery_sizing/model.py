"""Optimise one day of power flows in a home with solar and a battery."""

import functools
import math
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import time

import linopy
import pandas as pd

from solar_battery_sizing.kept_solver import KeptSolver

STEPS_PER_DAY = 48
STEP_HOURS = 24 / STEPS_PER_DAY
ROUND_TRIP_EFFICIENCY = 0.9
# The losses are split evenly between charging and discharging.
ONE_WAY_EFFICIENCY = math.sqrt(ROUND_TRIP_EFFICIENCY)
POWER_KW_PER_KWH = 0.5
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
class Period:
    """Part of each day, from `start` up to `end`, both on the half hour.

    It runs past midnight if it ends earlier than it starts, and is empty if it
    ends when it starts.
    """

    start: time
    end: time

    def __post_init__(self) -> None:
        for moment in (self.start, self.end):
            if moment.minute % 30 or moment.second or moment.microsecond:
                raise ValueError(f"a period's times are on the half hour, not {moment}")

    @property
    def steps(self) -> tuple[int, ...]:
        """The steps in the period, in time order. Step 0 starts at midnight."""
        first, end = (
            moment.hour * 2 + moment.minute // 30 for moment in (self.start, self.end)
        )
        length = (end - first) % STEPS_PER_DAY
        return tuple((first + step) % STEPS_PER_DAY for step in range(length))


# The default cheap import period, and so when the EV charges by default.
DEFAULT_CHEAP_PERIOD = Period(time(23), time(7))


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
    """EV charging: the energy the car needs each day, the charger's power, and
    the window in which it can charge.
    """

    energy_kwh: float
    charge_kw: float = 7.0
    window: Period = DEFAULT_CHEAP_PERIOD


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

    The EV gets its full energy within its charging window.

    All profiles hold one value per half hour of the day, starting at midnight,
    and the day repeats: the battery ends at the charge level it started with.
    """
    _check_load_and_prices(load_kw, import_price_gbp_per_kwh)
    _check_battery(battery)
    if solar is None:
        solar = Solar(size_kwp=0.0, output_kw_per_kwp=[0.0] * STEPS_PER_DAY)
    _check_solar(solar)
    if export is None:
        export = Export(price_gbp_per_kwh=0.0, limit_kw=0.0)
    _check_export(export)
    if ev is None:
        ev = EvCharging(energy_kwh=0.0)
    _check_ev(ev)

    steps = pd.RangeIndex(STEPS_PER_DAY, name="step")
    day = _Day(
        load_kw=pd.Series(list(load_kw), index=steps),
        price_gbp_per_kwh=pd.Series(list(import_price_gbp_per_kwh), index=steps),
        solar_kw=pd.Series(list(solar.output_kw_per_kwp), index=steps) * solar.size_kwp,
        battery=battery,
        export=export,
        ev=ev,
    )
    with _SOLVE_LOCK:
        return _day_model(day.export_pays_more_steps).solve(day)


def _check_load_and_prices(
    load_kw: Sequence[float], import_price_gbp_per_kwh: Sequence[float]
) -> None:
    if not len(load_kw) == len(import_price_gbp_per_kwh) == STEPS_PER_DAY:
        raise ValueError(
            f"each profile needs {STEPS_PER_DAY} half-hour values, got "
            f"{len(load_kw)} loads and {len(import_price_gbp_per_kwh)} prices"
        )
    # A negative price would pay the battery to waste energy by charging and
    # discharging at once, which this linear model cannot rule out.
    if any(price < 0 for price in import_price_gbp_per_kwh):
        raise ValueError("import prices must not be negative")


def _check_battery(battery: Battery) -> None:
    # A negative wear cost would pay the battery to cycle for nothing.
    if battery.wear_cost_gbp_per_kwh < 0:
        raise ValueError("the wear cost must not be negative")


def _check_solar(solar: Solar) -> None:
    if len(solar.output_kw_per_kwp) != STEPS_PER_DAY:
        raise ValueError(
            f"the solar profile needs {STEPS_PER_DAY} half-hour values, got "
            f"{len(solar.output_kw_per_kwp)}"
        )
    if solar.size_kwp < 0 or any(
        kw_per_kwp < 0 for kw_per_kwp in solar.output_kw_per_kwp
    ):
        raise ValueError("solar size and output must not be negative")


def _check_export(export: Export) -> None:
    if export.price_gbp_per_kwh < 0 or export.limit_kw < 0:
        raise ValueError("the export price and limit must not be negative")


def _check_ev(ev: EvCharging) -> None:
    if ev.energy_kwh < 0 or ev.charge_kw < 0:
        raise ValueError("the EV energy and charger power must not be negative")
    window_kwh = ev.charge_kw * len(ev.window.steps) * STEP_HOURS
    if ev.energy_kwh > window_kwh:
        raise ValueError(
            f"the EV can take at most {window_kwh:g} kWh between "
            f"{ev.window.start:%H:%M} and {ev.window.end:%H:%M}, got {ev.energy_kwh:g}: "
            "lower the EV energy or lengthen its charging window"
        )


@dataclass(frozen=True)
class _Day:
    """The checked inputs of one solve, with what follows directly from them."""

    load_kw: pd.Series
    price_gbp_per_kwh: pd.Series
    solar_kw: pd.Series
    battery: Battery
    export: Export
    ev: EvCharging

    @property
    def max_charge_kw(self) -> float:
        return self._battery_power_kw(self.battery.charge_kw)

    @property
    def max_discharge_kw(self) -> float:
        return self._battery_power_kw(self.battery.discharge_kw)

    def _battery_power_kw(self, set_kw: float | None) -> float:
        if set_kw is None:
            return self.battery.capacity_kwh * POWER_KW_PER_KWH
        return set_kw

    @property
    def max_ev_kw(self) -> pd.Series:
        """The charger's power inside the charging window, and nothing outside."""
        max_kw = pd.Series(0.0, index=self.load_kw.index)
        max_kw.iloc[list(self.ev.window.steps)] = self.ev.charge_kw
        return max_kw

    @property
    def export_pays_more_steps(self) -> tuple[int, ...]:
        """The steps where export is worth more than import.

        One meter cannot import and export at once. That only pays in these steps,
        so only they need the either/or choice.
        """
        pays_more = self.price_gbp_per_kwh.lt(self.export.price_gbp_per_kwh)
        return tuple(self.price_gbp_per_kwh.index[pays_more.to_numpy()])


class _DayModel:
    """The linear model of a day, kept so that later solves only change values.

    Building it takes far longer than solving it. Its variables and constraints
    depend only on which steps need the import or export choice.

    Bounds, coefficients and right-hand sides that depend on the inputs are
    placeholders when built, and are all set before every solve.
    """

    def __init__(self, export_pays_more_steps: tuple[int, ...]) -> None:
        self.choice_steps = pd.Index(export_pays_more_steps, name="step")
        self.model = linopy.Model()
        self._add_power_variables()
        self._add_energy_balances()
        self._add_battery_storage()
        if export_pays_more_steps:
            self._add_import_or_export_choice()
        self.charge_unevenness = _Unevenness(self.model, self.charge_kw)
        self.ev_unevenness = _Unevenness(self.model, self.ev_charge_kw)
        self.solver = KeptSolver(self.model)
        # What the objective was last built from, and the billed parts of it.
        self.objective_inputs: tuple[tuple[float, ...], float, float] | None = None
        self.billed_gbp: tuple[linopy.LinearExpression, linopy.LinearExpression]

    def _add_power_variables(self) -> None:
        steps = pd.RangeIndex(STEPS_PER_DAY, name="step")

        def add(name: str) -> linopy.Variable:
            return self.model.add_variables(lower=0, coords=[steps], name=name)

        self.grid_import_kw = add("grid_import_kw")
        self.solar_used_kw = add("solar_used_kw")
        self.grid_export_kw = add("grid_export_kw")
        self.charge_kw = add("charge_kw")
        self.discharge_kw = add("discharge_kw")
        self.stored_kwh = add("stored_kwh")
        self.ev_charge_kw = add("ev_charge_kw")

    def _add_energy_balances(self) -> None:
        self.model.add_constraints(
            self.ev_charge_kw.sum() * STEP_HOURS == 0, name="ev_energy"
        )
        self.model.add_constraints(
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
        self.model.add_constraints(
            self.solar_used_kw + self.grid_export_kw <= 0, name="solar_split"
        )

    def _add_battery_storage(self) -> None:
        # `stored_kwh` is the level at the end of each step. Rolling it round makes
        # the first step follow the last, so the day ends at the level it started
        # with.
        self.model.add_constraints(
            self.stored_kwh
            - self.stored_kwh.roll(step=1)
            - self.charge_kw * (ONE_WAY_EFFICIENCY * STEP_HOURS)
            + self.discharge_kw * (STEP_HOURS / ONE_WAY_EFFICIENCY)
            == 0,
            name="storage",
        )

    def _add_import_or_export_choice(self) -> None:
        self.exporting = self.model.add_variables(
            binary=True, coords=[self.choice_steps], name="exporting"
        )
        self.model.add_constraints(
            self.grid_import_kw.sel(step=self.choice_steps) + self.exporting <= 0,
            name="import_or_export",
        )
        self.model.add_constraints(
            self.grid_export_kw.sel(step=self.choice_steps) - self.exporting <= 0,
            name="export_only_if_exporting",
        )

    def solve(self, day: _Day) -> DayResult:
        self._set_power_limits(day)
        self._set_energy_balances(day)
        if len(self.choice_steps) > 0:
            self._set_import_or_export_choice(day)
        self.charge_unevenness.set_max_kw(day.max_charge_kw)
        self.ev_unevenness.set_max_kw(day.ev.charge_kw)
        self._update_objective(day)
        import_cost_gbp, export_income_gbp = self.billed_gbp
        self.solver.solve()
        return self._result(import_cost_gbp, export_income_gbp)

    def _set_power_limits(self, day: _Day) -> None:
        self.solar_used_kw.update(upper=day.solar_kw)
        self.grid_export_kw.update(upper=day.export.limit_kw)
        self.charge_kw.update(upper=day.max_charge_kw)
        self.discharge_kw.update(upper=day.max_discharge_kw)
        self.stored_kwh.update(upper=day.battery.capacity_kwh)
        self.ev_charge_kw.update(upper=day.max_ev_kw)

    def _set_energy_balances(self, day: _Day) -> None:
        self.model.constraints["ev_energy"].update(rhs=day.ev.energy_kwh)
        self.model.constraints["balance"].update(rhs=day.load_kw)
        self.model.constraints["solar_split"].update(rhs=day.solar_kw)

    def _set_import_or_export_choice(self, day: _Day) -> None:
        steps = self.choice_steps
        max_import_kw = day.load_kw[steps] + day.max_charge_kw + day.max_ev_kw[steps]
        self.model.constraints["import_or_export"].update(
            self.grid_import_kw.sel(step=steps) + self.exporting * max_import_kw
            <= max_import_kw
        )
        self.model.constraints["export_only_if_exporting"].update(
            self.grid_export_kw.sel(step=steps) - self.exporting * day.export.limit_kw
            <= 0
        )

    def _update_objective(self, day: _Day) -> None:
        # Building the objective is slow, and its inputs rarely change. Anything
        # more that `_set_objective` reads from the day must be added here.
        inputs = (
            tuple(day.price_gbp_per_kwh),
            day.export.price_gbp_per_kwh,
            day.battery.wear_cost_gbp_per_kwh,
        )
        if inputs != self.objective_inputs:
            self.billed_gbp = self._set_objective(day)
            self.objective_inputs = inputs

    def _set_objective(
        self, day: _Day
    ) -> tuple[linopy.LinearExpression, linopy.LinearExpression]:
        """Set what is minimised, and return the two parts of it that are billed."""
        import_cost_gbp = (
            self.grid_import_kw * (day.price_gbp_per_kwh * STEP_HOURS)
        ).sum()
        export_income_gbp = self.grid_export_kw.sum() * (
            day.export.price_gbp_per_kwh * STEP_HOURS
        )
        wear_cost_gbp = self.discharge_kw.sum() * (
            day.battery.wear_cost_gbp_per_kwh * STEP_HOURS
        )
        tie_break_gbp = self.grid_import_kw.sum() * (
            IMPORT_TIE_BREAK_GBP_PER_KWH * STEP_HOURS
        )
        unevenness = self.charge_unevenness.score + self.ev_unevenness.score
        self.model.add_objective(
            import_cost_gbp
            - export_income_gbp
            + wear_cost_gbp
            + tie_break_gbp
            + unevenness * SMOOTHING_WEIGHT_GBP,
            overwrite=True,
        )
        return import_cost_gbp, export_income_gbp

    def _result(
        self,
        import_cost_gbp: linopy.LinearExpression,
        export_income_gbp: linopy.LinearExpression,
    ) -> DayResult:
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


@functools.lru_cache(maxsize=8)
def _day_model(export_pays_more_steps: tuple[int, ...]) -> _DayModel:
    return _DayModel(export_pays_more_steps)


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
