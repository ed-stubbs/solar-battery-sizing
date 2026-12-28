"""Split a home's metered consumption into house use and EV charging.

The meter cannot tell the two apart, so this is an estimate from the pattern of use.
"""

import argparse
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

# The overnight cheap period, in minutes after midnight, in which the EV charges.
CHARGE_START_MINUTE = 30
CHARGE_END_MINUTE = 330
# A night is a charge night if it uses this much more than the home's normal draw.
CHARGE_NIGHT_EXCESS_KWH = 5.0
# At other times, two or more half hours in a row above this are the EV too.
CHARGING_SLOT_KWH = 2.5

_SEASONS = {
    month: season
    for season, months in {
        "winter": (12, 1, 2),
        "spring": (3, 4, 5),
        "summer": (6, 7, 8),
        "autumn": (9, 10, 11),
    }.items()
    for month in months
}


def split_ev(usage: pd.DataFrame) -> pd.DataFrame:
    """Add `house_kwh` and `ev_kwh`, which sum to `consumption_kwh`.

    `usage` is half-hourly, with a time-zone-aware `start` column.
    """
    consumption = usage.consumption_kwh
    day = usage.start.dt.date
    minute = usage.start.dt.hour * 60 + usage.start.dt.minute
    season = usage.start.dt.month.map(_SEASONS)

    # The median draw after the charge period, unmoved by short peaks.
    before_end = minute < CHARGE_END_MINUTE
    normal_kwh = consumption[~before_end].groupby(day[~before_end]).median()
    excess = (consumption - day.map(normal_kwh))[before_end]
    night_excess_kwh = excess.groupby(day[before_end]).sum()
    charge_days = night_excess_kwh[night_excess_kwh > CHARGE_NIGHT_EXCESS_KWH].index

    charge_night = day.isin(charge_days)
    overnight = charge_night & (minute >= CHARGE_START_MINUTE) & before_end

    heavy = consumption > CHARGING_SLOT_KWH
    sustained = heavy & (
        heavy.shift(1, fill_value=False) | heavy.shift(-1, fill_value=False)
    )
    charging = overnight | sustained

    # What the house alone draws: the same half hour on ordinary nights that season.
    ordinary = ~charge_night & ~sustained
    typical_kwh = consumption[ordinary].groupby([season[ordinary], minute[ordinary]])
    keys = pd.MultiIndex.from_arrays([season, minute])
    typical = pd.Series(
        typical_kwh.mean().reindex(keys).to_numpy(), index=usage.index
    ).fillna(day.map(normal_kwh))

    house_kwh = consumption.mask(charging, typical.clip(upper=consumption))
    return usage.assign(house_kwh=house_kwh, ev_kwh=consumption - house_kwh)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Split consumption into house and EV.")
    parser.add_argument(
        "source", nargs="?", type=Path, default=Path("usage_data/consumption.parquet")
    )
    parser.add_argument(
        "target",
        nargs="?",
        type=Path,
        default=Path("usage_data/consumption_split.parquet"),
    )
    args = parser.parse_args(argv)

    split_ev(pd.read_parquet(args.source)).to_parquet(args.target, index=False)
    print(f"Wrote {args.target}")


if __name__ == "__main__":
    main()
