"""
"My listings" on Carbon Link: what a supplier shows buyers.

Products are created on the Carbon Footprint Management page, with their
recipe. Here each one gets a price, a photo, an evidence level and the
switch that publishes it. Recipe changes and deletion are under "Advanced".
"""

from __future__ import annotations

import json
from typing import Callable

import pandas as pd
import streamlit as st

import evidence_store
from product_photos import (
    ACCEPTED_TYPES,
    MAX_UPLOAD_BYTES,
    PhotoError,
    delete_photo,
    has_custom_photo,
    resolve_photo,
    save_photo,
)

FOOTPRINT_PAGE = "pages/1_Emission_Calculation.py"
CARBON_LINK_PAGE = "pages/7_Carbon_Link.py"
VIEW_KEY = "link_view"
BROWSE, MINE = "Browse suppliers", "My listings"

REVIEW_STATUSES = ["SELF_DECLARED", "EVIDENCE_ATTACHED", "INTERNALLY_REVIEWED"]

_FLASH = "listing_flash"


def open_listings_button(label: str = "Set price, photo and listing") -> None:
    """A link to this tab from another page."""
    if st.button(label, use_container_width=True, key="open_listings"):
        st.session_state[VIEW_KEY] = MINE
        st.switch_page(CARBON_LINK_PAGE)


def visibility(workspace, user: str, code: str, listed: bool, price: float,
               shown: set[str]) -> str:
    """Says in plain words whether buyers can see this product."""
    if not listed:
        return "Hidden from buyers."
    periods = workspace.list_periods(user)
    if not periods or not workspace.get_monthly(user, periods[-1]).production.get(code):
        return ("Switched on, but buyers see it only once your latest saved "
                "month includes it.")
    if code not in shown:
        return ("Buyers cannot see this: your latest month's numbers no longer "
                "fit the recipe. Check them on Carbon Footprint Management.")
    if price <= 0:
        return "Listed without a price. Add one so buyers can compare."
    return "Buyers can see this."


def _done(message: str, on_change: Callable[[], None]) -> None:
    on_change()
    st.session_state[_FLASH] = message
    st.rerun()


def _photo(code: str, company: str, on_change) -> None:
    current = resolve_photo(code, company)
    if current:
        st.image(str(current), use_container_width=True,
                 caption=None if has_custom_photo(code, company)
                 else "No photo uploaded yet")
    replacement = st.file_uploader(
        "Photo", type=ACCEPTED_TYPES, key=f"photo:{code}",
        help=f"Up to {MAX_UPLOAD_BYTES // 1024 // 1024} MB. Cropped square and "
             "re-saved, which strips camera metadata such as GPS location.")
    if replacement is not None and st.button("Upload this photo", key=f"up:{code}"):
        try:
            save_photo(replacement.getvalue(), code, company)
        except PhotoError as exc:
            st.error(str(exc))
        else:
            _done("Photo updated.", on_change)
    if has_custom_photo(code, company) and st.button("Remove photo", key=f"rm:{code}"):
        delete_photo(code, company)
        _done("Photo removed.", on_change)


def _recipe(code: str, record, workspace, user: str, materials: list[str],
            on_change) -> None:
    chosen = st.multiselect(
        "Materials", materials, key=f"mats:{code}",
        default=[m for m in record.recipe_materials if m in materials])
    amounts = {
        m: st.number_input(
            f"{m} (kg per unit)", min_value=0.0, step=0.001, format="%.4f",
            value=float(record.recipe_materials.get(m, 0.0)), key=f"kg:{code}:{m}")
        for m in chosen}
    kwh = st.number_input(
        "Electricity (kWh per unit)", min_value=0.0, step=0.01, format="%.3f",
        value=float(record.recipe_kwh_per_unit), key=f"kwh:{code}")
    if st.button("Save recipe", key=f"recipe:{code}"):
        kept = {m: v for m, v in amounts.items() if v > 0}
        if not kept:
            st.error("Give at least one material a kg-per-unit above zero.")
        elif kwh <= 0:
            st.error("Electricity per unit must be above zero.")
        else:
            record.recipe_materials = kept
            record.recipe_kwh_per_unit = kwh
            workspace.save_product(user, record)
            _done(f"Saved the recipe for {code}.", on_change)


def _delete(code: str, workspace, user: str, on_change) -> None:
    used = [p for p in workspace.list_periods(user)
            if code in workspace.get_monthly(user, p).production]
    if used:
        st.warning(f"{code} has production saved in {', '.join(used)}. Deleting "
                   "it leaves those months unreportable until you remove its "
                   "production there.")
    sure = st.checkbox(f"Yes, permanently delete {code}", key=f"sure:{code}")
    if st.button("Delete permanently", disabled=not sure, key=f"del:{code}"):
        workspace.delete_product(user, code)
        st.session_state.pop(f"sure:{code}", None)
        _done(f"Deleted {code}.", on_change)


def _card(code: str, workspace, user: str, company: str, materials: list[str],
          on_change, shown: set[str]) -> None:
    record = workspace.get_product(user, code)
    with st.container(border=True):
        photo_col, form_col = st.columns([1, 2])
        with photo_col:
            _photo(code, company, on_change)
        with form_col:
            st.subheader(code)
            st.caption(", ".join(f"{m} {v:g} kg" for m, v in
                                 record.recipe_materials.items())
                       + f" · {record.recipe_kwh_per_unit:g} kWh per unit"
                       if record.has_recipe else "No recipe yet (see Advanced).")
            price = st.number_input(
                "Price per unit (THB)", min_value=0.0, step=0.5,
                value=float(record.price), key=f"price:{code}")
            status = st.selectbox(
                "Evidence level", REVIEW_STATUSES, key=f"status:{code}",
                index=REVIEW_STATUSES.index(record.review_status)
                if record.review_status in REVIEW_STATUSES else 0)
            listed = st.toggle("List on Carbon Link", key=f"listed:{code}",
                               value=record.listed_on_carbon_link)
            st.caption(visibility(workspace, user, code,
                                  record.listed_on_carbon_link, record.price,
                                  shown))
            if st.button("Save", type="primary", key=f"save:{code}"):
                months = workspace.list_periods(user)
                if listed and price <= 0:
                    st.error("Enter a price above zero before listing.")
                elif (status == "EVIDENCE_ATTACHED"
                      and status != record.review_status
                      and not (months and evidence_store.listing(
                          workspace, user, months[-1]))):
                    st.error("Attach a bill to your latest saved month first "
                             "(Monthly Report, Evidence).")
                else:
                    record.price = price
                    record.review_status = status
                    record.listed_on_carbon_link = listed
                    workspace.save_product(user, record)
                    _done(f"Saved {code}.", on_change)
        with st.expander("Advanced: recipe, boundary, delete"):
            _recipe(code, record, workspace, user, materials, on_change)
            st.divider()
            st.code(record.profile.boundary_statement(), language=None)
            if not record.profile.is_full_pcf:
                st.caption("Partial footprint. Reports for this product say so "
                           "and list what is excluded.")
            st.divider()
            _delete(code, workspace, user, on_change)


def _export(codes: list[str], workspace, user: str) -> None:
    with st.expander("Export products and recipes"):
        st.download_button(
            "Download (JSON)",
            data=json.dumps(workspace.export_products(user), indent=2,
                            ensure_ascii=False),
            file_name=f"carbonlitmus_products_{user}.json",
            mime="application/json", use_container_width=True)
        rows = []
        for code in codes:
            record = workspace.get_product(user, code)
            rows += [{"product": code, "material": material, "kg_per_unit": kg,
                      "kwh_per_unit": record.recipe_kwh_per_unit,
                      "effective_from": record.effective_from}
                     for material, kg in record.recipe_materials.items()]
        if rows:
            st.download_button(
                "Download recipes (CSV)", data=pd.DataFrame(rows).to_csv(index=False),
                file_name=f"carbonlitmus_recipes_{user}.csv", mime="text/csv",
                use_container_width=True)


def render(user: str, company: str, workspace, materials: list[str],
           on_change: Callable[[], None], shown: set[str]) -> None:
    # A fixed slot: a message that comes and goes would shift everything below
    # it, and Streamlit would then close whatever section was open.
    banner = st.empty()
    if _FLASH in st.session_state:
        banner.success(st.session_state.pop(_FLASH))
    codes = workspace.list_products(user)
    if not codes:
        st.info("Nothing to list yet. Add a product on Carbon Footprint "
                "Management and it appears here.")
        st.page_link(FOOTPRINT_PAGE, label="Open Carbon Footprint Management")
        return
    st.caption("Listings show per-unit carbon only, never your volumes, buyer "
               "names or site total.")
    for code in codes:
        _card(code, workspace, user, company, materials, on_change, shown)
    _export(codes, workspace, user)
