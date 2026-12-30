"""Carbon Litmus — Emission Factors: see them, change them, see who did."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

import factors as factor_book
import lifecycle
import wizard
from data_import import load_factors
from storage import Workspace
from ui_auth import render_sidebar_account, require_login
from ui_common import inject_global_styles, render_navbar

st.set_page_config(page_title="Carbon Litmus – Emission Factors",
                   layout="wide", initial_sidebar_state="collapsed")
inject_global_styles(hide_sidebar=True)
render_navbar(active="Emission Factors")

user = require_login()
render_sidebar_account()

FACTOR_SHEET = Path(__file__).resolve().parent.parent / "Carbon_Emission_Data_Sheet.xlsx"
workspace = Workspace()
company = st.session_state.get("auth_display_name", user)

st.title("Emission Factors")
st.caption("A change applies from the month you choose. Earlier months keep "
           "their old value. Reports say when a factor was entered by you.")

sheet = load_factors(FACTOR_SHEET)
reference = factor_book.with_stages(sheet)
NAMES = {**{fid: name for name, fid in sheet.by_name.items()}, **lifecycle.NAMES}
ids = sorted(reference.factors, key=lambda f: NAMES.get(f, f))

if "ef_flash" in st.session_state:
    level, message = st.session_state.pop("ef_flash")
    getattr(st, level)(message)

saved_months = workspace.list_periods(user)
as_of = st.text_input(
    "Show the values in force in (YYYY-MM)",
    value=saved_months[-1] if saved_months else wizard.next_period(saved_months),
    key="ef_asof").strip()
if not wizard.valid_period(as_of):
    st.error("Write the month as YYYY-MM, for example 2026-11.")
    st.stop()

current = factor_book.factors_for(workspace, user, as_of, sheet)
rows = []
for fid in ids:
    now, base = current.factors[fid], reference.factors[fid]
    mine = factor_book.is_self_entered(now)
    rows.append({
        "Factor": NAMES.get(fid, fid), "per": now.denominator_unit,
        "In use": now.value, "Reference": base.value,
        "Status": ("Entered by you, flagged" if mine and factor_book.is_flagged(
                       now.value, base.value)
                   else "Entered by you" if mine else "Placeholder"
                   if "placeholder" in base.version else "Reference"),
        "Source": now.source,
    })
st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
st.caption(f"Flagged means more than {factor_book.FLAG_ABOVE:.0%} away from the "
           "reference value. No review committee is connected yet, so a flag is "
           "a mark for whoever reads this table.")

st.subheader("Change a factor")
chosen = st.selectbox("Factor", ids, format_func=lambda f: NAMES.get(f, f),
                      key="ef_factor")
base = reference.factors[chosen]
value = st.number_input(
    f"New value (kgCO₂e per {base.denominator_unit})", min_value=0.0,
    format="%.4f", value=float(current.factors[chosen].value), key=f"ef_value:{chosen}")
start = st.text_input("From month (YYYY-MM)", value=as_of, key="ef_from").strip()
source = st.text_input("Where does this value come from?", key=f"ef_source:{chosen}",
                       placeholder="For example: utility's 2026 disclosure")
if value > 0 and factor_book.is_flagged(value, base.value):
    st.warning(f"This is more than {factor_book.FLAG_ABOVE:.0%} from the "
               f"reference value {base.value:g}. It will be flagged.")

affected = [p for p in saved_months if wizard.valid_period(start) and p >= start]
confirmed = True
if affected:
    confirmed = st.checkbox(
        f"This recalculates saved months ({', '.join(affected)}). Statements "
        "already sent will no longer match. Go ahead.", key=f"ef_ok:{chosen}:{start}")


def _change(new_value: float | None) -> None:
    if not wizard.valid_period(start):
        st.error("Write the month as YYYY-MM.")
        return
    try:
        factor_book.add_change(workspace, user, chosen, new_value, start, source,
                               company)
    except ValueError as exc:
        st.error(str(exc))
        return
    what = "back to the reference value" if new_value is None else f"{new_value:g}"
    st.session_state["ef_flash"] = (
        "success", f"{NAMES.get(chosen, chosen)} is {what} from {start}.")
    st.rerun()


save_col, reset_col = st.columns(2)
if save_col.button("Save the new value", type="primary", disabled=not confirmed,
                   use_container_width=True):
    _change(value)
history = workspace.get_overrides(user)
if history.get(chosen) and reset_col.button(
        "Go back to the reference value", disabled=not confirmed,
        use_container_width=True):
    _change(None)

if history:
    st.subheader("Changes made")
    st.dataframe(pd.DataFrame([
        {"When": e["changed_at"][:16].replace("T", " "), "Who": e["changed_by"],
         "Factor": NAMES.get(fid, fid),
         "Value": "reference" if e["value"] is None else f"{e['value']:g}",
         "From": e["from"], "Source": e["source"]}
        for fid, entries in history.items() for e in entries
    ]).sort_values("When", ascending=False), hide_index=True,
        use_container_width=True)
