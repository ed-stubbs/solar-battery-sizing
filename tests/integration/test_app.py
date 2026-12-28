import json
import socket
import subprocess
import sys
from datetime import time
from itertools import accumulate
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from streamlit.testing.v1 import AppTest
from streamlit.testing.v1.element_tree import Slider

import solar_battery_sizing
from solar_battery_sizing import (
    EvCharging,
    Export,
    Home,
    Period,
    Projection,
    Season,
    Size,
    SizeResult,
    annual_load_kwh,
    import_prices,
    read_profiles,
    study_size,
    with_annual_load_kwh,
)

APP = Path(solar_battery_sizing.__file__).with_name("app.py")


def run_app() -> AppTest:
    # The first solve builds the model, which can take a while.
    return AppTest.from_file(str(APP), default_timeout=60).run()


def shown(app: AppTest) -> dict[str, str]:
    """The money figures on the page, as written, by their labels."""
    assert not app.exception
    return {metric.label: metric.value for metric in app.metric}


def sliders(app: AppTest) -> dict[str, Slider]:
    return {slider.label: slider for slider in app.sidebar.slider}


def slider_values(app: AppTest) -> dict[str, object]:
    return {label: slider.value for label, slider in sliders(app).items()}


def test_the_app_starts_at_4_kwp_of_solar_and_a_13_kwh_battery() -> None:
    app = run_app()

    solar, battery = sliders(app)["Solar (kWp)"], sliders(app)["Battery (kWh)"]
    assert (solar.min, solar.max, solar.step, solar.value) == (0, 10, 1, 4)
    assert (battery.min, battery.max, battery.step, battery.value) == (0, 30, 1, 13)
    assert shown(app)["Capital cost"] == "£9,700"  # 1000 + 4*500 + 1500 + 13*400


def set_size(app: AppTest, *, solar_kwp: int, battery_kwh: int) -> AppTest:
    sliders(app)["Solar (kWp)"].set_value(solar_kwp)
    sliders(app)["Battery (kWh)"].set_value(battery_kwh)
    return app.run()


def test_every_metric_in_the_design_study_is_shown_for_the_size() -> None:
    # The study's own tests check the figures; this checks each reaches the page.
    result = study_size(Size(solar_size_kwp=4, battery_capacity_kwh=13))
    assert result.payback_years is not None
    assert result.irr_per_year is not None

    assert shown(run_app()) == {
        "Capital cost": "£9,700",
        "Import cost, year 1": f"£{result.import_cost_gbp:,.0f}",
        "Export income, year 1": "£0",
        "Annual saving, year 1": f"£{result.annual_saving_gbp:,.0f}",
        "Net savings": f"£{result.net_savings_gbp:,.0f}",
        "Payback (years)": f"{result.payback_years:.1f}",
        "NPV": f"£{result.npv_gbp:,.0f}",
        "IRR": f"{100 * result.irr_per_year:.1f}%",
    }


def test_changing_the_size_solves_again() -> None:
    app = run_app()
    before = shown(app)

    after = shown(set_size(app, solar_kwp=2, battery_kwh=0))

    assert after["Capital cost"] == "£2,000"
    assert after["Annual saving, year 1"] != before["Annual saving, year 1"]


def test_a_size_that_never_pays_back_says_so() -> None:
    # Priced far above anything the home could save by it.
    app = set_inputs(run_app(), {"Solar rate (£/kWp)": 10_000.0})

    assert shown(app)["Payback (years)"] == "Never"
    assert "Never pays back within the horizon" in [c.value for c in app.caption]
    # Money lost is written with its sign ahead of the pound.
    assert shown(app)["NPV"].startswith("-£")


def test_a_size_with_no_irr_says_so() -> None:
    app = set_size(run_app(), solar_kwp=0, battery_kwh=0)

    assert shown(app)["IRR"] == "None"
    reasons = [c.value for c in app.caption]
    assert "No IRR: nothing spent or nothing saved" in reasons
    assert shown(app)["Annual saving, year 1"] == "£0"


def comparison(app: AppTest) -> dict[str, dict[str, str]]:
    """The table comparing the size with the baseline, by column then row."""
    assert not app.exception
    return app.table[0].value.to_dict()


def test_year_1_figures_sit_next_to_the_baselines_with_the_saving() -> None:
    result = study_size(Size(solar_size_kwp=4, battery_capacity_kwh=13))

    app = run_app()

    assert comparison(app) == {
        "This size": {
            "Import cost": f"£{result.import_cost_gbp:,.0f}",
            "Export income": "£0",
            "Bill": f"£{result.bill_gbp:,.0f}",
        },
        "Baseline": {
            "Import cost": f"£{result.baseline_import_cost_gbp:,.0f}",
            "Export income": "£0",
            "Bill": f"£{result.baseline_bill_gbp:,.0f}",
        },
    }
    saving = f"Annual saving: £{result.annual_saving_gbp:,.0f}"
    assert saving in [m.value for m in app.markdown]


def test_the_baseline_stays_put_when_the_size_changes() -> None:
    app = run_app()
    before = comparison(app)

    after = comparison(set_size(app, solar_kwp=2, battery_kwh=0))

    assert after["Baseline"] == before["Baseline"]
    assert after["This size"] != before["This size"]


def chart(app: AppTest, title: str) -> dict[str, list[float]]:
    """The values of each series on the chart with that title, by its name."""
    assert not app.exception
    figures = [json.loads(element.proto.spec) for element in app.get("plotly_chart")]
    (figure,) = [f for f in figures if f["layout"]["title"]["text"] == title]
    return {trace["name"]: trace["y"] for trace in figure["data"]}


def savings_chart(app: AppTest) -> dict[str, list[float]]:
    return chart(app, "Cumulative savings against capital cost")


# The series on the power flows chart that are not flows.
NOT_FLOWS = ("Charge level", "Import price")


def flows_chart(app: AppTest) -> dict[str, list[float]]:
    return chart(app, "Power flows over a day")


def test_cumulative_savings_are_charted_against_the_capital_cost() -> None:
    result = study_size(Size(solar_size_kwp=4, battery_capacity_kwh=13))

    lines = savings_chart(run_app())

    assert lines["Capital cost"] == [9700] * 16
    assert lines["Cumulative savings"] == pytest.approx(
        list(accumulate(result.yearly_savings_gbp, initial=0))
    )


def test_reset_to_defaults_restores_the_starting_sizes_and_results() -> None:
    app = run_app()
    before = shown(app)
    set_size(app, solar_kwp=9, battery_kwh=12)

    app.sidebar.button[0].click().run()

    assert slider_values(app) == {
        "Solar (kWp)": 4,
        "Battery (kWh)": 13,
        "Horizon (years)": 15,
    }
    assert shown(app) == before


def free_port() -> int:
    with socket.socket() as listener:
        listener.bind(("localhost", 0))
        return listener.getsockname()[1]


def test_the_command_starts_the_app() -> None:
    port = free_port()
    command = Path(sys.executable).with_name("solar-battery-app")
    server = subprocess.Popen(
        [command, "--server.headless=true", f"--server.port={port}"]
    )
    try:
        deadline = monotonic() + 60
        while True:
            assert server.poll() is None, "the app stopped"
            try:
                with urlopen(f"http://localhost:{port}/_stcore/health") as response:
                    assert response.read() == b"ok"
                break
            except URLError:
                assert monotonic() < deadline, "the app did not start"
                sleep(0.2)
    finally:
        server.terminate()
        server.wait(timeout=30)


def number_inputs(app: AppTest) -> dict[str, float | None]:
    return {box.label: box.value for box in app.sidebar.number_input}


def set_inputs(app: AppTest, values: dict[str, float | None]) -> AppTest:
    """Type a value into each of the sidebar's boxes, by its label."""
    boxes = {box.label: box for box in app.sidebar.number_input}
    for label, value in values.items():
        boxes[label].set_value(value)
    return app.run()


# The supplied profiles' own total, so that they start unscaled.
STARTING_INPUTS = {
    "Home use (kWh a year)": annual_load_kwh(read_profiles()),
    "Cheap (£/kWh)": 0.09,
    "Day (£/kWh)": 0.35,
    "Peak (£/kWh)": 0.35,
    "Export price (£/kWh)": 0.0,
    "Export limit (kW)": 3.68,
    "EV charging (kWh a day)": 10.4,
    "Solar install (£)": 1000.0,
    "Solar rate (£/kWp)": 500.0,
    "Battery install (£)": 1500.0,
    "Battery rate (£/kWh)": 400.0,
    "Price rise (% a year)": 7.0,
    "Savings degradation (% a year)": 1.0,
    "Discount rate (% a year)": 4.0,
}


def test_the_prices_export_ev_and_finance_inputs_start_at_the_defaults() -> None:
    assert number_inputs(run_app()) == pytest.approx(STARTING_INPUTS)


def test_the_horizon_is_a_slider_from_1_to_15_years() -> None:
    horizon = sliders(run_app())["Horizon (years)"]

    assert (horizon.min, horizon.max, horizon.step, horizon.value) == (1, 15, 1, 15)


def shown_figures(result: SizeResult) -> dict[str, str]:
    """A result's year 1 figures, as the page writes them."""
    return {
        "Import cost, year 1": f"£{result.import_cost_gbp:,.0f}",
        "Export income, year 1": f"£{result.export_income_gbp:,.0f}",
        "Annual saving, year 1": f"£{result.annual_saving_gbp:,.0f}",
    }


@pytest.mark.parametrize(
    ("values", "home"),
    [
        (
            {"Cheap (£/kWh)": 0.05, "Day (£/kWh)": 0.3, "Peak (£/kWh)": 0.6},
            Home(import_price_gbp_per_kwh=import_prices(0.05, 0.3, 0.6)),
        ),
        (
            {"Export price (£/kWh)": 0.15, "Export limit (kW)": 1.0},
            Home(export=Export(price_gbp_per_kwh=0.15, limit_kw=1.0)),
        ),
        ({"EV charging (kWh a day)": 20.0}, Home(ev=EvCharging(energy_kwh=20.0))),
        (
            {"Home use (kWh a year)": 12_000.0},
            Home(profiles=with_annual_load_kwh(read_profiles(), 12_000.0)),
        ),
    ],
)
def test_the_tariff_export_and_usage_inputs_reach_the_results(
    values: dict[str, float | None], home: Home
) -> None:
    size = Size(solar_size_kwp=4, battery_capacity_kwh=13)
    expected = shown_figures(study_size(size, home=home))
    assert expected != shown_figures(study_size(size))

    after = shown(set_inputs(run_app(), values))

    assert expected.items() <= after.items()


def test_the_install_prices_and_rates_set_the_capital_cost() -> None:
    app = set_inputs(
        run_app(),
        {
            "Solar install (£)": 1000.0,
            "Solar rate (£/kWp)": 500.0,
            "Battery install (£)": 200.0,
            "Battery rate (£/kWh)": 100.0,
        },
    )

    assert shown(app)["Capital cost"] == "£4,500"  # 1000 + 4*500 + 200 + 13*100


def test_the_finance_inputs_set_how_the_saving_is_projected() -> None:
    projection = Projection(
        horizon_years=5,
        price_rise_per_year=0.05,
        savings_degradation_per_year=0.03,
        discount_rate_per_year=0.015,
    )
    result = study_size(
        Size(solar_size_kwp=4, battery_capacity_kwh=13), projection=projection
    )

    app = run_app()
    sliders(app)["Horizon (years)"].set_value(5)
    set_inputs(
        app,
        {
            "Price rise (% a year)": 5.0,
            "Savings degradation (% a year)": 3.0,
            "Discount rate (% a year)": 1.5,
        },
    )

    # Over 5 years this size does not earn back what it cost.
    assert shown(app)["Net savings"] == f"-£{-result.net_savings_gbp:,.0f}"
    assert shown(app)["NPV"] == f"-£{-result.npv_gbp:,.0f}"
    assert savings_chart(app)["Cumulative savings"] == pytest.approx(
        list(accumulate(result.yearly_savings_gbp, initial=0))
    )
    assert any(
        "over 5 years, NPV at a 1.5% discount rate" in caption.value
        for caption in app.caption
    )


def test_reset_to_defaults_restores_every_input() -> None:
    app = run_app()
    before = shown(app)
    sliders(app)["Horizon (years)"].set_value(5)
    set_inputs(app, {"Peak (£/kWh)": 0.5})

    app.sidebar.button[0].click().run()

    assert number_inputs(app) == pytest.approx(STARTING_INPUTS)
    assert sliders(app)["Horizon (years)"].value == 15
    assert shown(app) == before


def tariff_times(app: AppTest) -> dict[str, time | None]:
    return {box.label: box.value for box in app.sidebar.selectbox}


def set_times(app: AppTest, times: dict[str, time]) -> AppTest:
    """Choose from the sidebar's tariff time menus, by their labels."""
    boxes = {box.label: box for box in app.sidebar.selectbox}
    for label, moment in times.items():
        boxes[label].set_value(moment)
    return app.run()


STARTING_TIMES = {
    "Cheap from": time(0, 30),
    "Cheap to": time(5, 30),
    "Peak from": time(16),
    "Peak to": time(19),
}


def test_the_tariff_times_start_at_the_defaults_and_step_by_half_hours() -> None:
    app = run_app()

    assert tariff_times(app) == STARTING_TIMES
    options = app.sidebar.selectbox[0].options
    assert len(options) == 48
    assert options[:3] == ["00:00", "00:30", "01:00"]


def test_moving_the_periods_reaches_the_results_and_the_ev_follows() -> None:
    size = Size(solar_size_kwp=4, battery_capacity_kwh=13)
    cheap_period = Period(time(11), time(15))
    prices = import_prices(
        0.09,
        0.35,
        0.35,
        cheap_period=cheap_period,
        peak_period=Period(time(23), time(1, 30)),
    )
    ev = EvCharging(energy_kwh=10.4, window=cheap_period)
    expected = shown_figures(
        study_size(size, home=Home(import_price_gbp_per_kwh=prices, ev=ev))
    )
    # It matters that the EV moved too.
    assert expected != shown_figures(
        study_size(size, home=Home(import_price_gbp_per_kwh=prices))
    )

    app = set_times(
        run_app(),
        {
            "Cheap from": time(11),
            "Cheap to": time(15),
            "Peak from": time(23),
            "Peak to": time(1, 30),
        },
    )

    assert expected.items() <= shown(app).items()


def assert_no_results(app: AppTest) -> None:
    assert not app.exception
    assert not app.metric
    assert not app.table
    assert not app.get("plotly_chart")


def test_overlapping_periods_show_an_error_in_place_of_results() -> None:
    app = set_times(run_app(), {"Peak from": time(4), "Peak to": time(6)})

    assert_no_results(app)
    assert "cheap and peak periods must not overlap" in app.error[0].value


def test_an_ev_need_that_does_not_fit_the_cheap_period_shows_an_error() -> None:
    app = set_times(run_app(), {"Cheap from": time(1), "Cheap to": time(1, 30)})

    assert_no_results(app)
    assert "at most 3.5 kWh between 01:00 and 01:30" in app.error[0].value
    assert "lower the EV energy or lengthen its charging window" in app.error[0].value


def test_reset_to_defaults_restores_the_tariff_times() -> None:
    app = run_app()
    before = shown(app)
    set_times(app, {"Cheap from": time(1), "Peak to": time(21)})

    app.sidebar.button[0].click().run()

    assert tariff_times(app) == STARTING_TIMES
    assert shown(app) == before


@pytest.mark.parametrize(
    ("label", "value", "message"),
    [
        ("Home use (kWh a year)", -1.0, "home use must be zero or more"),
        ("Home use (kWh a year)", None, "Type a number for Home use (kWh a year)"),
        ("Day (£/kWh)", -0.1, "import prices must not be negative"),
        ("Export price (£/kWh)", -0.1, "export price and limit must not be negative"),
        ("Export limit (kW)", -1.0, "export price and limit must not be negative"),
        ("EV charging (kWh a day)", -1.0, "EV energy"),
        ("EV charging (kWh a day)", 60.0, "at most 35 kWh"),
        ("Solar install (£)", -1.0, "solar install price must not be negative"),
        ("Solar rate (£/kWp)", -1.0, "solar rate must not be negative"),
        ("Battery install (£)", -1.0, "battery install price must not be negative"),
        ("Battery rate (£/kWh)", -1.0, "battery rate must not be negative"),
        ("Price rise (% a year)", -100.0, "price rise must be above -100%"),
        ("Savings degradation (% a year)", -1.0, "degradation must be 0% to 100%"),
        ("Savings degradation (% a year)", 101.0, "degradation must be 0% to 100%"),
        ("Discount rate (% a year)", -100.0, "discount rate must be above -100%"),
        ("Cheap (£/kWh)", None, "Type a number for Cheap (£/kWh)"),
        ("Cheap (£/kWh)", 1e20, "Cheap (£/kWh) is too large"),
        ("Price rise (% a year)", 1e25, "Price rise (% a year) is too large"),
        ("Solar install (£)", 1e300, "Solar install (£) is too large"),
    ],
)
def test_an_invalid_value_shows_what_to_change_in_place_of_results(
    label: str, value: float | None, message: str
) -> None:
    app = set_inputs(run_app(), {label: value})

    assert_no_results(app)
    assert message in app.error[0].value

    # Putting the value right brings the results back.
    set_inputs(app, {label: STARTING_INPUTS[label]})

    assert not app.error
    assert app.metric


def test_a_season_picker_chooses_the_day_of_power_flows() -> None:
    size = Size(solar_size_kwp=4, battery_capacity_kwh=13)
    days = study_size(size).year.days

    app = run_app()

    (picker,) = app.radio
    assert picker.options == ["Winter", "Spring", "Summer", "Autumn"]
    assert picker.value == Season.WINTER
    winter = flows_chart(app)
    assert winter["Charge level"][1:] == pytest.approx(days[Season.WINTER].stored_kwh)

    picker.set_value(Season.SUMMER).run()

    summer = flows_chart(app)
    assert summer["Charge level"][1:] == pytest.approx(days[Season.SUMMER].stored_kwh)
    load_kw = read_profiles().load_kw[Season.SUMMER]
    assert summer["Home"] == pytest.approx([-kw for kw in load_kw])
    assert summer["Solar"] != winter["Solar"]


def test_the_power_flows_follow_the_sidebar() -> None:
    app = run_app()
    assert any(flows_chart(app)["Battery charge"])

    set_size(app, solar_kwp=4, battery_kwh=0)

    assert not any(flows_chart(app)["Battery charge"])

    set_inputs(app, {"Cheap (£/kWh)": 0.05})

    # The second half hour, from 00:30, is the first at the cheap price.
    assert flows_chart(app)["Import price"][1] == pytest.approx(0.05)


def test_the_power_flows_show_the_scaled_home_use() -> None:
    profiles = read_profiles()

    app = set_inputs(
        run_app(), {"Home use (kWh a year)": 2 * annual_load_kwh(profiles)}
    )

    assert flows_chart(app)["Home"] == pytest.approx(
        [-2 * kw for kw in profiles.load_kw[Season.WINTER]]
    )


def test_solar_that_nothing_takes_is_shown_as_unused() -> None:
    # The starting battery is big enough to take it all, so fit a smaller one.
    app = set_size(run_app(), solar_kwp=4, battery_kwh=5)
    app.radio[0].set_value(Season.SUMMER).run()

    flows = flows_chart(app)

    # 4 kWp, all of it shown, though nothing is paid for what is exported.
    kw_per_kwp = read_profiles().solar_kw_per_kwp[Season.SUMMER]
    assert flows["Solar"] == pytest.approx([4 * kw for kw in kw_per_kwp])
    assert min(flows["Unused solar"]) < 0
    # With it, as much goes out as comes in, in every half hour.
    bars = [y for name, y in flows.items() if name not in NOT_FLOWS]
    assert [sum(step) for step in zip(*bars, strict=True)] == pytest.approx(
        [0] * 48, abs=1e-6
    )


def open_grid_page(app: AppTest) -> AppTest:
    return app.switch_page("grid_page.py").run()


def open_one_size_page(app: AppTest) -> AppTest:
    return app.switch_page("one_size_page.py").run()


def test_the_sidebar_holds_from_one_page_to_the_other() -> None:
    app = set_size(run_app(), solar_kwp=7, battery_kwh=11)
    set_times(app, {"Peak to": time(21)})

    open_grid_page(app)

    assert [
        sliders(app)[label].value for label in ("Solar (kWp)", "Battery (kWh)")
    ] == [
        7,
        11,
    ]
    assert tariff_times(app)["Peak to"] == time(21)
    # The grid page has no results until the study is run.
    assert not app.metric
    assert not app.get("plotly_chart")

    set_inputs(app, {"Cheap (£/kWh)": 0.05})
    open_one_size_page(app)

    assert [
        sliders(app)[label].value for label in ("Solar (kWp)", "Battery (kWh)")
    ] == [
        7,
        11,
    ]
    assert number_inputs(app)["Cheap (£/kWh)"] == pytest.approx(0.05)
    assert shown(app)["Capital cost"] == "£10,400"  # 1000 + 7*500 + 1500 + 11*400


def run_study(app: AppTest) -> AppTest:
    (button,) = [b for b in app.button if b.label == "Run study"]
    # The full grid takes a while, the more so with other tests running.
    return button.click().run(timeout=300)


def figures(app: AppTest) -> dict[str, dict]:
    """The charts on the page, by their titles."""
    assert not app.exception
    specs = [json.loads(element.proto.spec) for element in app.get("plotly_chart")]
    return {spec["layout"]["title"]["text"]: spec for spec in specs}


def marked_cell(figure: dict) -> tuple[float, float]:
    """The column and row of the marked cell of a heatmap."""
    mark = figure["layout"]["shapes"][0]
    return (mark["x0"] + mark["x1"]) / 2, (mark["y0"] + mark["y1"]) / 2


def held_size(figure: dict) -> str:
    """The fixed size that a line chart is showing."""
    (menu,) = figure["layout"]["updatemenus"]
    return menu["buttons"][menu["active"]]["label"]


def test_run_study_charts_the_full_grid_under_the_current_inputs() -> None:
    app = set_inputs(open_grid_page(run_app()), {"Solar rate (£/kWp)": 900.0})

    run_study(app)

    assert app.get("progress")[0].proto.value == 100
    assert not app.warning
    charts = figures(app)
    # A heatmap and two line charts for each of the eight metrics, as in the report.
    assert len(charts) == 24
    assert [heading.value for heading in app.subheader] == [
        "Shortlist the sizes",
        "Is it worth it?",
        "What you pay and get back",
        "Other measures of return",
        "How each size matters",
        "Appendix",
    ]
    capital = charts["Capital cost (£)"]["data"][0]
    assert capital["y"] == list(range(11))
    assert capital["x"] == list(range(31))
    assert capital["z"][10][30] == 1000 + 10 * 900 + 1500 + 30 * 400
    assert marked_cell(charts["Capital cost (£)"]) == (13, 4)
    assert held_size(charts["NPV (£) against solar size"]) == "Battery 13 kWh"
    assert held_size(charts["NPV (£) against battery capacity"]) == "Solar 4 kWp"

    # Choosing another size leaves the results current, and moves the mark.
    set_size(app, solar_kwp=2, battery_kwh=9)

    assert not app.warning
    charts = figures(app)
    assert marked_cell(charts["Capital cost (£)"]) == (9, 2)
    assert held_size(charts["NPV (£) against solar size"]) == "Battery 9 kWh"
    assert held_size(charts["NPV (£) against battery capacity"]) == "Solar 2 kWp"

    # Changing an input leaves them up, marked as out of date.
    set_inputs(app, {"Solar rate (£/kWp)": 500.0})

    assert "out of date" in app.warning[0].value
    assert figures(app)["Capital cost (£)"]["data"][0] == capital

    # They are kept while the other page is shown.
    open_one_size_page(app)
    open_grid_page(app)

    assert "out of date" in app.warning[0].value
    assert figures(app)["Capital cost (£)"]["data"][0] == capital

    # An invalid input shows its error in place of them.
    set_inputs(app, {"Day (£/kWh)": -0.1})

    assert_no_results(app)
    assert "import prices must not be negative" in app.error[0].value

    # Back at the inputs they were studied with, they are current again.
    set_inputs(app, {"Day (£/kWh)": 0.35, "Solar rate (£/kWp)": 900.0})

    assert not app.warning
    assert len(figures(app)) == 24


def test_the_ranking_table_shortlists_the_sizes_of_the_last_study() -> None:
    app = run_study(open_grid_page(run_app()))

    assert "Shortlist the sizes" in [heading.value for heading in app.subheader]
    assert len(app.table[0].value) == 10
    # The full grid but for the size with no solar or battery.
    assert "340 of 340 sizes meet the limits" in [c.value for c in app.caption]

    (ranked_by,) = [m for m in app.selectbox if m.label == "Ranked by"]
    ranked_by.select_index(ranked_by.options.index("Capital cost"))
    app.run()
    (held_to,) = [b for b in app.number_input if b.label == "Value"]
    held_to.set_value(5000)
    app.run()
    shortlisted = app.table[0].value

    # The choices are kept while the other page is shown.
    open_one_size_page(app)
    assert not app.exception
    open_grid_page(app)

    assert app.table[0].value.equals(shortlisted)

    # A new run of the study is shortlisted the same way, at its own prices.
    set_inputs(app, {"Solar rate (£/kWp)": 900.0})
    run_study(app)

    (ranked_by,) = [m for m in app.selectbox if m.label == "Ranked by"]
    assert ranked_by.value == "capital_cost_gbp"
    assert not app.table[0].value.equals(shortlisted)
    (held_to,) = [b for b in app.number_input if b.label == "Value"]
    assert held_to.value == 5000
