"""A table of a design study's sizes that its reader ranks and limits, as HTML."""

import json
from collections.abc import Mapping
from importlib.resources import files

from solar_battery_sizing.metrics import METRICS
from solar_battery_sizing.study import Size, SizeResult

_DEFAULT_RANKED_BY = "npv_gbp"


def ranking_table(grid: Mapping[Size, SizeResult]) -> str:
    """The controls and table that shortlist the sizes of a grid, with the script
    that drives them. It needs nothing else from the page. The size with no solar
    or battery is left out.
    """
    data = {"columns": _columns(), "rows": _rows(grid), "rankedBy": _DEFAULT_RANKED_BY}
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


def _columns() -> list[dict[str, str | int | bool]]:
    """What the table shows of each size, in order."""
    sizes: list[dict[str, str | int | bool]] = [
        _column("solar_size_kwp", "Solar size", "kWp", lower_is_better=True),
        _column(
            "battery_capacity_kwh", "Battery capacity", "kWh", lower_is_better=True
        ),
    ]
    return sizes + [
        _column(
            name,
            metric.title,
            metric.unit,
            lower_is_better=metric.lower_is_better,
            decimals=1 if metric.number_format.endswith(".1f") else 0,
            missing=metric.missing_label,
        )
        for name, metric in METRICS.items()
    ]


def _column(
    key: str,
    title: str,
    unit: str,
    *,
    lower_is_better: bool,
    decimals: int | None = None,
    missing: str = "",
) -> dict[str, str | int | bool]:
    column: dict[str, str | int | bool] = {
        "key": key,
        "title": title,
        "unit": unit,
        "lowerIsBetter": lower_is_better,
        "missing": missing,
    }
    # A size is written as it is; a metric to so many places.
    if decimals is not None:
        column["decimals"] = decimals
    return column


def _rows(grid: Mapping[Size, SizeResult]) -> list[dict[str, float | None]]:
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
