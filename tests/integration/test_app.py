import json
import socket
import subprocess
import sys
import time
from itertools import accumulate
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

import pytest
from streamlit.testing.v1 import AppTest

import solar_battery_sizing
from solar_battery_sizing import Size, study_size

APP = Path(solar_battery_sizing.__file__).with_name("app.py")


def run_app() -> AppTest:
    # The first solve builds the model, which can take a while.
    return AppTest.from_file(str(APP), default_timeout=60).run()


def shown(app: AppTest) -> dict[str, str]:
    """The money figures on the page, as written, by their labels."""
    assert not app.exception
    return {metric.label: metric.value for metric in app.metric}


def test_the_app_starts_at_4_kwp_of_solar_and_a_5_kwh_battery() -> None:
    app = run_app()

    solar, battery = app.sidebar.slider
    assert (solar.min, solar.max, solar.step, solar.value) == (0, 10, 1, 4)
    assert (battery.min, battery.max, battery.step, battery.value) == (0, 20, 1, 5)
    assert shown(app)["Capital cost"] == "£8,100"  # 1500 + 4*900 + 1000 + 5*400


def set_size(app: AppTest, *, solar_kwp: int, battery_kwh: int) -> AppTest:
    solar, battery = app.sidebar.slider
    solar.set_value(solar_kwp)
    battery.set_value(battery_kwh)
    return app.run()


def test_every_metric_in_the_design_study_is_shown_for_the_size() -> None:
    # The study's own tests check the figures; this checks each reaches the page.
    result = study_size(Size(solar_size_kwp=4, battery_capacity_kwh=5))
    assert result.payback_years is not None
    assert result.irr_per_year is not None

    assert shown(run_app()) == {
        "Capital cost": "£8,100",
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

    assert after["Capital cost"] == "£3,300"
    assert after["Annual saving, year 1"] != before["Annual saving, year 1"]


def test_a_size_that_never_pays_back_says_so() -> None:
    # Far more than the home can use, with nothing paid for what it sells.
    app = set_size(run_app(), solar_kwp=10, battery_kwh=20)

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
    result = study_size(Size(solar_size_kwp=4, battery_capacity_kwh=5))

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


def savings_chart(app: AppTest) -> dict[str, list[float]]:
    """The values along each line of the cumulative savings chart, by its name."""
    assert not app.exception
    figure = json.loads(app.get("plotly_chart")[0].proto.spec)
    return {trace["name"]: trace["y"] for trace in figure["data"]}


def test_cumulative_savings_are_charted_against_the_capital_cost() -> None:
    result = study_size(Size(solar_size_kwp=4, battery_capacity_kwh=5))

    lines = savings_chart(run_app())

    assert lines["Capital cost"] == [8100] * 16
    assert lines["Cumulative savings"] == pytest.approx(
        list(accumulate(result.yearly_savings_gbp, initial=0))
    )


def test_reset_to_defaults_restores_the_starting_sizes_and_results() -> None:
    app = run_app()
    before = shown(app)
    set_size(app, solar_kwp=9, battery_kwh=12)

    app.sidebar.button[0].click().run()

    assert [slider.value for slider in app.sidebar.slider] == [4, 5]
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
        deadline = time.monotonic() + 60
        while True:
            assert server.poll() is None, "the app stopped"
            try:
                with urlopen(f"http://localhost:{port}/_stcore/health") as response:
                    assert response.read() == b"ok"
                break
            except URLError:
                assert time.monotonic() < deadline, "the app did not start"
                time.sleep(0.2)
    finally:
        server.terminate()
        server.wait(timeout=30)
