"""Optimise one day of power flows in a home with solar and a battery."""

import functools
import math
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import time

import numpy as np
from numpy.typing import NDArray

from solar_battery_sizing.linear_program import Columns, LinearProgram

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
DEFAULT_CHEAP_PERIOD = Period(time(0, 30), time(5, 30))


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

    day = _Day(
        load_kw=np.array(load_kw, dtype=np.float64),
        price_gbp_per_kwh=np.array(import_price_gbp_per_kwh, dtype=np.float64),
        solar_kw=np.array(solar.output_kw_per_kwp, dtype=np.float64) * solar.size_kwp,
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
    sizes = (battery.capacity_kwh, battery.charge_kw, battery.discharge_kw)
    if any(size is not None and size < 0 for size in sizes):
        raise ValueError("the battery's capacity and power must not be negative")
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

    load_kw: NDArray[np.float64]
    price_gbp_per_kwh: NDArray[np.float64]
    solar_kw: NDArray[np.float64]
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
    def max_ev_kw(self) -> NDArray[np.float64]:
        """The charger's power inside the charging window, and nothing outside."""
        max_kw = np.zeros(STEPS_PER_DAY)
        max_kw[list(self.ev.window.steps)] = self.ev.charge_kw
        return max_kw

    @property
    def export_pays_more_steps(self) -> tuple[int, ...]:
        """The steps where export is worth more than import.

        One meter cannot import and export at once. That only pays in these steps,
        so only they need the either/or choice.
        """
        pays_more = self.price_gbp_per_kwh < self.export.price_gbp_per_kwh
        return tuple(np.flatnonzero(pays_more).tolist())


class _DayModel:
    """The linear model of a day, kept so that later solves only change values.

    Its variables and constraints depend only on which steps need the import or
    export choice.

    Bounds, coefficients and right-hand sides that depend on the inputs are
    placeholders when built, and are all set before every solve.
    """

    def __init__(self, export_pays_more_steps: tuple[int, ...]) -> None:
        self.choice_steps = list(export_pays_more_steps)
        self.program = LinearProgram()
        self._add_power_variables()
        self._add_energy_balances()
        self._add_battery_storage()
        if export_pays_more_steps:
            self._add_import_or_export_choice()
        self.charge_unevenness = _Unevenness(self.program, self.charge_kw)
        self.ev_unevenness = _Unevenness(self.program, self.ev_charge_kw)

    def _add_power_variables(self) -> None:
        add = functools.partial(self.program.add_variables, STEPS_PER_DAY)
        self.grid_import_kw = add()
        self.solar_used_kw = add()
        self.grid_export_kw = add()
        self.charge_kw = add()
        self.discharge_kw = add()
        self.stored_kwh = add()
        self.ev_charge_kw = add()

    def _add_energy_balances(self) -> None:
        highs = self.program.highs
        self.ev_energy = [
            highs.addConstr(highs.qsum(self.ev_charge_kw) * STEP_HOURS == 0)
        ]
        self.balance = highs.addConstrs(
            self.grid_import_kw[step]
            + self.solar_used_kw[step]
            + self.discharge_kw[step]
            - self.charge_kw[step]
            - self.ev_charge_kw[step]
            == 0
            for step in range(STEPS_PER_DAY)
        )
        # Only solar is exported, though the battery may run the home while it is
        # sold.
        self.solar_split = highs.addConstrs(
            self.solar_used_kw[step] + self.grid_export_kw[step] <= 0
            for step in range(STEPS_PER_DAY)
        )

    def _add_battery_storage(self) -> None:
        # `stored_kwh` is the level at the end of each step. Step -1 is the last
        # one, so the first step follows it and the day ends at the level it
        # started with.
        self.program.highs.addConstrs(
            self.stored_kwh[step]
            - self.stored_kwh[step - 1]
            - self.charge_kw[step] * (ONE_WAY_EFFICIENCY * STEP_HOURS)
            + self.discharge_kw[step] * (STEP_HOURS / ONE_WAY_EFFICIENCY)
            == 0
            for step in range(STEPS_PER_DAY)
        )

    def _add_import_or_export_choice(self) -> None:
        highs = self.program.highs
        self.exporting = self.program.add_binaries(len(self.choice_steps))
        self.import_or_export = highs.addConstrs(
            self.grid_import_kw[step] + exporting <= 0
            for step, exporting in zip(self.choice_steps, self.exporting, strict=True)
        )
        self.export_only_if_exporting = highs.addConstrs(
            self.grid_export_kw[step] - exporting <= 0
            for step, exporting in zip(self.choice_steps, self.exporting, strict=True)
        )

    def solve(self, day: _Day) -> DayResult:
        self._set_power_limits(day)
        self._set_energy_balances(day)
        if self.choice_steps:
            self._set_import_or_export_choice(day)
        self.charge_unevenness.set_max_kw(day.max_charge_kw)
        self.ev_unevenness.set_max_kw(day.ev.charge_kw)
        self._set_costs(day)
        self.program.solve()
        return self._result(day)

    def _set_power_limits(self, day: _Day) -> None:
        set_upper = self.program.set_upper_bounds
        set_upper(self.solar_used_kw, day.solar_kw)
        set_upper(self.grid_export_kw, day.export.limit_kw)
        set_upper(self.charge_kw, day.max_charge_kw)
        set_upper(self.discharge_kw, day.max_discharge_kw)
        set_upper(self.stored_kwh, day.battery.capacity_kwh)
        set_upper(self.ev_charge_kw, day.max_ev_kw)

    def _set_energy_balances(self, day: _Day) -> None:
        set_rows = self.program.set_row_bounds
        set_rows(self.ev_energy, day.ev.energy_kwh, day.ev.energy_kwh)
        set_rows(self.balance, day.load_kw, day.load_kw)
        set_rows(self.solar_split, -math.inf, day.solar_kw)

    def _set_import_or_export_choice(self, day: _Day) -> None:
        steps = self.choice_steps
        # Each is the most that could flow, so the choice switches it fully off.
        max_import_kw = day.load_kw[steps] + day.max_charge_kw + day.max_ev_kw[steps]
        # Only solar is exported, so an unlimited export limit is no difficulty.
        max_export_kw = np.minimum(day.solar_kw[steps], day.export.limit_kw)
        self.program.set_coefficients(
            self.import_or_export, self.exporting, max_import_kw
        )
        self.program.set_row_bounds(self.import_or_export, -math.inf, max_import_kw)
        self.program.set_coefficients(
            self.export_only_if_exporting, self.exporting, -max_export_kw
        )

    def _set_costs(self, day: _Day) -> None:
        """Set what is minimised, apart from the unevenness, which never changes."""
        set_costs = self.program.set_costs
        set_costs(
            self.grid_import_kw,
            (day.price_gbp_per_kwh + IMPORT_TIE_BREAK_GBP_PER_KWH) * STEP_HOURS,
        )
        set_costs(self.grid_export_kw, -day.export.price_gbp_per_kwh * STEP_HOURS)
        set_costs(self.discharge_kw, day.battery.wear_cost_gbp_per_kwh * STEP_HOURS)

    def _result(self, day: _Day) -> DayResult:
        def values(columns: Columns) -> tuple[float, ...]:
            return tuple(self.program.values(columns).tolist())

        grid_import_kw = self.program.values(self.grid_import_kw)
        grid_export_kw = self.program.values(self.grid_export_kw)
        return DayResult(
            # Not the objective value: that also holds the wear cost and tie-break.
            import_cost_gbp=float(grid_import_kw @ day.price_gbp_per_kwh) * STEP_HOURS,
            export_income_gbp=float(grid_export_kw.sum())
            * day.export.price_gbp_per_kwh
            * STEP_HOURS,
            grid_import_kw=values(self.grid_import_kw),
            grid_export_kw=values(self.grid_export_kw),
            solar_used_kw=values(self.solar_used_kw),
            charge_kw=values(self.charge_kw),
            discharge_kw=values(self.discharge_kw),
            ev_charge_kw=values(self.ev_charge_kw),
            stored_kwh=values(self.stored_kwh),
        )


@functools.lru_cache(maxsize=8)
def _day_model(export_pays_more_steps: tuple[int, ...]) -> _DayModel:
    return _DayModel(export_pays_more_steps)


class _Unevenness:
    """A score that is lower the more evenly the same energy is spread.

    It is the sum of each step's power squared, drawn as straight pieces to keep
    the model linear, plus the peak power, which makes a level schedule exact.
    """

    def __init__(self, program: LinearProgram, power_kw: Columns) -> None:
        self.program = program
        self.max_kw: float | None = None
        square = program.add_variables(len(power_kw))
        # One tangent to the curve for each step and piece: the share of the
        # maximum power at which it touches, and the step's power.
        self.piece_share = np.tile(
            np.arange(1, SMOOTHING_PIECES + 1) / SMOOTHING_PIECES, len(power_kw)
        )
        self.power_kw = [power for power in power_kw for _ in range(SMOOTHING_PIECES)]
        squares = [column for column in square for _ in range(SMOOTHING_PIECES)]
        self.tangents = program.highs.addConstrs(
            column - power >= 0
            for column, power in zip(squares, self.power_kw, strict=True)
        )
        (peak_kw,) = program.add_variables(1)
        program.highs.addConstrs(power - peak_kw <= 0 for power in power_kw)
        program.set_costs([*square, peak_kw], SMOOTHING_WEIGHT_GBP)

    def set_max_kw(self, max_kw: float) -> None:
        # Rewriting the constraints is slow, and the charger's power rarely changes.
        if max_kw == self.max_kw:
            return
        # Unknown until every constraint has been rewritten.
        self.max_kw = None
        # Each tangent to the curve is a lower bound, and the highest one applies.
        tangent_kw = self.piece_share * max_kw
        self.program.set_coefficients(self.tangents, self.power_kw, -2 * tangent_kw)
        self.program.set_row_bounds(self.tangents, -(tangent_kw**2), math.inf)
        self.max_kw = max_kw
