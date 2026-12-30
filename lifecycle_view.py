"""
The "Life cycle" view of Carbon Footprint Management: what happens before
the material arrives, to the waste, and after the product leaves.
"""

from __future__ import annotations

import streamlit as st

import carbon_math as cm
import lifecycle
import wizard
from data_import import ImportError_
from monthly import build_monthly_report
from storage import StorageError
from workspace_dataset import build_dataset


def _mass(kg: float) -> str:
    return f"{kg / 1000:,.2f} tCO₂e" if abs(kg) >= 1000 else f"{kg:,.0f} kgCO₂e"


def _numbers(title: str, help_text: str, names, saved: dict, key: str) -> dict:
    st.markdown(f"**{title}**")
    st.caption(help_text)
    columns = st.columns(len(names))
    return {
        name: column.number_input(
            name, min_value=0.0, value=saved.get(name), placeholder="0",
            key=f"{key}:{name}")
        for name, column in zip(names, columns)
    }


def render(user: str, company: str, workspace, factors_at) -> None:
    saved_months = workspace.list_periods(user)
    default = saved_months[-1] if saved_months else wizard.next_period(saved_months)
    period = st.text_input("Month (YYYY-MM)", value=default, key="lc_month").strip()
    if not wizard.valid_period(period):
        st.error("Write the month as YYYY-MM, for example 2026-11.")
        return
    st.caption("Enter what you know and leave the rest blank. Blank stages are "
               "left out, and reports say which ones.")

    data = workspace.get_lifecycle(user, period)
    key = f"lc:{period}"
    with st.form(key):
        entries = {
            "inbound": _numbers(
                "Transport in", "Tonne-kilometres: tonnes carried × km.",
                list(lifecycle.MODES), data.get("inbound", {}), f"{key}:in"),
            "outbound": _numbers(
                "Transport out", "Tonne-kilometres to your customers.",
                list(lifecycle.MODES), data.get("outbound", {}), f"{key}:out"),
            "packaging": _numbers(
                "Packaging", "Kilograms used this month.",
                list(lifecycle.PACKAGING), data.get("packaging", {}), f"{key}:pkg"),
            "waste": _numbers(
                "Waste", "Kilograms sent for treatment, including scrap and "
                "spent coolant.",
                list(lifecycle.TREATMENTS), data.get("waste", {}), f"{key}:waste"),
        }
        products = workspace.list_products(user)
        if products:
            st.markdown("**Product use**")
            st.caption("Electricity one unit uses over its whole life. Most "
                       "fasteners and tools use none. The factory country's grid "
                       "factor is applied, even if the product is used elsewhere.")
            entries["use"] = {
                code: st.number_input(
                    f"{code} (kWh per unit)", min_value=0.0, format="%.4f",
                    value=data.get("use", {}).get(code), placeholder="0",
                    key=f"{key}:use:{code}")
                for code in products}
        options = ["Not entered"] + lifecycle.END_TREATMENTS
        current = data.get("end_of_life")
        st.markdown("**End of life**")
        treatment = st.selectbox(
            "What happens to the product when it is thrown away?", options,
            index=options.index(current) if current in options else 0,
            key=f"{key}:eol")
        entries["end_of_life"] = treatment
        saved = st.form_submit_button("Save", type="primary")
    if saved:
        data = lifecycle.clean(entries)
        workspace.save_lifecycle(user, period, data)
        st.success(f"Saved the life-cycle entries for {period}.")

    if period not in saved_months:
        st.info(f"{period} has no saved production yet. These entries join the "
                "report once you save the month.")
        return
    try:
        report = build_monthly_report(
            build_dataset(workspace, user, period, supplier_name=company),
            factors_at(period), company)
    except (cm.ValidationError, ImportError_, StorageError) as exc:
        st.error(str(exc))
        return
    left, right = st.columns(2)
    left.metric("Materials, energy and fuel", _mass(report.total_kgco2e))
    right.metric("Life cycle, with your entries", _mass(report.life_cycle_total))
    st.caption("The new factors are placeholders until you replace them.")
    st.page_link("pages/12_Charts.py", label="See it as a chart")
    st.page_link("pages/13_Emission_Factors.py", label="Change a factor")
