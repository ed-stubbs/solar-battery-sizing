"""Run the design study and write its figures to one HTML file."""

import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path

import plotly.graph_objects as go

from solar_battery_sizing.charts import heatmaps, line_charts
from solar_battery_sizing.study import (
    DEFAULT_BATTERY_CAPACITIES_KWH,
    DEFAULT_SOLAR_SIZES_KWP,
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

    grid = study_grid(
        solar_sizes_kwp=args.solar_kwp, battery_capacities_kwh=args.battery_kwh
    )
    sections = {
        "Heatmaps": heatmaps(grid),
        "Against solar size": line_charts(grid, varying="solar"),
        "Against battery capacity": line_charts(grid, varying="battery"),
    }
    args.path.write_text(_page(sections), encoding="utf-8")
    print(f"Wrote {args.path}")


def _page(sections: Mapping[str, Mapping[str, go.Figure]]) -> str:
    parts: list[str] = []
    include_plotlyjs = True
    for heading, figures in sections.items():
        parts.append(f"<h2>{heading}</h2>")
        for figure in figures.values():
            parts.append(
                figure.to_html(full_html=False, include_plotlyjs=include_plotlyjs)
            )
            # The first figure carries Plotly itself, so the file works offline.
            include_plotlyjs = False
    body = "\n".join(parts)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Solar and battery design study</title>
<style>body {{ font-family: system-ui, sans-serif; margin: 2rem; }}</style>
</head>
<body>
<h1>Solar and battery design study</h1>
<p>Every metric for each solar and battery size, for the default home. Each line
chart holds one size fixed: choose it from the menu above the chart. Costs and
rates are placeholders, not researched values.</p>
{body}
</body>
</html>
"""
