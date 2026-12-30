"""CarbonLens — Contact (placeholder)."""

import streamlit as st

# ✅ Added '_b64' and 'ASSETS_DIR' to load the background image
from ui_common import inject_global_styles, render_navbar, render_flip_card, render_team, _b64, ASSETS_DIR

st.set_page_config(
    page_title="CarbonLens – Contact",
    layout="wide",
    initial_sidebar_state="collapsed",
)

inject_global_styles(hide_sidebar=True)
render_navbar(active="Contact")

# ---------------------------------------------------------------------------
# Background Image Setup
# ---------------------------------------------------------------------------
# You can change "illust.png" to any other image filename in your assets/ folder!
bg_path = ASSETS_DIR / "background.png"
bg_b64 = _b64(bg_path)


#### Here is fucking navbar debug
if bg_b64:
    st.markdown(
        f"""
        <style>
        /* 1. Set full-page background */
        [data-testid="stAppViewContainer"] {{
            background-image: 
                linear-gradient(to bottom, rgba(14, 17, 23, 0.82), rgba(14, 17, 23, 0.95)), 
                url('data:image/png;base64,{bg_b64 if bg_b64 else ""}');
            background-size: cover;
            background-position: center;
            background-attachment: fixed;
        }}
        
        [data-testid="stMain"] {{
            background: transparent !important;
        }}

        /* 2. Dynamically push the card down using the JS-calculated navbar height */
        .flip-card-wrap {{
            margin-top: 2rem !important;
            margin-bottom: 2rem !important;
        }}
        </style>
        """,
        unsafe_allow_html=True
    )

# ---------------------------------------------------------------------------
# Page Content
# ---------------------------------------------------------------------------
render_flip_card(
    front_image="business_card/card_front",
    back_image="business_card/card_back",
)

render_team()
