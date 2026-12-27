"""Compare solar and battery sizes for one home, using the model."""

from collections.abc import Sequence
from dataclasses import dataclass, field

from solar_battery_sizing.model import Battery, EvCharging, Export
from solar_battery_sizing.profiles import Profiles, read_profiles
from solar_battery_sizing.year import (
    DEFAULT_IMPORT_PRICE_GBP_PER_KWH,
    YearResult,
    solve_year,
)

DEFAULT_EV = EvCharging(energy_kwh=6.0)


@dataclass(frozen=True)
class Home:
    """The home being sized, apart from its solar and battery.

    By default it has the supplied profiles, the default tariff, 6 kWh of EV
    charging a day and no export payment.
    """

    profiles: Profiles = field(default_factory=read_profiles)
    import_price_gbp_per_kwh: Sequence[float] = DEFAULT_IMPORT_PRICE_GBP_PER_KWH
    export: Export | None = None
    ev: EvCharging | None = DEFAULT_EV


@dataclass(frozen=True)
class CostRates:
    """Installed prices including VAT, paid in cash.

    A part of size zero is not bought, so it has no install cost either. These are
    placeholders, not researched values.
    """

    solar_install_gbp: float = 1500.0
    solar_gbp_per_kwp: float = 900.0
    battery_install_gbp: float = 1000.0
    battery_gbp_per_kwh: float = 400.0


@dataclass(frozen=True)
class SizeResult:
    """One solar and battery size: its cost, and what it does in year 1.

    The bill is import cost less export income. The saving is the baseline's bill
    less this size's, the baseline being the same home with no solar or battery.
    """

    capital_cost_gbp: float
    import_cost_gbp: float
    export_income_gbp: float
    annual_saving_gbp: float


def study_size(
    solar_size_kwp: float,
    battery_capacity_kwh: float,
    *,
    home: Home | None = None,
    cost_rates: CostRates | None = None,
) -> SizeResult:
    """Study one solar and battery size for a home."""
    if home is None:
        home = Home()
    if cost_rates is None:
        cost_rates = CostRates()
    baseline = _solve(home, solar_size_kwp=0.0, battery_capacity_kwh=0.0)
    year = _solve(home, solar_size_kwp, battery_capacity_kwh)
    return SizeResult(
        capital_cost_gbp=_part_cost_gbp(
            solar_size_kwp,
            cost_rates.solar_install_gbp,
            cost_rates.solar_gbp_per_kwp,
        )
        + _part_cost_gbp(
            battery_capacity_kwh,
            cost_rates.battery_install_gbp,
            cost_rates.battery_gbp_per_kwh,
        ),
        import_cost_gbp=year.import_cost_gbp,
        export_income_gbp=year.export_income_gbp,
        annual_saving_gbp=_bill_gbp(baseline) - _bill_gbp(year),
    )


def _solve(
    home: Home, solar_size_kwp: float, battery_capacity_kwh: float
) -> YearResult:
    return solve_year(
        home.profiles,
        Battery(capacity_kwh=battery_capacity_kwh),
        solar_size_kwp=solar_size_kwp,
        import_price_gbp_per_kwh=home.import_price_gbp_per_kwh,
        export=home.export,
        ev=home.ev,
    )


def _bill_gbp(year: YearResult) -> float:
    return year.import_cost_gbp - year.export_income_gbp


def _part_cost_gbp(size: float, install_gbp: float, gbp_per_unit: float) -> float:
    return install_gbp + size * gbp_per_unit if size > 0 else 0.0
