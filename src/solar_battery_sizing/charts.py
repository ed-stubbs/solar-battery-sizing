"""Plotly figures of a design study. They write nothing, so any front end can use
them.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import groupby
from typing import Literal

import plotly.graph_objects as go

from solar_battery_sizing.study import Size, SizeResult

# One hue, light to dark, for how much of something there is.
_SEQUENTIAL = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#0e3d7e"]
# Red below zero and blue above, grey at zero.
_DIVERGING = ["#a82a2b", "#ec4647", "#efefef", "#338ced", "#0e3d7e"]
_MISSING = "#8c8c8c"
_LINE = "#2370cd"


@dataclass(frozen=True, kw_only=True)
class _Axis:
    """How one of the two sizes is shown."""

    value: Callable[[Size], float]
    name: str
    short_name: str
    unit: str

    @property
    def title(self) -> str:
        return f"{self.name.capitalize()} ({self.unit})"


_SOLAR = _Axis(
    value=lambda size: size.solar_size_kwp,
    name="solar size",
    short_name="Solar",
    unit="kWp",
)
_BATTERY = _Axis(
    value=lambda size: size.battery_capacity_kwh,
    name="battery capacity",
    short_name="Battery",
    unit="kWh",
)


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


def line_charts(
    grid: Mapping[Size, SizeResult], *, varying: Literal["solar", "battery"]
) -> dict[str, go.Figure]:
    """One line chart for each metric against the varying size, keyed by the name
    of the metric in `SizeResult`. A menu on each chooses the other size, which is
    held fixed and starts at its smallest.
    """
    along, fixed = (_SOLAR, _BATTERY) if varying == "solar" else (_BATTERY, _SOLAR)
    return {
        name: _line_chart(grid, metric, along=along, fixed=fixed)
        for name, metric in _METRICS.items()
    }


def _line_chart(
    grid: Mapping[Size, SizeResult], metric: _Metric, *, along: _Axis, fixed: _Axis
) -> go.Figure:
    fixed_sizes = sorted({fixed.value(size) for size in grid})
    traces = [
        _line_and_gaps(
            grid,
            metric,
            along=along,
            sizes=sorted(
                (size for size in grid if fixed.value(size) == fixed_size),
                key=along.value,
            ),
            visible=index == 0,
        )
        for index, fixed_size in enumerate(fixed_sizes)
    ]
    buttons = [
        {
            "label": f"{fixed.short_name} {fixed_size:g} {fixed.unit}",
            "method": "restyle",
            "args": [
                {
                    "visible": [
                        other == chosen
                        for other, its_traces in enumerate(traces)
                        for _ in its_traces
                    ]
                }
            ],
        }
        for chosen, fixed_size in enumerate(fixed_sizes)
    ]
    figure = go.Figure([trace for its_traces in traces for trace in its_traces])
    figure.update_layout(
        title={"text": f"{metric.title} ({metric.unit}) against {along.name}"},
        xaxis={"title": {"text": along.title}},
        yaxis={"title": {"text": metric.unit}, "rangemode": "tozero"},
        yaxis2={"overlaying": "y", "range": [0, 1], "visible": False},
        updatemenus=[
            {
                "buttons": buttons,
                "x": 1,
                "xanchor": "right",
                "y": 1,
                "yanchor": "bottom",
            }
        ],
        showlegend=False,
        template="plotly_white",
        height=450,
    )
    return figure


def _line_and_gaps(
    grid: Mapping[Size, SizeResult],
    metric: _Metric,
    *,
    along: _Axis,
    sizes: Sequence[Size],
    visible: bool,
) -> tuple[go.Scatter, go.Scatter]:
    """The metric along the sizes, and marks where it has no value."""
    x = [along.value(size) for size in sizes]
    y = [metric.value(grid[size]) for size in sizes]
    where = f"{along.short_name} %{{x}} {along.unit}<br>"
    line = go.Scatter(
        x=x,
        y=y,
        mode="lines+markers",
        line={"color": _LINE},
        connectgaps=False,
        visible=visible,
        hovertemplate=f"{where}{_shown(metric, 'y')}<extra></extra>",
    )
    missing_x = [at for at, value in zip(x, y, strict=True) if value is None]
    # Gaps are marked along the foot of the chart, on a hidden axis of their own,
    # so that the mark cannot be read as a value.
    gaps = go.Scatter(
        x=missing_x,
        y=[0.04] * len(missing_x),
        yaxis="y2",
        mode="markers+text",
        marker={"color": _MISSING, "symbol": "x"},
        text=_one_label_per_run(y, metric.missing_label),
        textposition="top center",
        textfont={"color": _MISSING},
        visible=visible,
        hovertemplate=f"{where}{metric.missing_reason}<extra></extra>",
    )
    return line, gaps


def _one_label_per_run(values: Sequence[float | None], label: str) -> list[str]:
    """A text for each missing value, the label being on the middle one of each run
    of neighbouring gaps. Labelling them all would run the labels into each other.
    """
    texts: list[str] = []
    for missing, run in groupby(values, key=lambda value: value is None):
        if missing:
            length = len(list(run))
            texts.extend(
                label if at == (length - 1) // 2 else "" for at in range(length)
            )
    return texts


def _shown(metric: _Metric, variable: str) -> str:
    """The hover text for the metric's value, taken from the named Plotly
    variable."""
    number = f"%{{{variable}:{metric.number_format}}}"
    return f"£{number}" if metric.unit == "£" else f"{number} {metric.unit}"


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
    where = (
        f"{_SOLAR.short_name} %{{y}} {_SOLAR.unit}, "
        f"{_BATTERY.short_name.lower()} %{{x}} {_BATTERY.unit}<br>"
    )
    figure = go.Figure(
        go.Heatmap(
            z=z,
            colorscale=_DIVERGING if metric.signed else _SEQUENTIAL,
            zmid=0.0 if metric.signed else None,
            zmin=None if metric.signed else 0.0,
            zmax=None if metric.signed else top or 1.0,
            colorbar={"title": {"text": metric.unit}},
            hovertemplate=f"{where}{_shown(metric, 'z')}<extra></extra>",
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
        xaxis={"title": {"text": _BATTERY.title}, "type": "category"},
        yaxis={"title": {"text": _SOLAR.title}, "type": "category"},
        template="plotly_white",
        height=500,
    )
    return figure
