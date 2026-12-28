"""Plotly figures of a design study and of a day of the model. They write nothing,
so any front end can use them.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import accumulate, groupby
from typing import Literal

import plotly.graph_objects as go

from solar_battery_sizing.metrics import METRICS, Metric
from solar_battery_sizing.model import STEP_HOURS, STEPS_PER_DAY, DayResult
from solar_battery_sizing.study import Size, SizeResult

# One hue, light to dark, for how much of something there is.
_SEQUENTIAL = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#0e3d7e"]
# Red below zero and blue above, grey at zero.
_DIVERGING = ["#a82a2b", "#ec4647", "#efefef", "#338ced", "#0e3d7e"]
_MISSING = "#8c8c8c"
_LINE = "#2370cd"
# One colour for each part of the home, whichever way its power flows.
_SOLAR_COLOUR = "#f2a600"
_BATTERY_COLOUR = "#00b894"
_GRID_COLOUR = "#257de0"
_HOME_COLOUR = "#f47230"
_EV_COLOUR = "#6a4ce2"
_PRICE_COLOUR = "#52514e"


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


@dataclass(frozen=True)
class Section:
    """Charts under one heading, in rows to be read from the top. The charts of a
    row belong side by side.
    """

    heading: str
    rows: tuple[tuple[go.Figure, ...], ...]


def grid_charts(
    grid: Mapping[Size, SizeResult], *, chosen: Size | None = None
) -> tuple[Section, ...]:
    """Every chart of a grid of sizes, in sections that put the most important
    first. A size chosen by the reader is shown as `heatmaps` and `line_charts`
    show it.
    """
    maps = heatmaps(grid, chosen=chosen)
    against_solar = line_charts(grid, varying="solar", chosen=chosen)
    against_battery = line_charts(grid, varying="battery", chosen=chosen)

    def alone(*names: str) -> tuple[tuple[go.Figure, ...], ...]:
        return tuple((maps[name],) for name in names)

    def paired(*names: str) -> tuple[tuple[go.Figure, ...], ...]:
        return tuple((against_solar[name], against_battery[name]) for name in names)

    return (
        Section("Is it worth it?", alone("npv_gbp", "payback_years")),
        Section(
            "What you pay and get back",
            alone("capital_cost_gbp", "annual_saving_gbp"),
        ),
        Section("Other measures of return", alone("irr_per_year", "net_savings_gbp")),
        Section(
            "How each size matters",
            paired("npv_gbp", "payback_years", "annual_saving_gbp"),
        ),
        Section(
            "Appendix",
            alone("import_cost_gbp", "export_income_gbp")
            + paired(
                "capital_cost_gbp",
                "irr_per_year",
                "net_savings_gbp",
                "import_cost_gbp",
                "export_income_gbp",
            ),
        ),
    )


def heatmaps(
    grid: Mapping[Size, SizeResult], *, chosen: Size | None = None
) -> dict[str, go.Figure]:
    """One heatmap for each metric across both sizes, keyed by the name of the
    metric in `SizeResult`. The chosen size, which must be in the grid, is
    outlined.
    """
    return {name: _heatmap(grid, metric, chosen) for name, metric in METRICS.items()}


def line_charts(
    grid: Mapping[Size, SizeResult],
    *,
    varying: Literal["solar", "battery"],
    chosen: Size | None = None,
) -> dict[str, go.Figure]:
    """One line chart for each metric against the varying size, keyed by the name
    of the metric in `SizeResult`. A menu on each chooses the other size, which is
    held fixed. It starts at that of the chosen size, which must be in the grid,
    or else at its smallest.
    """
    along, fixed = (_SOLAR, _BATTERY) if varying == "solar" else (_BATTERY, _SOLAR)
    held = None if chosen is None else fixed.value(chosen)
    return {
        name: _line_chart(grid, metric, along=along, fixed=fixed, held=held)
        for name, metric in METRICS.items()
    }


def cumulative_savings_chart(result: SizeResult) -> go.Figure:
    """One size's savings added up year by year, against its capital cost.

    The savings start at nothing in year 0, so the two lines cross at the payback.
    """
    cumulative_gbp = list(accumulate(result.yearly_savings_gbp, initial=0.0))
    years = list(range(len(cumulative_gbp)))
    hover = "Year %{x}<br>£%{y:,.0f}"
    figure = go.Figure(
        [
            go.Scatter(
                x=years,
                y=cumulative_gbp,
                name="Cumulative savings",
                mode="lines+markers",
                line={"color": _LINE},
                hovertemplate=hover,
            ),
            go.Scatter(
                x=years,
                y=[result.capital_cost_gbp] * len(years),
                name="Capital cost",
                mode="lines",
                line={"color": _MISSING, "dash": "dash"},
                hovertemplate=hover,
            ),
        ]
    )
    figure.update_layout(
        title={"text": "Cumulative savings against capital cost"},
        xaxis={"title": {"text": "Year"}, "dtick": 1},
        yaxis={"title": {"text": "£"}, "rangemode": "tozero"},
        legend={"orientation": "h", "x": 0, "y": 1, "yanchor": "bottom"},
        hovermode="x unified",
        template="plotly_white",
        height=450,
    )
    return figure


def power_flows_chart(
    day: DayResult,
    *,
    solar_kw: Sequence[float],
    load_kw: Sequence[float],
    import_price_gbp_per_kwh: Sequence[float],
) -> go.Figure:
    """One day's power flows in two panels that share the time of day.

    The top one stacks where power comes from above zero and where it goes below.
    The bottom one shows the battery's charge level, with the import price on a
    second axis. The solar generation, load and prices are those the day was solved
    with. Generation that the day does not use or export is shown as unused.
    """
    # Only the time of day is shown, so any date does.
    midnight = datetime(2000, 1, 1)
    step_length = timedelta(hours=STEP_HOURS)
    edges = [midnight + step_length * step for step in range(STEPS_PER_DAY + 1)]
    unused_kw = [
        # Never below zero: the solver can be out by a rounding error.
        max(generated - used - exported, 0.0)
        for generated, used, exported in zip(
            solar_kw, day.solar_used_kw, day.grid_export_kw, strict=True
        )
    ]
    # In stacking order, outwards from zero.
    sources = (
        ("Solar", solar_kw, _SOLAR_COLOUR),
        ("Battery discharge", day.discharge_kw, _BATTERY_COLOUR),
        ("Grid import", day.grid_import_kw, _GRID_COLOUR),
    )
    uses = (
        ("Home", load_kw, _HOME_COLOUR),
        ("EV", day.ev_charge_kw, _EV_COLOUR),
        ("Battery charge", day.charge_kw, _BATTERY_COLOUR),
        ("Export", day.grid_export_kw, _GRID_COLOUR),
        ("Unused solar", unused_kw, _SOLAR_COLOUR),
    )
    figure = go.Figure()
    for flows, sign in ((sources, 1), (uses, -1)):
        for name, power_kw, colour in flows:
            figure.add_bar(
                x=edges[:-1],
                y=[sign * kw for kw in power_kw],
                name=name,
                offset=0,
                width=step_length / timedelta(milliseconds=1),
                # No outline: the template's is white, which glares on a dark page.
                marker={"color": colour, "line": {"width": 0}},
                # Without the sign: the name says which way the power flows.
                customdata=list(power_kw),
                hovertemplate="%{customdata:.2f} kW",
            )
    # Faded, to set it apart from the solar above that is all generation.
    figure.update_traces(opacity=0.4, selector={"name": "Unused solar"})
    figure.add_scatter(
        x=edges,
        # The levels are at the end of each step, and the day repeats.
        y=[day.stored_kwh[-1], *day.stored_kwh],
        name="Charge level",
        mode="lines",
        line={"color": _BATTERY_COLOUR},
        hovertemplate="%{y:.2f} kWh",
        yaxis="y2",
    )
    figure.add_scatter(
        x=edges,
        # The last price is repeated, to draw it through the last step.
        y=[*import_price_gbp_per_kwh, import_price_gbp_per_kwh[-1]],
        name="Import price",
        mode="lines",
        line={"color": _PRICE_COLOUR, "shape": "hv", "dash": "dot"},
        hovertemplate="£%{y:.3f} per kWh",
        yaxis="y3",
    )
    figure.update_layout(
        title={"text": "Power flows over a day"},
        # One time axis for both panels, so that hovering can read them together.
        xaxis={
            "anchor": "y2",
            "title": {"text": "Time of day"},
            "tickformat": "%H:%M",
            "hoverformat": "%H:%M",
        },
        yaxis={"domain": [0.42, 1], "title": {"text": "Power (kW)"}},
        yaxis2={
            "domain": [0, 0.34],
            "title": {"text": "Charge level (kWh)"},
            "rangemode": "tozero",
        },
        yaxis3={
            "overlaying": "y2",
            "side": "right",
            "title": {"text": "Import price (£/kWh)"},
            "rangemode": "tozero",
            "showgrid": False,
        },
        barmode="relative",
        # Below the chart: it wraps onto several lines, which would cover the title.
        legend={"orientation": "h", "x": 0, "y": -0.12, "yanchor": "top"},
        hovermode="x unified",
        # Show both panels' values at the time hovered over.
        hoversubplots="axis",
        template="plotly_white",
        height=650,
    )
    return figure


def _line_chart(
    grid: Mapping[Size, SizeResult],
    metric: Metric,
    *,
    along: _Axis,
    fixed: _Axis,
    held: float | None,
) -> go.Figure:
    fixed_sizes = sorted({fixed.value(size) for size in grid})
    start = 0 if held is None else fixed_sizes.index(held)
    traces = [
        _line_and_gaps(
            grid,
            metric,
            along=along,
            sizes=sorted(
                (size for size in grid if fixed.value(size) == fixed_size),
                key=along.value,
            ),
            visible=index == start,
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
        title={"text": f"{_heading(grid, metric)} against {along.name}"},
        xaxis={"title": {"text": along.title}},
        yaxis={"title": {"text": metric.unit}, "rangemode": "tozero"},
        yaxis2={"overlaying": "y", "range": [0, 1], "visible": False},
        updatemenus=[
            {
                "buttons": buttons,
                "active": start,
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
    metric: Metric,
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


def _heading(grid: Mapping[Size, SizeResult], metric: Metric) -> str:
    """What a chart of the metric is headed: its name, the years it is a total
    over, if it is one, and its unit.
    """
    over = ""
    if metric.over_horizon:
        # Every size of a grid is projected over the same horizon.
        years = len(next(iter(grid.values())).yearly_savings_gbp)
        over = f" over {years} {'year' if years == 1 else 'years'}"
    return f"{metric.title}{over} ({metric.unit})"


def _shown(metric: Metric, variable: str) -> str:
    """The hover text for the metric's value, taken from the named Plotly
    variable."""
    number = f"%{{{variable}:{metric.number_format}}}"
    return f"£{number}" if metric.unit == "£" else f"{number} {metric.unit}"


def _heatmap(
    grid: Mapping[Size, SizeResult], metric: Metric, chosen: Size | None
) -> go.Figure:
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
        title={"text": _heading(grid, metric)},
        xaxis={"title": {"text": _BATTERY.title}, "type": "category"},
        yaxis={"title": {"text": _SOLAR.title}, "type": "category"},
        template="plotly_white",
        height=500,
    )
    if chosen is not None:
        column = battery_capacities_kwh.index(chosen.battery_capacity_kwh)
        row = solar_sizes_kwp.index(chosen.solar_size_kwp)
        # A dark line inside a light one stands out from any colour of cell.
        for colour, width in (("#ffffff", 5), ("#000000", 2)):
            figure.add_shape(
                type="rect",
                x0=column - 0.5,
                x1=column + 0.5,
                y0=row - 0.5,
                y1=row + 0.5,
                line={"color": colour, "width": width},
            )
    return figure
