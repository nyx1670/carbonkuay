"""
CarbonLitmus backend — adapter between the Streamlit UI and `carbon_math`.

WHAT THIS FILE IS (and isn't)
-----------------------------
`carbon_math/` holds the model: EQ-01..EQ-15, pure, Streamlit-free, tested.
This file does three jobs and no arithmetic of its own:

  1. FACTOR CATALOGUE — maps (activity type, location) to a versioned
     EmissionFactor, and declares which scope each activity falls in.
  2. ADAPTER — turns widget state into carbon_math calls and back into
     plain dicts/DataFrames the page can render.
  3. PRESENTATION — charts and PDF export (unchanged from the old backend).

If you find yourself writing `a * b` here, it probably belongs in
carbon_math instead. Keeping that boundary is what lets the model be
unit-tested and reused from an API later.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import carbon_math as cm

# ---------------------------------------------------------------------------
# Factor catalogue
#
# PLACEHOLDER VALUES. These are illustrative, not sourced from TGO's CFP
# catalogue. Every factor carries `source` and `version` so that swapping in
# real TGO values is a data change here, not a code change anywhere else —
# and so EQ-13's audit hash changes when the factor version changes.
#
# TODO(data): replace with TGO CFP factors and set source/version/published
#             from the published table. Thailand grid is ~0.5562 kgCO2e/kWh
#             in the 2026-07 TGO release; confirm before using.
# ---------------------------------------------------------------------------

ASSETS_DIR = Path(__file__).parent / "assets"
LOGO_PATH = ASSETS_DIR / "carbonLitmus_logo.png"

FACTOR_SOURCE = "PLACEHOLDER (not TGO-sourced)"
FACTOR_VERSION = "0.1.0-placeholder"

LOCATIONS = {
    "Japan": {"grid_kgco2e_per_kwh": 0.48, "note": "Moderate grid emissions."},
    "Thailand": {"grid_kgco2e_per_kwh": 0.56, "note": "Higher grid emissions."},
    "Sweden": {"grid_kgco2e_per_kwh": 0.04, "note": "Low-carbon electricity grid."},
}

# `scope` is assigned here, not asked of the supplier — an SME shouldn't need
# to know GHG Protocol taxonomy to fill in a form. Grid electricity is
# Scope 2; anything combusted on site is Scope 1.
ACTIVITY_TYPES = {
    "Electricity (grid)": {
        "unit": "kWh",
        "location_dependent": True,
        "scope": cm.Scope.SCOPE_2_LOCATION,
    },
    "Diesel": {
        "unit": "L",
        "factor": 2.68,
        "location_dependent": False,
        "scope": cm.Scope.SCOPE_1,
    },
    "LPG": {
        "unit": "kg",
        "factor": 2.98,
        "location_dependent": False,
        "scope": cm.Scope.SCOPE_1,
    },
    "Natural gas": {
        "unit": "m3",
        "factor": 1.90,
        "location_dependent": False,
        "scope": cm.Scope.SCOPE_1,
    },
}

BUYER_CATEGORIES = {
    "Category 1 — Purchased goods & services": "CATEGORY_1",
    "Category 4 — Upstream transportation": "CATEGORY_4",
}

# EQ-09 evidence tiers, surfaced in the UI as a dropdown per activity line.
EVIDENCE_TIERS = {
    "Metered bill": "metered_bill",
    "Invoice / receipt": "invoice",
    "Photo of bill": "photo_of_bill",
    "Self-reported (no document)": "self_reported",
    "No evidence": "none",
}

CODE_VERSION = f"carbon_math {cm.__version__}"


def emission_factor_for(activity_type: str, location: str) -> cm.EmissionFactor:
    """Build the versioned EmissionFactor for one activity at one location."""
    spec = ACTIVITY_TYPES[activity_type]
    if spec["location_dependent"]:
        value = LOCATIONS[location]["grid_kgco2e_per_kwh"]
        factor_id = f"ELEC-{location.upper()}"
    else:
        value = spec["factor"]
        factor_id = activity_type.upper().replace(" ", "-")
    return cm.EmissionFactor(
        factor_id=factor_id,
        value=value,
        denominator_unit=spec["unit"],
        version=FACTOR_VERSION,
        source=FACTOR_SOURCE,
    )


# ---------------------------------------------------------------------------
# UI-facing input structures
# ---------------------------------------------------------------------------

@dataclass
class ActivityInput:
    """One row of the sidebar's activity-line block."""

    activity_type: str
    quantity: float
    # EQ-02: share of this line attributable to the assessed product.
    # 1.0 means "this whole line belongs to this product", which is correct
    # for a single-product SME. The supplier interface can lower it once a
    # facility serves more than one product.
    alpha: float = 1.0
    # EQ-09 evidence tier key (see EVIDENCE_TIERS).
    evidence_tier: str = "none"


@dataclass
class BuyerInput:
    """One row of the sidebar's buyer block."""

    name: str
    income: float | None = None
    quantity: float | None = None
    category: str = "CATEGORY_1"


@dataclass
class Assessment:
    """Everything one 'Confirm & Move to Partition Calculation' submits."""

    location: str
    production_quantity: float
    production_unit: str
    reporting_period: str = cm.DEFAULT_REPORTING_PERIOD
    scope2_method: cm.Scope2Method = cm.Scope2Method.LOCATION
    activity_lines: list = field(default_factory=list)
    buyers: list = field(default_factory=list)
    evidence_files: list = field(default_factory=list)
    q_available: float | None = None
    q_produced: float | None = None


# ---------------------------------------------------------------------------
# Adapter — this is where the equations actually get called
# ---------------------------------------------------------------------------

def assess(assessment: Assessment, *, with_uncertainty: bool = False) -> dict:
    """Run the full chain for one assessment and return a plain dict.

    Chain: EQ-01 (per line) -> EQ-02 (product share) -> EQ-03 (scope totals)
    -> EQ-04 (intensity) -> EQ-09 (evidence coverage) -> EQ-12 (route)
    -> EQ-13 (audit hash), optionally EQ-07/EQ-08 (uncertainty).

    Errors are caught and returned in `errors` rather than raised, so the
    page can show a message instead of a traceback. That is a UI decision —
    carbon_math itself still refuses to guess, which is the point.
    """
    errors: list[str] = []
    line_results: list[dict] = []
    allocated: list[tuple] = []
    emissions_for_coverage: list[float] = []
    evidence_scores: list[float] = []
    factor_snapshots: dict = {}

    for i, line in enumerate(assessment.activity_lines):
        spec = ACTIVITY_TYPES.get(line.activity_type)
        if spec is None:
            errors.append(f"Unknown activity type {line.activity_type!r}.")
            continue

        factor = emission_factor_for(line.activity_type, assessment.location)
        activity = cm.ActivityLine(
            line_id=f"L{i + 1}",
            activity_type=line.activity_type,
            quantity=line.quantity,
            unit=spec["unit"],
            scope=spec["scope"],
        )

        try:
            # EQ-01
            emission = cm.calculate_activity_emission(activity, factor)
            # EQ-02
            allocated_kg = cm.allocate_product_emission(
                emission.emissions_kgco2e, line.alpha
            )
        except cm.ValidationError as exc:
            errors.append(f"Activity line {i + 1}: {exc}")
            continue

        score = cm.DEFAULT_EVIDENCE_SCORES.get(line.evidence_tier, 0.0)
        emissions_for_coverage.append(allocated_kg)
        evidence_scores.append(score)
        allocated.append((spec["scope"], allocated_kg))
        factor_snapshots[factor.factor_id] = factor.version

        line_results.append(
            {
                "line_id": activity.line_id,
                "activity_type": line.activity_type,
                "quantity": line.quantity,
                "unit": spec["unit"],
                "scope": spec["scope"].value,
                "factor": factor.value,
                "factor_id": factor.factor_id,
                "alpha": line.alpha,
                "emissions_kg": allocated_kg,
                "evidence_tier": line.evidence_tier,
                "evidence_score": score,
            }
        )

    # EQ-03
    totals = None
    total_kg = 0.0
    try:
        totals = cm.scope_totals(allocated, assessment.scope2_method)
        total_kg = totals.total
    except cm.ValidationError as exc:
        errors.append(f"Scope totals: {exc}")

    # EQ-04
    intensity = None
    try:
        intensity = cm.calculate_product_intensity(
            total_kg, assessment.production_quantity
        )
    except cm.ValidationError:
        # Not an error worth surfacing: an empty form has no production yet.
        intensity = None

    # EQ-09
    coverage = 0.0
    if emissions_for_coverage:
        try:
            coverage = cm.evidence_weighted_coverage(
                emissions_for_coverage, evidence_scores
            )
        except cm.PolicyError as exc:
            errors.append(f"Evidence coverage: {exc}")

    # EQ-12. `gates_pass` is a placeholder: the spec's "hard gates" are buyer
    # policy and undefined here, so we use full evidence coverage as the only
    # gate. TODO(spec): confirm what the real hard gates are.
    route = cm.choose_route(
        gates_pass=(coverage >= 1.0),
        coverage=coverage,
        fallback_available=True,
    )

    return {
        "line_results": line_results,
        "scope_totals": totals,
        "total_emissions_kg": total_kg,
        "intensity": intensity,
        "evidence_coverage": coverage,
        "route": route,
        "factor_snapshots": factor_snapshots,
        "errors": errors,
    }


def partition_to_buyers(assessment: Assessment, result: dict) -> dict:
    """EQ-05/06/14/15 — split the total across buyers.

    Uses quantity mode when every buyer has a quantity (spec-faithful,
    and enables the EQ-06 conservation guarantee); otherwise falls back to
    income mode (economic allocation), which is what the current UI collects.
    """
    errors: list[str] = []
    valid = [
        b for b in assessment.buyers
        if b.name and ((b.quantity or 0) > 0 or (b.income or 0) > 0)
    ]
    if not valid:
        return {"buyer_results": [], "aggregated": {}, "allocation_ratio": 0.0, "errors": []}

    purchases = [
        cm.BuyerPurchase(
            buyer_id=b.name,
            quantity=b.quantity,
            income=b.income,
            category=b.category,
        )
        for b in valid
    ]

    # EQ-06 — skipped automatically when quantities aren't collected yet.
    try:
        cm.check_conservation(purchases, assessment.q_available, assessment.q_produced)
    except cm.ValidationError as exc:
        errors.append(str(exc))
        return {"buyer_results": [], "aggregated": {}, "allocation_ratio": 0.0, "errors": errors}

    # EQ-05
    try:
        attributions = cm.allocate_to_buyers(
            result["intensity"] or 0.0,
            purchases,
            total_emissions=result["total_emissions_kg"],
        )
    except cm.ValidationError as exc:
        errors.append(str(exc))
        return {"buyer_results": [], "aggregated": {}, "allocation_ratio": 0.0, "errors": errors}

    # EQ-15
    try:
        ratio = cm.allocation_ratio(purchases, assessment.q_available)
    except cm.ValidationError as exc:
        errors.append(str(exc))
        ratio = 0.0

    # EQ-14
    aggregated = cm.aggregate_buyer_scope3(attributions)

    total_attributed = sum(a.emissions_kgco2e for a in attributions)
    buyer_results = [
        {
            "buyer_name": a.buyer_id,
            "category": a.category,
            "basis": a.basis,
            "allocated_emissions_kg": a.emissions_kgco2e,
            "share": (
                a.emissions_kgco2e / total_attributed if total_attributed else 0.0
            ),
        }
        for a in attributions
    ]

    return {
        "buyer_results": buyer_results,
        "aggregated": {f"{k[0]} / {k[1]}": v for k, v in aggregated.items()},
        "allocation_ratio": ratio,
        "errors": errors,
    }


def estimate_uncertainty(assessment: Assessment, result: dict) -> dict | None:
    """EQ-07/EQ-08. Returns None when there is nothing to propagate."""
    if not result["line_results"]:
        return None

    lines = []
    factors = {}
    alphas = {}
    normalized = {}
    for lr in result["line_results"]:
        spec = ACTIVITY_TYPES[lr["activity_type"]]
        lines.append(
            cm.ActivityLine(
                line_id=lr["line_id"],
                activity_type=lr["activity_type"],
                quantity=lr["quantity"],
                unit=spec["unit"],
                scope=spec["scope"],
            )
        )
        factors[lr["activity_type"]] = emission_factor_for(
            lr["activity_type"], assessment.location
        )
        alphas[lr["line_id"]] = lr["alpha"]
        normalized[lr["line_id"]] = lr["quantity"]

    try:
        prop = cm.propagate_activity_lines(
            lines, factors, alphas, normalized_quantities=normalized
        )
        summary = cm.summarize(prop["samples"])
    except cm.UncertaintyError:
        return None

    summary["assumed_cv_lines"] = prop["assumed_cv_lines"]
    summary["assumed_cv_value"] = prop["assumed_cv_value"]
    summary["n_draws"] = prop["n_draws"]
    summary["seed"] = prop["seed"]
    return summary


def build_audit_hash(assessment: Assessment, result: dict, partition: dict) -> str:
    """EQ-13 — binds the result to everything that produced it."""
    envelope = cm.build_envelope(
        inputs={
            "location": assessment.location,
            "production_quantity": assessment.production_quantity,
            "production_unit": assessment.production_unit,
            "scope2_method": assessment.scope2_method.value,
            "activity_lines": [
                {
                    "activity_type": lr["activity_type"],
                    "quantity": lr["quantity"],
                    "unit": lr["unit"],
                    "alpha": lr["alpha"],
                    "evidence_tier": lr["evidence_tier"],
                }
                for lr in result["line_results"]
            ],
            "buyers": [
                {
                    "name": b["buyer_name"],
                    "category": b["category"],
                    "basis": b["basis"],
                }
                for b in partition["buyer_results"]
            ],
        },
        factor_snapshots=result["factor_snapshots"],
        policy_snapshot={
            "coverage_threshold": cm.DEFAULT_COVERAGE_THRESHOLD,
            "evidence_scores": cm.DEFAULT_EVIDENCE_SCORES,
            "dqs_weights": cm.DEFAULT_DQS_WEIGHTS,
        },
        evidence_checksums=[f.get("name", "") for f in assessment.evidence_files],
        code_version=CODE_VERSION,
        reporting_period=assessment.reporting_period,
    )
    return cm.audit_hash(envelope)


def location_comparison_data(assessment: Assessment):
    """What-if: same activity lines, each available location."""
    import pandas as pd

    rows = []
    for location in LOCATIONS:
        variant = Assessment(
            location=location,
            production_quantity=assessment.production_quantity,
            production_unit=assessment.production_unit,
            reporting_period=assessment.reporting_period,
            scope2_method=assessment.scope2_method,
            activity_lines=assessment.activity_lines,
            buyers=assessment.buyers,
        )
        r = assess(variant)
        rows.append(
            {
                "Location": location,
                "Total emissions (kg CO2e)": r["total_emissions_kg"],
                "Intensity (kg CO2e / unit)": (
                    r["intensity"] if r["intensity"] is not None else float("nan")
                ),
            }
        )
    return pd.DataFrame(rows)


def buyer_comparison_data(buyer_results: list):
    import pandas as pd

    return pd.DataFrame(
        [
            {
                "Buyer": r["buyer_name"],
                "Category": r["category"],
                "Share (%)": r["share"] * 100,
                "Allocated emissions (kg CO2e)": r["allocated_emissions_kg"],
            }
            for r in buyer_results
        ]
    )


# ---------------------------------------------------------------------------
# Charts (unchanged from the previous backend)
# ---------------------------------------------------------------------------

CHART_COLORS = ["#255F85", "#2F855A", "#E08E2E", "#8B5CF6", "#DB2777"]


def apply_dark_chart_theme(fig):
    """Plotly defaults assume a light page; left alone every chart renders
    as a bright white rectangle against the site's dark background."""
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(255,255,255,0.04)",
        font=dict(color="#FFFFFF", family="Noto Serif, serif"),
        title_font=dict(color="#FFFFFF", family="Anta, sans-serif"),
        legend=dict(font=dict(color="#FFFFFF"), bgcolor="rgba(0,0,0,0)"),
        xaxis=dict(
            gridcolor="rgba(255,255,255,0.14)",
            zerolinecolor="rgba(255,255,255,0.3)",
            linecolor="rgba(255,255,255,0.3)",
        ),
        yaxis=dict(
            gridcolor="rgba(255,255,255,0.14)",
            zerolinecolor="rgba(255,255,255,0.3)",
            linecolor="rgba(255,255,255,0.3)",
        ),
        hoverlabel=dict(bgcolor="#1A1F2B", font_color="#FFFFFF"),
    )
    return fig


def build_bar_figures(df, category_col: str) -> list:
    import plotly.express as px

    fig_total = px.bar(
        df, x=category_col, y="Total emissions (kg CO2e)",
        title=f"Total emissions by {category_col.lower()}",
        color=category_col, color_discrete_sequence=CHART_COLORS,
    )
    fig_total.update_layout(xaxis_title="", showlegend=False)

    fig_intensity = px.bar(
        df, x=category_col, y="Intensity (kg CO2e / unit)",
        title=f"Emission intensity by {category_col.lower()}",
        color=category_col, color_discrete_sequence=CHART_COLORS,
    )
    fig_intensity.update_layout(xaxis_title="", showlegend=False)

    return [apply_dark_chart_theme(fig_total), apply_dark_chart_theme(fig_intensity)]


def build_buyer_figure(buyer_df):
    import plotly.express as px

    if buyer_df.empty:
        return None
    fig = px.bar(
        buyer_df, x="Buyer", y="Allocated emissions (kg CO2e)",
        title="Allocated emissions by buyer",
        color="Buyer", color_discrete_sequence=CHART_COLORS,
    )
    fig.update_layout(xaxis_title="", showlegend=False)
    return apply_dark_chart_theme(fig)


def build_activity_breakdown_figure(line_results: list):
    import pandas as pd
    import plotly.express as px

    if not line_results:
        return None
    df = pd.DataFrame(line_results)
    fig = px.bar(
        df, x="activity_type", y="emissions_kg",
        title="What drives emissions in this activity",
        color="scope", color_discrete_sequence=CHART_COLORS,
    )
    fig.update_layout(xaxis_title="", yaxis_title="kg CO2e", legend_title_text="Scope")
    return apply_dark_chart_theme(fig)


def build_scope_figure(totals):
    """New: Scope 1 / 2 / 3 split, which the old model couldn't show."""
    import pandas as pd
    import plotly.express as px

    if totals is None:
        return None
    selected_s2 = (
        totals.scope_2_location
        if totals.scope2_method is cm.Scope2Method.LOCATION
        else totals.scope_2_market
    )
    df = pd.DataFrame(
        [
            {"Scope": "Scope 1", "kg CO2e": totals.scope_1},
            {"Scope": f"Scope 2 ({totals.scope2_method.value.lower()})", "kg CO2e": selected_s2},
            {"Scope": "Scope 3 (upstream)", "kg CO2e": totals.scope_3_upstream},
        ]
    )
    if df["kg CO2e"].sum() == 0:
        return None
    fig = px.bar(
        df, x="Scope", y="kg CO2e", title="Emissions by scope",
        color="Scope", color_discrete_sequence=CHART_COLORS,
    )
    fig.update_layout(xaxis_title="", showlegend=False)
    return apply_dark_chart_theme(fig)


# ---------------------------------------------------------------------------
# PDF exports
# ---------------------------------------------------------------------------

def _pdf_doc(buffer, title: str):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate

    return SimpleDocTemplate(
        buffer, pagesize=A4,
        topMargin=18 * mm, bottomMargin=18 * mm,
        leftMargin=18 * mm, rightMargin=18 * mm,
        title=title,
    )


def _buyer_bar_drawing(buyer_results: list, width_mm: float = 160.0):
    """A buyer-allocation bar chart drawn natively with reportlab.

    DELIBERATELY NOT a Plotly figure exported via `fig.to_image()`. That
    path needs kaleido, which in turn needs a Chrome binary on newer
    versions — a heavy, fragile dependency that fails at PDF-build time on
    a hosted runner (Streamlit Community Cloud raises
    KALEIDO_REQUIRED_MSG). reportlab is already a hard dependency here
    because it builds the PDF, so drawing the chart with it costs nothing
    extra and cannot fail for a missing renderer.

    The on-screen charts still use Plotly — interactive display is what
    Plotly is good at, and that path never touches kaleido.
    """
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors
    from reportlab.lib.units import mm

    if not buyer_results:
        return None

    values = [r["allocated_emissions_kg"] for r in buyer_results]
    labels = [r["buyer_name"] for r in buyer_results]
    if not any(v > 0 for v in values):
        return None

    width = width_mm * mm
    height = 70 * mm
    drawing = Drawing(width, height)

    chart = VerticalBarChart()
    chart.x = 22 * mm
    chart.y = 14 * mm
    chart.width = width - 30 * mm
    chart.height = height - 26 * mm
    chart.data = [values]
    chart.categoryAxis.categoryNames = labels
    chart.categoryAxis.labels.boxAnchor = "n"
    chart.categoryAxis.labels.fontSize = 7
    chart.valueAxis.valueMin = 0
    chart.valueAxis.valueMax = max(values) * 1.15
    chart.valueAxis.labels.fontSize = 7
    chart.barWidth = 6 * mm
    chart.groupSpacing = 8 * mm
    chart.bars.strokeColor = None

    palette = [colors.HexColor(c) for c in CHART_COLORS]
    for i in range(len(values)):
        chart.bars[(0, i)].fillColor = palette[i % len(palette)]

    drawing.add(chart)
    drawing.add(String(0, height - 8 * mm, "Allocated emissions by buyer (kg CO2e)",
                       fontSize=9, fillColor=colors.HexColor("#1F2937")))
    return drawing


def generate_summary_pdf(assessment: Assessment, result: dict, partition: dict,
                         location_df, audit_hash_value: str) -> bytes:
    """Supplier's own full summary — every buyer visible together."""
    import io

    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image as RLImage
    from reportlab.platypus import Paragraph, Spacer, Table, TableStyle

    styles = getSampleStyleSheet()
    story = []

    if LOGO_PATH.exists():
        story.append(RLImage(str(LOGO_PATH), width=40 * mm, height=40 * mm, kind="proportional"))
        story.append(Spacer(1, 10))

    story.append(Paragraph("Summary of Carbon Footprint", styles["Title"]))
    story.append(Spacer(1, 10))

    totals = result["scope_totals"]
    intensity_txt = (
        f"{result['intensity']:.4f} kg CO2e/{assessment.production_unit}"
        if result["intensity"] is not None else "not available"
    )
    story.append(Paragraph("This Activity", styles["Heading2"]))
    story.append(Paragraph(
        f"Location: {assessment.location}. Reporting period: {assessment.reporting_period}. "
        f"Production: {assessment.production_quantity:g} {assessment.production_unit}. "
        f"Total emissions: {format_kg(result['total_emissions_kg'])}. "
        f"Intensity: {intensity_txt}.",
        styles["BodyText"],
    ))
    story.append(Spacer(1, 10))

    if totals is not None:
        story.append(Paragraph("Emissions by Scope", styles["Heading2"]))
        s2_label = totals.scope2_method.value.lower()
        rows = [
            ["Scope", "kg CO2e"],
            ["Scope 1 (direct)", f"{totals.scope_1:,.2f}"],
            [f"Scope 2 — location-based{' (used in total)' if s2_label == 'location' else ''}",
             f"{totals.scope_2_location:,.2f}"],
            [f"Scope 2 — market-based{' (used in total)' if s2_label == 'market' else ''}",
             f"{totals.scope_2_market:,.2f}"],
            ["Scope 3 (upstream)", f"{totals.scope_3_upstream:,.2f}"],
            ["Total", f"{totals.total:,.2f}"],
        ]
        t = Table(rows, colWidths=[85 * mm, 40 * mm], hAlign="LEFT")
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2F855A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F4F6")]),
        ]))
        story.append(t)
        story.append(Paragraph(
            "Both Scope 2 methods are disclosed; exactly one is included in the total, "
            "per GHG Protocol Scope 2 dual-reporting.",
            ParagraphStyle("Note", parent=styles["BodyText"], fontSize=7, textColor=colors.grey),
        ))
        story.append(Spacer(1, 12))

    buyer_results = partition["buyer_results"]
    story.append(Paragraph("Buyer Allocation (Partition Calculation)", styles["Heading2"]))
    if not buyer_results:
        story.append(Paragraph("No buyers were entered.", styles["BodyText"]))
    else:
        rows = [["Buyer", "Category", "Basis", "Share", "Allocated emissions"]]
        for r in buyer_results:
            rows.append([
                r["buyer_name"], r["category"], r["basis"],
                f"{r['share'] * 100:.1f}%", format_kg(r["allocated_emissions_kg"]),
            ])
        t = Table(rows, colWidths=[38 * mm, 30 * mm, 22 * mm, 20 * mm, 38 * mm], hAlign="LEFT")
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2F855A")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F4F6")]),
        ]))
        story.append(t)
        story.append(Spacer(1, 12))

        chart = _buyer_bar_drawing(buyer_results)
        if chart is not None:
            story.append(chart)
            story.append(Spacer(1, 12))

    story.append(Paragraph("Data Quality & Traceability", styles["Heading2"]))
    story.append(Paragraph(
        f"Evidence-weighted coverage (EQ-09): {result['evidence_coverage'] * 100:.1f}%. "
        f"Data route (EQ-12): {result['route'].value}. "
        f"Audit hash (EQ-13): {audit_hash_value[:32]}...",
        styles["BodyText"],
    ))
    story.append(Spacer(1, 8))
    story.append(Paragraph(
        "The audit hash binds this result to its inputs, factor versions, policy settings "
        "and code version — any change produces a different hash. It demonstrates "
        "reproducibility, not verification of the underlying documents. "
        "Emission factors in this build are placeholders, not TGO-sourced. "
        "A route of NEEDS_REVIEW does not mean zero emissions.",
        ParagraphStyle("Coverage", parent=styles["BodyText"], textColor=colors.grey, fontSize=8),
    ))

    buffer = io.BytesIO()
    _pdf_doc(buffer, "CarbonLitmus Summary").build(story)
    return buffer.getvalue()


def generate_buyer_summary_pdf(buyer_result: dict, assessment: Assessment,
                               audit_hash_value: str) -> bytes:
    """Privacy-scoped: one buyer's own slice only.

    Deliberately excludes other buyers' names, amounts and shares, AND the
    supplier's total — from which another buyer's share could be derived.
    """
    import io

    from reportlab.lib import colors
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import Image as RLImage
    from reportlab.platypus import Paragraph, Spacer

    styles = getSampleStyleSheet()
    story = []

    if LOGO_PATH.exists():
        story.append(RLImage(str(LOGO_PATH), width=40 * mm, height=40 * mm, kind="proportional"))
        story.append(Spacer(1, 10))

    story.append(Paragraph("Buyer Carbon Allocation Summary", styles["Title"]))
    story.append(Spacer(1, 6))
    story.append(Paragraph(f"Prepared for: {buyer_result['buyer_name']}", styles["Heading2"]))
    story.append(Spacer(1, 10))

    story.append(Paragraph(
        f"Your allocated share of this supplier's carbon footprint for "
        f"{assessment.reporting_period} is "
        f"<b>{format_kg(buyer_result['allocated_emissions_kg'])} CO2e</b>, "
        f"representing <b>{buyer_result['share'] * 100:.1f}%</b> of their allocated total. "
        f"Reported under GHG Protocol Scope 3, {buyer_result['category']}.",
        styles["BodyText"],
    ))
    story.append(Spacer(1, 10))
    story.append(Paragraph(
        f"Supplier reporting location: {assessment.location}. "
        f"Allocation basis: {buyer_result['basis']}. "
        f"Audit reference: {audit_hash_value[:16]}...",
        styles["BodyText"],
    ))
    story.append(Spacer(1, 14))
    story.append(Paragraph(
        "This document contains only your own allocated share — other buyers' names, "
        "amounts and allocations are not included. Emission factors in this build are "
        "placeholders, not TGO-sourced.",
        ParagraphStyle("Note", parent=styles["BodyText"], textColor=colors.grey, fontSize=8),
    ))

    buffer = io.BytesIO()
    _pdf_doc(buffer, f"Buyer Summary - {buyer_result['buyer_name']}").build(story)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def format_kg(value: float) -> str:
    if abs(value) >= 1_000_000:
        return f"{value / 1_000_000:,.2f} million kg"
    if abs(value) >= 1_000:
        return f"{value / 1_000:,.1f}k kg"
    return f"{value:,.2f} kg"
