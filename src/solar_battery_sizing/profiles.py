"""Read home load and solar profiles from CSV files.

Each file has a `time` column, holding the start of each half hour from 00:00 to
23:30 in order, and one column of values for each season's example day.
"""

import math
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

import pandas as pd

from solar_battery_sizing.model import STEP_HOURS, STEPS_PER_DAY

_DATA_DIR = Path(__file__).parent / "data"
DEFAULT_LOAD_CSV = _DATA_DIR / "home_load_kw.csv"
DEFAULT_SOLAR_CSV = _DATA_DIR / "solar_kw_per_kwp.csv"


class Season(StrEnum):
    WINTER = "winter"
    SPRING = "spring"
    SUMMER = "summer"
    AUTUMN = "autumn"


@dataclass(frozen=True)
class Profiles:
    """One example day of each season, with one value per half hour.

    `solar_kw_per_kwp` is the output of each kWp of solar.
    """

    load_kw: dict[Season, tuple[float, ...]]
    solar_kw_per_kwp: dict[Season, tuple[float, ...]]


def read_profiles(
    load_csv: Path = DEFAULT_LOAD_CSV, solar_csv: Path = DEFAULT_SOLAR_CSV
) -> Profiles:
    """Read the home load and solar files; by default the ones supplied.

    The supplied load is a real home's seasonal average, without EV charging. The
    supplied solar is each season's average day in 2025, from Renewables.ninja, for
    panels facing west at a 35 degree tilt.

    Raises `ValueError`, naming the file, if either is not laid out as above or
    holds anything but numbers of zero or more.
    """
    return Profiles(load_kw=_read(load_csv), solar_kw_per_kwp=_read(solar_csv))


def _read(path: Path) -> dict[Season, tuple[float, ...]]:
    try:
        # Read as text, so that a bad value can be quoted as written.
        table = pd.read_csv(
            path,
            dtype=str,
            keep_default_na=False,
            index_col=False,
            # Drops the byte-order mark that spreadsheets like to add.
            encoding="utf-8-sig",
        )
    except pd.errors.EmptyDataError:
        table = pd.DataFrame()
    missing = [name for name in ("time", *Season) if name not in table.columns]
    if missing:
        raise ValueError(f"{path}: no column named {', '.join(missing)}")
    if len(table) != STEPS_PER_DAY:
        raise ValueError(
            f"{path}: needs {STEPS_PER_DAY} half-hour rows, got {len(table)}"
        )
    # The model counts steps from midnight, so the order of the rows matters.
    # A time that cannot be read becomes NaT, which matches no step.
    starts = pd.date_range(
        "1900-01-01", periods=STEPS_PER_DAY, freq=pd.Timedelta(hours=STEP_HOURS)
    )
    times = pd.to_datetime(table["time"], format="%H:%M", errors="coerce")
    for step, misplaced in enumerate(times.ne(starts)):
        if misplaced:
            # Row 1 is the header.
            raise ValueError(
                f"{path}: row {step + 2} should be for {starts[step]:%H:%M}"
            )
    # Likewise, anything that is not a number becomes NaN, which fails both tests.
    values = table[list(Season)].apply(pd.to_numeric, errors="coerce")
    bad = ~((values >= 0) & (values < math.inf))
    for season in Season:
        if bad[season].any():
            step = int(bad[season].to_numpy().argmax())
            raise ValueError(
                f"{path}: row {step + 2}, {season}: needs a number of zero or more, "
                f"got {table[season].iloc[step]!r}"
            )
    return {season: tuple(values[season].astype(float).tolist()) for season in Season}
