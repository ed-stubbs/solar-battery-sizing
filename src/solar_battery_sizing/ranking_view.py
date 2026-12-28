"""The app's table of a design study's sizes, which its reader ranks and limits.

What it shows and how it ranks are `ranking`'s, as in the report.
"""

from collections.abc import Mapping

import pandas as pd
import streamlit as st

from solar_battery_sizing.metrics import pounds
from solar_battery_sizing.ranking import (
    COLUMNS,
    DEFAULT_RANKED_BY,
    DEFAULT_TOP_COUNT,
    TOP_COUNTS,
    Column,
    Limit,
    ranking_rows,
    shortlist,
)
from solar_battery_sizing.study import Size, SizeResult

_BY_KEY = {column.key: column for column in COLUMNS}
_LOWEST, _HIGHEST = "lowest first", "highest first"
_AT_MOST, _AT_LEAST = "at most", "at least"
# Session keys. Those of the reader's choices start with the first prefix.
_CHOICE = "ranking_"
_COUNT = f"{_CHOICE}count"
_RANKED_BY = f"{_CHOICE}by"
_ORDER = f"{_CHOICE}order"
# The limits shown, by number, and the number for the next one added.
_LIMITS = "limits_shown"
_NEXT_LIMIT = "limits_next"


def keep_ranking_choices() -> None:
    """Hold on to the reader's choices while the table is not shown.

    Streamlit forgets what a widget was set to once a run leaves it out, unless it
    is set again through the session. `app` calls this on every run.
    """
    for key in list(st.session_state):
        if str(key).startswith(_CHOICE):
            st.session_state[key] = st.session_state[key]


def _better_order(ranked_by: str) -> str:
    return _LOWEST if _BY_KEY[ranked_by].lower_is_better else _HIGHEST


def _use_better_order() -> None:
    st.session_state[_ORDER] = _better_order(st.session_state[_RANKED_BY])


def _add_limit() -> None:
    number = st.session_state[_NEXT_LIMIT]
    st.session_state[_NEXT_LIMIT] = number + 1
    st.session_state[_LIMITS] = [*st.session_state[_LIMITS], number]


def _remove_limit(number: int) -> None:
    st.session_state[_LIMITS] = [n for n in st.session_state[_LIMITS] if n != number]


def _title(key: str) -> str:
    return _BY_KEY[key].title


def _limit(number: int) -> Limit | None:
    """The controls for one limit, and the limit once a value is typed."""
    held_key = f"{_CHOICE}held_{number}"
    st.session_state.setdefault(held_key, "capital_cost_gbp")
    held, comparison, box, remove = st.columns(
        [3, 2, 2, 2], vertical_alignment="bottom"
    )
    key = held.selectbox("Held", list(_BY_KEY), format_func=_title, key=held_key)
    bound = comparison.selectbox(
        "Comparison", [_AT_MOST, _AT_LEAST], key=f"{_CHOICE}comparison_{number}"
    )
    value_key = f"{_CHOICE}value_{number}"
    st.session_state.setdefault(value_key, None)
    value = box.number_input(
        "Value",
        value=None,
        key=value_key,
        # Without the trailing zeros of the usual two places.
        format="%.10g",
        help=f"In {_BY_KEY[key].unit}. Left blank, the limit does nothing.",
    )
    remove.button(
        "Remove limit",
        key=f"remove_limit_{number}",
        on_click=_remove_limit,
        args=(number,),
    )
    return None if value is None else Limit(key, bound == _AT_MOST, value)


def _written(column: Column, value: float | None) -> str:
    if value is None:
        return column.missing
    if column.number_format is None:
        return f"{value:g}"
    if column.unit == "£":
        return pounds(value, column.number_format)
    return format(value, f"z{column.number_format}")


def show_ranking(grid: Mapping[Size, SizeResult]) -> None:
    """Controls and a table that shortlist the sizes of a grid."""
    st.session_state.setdefault(_COUNT, DEFAULT_TOP_COUNT)
    st.session_state.setdefault(_RANKED_BY, DEFAULT_RANKED_BY)
    st.session_state.setdefault(_ORDER, _better_order(DEFAULT_RANKED_BY))
    # One blank limit to start from.
    st.session_state.setdefault(_LIMITS, [0])
    st.session_state.setdefault(_NEXT_LIMIT, 1)

    st.subheader("Shortlist the sizes")
    count_column, by_column, order_column = st.columns([1, 2, 2])
    count = count_column.selectbox("Show top", TOP_COUNTS, key=_COUNT)
    ranked_by = by_column.selectbox(
        "Ranked by",
        list(_BY_KEY),
        format_func=_title,
        key=_RANKED_BY,
        on_change=_use_better_order,
    )
    order = order_column.selectbox("Order", [_LOWEST, _HIGHEST], key=_ORDER)
    limits = [_limit(number) for number in st.session_state[_LIMITS]]
    st.button("Add a limit", on_click=_add_limit)

    rows = ranking_rows(grid)
    matching = shortlist(
        rows,
        ranked_by=ranked_by,
        lowest_first=order == _LOWEST,
        limits=[limit for limit in limits if limit is not None],
    )
    if not matching:
        st.caption("No size meets the limits")
        return
    st.caption(f"{len(matching)} of {len(rows)} sizes meet the limits")
    top = matching[:count]
    st.table(
        pd.DataFrame(
            [[_written(column, row[column.key]) for column in COLUMNS] for row in top],
            columns=[f"{column.title} ({column.unit})" for column in COLUMNS],
        )
    )
