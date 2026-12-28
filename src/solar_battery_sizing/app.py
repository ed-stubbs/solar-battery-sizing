"""The Streamlit app: the sidebar that its pages share, and the page chosen.

Streamlit runs this file from the top on every change: see `launch`. It reads the
sidebar here, rather than in a page, so that what is set holds on every page.
"""

import streamlit as st

from solar_battery_sizing.ranking_view import keep_ranking_choices
from solar_battery_sizing.sidebar import keep_inputs, read_inputs

st.set_page_config(page_title="Solar and battery sizing", layout="wide")
page = st.navigation(
    [
        st.Page("one_size_page.py", title="One size", default=True),
        st.Page("grid_page.py", title="Size grid", url_path="size-grid"),
    ]
)
st.title("Solar and battery sizing")
keep_ranking_choices()
try:
    keep_inputs(read_inputs())
except ValueError as error:
    st.error(str(error))
else:
    page.run()
