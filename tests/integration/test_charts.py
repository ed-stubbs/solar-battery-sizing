from datetime import datetime, timedelta
from typing import Literal

import plotly.graph_objects as go
import pytest

from solar_battery_sizing import (
    DayResult,
    Size,
    SizeResult,
    YearResult,
    cumulative_savings_chart,
    grid_charts,
    heatmaps,
    line_charts,
    power_flows_chart,
)


def result(**changes: float | tuple[float, ...] | None) -> SizeResult:
    values: dict[str, float | tuple[float, ...] | YearResult | None] = {
        "capital_cost_gbp": 0.0,
        "import_cost_gbp": 0.0,
        "export_income_gbp": 0.0,
        "baseline_import_cost_gbp": 0.0,
        "baseline_export_income_gbp": 0.0,
        "yearly_savings_gbp": (0.0,) * 15,
        "annual_saving_gbp": 0.0,
        "net_savings_gbp": 0.0,
        "payback_years": 0.0,
        "npv_gbp": 0.0,
        "irr_per_year": 0.0,
        "year": YearResult(days={}),
    }
    return SizeResult(**(values | changes))  # ty: ignore[invalid-argument-type]  # built by name


# The fields of `SizeResult` that are compared across sizes.
METRIC_NAMES = {
    "capital_cost_gbp",
    "import_cost_gbp",
    "export_income_gbp",
    "annual_saving_gbp",
    "net_savings_gbp",
    "payback_years",
    "npv_gbp",
    "irr_per_year",
}


def size(solar_size_kwp: float, battery_capacity_kwh: float) -> Size:
    return Size(
        solar_size_kwp=solar_size_kwp, battery_capacity_kwh=battery_capacity_kwh
    )


def test_there_is_one_heatmap_per_metric_across_both_sizes() -> None:
    # Each size's capital cost says which size it is.
    grid = {
        size(solar_size_kwp, battery_capacity_kwh): result(
            capital_cost_gbp=10 * solar_size_kwp + battery_capacity_kwh
        )
        for solar_size_kwp in (4.0, 0.0)
        for battery_capacity_kwh in (5.0, 2.0, 0.0)
    }

    figures = heatmaps(grid)

    assert set(figures) == METRIC_NAMES
    trace = figures["capital_cost_gbp"].data[0]
    assert list(trace.x) == [0.0, 2.0, 5.0]
    assert list(trace.y) == [0.0, 4.0]
    assert [list(row) for row in trace.z] == [[0, 2, 5], [40, 42, 45]]


@pytest.mark.parametrize(
    ("metric", "title", "unit"),
    [
        ("capital_cost_gbp", "Capital cost", "£"),
        ("import_cost_gbp", "Import cost, year 1", "£"),
        ("export_income_gbp", "Export income, year 1", "£"),
        ("annual_saving_gbp", "Annual saving, year 1", "£"),
        ("net_savings_gbp", "Net savings over 15 years", "£"),
        ("payback_years", "Payback", "years"),
        ("npv_gbp", "NPV", "£"),
        ("irr_per_year", "IRR", "%"),
    ],
)
def test_each_heatmap_labels_its_metric_axes_and_units(
    metric: str, title: str, unit: str
) -> None:
    figure = heatmaps({size(0.0, 0.0): result()})[metric]

    assert figure.layout.title.text == f"{title} ({unit})"
    assert figure.layout.xaxis.title.text == "Battery capacity (kWh)"
    assert figure.layout.yaxis.title.text == "Solar size (kWp)"


def test_irr_is_shown_as_a_percentage() -> None:
    figure = heatmaps({size(1.0, 0.0): result(irr_per_year=0.07)})["irr_per_year"]

    assert figure.data[0].z[0][0] == pytest.approx(7.0)


@pytest.mark.parametrize(
    ("metric", "reason"),
    [("payback_years", "never pays back"), ("irr_per_year", "no IRR")],
)
def test_a_size_without_the_metric_says_so_and_is_not_drawn_as_zero(
    metric: str, reason: str
) -> None:
    grid = {
        size(1.0, 0.0): result(**{metric: 0.0}),
        size(1.0, 5.0): result(**{metric: None}),
    }

    values, missing = heatmaps(grid)[metric].data

    assert list(values.z[0]) == [0.0, None]
    # A second layer marks only the sizes with no value.
    assert [z is None for z in missing.z[0]] == [True, False]
    # The cell is labelled, and hovering it gives the reason in full.
    assert missing.text[0][1]
    assert reason in missing.hovertemplate


def test_no_size_is_marked_as_best() -> None:
    grid = {
        size(1.0, 0.0): result(npv_gbp=-100.0),
        size(1.0, 5.0): result(npv_gbp=900.0),
    }

    for figure in heatmaps(grid).values():
        assert not figure.layout.annotations
        assert not figure.layout.shapes
        assert {trace.type for trace in figure.data} == {"heatmap"}


@pytest.mark.parametrize(("income_gbp", "top_gbp"), [(0.0, 1.0), (250.0, 250.0)])
def test_the_scale_of_a_metric_that_is_never_negative_starts_at_zero(
    income_gbp: float, top_gbp: float
) -> None:
    grid = {size(1.0, 0.0): result(export_income_gbp=income_gbp)}

    trace = heatmaps(grid)["export_income_gbp"].data[0]

    assert (trace.zmin, trace.zmax) == (0.0, top_gbp)


def numbered_grid() -> dict[Size, SizeResult]:
    """Each size's capital cost says which size it is."""
    return {
        size(solar_size_kwp, battery_capacity_kwh): result(
            capital_cost_gbp=10 * solar_size_kwp + battery_capacity_kwh
        )
        for solar_size_kwp in (4.0, 0.0)
        for battery_capacity_kwh in (5.0, 2.0, 0.0)
    }


def shown_after_choosing(figure: go.Figure, choice: str) -> list[go.Scatter]:
    """The traces left showing once the reader picks a fixed size."""
    (menu,) = figure.layout.updatemenus
    (button,) = [button for button in menu.buttons if button.label == choice]
    visible = button.args[0]["visible"]
    return [trace for trace, shown in zip(figure.data, visible, strict=True) if shown]


@pytest.mark.parametrize(
    ("varying", "choices", "choice", "x", "y"),
    [
        (
            "solar",
            ["Battery 0 kWh", "Battery 2 kWh", "Battery 5 kWh"],
            "Battery 2 kWh",
            [0, 4],
            [2, 42],
        ),
        (
            "battery",
            ["Solar 0 kWp", "Solar 4 kWp"],
            "Solar 4 kWp",
            [0, 2, 5],
            [40, 42, 45],
        ),
    ],
)
def test_the_reader_chooses_the_size_to_hold_fixed(
    varying: Literal["solar", "battery"],
    choices: list[str],
    choice: str,
    x: list[float],
    y: list[float],
) -> None:
    figure = line_charts(numbered_grid(), varying=varying)["capital_cost_gbp"]

    assert [button.label for button in figure.layout.updatemenus[0].buttons] == choices
    line, _ = shown_after_choosing(figure, choice)
    assert list(line.x) == pytest.approx(x)
    assert list(line.y) == pytest.approx(y)


def test_a_line_chart_starts_on_the_smallest_fixed_size() -> None:
    figure = line_charts(numbered_grid(), varying="solar")["capital_cost_gbp"]

    showing = [trace for trace in figure.data if trace.visible is not False]

    assert showing == shown_after_choosing(figure, "Battery 0 kWh")


@pytest.mark.parametrize(
    ("varying", "choice"),
    [("solar", "Battery 2 kWh"), ("battery", "Solar 4 kWp")],
)
def test_a_line_chart_can_start_by_holding_the_chosen_size_fixed(
    varying: Literal["solar", "battery"], choice: str
) -> None:
    figures = line_charts(numbered_grid(), varying=varying, chosen=size(4.0, 2.0))

    for figure in figures.values():
        (menu,) = figure.layout.updatemenus
        # The menu says which size is held.
        assert menu.buttons[menu.active].label == choice
        showing = [trace for trace in figure.data if trace.visible is not False]
        assert showing == shown_after_choosing(figure, choice)


def test_the_chosen_size_is_marked_on_every_heatmap() -> None:
    figures = heatmaps(numbered_grid(), chosen=size(4.0, 2.0))

    for figure in figures.values():
        # On these axes, each cell spans half a unit either side of its index:
        # 2 kWh is the second capacity and 4 kWp the second solar size.
        assert figure.layout.shapes
        for mark in figure.layout.shapes:
            assert (mark.x0, mark.x1, mark.y0, mark.y1) == (0.5, 1.5, 0.5, 1.5)


@pytest.mark.parametrize(
    ("varying", "varying_name", "axis"),
    [
        ("solar", "solar size", "Solar size (kWp)"),
        ("battery", "battery capacity", "Battery capacity (kWh)"),
    ],
)
def test_there_is_a_line_chart_per_metric_labelled_with_its_axes(
    varying: Literal["solar", "battery"], varying_name: str, axis: str
) -> None:
    figures = line_charts({size(0.0, 0.0): result()}, varying=varying)

    assert set(figures) == METRIC_NAMES
    assert figures["npv_gbp"].layout.title.text == f"NPV (£) against {varying_name}"
    assert figures["npv_gbp"].layout.xaxis.title.text == axis
    assert figures["npv_gbp"].layout.yaxis.title.text == "£"


def test_irr_lines_are_percentages() -> None:
    grid = {size(1.0, 0.0): result(irr_per_year=0.07)}

    line, _ = line_charts(grid, varying="solar")["irr_per_year"].data

    assert line.y[0] == pytest.approx(7.0)


@pytest.mark.parametrize(
    ("metric", "label", "reason"),
    [
        ("payback_years", "never", "never pays back"),
        ("irr_per_year", "none", "no IRR"),
    ],
)
def test_a_line_has_a_gap_with_its_reason_where_the_metric_is_missing(
    metric: str, label: str, reason: str
) -> None:
    grid = {
        size(1.0, 0.0): result(**{metric: 0.0}),
        size(2.0, 0.0): result(**{metric: None}),
        size(3.0, 0.0): result(**{metric: 0.0}),
    }

    figure = line_charts(grid, varying="solar")[metric]
    line, missing = figure.data

    assert list(line.y) == pytest.approx([0.0, None, 0.0])
    assert line.connectgaps is False
    # The gap is marked at its size, on an axis of its own so as to read as no value.
    assert list(missing.x) == pytest.approx([2.0])
    assert list(missing.text) == [label]
    assert missing.yaxis == "y2"
    assert figure.layout.yaxis2.visible is False
    assert reason in missing.hovertemplate


def test_no_line_is_marked_as_best() -> None:
    grid = {
        size(1.0, 0.0): result(npv_gbp=-100.0),
        size(2.0, 0.0): result(npv_gbp=900.0),
    }

    for figure in line_charts(grid, varying="solar").values():
        assert not figure.layout.annotations
        assert not figure.layout.shapes
        line, _ = figure.data
        assert isinstance(line.marker.size, int | None)
        assert isinstance(line.marker.color, str | None)


def test_neighbouring_gaps_share_one_label_so_that_labels_do_not_collide() -> None:
    paybacks_years = [None, None, None, 9.0, None]
    grid = {
        size(solar_size_kwp, 0.0): result(payback_years=payback_years)
        for solar_size_kwp, payback_years in enumerate(paybacks_years)
    }

    _, missing = line_charts(grid, varying="solar")["payback_years"].data

    # Every gap is still marked, and can be hovered for its reason.
    assert list(missing.x) == pytest.approx([0, 1, 2, 4])
    assert list(missing.text) == ["", "never", "", "never"]


def test_cumulative_savings_build_up_year_by_year_against_the_capital_cost() -> None:
    figure = cumulative_savings_chart(
        result(capital_cost_gbp=250.0, yearly_savings_gbp=(100.0, 110.0, 120.0))
    )

    savings, cost = figure.data
    # From nothing at the start, so that the lines cross at the payback.
    assert list(savings.x) == [0, 1, 2, 3]
    assert list(savings.y) == pytest.approx([0, 100, 210, 330])
    assert list(cost.x) == [0, 1, 2, 3]
    assert list(cost.y) == [250] * 4
    assert (savings.name, cost.name) == ("Cumulative savings", "Capital cost")
    assert figure.layout.xaxis.title.text == "Year"
    assert figure.layout.yaxis.title.text == "£"


def every_step(value: float) -> tuple[float, ...]:
    return (value,) * 48


def day_of_flows() -> DayResult:
    """The same flows in every half hour. With 3.75 kW generated, 0.75 kW of it
    goes unused.
    """
    return DayResult(
        import_cost_gbp=0.0,
        export_income_gbp=0.0,
        grid_import_kw=every_step(1.5),
        grid_export_kw=every_step(0.5),
        solar_used_kw=every_step(2.5),
        charge_kw=every_step(0.75),
        discharge_kw=every_step(0.5),
        ev_charge_kw=every_step(1.75),
        stored_kwh=(*[1.0] * 47, 3.0),
    )


def flows_figure() -> go.Figure:
    return power_flows_chart(
        day_of_flows(),
        solar_kw=every_step(3.75),
        load_kw=every_step(2.0),
        import_price_gbp_per_kwh=(*[0.09] * 14, *[0.25] * 34),
    )


def half_hours(count: int) -> list[datetime]:
    """The times from one midnight, half an hour apart."""
    return [datetime(2000, 1, 1) + timedelta(minutes=30 * at) for at in range(count)]


def test_power_flows_stack_sources_above_zero_and_uses_below() -> None:
    bars = [trace for trace in flows_figure().data if trace.type == "bar"]

    # Solar is all that is generated, whether or not anything takes it.
    every_step_kw = {
        "Solar": 3.75,
        "Battery discharge": 0.5,
        "Grid import": 1.5,
        "Home": -2.0,
        "EV": -1.75,
        "Battery charge": -0.75,
        "Export": -0.5,
        "Unused solar": -0.75,
    }
    assert [bar.name for bar in bars] == list(every_step_kw)
    for bar in bars:
        assert list(bar.y) == pytest.approx([every_step_kw[bar.name]] * 48)
    for bar in bars:
        # Each bar spans its own half hour.
        assert list(bar.x) == half_hours(48)
        assert (bar.offset, bar.width) == (0, 30 * 60 * 1000)
    assert flows_figure().layout.barmode == "relative"


def test_charge_level_and_import_price_share_the_time_axis_below() -> None:
    figure = flows_figure()

    traces = {trace.name: trace for trace in figure.data}
    level, price = traces["Charge level"], traces["Import price"]
    # The day repeats, so it starts at the level that it ends at.
    assert list(level.x) == half_hours(49)
    assert list(level.y) == pytest.approx([3.0, *[1.0] * 47, 3.0])
    # Each price holds until the next half hour.
    assert list(price.x) == half_hours(49)
    assert list(price.y) == pytest.approx([*[0.09] * 14, *[0.25] * 35])
    assert price.line.shape == "hv"
    # One time axis serves both panels, so that hovering reads them together.
    assert {trace.xaxis for trace in figure.data} == {None}
    assert figure.layout.hoversubplots == "axis"
    # The two share the lower panel, on an axis each.
    assert (traces["Home"].yaxis, level.yaxis, price.yaxis) == (None, "y2", "y3")
    assert figure.layout.yaxis2.domain[1] < figure.layout.yaxis.domain[0]
    assert figure.layout.yaxis3.overlaying == "y2"
    titles = [axis.title.text for axis in figure.select_yaxes()]
    assert titles == ["Power (kW)", "Charge level (kWh)", "Import price (£/kWh)"]


def test_the_charts_of_a_grid_put_the_most_important_first() -> None:
    sections = grid_charts(numbered_grid())

    def shown_as(figure: go.Figure) -> str:
        """A heatmap by its title, and a line chart by what it is against too."""
        return figure.layout.title.text

    assert [
        (
            section.heading,
            [[shown_as(figure) for figure in row] for row in section.rows],
        )
        for section in sections
    ] == [
        ("Is it worth it?", [["NPV (£)"], ["Payback (years)"]]),
        (
            "What you pay and get back",
            [["Capital cost (£)"], ["Annual saving, year 1 (£)"]],
        ),
        ("Other measures of return", [["IRR (%)"], ["Net savings over 15 years (£)"]]),
        (
            "How each size matters",
            [
                pair("NPV (£)"),
                pair("Payback (years)"),
                pair("Annual saving, year 1 (£)"),
            ],
        ),
        (
            "Appendix",
            [
                ["Import cost, year 1 (£)"],
                ["Export income, year 1 (£)"],
                pair("Capital cost (£)"),
                pair("IRR (%)"),
                pair("Net savings over 15 years (£)"),
                pair("Import cost, year 1 (£)"),
                pair("Export income, year 1 (£)"),
            ],
        ),
    ]


def pair(title: str) -> list[str]:
    """The titles of a metric's two line charts, side by side."""
    return [f"{title} against solar size", f"{title} against battery capacity"]


def test_the_charts_of_a_grid_show_the_chosen_size() -> None:
    sections = grid_charts(numbered_grid(), chosen=size(4.0, 2.0))

    for section in sections:
        for row in section.rows:
            for figure in row:
                if figure.layout.updatemenus:
                    (menu,) = figure.layout.updatemenus
                    assert menu.buttons[menu.active].label in {
                        "Battery 2 kWh",
                        "Solar 4 kWp",
                    }
                else:
                    assert figure.layout.shapes


@pytest.mark.parametrize(("years", "over"), [(1, "over 1 year"), (10, "over 10 years")])
def test_net_savings_charts_say_how_many_years_they_count(
    years: int, over: str
) -> None:
    grid = {size(1.0, 0.0): result(yearly_savings_gbp=(0.0,) * years)}

    heatmap = heatmaps(grid)["net_savings_gbp"]
    line = line_charts(grid, varying="solar")["net_savings_gbp"]

    assert heatmap.layout.title.text == f"Net savings {over} (£)"
    assert line.layout.title.text == f"Net savings {over} (£) against solar size"
