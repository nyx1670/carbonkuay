"""
Carbon Litmus — Carbon Link

The B2B marketplace: a buyer searches for a product and compares suppliers
on price AND carbon per unit, laid out as a card grid.

THE GAMING PROBLEM, AND WHY EVIDENCE IS ON EVERY CARD
-----------------------------------------------------
Rank suppliers by lowest carbon alone and the winner is whoever measured
least carefully: a self-declared guess beats a metered figure every time.
That would invert the whole point of the platform.

So every card carries its evidence level, the default sort puts evidence
ahead of a low number, and a self-declared figure is visibly marked. A
supplier who does the work should see that it paid off — that is what makes
rigour commercially rational rather than a handicap.

PHOTOS
------
Each card looks for assets/products/<Product>_<Supplier>.png — for example
assets/products/Nuts_Company_A.png. Drop a real photo in under that name
and it appears; no code change. Missing files fall back to a shared tile.
Run make_product_placeholders.py to create the question-mark versions.

WHAT IS AND IS NOT PUBLISHED HERE
---------------------------------
Cards show per-unit intensity, which the supplier opts into publishing.
They never show production volumes, buyer names, buyer quantities or the
supplier's site total — those stay in the private report.
"""

from __future__ import annotations

import base64
from pathlib import Path

import pandas as pd
import streamlit as st

import carbon_math as cm
from auth import UserStore
import listings
from data_import import ImportError_, load_factors, load_vocabularies
from monthly import build_monthly_report
from product_photos import resolve_photo
from storage import StorageError, Workspace
from ui_auth import GUEST_NAME, GUEST_USER, render_sidebar_account, require_login
from ui_common import inject_global_styles, render_navbar
from workspace_dataset import build_dataset

st.set_page_config(
    page_title="Carbon Litmus – Carbon Link",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_global_styles(hide_sidebar=False)
render_navbar(active="Carbon Link")

user = require_login()
render_sidebar_account()
company = st.session_state.get("auth_display_name", user)

APP_DIR = Path(__file__).resolve().parent.parent
FACTOR_SHEET = APP_DIR / "Carbon_Emission_Data_Sheet.xlsx"
PHOTO_DIR = APP_DIR / "assets" / "products"

workspace = Workspace()

STATUS_LABEL = {
    "THIRD_PARTY_VERIFIED": "✅ Third-party verified",
    "INTERNALLY_REVIEWED": "🔎 Internally reviewed",
    "EVIDENCE_ATTACHED": "📎 Evidence attached",
    "SELF_DECLARED": "✏️ Self-declared",
}
STATUS_RANK = {
    "THIRD_PARTY_VERIFIED": 3,
    "INTERNALLY_REVIEWED": 2,
    "EVIDENCE_ATTACHED": 1,
    "SELF_DECLARED": 0,
}
STATUS_COLOR = {
    "THIRD_PARTY_VERIFIED": "#1B5E20",
    "INTERNALLY_REVIEWED": "#1D5FA8",
    "EVIDENCE_ATTACHED": "#0F7C54",
    "SELF_DECLARED": "#8A6A43",
}

CARDS_PER_ROW = 5


@st.cache_data(show_spinner=False)
def _photo_uri(product: str, supplier: str, _mtime: float) -> str:
    """Inline the photo as a data URI.

    Streamlit cannot serve arbitrary local files inside raw HTML, and the
    cards are raw HTML so the tile can be one unit. Cached on the file's
    mtime, so uploading a new photo replaces the card immediately instead
    of showing the cached old one.
    """
    path = resolve_photo(product, supplier)
    if path is None:
        return ""
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def _photo_for(product: str, supplier: str) -> str:
    path = resolve_photo(product, supplier)
    mtime = path.stat().st_mtime if path else 0.0
    return _photo_uri(product, supplier, mtime)


def _build_catalogue() -> pd.DataFrame:
    """Listings across every supplier who opted in.

    This is the one read that crosses user boundaries, and it is
    deliberately narrow: per-unit intensity, price and evidence level.
    """
    factors = load_factors(FACTOR_SHEET)
    listings = workspace.marketplace_listings()
    if not listings:
        return pd.DataFrame()

    display_names = {u.username: u.display_name for u in UserStore().list_users()}
    display_names.setdefault(GUEST_USER, GUEST_NAME)
    intensity_cache: dict[tuple[str, str], dict | None] = {}
    rows = []

    for listing in listings:
        owner = listing["owner"]
        periods = workspace.list_periods(owner)
        if not periods:
            continue
        period = periods[-1]
        company = display_names.get(owner, owner)

        key = (owner, period)
        if key not in intensity_cache:
            try:
                dataset = build_dataset(workspace, owner, period,
                                        supplier_name=company)
                report = build_monthly_report(dataset, factors, company)
            except (cm.ValidationError, ImportError_, StorageError):
                intensity_cache[key] = None
            else:
                intensity_cache[key] = {
                    code: p.per_unit_kgco2e
                    for code, p in report.products.items()
                }

        per_unit = (intensity_cache[key] or {}).get(listing["product_code"])
        if per_unit is None:
            continue

        status = listing["review_status"]
        rows.append({
            "Product": listing["product_type"] or listing["product_code"],
            "Supplier": company,
            "Country": listing["location"],
            "Price (THB)": listing["price"],
            "kgCO₂e / unit": per_unit,
            "Unit": listing["unit"],
            "Evidence": STATUS_LABEL.get(status, status),
            "Period": period,
            "_status": status,
            "_owner": owner,
            "_code": listing["product_code"],
            "_rank": STATUS_RANK.get(status, 0),
        })
    return pd.DataFrame(rows)


@st.cache_data(show_spinner=False, ttl=30)
def _catalogue(_factor_mtime: float) -> pd.DataFrame:
    return _build_catalogue()


st.markdown(
    """
    <style>
    .cl-card {
        background: #161B26;
        border: 1px solid #2C3444;
        border-radius: 10px;
        overflow: hidden;
        /* A fixed minimum keeps every card in a row the same height, so the
           country/period line is not clipped on the taller ones. */
        min-height: 430px;
        margin-bottom: 18px;
        display: flex;
        flex-direction: column;
    }
    .cl-card img {
        width: 100%;
        aspect-ratio: 1 / 1;
        object-fit: cover;
        display: block;
        background: #0E1117;
    }
    .cl-card-body { padding: 10px 12px 16px 12px; flex: 1 1 auto; }
    .cl-title {
        font-size: 0.98rem; font-weight: 700; color: #FFFFFF;
        line-height: 1.25; margin-bottom: 2px;
    }
    .cl-supplier { font-size: 0.82rem; color: #AEB6C2; margin-bottom: 8px; }
    .cl-price {
        font-size: 1.25rem; font-weight: 700; color: #F2A33C;
        margin-bottom: 2px;
    }
    .cl-carbon { font-size: 0.86rem; color: #6EDCA8; margin-bottom: 10px; }
    .cl-badge {
        display: inline-block; padding: 2px 8px; border-radius: 999px;
        font-size: 0.72rem; color: #FFFFFF; white-space: nowrap;
    }
    .cl-country { font-size: 0.75rem; color: #8B93A1; margin-top: 6px; }
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("Carbon Link")

if not FACTOR_SHEET.exists():
    st.info("No factor sheet yet. Run `python3 make_dummy_data.py` to create it.")
    st.stop()

def browse() -> None:
    st.caption(
        "Compare suppliers on price and carbon per unit. Listings show per-unit "
        "intensity only — never production volumes, buyer names or site totals."
    )
    try:
        catalogue = _catalogue(FACTOR_SHEET.stat().st_mtime)
    except (ImportError_, cm.ValidationError, StorageError) as exc:
        st.error(str(exc))
        return

    if catalogue.empty:
        st.info(
            "No products are listed yet. A listing needs a registered product "
            "with a recipe, a saved month, and listing switched on under "
            "My listings."
        )
        return

    st.warning(
        "**Carbon figures are computed from placeholder emission factors.** "
        "They are illustrative and cannot be used to choose a supplier."
    )

    # ---------------------------------------------------------------------------
    # Search
    # ---------------------------------------------------------------------------

    col_search, col_country, col_sort = st.columns([2, 1, 1.6])

    with col_search:
        product = st.selectbox(
            "What do you want to buy?",
            ["All products"] + sorted(catalogue["Product"].unique()),
            help="From the central product catalogue, so the same product can be "
                 "compared across suppliers.",
        )
    with col_country:
        country = st.selectbox(
            "Country", ["Anywhere"] + sorted(catalogue["Country"].unique()))
    with col_sort:
        sort_by = st.selectbox(
            "Rank by",
            ["Evidence, then lowest carbon", "Lowest carbon", "Lowest price",
             "Best carbon per baht"],
            help="Evidence first is the default on purpose: ranking on carbon "
                 "alone rewards whoever measured least carefully.",
        )

    view = catalogue.copy()
    if product != "All products":
        view = view[view["Product"] == product]
    if country != "Anywhere":
        view = view[view["Country"] == country]

    if view.empty:
        st.info("Nothing matches that search.")
        return

    view["Carbon per THB"] = view["kgCO₂e / unit"] / view["Price (THB)"].replace(0, pd.NA)

    if sort_by == "Evidence, then lowest carbon":
        view = view.sort_values(["_rank", "kgCO₂e / unit"], ascending=[False, True])
    elif sort_by == "Lowest carbon":
        view = view.sort_values("kgCO₂e / unit")
    elif sort_by == "Lowest price":
        view = view.sort_values("Price (THB)")
    else:
        view = view.sort_values("Carbon per THB")

    only_evidenced = st.checkbox(
        "Only show listings with evidence behind them", value=False)
    if only_evidenced:
        view = view[view["_rank"] >= 1]
        if view.empty:
            st.info("No listing for that search has evidence attached yet.")
            return

    st.caption(f"{len(view)} listing(s)")

    # ---------------------------------------------------------------------------
    # Card grid
    # ---------------------------------------------------------------------------

    records = view.to_dict("records")
    for start in range(0, len(records), CARDS_PER_ROW):
        columns = st.columns(CARDS_PER_ROW)
        for column, row in zip(columns, records[start:start + CARDS_PER_ROW]):
            with column:
                uri = _photo_for(row["Product"], row["Supplier"])
                badge_color = STATUS_COLOR.get(row["_status"], "#0F7C54")
                st.markdown(
                    f"""
                    <div class="cl-card">
                        <img src="{uri}" alt="{row['Product']}">
                        <div class="cl-card-body">
                            <div class="cl-title">{row['Product']}</div>
                            <div class="cl-supplier">{row['Supplier']}</div>
                            <div class="cl-price">฿{row['Price (THB)']:,.2f}</div>
                            <div class="cl-carbon">
                                {row['kgCO₂e / unit']:.4f} kgCO₂e / {row['Unit']}
                            </div>
                            <span class="cl-badge" style="background:{badge_color};">
                                {row['Evidence']}
                            </span>
                            <div class="cl-country">
                                {row['Country']} · {row['Period']}
                            </div>
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    # ---------------------------------------------------------------------------
    # Compare one product across suppliers
    # ---------------------------------------------------------------------------

    if product != "All products" and len(view) > 1:
        st.divider()
        st.subheader(f"{product} — supplier comparison")

        st.bar_chart(view.set_index("Supplier")[["kgCO₂e / unit"]], height=260)

        cheapest = view.loc[view["Price (THB)"].idxmin()]
        cleanest = view.loc[view["kgCO₂e / unit"].idxmin()]
        best_evidence = view.loc[view["_rank"].idxmax()]

        a, b, c = st.columns(3)
        a.metric("Lowest price", cheapest["Supplier"],
                 f"฿{cheapest['Price (THB)']:,.2f}")
        b.metric("Lowest carbon", cleanest["Supplier"],
                 f"{cleanest['kgCO₂e / unit']:.4f} kg/unit")
        c.metric("Strongest evidence", best_evidence["Supplier"],
                 best_evidence["Evidence"])

        if cleanest["_rank"] < best_evidence["_rank"]:
            st.warning(
                f"**{cleanest['Supplier']}** shows the lowest carbon figure, but "
                f"it is {cleanest['Evidence'].split(' ', 1)[1].lower()}, while "
                f"**{best_evidence['Supplier']}** has stronger evidence behind a "
                "higher number. A lower figure is not automatically a better one — "
                "it may just be less carefully measured."
            )

        with st.expander("See the numbers as a table"):
            st.dataframe(
                view.drop(columns=["_rank", "_status", "_owner", "_code"]),
                use_container_width=True, hide_index=True,
                column_config={
                    "Price (THB)": st.column_config.NumberColumn(format="%.2f"),
                    "kgCO₂e / unit": st.column_config.NumberColumn(format="%.4f"),
                    "Carbon per THB": st.column_config.NumberColumn(format="%.5f"),
                },
            )

    st.divider()
    st.caption(
        "Per-unit figures are published by each supplier for their own products. "
        "Carbon Litmus computes them from supplier-entered data and cannot verify "
        "them: third-party verification requires an accredited, independent body. "
        "Evidence labels describe what supports a figure, not that it has been "
        "audited."
    )


default_mine = st.query_params.get("view") == "listings"
view_name = st.radio(
    "View", [listings.BROWSE, listings.MINE], index=int(default_mine),
    horizontal=True, key=listings.VIEW_KEY, label_visibility="collapsed")

if view_name == listings.MINE:
    def shown_to_buyers() -> set[str]:
        """This supplier's products that the marketplace really displays."""
        rows = _build_catalogue()
        return set() if rows.empty else set(rows.loc[rows["_owner"] == user, "_code"])

    listings.render(
        user, company, Workspace(),
        load_vocabularies(FACTOR_SHEET).materials, _catalogue.clear,
        shown_to_buyers())
else:
    browse()
