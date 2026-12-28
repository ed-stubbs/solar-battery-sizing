import math
from collections.abc import Sequence
from datetime import time
from pathlib import Path

import pytest

from solar_battery_sizing import (
    Battery,
    EvCharging,
    Export,
    Period,
    Season,
    annual_load_kwh,
    import_prices,
    read_profiles,
    solve_year,
    with_annual_load_kwh,
)

STEPS = 48
TIMES = [f"{step // 2:02d}:{30 * (step % 2):02d}" for step in range(STEPS)]
SEASONS = ("winter", "spring", "summer", "autumn")
NO_BATTERY = Battery(capacity_kwh=0.0)


def write_csv(path: Path, winter_to_autumn: Sequence[Sequence[float]]) -> Path:
    """Write a profile file: one column per season, one row per half hour."""
    rows = [",".join(("time", *SEASONS))]
    for start, *values in zip(TIMES, *winter_to_autumn, strict=True):
        rows.append(",".join((start, *map(str, values))))
    path.write_text("\n".join(rows) + "\n")
    return path


def flat(*winter_to_autumn: float) -> list[list[float]]:
    return [[value] * STEPS for value in winter_to_autumn]


def test_year_weights_each_season_day_by_the_days_in_the_season(
    tmp_path: Path,
) -> None:
    # On the default tariff 1 kW all day costs 5 h at 9p and 19 h at 35p:
    # GBP 7.10. The seasons have 90, 92, 92 and 91 days.
    profiles = read_profiles(
        write_csv(tmp_path / "load.csv", flat(1.0, 2.0, 3.0, 4.0)),
        write_csv(tmp_path / "solar.csv", flat(0.0, 0.0, 0.0, 0.0)),
    )

    result = solve_year(profiles, NO_BATTERY)

    assert result.import_cost_gbp == pytest.approx(7.10 * (90 + 184 + 276 + 364))
    assert result.days[Season.SUMMER].import_cost_gbp == pytest.approx(7.10 * 3)


def test_changing_a_csv_file_changes_the_results(tmp_path: Path) -> None:
    load_csv = write_csv(tmp_path / "load.csv", flat(1.0, 1.0, 1.0, 1.0))
    solar_csv = write_csv(tmp_path / "solar.csv", flat(0.0, 0.0, 0.0, 0.0))
    before = solve_year(
        read_profiles(load_csv, solar_csv), NO_BATTERY, solar_size_kwp=1.0
    )

    write_csv(load_csv, flat(2.0, 2.0, 2.0, 2.0))
    more_load = solve_year(
        read_profiles(load_csv, solar_csv), NO_BATTERY, solar_size_kwp=1.0
    )
    write_csv(solar_csv, flat(2.0, 2.0, 2.0, 2.0))
    more_solar = solve_year(
        read_profiles(load_csv, solar_csv), NO_BATTERY, solar_size_kwp=1.0
    )

    assert more_load.import_cost_gbp == pytest.approx(2 * before.import_cost_gbp)
    assert more_solar.import_cost_gbp == pytest.approx(0.0, abs=1e-6)


def test_export_income_is_weighted_by_season_too(tmp_path: Path) -> None:
    # 2 kWp with nothing using it: each day exports 24 h x 2 x the season's output.
    profiles = read_profiles(
        write_csv(tmp_path / "load.csv", flat(0.0, 0.0, 0.0, 0.0)),
        write_csv(tmp_path / "solar.csv", flat(0.1, 0.2, 0.3, 0.4)),
    )

    result = solve_year(
        profiles,
        NO_BATTERY,
        solar_size_kwp=2.0,
        export=Export(price_gbp_per_kwh=0.15, limit_kw=5.0),
    )

    kwh = 24 * 2 * (0.1 * 90 + 0.2 * 92 + 0.3 * 92 + 0.4 * 91)
    assert result.export_income_gbp == pytest.approx(kwh * 0.15)
    assert result.import_cost_gbp == pytest.approx(0.0, abs=1e-6)


def test_each_season_day_ends_at_the_charge_level_it_started_with() -> None:
    # The supplied profiles, with a battery and solar worth using.
    result = solve_year(
        read_profiles(),
        Battery(capacity_kwh=5.0),
        solar_size_kwp=4.0,
        ev=EvCharging(energy_kwh=8.0),
    )

    one_way = math.sqrt(0.9)
    assert list(result.days) == list(Season)
    for day in result.days.values():
        # So what goes into the battery over the day is what comes out of it.
        assert sum(day.charge_kw) > 0
        assert sum(day.charge_kw) * one_way == pytest.approx(
            sum(day.discharge_kw) / one_way
        )


def test_default_tariff_has_a_cheap_night_and_the_day_rate_otherwise(
    tmp_path: Path,
) -> None:
    # 1 kW in one half hour of each season's day, so the year's cost is
    # 365 x 0.5 x the price then.
    solar_csv = write_csv(tmp_path / "solar.csv", flat(0.0, 0.0, 0.0, 0.0))
    prices = {
        "00:00": 0.35,
        "00:30": 0.09,
        "05:00": 0.09,
        "05:30": 0.35,
        "15:30": 0.35,
        "16:00": 0.35,
        "18:30": 0.35,
        "19:00": 0.35,
    }
    for start, price_gbp_per_kwh in prices.items():
        load_kw = [1.0 if each == start else 0.0 for each in TIMES]
        load_csv = write_csv(tmp_path / "load.csv", [load_kw] * 4)

        result = solve_year(read_profiles(load_csv, solar_csv), NO_BATTERY)

        assert result.import_cost_gbp == pytest.approx(365 * 0.5 * price_gbp_per_kwh)


def test_another_tariff_can_be_given(tmp_path: Path) -> None:
    profiles = read_profiles(
        write_csv(tmp_path / "load.csv", flat(1.0, 1.0, 1.0, 1.0)),
        write_csv(tmp_path / "solar.csv", flat(0.0, 0.0, 0.0, 0.0)),
    )

    result = solve_year(profiles, NO_BATTERY, import_price_gbp_per_kwh=[0.10] * STEPS)

    assert result.import_cost_gbp == pytest.approx(24 * 0.10 * 365)


def half_hours(prices: Sequence[float]) -> dict[float, list[str]]:
    """The half hours of the day at each price, by their start times."""
    return {
        price: [each for each, at in zip(TIMES, prices, strict=True) if at == price]
        for price in set(prices)
    }


def test_the_cheap_and_peak_periods_can_be_moved_past_midnight() -> None:
    prices = import_prices(
        0.05,
        0.20,
        0.40,
        cheap_period=Period(time(1), time(2, 30)),
        peak_period=Period(time(23), time(0, 30)),
    )

    by_price = half_hours(prices)
    assert by_price[0.05] == ["01:00", "01:30", "02:00"]
    assert by_price[0.40] == ["00:00", "23:00", "23:30"]
    # The day rate applies the rest of the time.
    assert len(by_price[0.20]) == STEPS - 6


def test_a_period_that_ends_when_it_starts_never_applies() -> None:
    prices = import_prices(0.05, 0.20, 0.40, peak_period=Period(time(3), time(3)))

    assert 0.40 not in prices


@pytest.mark.parametrize(
    "peak_period",
    [Period(time(5), time(8)), Period(time(0), time(1))],
)
def test_overlapping_periods_are_rejected(peak_period: Period) -> None:
    with pytest.raises(ValueError, match="must not overlap"):
        import_prices(0.09, 0.25, 0.35, peak_period=peak_period)


def test_a_csv_saved_by_a_spreadsheet_is_read(tmp_path: Path) -> None:
    # A byte-order mark, unpadded hours, Windows line ends and a blank last line.
    path = write_csv(tmp_path / "load.csv", flat(1.0, 2.0, 3.0, 4.0))
    text = path.read_text().replace("\n0", "\n") + "\n"
    path.write_text(text, encoding="utf-8-sig", newline="\r\n")

    profiles = read_profiles(path, path)

    assert profiles.load_kw[Season.AUTUMN] == (4.0,) * STEPS


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("00:00,", "00:30,", "row 2.*00:00"),
        ("23:30,1.0,1.0,1.0,1.0\n", "", "48"),
        ("autumn", "fall", "autumn"),
        ("12:00,1.0,", "12:00,lots,", "row 26.*winter"),
        ("12:00,1.0,", "12:00,,", "row 26.*winter"),
        ("12:00,1.0,", "12:00,-1.0,", "row 26.*winter"),
        ("12:00,1.0,", "12:00,nan,", "row 26.*winter"),
        ("12:00,1.0,1.0,1.0,1.0", "12:00,1.0", "row 26.*spring"),
    ],
)
def test_a_broken_csv_file_is_rejected(
    tmp_path: Path, old: str, new: str, message: str
) -> None:
    path = write_csv(tmp_path / "load.csv", flat(1.0, 1.0, 1.0, 1.0))
    path.write_text(path.read_text().replace(old, new))

    with pytest.raises(ValueError, match=rf"load\.csv.*{message}"):
        read_profiles(load_csv=path)


def test_an_empty_csv_file_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "load.csv"
    path.write_text("")

    with pytest.raises(ValueError, match=r"load\.csv.*no column"):
        read_profiles(load_csv=path)


def test_the_supplied_solar_is_the_2025_seasonal_averages() -> None:
    # kWh a day from each kWp, worked out from the hourly data they came from.
    solar_kw_per_kwp = read_profiles().solar_kw_per_kwp

    daily_kwh = {season: sum(kw) / 2 for season, kw in solar_kw_per_kwp.items()}

    assert daily_kwh == pytest.approx(
        {
            Season.WINTER: 0.60,
            Season.SPRING: 2.95,
            Season.SUMMER: 3.44,
            Season.AUTUMN: 1.49,
        },
        abs=0.01,
    )


def test_load_is_scaled_to_a_yearly_total_keeping_its_shape(tmp_path: Path) -> None:
    profiles = read_profiles(
        write_csv(tmp_path / "load.csv", flat(1.0, 2.0, 3.0, 4.0)),
        write_csv(tmp_path / "solar.csv", flat(0.5, 0.5, 0.5, 0.5)),
    )
    # 24 h a day over seasons of 90, 92, 92 and 91 days.
    total_kwh = 24 * (90 + 184 + 276 + 364)
    assert annual_load_kwh(profiles) == pytest.approx(total_kwh)

    scaled = with_annual_load_kwh(profiles, 1.5 * total_kwh)

    assert annual_load_kwh(scaled) == pytest.approx(1.5 * total_kwh)
    for season, load_kw in zip(Season, (1.5, 3.0, 4.5, 6.0), strict=True):
        assert scaled.load_kw[season] == pytest.approx([load_kw] * STEPS)
    assert scaled.solar_kw_per_kwp == profiles.solar_kw_per_kwp


@pytest.mark.parametrize(
    ("load_kw", "annual_kwh", "message"),
    [
        (1.0, -1.0, "home use must be zero or more"),
        (1.0, math.inf, "home use must be zero or more"),
        (1.0, math.nan, "home use must be zero or more"),
        (0.0, 1000.0, "no home load to scale"),
    ],
)
def test_a_yearly_total_that_cannot_be_reached_is_rejected(
    tmp_path: Path, load_kw: float, annual_kwh: float, message: str
) -> None:
    profiles = read_profiles(
        write_csv(tmp_path / "load.csv", flat(*[load_kw] * 4)),
        write_csv(tmp_path / "solar.csv", flat(0.0, 0.0, 0.0, 0.0)),
    )

    with pytest.raises(ValueError, match=message):
        with_annual_load_kwh(profiles, annual_kwh)
