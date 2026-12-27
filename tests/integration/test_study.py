from collections.abc import Sequence
from dataclasses import asdict, replace

import pytest
from linopy.solvers import Highs

from solar_battery_sizing import (
    Battery,
    CostRates,
    EvCharging,
    Export,
    Home,
    Profiles,
    Projection,
    Season,
    Size,
    read_profiles,
    solve_year,
    study_grid,
    study_size,
)


@pytest.mark.parametrize(
    ("solar_size_kwp", "battery_capacity_kwh", "capital_cost_gbp"),
    [
        (0.0, 0.0, 0.0),
        (4.0, 0.0, 1500 + 4 * 900),
        (0.0, 5.0, 1000 + 5 * 400),
        (4.0, 5.0, 1500 + 4 * 900 + 1000 + 5 * 400),
    ],
)
def test_capital_cost_is_an_install_cost_plus_a_rate_for_each_part_bought(
    solar_size_kwp: float, battery_capacity_kwh: float, capital_cost_gbp: float
) -> None:
    result = study_size(
        Size(solar_size_kwp=solar_size_kwp, battery_capacity_kwh=battery_capacity_kwh)
    )

    assert result.capital_cost_gbp == pytest.approx(capital_cost_gbp)


def test_cost_rates_can_be_changed() -> None:
    cost_rates = CostRates(
        solar_install_gbp=100.0,
        solar_gbp_per_kwp=10.0,
        battery_install_gbp=200.0,
        battery_gbp_per_kwh=20.0,
    )

    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=3.0), cost_rates=cost_rates
    )

    assert result.capital_cost_gbp == pytest.approx(100 + 20 + 200 + 60)


@pytest.mark.parametrize(
    "name",
    [
        "solar_install_gbp",
        "solar_gbp_per_kwp",
        "battery_install_gbp",
        "battery_gbp_per_kwh",
    ],
)
def test_a_negative_cost_is_rejected(name: str) -> None:
    with pytest.raises(ValueError, match="must not be negative"):
        replace(CostRates(), **{name: -1.0})


@pytest.mark.parametrize(
    ("name", "rate_per_year"),
    [
        ("price_rise_per_year", -1.0),
        ("savings_degradation_per_year", -0.01),
        ("savings_degradation_per_year", 1.01),
        ("discount_rate_per_year", -1.0),
    ],
)
def test_a_rate_that_cannot_be_projected_is_rejected(
    name: str, rate_per_year: float
) -> None:
    with pytest.raises(ValueError, match="a year"):
        replace(Projection(), **{name: rate_per_year})


STEPS = 48
# 9p for six hours from midnight, then 30p.
TWO_RATE_GBP_PER_KWH = (*[0.09] * 12, *[0.30] * 36)


def same_day_all_year(day: Sequence[float]) -> dict[Season, tuple[float, ...]]:
    return dict.fromkeys(Season, tuple(day))


def home_with(
    load_kw: Sequence[float],
    solar_kw_per_kwp: Sequence[float],
    *,
    export: Export | None = None,
    ev: EvCharging | None = None,
) -> Home:
    return Home(
        profiles=Profiles(
            load_kw=same_day_all_year(load_kw),
            solar_kw_per_kwp=same_day_all_year(solar_kw_per_kwp),
        ),
        import_price_gbp_per_kwh=TWO_RATE_GBP_PER_KWH,
        export=export,
        ev=ev,
    )


def test_the_bill_leaves_out_the_battery_wear_cost() -> None:
    # 4.5 kWh a day, all used at 30p. A 20 kWh battery buys 5 kWh at 9p for it,
    # given the 90% round trip. Its wear cost is real to the optimiser only.
    home = home_with([0.0] * 12 + [0.25] * 36, [0.0] * STEPS)

    result = study_size(Size(solar_size_kwp=0.0, battery_capacity_kwh=20.0), home=home)

    assert result.import_cost_gbp == pytest.approx(365 * 5 * 0.09)
    assert result.export_income_gbp == pytest.approx(0.0)
    assert result.annual_saving_gbp == pytest.approx(365 * (4.5 * 0.30 - 5 * 0.09))


def test_export_income_comes_off_the_bill() -> None:
    # 2 kWp at 0.1 kW per kWp all day with nothing using it: 4.8 kWh exported.
    home = home_with(
        [0.0] * STEPS,
        [0.1] * STEPS,
        export=Export(price_gbp_per_kwh=0.15, limit_kw=5.0),
    )

    result = study_size(Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0), home=home)

    assert result.import_cost_gbp == pytest.approx(0.0, abs=1e-6)
    assert result.export_income_gbp == pytest.approx(365 * 4.8 * 0.15)
    assert result.annual_saving_gbp == pytest.approx(365 * 4.8 * 0.15)


def test_the_baseline_charges_the_ev_overnight_at_the_cheapest_price() -> None:
    # 6 kWh into the car at 9p with or without solar. The solar covers 1 kW of
    # load for one half hour at 30p, which is all that is saved.
    midday = [1.0 if step == 24 else 0.0 for step in range(STEPS)]
    home = home_with(midday, midday, ev=EvCharging(energy_kwh=6.0))

    result = study_size(Size(solar_size_kwp=1.0, battery_capacity_kwh=0.0), home=home)

    assert result.import_cost_gbp == pytest.approx(365 * 6 * 0.09)
    assert result.annual_saving_gbp == pytest.approx(365 * 0.5 * 0.30)


def test_the_default_home_is_the_spec_one() -> None:
    profiles = read_profiles()
    year = solve_year(profiles, Battery(0.0), ev=EvCharging(energy_kwh=6.0))

    bought_nothing = study_size(Size(solar_size_kwp=0.0, battery_capacity_kwh=0.0))
    with_solar = study_size(Size(solar_size_kwp=10.0, battery_capacity_kwh=0.0))

    assert bought_nothing.import_cost_gbp == pytest.approx(year.import_cost_gbp)
    assert bought_nothing.annual_saving_gbp == pytest.approx(0.0, abs=1e-6)
    # Ten kWp has surplus to sell, and is paid nothing for it.
    assert with_solar.export_income_gbp == 0.0


# 2 kWp exporting 4.8 kWh a day at 15p, with nothing else going on.
SELLING_HOME = home_with(
    [0.0] * STEPS,
    [0.1] * STEPS,
    export=Export(price_gbp_per_kwh=0.15, limit_kw=5.0),
)
SELLING_SAVING_GBP = 365 * 4.8 * 0.15


def costing(capital_cost_gbp: float) -> CostRates:
    return CostRates(solar_install_gbp=capital_cost_gbp, solar_gbp_per_kwp=0.0)


def test_each_years_saving_rises_with_prices_and_falls_with_degradation() -> None:
    projection = Projection(
        horizon_years=3,
        price_rise_per_year=0.10,
        savings_degradation_per_year=0.05,
    )

    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        cost_rates=costing(500),
        projection=projection,
    )

    growth = 1.10 * 0.95
    savings_gbp = SELLING_SAVING_GBP * (1 + growth + growth**2)
    assert result.net_savings_gbp == pytest.approx(savings_gbp - 500)


def test_the_horizon_defaults_to_15_years_of_2_percent_rises_and_1_percent_fall() -> (
    None
):
    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        cost_rates=costing(500),
    )

    savings_gbp = SELLING_SAVING_GBP * sum((1.02 * 0.99) ** n for n in range(15))
    assert result.net_savings_gbp == pytest.approx(savings_gbp - 500)


@pytest.mark.parametrize("horizon_years", [0, 16])
def test_a_horizon_outside_1_to_15_years_is_rejected(horizon_years: int) -> None:
    with pytest.raises(ValueError, match="horizon"):
        Projection(horizon_years=horizon_years)


@pytest.mark.parametrize(
    ("capital_cost_gbp", "payback_years"),
    [
        # Year 1 saves 262.80 and year 2 saves 262.80 * 1.10 = 289.08.
        (131.40, 0.5),
        (262.80 + 289.08 / 4, 1.25),
    ],
)
def test_payback_is_undiscounted_and_counts_part_years(
    capital_cost_gbp: float, payback_years: float
) -> None:
    projection = Projection(price_rise_per_year=0.10, savings_degradation_per_year=0.0)

    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        cost_rates=costing(capital_cost_gbp),
        projection=projection,
    )

    assert result.payback_years == pytest.approx(payback_years)


def test_a_size_that_does_not_pay_back_within_the_horizon_has_no_payback() -> None:
    # Two years save at most about 530.
    projection = Projection(horizon_years=2)

    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        cost_rates=costing(600),
        projection=projection,
    )

    assert result.payback_years is None


@pytest.mark.parametrize("discount_rate_per_year", [None, 0.10])
def test_npv_discounts_each_years_saving_from_the_end_of_that_year(
    discount_rate_per_year: float | None,
) -> None:
    projection = Projection(
        horizon_years=2,
        price_rise_per_year=0.0,
        savings_degradation_per_year=0.0,
    )
    if discount_rate_per_year is not None:
        projection = replace(projection, discount_rate_per_year=discount_rate_per_year)

    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        cost_rates=costing(500),
        projection=projection,
    )

    rate = 0.04 if discount_rate_per_year is None else discount_rate_per_year
    savings_gbp = SELLING_SAVING_GBP / (1 + rate) + SELLING_SAVING_GBP / (1 + rate) ** 2
    assert result.npv_gbp == pytest.approx(savings_gbp - 500)


def test_a_size_that_costs_nothing_has_paid_back_from_the_start() -> None:
    result = study_size(
        Size(solar_size_kwp=0.0, battery_capacity_kwh=0.0), home=SELLING_HOME
    )

    assert result.payback_years == pytest.approx(0.0)


def test_irr_is_the_discount_rate_at_which_npv_is_zero() -> None:
    cost_rates = costing(2000)
    irr_per_year = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        cost_rates=cost_rates,
    ).irr_per_year
    assert irr_per_year is not None

    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        cost_rates=cost_rates,
        projection=Projection(discount_rate_per_year=irr_per_year),
    )

    assert result.npv_gbp == pytest.approx(0.0, abs=1e-6)


def test_a_size_that_loses_money_but_saves_something_has_a_negative_irr() -> None:
    # One year's saving of 262.80 against 500 spent.
    projection = Projection(horizon_years=1)

    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        cost_rates=costing(500),
        projection=projection,
    )

    assert result.net_savings_gbp < 0
    assert result.irr_per_year == pytest.approx(SELLING_SAVING_GBP / 500 - 1)


def test_a_size_that_costs_nothing_has_no_irr() -> None:
    result = study_size(
        Size(solar_size_kwp=0.0, battery_capacity_kwh=0.0), home=SELLING_HOME
    )

    assert result.irr_per_year is None


def test_a_size_that_saves_nothing_has_no_irr() -> None:
    # Surplus solar with no load to cover and no export payment.
    home = home_with([0.0] * STEPS, [0.1] * STEPS)

    result = study_size(Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0), home=home)

    assert result.capital_cost_gbp > 0
    assert result.annual_saving_gbp == pytest.approx(0.0, abs=1e-6)
    assert result.irr_per_year is None


def test_every_size_in_a_grid_matches_that_size_studied_on_its_own() -> None:
    cost_rates = costing(500)
    projection = Projection(horizon_years=3)

    grid = study_grid(
        solar_sizes_kwp=[0.0, 4.0],
        battery_capacities_kwh=[0.0, 5.0],
        cost_rates=cost_rates,
        projection=projection,
    )

    assert set(grid) == {
        Size(solar_size_kwp=solar, battery_capacity_kwh=battery)
        for solar in (0.0, 4.0)
        for battery in (0.0, 5.0)
    }
    for size, result in grid.items():
        alone = study_size(size, cost_rates=cost_rates, projection=projection)
        figures, alone_figures = asdict(result), asdict(alone)
        # `approx` does not look inside a dict's sequences.
        days, alone_days = (
            figures.pop("year")["days"],
            alone_figures.pop("year")["days"],
        )
        for season in Season:
            for name, value in days[season].items():
                assert value == pytest.approx(alone_days[season][name], abs=1e-6)
        assert figures.pop("yearly_savings_gbp") == pytest.approx(
            alone_figures.pop("yearly_savings_gbp"), abs=1e-6
        )
        assert figures == pytest.approx(alone_figures, abs=1e-6)


def test_the_baseline_is_solved_once_for_the_whole_grid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Count the solver's runs: each year solved is one day for each season.
    solve = Highs.solve
    days_solved: list[Highs] = []

    def counting_solve(highs: Highs, assign: bool) -> object:
        days_solved.append(highs)
        return solve(highs, assign=assign)

    monkeypatch.setattr(Highs, "solve", counting_solve)

    study_grid(
        solar_sizes_kwp=[1.0, 2.0],
        battery_capacities_kwh=[1.0, 2.0],
        home=SELLING_HOME,
    )

    assert len(days_solved) == len(Season) * (4 + 1)


def test_solar_runs_from_0_to_10_kwp_in_steps_of_1_by_default() -> None:
    grid = study_grid(battery_capacities_kwh=[0.0], home=SELLING_HOME)

    assert sorted(grid) == [
        Size(solar_size_kwp=solar, battery_capacity_kwh=0.0) for solar in range(11)
    ]


def test_battery_runs_from_0_to_20_kwh_in_steps_of_1_by_default() -> None:
    grid = study_grid(solar_sizes_kwp=[0.0], home=SELLING_HOME)

    assert sorted(grid) == [
        Size(solar_size_kwp=0.0, battery_capacity_kwh=battery) for battery in range(21)
    ]


def test_the_baselines_year_1_figures_come_with_each_size() -> None:
    # The baseline has nothing to sell and buys 4.5 kWh a day at 30p.
    home = home_with(
        [0.0] * 12 + [0.25] * 36,
        [0.1] * STEPS,
        export=Export(price_gbp_per_kwh=0.15, limit_kw=5.0),
    )

    result = study_size(Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0), home=home)

    assert result.baseline_import_cost_gbp == pytest.approx(365 * 4.5 * 0.30)
    assert result.baseline_export_income_gbp == pytest.approx(0.0)
    assert result.baseline_bill_gbp == pytest.approx(365 * 4.5 * 0.30)
    assert result.bill_gbp == pytest.approx(
        result.import_cost_gbp - result.export_income_gbp
    )
    assert result.annual_saving_gbp == pytest.approx(
        result.baseline_bill_gbp - result.bill_gbp
    )


def test_the_saving_for_each_year_of_the_horizon_comes_with_each_size() -> None:
    projection = Projection(
        horizon_years=3,
        price_rise_per_year=0.10,
        savings_degradation_per_year=0.05,
    )

    result = study_size(
        Size(solar_size_kwp=2.0, battery_capacity_kwh=0.0),
        home=SELLING_HOME,
        projection=projection,
    )

    growth = 1.10 * 0.95
    assert result.yearly_savings_gbp == pytest.approx(
        [
            SELLING_SAVING_GBP,
            SELLING_SAVING_GBP * growth,
            SELLING_SAVING_GBP * growth**2,
        ]
    )


def test_a_size_comes_with_the_day_solved_for_each_season() -> None:
    # 1 kW of load all day, and nothing fitted: every step's load is imported.
    home = home_with([1.0] * STEPS, [0.0] * STEPS)

    result = study_size(Size(solar_size_kwp=0.0, battery_capacity_kwh=0.0), home=home)

    assert set(result.year.days) == set(Season)
    for day in result.year.days.values():
        assert day.grid_import_kw == pytest.approx([1.0] * STEPS)


def test_the_grid_reports_how_many_of_its_sizes_are_studied() -> None:
    reports: list[tuple[int, int]] = []

    study_grid(
        solar_sizes_kwp=[0.0, 1.0],
        battery_capacities_kwh=[0.0, 1.0],
        on_progress=lambda studied, total: reports.append((studied, total)),
    )

    assert reports == [(1, 4), (2, 4), (3, 4), (4, 4)]
