"""Run the design study and write its figures to one HTML file."""

import argparse
from collections.abc import Sequence
from pathlib import Path

from solar_battery_sizing.charts import heatmaps
from solar_battery_sizing.study import (
    DEFAULT_BATTERY_CAPACITIES_KWH,
    DEFAULT_SOLAR_SIZES_KWP,
    study_grid,
)


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Study the default home and write the heatmaps to an HTML file."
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
    figures = [
        # The first figure carries Plotly itself, so the file works offline.
        figure.to_html(full_html=False, include_plotlyjs=index == 0)
        for index, figure in enumerate(heatmaps(grid).values())
    ]
    args.path.write_text(_page(figures), encoding="utf-8")
    print(f"Wrote {args.path}")


def _page(figures: Sequence[str]) -> str:
    body = "\n".join(figures)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Solar and battery design study</title>
<style>body {{ font-family: system-ui, sans-serif; margin: 2rem; }}</style>
</head>
<body>
<h1>Solar and battery design study</h1>
<p>Every metric for each solar and battery size, for the default home. Costs and
rates are placeholders, not researched values.</p>
{body}
</body>
</html>
"""
