"""How each metric of a studied size is named and written."""

from collections.abc import Callable
from dataclasses import dataclass

from solar_battery_sizing.study import SizeResult


@dataclass(frozen=True, kw_only=True)
class Metric:
    """How one metric of `SizeResult` is shown."""

    value: Callable[[SizeResult], float | None]
    title: str
    unit: str
    number_format: str = ",.0f"
    signed: bool = False
    lower_is_better: bool = False
    # A total over the horizon, which its charts name.
    over_horizon: bool = False
    # For a size with no value: a short label, and the reason in full.
    missing_label: str = ""
    missing_reason: str = ""


def pounds(value_gbp: float, number_format: str = ",.0f") -> str:
    """Money, with the sign of money lost ahead of the pound."""
    # "z" writes a value that rounds to nothing without a minus sign.
    number = format(value_gbp, f"z{number_format}")
    sign, digits = ("-", number[1:]) if number.startswith("-") else ("", number)
    return f"{sign}£{digits}"


def _irr_percent(result: SizeResult) -> float | None:
    return None if result.irr_per_year is None else 100 * result.irr_per_year


# Keyed by the name of the metric in `SizeResult`.
METRICS = {
    "capital_cost_gbp": Metric(
        value=lambda result: result.capital_cost_gbp,
        title="Capital cost",
        unit="£",
        lower_is_better=True,
    ),
    "import_cost_gbp": Metric(
        value=lambda result: result.import_cost_gbp,
        title="Import cost, year 1",
        unit="£",
        lower_is_better=True,
    ),
    "export_income_gbp": Metric(
        value=lambda result: result.export_income_gbp,
        title="Export income, year 1",
        unit="£",
    ),
    "annual_saving_gbp": Metric(
        value=lambda result: result.annual_saving_gbp,
        title="Annual saving, year 1",
        unit="£",
    ),
    "net_savings_gbp": Metric(
        value=lambda result: result.net_savings_gbp,
        title="Net savings",
        unit="£",
        signed=True,
        over_horizon=True,
    ),
    "payback_years": Metric(
        value=lambda result: result.payback_years,
        title="Payback",
        unit="years",
        number_format=".1f",
        lower_is_better=True,
        missing_label="never",
        missing_reason="never pays back within the horizon",
    ),
    "npv_gbp": Metric(
        value=lambda result: result.npv_gbp, title="NPV", unit="£", signed=True
    ),
    "irr_per_year": Metric(
        value=_irr_percent,
        title="IRR",
        unit="%",
        number_format=".1f",
        signed=True,
        missing_label="none",
        missing_reason="no IRR: nothing spent or nothing saved",
    ),
}
