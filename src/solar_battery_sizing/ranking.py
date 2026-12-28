"""A table of a design study's sizes that its reader ranks and limits.

This holds what the table shows and how it ranks and limits, and writes it as
HTML for the report. The report's page does its own ranking, in `ranking.js`,
which keeps the same rules as `shortlist` here. The app's table is in
`ranking_view`.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.resources import files

from solar_battery_sizing.metrics import METRICS
from solar_battery_sizing.study import Size, SizeResult

DEFAULT_RANKED_BY = "npv_gbp"
TOP_COUNTS = (5, 10, 20)
DEFAULT_TOP_COUNT = 10


@dataclass(frozen=True, kw_only=True)
class Column:
    """One figure that the table shows of each size."""

    key: str
    title: str
    unit: str
    lower_is_better: bool
    # None for a size, which is written as it is.
    number_format: str | None = None
    # What is written for a size with no value.
    missing: str = ""


COLUMNS = (
    Column(key="solar_size_kwp", title="Solar size", unit="kWp", lower_is_better=True),
    Column(
        key="battery_capacity_kwh",
        title="Battery capacity",
        unit="kWh",
        lower_is_better=True,
    ),
    *(
        Column(
            key=name,
            title=metric.title,
            unit=metric.unit,
            lower_is_better=metric.lower_is_better,
            number_format=metric.number_format,
            missing=metric.missing_label,
        )
        for name, metric in METRICS.items()
    ),
)

# The figures of one size, by column.
Row = Mapping[str, float | None]


@dataclass(frozen=True)
class Limit:
    """A bound that a size must be within to be listed."""

    key: str
    at_most: bool
    value: float

    def is_met_by(self, row: Row) -> bool:
        figure = row[self.key]
        if figure is None:
            return False
        return figure <= self.value if self.at_most else figure >= self.value


def shortlist(
    rows: Sequence[Row],
    *,
    ranked_by: str,
    lowest_first: bool,
    limits: Sequence[Limit] = (),
) -> list[Row]:
    """The rows that meet every limit, in rank order."""
    direction = 1 if lowest_first else -1

    def rank(row: Row) -> tuple[bool, float, float]:
        figure = row[ranked_by]
        cost = row["capital_cost_gbp"]
        assert cost is not None
        # A size with no value is last in either order; equal ones, cheapest first.
        return figure is None, direction * (figure or 0), cost

    meeting = [row for row in rows if all(limit.is_met_by(row) for limit in limits)]
    return sorted(meeting, key=rank)


def ranking_table(grid: Mapping[Size, SizeResult]) -> str:
    """The controls and table that shortlist the sizes of a grid, with the script
    that drives them. It needs nothing else from the page. The size with no solar
    or battery is left out.
    """
    data = {
        "columns": [_for_script(column) for column in COLUMNS],
        "rows": ranking_rows(grid),
        "rankedBy": DEFAULT_RANKED_BY,
    }
    script = files("solar_battery_sizing").joinpath("ranking.js")
    return f"""<div class="ranking">
<p>
<label>Show top <select id="ranking-count">
<option>5</option><option selected>10</option><option>20</option>
</select></label>
<label>Ranked by <select id="ranking-by"></select></label>
<label>Order <select id="ranking-order">
<option value="ascending">lowest first</option>
<option value="descending">highest first</option>
</select></label>
</p>
<div id="ranking-limits"></div>
<p>
<button type="button" id="ranking-add">Add a limit</button>
<span id="ranking-matches" aria-live="polite"></span>
</p>
<div class="ranking-scroll">
<table aria-label="Ranked sizes"><thead></thead><tbody></tbody></table>
</div>
</div>
<script type="application/json" id="ranking-data">{json.dumps(data)}</script>
<script>
{script.read_text(encoding="utf-8")}</script>"""


def _for_script(column: Column) -> dict[str, str | int | bool]:
    written: dict[str, str | int | bool] = {
        "key": column.key,
        "title": column.title,
        "unit": column.unit,
        "lowerIsBetter": column.lower_is_better,
        "missing": column.missing,
    }
    if column.number_format is not None:
        written["decimals"] = 1 if column.number_format.endswith(".1f") else 0
    return written


def ranking_rows(grid: Mapping[Size, SizeResult]) -> list[Row]:
    """The figures of each size that the table can list. The size with no solar or
    battery is left out.
    """
    return [
        {
            "solar_size_kwp": size.solar_size_kwp,
            "battery_capacity_kwh": size.battery_capacity_kwh,
            **{
                name: _rounded(metric.value(result)) for name, metric in METRICS.items()
            },
        }
        for size, result in grid.items()
        if size.solar_size_kwp > 0 or size.battery_capacity_kwh > 0
    ]


def _rounded(value: float | None) -> float | None:
    # So that sizes apart only by solver noise rank as equal.
    return None if value is None else round(value, 4)
