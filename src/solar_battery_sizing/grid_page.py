"""The page that compares the full range of sizes: the report's ranking table and
charts, under the inputs in the sidebar.

The study takes a while, so it is run on request and its results are kept. `app`
runs this file from the top on every change.
"""

from dataclasses import dataclass, replace

import streamlit as st

from solar_battery_sizing.charts import grid_charts
from solar_battery_sizing.ranking_view import show_ranking
from solar_battery_sizing.sidebar import Inputs, kept_inputs
from solar_battery_sizing.study import Size, SizeResult, study_grid, study_size

_STUDY = "grid_study"


@dataclass(frozen=True)
class _Study:
    """The results of a run, with the inputs it was given."""

    grid: dict[Size, SizeResult]
    inputs: Inputs

    def is_current(self, inputs: Inputs) -> bool:
        # The chosen size is not depended on: every size is studied.
        return replace(self.inputs, size=inputs.size) == inputs


def _run_study(inputs: Inputs) -> None:
    # Streamlit drops a run when anything on the page is changed.
    note = "changing anything stops the study"
    bar = st.progress(0.0, text=f"Studying every size: {note}")

    def show_progress(studied: int, total: int) -> None:
        bar.progress(
            studied / total, text=f"Studied {studied} of {total} sizes: {note}"
        )

    grid = study_grid(
        home=inputs.home,
        cost_rates=inputs.cost_rates,
        projection=inputs.projection,
        on_progress=show_progress,
    )
    bar.progress(1.0, text=f"Studied all {len(grid)} sizes")
    st.session_state[_STUDY] = _Study(grid=grid, inputs=inputs)


def _show_charts(study: _Study, chosen: Size) -> None:
    for section in grid_charts(study.grid, chosen=chosen):
        st.subheader(section.heading)
        # Laid out as in the report.
        for row in section.rows:
            for column, figure in zip(st.columns(len(row)), row, strict=True):
                column.plotly_chart(figure)


inputs = kept_inputs()
try:
    # One size is quick to solve, and shows up an input that the study cannot
    # take before the whole grid is asked for.
    study_size(
        inputs.size,
        home=inputs.home,
        cost_rates=inputs.cost_rates,
        projection=inputs.projection,
    )
except ValueError as error:
    st.error(str(error))
else:
    st.caption(
        "Every size of solar and battery under the inputs in the sidebar. The "
        "chosen size is outlined on the heatmaps. Costs and rates are "
        "placeholders, not researched values."
    )
    if st.button("Run study", type="primary"):
        _run_study(inputs)
    study: _Study | None = st.session_state.get(_STUDY)
    if study is not None:
        if not study.is_current(inputs):
            st.warning(
                "These results are out of date: inputs have changed since the "
                "study ran. Run the study again to update them."
            )
        show_ranking(study.grid)
        _show_charts(study, inputs.size)
