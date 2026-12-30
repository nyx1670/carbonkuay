"""Carbon Litmus — Charts and Comparison."""

from __future__ import annotations

from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import analytics
import carbon_math as cm
from data_import import ImportError_, load_factors
from factors import factors_for
from monthly import build_monthly_report
from storage import StorageError, Workspace
from ui_auth import render_sidebar_account, require_login
from ui_common import inject_global_styles, render_navbar
from workspace_dataset import build_dataset

st.set_page_config(page_title="Carbon Litmus – Charts and Comparison",
                   layout="wide", initial_sidebar_state="collapsed")
inject_global_styles(hide_sidebar=True)
render_navbar(active="Charts and Comparison")

user = require_login()
render_sidebar_account()

FACTOR_SHEET = Path(__file__).resolve().parent.parent / "Carbon_Emission_Data_Sheet.xlsx"
BLUE = "#338ced"
PARTS = ["Fuel (Scope 1)", "Electricity (Scope 2)", "Materials (Scope 3)",
         "Other stages"]
PART_COLORS = ["#338ced", "#e76624", "#00A850", "#d28e05"]

workspace = Workspace()
company = st.session_state.get("auth_display_name", user)

st.title("Charts and Comparison")

periods = workspace.list_periods(user)
if not periods:
    st.info("Save a month first. The charts are drawn from saved months.")
    st.page_link("pages/1_Emission_Calculation.py", label="Enter a month")
    st.stop()

sheet = load_factors(FACTOR_SHEET)
reports, broken = {}, []
for month in periods:
    try:
        reports[month] = build_monthly_report(
            build_dataset(workspace, user, month, supplier_name=company),
            factors_for(workspace, user, month, sheet), company)
    except (cm.ValidationError, ImportError_, StorageError) as exc:
        broken.append(f"{month}: {exc}")
for problem in broken:
    st.warning(f"Left out of the charts. {problem}")
if not reports:
    st.stop()


def bars(rows: list[dict], label: str, value: str = "kgCO2e",
         fmt: str = ",.0f") -> None:
    """One series of horizontal bars, largest first, with values written on."""
    frame = pd.DataFrame(rows)
    # Each name sits above its bar, so long names take no width from the bars
    # on a phone. Values are written on the bars, so there is no value axis.
    order = frame.sort_values(value, ascending=False)[label].tolist()
    base = alt.Chart(frame).encode(
        y=alt.Y(f"{label}:N", sort=order, axis=None),
        tooltip=[label, alt.Tooltip(f"{value}:Q", format=fmt)])
    x = alt.X(f"{value}:Q", axis=None, scale=alt.Scale(
        domain=[0, float(frame[value].max()) * 1.18 or 1]))
    marks = base.mark_bar(
        color=BLUE, cornerRadiusEnd=4, size=14, yOffset=9).encode(x=x)
    numbers = base.mark_text(
        align="left", dx=6, dy=9, color="#c3c2b7", fontSize=15).encode(
        x=x, text=alt.Text(f"{value}:Q", format=fmt))
    names = base.mark_text(
        align="left", dy=-11, color="#ffffff", fontSize=15).encode(
        x=alt.value(0), text=f"{label}:N")
    st.altair_chart(
        (marks + numbers + names).properties(height=48 * len(frame)),
        use_container_width=True)


month = st.selectbox("Month", list(reports), index=len(reports) - 1)
report = reports[month]
if report.factors_are_placeholder:
    st.caption("Drawn from placeholder or unverified factors: illustrative only.")

st.subheader("Where it comes from")
st.caption("All stages entered, in kgCO₂e.")
bars(analytics.by_source(report), "Source")

left, right = st.columns(2)
with left:
    st.subheader("By product")
    st.caption("Materials, energy and fuel, in kgCO₂e.")
    bars(analytics.by_product(report), "Product")
with right:
    st.subheader("By buyer")
    st.caption("Materials, energy and fuel, in kgCO₂e.")
    buyers = analytics.by_buyer(report)
    if buyers:
        bars(buyers, "Buyer")
    else:
        st.info("No buyers recorded for this month.")

st.subheader("Month by month")
# Our own legend: the chart's is cut off on a phone instead of wrapping.
st.markdown("".join(
    f"<span style='display:inline-block;margin-right:18px;font-size:15px'>"
    f"<span style='color:{color};font-size:15px'>&#9632;</span> {part}</span>"
    for part, color in zip(PARTS, PART_COLORS)), unsafe_allow_html=True)
st.caption("kgCO₂e")
trend = pd.DataFrame(
    [row for period, r in reports.items() for row in analytics.trend_rows(period, r)])
st.altair_chart(
    alt.Chart(trend[trend["kgCO2e"] > 0]).mark_bar(
        size=28, stroke="#0E1117", strokeWidth=2).encode(
        x=alt.X("Month:O", title=None, axis=alt.Axis(labelAngle=-40)),
        y=alt.Y("kgCO2e:Q", title=None),
        color=alt.Color("Part:N", legend=None,
                        scale=alt.Scale(domain=PARTS, range=PART_COLORS)),
        order=alt.Order("order:Q"),
        tooltip=["Month", "Part", alt.Tooltip("kgCO2e:Q", format=",.0f")],
    ).transform_calculate(order=f"indexof({PARTS}, datum.Part)")
    .properties(height=300),
    use_container_width=True)

st.subheader("The same month in another country")
st.caption("Only the factory's electricity grid changes. Materials, fuel and "
           "the amounts stay as they were.")
factors = factors_for(workspace, user, month, sheet)
grids = {c: factors.for_country_electricity(c).value
         for c in sorted(sheet.country_electricity)}
grids.update(analytics.EXTRA_GRIDS)
countries = analytics.by_country(report, grids)
bars(countries, "Country")
st.caption("Sweden is for comparison only, with a placeholder factor of "
           f"{analytics.EXTRA_GRIDS['Sweden']} kgCO₂e per kWh.")

with st.expander("The numbers as tables"):
    st.dataframe(pd.DataFrame(analytics.by_source(report)), hide_index=True,
                 use_container_width=True)
    st.dataframe(trend, hide_index=True, use_container_width=True)
    st.dataframe(pd.DataFrame(countries), hide_index=True, use_container_width=True)
st.download_button(
    "Download the country comparison (CSV)",
    data=pd.DataFrame(countries).to_csv(index=False).encode("utf-8"),
    file_name=f"CarbonLitmus_countries_{month}.csv", mime="text/csv")
st.write("")
st.page_link("pages/6_Monthly_Report.py", label="Open the monthly report")
