"""CarbonLens — Professional Consultant (placeholder)."""

import streamlit as st

from ui_common import inject_global_styles, render_navbar


st.set_page_config(
    page_title="CarbonLens – Professional Consultant",
    layout="wide",
    initial_sidebar_state="collapsed",
)

inject_global_styles(hide_sidebar=True)
render_navbar(active="Professional Consultant")

st.title("Professional Consultant")
st.info("This page is coming soon. Content will be added here.")
