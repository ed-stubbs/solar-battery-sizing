"""A year of power flows, made of one example day for each season."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import time

from solar_battery_sizing.model import (
    DEFAULT_CHEAP_PERIOD,
    STEPS_PER_DAY,
    Battery,
    DayResult,
    EvCharging,
    Export,
    Period,
    Solar,
    solve_day,
)
from solar_battery_sizing.profiles import Profiles, Season

DAYS_IN_SEASON = {
    Season.WINTER: 90,  # December to February
    Season.SPRING: 92,  # March to May
    Season.SUMMER: 92,  # June to August
    Season.AUTUMN: 91,  # September to November
}

# Placeholders, not researched values.
OVERNIGHT_PRICE_GBP_PER_KWH = 0.09  # the cheap period
DAY_PRICE_GBP_PER_KWH = 0.25
PEAK_PRICE_GBP_PER_KWH = 0.35  # the peak period
DEFAULT_PEAK_PERIOD = Period(time(16), time(19))


def import_prices(
    cheap_gbp_per_kwh: float,
    day_gbp_per_kwh: float,
    peak_gbp_per_kwh: float,
    *,
    cheap_period: Period = DEFAULT_CHEAP_PERIOD,
    peak_period: Period = DEFAULT_PEAK_PERIOD,
) -> tuple[float, ...]:
    """A day's import prices: one per half hour, starting at midnight.

    The day price applies outside the cheap and peak periods, which must not
    overlap.
    """
    if set(cheap_period.steps) & set(peak_period.steps):
        raise ValueError(
            "the cheap and peak periods must not overlap: change their times"
        )
    prices = [day_gbp_per_kwh] * STEPS_PER_DAY
    for step in cheap_period.steps:
        prices[step] = cheap_gbp_per_kwh
    for step in peak_period.steps:
        prices[step] = peak_gbp_per_kwh
    return tuple(prices)


DEFAULT_IMPORT_PRICE_GBP_PER_KWH = import_prices(
    OVERNIGHT_PRICE_GBP_PER_KWH, DAY_PRICE_GBP_PER_KWH, PEAK_PRICE_GBP_PER_KWH
)


@dataclass(frozen=True)
class YearResult:
    """The best day of each season. Totals weight each by the days in its season."""

    days: dict[Season, DayResult]

    @property
    def import_cost_gbp(self) -> float:
        return sum(
            day.import_cost_gbp * DAYS_IN_SEASON[season]
            for season, day in self.days.items()
        )

    @property
    def export_income_gbp(self) -> float:
        return sum(
            day.export_income_gbp * DAYS_IN_SEASON[season]
            for season, day in self.days.items()
        )


def solve_year(
    profiles: Profiles,
    battery: Battery,
    *,
    solar_size_kwp: float = 0.0,
    import_price_gbp_per_kwh: Sequence[float] = DEFAULT_IMPORT_PRICE_GBP_PER_KWH,
    export: Export | None = None,
    ev: EvCharging | None = None,
) -> YearResult:
    """Solve each season's example day on its own, as `solve_day` does.

    The tariff, export terms and EV charging are the same in every season.
    """
    return YearResult(
        days={
            season: solve_day(
                profiles.load_kw[season],
                import_price_gbp_per_kwh,
                battery,
                solar=Solar(solar_size_kwp, profiles.solar_kw_per_kwp[season]),
                export=export,
                ev=ev,
            )
            for season in Season
        }
    )
