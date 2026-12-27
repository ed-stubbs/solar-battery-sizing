import pytest

from solar_battery_sizing import Size, SizeResult, heatmaps


def result(**changes: float | None) -> SizeResult:
    values: dict[str, float | None] = {
        "capital_cost_gbp": 0.0,
        "import_cost_gbp": 0.0,
        "export_income_gbp": 0.0,
        "annual_saving_gbp": 0.0,
        "net_savings_gbp": 0.0,
        "payback_years": 0.0,
        "npv_gbp": 0.0,
        "irr_per_year": 0.0,
    }
    return SizeResult(**(values | changes))  # ty: ignore[invalid-argument-type]  # built by name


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

    assert set(figures) == set(SizeResult.__dataclass_fields__)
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
        ("net_savings_gbp", "Net savings", "£"),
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
