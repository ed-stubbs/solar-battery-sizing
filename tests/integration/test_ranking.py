"""The report's ranking table, used in a real browser."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from solar_battery_sizing.ranking import ranking_table
from solar_battery_sizing.report import main
from solar_battery_sizing.study import CostRates, study_grid

# With the default prices, these sizes cost: (0, 5) £3,500, (2, 0) £2,000,
# (2, 5) £5,500, (4, 0) £3,000 and (4, 5) £6,500, as (solar, battery).
SMALL_GRID = ["--solar-kwp", "0", "2", "4", "--battery-kwh", "0", "5"]
NPV_HEADER = "NPV (£)"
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


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def report(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("report") / "report.html"
    main([str(path), *SMALL_GRID])
    return path


@pytest.fixture
def page(browser: Browser, report: Path) -> Iterator[Page]:
    context = browser.new_context(offline=True)
    page = context.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(report.as_uri())
    yield page
    context.close()
    assert errors == []


def column(page: Page, header: str) -> list[str]:
    table = page.get_by_role("table", name="Ranked sizes")
    headers = table.get_by_role("columnheader").all_inner_texts()
    at = headers.index(header)
    return [
        row.get_by_role("cell").nth(at).inner_text()
        for row in table.locator("tbody tr").all()
    ]


def sizes(page: Page) -> list[tuple[int, int]]:
    """The sizes listed, as (solar, battery), top first."""
    return [
        (int(solar), int(battery))
        for solar, battery in zip(
            column(page, "Solar size (kWp)"),
            column(page, "Battery capacity (kWh)"),
            strict=True,
        )
    ]


def rank_by(page: Page, name: str) -> None:
    page.get_by_label("Ranked by").select_option(label=name)


def add_limit(page: Page, name: str, comparison: str, value: str) -> None:
    page.get_by_role("button", name="Add a limit").click()
    limit = page.get_by_role("group", name="Limit").last
    limit.get_by_label("Held").select_option(label=name)
    limit.get_by_label("Comparison").select_option(label=comparison)
    limit.get_by_label("Value").fill(value)


def money(text: str) -> float:
    return float(text.replace("£", "").replace(",", "").replace("\u2212", "-"))


def test_it_starts_ranked_by_npv_without_the_empty_size(page: Page) -> None:
    npvs = [money(text) for text in column(page, NPV_HEADER)]

    assert npvs == sorted(npvs, reverse=True)
    assert sorted(sizes(page)) == [(0, 5), (2, 0), (2, 5), (4, 0), (4, 5)]


def test_a_cost_ranks_cheapest_first_and_the_order_can_be_reversed(
    page: Page,
) -> None:
    rank_by(page, "Capital cost")

    assert sizes(page) == [(2, 0), (4, 0), (0, 5), (2, 5), (4, 5)]

    page.get_by_label("Order").select_option(label="highest first")

    assert sizes(page) == [(4, 5), (2, 5), (0, 5), (4, 0), (2, 0)]


def test_every_limit_holds_at_once(page: Page) -> None:
    rank_by(page, "Annual saving, year 1")
    add_limit(page, "Solar size", "at most", "2")
    add_limit(page, "Battery capacity", "at least", "5")

    assert sizes(page) == [(2, 5), (0, 5)]
    expect(page.get_by_text("2 of 5 sizes meet the limits")).to_be_visible()


def test_a_limit_can_be_removed_and_a_blank_one_does_nothing(page: Page) -> None:
    add_limit(page, "Capital cost", "at most", "3000")

    assert sorted(sizes(page)) == [(2, 0), (4, 0)]

    page.get_by_role("group", name="Limit").last.get_by_label("Value").fill("")

    assert len(sizes(page)) == 5

    add_limit(page, "Capital cost", "at most", "2000")
    page.get_by_role("button", name="Remove limit").last.click()

    assert len(sizes(page)) == 5


def test_it_says_when_no_size_meets_the_limits(page: Page) -> None:
    add_limit(page, "Capital cost", "at most", "1")

    assert sizes(page) == []
    expect(page.get_by_text("No size meets the limits")).to_be_visible()


def test_only_the_top_few_are_listed(browser: Browser, tmp_path: Path) -> None:
    path = tmp_path / "report.html"
    main([str(path), "--solar-kwp", "1", "2", "3", "--battery-kwh", "1", "2"])
    page = browser.new_page()
    page.goto(path.as_uri())

    page.get_by_label("Show top").select_option(label="5")

    assert len(sizes(page)) == 5
    expect(page.get_by_text("6 of 6 sizes meet the limits")).to_be_visible()
    page.close()


def test_a_size_with_no_value_ranks_last_and_meets_no_limit(
    browser: Browser, tmp_path: Path
) -> None:
    # A battery this dear never pays back.
    grid = study_grid(
        solar_sizes_kwp=[0, 4],
        battery_capacities_kwh=[0, 5],
        cost_rates=CostRates(battery_install_gbp=100_000),
    )
    path = tmp_path / "table.html"
    path.write_text(
        f'<!DOCTYPE html><meta charset="utf-8">{ranking_table(grid)}',
        encoding="utf-8",
    )
    page = browser.new_page()
    page.goto(path.as_uri())
    rank_by(page, "Payback")

    for order in ("lowest first", "highest first"):
        page.get_by_label("Order").select_option(label=order)
        assert column(page, "Payback (years)")[1:] == ["never", "never"]

    add_limit(page, "Payback", "at least", "0")

    assert sizes(page) == [(4, 0)]
    page.close()


def test_the_columns_keep_their_order_whatever_the_ranking(page: Page) -> None:
    headers = page.get_by_role("columnheader")

    expect(headers).to_have_text(HEADERS)

    rank_by(page, "Payback")

    expect(headers).to_have_text(HEADERS)
