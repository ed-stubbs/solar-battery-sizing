from pathlib import Path

import pandas as pd
import pytest

from solar_battery_sizing.usage import main, split_ev

HOUSE_KWH = 0.4


def metered(days: int = 3, start: str = "2026-06-01") -> pd.DataFrame:
    """Half-hourly consumption of a home drawing the same amount all the time."""
    starts = pd.date_range(start, periods=48 * days, freq="30min", tz="Europe/London")
    return pd.DataFrame({"start": starts, "consumption_kwh": HOUSE_KWH})


def add(usage: pd.DataFrame, when: str, kwh: float, slots: int = 1) -> None:
    first = usage.index[usage.start == pd.Timestamp(when, tz="Europe/London")][0]
    usage.loc[first : first + slots - 1, "consumption_kwh"] += kwh


def test_a_night_without_a_big_charge_is_all_house_use() -> None:
    usage = metered()
    add(usage, "2026-06-01 00:30", 1.0, slots=2)  # a dishwasher

    split = split_ev(usage)

    assert split.house_kwh.to_list() == pytest.approx(usage.consumption_kwh.to_list())
    assert split.ev_kwh.sum() == pytest.approx(0)


def at(split: pd.DataFrame, when: str) -> pd.Series:
    return split.set_index("start").loc[pd.Timestamp(when, tz="Europe/London")]


def test_a_big_charge_night_takes_house_use_from_ordinary_nights() -> None:
    usage = metered()
    add(usage, "2026-06-01 00:30", 0.6)  # ordinary nights run a dishwasher
    add(usage, "2026-06-02 00:30", 1.0)
    add(usage, "2026-06-03 00:30", 3.0, slots=10)  # the EV, 00:30 to 05:30

    split = split_ev(usage)

    dishwasher_slot = at(split, "2026-06-03 00:30")
    assert dishwasher_slot.house_kwh == pytest.approx(HOUSE_KWH + 0.8)
    assert dishwasher_slot.ev_kwh == pytest.approx(3.0 - 0.8)
    assert at(split, "2026-06-03 03:00").house_kwh == pytest.approx(HOUSE_KWH)
    assert at(split, "2026-06-03 03:00").ev_kwh == pytest.approx(3.0)
    assert at(split, "2026-06-03 05:30").ev_kwh == pytest.approx(0)


def test_sustained_heavy_use_at_other_times_is_ev_charging() -> None:
    usage = metered()
    add(usage, "2026-06-02 20:00", 3.0, slots=4)
    add(usage, "2026-06-03 12:00", 3.0)  # one half hour alone is house use

    split = split_ev(usage)

    assert at(split, "2026-06-02 21:00").house_kwh == pytest.approx(HOUSE_KWH)
    assert at(split, "2026-06-02 21:00").ev_kwh == pytest.approx(3.0)
    assert at(split, "2026-06-03 12:00").ev_kwh == pytest.approx(0)


def test_a_season_with_no_ordinary_night_uses_the_days_normal_draw() -> None:
    usage = metered(days=1)
    add(usage, "2026-06-01 00:30", 3.0, slots=10)

    split = split_ev(usage)

    assert at(split, "2026-06-01 02:00").house_kwh == pytest.approx(HOUSE_KWH)
    assert at(split, "2026-06-01 02:00").ev_kwh == pytest.approx(3.0)


def test_the_command_writes_the_split_to_parquet(tmp_path: Path) -> None:
    source, target = tmp_path / "consumption.parquet", tmp_path / "split.parquet"
    usage = metered()
    usage.to_parquet(source, index=False)

    main([str(source), str(target)])

    written = pd.read_parquet(target)
    assert written.columns.to_list() == [
        "start",
        "consumption_kwh",
        "house_kwh",
        "ev_kwh",
    ]
    assert written.house_kwh.sum() == pytest.approx(usage.consumption_kwh.sum())
