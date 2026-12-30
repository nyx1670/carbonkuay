"""
Builds the MOCK production month: an uploadable workbook and a readable PDF.

The factory and its buyers are invented. The ratios come from two public
company documents (see SOURCES); everything else is marked as an assumption.

Run from the project folder:  python docs/mock_production/make_mock.py
"""

from __future__ import annotations

from pathlib import Path

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

HERE = Path(__file__).resolve().parent
XLSX = HERE / "MOCK_production_2026-10.xlsx"
PDF = HERE / "MOCK_production_record_2026-10.pdf"

FACTORY = "Example Fastener Works (fictitious)"
PERIOD, COUNTRY = "2026-10", "Thailand"
BANNER = "MOCK DATA - invented factory, not the records of any real company"

# product -> (material, kg per piece, kWh per piece, pieces made)
PRODUCTS = {
    "Screws": ("Steel", 0.005, 0.00639, 8_000_000),
    "Nuts": ("Steel", 0.010, 0.01278, 4_500_000),
    "Washers": ("Stainless Steel", 0.003, 0.00383, 5_000_000),
}
STOCK = {"Steel": (97_000, 2_233), "Stainless Steel": (17_500, 776)}  # bought, left
ELECTRICITY_TOTAL, ELECTRICITY_METER = 150_400, 127_840
FUEL, FUEL_QUANTITY = "Natural gas", 6_690
SALES = [
    ("Screws", "Example Buyer A", 3_000_000),
    ("Screws", "Example Buyer B", 2_500_000),
    ("Nuts", "Example Buyer A", 2_000_000),
    ("Nuts", "Example Buyer C", 1_500_000),
    ("Washers", "Example Buyer B", 4_000_000),
]
LIFE_CYCLE = [  # form section, box, value, unit, basis
    ("Transport in", "Truck", 34_350, "t-km", "Assumption: 114.5 t x 300 km"),
    ("Transport out", "Truck", 26_500, "t-km", "S1 p.11: 65 + 200 km, x 100 t"),
    ("Transport out", "Rail", 160_000, "t-km", "S1 p.11: 1,600 km, x 100 t"),
    ("Transport out", "Ship", 1_296_900, "t-km", "S1 p.11: 12,969 km, x 100 t"),
    ("Packaging", "Cardboard", 1_680, "kg", "S1 p.15: 0.0168 kg/kg"),
    ("Packaging", "Plastic", 670, "kg", "S1 p.15: 0.0010 + 0.0026 + 0.0031 kg/kg"),
    ("Packaging", "Wood", 5_050, "kg", "S1 p.15: 0.0505 kg/kg"),
    ("Waste", "Recycling", 13_780, "kg", "S2 p.61: 47.3 % of 0.291 t/t (incl. reuse, composting)"),
    ("Waste", "Incineration", 4_560, "kg", "S2 p.61: 15.7 % (incl. energy recovery)"),
    ("Waste", "Landfill", 520, "kg", "S2 p.61: 1.8 %"),
    ("Waste", "Liquid (coolant, oil)", 10_240, "kg",
     "S2 p.61: 35.2 % 'other'; treating it as liquid is an assumption"),
    ("End of life", "(choose)", "Recycling", "",
     "S1 p.11: 85 % recycled, 15 % landfill; the app takes one"),
]
RATIOS = [  # quantity, value used, how it was obtained
    ("Steel used per kg of product", "1.1149 kg", "S1, Table 4, p.15"),
    ("Electricity per kg of product", "1.50 kWh",
     "S2 Note 5, p.60: 59,910,374 kWh / about 39.8 million kg"),
    ("Fuel per kg of product", "0.71 kWh",
     "S2 Note 5, p.60: 28,142,295 kWh / about 39.8 million kg"),
    ("Production of the S2 company", "about 39.8 million kg",
     "Derived: 88,053,583 kWh / 2.21 kWh/kg (S2 p.60). "
     "Its waste table (p.61) gives the same size: 11,582 t / 0.291"),
    ("Waste per kg of product", "0.291 kg", "S2 Note 8, p.61"),
    ("Water per kg of product", "1.57 L (157 m3 this month)",
     "S2 Note 7, p.60. The app has no water input"),
]
ASSUMPTIONS = [
    "Output of 100 t in the month, the product mix and the weight per piece.",
    "All steel is carbon steel or stainless; washers are stainless.",
    "Production meter reads 85 % of the site total.",
    "All fuel is natural gas (S2 says mainly natural gas), at 10.55 kWh per m3.",
    "Inbound distance of 300 km by truck.",
    "Everything made is shipped by the export route in S1, although S1 is in "
    "India and this factory is placed in Thailand.",
    "Buyers and the quantities they bought.",
    "The steel scrap (about 11.5 t) is part of the recycled waste, not extra.",
    "Fasteners use no energy in service, so 'Product use' is left blank.",
]
NOT_USED = [
    "Water (157 m3): no input in the app.",
    "Lead used in finishing, up to 0.2 g per kg (S1 p.15): no factor in the app.",
    "Zinc coating, phosphate, lime, caustic soda and machine oil are named in "
    "S1 but without quantities.",
]
SOURCES = [
    ("S1", "GDPA Fasteners, 'Environmental Product Declaration: Screws, nuts and "
     "accessories', EPD-IES-0020175, EPD International AB, published "
     "2025-03-17, valid to 2030-03-16. Page numbers are the printed ones.",
     "https://pajobolte.dk/media/contenttype/documents/GDPA-EPD-PAJO.pdf"),
    ("S2", "Bulten AB, 'Annual and Sustainability Report 2024'. Notes 5, 7 and "
     "8, pp.60-61.",
     "https://www.bulten.com/media/x3ypd0ec/annual-and-sustainability-report-2024.pdf"),
]


def template_rows() -> list[list]:
    """The app's upload format. It must be the workbook's first sheet."""
    rows = [["section", "item", "buyer", "value", "unit"],
            ["month", "period", "", PERIOD, "YYYY-MM"],
            ["month", "country", "", COUNTRY, ""]]
    rows += [["made", code, "", made, "piece"]
             for code, (_, _, _, made) in PRODUCTS.items()]
    for material, (bought, left) in STOCK.items():
        rows += [["bought", material, "", bought, "kg"],
                 ["left_over", material, "", left, "kg"]]
    rows += [["energy", "total", "", ELECTRICITY_TOTAL, "kWh"],
             ["energy", "production_meter", "", ELECTRICITY_METER, "kWh"],
             ["fuel", "type", "", FUEL, ""],
             ["fuel", "quantity", "", FUEL_QUANTITY, "m3"]]
    rows += [["sold", code, buyer, units, "piece"] for code, buyer, units in SALES]
    return rows


def recipe_rows() -> list[list]:
    return [["Product", "Material", "kg per piece", "kWh per piece"]] + [
        [code, material, kg, kwh]
        for code, (material, kg, kwh, _) in PRODUCTS.items()]


def life_cycle_rows() -> list[list]:
    return [["Section", "Box", "Value", "Unit", "Basis"]] + [
        list(row) for row in LIFE_CYCLE]


def write_workbook() -> None:
    book = openpyxl.Workbook()
    first = book.active
    first.title = "Upload"
    for row in template_rows():
        first.append(row)
    sheets = {
        "Recipes": [[BANNER], ["The upload offers to set these products up."], []]
        + recipe_rows(),
        "Life cycle": [[BANNER], ["Type these under Life cycle; upload does not "
                                  "carry them."], []] + life_cycle_rows(),
        "Sources": [[BANNER], [], ["Ratio", "Value used", "From"]]
        + [list(r) for r in RATIOS] + [[], ["Assumptions"]]
        + [["", a] for a in ASSUMPTIONS] + [[], ["Recorded but not used"]]
        + [["", a] for a in NOT_USED] + [[], ["Sources"]]
        + [list(s) for s in SOURCES],
    }
    for name, rows in sheets.items():
        sheet = book.create_sheet(name)
        for row in rows:
            sheet.append(row)
        sheet["A1"].font = Font(bold=True, color="B00020")
    for sheet in book.worksheets:
        sheet.oddHeader.center.text = BANNER
        widths = {"Upload": (12, 20, 18, 16, 10), "Recipes": (14, 18, 14, 14),
                  "Life cycle": (16, 22, 12, 8, 70), "Sources": (32, 70, 70)}
        for letter, width in zip("ABCDE", widths[sheet.title]):
            sheet.column_dimensions[letter].width = width
    for cell in first[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="0F7C54")
        cell.alignment = Alignment(horizontal="left")
    book.save(XLSX)


def write_pdf() -> None:
    styles = getSampleStyleSheet()
    body, small = styles["BodyText"], styles["BodyText"].clone("small")
    small.fontSize, small.leading = 8, 10

    def table(rows, widths):
        data = [[Paragraph(f"{v:,}" if isinstance(v, (int, float))
                           and abs(v) >= 1000 else str(v), small) for v in row]
                for row in rows]
        out = Table(data, colWidths=[w * mm for w in widths], repeatRows=1)
        out.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#C9D3DA")),
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E6F4EE")),
            ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        return out

    def mark(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica-Bold", 9)
        canvas.setFillColor(colors.HexColor("#B00020"))
        canvas.drawCentredString(A4[0] / 2, A4[1] - 10 * mm, BANNER)
        canvas.drawCentredString(A4[0] / 2, 8 * mm, f"MOCK  -  page {doc.page}")
        canvas.restoreState()

    head = styles["Heading2"]
    story = [
        Paragraph(f"Monthly production record (mock), {PERIOD}", styles["Title"]),
        Paragraph(f"{FACTORY}, {COUNTRY}. Metal fasteners, 100 t of product in "
                  "the month.", body),
        Paragraph("Production", head),
        table([["Product", "Pieces made", "Material", "kg per piece", "kWh per piece"]]
              + [[c, made, m, kg, kwh]
                 for c, (m, kg, kwh, made) in PRODUCTS.items()],
              [30, 32, 40, 28, 28]),
        Paragraph("Materials and energy", head),
        table([["Item", "Quantity", "Unit"]]
              + [[f"{m} bought / left over", f"{b:,} / {l:,}", "kg"]
                 for m, (b, l) in STOCK.items()]
              + [["Electricity, whole site", ELECTRICITY_TOTAL, "kWh"],
                 ["Electricity, production meter", ELECTRICITY_METER, "kWh"],
                 [FUEL, FUEL_QUANTITY, "m3"]], [80, 50, 28]),
        Paragraph("Sales", head),
        table([["Product", "Buyer (fictitious)", "Pieces"]] + [list(s) for s in SALES],
              [40, 70, 48]),
        Paragraph("Transport, packaging, waste and end of life", head),
        table(life_cycle_rows(), [26, 32, 22, 12, 76]),
        Paragraph("Where the ratios come from", head),
        table([["Ratio", "Value used", "From"]] + [list(r) for r in RATIOS],
              [45, 33, 90]),
        Paragraph("Assumptions (not from any source)", head),
        *[Paragraph(f"- {a}", small) for a in ASSUMPTIONS],
        Paragraph("Recorded but not used by the app", head),
        *[Paragraph(f"- {a}", small) for a in NOT_USED],
        Paragraph("Sources", head),
        *[Paragraph(f"[{tag}] {text}<br/><link href='{url}'>{url}</link>", small)
          for tag, text, url in SOURCES],
        Spacer(1, 4 * mm),
        Paragraph("Both sources are public company documents. They are not "
                  "open-licensed, and neither company has reviewed this mock.", small),
        Paragraph("How to load it", head),
        *[Paragraph(step, body) for step in (
            "1. Carbon Footprint Management, Step by step. Set Month to "
            f"{PERIOD}.",
            f"2. Choose 'Upload a file' and pick {XLSX.name}. The app lists the "
            "three products from its Recipes sheet.",
            "3. Press 'Add these products and check my answers'.",
            "4. If the app also asks how many of an older product you made this "
            "month, press 'Fix this' and type 0.",
            "5. Go Next through Factors and press 'Calculate and save'.",
            "6. Open Life cycle and type the transport, packaging, waste and "
            "end-of-life figures above. The upload does not carry them.",
            "7. Optionally attach this PDF under Monthly Report, Evidence.")],
        Paragraph("With the app's placeholder factors this gives about 381 t CO2e "
                  "for materials, energy and fuel, and 432 t with the life-cycle "
                  "entries. Those are illustrations, not a real footprint.", body),
    ]
    SimpleDocTemplate(str(PDF), pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                      topMargin=18 * mm, bottomMargin=16 * mm,
                      title=f"MOCK production record {PERIOD}").build(
        story, onFirstPage=mark, onLaterPages=mark)


if __name__ == "__main__":
    write_workbook()
    write_pdf()
    print(XLSX)
    print(PDF)
