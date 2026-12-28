"""Run the design study and write its figures to one HTML file."""

import argparse
from collections.abc import Sequence
from pathlib import Path

from solar_battery_sizing.charts import Section, grid_charts
from solar_battery_sizing.study import (
    DEFAULT_BATTERY_CAPACITIES_KWH,
    DEFAULT_SOLAR_SIZES_KWP,
    Projection,
    study_grid,
)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Study the default home and write the charts to an HTML file."
    )
    parser.add_argument("path", nargs="?", type=Path, default=Path("report.html"))
    parser.add_argument(
        "--solar-kwp",
        nargs="+",
        type=float,
        default=DEFAULT_SOLAR_SIZES_KWP,
        help="solar sizes to study (default: %(default)s)",
    )
    parser.add_argument(
        "--battery-kwh",
        nargs="+",
        type=float,
        default=DEFAULT_BATTERY_CAPACITIES_KWH,
        help="battery capacities to study (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    projection = Projection()
    grid = study_grid(
        solar_sizes_kwp=args.solar_kwp,
        battery_capacities_kwh=args.battery_kwh,
        projection=projection,
    )
    args.path.write_text(_page(grid_charts(grid), projection), encoding="utf-8")
    print(f"Wrote {args.path}")


def _page(sections: Sequence[Section], projection: Projection) -> str:
    parts: list[str] = []
    include_plotlyjs = True
    for section in sections:
        parts.append(f"<h2>{section.heading}</h2>")
        for row in section.rows:
            parts.append(f'<div class="row" style="--charts: {len(row)}">')
            for figure in row:
                chart = figure.to_html(
                    full_html=False, include_plotlyjs=include_plotlyjs
                )
                parts.append(f"<div>{chart}</div>")
                # The first figure carries Plotly itself, so the file works offline.
                include_plotlyjs = False
            parts.append("</div>")
    body = "\n".join(parts)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Solar and battery design study</title>
<style>
body {{ font-family: system-ui, sans-serif; margin: 2rem; }}
.row {{ display: grid; grid-template-columns: repeat(var(--charts), minmax(0, 1fr)); }}
@media (max-width: 60rem) {{ .row {{ grid-template-columns: minmax(0, 1fr); }} }}
</style>
</head>
<body>
<h1>Solar and battery design study</h1>
<p>Every metric for each solar and battery size, for the default home, the most
important first. Costs and rates are placeholders, not researched values.</p>
<p>Money is counted over {projection.horizon_years} years, with import and export
prices rising {100 * projection.price_rise_per_year:g}% a year and savings
falling {100 * projection.savings_degradation_per_year:g}% a year. NPV is
discounted at {100 * projection.discount_rate_per_year:g}% a year.</p>
<p>Each line chart holds one size fixed: choose it from the menu above the
chart.</p>
{body}
</body>
</html>
"""
