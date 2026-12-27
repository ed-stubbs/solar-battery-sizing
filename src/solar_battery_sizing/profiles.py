"""Read home load and solar profiles from CSV files.

Each file has a `time` column, holding the start of each half hour from 00:00 to
23:30 in order, and one column of values for each season's example day.
"""

import csv
import math
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import StrEnum
from pathlib import Path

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
    """Read the home load and solar files; by default the made-up ones supplied.

    Raises `ValueError`, naming the file, if either is not laid out as above or
    holds anything but numbers of zero or more.
    """
    return Profiles(load_kw=_read(load_csv), solar_kw_per_kwp=_read(solar_csv))


def _read(path: Path) -> dict[Season, tuple[float, ...]]:
    # `utf-8-sig` drops the byte-order mark that spreadsheets like to add.
    with path.open(newline="", encoding="utf-8-sig") as file:
        reader = csv.DictReader(file)
        columns = reader.fieldnames or []
        rows = list(reader)
    missing = [name for name in ("time", *Season) if name not in columns]
    if missing:
        raise ValueError(f"{path}: no column named {', '.join(missing)}")
    if len(rows) != STEPS_PER_DAY:
        raise ValueError(
            f"{path}: needs {STEPS_PER_DAY} half-hour rows, got {len(rows)}"
        )
    values: dict[Season, list[float]] = {season: [] for season in Season}
    for step, row in enumerate(rows):
        where = f"{path}: row {step + 2}"  # the header is row 1
        # The model counts steps from midnight, so the order of the rows matters.
        expected = datetime.min + timedelta(hours=step * STEP_HOURS)
        if _time(row["time"]) != expected.time():
            raise ValueError(f"{where} should be for {expected:%H:%M}")
        for season in Season:
            value = _number(row[season])
            if not (math.isfinite(value) and value >= 0):
                raise ValueError(
                    f"{where}, {season}: needs a number of zero or more, "
                    f"got {row[season]!r}"
                )
            values[season].append(value)
    return {season: tuple(column) for season, column in values.items()}


def _time(text: str | None) -> time | None:
    """The time written as H:MM or HH:MM, or nothing if it is not one."""
    try:
        return datetime.strptime(text or "", "%H:%M").time()
    except ValueError:
        return None


def _number(text: str | None) -> float:
    """The number written, or NaN if it is not one; short rows give no text."""
    try:
        return float(text or "")
    except ValueError:
        return math.nan
