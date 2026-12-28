"""The app's ranking table, driven through Streamlit on grids small enough to
check by hand.
"""

from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Selectbox

# With the default prices, these sizes cost: (0, 5) £3,500, (2, 0) £2,000,
# (2, 5) £5,500, (4, 0) £3,000 and (4, 5) £6,500, as (solar, battery).
SOLAR_KWP = [0, 2, 4]
BATTERY_KWH = [0, 5]
NPV = "NPV (£)"
HEADERS = [
    "Solar size (kWp)",
    "Battery capacity (kWh)",
    "Capital cost (£)",
    "Import cost, year 1 (£)",
    "Export income, year 1 (£)",
    "Annual saving, year 1 (£)",
    "Net savings (£)",
    "Payback (years)",
    "NPV (£)",
    "IRR (%)",
]


def _page(
    solar_kwp: list[float], battery_kwh: list[float], battery_install_gbp: float
) -> None:
    # Streamlit runs this function's source on its own, so it imports what it uses.
    from solar_battery_sizing.ranking_view import show_ranking
    from solar_battery_sizing.study import CostRates, study_grid

    show_ranking(
        study_grid(
            solar_sizes_kwp=solar_kwp,
            battery_capacities_kwh=battery_kwh,
            cost_rates=CostRates(battery_install_gbp=battery_install_gbp),
        )
    )


def run_table(
    solar_kwp: list[int] = SOLAR_KWP,
    battery_kwh: list[int] = BATTERY_KWH,
    battery_install_gbp: float = 1500,
) -> AppTest:
    # The first solve builds the model, which can take a while.
    return AppTest.from_function(
        _page,
        args=(solar_kwp, battery_kwh, battery_install_gbp),
        default_timeout=60,
    ).run()


def column(app: AppTest, header: str) -> list[str]:
    assert not app.exception
    return list(app.table[0].value[header]) if app.table else []


def sizes(app: AppTest) -> list[tuple[int, int]]:
    """The sizes listed, as (solar, battery), top first."""
    return [
        (int(solar), int(battery))
        for solar, battery in zip(
            column(app, "Solar size (kWp)"),
            column(app, "Battery capacity (kWh)"),
            strict=True,
        )
    ]


def menus(app: AppTest, label: str) -> list[Selectbox]:
    return [menu for menu in app.selectbox if menu.label == label]


def choose(app: AppTest, label: str, option: str) -> AppTest:
    """Pick an option, as written, from the last menu with the label."""
    menu = menus(app, label)[-1]
    menu.select_index(menu.options.index(option))
    return app.run()


def press(app: AppTest, label: str) -> AppTest:
    """Press the last button with the label."""
    [b for b in app.button if b.label == label][-1].click()
    return app.run()


def type_value(app: AppTest, value: float | None) -> AppTest:
    app.number_input[-1].set_value(value)
    return app.run()


def add_limit(app: AppTest, name: str, comparison: str, value: float) -> AppTest:
    press(app, "Add a limit")
    choose(app, "Held", name)
    choose(app, "Comparison", comparison)
    return type_value(app, value)


def money(text: str) -> float:
    return float(text.replace("£", "").replace(",", ""))


def written(app: AppTest) -> list[str]:
    return [caption.value for caption in app.caption]


def test_it_starts_with_the_top_10_by_npv_without_the_empty_size() -> None:
    app = run_table()

    assert [menus(app, label)[0].value for label in ("Show top", "Ranked by")] == [
        10,
        "npv_gbp",
    ]
    npvs = [money(text) for text in column(app, NPV)]
    assert npvs == sorted(npvs, reverse=True)
    assert sorted(sizes(app)) == [(0, 5), (2, 0), (2, 5), (4, 0), (4, 5)]


def test_a_cost_ranks_cheapest_first_and_the_order_can_be_reversed() -> None:
    app = choose(run_table(), "Ranked by", "Capital cost")

    assert sizes(app) == [(2, 0), (4, 0), (0, 5), (2, 5), (4, 5)]
    assert column(app, "Capital cost (£)")[0] == "£2,000"

    choose(app, "Order", "highest first")

    assert sizes(app) == [(4, 5), (2, 5), (0, 5), (4, 0), (2, 0)]


def test_every_limit_holds_at_once() -> None:
    app = choose(run_table(), "Ranked by", "Annual saving, year 1")

    add_limit(app, "Solar size", "at most", 2)
    add_limit(app, "Battery capacity", "at least", 5)

    assert sizes(app) == [(2, 5), (0, 5)]
    assert "2 of 5 sizes meet the limits" in written(app)


def test_a_limit_can_be_removed_and_a_blank_one_does_nothing() -> None:
    app = add_limit(run_table(), "Capital cost", "at most", 3000)

    assert sorted(sizes(app)) == [(2, 0), (4, 0)]

    type_value(app, None)

    assert len(sizes(app)) == 5

    add_limit(app, "Capital cost", "at most", 2000)
    press(app, "Remove limit")

    assert len(sizes(app)) == 5


def test_it_says_when_no_size_meets_the_limits() -> None:
    app = add_limit(run_table(), "Capital cost", "at most", 1)

    assert sizes(app) == []
    assert "No size meets the limits" in written(app)


def test_only_the_top_few_are_listed() -> None:
    app = run_table([1, 2, 3], [1, 2])

    choose(app, "Show top", "5")

    assert len(sizes(app)) == 5
    assert "6 of 6 sizes meet the limits" in written(app)


def test_a_size_with_no_value_ranks_last_and_meets_no_limit() -> None:
    # A battery this dear never pays back.
    app = run_table([0, 4], [0, 5], battery_install_gbp=100_000)
    choose(app, "Ranked by", "Payback")

    for order in ("lowest first", "highest first"):
        choose(app, "Order", order)
        assert column(app, "Payback (years)")[1:] == ["never", "never"]
    # Money lost is written with its sign ahead of the pound.
    assert any(text.startswith("-£") for text in column(app, NPV))

    add_limit(app, "Payback", "at least", 0)

    assert sizes(app) == [(4, 0)]


def test_the_columns_keep_their_order_whatever_the_ranking() -> None:
    app = run_table()

    assert list(app.table[0].value.columns) == HEADERS

    choose(app, "Ranked by", "Payback")

    assert list(app.table[0].value.columns) == HEADERS
    assert float(column(app, "Payback (years)")[0]) > 0
    assert column(app, "IRR (%)")[0] != ""
