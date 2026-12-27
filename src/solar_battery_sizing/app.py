"""The Streamlit page for one solar and battery size: its money figures, how its
year 1 compares with the baseline's, a day of its power flows, and how its savings
build up.

Streamlit runs this file from the top on every change: see `launch`.
"""

import pandas as pd
import streamlit as st

from solar_battery_sizing.charts import cumulative_savings_chart, power_flows_chart
from solar_battery_sizing.metrics import METRICS, Metric
from solar_battery_sizing.profiles import Season
from solar_battery_sizing.sidebar import read_inputs
from solar_battery_sizing.study import (
    Home,
    Projection,
    Size,
    SizeResult,
    study_size,
)

_COLUMNS = 4


def _pounds(value_gbp: float, number_format: str = ",.0f") -> str:
    # "z" writes a value that rounds to nothing without a minus sign.
    number = format(value_gbp, f"z{number_format}")
    sign, digits = ("-", number[1:]) if number.startswith("-") else ("", number)
    return f"{sign}£{digits}"


def _label_and_value(metric: Metric, value: float | None) -> tuple[str, str]:
    """The metric as written on the page."""
    # A unit of words goes in the label: after the number, it gets cut off.
    in_label = metric.unit not in ("£", "%")
    label = f"{metric.title} ({metric.unit})" if in_label else metric.title
    if value is None:
        return label, metric.missing_label.capitalize()
    if metric.unit == "£":
        return label, _pounds(value, metric.number_format)
    number = format(value, f"z{metric.number_format}")
    return label, f"{number}%" if metric.unit == "%" else number


def _show_comparison(result: SizeResult) -> None:
    st.subheader("Year 1 against the baseline")
    rows = {
        "Import cost": (result.import_cost_gbp, result.baseline_import_cost_gbp),
        "Export income": (result.export_income_gbp, result.baseline_export_income_gbp),
        "Bill": (result.bill_gbp, result.baseline_bill_gbp),
    }
    st.table(
        pd.DataFrame(
            [
                [_pounds(chosen_gbp), _pounds(baseline_gbp)]
                for chosen_gbp, baseline_gbp in rows.values()
            ],
            index=list(rows),
            columns=["This size", "Baseline"],
        )
    )
    st.markdown(f"Annual saving: {_pounds(result.annual_saving_gbp)}")
    st.caption("The baseline is the same home with no solar or battery.")


def _show_power_flows(result: SizeResult, home: Home, size: Size) -> None:
    season = st.radio(
        "Season", list(Season), format_func=str.capitalize, horizontal=True
    )
    st.plotly_chart(
        power_flows_chart(
            result.year.days[season],
            solar_kw=[
                size.solar_size_kwp * kw_per_kwp
                for kw_per_kwp in home.profiles.solar_kw_per_kwp[season]
            ],
            load_kw=home.profiles.load_kw[season],
            import_price_gbp_per_kwh=home.import_price_gbp_per_kwh,
        )
    )


def _show(result: SizeResult, home: Home, size: Size, projection: Projection) -> None:
    metrics = list(METRICS.values())
    for start in range(0, len(metrics), _COLUMNS):
        row = metrics[start : start + _COLUMNS]
        for column, metric in zip(st.columns(_COLUMNS), row, strict=True):
            value = metric.value(result)
            column.metric(*_label_and_value(metric, value))
            if value is None:
                # Only the first letter: `capitalize` would turn IRR into Irr.
                reason = metric.missing_reason
                column.caption(reason[0].upper() + reason[1:])
    horizon_years = projection.horizon_years
    st.caption(
        f"Net savings, payback, NPV and IRR are over {horizon_years} "
        f"year{'' if horizon_years == 1 else 's'}, NPV at a "
        f"{100 * projection.discount_rate_per_year:g}% discount rate. "
        "Costs and rates are placeholders, not researched values."
    )
    _show_comparison(result)
    _show_power_flows(result, home, size)
    st.plotly_chart(cumulative_savings_chart(result))


st.set_page_config(page_title="Solar and battery sizing", layout="wide")
st.title("Solar and battery sizing")
try:
    inputs = read_inputs()
    result = study_size(
        inputs.size,
        home=inputs.home,
        cost_rates=inputs.cost_rates,
        projection=inputs.projection,
    )
except ValueError as error:
    st.error(str(error))
else:
    _show(result, inputs.home, inputs.size, inputs.projection)
