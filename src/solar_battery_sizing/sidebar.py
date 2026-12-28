"""The inputs in the app's sidebar, and what the study makes of them."""

from dataclasses import dataclass
from datetime import time

import streamlit as st

from solar_battery_sizing.model import DEFAULT_CHEAP_PERIOD, EvCharging, Export, Period
from solar_battery_sizing.profiles import read_profiles
from solar_battery_sizing.study import (
    DEFAULT_EV,
    MAX_HORIZON_YEARS,
    CostRates,
    Home,
    Projection,
    Size,
)
from solar_battery_sizing.year import (
    DAY_PRICE_GBP_PER_KWH,
    DEFAULT_PEAK_PERIOD,
    OVERNIGHT_PRICE_GBP_PER_KWH,
    PEAK_PRICE_GBP_PER_KWH,
    annual_load_kwh,
    import_prices,
    with_annual_load_kwh,
)

_EXPORT_LIMIT_KW = 3.68
# Far beyond any real price or rate. Much larger still breaks the arithmetic.
_MAX_INPUT = 1_000_000
_HALF_HOURS = tuple(time(hour, minute) for hour in range(24) for minute in (0, 30))
_COSTS = CostRates()
_PROJECTION = Projection()
_PROFILES = read_profiles()
# The session key under which the app leaves the inputs for its pages.
_INPUTS = "inputs"
# By session key. Rates are typed in percent.
_DEFAULTS: dict[str, float | time] = {
    "solar_kwp": 4,
    "battery_kwh": 13,
    "cheap_gbp_per_kwh": OVERNIGHT_PRICE_GBP_PER_KWH,
    "day_gbp_per_kwh": DAY_PRICE_GBP_PER_KWH,
    "peak_gbp_per_kwh": PEAK_PRICE_GBP_PER_KWH,
    "cheap_start": DEFAULT_CHEAP_PERIOD.start,
    "cheap_end": DEFAULT_CHEAP_PERIOD.end,
    "peak_start": DEFAULT_PEAK_PERIOD.start,
    "peak_end": DEFAULT_PEAK_PERIOD.end,
    "export_gbp_per_kwh": 0.0,
    "export_limit_kw": _EXPORT_LIMIT_KW,
    "home_kwh_per_year": annual_load_kwh(_PROFILES),
    "ev_kwh_per_day": DEFAULT_EV.energy_kwh,
    "solar_install_gbp": _COSTS.solar_install_gbp,
    "solar_gbp_per_kwp": _COSTS.solar_gbp_per_kwp,
    "battery_install_gbp": _COSTS.battery_install_gbp,
    "battery_gbp_per_kwh": _COSTS.battery_gbp_per_kwh,
    "price_rise_percent": 100 * _PROJECTION.price_rise_per_year,
    "degradation_percent": 100 * _PROJECTION.savings_degradation_per_year,
    "discount_percent": 100 * _PROJECTION.discount_rate_per_year,
    "horizon_years": _PROJECTION.horizon_years,
}


@dataclass(frozen=True)
class Inputs:
    """What the study is given."""

    size: Size
    home: Home
    cost_rates: CostRates
    projection: Projection


def _reset() -> None:
    st.session_state.update(_DEFAULTS)


class _Boxes:
    """The sidebar's number boxes, noting any that the study cannot be given.

    They have no minimum or maximum: a box would silently refuse a bad value,
    where an error can say what is wrong with it.
    """

    def __init__(self) -> None:
        self.problems: list[str] = []

    def number(
        self,
        label: str,
        key: str,
        *,
        step: float,
        number_format: str | None = None,
    ) -> float:
        # `value=None` lets a cleared box stay empty, rather than turn into zero.
        value = st.number_input(
            label, value=None, key=key, step=step, format=number_format
        )
        if value is None:
            self.problems.append(f"Type a number for {label}.")
            return 0
        if abs(value) > _MAX_INPUT:
            self.problems.append(f"{label} is too large: enter a smaller number.")
        return value

    def price(self, label: str, key: str) -> float:
        return self.number(label, key, step=0.01, number_format="%.3f")

    def money(self, label: str, key: str) -> float:
        return self.number(label, key, step=100.0, number_format="%.0f")

    def percent(self, label: str, key: str) -> float:
        """A yearly rate typed in percent, as a fraction."""
        return self.number(label, key, step=0.5, number_format="%.1f") / 100


def _period(name: str, key: str) -> Period:
    """Menus for the start and end of a tariff period."""
    start, end = (
        column.selectbox(
            f"{name} {word}",
            _HALF_HOURS,
            key=f"{key}_{part}",
            format_func=lambda moment: f"{moment:%H:%M}",
        )
        for column, word, part in zip(
            st.columns(2), ("from", "to"), ("start", "end"), strict=True
        )
    )
    return Period(start, end)


def read_inputs() -> Inputs:
    """Show the sidebar and return what is set in it.

    Raises `ValueError`, saying what to change, if the study cannot take a value.
    """
    # Set through the session alone, so that resetting can put them back.
    for key, default in _DEFAULTS.items():
        st.session_state.setdefault(key, default)
    # Every box is drawn before any value is checked, so that a bad one can be
    # put right.
    boxes = _Boxes()
    with st.sidebar:
        st.button("Reset to defaults", on_click=_reset)
        st.header("Sizes")
        solar_size_kwp = st.slider("Solar (kWp)", 0, 10, key="solar_kwp")
        battery_capacity_kwh = st.slider("Battery (kWh)", 0, 30, key="battery_kwh")
        st.header("Import prices")
        cheap_gbp_per_kwh = boxes.price("Cheap (£/kWh)", "cheap_gbp_per_kwh")
        day_gbp_per_kwh = boxes.price("Day (£/kWh)", "day_gbp_per_kwh")
        peak_gbp_per_kwh = boxes.price("Peak (£/kWh)", "peak_gbp_per_kwh")
        st.header("Tariff times")
        cheap_period = _period("Cheap", "cheap")
        peak_period = _period("Peak", "peak")
        st.caption("The day price applies the rest of the time.")
        st.header("Export")
        export_gbp_per_kwh = boxes.price("Export price (£/kWh)", "export_gbp_per_kwh")
        export_limit_kw = boxes.number(
            "Export limit (kW)", "export_limit_kw", step=0.1, number_format="%.2f"
        )
        st.header("Home use")
        st.caption("Without EV charging. Every half hour scales in proportion.")
        home_kwh = boxes.number(
            "Home use (kWh a year)",
            "home_kwh_per_year",
            step=100.0,
            number_format="%.0f",
        )
        st.header("EV")
        st.caption("The car charges in the cheap period.")
        ev_kwh = boxes.number(
            "EV charging (kWh a day)", "ev_kwh_per_day", step=1.0, number_format="%.1f"
        )
        st.header("Costs")
        solar_install_gbp = boxes.money("Solar install (£)", "solar_install_gbp")
        solar_gbp_per_kwp = boxes.money("Solar rate (£/kWp)", "solar_gbp_per_kwp")
        battery_install_gbp = boxes.money("Battery install (£)", "battery_install_gbp")
        battery_gbp_per_kwh = boxes.money("Battery rate (£/kWh)", "battery_gbp_per_kwh")
        st.header("Finance")
        price_rise_per_year = boxes.percent(
            "Price rise (% a year)", "price_rise_percent"
        )
        degradation_per_year = boxes.percent(
            "Savings degradation (% a year)", "degradation_percent"
        )
        discount_rate_per_year = boxes.percent(
            "Discount rate (% a year)", "discount_percent"
        )
        horizon_years = st.slider(
            "Horizon (years)", 1, MAX_HORIZON_YEARS, key="horizon_years"
        )
    if boxes.problems:
        raise ValueError(" ".join(boxes.problems))
    return Inputs(
        size=Size(
            solar_size_kwp=solar_size_kwp, battery_capacity_kwh=battery_capacity_kwh
        ),
        home=Home(
            profiles=with_annual_load_kwh(_PROFILES, home_kwh),
            import_price_gbp_per_kwh=import_prices(
                cheap_gbp_per_kwh,
                day_gbp_per_kwh,
                peak_gbp_per_kwh,
                cheap_period=cheap_period,
                peak_period=peak_period,
            ),
            export=Export(
                price_gbp_per_kwh=export_gbp_per_kwh, limit_kw=export_limit_kw
            ),
            ev=EvCharging(energy_kwh=ev_kwh, window=cheap_period),
        ),
        cost_rates=CostRates(
            solar_install_gbp=solar_install_gbp,
            solar_gbp_per_kwp=solar_gbp_per_kwp,
            battery_install_gbp=battery_install_gbp,
            battery_gbp_per_kwh=battery_gbp_per_kwh,
        ),
        projection=Projection(
            horizon_years=horizon_years,
            price_rise_per_year=price_rise_per_year,
            savings_degradation_per_year=degradation_per_year,
            discount_rate_per_year=discount_rate_per_year,
        ),
    )


def keep_inputs(inputs: Inputs) -> None:
    """Leave the inputs where the page shown can get them."""
    st.session_state[_INPUTS] = inputs


def kept_inputs() -> Inputs:
    """The inputs that the app read from the sidebar."""
    return st.session_state[_INPUTS]
