import re
from pathlib import Path

import pytest

from solar_battery_sizing.report import main

# Two sizes of each, to keep the solving short.
SMALL_GRID = ["--solar-kwp", "0", "4", "--battery-kwh", "0", "5"]


def test_the_command_writes_every_chart_to_one_html_file(tmp_path: Path) -> None:
    path = tmp_path / "report.html"

    main([str(path), *SMALL_GRID])

    html = path.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>")
    # A heatmap and two line charts for each of the eight metrics.
    assert html.count("Plotly.newPlot(") == 24
    for axis in ("solar size", "battery capacity"):
        assert f"against {axis}" in html
    for title in ("Capital cost (£)", "Payback (years)", "IRR (%)"):
        # Plotly escapes what is not ASCII in the figures.
        assert title.replace("£", "\\u00a3") in html
    # The file needs nothing from elsewhere to draw.
    assert not re.search(r"<script[^>]+src=", html)


def test_the_report_states_its_assumptions_then_the_charts_in_order(
    tmp_path: Path,
) -> None:
    path = tmp_path / "report.html"

    main([str(path), *SMALL_GRID])

    html = path.read_text(encoding="utf-8")
    # Words only: where the lines break is no matter.
    text = " ".join(html.split())
    for assumption in (
        "over 15 years",
        "prices rising 7% a year",
        "savings falling 1% a year",
        "discounted at 4% a year",
    ):
        assert assumption in text
    headings = [
        "Shortlist the sizes",
        "Is it worth it?",
        "What you pay and get back",
        "Other measures of return",
        "How each size matters",
        "Appendix",
    ]
    assert re.findall(r"<h2>(.*?)</h2>", html) == headings
    assert text.index("discounted at") < text.index("<h2>")


def test_the_report_goes_to_report_html_if_no_file_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    main(["--solar-kwp", "0", "--battery-kwh", "0"])

    assert (tmp_path / "report.html").is_file()
