"""
Carbon Litmus — Monthly Report

The "Report Monthly Data" box from the flow diagram. Six tabs: a whole
summary, the per-product breakdown, the reconciliation, the buyer split,
a preview of exactly what one buyer receives, and the audit trail.

The supplier view and the buyer view are built from different objects, not
from one object with fields hidden. A hidden field is one rendering mistake
away from being shown; a field never passed in cannot be.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

import carbon_math as cm
import evidence_view
import flow_chart
import lifecycle
from data_import import ImportError_, load_factors
from factors import factors_for
from monthly import build_monthly_report, buyer_view
from reports_pdf import buyer_report_pdf, supplier_report_pdf
from storage import StorageError, Workspace
from ui_auth import render_sidebar_account, require_login
from ui_common import inject_global_styles, render_navbar
from workspace_dataset import build_dataset

st.set_page_config(
    page_title="Carbon Litmus – Monthly Report",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_global_styles(hide_sidebar=False)
render_navbar(active="Monthly Report")

user = require_login()
render_sidebar_account()

APP_DIR = Path(__file__).resolve().parent.parent
FACTOR_SHEET = APP_DIR / "Carbon_Emission_Data_Sheet.xlsx"

workspace = Workspace()


@st.cache_data(show_spinner=False)
def _factors(mtime: float):
    return load_factors(FACTOR_SHEET)


st.title("Monthly Report")

if not FACTOR_SHEET.exists():
    st.error(
        "Carbon_Emission_Data_Sheet.xlsx is missing. Run "
        "`python3 make_dummy_data.py` to generate it."
    )
    st.stop()

try:
    sheet = _factors(FACTOR_SHEET.stat().st_mtime)
except ImportError_ as exc:
    st.error(str(exc))
    st.stop()

periods = workspace.list_periods(user)
if not periods:
    st.info("No monthly data saved yet.")
    st.page_link("pages/1_Emission_Calculation.py", label="Enter a month")
    st.stop()

period = st.selectbox("Reporting period", periods, index=len(periods) - 1)
company = st.session_state.get("auth_display_name", user)

factors = factors_for(workspace, user, period, sheet)
if factors.all_placeholder:
    st.warning(
        "**The emission factors in use are placeholders or your own unverified "
        "values.** Figures below are illustrative, not a real footprint, and "
        "must not be presented as verified or certified."
    )

try:
    dataset = build_dataset(workspace, user, period, supplier_name=company)
    report = build_monthly_report(dataset, factors, company)
except (cm.ValidationError, ImportError_, StorageError) as exc:
    st.error(str(exc))
    st.stop()

month = workspace.get_monthly(user, period)
fuel_unit = month.fuel_unit or "unit"
fuel_label = f"Fuel – {month.fuel_type}" if month.fuel_type else "Fuel"


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _red_for(pct: float) -> str:
    """Background shading that gets redder as a share of the product's own
    footprint grows. 70% looks alarming; 5% barely tints.

    Text stays light at every level. An earlier version switched to dark
    text below 55%, which was written for a light table -- on the dark
    theme those cells came out dark-on-dark and unreadable.
    """
    if pct <= 0:
        return ""
    intensity = min(max(pct, 0.0), 100.0) / 100.0
    alpha = round(0.18 + 0.70 * intensity, 3)
    weight = "font-weight: 700;" if intensity >= 0.5 else ""
    return (
        f"background-color: rgba(198, 40, 40, {alpha}); "
        f"color: #FFFFFF; {weight}"
    )


def _mass(kg: float) -> str:
    """kg below a tonne, tonnes above -- a six-figure kg value does not fit
    in a metric tile and gets truncated to '447,588 k…'."""
    if abs(kg) >= 1000:
        return f"{kg / 1000:,.1f} tCO₂e"
    return f"{kg:,.0f} kgCO₂e"


a, b, c, d = st.columns(4)
a.metric("Period", report.period)
b.metric("Site total", _mass(report.total_kgco2e))
c.metric("Allocated to buyers", _mass(report.allocated_kgco2e))
d.metric("Products", len(report.products))

(tab_flow, tab_summary, tab_products, tab_recon, tab_buyers,
 tab_preview, tab_audit, tab_evidence) = st.tabs(
    ["Flow", "Whole summary", "By product", "Reconciliation", "By buyer",
     "Buyer report preview", "Audit", "Evidence"]
)
with tab_evidence:
    evidence_view.render(workspace, user, period)

# ---------------------------------------------------------------------------
with tab_flow:
    st.iframe(flow_chart.svg(*flow_chart.build(report, month)), height="content")
    note = ("Read left to right: what went in, the scope it counts under, the "
            "total, and where it ended up. Point at a band for its figure.")
    if report.by_stage():
        note += (" It includes the life-cycle stages you entered, so the total "
                 "and the buyers' shares are larger than the figures above.")
    st.caption(note)

# ---------------------------------------------------------------------------
with tab_summary:
    st.subheader(f"{report.supplier} — {report.period}")

    scopes = report.by_scope()
    s1, s2, s3 = st.columns(3)
    s1.metric("Scope 1 · on-site fuel", _mass(scopes["SCOPE_1"]))
    s2.metric("Scope 2 · electricity", _mass(scopes["SCOPE_2_LOCATION"]))
    s3.metric("Scope 3 · materials", _mass(scopes["SCOPE_3_UPSTREAM"]))

    if report.by_stage():
        st.markdown("**Life cycle, including the stages you entered**")
        st.dataframe(
            pd.DataFrame(
                [{"Stage": "Materials, energy and fuel",
                  "kgCO₂e": report.total_kgco2e}]
                + [{"Stage": lifecycle.STAGES[s], "kgCO₂e": v}
                   for s, v in report.by_stage().items()]
                + [{"Stage": "Life-cycle total", "kgCO₂e": report.life_cycle_total}]),
            use_container_width=True, hide_index=True,
            column_config={"kgCO₂e": st.column_config.NumberColumn(format="%,.0f")},
        )
    else:
        st.caption("Transport, packaging, waste, use and end of life are not "
                   "entered for this month.")
    st.page_link("pages/12_Charts.py", label="Charts and comparison")

    st.markdown("**Where it went**")
    st.dataframe(
        pd.DataFrame([
            {"Line": "Attributed to buyers",
             "kgCO₂e": report.allocated_kgco2e},
            {"Line": "Unsold or unnamed customers",
             "kgCO₂e": sum(p.total_kgco2e for p in report.products.values())
             - report.allocated_kgco2e},
            {"Line": "Site overhead (not attributed to products)",
             "kgCO₂e": report.overhead_kgco2e},
            {"Line": "Site total", "kgCO₂e": report.total_kgco2e},
        ]),
        use_container_width=True, hide_index=True,
        column_config={"kgCO₂e": st.column_config.NumberColumn(format="%,.0f")},
    )

    st.markdown("**Activity this period**")
    st.dataframe(
        pd.DataFrame([
            {"Measure": "Products reported", "Value": f"{len(report.products)}"},
            {"Measure": "Buyers", "Value": f"{len(report.buyers())}"},
            {"Measure": "Electricity metered",
             "Value": f"{month.total_electricity_kwh:,.0f} kWh"},
            {"Measure": "Of which production",
             "Value": ("estimated from recipes (no sub-meter)"
                       if month.production_kwh_estimated
                       else f"{month.production_electricity_kwh:,.0f} kWh")},
            {"Measure": "Site overhead electricity",
             "Value": f"{report.overhead_electricity_kwh:,.0f} kWh"},
            {"Measure": f"On-site fuel ({month.fuel_type or '—'})",
             "Value": f"{month.fuel_quantity:,.0f} {fuel_unit}"},
        ]),
        use_container_width=True, hide_index=True,
    )

    st.markdown("**kgCO₂e per unit**")
    st.bar_chart(
        pd.DataFrame([
            {"Product": name, "Per unit": p.per_unit_kgco2e}
            for name, p in sorted(report.products.items())
        ]).set_index("Product"),
        height=280,
    )

    st.divider()
    st.markdown("**Download the supplier report**")
    st.caption(
        "By product, the reconciliation and the buyer split, in one PDF with "
        "the Carbon Litmus letterhead. This is your internal copy — it shows "
        "every buyer, so do not send it to one of them."
    )
    st.download_button(
        "Download full report (PDF)",
        data=supplier_report_pdf(report),
        file_name=f"CarbonLitmus_{report.supplier}_{report.period}.pdf".replace(" ", "_"),
        mime="application/pdf",
        use_container_width=True,
        type="primary",
    )

# ---------------------------------------------------------------------------
with tab_products:
    materials = sorted({
        m for p in report.products.values() for m in p.material_kgco2e
    })

    # WHY THIS TOGGLE EXISTS
    # ----------------------
    # The percentages used to be row-wise only -- each stream's share of
    # that product's own footprint -- which reads like a column that should
    # sum to 100% and does not. Both questions are legitimate:
    #   "what dominates THIS product?"        -> share of product (row)
    #   "where did MY ALUMINIUM go?"          -> share of stream (column)
    # So the basis is now stated and switchable, instead of guessed at.
    basis = st.radio(
        "Show percentages as",
        ["Share of this product's own footprint (row adds to 100%)",
         "Share of that stream across products (column adds to 100%)"],
        horizontal=False, key="pct_basis",
    )
    row_wise = basis.startswith("Share of this product")

    column_totals = {
        f"{m} (kgCO₂e)": sum(
            p.material_kgco2e.get(m, 0.0) for p in report.products.values()
        )
        for m in materials
    }
    column_totals["Electricity (kgCO₂e)"] = sum(
        p.electricity_kgco2e for p in report.products.values())
    column_totals[f"{fuel_label} (kgCO₂e)"] = sum(
        p.fuel_kgco2e for p in report.products.values())

    def _cell(value: float, product_total: float, column: str) -> tuple[str, float]:
        if not value:
            return "—", 0.0
        if row_wise:
            pct = value / product_total * 100 if product_total else 0.0
        else:
            denominator = column_totals.get(column, 0.0)
            pct = value / denominator * 100 if denominator else 0.0
        return f"{value:,.0f} ({pct:.0f}%)", pct

    display_rows, pct_rows = [], []
    for name, p in sorted(report.products.items()):
        total = p.total_kgco2e or 1.0
        display = {"Product": name, "Units made": f"{p.units_produced:,.0f}"}
        pcts = {"Product": 0.0, "Units made": 0.0}

        for material in materials:
            column = f"{material} (kgCO₂e)"
            text, pct = _cell(p.material_kgco2e.get(material, 0.0), total, column)
            display[column], pcts[column] = text, pct

        column = "Electricity (kgCO₂e)"
        display[column], pcts[column] = _cell(p.electricity_kgco2e, total, column)

        column = f"{fuel_label} (kgCO₂e)"
        display[column], pcts[column] = _cell(p.fuel_kgco2e, total, column)

        display["Total (kgCO₂e)"] = f"{p.total_kgco2e:,.0f}"
        display["Per unit (kgCO₂e)"] = f"{p.per_unit_kgco2e:.4f}"
        display["Evidence"] = p.review_status.replace("_", " ").title()
        pcts["Total (kgCO₂e)"] = pcts["Per unit (kgCO₂e)"] = pcts["Evidence"] = 0.0

        display_rows.append(display)
        pct_rows.append(pcts)

    # A totals row makes the column arithmetic checkable at a glance -- and
    # shows that the stream figures really do add up.
    totals_row = {"Product": "ALL PRODUCTS", "Units made": "—"}
    for column, value in column_totals.items():
        totals_row[column] = f"{value:,.0f}"
    totals_row["Total (kgCO₂e)"] = (
        f"{sum(p.total_kgco2e for p in report.products.values()):,.0f}")
    totals_row["Per unit (kgCO₂e)"] = "—"
    totals_row["Evidence"] = "—"
    display_rows.append(totals_row)
    pct_rows.append({k: 0.0 for k in totals_row})

    display_frame = pd.DataFrame(display_rows)
    pct_frame = pd.DataFrame(pct_rows)

    st.dataframe(
        display_frame.style.apply(
            # DataFrame.map is pandas 2.1+; older versions call it applymap.
            lambda _: pct_frame.map(_red_for)
            if hasattr(pct_frame, "map") else pct_frame.applymap(_red_for),
            axis=None
        ),
        use_container_width=True, hide_index=True,
    )
    if row_wise:
        st.caption(
            "Each cell shows kgCO₂e and that stream's share **of the "
            "product's own total**, so each ROW adds to 100% — a column will "
            "not. Redder means a bigger share of that product, which is "
            "where a reduction effort pays off most."
        )
    else:
        st.caption(
            "Each cell shows kgCO₂e and that product's share **of the whole "
            "stream**, so each COLUMN adds to 100% — this answers \"where "
            "did my aluminium go?\""
        )

    st.markdown("**Physical quantities consumed**")
    quantity_rows = []
    for r in report.reconciliations:
        for use in r.per_product:
            quantity_rows.append({
                "Product": use.product_id,
                "Stream": r.stream,
                f"Allocated": f"{use.allocated:,.1f} {r.unit}",
                "Per unit": f"{use.per_unit_actual:.5g} {r.unit}",
                "Share of stream": f"{use.share * 100:.1f}%",
            })
    st.dataframe(
        pd.DataFrame(quantity_rows).sort_values(["Product", "Stream"]),
        use_container_width=True, hide_index=True,
    )
    st.caption(
        f"Materials in kg, electricity in kWh. On-site fuel "
        f"({month.fuel_type or '—'}) is measured in {fuel_unit} and allocated "
        "in proportion to production electricity."
    )

# ---------------------------------------------------------------------------
with tab_recon:
    st.caption(
        "What the recipe says each product should have used, against what was "
        "actually consumed. The gap is scrap, rework and setup pieces — real, "
        "and charged to products rather than quietly dropped."
    )
    st.dataframe(
        pd.DataFrame([
            {
                "Stream": r.stream,
                "Unit": r.unit,
                "Input": r.input_quantity,
                "Not used": r.unallocated_quantity,
                "Consumed": r.actual_consumed,
                "Recipe needs": r.theoretical_total,
                "Gap": r.yield_gap,
                "Gap %": r.yield_gap_pct,
            }
            for r in report.reconciliations
        ]),
        use_container_width=True, hide_index=True,
        column_config={
            "Input": st.column_config.NumberColumn(format="%,.0f"),
            "Not used": st.column_config.NumberColumn(format="%,.0f"),
            "Consumed": st.column_config.NumberColumn(format="%,.0f"),
            "Recipe needs": st.column_config.NumberColumn(format="%,.0f"),
            "Gap": st.column_config.NumberColumn(format="%,.0f"),
            "Gap %": st.column_config.NumberColumn(format="%.2f%%"),
        },
    )
    st.caption(
        "\"Not used\" is leftover stock for a material, or site overhead for "
        "electricity. Neither reaches a product."
    )

    chosen = st.selectbox(
        "Show the split for", [r.stream for r in report.reconciliations])
    detail = next(r for r in report.reconciliations if r.stream == chosen)
    st.dataframe(
        pd.DataFrame([
            {
                "Product": u.product_id,
                f"Recipe × quantity ({detail.unit})": u.theoretical,
                "Share": f"{u.share * 100:.2f}%",
                f"Allocated ({detail.unit})": u.allocated,
                f"Actual per unit ({detail.unit})": u.per_unit_actual,
            }
            for u in detail.per_product
        ]),
        use_container_width=True, hide_index=True,
    )

# ---------------------------------------------------------------------------
with tab_buyers:
    if not report.attributions:
        st.info("No buyers are recorded for this month.")
    else:
        st.dataframe(
            pd.DataFrame([
                {
                    "Buyer": a.buyer_id,
                    "Product": a.product_id,
                    "Pieces sold": a.units,
                    "Share of output": f"{a.share_pct:.1f}%",
                    "kgCO₂e": a.kgco2e,
                }
                for a in report.attributions
            ]).sort_values(["Buyer", "Product"]),
            use_container_width=True, hide_index=True,
            column_config={
                "Pieces sold": st.column_config.NumberColumn(format="%,.0f"),
                "kgCO₂e": st.column_config.NumberColumn(format="%,.0f"),
            },
        )
    st.caption(
        "Shares are worked out from the pieces you entered. Buyers without an "
        "account still receive a report — their supplier is on the platform, "
        "which is all that is required."
    )

    unallocated = (
        sum(p.total_kgco2e for p in report.products.values())
        - report.allocated_kgco2e
    )
    if unallocated > 1:
        st.info(
            f"{unallocated:,.0f} kgCO₂e stays with you: output that is "
            "unsold, held in stock, or went to customers not named here."
        )

# ---------------------------------------------------------------------------
with tab_preview:
    if not report.attributions:
        st.info("Add a buyer to this month to see what they would receive.")
    else:
        st.caption(
            "Exactly what one buyer receives. Built as its own object rather than "
            "the supplier report with fields hidden, so nothing else can leak."
        )
        chosen_buyer = st.selectbox("Buyer", report.buyers())
        view = buyer_view(report, chosen_buyer)

        left, right = st.columns([2, 1])
        with left:
            st.dataframe(
                pd.DataFrame([
                    {
                        "Product": line.product_id,
                        "Pieces": line.units,
                        "kgCO₂e": line.kgco2e,
                        "Per unit (kgCO₂e)": view.product_intensity[line.product_id],
                        "Evidence": view.product_review_status[
                            line.product_id].replace("_", " ").title(),
                    }
                    for line in view.lines
                ]),
                use_container_width=True, hide_index=True,
                column_config={
                    "Pieces": st.column_config.NumberColumn(format="%,.0f"),
                    "kgCO₂e": st.column_config.NumberColumn(format="%,.0f"),
                    "Per unit (kgCO₂e)": st.column_config.NumberColumn(format="%.4f"),
                },
            )
        with right:
            st.metric("Attributed to this buyer", f"{view.total_kgco2e:,.0f} kgCO₂e")
            st.caption(f"from {view.supplier} · {view.period}")
            if view.stages:
                st.metric("Life cycle, with entered stages",
                          f"{view.life_cycle_kgco2e:,.0f} kgCO₂e")

        st.info(view.boundary_note)

        col_pdf, col_json = st.columns(2)
        with col_pdf:
            st.download_button(
                f"Download {chosen_buyer}'s statement (PDF)",
                data=buyer_report_pdf(view),
                file_name=(
                    f"CarbonLitmus_{view.supplier}_{chosen_buyer}_{view.period}.pdf"
                ).replace(" ", "_"),
                mime="application/pdf",
                use_container_width=True,
                type="primary",
            )
        with col_json:
            st.download_button(
                "Download as data (JSON)",
                data=json.dumps(
                    {
                        "buyer": view.buyer_id,
                        "supplier": view.supplier,
                        "period": view.period,
                        "lines": [
                            {
                                "product": line.product_id,
                                "pieces": line.units,
                                "kgco2e": line.kgco2e,
                                "per_unit_kgco2e":
                                    view.product_intensity[line.product_id],
                                "review_status":
                                    view.product_review_status[line.product_id],
                            }
                            for line in view.lines
                        ],
                        "total_kgco2e": view.total_kgco2e,
                        "life_cycle_stages_kgco2e": view.stages,
                        "life_cycle_total_kgco2e": view.life_cycle_kgco2e,
                        "self_entered_factors": view.self_entered_factors,
                        "boundary": view.boundary_note,
                        "electricity_estimated": view.electricity_estimated,
                        "emission_factors_are_placeholder":
                            view.factors_are_placeholder,
                        "audit_hash": view.audit_hash,
                    },
                    indent=2, ensure_ascii=False,
                ),
                file_name=(
                    f"carbonlitmus_{view.supplier}_{chosen_buyer}_{view.period}.json"
                ).replace(" ", "_"),
                mime="application/json",
                use_container_width=True,
            )

# ---------------------------------------------------------------------------
with tab_audit:
    st.markdown("**Audit hash**")
    st.code(report.audit_hash, language=None)
    st.caption(
        "SHA-256 over the inputs, the factor versions, the allocation policy "
        "and the code version — never the results. The same inputs always "
        "give the same digest, which is what lets someone else check the run."
    )

    st.markdown("**Sources**")
    st.dataframe(
        pd.DataFrame([
            {"Source": dataset.source_file, "SHA-256": "— local store —"},
            {"Source": factors.source_file, "SHA-256": factors.source_sha256},
        ]),
        use_container_width=True, hide_index=True,
    )

    if report.notes:
        st.markdown("**Assumptions and exclusions**")
        for note in report.notes:
            st.markdown(f"- {note}")

    if report.self_entered:
        st.markdown("**Emission factors you entered**")
        names = {**{i: n for n, i in factors.by_name.items()},
                 **lifecycle.NAMES}
        st.dataframe(pd.DataFrame([
            {"Factor": names.get(f["factor"], f["factor"]),
             "kgCO₂e": f["value"], "per": f["unit"],
             "Source": f["source"], "From": f["from"], "Entered": f["entered"][:10]}
            for f in report.self_entered
        ]), use_container_width=True, hide_index=True)

    outside = [lifecycle.STAGES[s].lower() for s in lifecycle.STAGES
               if s not in report.by_stage()] + ["capital goods"]
    st.markdown("**What this report is not**")
    st.markdown(
        "- Not a full product carbon footprint. Outside the boundary: "
        f"{', '.join(outside)}.\n"
        "- Not verified. Third-party verification requires an accredited, "
        "independent body; this platform computes figures and cannot audit "
        "its own output."
    )
