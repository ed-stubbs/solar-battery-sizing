"""Compare solar and battery sizes for one home, using the model."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from solar_battery_sizing.model import Battery, EvCharging, Export
from solar_battery_sizing.profiles import Profiles, read_profiles
from solar_battery_sizing.year import (
    DEFAULT_IMPORT_PRICE_GBP_PER_KWH,
    YearResult,
    solve_year,
)

DEFAULT_EV = EvCharging(energy_kwh=10.4)
DEFAULT_SOLAR_SIZES_KWP = tuple(range(11))
DEFAULT_BATTERY_CAPACITIES_KWH = tuple(range(31))


@dataclass(frozen=True)
class Home:
    """The home being sized, apart from its solar and battery.

    By default it has the supplied profiles, the default tariff, 10.4 kWh of EV
    charging a day and no export payment.
    """

    profiles: Profiles = field(default_factory=read_profiles)
    import_price_gbp_per_kwh: Sequence[float] = DEFAULT_IMPORT_PRICE_GBP_PER_KWH
    export: Export | None = None
    ev: EvCharging | None = DEFAULT_EV


@dataclass(frozen=True, order=True, kw_only=True)
class Size:
    """The solar and battery fitted to the home. Zero means none of that part."""

    solar_size_kwp: float
    battery_capacity_kwh: float


@dataclass(frozen=True)
class CostRates:
    """Installed prices including VAT, paid in cash.

    A part of size zero is not bought, so it has no install cost either. These are
    placeholders, not researched values.
    """

    solar_install_gbp: float = 1000.0
    solar_gbp_per_kwp: float = 500.0
    battery_install_gbp: float = 1500.0
    battery_gbp_per_kwh: float = 400.0

    def __post_init__(self) -> None:
        for name, value_gbp in (
            ("solar install price", self.solar_install_gbp),
            ("solar rate", self.solar_gbp_per_kwp),
            ("battery install price", self.battery_install_gbp),
            ("battery rate", self.battery_gbp_per_kwh),
        ):
            if value_gbp < 0:
                raise ValueError(f"the {name} must not be negative")


MAX_HORIZON_YEARS = 15
# A year 1 saving below this counts as none: it is solver noise.
_MIN_SAVING_GBP = 0.005


@dataclass(frozen=True)
class Projection:
    """How the year 1 saving is projected over the years that follow.

    Year 1 is at the solved prices. From year 2, import and export prices rise
    and savings fall with equipment degradation, each compounding yearly. Rates
    are fractions: 0.02 is 2% a year. NPV discounts each year's saving from the end
    of that year.
    """

    horizon_years: int = MAX_HORIZON_YEARS
    price_rise_per_year: float = 0.02
    savings_degradation_per_year: float = 0.01
    discount_rate_per_year: float = 0.04

    def __post_init__(self) -> None:
        if not 1 <= self.horizon_years <= MAX_HORIZON_YEARS:
            raise ValueError(
                f"horizon must be 1 to {MAX_HORIZON_YEARS} years, "
                f"not {self.horizon_years}"
            )
        # At -100% nothing is left of a price, and a discount divides by zero.
        if self.price_rise_per_year <= -1:
            raise ValueError("the price rise must be above -100% a year")
        if not 0 <= self.savings_degradation_per_year <= 1:
            raise ValueError("savings degradation must be 0% to 100% a year")
        if self.discount_rate_per_year <= -1:
            raise ValueError("the discount rate must be above -100% a year")


@dataclass(frozen=True)
class SizeResult:
    """One solar and battery size: its cost, year 1, and the years after.

    The bill is import cost less export income. The saving is the baseline's bill
    less this size's, the baseline being the same home with no solar or battery.
    The baseline's figures are for year 1 too. The yearly savings are one for each
    year of the horizon, year 1 first.
    Net savings is the savings over the horizon less the capital cost. Payback is
    undiscounted, and is None if the size does not pay back within the horizon.
    IRR is the yearly discount rate, as a fraction, at which the NPV is zero, and
    is None if the capital cost is zero or year 1 saves nothing.
    `year` holds the power flows solved for each season's day, at year 1 prices.
    """

    capital_cost_gbp: float
    import_cost_gbp: float
    export_income_gbp: float
    baseline_import_cost_gbp: float
    baseline_export_income_gbp: float
    annual_saving_gbp: float
    yearly_savings_gbp: tuple[float, ...]
    net_savings_gbp: float
    payback_years: float | None
    npv_gbp: float
    irr_per_year: float | None
    year: YearResult

    @property
    def bill_gbp(self) -> float:
        return _bill_gbp(self.import_cost_gbp, self.export_income_gbp)

    @property
    def baseline_bill_gbp(self) -> float:
        return _bill_gbp(self.baseline_import_cost_gbp, self.baseline_export_income_gbp)


def study_size(
    size: Size,
    *,
    home: Home | None = None,
    cost_rates: CostRates | None = None,
    projection: Projection | None = None,
) -> SizeResult:
    """Study one solar and battery size for a home."""
    grid = study_grid(
        solar_sizes_kwp=[size.solar_size_kwp],
        battery_capacities_kwh=[size.battery_capacity_kwh],
        home=home,
        cost_rates=cost_rates,
        projection=projection,
    )
    return grid[size]


def study_grid(
    *,
    solar_sizes_kwp: Sequence[float] = DEFAULT_SOLAR_SIZES_KWP,
    battery_capacities_kwh: Sequence[float] = DEFAULT_BATTERY_CAPACITIES_KWH,
    home: Home | None = None,
    cost_rates: CostRates | None = None,
    projection: Projection | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> dict[Size, SizeResult]:
    """Study every pairing of the solar and battery sizes for a home.

    The results are keyed by size. The default grid takes about 45 s on an
    Apple M2. `on_progress` is called after each size, with the number of sizes
    studied so far and the number in all.
    """
    if home is None:
        home = Home()
    if cost_rates is None:
        cost_rates = CostRates()
    if projection is None:
        projection = Projection()
    baseline = _solve(home, Size(solar_size_kwp=0.0, battery_capacity_kwh=0.0))
    # Battery outermost: the kept model is slow to change the battery's power.
    sizes = [
        Size(solar_size_kwp=solar_size_kwp, battery_capacity_kwh=battery_capacity_kwh)
        for battery_capacity_kwh in battery_capacities_kwh
        for solar_size_kwp in solar_sizes_kwp
    ]
    grid: dict[Size, SizeResult] = {}
    for studied, size in enumerate(sizes, start=1):
        grid[size] = _size_result(
            size,
            year=_solve(home, size),
            baseline=baseline,
            cost_rates=cost_rates,
            projection=projection,
        )
        if on_progress is not None:
            on_progress(studied, len(sizes))
    return grid


def _size_result(
    size: Size,
    *,
    year: YearResult,
    baseline: YearResult,
    cost_rates: CostRates,
    projection: Projection,
) -> SizeResult:
    capital_cost_gbp = _part_cost_gbp(
        size.solar_size_kwp,
        cost_rates.solar_install_gbp,
        cost_rates.solar_gbp_per_kwp,
    ) + _part_cost_gbp(
        size.battery_capacity_kwh,
        cost_rates.battery_install_gbp,
        cost_rates.battery_gbp_per_kwh,
    )
    annual_saving_gbp = _bill_gbp(
        baseline.import_cost_gbp, baseline.export_income_gbp
    ) - _bill_gbp(year.import_cost_gbp, year.export_income_gbp)
    yearly_savings_gbp = _yearly_savings_gbp(annual_saving_gbp, projection)
    return SizeResult(
        capital_cost_gbp=capital_cost_gbp,
        import_cost_gbp=year.import_cost_gbp,
        export_income_gbp=year.export_income_gbp,
        baseline_import_cost_gbp=baseline.import_cost_gbp,
        baseline_export_income_gbp=baseline.export_income_gbp,
        annual_saving_gbp=annual_saving_gbp,
        yearly_savings_gbp=tuple(yearly_savings_gbp),
        net_savings_gbp=sum(yearly_savings_gbp) - capital_cost_gbp,
        payback_years=_payback_years(capital_cost_gbp, yearly_savings_gbp),
        npv_gbp=_present_value_gbp(
            yearly_savings_gbp, projection.discount_rate_per_year
        )
        - capital_cost_gbp,
        irr_per_year=_irr_per_year(capital_cost_gbp, yearly_savings_gbp),
        year=year,
    )


def _solve(home: Home, size: Size) -> YearResult:
    return solve_year(
        home.profiles,
        Battery(capacity_kwh=size.battery_capacity_kwh),
        solar_size_kwp=size.solar_size_kwp,
        import_price_gbp_per_kwh=home.import_price_gbp_per_kwh,
        export=home.export,
        ev=home.ev,
    )


def _bill_gbp(import_cost_gbp: float, export_income_gbp: float) -> float:
    return import_cost_gbp - export_income_gbp


def _part_cost_gbp(size: float, install_gbp: float, gbp_per_unit: float) -> float:
    return install_gbp + size * gbp_per_unit if size > 0 else 0.0


def _yearly_savings_gbp(
    year_1_saving_gbp: float, projection: Projection
) -> list[float]:
    growth = (1 + projection.price_rise_per_year) * (
        1 - projection.savings_degradation_per_year
    )
    return [
        year_1_saving_gbp * growth**year for year in range(projection.horizon_years)
    ]


def _payback_years(
    capital_cost_gbp: float, yearly_savings_gbp: Sequence[float]
) -> float | None:
    """Years until the savings cover the capital cost, each year's saving being
    spread evenly over it.
    """
    if capital_cost_gbp <= 0:
        return 0.0
    unpaid_gbp = capital_cost_gbp
    for full_years, saving_gbp in enumerate(yearly_savings_gbp):
        if unpaid_gbp <= saving_gbp:
            return full_years + unpaid_gbp / saving_gbp
        unpaid_gbp -= saving_gbp
    return None


def _present_value_gbp(
    yearly_savings_gbp: Sequence[float], discount_rate_per_year: float
) -> float:
    """What the savings are worth at the start, each arriving at its year's end."""
    return sum(
        saving_gbp / (1 + discount_rate_per_year) ** year
        for year, saving_gbp in enumerate(yearly_savings_gbp, start=1)
    )


def _irr_per_year(
    capital_cost_gbp: float, yearly_savings_gbp: Sequence[float]
) -> float | None:
    """The discount rate at which the savings are worth the capital cost, or
    None if there is no such rate to speak of.

    Found by bisecting on the discount factor, 1 / (1 + rate): the savings are
    worth more the larger it is, from nothing at zero without limit.
    """
    if capital_cost_gbp <= 0 or yearly_savings_gbp[0] < _MIN_SAVING_GBP:
        return None
    low_factor, high_factor = 0.0, 1.0
    while (
        _present_value_gbp(yearly_savings_gbp, 1 / high_factor - 1) < capital_cost_gbp
    ):
        high_factor *= 2
    # Halve until there is no float left between the two.
    while low_factor < (middle_factor := (low_factor + high_factor) / 2) < high_factor:
        if (
            _present_value_gbp(yearly_savings_gbp, 1 / middle_factor - 1)
            < capital_cost_gbp
        ):
            low_factor = middle_factor
        else:
            high_factor = middle_factor
    return 1 / high_factor - 1
