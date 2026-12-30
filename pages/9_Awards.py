"""Carbon Litmus: Awards (placeholder)."""

import streamlit as st

from ui_common import inject_global_styles, render_navbar

st.set_page_config(
    page_title="Carbon Litmus – Awards",
    layout="wide",
    initial_sidebar_state="collapsed",
)

inject_global_styles(hide_sidebar=True)
render_navbar(active="About Us")

st.title("Awards")
st.info("Content will be added here.")
