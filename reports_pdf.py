"""
PDF reports, with the Carbon Litmus logo.

TWO DOCUMENTS, BUILT FROM DIFFERENT OBJECTS
-------------------------------------------
    supplier_report_pdf(report)      -- the full picture: by product, the
                                        reconciliation, and every buyer
    buyer_report_pdf(view)           -- one buyer's slice and nothing else

They are built from MonthlyReport and BuyerReport respectively, never from
the same object with fields skipped. A skipped field is one edit away from
being printed; a field that was never passed in cannot be.

NO KALEIDO
----------
Charts are drawn with reportlab's own VerticalBarChart. Plotly's to_image()
needs kaleido, which needs a Chrome binary, which is not present on hosted
runners -- that combination has broken this app's PDF export before.
"""

from __future__ import annotations

from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

from reportlab.graphics.charts.barcharts import VerticalBarChart
from reportlab.graphics.shapes import Drawing, String
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

import lifecycle

__all__ = ["supplier_report_pdf", "buyer_report_pdf"]

ASSETS_DIR = Path(__file__).parent / "assets"
LOGO_PATH = ASSETS_DIR / "carbonLitmus_logo.png"

BRAND = colors.HexColor("#0F7C54")
INK = colors.HexColor("#1F2937")
MUTED = colors.HexColor("#6B7280")
RULE = colors.HexColor("#D1D5DB")
BAND = colors.HexColor("#F3F4F6")


def _styles() -> dict:
    base = getSampleStyleSheet()
    return {
        "title": ParagraphStyle(
            "CLTitle", parent=base["Title"], fontSize=20, leading=24,
            textColor=BRAND, alignment=TA_LEFT, spaceAfter=2),
        "subtitle": ParagraphStyle(
            "CLSub", parent=base["Normal"], fontSize=10.5, leading=14,
            textColor=MUTED, spaceAfter=10),
        "h2": ParagraphStyle(
            "CLH2", parent=base["Heading2"], fontSize=13, leading=16,
            textColor=BRAND, spaceBefore=12, spaceAfter=6),
        "body": ParagraphStyle(
            "CLBody", parent=base["Normal"], fontSize=9.5, leading=13,
            textColor=INK),
        "small": ParagraphStyle(
            "CLSmall", parent=base["Normal"], fontSize=8, leading=11,
            textColor=MUTED),
        "warn": ParagraphStyle(
            "CLWarn", parent=base["Normal"], fontSize=9, leading=12,
            textColor=colors.HexColor("#8A1C1C")),
    }


def _header(story: list, styles: dict, title: str, subtitle: str) -> None:
    """Logo on the left, title block on the right."""
    cells = []
    if LOGO_PATH.exists():
        logo = Image(str(LOGO_PATH))
        ratio = logo.imageHeight / float(logo.imageWidth or 1)
        logo.drawWidth = 26 * mm
        logo.drawHeight = 26 * mm * ratio
        cells.append(logo)
    else:
        cells.append(Paragraph("<b>Carbon Litmus</b>", styles["title"]))

    text = [
        Paragraph(title, styles["title"]),
        Paragraph(subtitle, styles["subtitle"]),
    ]
    table = Table([[cells[0], text]], colWidths=[30 * mm, None])
    table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LINEBELOW", (0, 0), (-1, 0), 1, BRAND),
    ]))
    story.append(table)
    story.append(Spacer(1, 8))


def _table(data: list[list], widths: list | None = None,
           align_right_from: int = 1) -> Table:
    table = Table(data, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), BRAND),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 8.5),
        ("LEADING", (0, 0), (-1, -1), 11),
        ("TEXTCOLOR", (0, 1), (-1, -1), INK),
        ("ALIGN", (align_right_from, 1), (-1, -1), "RIGHT"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("GRID", (0, 0), (-1, -1), 0.4, RULE),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, BAND]),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    return table


def _bar_chart(pairs: list[tuple[str, float]], title: str,
               width_mm: float = 160.0, height_mm: float = 55.0) -> Drawing:
    """A native reportlab chart. Deliberately NOT a Plotly export."""
    drawing = Drawing(width_mm * mm, (height_mm + 12) * mm)
    drawing.add(String(0, (height_mm + 4) * mm, title,
                       fontName="Helvetica-Bold", fontSize=9,
                       fillColor=BRAND))

    chart = VerticalBarChart()
    chart.x = 22 * mm
    chart.y = 12 * mm
    chart.width = (width_mm - 28) * mm
    chart.height = (height_mm - 14) * mm
    chart.data = [[value for _, value in pairs]] or [[0]]
    chart.categoryAxis.categoryNames = [name for name, _ in pairs]
    chart.categoryAxis.labels.angle = 20
    chart.categoryAxis.labels.boxAnchor = "ne"
    chart.categoryAxis.labels.dy = -2
    chart.categoryAxis.labels.fontSize = 7
    # reportlab's automatic value axis picks its own range and was labelling
    # a 17,000-high bar with a 1,500 scale. Set the top explicitly from the
    # data so the labels describe the bars actually drawn.
    peak = max((value for _, value in pairs), default=0.0)
    chart.valueAxis.valueMin = 0
    chart.valueAxis.valueMax = peak * 1.15 if peak > 0 else 1.0
    chart.valueAxis.valueStep = (chart.valueAxis.valueMax / 4.0) or 1.0
    chart.valueAxis.labelTextFormat = (
        (lambda v: f"{v:,.0f}") if peak >= 10 else (lambda v: f"{v:,.2f}")
    )
    chart.valueAxis.labels.fontSize = 7
    chart.bars[0].fillColor = BRAND
    chart.barSpacing = 2
    drawing.add(chart)
    return drawing


def _footer(story: list, styles: dict, audit_hash: str,
            placeholder: bool) -> None:
    story.append(Spacer(1, 10))
    if placeholder:
        story.append(Paragraph(
            "<b>The emission factors used here are placeholders or unverified entries.</b> These "
            "figures are illustrative, not a real carbon footprint, and must "
            "not be presented as verified or certified.", styles["warn"]))
        story.append(Spacer(1, 6))
    story.append(Paragraph(
        "This is a partial footprint covering the declared boundary only. "
        "It has not been verified by an accredited third party: verification "
        "requires an independent body, and a platform cannot audit figures "
        "its own software produced.", styles["small"]))
    story.append(Spacer(1, 4))
    story.append(Paragraph(f"Audit hash: {audit_hash or '—'}", styles["small"]))
    story.append(Paragraph(
        "Generated "
        f"{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} "
        "by Carbon Litmus.", styles["small"]))


def _doc(buffer: BytesIO, title: str) -> SimpleDocTemplate:
    return SimpleDocTemplate(
        buffer, pagesize=A4,
        leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=15 * mm, bottomMargin=15 * mm,
        title=title, author="Carbon Litmus",
    )


# ---------------------------------------------------------------------------
# Supplier report
# ---------------------------------------------------------------------------

def supplier_report_pdf(report) -> bytes:
    """The supplier's own full report: products, reconciliation, buyers."""
    buffer = BytesIO()
    styles = _styles()
    story: list = []

    _header(
        story, styles, "Monthly Emissions Report",
        f"{report.supplier} &nbsp;·&nbsp; {report.period} "
        f"&nbsp;·&nbsp; {report.country}",
    )

    # -- summary ---------------------------------------------------------
    story.append(Paragraph("Summary", styles["h2"]))
    scopes = report.by_scope()
    story.append(_table([
        ["Measure", "Value"],
        ["Site total", f"{report.total_kgco2e:,.0f} kgCO2e"],
        ["Attributed to buyers", f"{report.allocated_kgco2e:,.0f} kgCO2e"],
        ["Unallocated site overhead", f"{report.overhead_kgco2e:,.0f} kgCO2e"],
        ["Products reported", f"{len(report.products)}"],
        ["Buyers", f"{len(report.buyers())}"],
        ["Scope 1 (on-site fuel)", f"{scopes['SCOPE_1']:,.0f} kgCO2e"],
        ["Scope 2 (purchased electricity)",
         f"{scopes['SCOPE_2_LOCATION']:,.0f} kgCO2e"],
        ["Scope 3 (purchased materials)",
         f"{scopes['SCOPE_3_UPSTREAM']:,.0f} kgCO2e"],
    ], widths=[85 * mm, None]))

    if report.by_stage():
        story.append(Paragraph("Life cycle", styles["h2"]))
        story.append(_table(
            [["Stage", "kgCO2e"],
             ["Materials, energy and fuel", f"{report.total_kgco2e:,.0f}"]]
            + [[lifecycle.STAGES[s], f"{v:,.0f}"]
               for s, v in report.by_stage().items()]
            + [["Life-cycle total", f"{report.life_cycle_total:,.0f}"]],
            widths=[85 * mm, None]))

    intensities = sorted(
        ((name, p.per_unit_kgco2e) for name, p in report.products.items()),
        key=lambda row: row[1], reverse=True,
    )
    if intensities:
        story.append(Spacer(1, 8))
        story.append(_bar_chart(intensities, "kgCO2e per unit"))

    # -- by product ------------------------------------------------------
    story.append(PageBreak())
    story.append(Paragraph("By product", styles["h2"]))
    materials = sorted({
        m for p in report.products.values() for m in p.material_kgco2e
    })
    head = ["Product", "Units made"] + [f"{m} (kgCO2e)" for m in materials] + [
        "Electricity", "Fuel", "Total", "Per unit"]
    rows = [head]
    for name, p in sorted(report.products.items()):
        row = [name, f"{p.units_produced:,.0f}"]
        for material in materials:
            value = p.material_kgco2e.get(material, 0.0)
            share = value / p.total_kgco2e * 100 if p.total_kgco2e else 0.0
            row.append(f"{value:,.0f} ({share:.0f}%)" if value else "—")
        for value in (p.electricity_kgco2e, p.fuel_kgco2e):
            share = value / p.total_kgco2e * 100 if p.total_kgco2e else 0.0
            row.append(f"{value:,.0f} ({share:.0f}%)" if value else "—")
        row += [f"{p.total_kgco2e:,.0f}", f"{p.per_unit_kgco2e:.4f}"]
        rows.append(row)
    story.append(_table(rows))
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "Percentages are each stream's share of that product's own total.",
        styles["small"]))

    # -- reconciliation --------------------------------------------------
    story.append(Spacer(1, 12))
    story.append(Paragraph("Reconciliation", styles["h2"]))
    story.append(Paragraph(
        "What the recipe says each product should have used, against what "
        "was actually consumed. The gap is scrap, rework and setup pieces: "
        "real consumption, charged to products rather than dropped.",
        styles["body"]))
    story.append(Spacer(1, 6))
    rows = [["Stream", "Unit", "Input", "Not used", "Consumed",
             "Recipe needs", "Gap", "Gap %"]]
    for r in report.reconciliations:
        rows.append([
            r.stream, r.unit,
            f"{r.input_quantity:,.0f}", f"{r.unallocated_quantity:,.0f}",
            f"{r.actual_consumed:,.0f}", f"{r.theoretical_total:,.0f}",
            f"{r.yield_gap:,.0f}", f"{r.yield_gap_pct:.2f}%",
        ])
    story.append(_table(rows))

    # -- by buyer --------------------------------------------------------
    story.append(PageBreak())
    story.append(Paragraph("By buyer", styles["h2"]))
    rows = [["Buyer", "Product", "Units", "Share", "kgCO2e"]]
    for a in sorted(report.attributions, key=lambda x: (x.buyer_id, x.product_id)):
        rows.append([
            a.buyer_id, a.product_id, f"{a.units:,.0f}",
            f"{a.share_pct:.1f}%", f"{a.kgco2e:,.0f}",
        ])
    story.append(_table(rows))

    by_buyer: dict[str, float] = {}
    for a in report.attributions:
        by_buyer[a.buyer_id] = by_buyer.get(a.buyer_id, 0.0) + a.kgco2e
    if by_buyer:
        story.append(Spacer(1, 8))
        story.append(_bar_chart(
            sorted(by_buyer.items(), key=lambda row: row[1], reverse=True),
            "kgCO2e attributed, by buyer"))

    if report.notes:
        story.append(Spacer(1, 10))
        story.append(Paragraph("Assumptions and exclusions", styles["h2"]))
        for note in report.notes:
            story.append(Paragraph(f"• {note}", styles["body"]))

    _footer(story, styles, report.audit_hash, report.factors_are_placeholder)

    _doc(buffer, f"Carbon Litmus — {report.supplier} {report.period}").build(story)
    return buffer.getvalue()


# ---------------------------------------------------------------------------
# Buyer report
# ---------------------------------------------------------------------------

def buyer_report_pdf(view) -> bytes:
    """One buyer's slice.

    Built from BuyerReport, which carries no other buyer's name, no other
    buyer's volume, and not the supplier's total output.
    """
    buffer = BytesIO()
    styles = _styles()
    story: list = []

    _header(
        story, styles, "Supplier Emissions Statement",
        f"Prepared for <b>{view.buyer_id}</b> &nbsp;·&nbsp; "
        f"from {view.supplier} &nbsp;·&nbsp; {view.period}",
    )

    story.append(Paragraph(
        f"Emissions attributed to your purchases from {view.supplier} in "
        f"{view.period}.", styles["body"]))
    story.append(Spacer(1, 8))

    story.append(_table([
        ["Your attributed emissions", f"{view.total_kgco2e:,.0f} kgCO2e"],
        ["Products purchased", f"{len(view.lines)}"],
        ["Reporting period", view.period],
    ], widths=[85 * mm, None]))

    story.append(Paragraph("Your purchases", styles["h2"]))
    rows = [["Product", "Units", "kgCO2e per unit", "Your kgCO2e", "Evidence"]]
    for line in sorted(view.lines, key=lambda x: x.product_id):
        rows.append([
            line.product_id,
            f"{line.units:,.0f}",
            f"{view.product_intensity[line.product_id]:.4f}",
            f"{line.kgco2e:,.0f}",
            view.product_review_status[line.product_id].replace("_", " ").title(),
        ])
    story.append(_table(rows))

    pairs = [(line.product_id, line.kgco2e) for line in view.lines]
    if pairs:
        story.append(Spacer(1, 8))
        story.append(_bar_chart(
            sorted(pairs, key=lambda row: row[1], reverse=True),
            "kgCO2e by product"))

    if view.stages:
        story.append(Paragraph("Life cycle of your purchases", styles["h2"]))
        story.append(_table(
            [["Stage", "kgCO2e"],
             ["Materials, energy and fuel", f"{view.total_kgco2e:,.0f}"]]
            + [[lifecycle.STAGES[s], f"{v:,.0f}"] for s, v in view.stages.items()]
            + [["Life-cycle total", f"{view.life_cycle_kgco2e:,.0f}"]],
            widths=[85 * mm, None]))

    story.append(Paragraph("What this covers", styles["h2"]))
    story.append(Paragraph(view.boundary_note, styles["body"]))

    _footer(story, styles, view.audit_hash, view.factors_are_placeholder)

    _doc(buffer, f"Carbon Litmus — {view.buyer_id} {view.period}").build(story)
    return buffer.getvalue()
