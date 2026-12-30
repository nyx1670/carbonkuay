"""CarbonLens — Sell Carbon Credit (placeholder)."""

import streamlit as st

from ui_common import inject_global_styles, render_navbar


st.set_page_config(
    page_title="CarbonLens – Sell Carbon Credit",
    layout="wide",
    initial_sidebar_state="collapsed",
)

inject_global_styles(hide_sidebar=True)
render_navbar(active="Sell Carbon Credit")

st.title("Sell Carbon Credit")
st.info("This page is coming soon. Content will be added here.")
