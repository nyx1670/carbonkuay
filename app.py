import streamlit as st

from ui_common import (
    ASSETS_DIR,
    inject_global_styles,
    render_navbar,
    render_hero,
    render_logo_strip,
    render_infographic,
    render_card_carousel,
)

st.set_page_config(
    page_title="CarbonLens",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Apply the full-width layout before rendering any visible Streamlit blocks.
inject_global_styles(hide_sidebar=True)

# ==========================================
# 2. NAVBAR AND FULL-SCREEN HERO
# ==========================================
render_navbar()

render_hero(
    tags=["Screening Tool", "Data Management", "Life Cycle"],
    headline="Carbon Data for the Whole Product Life Cycle",
    subheadline=(
        "Enter a month of production and see each product's footprint from "
        "materials, electricity and fuel. Add transport, packaging, waste, "
        "product use and end of life. Change emission factors and record where "
        "they came from, keep bills with the month, compare electricity grids "
        "by country and download a statement for each buyer."
    ),
    video_path=ASSETS_DIR / "pitch_web.mp4",
)


# ==========================================
# 3. SECTIONS BELOW THE HERO (white / light teal alternate)
# ==========================================
render_logo_strip("Global Forums", "Global Forums")

render_infographic()

render_card_carousel(
    section_title="Our Features",
    cards=[
        {"image": "features/products.jpg", "title": "My Listings",
         "description": "Set a price and photo for each product and choose what buyers see.",
         "link": "/Carbon_Link?view=listings", "link_text": "Open listings"},
        {"image": "features/calculation.jpg", "title": "Carbon Footprint Management",
         "description": "Enter a month on a canvas or one question at a time, then add life-cycle stages.",
         "link": "/Emission_Calculation", "link_text": "Open tool"},
        {"image": "features/report.jpg", "title": "Monthly Report",
         "description": "Footprints by product and buyer, charts, attached bills and buyer statements.",
         "link": "/Monthly_Report", "link_text": "View report"},
        {"image": "features/link.jpg", "title": "Carbon Link",
         "description": "Compare published per-unit footprints. Demo emission factors, illustrative only.",
         "link": "/Carbon_Link", "link_text": "Compare suppliers"},
    ],
)
