from collections.abc import Sequence

import pytest

from solar_battery_sizing import (
    Battery,
    CostRates,
    EvCharging,
    Export,
    Home,
    Profiles,
    Season,
    read_profiles,
    solve_year,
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
    result = study_size(solar_size_kwp, battery_capacity_kwh)

    assert result.capital_cost_gbp == pytest.approx(capital_cost_gbp)


def test_cost_rates_can_be_changed() -> None:
    cost_rates = CostRates(
        solar_install_gbp=100.0,
        solar_gbp_per_kwp=10.0,
        battery_install_gbp=200.0,
        battery_gbp_per_kwh=20.0,
    )

    result = study_size(2.0, 3.0, cost_rates=cost_rates)

    assert result.capital_cost_gbp == pytest.approx(100 + 20 + 200 + 60)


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

    result = study_size(0.0, 20.0, home=home)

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

    result = study_size(2.0, 0.0, home=home)

    assert result.import_cost_gbp == pytest.approx(0.0, abs=1e-6)
    assert result.export_income_gbp == pytest.approx(365 * 4.8 * 0.15)
    assert result.annual_saving_gbp == pytest.approx(365 * 4.8 * 0.15)


def test_the_baseline_charges_the_ev_overnight_at_the_cheapest_price() -> None:
    # 6 kWh into the car at 9p with or without solar. The solar covers 1 kW of
    # load for one half hour at 30p, which is all that is saved.
    midday = [1.0 if step == 24 else 0.0 for step in range(STEPS)]
    home = home_with(midday, midday, ev=EvCharging(energy_kwh=6.0))

    result = study_size(1.0, 0.0, home=home)

    assert result.import_cost_gbp == pytest.approx(365 * 6 * 0.09)
    assert result.annual_saving_gbp == pytest.approx(365 * 0.5 * 0.30)


def test_the_default_home_is_the_spec_one() -> None:
    profiles = read_profiles()
    year = solve_year(profiles, Battery(0.0), ev=EvCharging(energy_kwh=6.0))

    bought_nothing = study_size(0.0, 0.0)
    with_solar = study_size(10.0, 0.0)

    assert bought_nothing.import_cost_gbp == pytest.approx(year.import_cost_gbp)
    assert bought_nothing.annual_saving_gbp == pytest.approx(0.0, abs=1e-6)
    # Ten kWp has surplus to sell, and is paid nothing for it.
    assert with_solar.export_income_gbp == 0.0
