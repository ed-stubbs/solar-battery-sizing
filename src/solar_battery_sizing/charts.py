"""Plotly figures of a design study. They write nothing, so any front end can use
them.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass

import plotly.graph_objects as go

from solar_battery_sizing.study import Size, SizeResult

# One hue, light to dark, for how much of something there is.
_SEQUENTIAL = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#0e3d7e"]
# Red below zero and blue above, grey at zero.
_DIVERGING = ["#a82a2b", "#ec4647", "#efefef", "#338ced", "#0e3d7e"]
_MISSING = "#8c8c8c"


@dataclass(frozen=True, kw_only=True)
class _Metric:
    """How one metric of `SizeResult` is shown."""

    value: Callable[[SizeResult], float | None]
    title: str
    unit: str
    number_format: str = ",.0f"
    signed: bool = False
    # Shown for a size with no value: in its cell, and in full on hover.
    missing_label: str = ""
    missing_reason: str = ""


def _irr_percent(result: SizeResult) -> float | None:
    return None if result.irr_per_year is None else 100 * result.irr_per_year


_METRICS = {
    "capital_cost_gbp": _Metric(
        value=lambda result: result.capital_cost_gbp, title="Capital cost", unit="£"
    ),
    "import_cost_gbp": _Metric(
        value=lambda result: result.import_cost_gbp,
        title="Import cost, year 1",
        unit="£",
    ),
    "export_income_gbp": _Metric(
        value=lambda result: result.export_income_gbp,
        title="Export income, year 1",
        unit="£",
    ),
    "annual_saving_gbp": _Metric(
        value=lambda result: result.annual_saving_gbp,
        title="Annual saving, year 1",
        unit="£",
    ),
    "net_savings_gbp": _Metric(
        value=lambda result: result.net_savings_gbp,
        title="Net savings",
        unit="£",
        signed=True,
    ),
    "payback_years": _Metric(
        value=lambda result: result.payback_years,
        title="Payback",
        unit="years",
        number_format=".1f",
        missing_label="never",
        missing_reason="never pays back within the horizon",
    ),
    "npv_gbp": _Metric(
        value=lambda result: result.npv_gbp, title="NPV", unit="£", signed=True
    ),
    "irr_per_year": _Metric(
        value=_irr_percent,
        title="IRR",
        unit="%",
        number_format=".1f",
        signed=True,
        missing_label="none",
        missing_reason="no IRR: nothing spent or nothing saved",
    ),
}


def heatmaps(grid: Mapping[Size, SizeResult]) -> dict[str, go.Figure]:
    """One heatmap for each metric across both sizes, keyed by the name of the
    metric in `SizeResult`.
    """
    return {name: _heatmap(grid, metric) for name, metric in _METRICS.items()}


def _heatmap(grid: Mapping[Size, SizeResult], metric: _Metric) -> go.Figure:
    solar_sizes_kwp = sorted({size.solar_size_kwp for size in grid})
    battery_capacities_kwh = sorted({size.battery_capacity_kwh for size in grid})
    z = [
        [
            metric.value(
                grid[
                    Size(
                        solar_size_kwp=solar_size_kwp,
                        battery_capacity_kwh=battery_capacity_kwh,
                    )
                ]
            )
            for battery_capacity_kwh in battery_capacities_kwh
        ]
        for solar_size_kwp in solar_sizes_kwp
    ]
    # An unsigned scale starts at zero, and still has a length if every value is zero.
    top = max((value for row in z for value in row if value is not None), default=0)
    where = "Solar %{y} kWp, battery %{x} kWh<br>"
    number = f"%{{z:{metric.number_format}}}"
    shown = f"£{number}" if metric.unit == "£" else f"{number} {metric.unit}"
    figure = go.Figure(
        go.Heatmap(
            z=z,
            colorscale=_DIVERGING if metric.signed else _SEQUENTIAL,
            zmid=0.0 if metric.signed else None,
            zmin=None if metric.signed else 0.0,
            zmax=None if metric.signed else top or 1.0,
            colorbar={"title": {"text": metric.unit}},
            hovertemplate=f"{where}{shown}<extra></extra>",
        )
    )
    if any(value is None for row in z for value in row):
        # A second layer over the gaps, so that they are not read as any value.
        figure.add_heatmap(
            z=[[0 if value is None else None for value in row] for row in z],
            text=[
                [metric.missing_label if value is None else "" for value in row]
                for row in z
            ],
            texttemplate="%{text}",
            textfont={"color": "#ffffff"},
            colorscale=[[0.0, _MISSING], [1.0, _MISSING]],
            showscale=False,
            hovertemplate=f"{where}{metric.missing_reason}<extra></extra>",
        )
    # Both layers cover the same cells.
    figure.update_traces(
        x=battery_capacities_kwh,
        y=solar_sizes_kwp,
        hoverongaps=False,
        xgap=2,
        ygap=2,
    )
    figure.update_layout(
        title={"text": f"{metric.title} ({metric.unit})"},
        xaxis={"title": {"text": "Battery capacity (kWh)"}, "type": "category"},
        yaxis={"title": {"text": "Solar size (kWp)"}, "type": "category"},
        template="plotly_white",
        height=500,
    )
    return figure
