"""The Streamlit page for one solar and battery size: its money figures, how its
year 1 compares with the baseline's, and how its savings build up.

Streamlit runs this file from the top on every change: see `launch`.
"""

import pandas as pd
import streamlit as st

from solar_battery_sizing.charts import cumulative_savings_chart
from solar_battery_sizing.metrics import METRICS, Metric
from solar_battery_sizing.study import Projection, Size, SizeResult, study_size

_DEFAULT_SIZES = {"solar_kwp": 4, "battery_kwh": 5}
_COLUMNS = 4


def _reset() -> None:
    st.session_state.update(_DEFAULT_SIZES)


def _chosen_size() -> Size:
    """The size set in the sidebar."""
    # Set through the session alone, so that resetting can put them back.
    for key, default in _DEFAULT_SIZES.items():
        st.session_state.setdefault(key, default)
    with st.sidebar:
        solar_size_kwp = st.slider("Solar (kWp)", 0, 10, key="solar_kwp")
        battery_capacity_kwh = st.slider("Battery (kWh)", 0, 20, key="battery_kwh")
        st.button("Reset to defaults", on_click=_reset)
    return Size(
        solar_size_kwp=solar_size_kwp, battery_capacity_kwh=battery_capacity_kwh
    )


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


def _show(size: Size) -> None:
    projection = Projection()
    result = study_size(size, projection=projection)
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
    st.caption(
        f"Net savings, payback, NPV and IRR are over {projection.horizon_years} years, "
        f"NPV at a {projection.discount_rate_per_year:.0%} discount rate. "
        "Costs and rates are placeholders, not researched values."
    )
    _show_comparison(result)
    st.plotly_chart(cumulative_savings_chart(result))


st.set_page_config(page_title="Solar and battery sizing", layout="wide")
st.title("Solar and battery sizing")
_show(_chosen_size())
