"""CarbonLens — About Us (placeholder)."""

import streamlit as st

from ui_common import ABOUT_LINKS, inject_global_styles, render_navbar


st.set_page_config(
    page_title="CarbonLens – About Us",
    layout="wide",
    initial_sidebar_state="collapsed",
)

inject_global_styles(hide_sidebar=True)
render_navbar(active="About Us")

st.title("About Us")
# Visible links, so phones and touch screens do not depend on the hover menu.
st.markdown(
    "<style>.st-key-about_links [data-testid='stPageLink'] a "
    "{ min-height: 44px; align-items: center; margin: 0 !important; }"
    ".st-key-about_links > div, .st-key-about_links [data-testid='stPageLink'] "
    "{ height: auto !important; min-height: 44px; flex-shrink: 0; margin: 0 !important; }</style>",
    unsafe_allow_html=True,
)
with st.container(key="about_links"):
    for label, target in ABOUT_LINKS:
        st.page_link(target, label=label)

# why we do it, do story telling