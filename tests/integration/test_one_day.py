import math
from collections.abc import Sequence
from dataclasses import asdict
from datetime import time

import pytest

from solar_battery_sizing import (
    Battery,
    EvCharging,
    Export,
    Period,
    Solar,
    solve_day,
)

STEPS = 48
CHEAP = range(12)
# The half hours from 23:00 to 07:00; step 0 starts at midnight.
EV_WINDOW = [*range(14), 46, 47]
TOLERANCE = 1e-6


def cheap_then(day_price_gbp_per_kwh: float) -> tuple[list[float], list[float]]:
    """4.5 kWh of load, all after a 9p period: the loads and the prices."""
    load_kw = [0.0 if step in CHEAP else 0.25 for step in range(STEPS)]
    price_gbp_per_kwh = [
        0.09 if step in CHEAP else day_price_gbp_per_kwh for step in range(STEPS)
    ]
    return load_kw, price_gbp_per_kwh


def test_day_load_is_bought_in_the_cheap_period_and_stored() -> None:
    # 4.5 kWh used while import costs 30p; 90% round trip means buying 5 kWh at 9p.
    load_kw, price_gbp_per_kwh = cheap_then(0.30)

    battery = Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=0.0)

    result = solve_day(load_kw, price_gbp_per_kwh, battery)

    assert result.import_cost_gbp == pytest.approx(0.45)
    assert sum(result.grid_import_kw) * 0.5 == pytest.approx(5.0)


def test_charge_power_is_limited_to_half_the_capacity_per_hour() -> None:
    # One 9p step: a 4 kWh battery takes 2 kW for half an hour, so 1 kWh in and
    # 0.9 kWh out. The other 4.975 kWh of the 5.875 kWh load is bought at 30p.
    load_kw = [0.0] + [0.25] * (STEPS - 1)
    price_gbp_per_kwh = [0.09] + [0.30] * (STEPS - 1)

    result = solve_day(load_kw, price_gbp_per_kwh, Battery(capacity_kwh=4.0))

    assert result.import_cost_gbp == pytest.approx(1.0 * 0.09 + 4.975 * 0.30)


def test_discharge_power_is_limited_to_half_the_capacity_per_hour() -> None:
    # A 10 kW load in one expensive step: a 4 kWh battery supplies only 2 kW of it.
    load_kw = [0.0] * (STEPS - 1) + [10.0]
    price_gbp_per_kwh = [0.09] * (STEPS - 1) + [0.30]

    result = solve_day(load_kw, price_gbp_per_kwh, Battery(capacity_kwh=4.0))

    assert result.grid_import_kw[-1] == pytest.approx(8.0)


def test_energy_balances_and_battery_limits_hold_in_every_step() -> None:
    # Two cheap periods, solar at times above the load, and a load larger than the
    # battery, so capacity binds.
    load_kw = [0.2 + 0.1 * (step % 5) for step in range(STEPS)]
    price_gbp_per_kwh = ([0.09] * 8 + [0.30] * 16) * 2

    output_kw_per_kwp = [0.5 if 20 <= step < 32 else 0.0 for step in range(STEPS)]
    solar = Solar(size_kwp=2.0, output_kw_per_kwp=output_kw_per_kwp)

    export = Export(price_gbp_per_kwh=0.15, limit_kw=0.5)

    result = solve_day(
        load_kw,
        price_gbp_per_kwh,
        Battery(capacity_kwh=3.0),
        solar=solar,
        export=export,
        ev=EvCharging(energy_kwh=12.0),
    )

    one_way = math.sqrt(0.9)  # the losses are split evenly
    for step in range(STEPS):
        grid_kw = result.grid_import_kw[step]
        solar_kw = result.solar_used_kw[step]
        charge_kw = result.charge_kw[step]
        discharge_kw = result.discharge_kw[step]
        stored_kwh = result.stored_kwh[step]
        export_kw = result.grid_export_kw[step]
        generated_kw = 2.0 * output_kw_per_kwp[step]
        previous_kwh = result.stored_kwh[step - 1]  # step 0 follows the last step

        assert grid_kw + solar_kw + discharge_kw == pytest.approx(
            load_kw[step] + charge_kw + result.ev_charge_kw[step]
        )
        assert stored_kwh - previous_kwh == pytest.approx(
            (charge_kw * one_way - discharge_kw / one_way) * 0.5, abs=TOLERANCE
        )
        assert grid_kw >= -TOLERANCE
        assert solar_kw >= -TOLERANCE
        assert solar_kw + export_kw <= generated_kw + TOLERANCE
        assert -TOLERANCE <= export_kw <= 0.5 + TOLERANCE
        assert -TOLERANCE <= charge_kw <= 1.5 + TOLERANCE
        assert -TOLERANCE <= discharge_kw <= 1.5 + TOLERANCE
        assert -TOLERANCE <= stored_kwh <= 3.0 + TOLERANCE

    assert max(result.stored_kwh) == pytest.approx(3.0)


def test_a_home_without_a_battery_imports_exactly_its_load() -> None:
    load_kw = [0.25] * STEPS

    result = solve_day(load_kw, [0.30] * STEPS, Battery(capacity_kwh=0.0))

    assert result.grid_import_kw == pytest.approx(load_kw)
    assert result.import_cost_gbp == pytest.approx(6.0 * 0.30)


@pytest.mark.parametrize(("load_steps", "price_steps"), [(47, 48), (48, 47), (24, 24)])
def test_profiles_must_cover_a_day_in_half_hour_steps(
    load_steps: int, price_steps: int
) -> None:
    with pytest.raises(ValueError, match="48"):
        solve_day([0.2] * load_steps, [0.30] * price_steps, Battery(capacity_kwh=1.0))


def test_solving_prints_nothing(capfd: pytest.CaptureFixture[str]) -> None:
    solve_day([0.2] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=1.0))

    assert capfd.readouterr() == ("", "")


def test_negative_import_prices_are_rejected() -> None:
    price_gbp_per_kwh = [0.30] * (STEPS - 1) + [-0.01]

    with pytest.raises(ValueError, match="negative"):
        solve_day([0.2] * STEPS, price_gbp_per_kwh, Battery(capacity_kwh=1.0))


def test_a_set_charge_limit_replaces_the_default() -> None:
    # One 9p step at 1 kW: 0.5 kWh in and 0.45 kWh out of the 5.875 kWh load.
    load_kw = [0.0] + [0.25] * (STEPS - 1)
    price_gbp_per_kwh = [0.09] + [0.30] * (STEPS - 1)

    result = solve_day(
        load_kw, price_gbp_per_kwh, Battery(capacity_kwh=4.0, charge_kw=1.0)
    )

    assert result.import_cost_gbp == pytest.approx(0.5 * 0.09 + 5.425 * 0.30)


@pytest.mark.parametrize("limit_kw", [1.0, 3.0])
def test_a_set_discharge_limit_replaces_the_default(limit_kw: float) -> None:
    # Below and above the default of 2 kW for a 4 kWh battery.
    load_kw = [0.0] * (STEPS - 1) + [10.0]
    price_gbp_per_kwh = [0.09] * (STEPS - 1) + [0.30]

    result = solve_day(
        load_kw, price_gbp_per_kwh, Battery(capacity_kwh=4.0, discharge_kw=limit_kw)
    )

    assert result.grid_import_kw[-1] == pytest.approx(10.0 - limit_kw)


def test_the_battery_does_not_cycle_if_the_saving_is_less_than_the_wear() -> None:
    # A stored kWh costs 9p / 0.9 = 10p after losses, plus 2p of wear: more than
    # the 11p it would replace.
    load_kw, price_gbp_per_kwh = cheap_then(0.11)
    battery = Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=0.02)

    result = solve_day(load_kw, price_gbp_per_kwh, battery)

    assert sum(result.discharge_kw) == pytest.approx(0.0, abs=TOLERANCE)
    assert result.import_cost_gbp == pytest.approx(4.5 * 0.11)


def test_the_wear_cost_steers_the_battery_but_is_left_out_of_the_bill() -> None:
    # 10p after losses plus 2p of wear beats 13p, so the whole 4.5 kWh is stored.
    load_kw, price_gbp_per_kwh = cheap_then(0.13)
    battery = Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=0.02)

    result = solve_day(load_kw, price_gbp_per_kwh, battery)

    assert result.import_cost_gbp == pytest.approx(0.45)


def test_a_battery_has_a_wear_cost_unless_set_to_zero() -> None:
    # A 0.5p gain per stored kWh after losses, less than the default wear cost.
    load_kw, price_gbp_per_kwh = cheap_then(0.105)

    worn = solve_day(load_kw, price_gbp_per_kwh, Battery(capacity_kwh=20.0))
    free = solve_day(
        load_kw,
        price_gbp_per_kwh,
        Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=0.0),
    )

    assert sum(worn.discharge_kw) == pytest.approx(0.0, abs=TOLERANCE)
    assert sum(free.discharge_kw) * 0.5 == pytest.approx(4.5)


def test_a_negative_wear_cost_is_rejected() -> None:
    battery = Battery(capacity_kwh=1.0, wear_cost_gbp_per_kwh=-0.01)

    with pytest.raises(ValueError, match="wear cost"):
        solve_day([0.2] * STEPS, [0.30] * STEPS, battery)


def test_solar_supplying_the_load_reduces_grid_import_by_that_much() -> None:
    # A 4 kWp array giving 0.25 kW per kWp for 4 hours: 4 of the 48 kWh load.
    solar = Solar(
        size_kwp=4.0,
        output_kw_per_kwp=[0.25 if 20 <= step < 28 else 0.0 for step in range(STEPS)],
    )

    result = solve_day(
        [2.0] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=0.0), solar=solar
    )

    assert sum(result.grid_import_kw) * 0.5 == pytest.approx(44.0)
    assert result.import_cost_gbp == pytest.approx(44.0 * 0.30)


def test_surplus_solar_charges_the_battery() -> None:
    # 4 kW of solar for 3 hours and no load then: 10 of the 12 kWh fills the
    # battery enough to supply the 9 kWh used later, so nothing is imported.
    load_kw = [0.0] * 24 + [0.75] * 24
    solar = Solar(
        size_kwp=4.0,
        output_kw_per_kwp=[1.0 if 18 <= step < 24 else 0.0 for step in range(STEPS)],
    )

    result = solve_day(load_kw, [0.30] * STEPS, Battery(capacity_kwh=20.0), solar=solar)

    assert result.import_cost_gbp == pytest.approx(0.0, abs=TOLERANCE)
    assert sum(result.discharge_kw) * 0.5 == pytest.approx(9.0)


def test_solar_with_nowhere_to_go_is_left_unused() -> None:
    solar = Solar(size_kwp=4.0, output_kw_per_kwp=[1.0] * STEPS)

    result = solve_day(
        [1.0] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=0.0), solar=solar
    )

    assert result.import_cost_gbp == pytest.approx(0.0, abs=TOLERANCE)
    assert result.solar_used_kw == pytest.approx([1.0] * STEPS)


@pytest.mark.parametrize("output_steps", [24, 47])
def test_the_solar_profile_must_cover_a_day_in_half_hour_steps(
    output_steps: int,
) -> None:
    solar = Solar(size_kwp=4.0, output_kw_per_kwp=[0.5] * output_steps)

    with pytest.raises(ValueError, match="48"):
        solve_day([0.2] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=1.0), solar=solar)


@pytest.mark.parametrize(("size_kwp", "output_kw_per_kwp"), [(-1.0, 0.5), (4.0, -0.1)])
def test_negative_solar_is_rejected(size_kwp: float, output_kw_per_kwp: float) -> None:
    solar = Solar(size_kwp=size_kwp, output_kw_per_kwp=[output_kw_per_kwp] * STEPS)

    with pytest.raises(ValueError, match="solar"):
        solve_day([0.2] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=1.0), solar=solar)


def test_solar_is_used_before_grid_import_that_costs_nothing() -> None:
    # Solar gives 1 kW of a 2 kW load all day, so only the other 24 kWh is imported.
    solar = Solar(size_kwp=4.0, output_kw_per_kwp=[0.25] * STEPS)

    result = solve_day(
        [2.0] * STEPS, [0.0] * STEPS, Battery(capacity_kwh=5.0), solar=solar
    )

    assert sum(result.grid_import_kw) * 0.5 == pytest.approx(24.0)
    assert sum(result.solar_used_kw) * 0.5 == pytest.approx(24.0)


def midday_solar(size_kwp: float) -> Solar:
    """A solar array at full output for the 3 hours from 09:00."""
    return Solar(
        size_kwp=size_kwp,
        output_kw_per_kwp=[1.0 if 18 <= step < 24 else 0.0 for step in range(STEPS)],
    )


def test_surplus_solar_is_exported_and_paid_at_the_flat_rate() -> None:
    # 4 kW of solar for 3 hours over a 1 kW load: 9 kWh spare. The other 21 kWh of
    # the 24 kWh load is imported.
    result = solve_day(
        [1.0] * STEPS,
        [0.30] * STEPS,
        Battery(capacity_kwh=0.0),
        solar=midday_solar(4.0),
        export=Export(price_gbp_per_kwh=0.15, limit_kw=10.0),
    )

    assert sum(result.grid_export_kw) * 0.5 == pytest.approx(9.0)
    assert result.export_income_gbp == pytest.approx(9.0 * 0.15)
    assert result.import_cost_gbp == pytest.approx(21.0 * 0.30)


def test_export_never_exceeds_the_limit() -> None:
    # 4 kW spare for 3 hours, but only 2 kW may be exported.
    result = solve_day(
        [0.0] * STEPS,
        [0.30] * STEPS,
        Battery(capacity_kwh=0.0),
        solar=midday_solar(4.0),
        export=Export(price_gbp_per_kwh=0.15, limit_kw=2.0),
    )

    assert max(result.grid_export_kw) == pytest.approx(2.0)
    assert result.export_income_gbp == pytest.approx(6.0 * 0.15)


def test_the_battery_never_exports() -> None:
    # Selling 9p energy for £1 would pay well, but there is no solar to export.
    load_kw, price_gbp_per_kwh = cheap_then(0.30)

    result = solve_day(
        load_kw,
        price_gbp_per_kwh,
        Battery(capacity_kwh=20.0),
        export=Export(price_gbp_per_kwh=1.00, limit_kw=10.0),
    )

    assert result.grid_export_kw == pytest.approx([0.0] * STEPS, abs=TOLERANCE)
    assert result.export_income_gbp == pytest.approx(0.0, abs=TOLERANCE)


def test_the_battery_can_run_the_home_so_that_solar_can_be_sold() -> None:
    # Solar exactly meets the 1 kW load at midday. A kWh from the battery costs 10p
    # bought at 9p and 2p of wear, so selling all 3 kWh of solar at 15p pays. All
    # 18 kWh used after the cheap period is then bought as 20 kWh within it.
    result = solve_day(
        [1.0] * STEPS,
        [0.09 if step in CHEAP else 0.30 for step in range(STEPS)],
        Battery(capacity_kwh=20.0),
        solar=midday_solar(1.0),
        export=Export(price_gbp_per_kwh=0.15, limit_kw=10.0),
    )

    assert sum(result.grid_export_kw) * 0.5 == pytest.approx(3.0)
    assert result.export_income_gbp == pytest.approx(3.0 * 0.15)
    assert result.import_cost_gbp == pytest.approx(26.0 * 0.09)


def test_a_step_never_both_imports_and_exports() -> None:
    # Export pays more than the 9p import price while there is solar to spare. One
    # meter cannot sell the solar and buy energy to charge the battery at once.
    solar = Solar(
        size_kwp=4.0,
        output_kw_per_kwp=[1.0 if step in CHEAP else 0.0 for step in range(STEPS)],
    )
    load_kw, price_gbp_per_kwh = cheap_then(0.30)

    result = solve_day(
        load_kw,
        price_gbp_per_kwh,
        Battery(capacity_kwh=20.0),
        solar=solar,
        export=Export(price_gbp_per_kwh=0.15, limit_kw=10.0),
    )

    for import_kw, export_kw in zip(
        result.grid_import_kw, result.grid_export_kw, strict=True
    ):
        assert min(import_kw, export_kw) == pytest.approx(0.0, abs=TOLERANCE)


@pytest.mark.parametrize(("price_gbp_per_kwh", "limit_kw"), [(-0.1, 4.0), (0.1, -1.0)])
def test_negative_export_terms_are_rejected(
    price_gbp_per_kwh: float, limit_kw: float
) -> None:
    export = Export(price_gbp_per_kwh=price_gbp_per_kwh, limit_kw=limit_kw)

    with pytest.raises(ValueError, match="export"):
        solve_day(
            [0.2] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=1.0), export=export
        )


def test_solar_is_stored_rather_than_exported_when_that_is_worth_more() -> None:
    # A stored kWh saves 30p of import less losses and wear, far above the 5p export
    # payment: 10 of the 12 kWh of solar goes to the 9 kWh used later.
    result = solve_day(
        [0.0] * 24 + [0.75] * 24,
        [0.30] * STEPS,
        Battery(capacity_kwh=20.0),
        solar=midday_solar(4.0),
        export=Export(price_gbp_per_kwh=0.05, limit_kw=10.0),
    )

    assert result.import_cost_gbp == pytest.approx(0.0, abs=TOLERANCE)
    assert sum(result.grid_export_kw) * 0.5 == pytest.approx(2.0)


def test_the_ev_gets_its_daily_energy_overnight_even_if_the_day_is_cheaper() -> None:
    price_gbp_per_kwh = [0.30 if step in EV_WINDOW else 0.01 for step in range(STEPS)]

    result = solve_day(
        [0.0] * STEPS,
        price_gbp_per_kwh,
        Battery(capacity_kwh=0.0),
        ev=EvCharging(energy_kwh=10.0),
    )

    assert sum(result.ev_charge_kw) * 0.5 == pytest.approx(10.0)
    assert result.import_cost_gbp == pytest.approx(10.0 * 0.30)
    for step, ev_kw in enumerate(result.ev_charge_kw):
        assert -TOLERANCE <= ev_kw <= 7.0 + TOLERANCE
        if step not in EV_WINDOW:
            assert ev_kw == pytest.approx(0.0, abs=TOLERANCE)


def test_ev_charging_goes_to_the_cheapest_steps_in_the_window() -> None:
    # 8 kWh at 7 kW: a full half hour (3.5 kWh) at 5p and at 6p, then 1 kWh at 10p.
    price_gbp_per_kwh = [0.10] * STEPS
    price_gbp_per_kwh[4] = 0.05
    price_gbp_per_kwh[46] = 0.06

    result = solve_day(
        [0.0] * STEPS,
        price_gbp_per_kwh,
        Battery(capacity_kwh=0.0),
        ev=EvCharging(energy_kwh=8.0),
    )

    assert result.ev_charge_kw[4] == pytest.approx(7.0)
    assert result.ev_charge_kw[46] == pytest.approx(7.0)
    assert result.import_cost_gbp == pytest.approx(3.5 * 0.05 + 3.5 * 0.06 + 0.10)


def test_the_whole_window_from_23_00_to_07_00_can_be_used() -> None:
    # 7 kW for 8 hours is 56 kWh, which takes every step of the window.
    result = solve_day(
        [0.0] * STEPS,
        [0.30] * STEPS,
        Battery(capacity_kwh=0.0),
        ev=EvCharging(energy_kwh=56.0),
    )

    assert result.ev_charge_kw == pytest.approx(
        [7.0 if step in EV_WINDOW else 0.0 for step in range(STEPS)]
    )


def test_ev_charging_is_not_capped_where_export_pays_more_than_import() -> None:
    # The import-or-export choice must leave room for the EV on top of the load.
    result = solve_day(
        [1.0] * STEPS,
        [0.09] * STEPS,
        Battery(capacity_kwh=0.0),
        export=Export(price_gbp_per_kwh=0.15, limit_kw=10.0),
        ev=EvCharging(energy_kwh=56.0),
    )

    assert result.import_cost_gbp == pytest.approx((24.0 + 56.0) * 0.09)


@pytest.mark.parametrize(
    ("window", "steps"),
    [
        (Period(time(12), time(14, 30)), range(24, 29)),
        (Period(time(22, 30), time(0, 30)), (45, 46, 47, 0)),
    ],
)
def test_the_ev_charges_only_within_the_window_given(
    window: Period, steps: Sequence[int]
) -> None:
    # 7 kW in every step of the window, which may run past midnight.
    result = solve_day(
        [0.0] * STEPS,
        [0.30] * STEPS,
        Battery(capacity_kwh=0.0),
        ev=EvCharging(energy_kwh=3.5 * len(steps), window=window),
    )

    assert result.ev_charge_kw == pytest.approx(
        [7.0 if step in steps else 0.0 for step in range(STEPS)]
    )


def test_more_ev_energy_than_a_given_window_can_deliver_is_rejected() -> None:
    ev = EvCharging(energy_kwh=14.1, window=Period(time(12), time(14)))

    with pytest.raises(ValueError, match="at most 14 kWh between 12:00 and 14:00"):
        solve_day([0.2] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=1.0), ev=ev)


@pytest.mark.parametrize("off_the_half_hour", [time(7, 15), time(7, 0, 1)])
def test_a_period_off_the_half_hour_is_rejected(off_the_half_hour: time) -> None:
    with pytest.raises(ValueError, match="half hour"):
        Period(off_the_half_hour, time(9))


@pytest.mark.parametrize(("energy_kwh", "charge_kw"), [(56.1, 7.0), (24.1, 3.0)])
def test_more_ev_energy_than_the_window_can_deliver_is_rejected(
    energy_kwh: float, charge_kw: float
) -> None:
    ev = EvCharging(energy_kwh=energy_kwh, charge_kw=charge_kw)

    with pytest.raises(ValueError, match="EV"):
        solve_day([0.2] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=1.0), ev=ev)


@pytest.mark.parametrize(("energy_kwh", "charge_kw"), [(-1.0, 7.0), (0.0, -1.0)])
def test_negative_ev_charging_is_rejected(energy_kwh: float, charge_kw: float) -> None:
    ev = EvCharging(energy_kwh=energy_kwh, charge_kw=charge_kw)

    with pytest.raises(ValueError, match=r"EV.*negative"):
        solve_day([0.2] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=1.0), ev=ev)


def test_ev_charging_is_spread_evenly_over_equally_priced_steps() -> None:
    # 8 kWh over the 8 hour window is 1 kW throughout.
    result = solve_day(
        [0.0] * STEPS,
        [0.30] * STEPS,
        Battery(capacity_kwh=0.0),
        ev=EvCharging(energy_kwh=8.0),
    )

    assert result.ev_charge_kw == pytest.approx(
        [1.0 if step in EV_WINDOW else 0.0 for step in range(STEPS)], abs=TOLERANCE
    )


def test_battery_charging_is_spread_evenly_over_the_cheap_period() -> None:
    # 5 kWh bought over the 6 cheap hours.
    load_kw, price_gbp_per_kwh = cheap_then(0.30)
    battery = Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=0.0)

    result = solve_day(load_kw, price_gbp_per_kwh, battery)

    assert result.charge_kw == pytest.approx(
        [5 / 6 if step in CHEAP else 0.0 for step in range(STEPS)], abs=TOLERANCE
    )


def test_charging_stays_spread_out_when_one_step_has_to_run_at_full_power() -> None:
    # One 5p half hour takes 3.5 kWh at 7 kW. The other 4.5 kWh is spread over the
    # 15 other steps of the window, at 0.6 kW each.
    price_gbp_per_kwh = [0.10] * STEPS
    price_gbp_per_kwh[4] = 0.05

    result = solve_day(
        [0.0] * STEPS,
        price_gbp_per_kwh,
        Battery(capacity_kwh=0.0),
        ev=EvCharging(energy_kwh=8.0),
    )

    assert result.ev_charge_kw[4] == pytest.approx(7.0)
    for step in EV_WINDOW:
        if step != 4:
            assert result.ev_charge_kw[step] == pytest.approx(0.6, abs=0.15)


def test_an_earlier_solve_does_not_change_a_later_one() -> None:
    load_kw, price_gbp_per_kwh = cheap_then(0.30)
    battery = Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=0.0)
    first = solve_day(load_kw, price_gbp_per_kwh, battery)

    # Different in everything, then back again.
    other = solve_day(
        [1.0] * STEPS,
        [0.20] * STEPS,
        Battery(capacity_kwh=0.0),
        solar=Solar(size_kwp=2.0, output_kw_per_kwp=[0.1] * STEPS),
        export=Export(price_gbp_per_kwh=0.15, limit_kw=5.0),
        ev=EvCharging(energy_kwh=6.0),
    )
    again = solve_day(load_kw, price_gbp_per_kwh, battery)

    # 0.8 kW of the 1 kW load is bought all day, and 6 kWh for the car.
    assert other.import_cost_gbp == pytest.approx((24 * 0.8 + 6) * 0.20)
    # The same but for rounding in the solver.
    for name, value in asdict(first).items():
        assert asdict(again)[name] == pytest.approx(value, abs=TOLERANCE), name


def test_a_new_import_price_takes_effect_after_an_earlier_solve() -> None:
    battery = Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=0.0)
    solve_day(*cheap_then(0.30), battery)

    # The day is now cheaper than the 9p period, so nothing is worth storing.
    result = solve_day(*cheap_then(0.05), battery)

    assert result.import_cost_gbp == pytest.approx(4.5 * 0.05)


def test_a_new_wear_cost_takes_effect_after_an_earlier_solve() -> None:
    load_kw, price_gbp_per_kwh = cheap_then(0.30)
    solve_day(
        load_kw,
        price_gbp_per_kwh,
        Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=0.0),
    )

    # Wearing the battery now costs more than the cheap period saves.
    result = solve_day(
        load_kw,
        price_gbp_per_kwh,
        Battery(capacity_kwh=20.0, wear_cost_gbp_per_kwh=1.0),
    )

    assert result.import_cost_gbp == pytest.approx(4.5 * 0.30)


def test_a_new_export_price_takes_effect_after_an_earlier_solve() -> None:
    # 2 kWp making 0.2 kW all day with nothing using it: 4.8 kWh exported.
    solar = Solar(size_kwp=2.0, output_kw_per_kwp=[0.1] * STEPS)

    def export_income_gbp(export_price_gbp_per_kwh: float) -> float:
        return solve_day(
            [0.0] * STEPS,
            [0.30] * STEPS,
            Battery(capacity_kwh=0.0),
            solar=solar,
            export=Export(price_gbp_per_kwh=export_price_gbp_per_kwh, limit_kw=5.0),
        ).export_income_gbp

    assert export_income_gbp(0.05) == pytest.approx(4.8 * 0.05)
    assert export_income_gbp(0.15) == pytest.approx(4.8 * 0.15)


@pytest.mark.parametrize(
    "battery",
    [
        Battery(capacity_kwh=-1.0),
        Battery(capacity_kwh=1.0, charge_kw=-1.0),
        Battery(capacity_kwh=1.0, discharge_kw=-1.0),
    ],
)
def test_a_negative_battery_size_or_power_is_rejected(battery: Battery) -> None:
    with pytest.raises(ValueError, match="negative"):
        solve_day([0.2] * STEPS, [0.30] * STEPS, battery)


def test_a_value_that_is_not_a_number_is_rejected_and_later_days_still_solve() -> None:
    load_kw = [math.nan] + [0.25] * (STEPS - 1)

    with pytest.raises(ValueError, match="NaN"):
        solve_day(load_kw, [0.30] * STEPS, Battery(capacity_kwh=0.0))

    result = solve_day([0.25] * STEPS, [0.30] * STEPS, Battery(capacity_kwh=0.0))
    assert result.import_cost_gbp == pytest.approx(6.0 * 0.30)
