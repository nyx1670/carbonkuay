"""
Generate the Carbon Litmus dummy dataset as TWO workbooks.

    Product_Data_Sheet.xlsx         -- each company's own data (editable)
    Carbon_Emission_Data_Sheet.xlsx -- the reference factor library (read-only)

WHY TWO FILES
-------------
They have different owners and different edit rights, which is exactly the
distinction drawn in pink on the flow diagram: the factor library
"shouldn't be editable in normal case". A supplier owns and edits their
product data sheet. Nobody on the supplier side edits the factor library --
it is reference data maintained centrally, versioned, and cited.

Keeping them in one workbook would make that boundary a convention. Keeping
them apart makes it a file permission.

WHAT IS IN THE SCENARIO
-----------------------
Three suppliers who are also buyers of each other, two buyers with no
account (X and Y) who still receive reports, overlapping product lines, and
one month of actuals that reconcile against the bill of materials with
realistic 2-4% yield losses.

EVERY EMISSION FACTOR IS A PLACEHOLDER
--------------------------------------
Material factors are order-of-magnitude industry averages, recorded with
the organisation they came from. They are NOT TGO-sourced. Nothing computed
from this workbook is a real footprint, and no result from it may be called
verified or certified.

Run:  python3 make_dummy_data.py
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

PERIOD = "2026-10"
HERE = Path(__file__).parent
PRODUCT_SHEET = HERE / "Product_Data_Sheet.xlsx"
FACTOR_SHEET = HERE / "Carbon_Emission_Data_Sheet.xlsx"

# ---------------------------------------------------------------------------
# Review status -- the honest version of "Verified / Unverified"
#
# Only an accredited third-party body may set THIRD_PARTY_VERIFIED, and when
# it does, the body's name and certificate reference travel with it. TGO's
# VVB registration is held by an ORGANISATION accredited by TISI against
# ISO 14065 / ISO 17029, and that body must be independent of whoever
# produced the figures -- which is why the platform can never set this on
# its own output.
# ---------------------------------------------------------------------------

REVIEW_STATUSES = [
    ("SELF_DECLARED", "Entered by the supplier. No evidence attached.", 0),
    ("EVIDENCE_ATTACHED", "Bills or meter readings uploaded to support it.", 1),
    ("INTERNALLY_REVIEWED", "Checked by a competent person on the supplier side.", 2),
    ("THIRD_PARTY_VERIFIED",
     "Signed by an accredited verification body. Requires body name "
     "and certificate reference.", 3),
]

# ---------------------------------------------------------------------------
# Reference factors -- Carbon_Emission_Data_Sheet.xlsx
# ---------------------------------------------------------------------------

EMISSION_FACTORS = [
    ("MAT_STEEL", "material", "Steel", 1.92, "kg",
     "worldsteel (global average crude steel)", "2023", "0.1.0-placeholder",
     "cradle-to-gate", "SCOPE_3_UPSTREAM"),
    ("MAT_COPPER", "material", "Copper", 4.00, "kg",
     "International Copper Association", "2023", "0.1.0-placeholder",
     "cradle-to-gate, cathode", "SCOPE_3_UPSTREAM"),
    ("MAT_ALUMINIUM", "material", "Aluminium", 16.10, "kg",
     "International Aluminium Institute", "2023", "0.1.0-placeholder",
     "cradle-to-gate, primary route", "SCOPE_3_UPSTREAM"),
    ("MAT_STAINLESS", "material", "Stainless Steel", 6.15, "kg",
     "Industry average (austenitic 304)", "2023", "0.1.0-placeholder",
     "cradle-to-gate", "SCOPE_3_UPSTREAM"),
    ("MAT_BRASS", "material", "Brass", 3.00, "kg",
     "Industry average (copper-zinc alloy)", "2023", "0.1.0-placeholder",
     "cradle-to-gate", "SCOPE_3_UPSTREAM"),
    ("ELEC_TH", "electricity", "Electricity (Thailand)", 0.5562, "kWh",
     "TGO grid emission factor", "2022-2024", "0.1.0-placeholder",
     "location-based", "SCOPE_2_LOCATION"),
    ("ELEC_JP", "electricity", "Electricity (Japan)", 0.4800, "kWh",
     "National grid average", "2023", "0.1.0-placeholder",
     "location-based", "SCOPE_2_LOCATION"),
    ("FUEL_DIESEL", "fuel", "Diesel", 2.68, "L",
     "IPCC default / national inventory", "2023", "0.1.0-placeholder",
     "combustion", "SCOPE_1"),
    ("FUEL_LPG", "fuel", "LPG", 2.98, "kg",
     "IPCC default / national inventory", "2023", "0.1.0-placeholder",
     "combustion", "SCOPE_1"),
    ("FUEL_NATGAS", "fuel", "Natural gas", 1.90, "m3",
     "IPCC default / national inventory", "2023", "0.1.0-placeholder",
     "combustion", "SCOPE_1"),
]

FACTOR_COLUMNS = ["factor_id", "kind", "name", "kgco2e_per_unit", "unit",
                  "source", "year", "version", "boundary", "scope"]


# ---------------------------------------------------------------------------
# Controlled product vocabulary.
#
# Carbon Link can only compare "Nuts from A" with "Nuts from B" if both
# suppliers literally typed the same word. Free text makes the marketplace
# useless within a month, so product type is chosen from this central list
# rather than typed.
#
# The list is deliberately LONGER than what anyone currently makes: the
# unused rows are what a supplier picks from when registering something new.
# ---------------------------------------------------------------------------

PRODUCT_TYPES = [
    ("Nuts", "Fasteners", "piece"),
    ("Bolts", "Fasteners", "piece"),
    ("Screws", "Fasteners", "piece"),
    ("Washers", "Fasteners", "piece"),
    ("Springs", "Fasteners", "piece"),
    ("Hammers", "Hand tools", "piece"),
    ("Copper Mallets", "Hand tools", "piece"),
    ("Wrenches", "Hand tools", "piece"),
    ("Drink Cans", "Containers", "piece"),
    ("Metal Pencil Cases", "Containers", "piece"),
    ("Frying Pans", "Cookware", "piece"),
    ("Saucepans", "Cookware", "piece"),
    ("Wires", "Electrical", "kg"),
    ("Cable Trays", "Electrical", "piece"),
    ("Pipes", "Structural", "kg"),
    ("Brackets", "Structural", "piece"),
    ("Hinges", "Structural", "piece"),
    ("Sheet Metal", "Structural", "kg"),
]

COUNTRY_ELECTRICITY = [
    ("Thailand", "ELEC_TH"),
    ("Japan", "ELEC_JP"),
]

# ---------------------------------------------------------------------------
# Companies -- every supplier is also a buyer. X and Y hold no account and
# still receive a buyer report, because their supplier is on the platform.
# ---------------------------------------------------------------------------

COMPANIES = [
    ("Company A", "Thailand", True, True, True),
    ("Company B", "Thailand", True, True, True),
    ("Company C", "Japan", True, True, True),
    ("Company X", "Thailand", False, True, False),
    ("Company Y", "Japan", False, True, False),
]
COMPANY_COLUMNS = ["company", "country", "is_supplier", "is_buyer", "registered"]

# (supplier, product, unit, price THB, review status)
PRODUCTS = [
    ("Company A", "Nuts", "piece", 1.80, "EVIDENCE_ATTACHED"),
    ("Company A", "Bolts", "piece", 5.20, "EVIDENCE_ATTACHED"),
    ("Company A", "Drink Cans", "piece", 2.40, "SELF_DECLARED"),
    ("Company A", "Hammers", "piece", 185.00, "SELF_DECLARED"),
    ("Company B", "Nuts", "piece", 1.65, "SELF_DECLARED"),
    ("Company B", "Bolts", "piece", 5.60, "INTERNALLY_REVIEWED"),
    ("Company B", "Hammers", "piece", 172.00, "SELF_DECLARED"),
    ("Company B", "Screws", "piece", 1.10, "EVIDENCE_ATTACHED"),
    ("Company C", "Nuts", "piece", 2.05, "EVIDENCE_ATTACHED"),
    ("Company C", "Hammers", "piece", 240.00, "INTERNALLY_REVIEWED"),
    ("Company C", "Drink Cans", "piece", 2.75, "EVIDENCE_ATTACHED"),
    ("Company C", "Copper Mallets", "piece", 920.00, "SELF_DECLARED"),
]

# ---------------------------------------------------------------------------
# The recipe, per the diagram's "Register New Products (inputting material,
# electricity, fuel used averagely per 1 product)".
#
#   materials: kg per unit   -> the spec's m_A
#   electricity: kWh per unit
#
# On-site FUEL stays at site level. Forklift diesel is not meaningfully "per
# nut", and inventing a per-unit figure would look more precise than it is.
# It is allocated pro-rata to production electricity, flagged as a choice.
# ---------------------------------------------------------------------------

BOM = {
    "Nuts": {"Steel": 0.012},
    "Bolts": {"Steel": 0.045},
    "Screws": {"Steel": 0.008},
    "Hammers": {"Steel": 0.620},
    "Drink Cans": {"Aluminium": 0.0145},
    "Copper Mallets": {"Copper": 0.850, "Steel": 0.250},
}

ELECTRICITY_PER_UNIT = {
    "Nuts": 0.05,
    "Bolts": 0.12,
    "Screws": 0.03,
    "Hammers": 1.80,
    "Drink Cans": 0.12,
    "Copper Mallets": 3.50,
}

PRODUCTION = {
    ("Company A", "Nuts"): 1_200_000,
    ("Company A", "Bolts"): 400_000,
    ("Company A", "Drink Cans"): 2_000_000,
    ("Company A", "Hammers"): 15_000,
    ("Company B", "Nuts"): 800_000,
    ("Company B", "Bolts"): 600_000,
    ("Company B", "Hammers"): 20_000,
    ("Company B", "Screws"): 1_500_000,
    ("Company C", "Nuts"): 500_000,
    ("Company C", "Hammers"): 30_000,
    ("Company C", "Drink Cans"): 900_000,
    ("Company C", "Copper Mallets"): 8_000,
}

# bought and leftover; consumption exceeds the BOM by 2-4% (scrap, yield loss)
MATERIAL_PURCHASES = [
    ("Company A", "Steel", 45_000.0, 1_800.0),
    ("Company A", "Aluminium", 31_000.0, 800.0),
    ("Company B", "Steel", 66_000.0, 2_500.0),
    ("Company C", "Steel", 28_500.0, 1_100.0),
    ("Company C", "Aluminium", 14_000.0, 600.0),
    ("Company C", "Copper", 7_200.0, 250.0),
]

# total electricity, production (sub-metered) electricity, fuel
# Production electricity runs ~5% above the per-unit recipe: warm-up, idle,
# rejects. The remainder of total is site overhead and is NOT spread across
# products -- it is reported as its own line, per the diagram.
ENERGY = [
    ("Company A", 465_000.0, 394_000.0, "Diesel", 3_200.0, "L"),
    ("Company B", 240_000.0, 203_000.0, "LPG", 1_800.0, "kg"),
    ("Company C", 268_000.0, 226_000.0, "Natural gas", 12_000.0, "m3"),
]

# % of the SUPPLIER'S OUTPUT for that product. Sums to exactly 100 per
# (supplier, product). Nobody buys their own product.
BUYER_ALLOCATIONS = [
    ("Company A", "Nuts", "Company B", 25.0),
    ("Company A", "Nuts", "Company Y", 30.0),
    ("Company A", "Nuts", "Company X", 45.0),
    ("Company A", "Bolts", "Company C", 20.0),
    ("Company A", "Bolts", "Company Y", 15.0),
    ("Company A", "Bolts", "Company X", 65.0),
    ("Company A", "Drink Cans", "Company B", 40.0),
    ("Company A", "Drink Cans", "Company Y", 25.0),
    ("Company A", "Drink Cans", "Company X", 35.0),
    ("Company A", "Hammers", "Company C", 30.0),
    ("Company A", "Hammers", "Company X", 70.0),
    ("Company B", "Nuts", "Company A", 20.0),
    ("Company B", "Nuts", "Company C", 15.0),
    ("Company B", "Nuts", "Company X", 65.0),
    # The sketch had Company B buying its own bolts; split across A, C, Y.
    ("Company B", "Bolts", "Company A", 35.0),
    ("Company B", "Bolts", "Company C", 10.0),
    ("Company B", "Bolts", "Company Y", 20.0),
    ("Company B", "Bolts", "Company X", 35.0),
    ("Company B", "Screws", "Company A", 80.0),
    ("Company B", "Screws", "Company C", 20.0),
    ("Company B", "Hammers", "Company Y", 40.0),
    ("Company B", "Hammers", "Company X", 60.0),
    ("Company C", "Nuts", "Company A", 30.0),
    ("Company C", "Nuts", "Company X", 70.0),
    ("Company C", "Hammers", "Company A", 25.0),
    ("Company C", "Hammers", "Company B", 20.0),
    ("Company C", "Hammers", "Company Y", 15.0),
    ("Company C", "Hammers", "Company X", 40.0),
    ("Company C", "Drink Cans", "Company B", 30.0),
    ("Company C", "Drink Cans", "Company X", 70.0),
    ("Company C", "Copper Mallets", "Company A", 10.0),
    ("Company C", "Copper Mallets", "Company B", 15.0),
    ("Company C", "Copper Mallets", "Company Y", 35.0),
    ("Company C", "Copper Mallets", "Company X", 40.0),
]


# ---------------------------------------------------------------------------
# Derived
# ---------------------------------------------------------------------------

def theoretical_material() -> pd.DataFrame:
    rows = []
    for (supplier, product), qty in PRODUCTION.items():
        for material, per_unit in BOM[product].items():
            rows.append({
                "period": PERIOD, "supplier": supplier, "product": product,
                "material": material, "kg_per_unit": per_unit,
                "units_produced": qty,
                "theoretical_kg": round(per_unit * qty, 4),
            })
    return pd.DataFrame(rows)


def theoretical_electricity() -> pd.DataFrame:
    rows = []
    for (supplier, product), qty in PRODUCTION.items():
        per_unit = ELECTRICITY_PER_UNIT[product]
        rows.append({
            "period": PERIOD, "supplier": supplier, "product": product,
            "kwh_per_unit": per_unit, "units_produced": qty,
            "theoretical_kwh": round(per_unit * qty, 4),
        })
    return pd.DataFrame(rows)


def normalized_material() -> pd.DataFrame:
    """m_hat_A = (bought - leftover) x (m_A Q_A) / sum_i (m_i Q_i)

    The Q weighting is the correction made in review: without it, two
    products sharing a recipe would split the material evenly however many
    of each were actually made.
    """
    theo = theoretical_material()
    purchases = {(s, m): (b, l) for s, m, b, l in MATERIAL_PURCHASES}
    rows = []
    for (supplier, material), group in theo.groupby(["supplier", "material"]):
        bought, leftover = purchases[(supplier, material)]
        consumed = bought - leftover
        denominator = group["theoretical_kg"].sum()
        for _, r in group.iterrows():
            share = r["theoretical_kg"] / denominator
            rows.append({
                "period": PERIOD, "supplier": supplier, "material": material,
                "product": r["product"],
                "theoretical_kg": round(r["theoretical_kg"], 4),
                "share_of_material": round(share, 6),
                "actual_consumed_kg": round(consumed, 4),
                "allocated_kg": round(consumed * share, 4),
            })
    return pd.DataFrame(rows)


def normalized_electricity() -> pd.DataFrame:
    """Production electricity, allocated by the same quantity-weighted rule.

    Overhead (total minus production) is deliberately absent: it is not
    attributed to any product.
    """
    theo = theoretical_electricity()
    actual = {s: prod for s, _, prod, _, _, _ in ENERGY}
    rows = []
    for supplier, group in theo.groupby("supplier"):
        consumed = actual[supplier]
        denominator = group["theoretical_kwh"].sum()
        for _, r in group.iterrows():
            share = r["theoretical_kwh"] / denominator
            rows.append({
                "period": PERIOD, "supplier": supplier, "product": r["product"],
                "theoretical_kwh": round(r["theoretical_kwh"], 4),
                "share_of_electricity": round(share, 6),
                "production_electricity_kwh": consumed,
                "allocated_kwh": round(consumed * share, 4),
            })
    return pd.DataFrame(rows)


def reconciliation() -> pd.DataFrame:
    theo_mat = theoretical_material().groupby(
        ["supplier", "material"])["theoretical_kg"].sum()
    rows = []
    for supplier, material, bought, leftover in MATERIAL_PURCHASES:
        expected = float(theo_mat.loc[(supplier, material)])
        consumed = bought - leftover
        rows.append({
            "period": PERIOD, "supplier": supplier, "stream": material,
            "unit": "kg", "input_quantity": bought, "leftover_quantity": leftover,
            "actual_consumed": round(consumed, 4),
            "theoretical": round(expected, 4),
            "yield_gap": round(consumed - expected, 4),
            "yield_gap_pct": round((consumed - expected) / expected * 100, 2),
        })

    theo_el = theoretical_electricity().groupby("supplier")["theoretical_kwh"].sum()
    for supplier, total, production, *_ in ENERGY:
        expected = float(theo_el.loc[supplier])
        rows.append({
            "period": PERIOD, "supplier": supplier,
            "stream": "Electricity (production)", "unit": "kWh",
            "input_quantity": total,
            "leftover_quantity": round(total - production, 4),  # = overhead
            "actual_consumed": production,
            "theoretical": round(expected, 4),
            "yield_gap": round(production - expected, 4),
            "yield_gap_pct": round((production - expected) / expected * 100, 2),
        })
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Invariants -- nothing is written unless all of these hold
# ---------------------------------------------------------------------------

def check_everything() -> list[str]:
    problems: list[str] = []
    alloc = pd.DataFrame(
        BUYER_ALLOCATIONS, columns=["supplier", "product", "buyer", "share_pct"])

    for (supplier, product), group in alloc.groupby(["supplier", "product"]):
        total = group["share_pct"].sum()
        if abs(total - 100.0) > 1e-9:
            problems.append(f"{supplier}/{product}: shares sum to {total}%, not 100%")

    for row in alloc.itertuples():
        if row.supplier == row.buyer:
            problems.append(f"{row.buyer} buys its own {row.product}")

    produced = set(PRODUCTION)
    for row in alloc.itertuples():
        if (row.supplier, row.product) not in produced:
            problems.append(f"{row.supplier} sells {row.product} but does not make it")

    allocated = {(r.supplier, r.product) for r in alloc.itertuples()}
    for supplier, product in produced:
        if product not in BOM:
            problems.append(f"{product} has no bill of materials")
        if product not in ELECTRICITY_PER_UNIT:
            problems.append(f"{product} has no per-unit electricity")
        if (supplier, product) not in allocated:
            problems.append(f"{supplier}/{product} is produced but sold to nobody")

    factor_names = {row[2] for row in EMISSION_FACTORS}
    purchased = {(s, m) for s, m, _, _ in MATERIAL_PURCHASES}
    for row in theoretical_material().itertuples():
        if (row.supplier, row.material) not in purchased:
            problems.append(f"{row.supplier} uses {row.material} but never bought it")
        if row.material not in factor_names:
            problems.append(f"no emission factor for {row.material}")

    known_types = {t[0] for t in PRODUCT_TYPES}
    for supplier, product in produced:
        if product not in known_types:
            problems.append(
                f"{product!r} is not in the controlled PRODUCT_TYPES list")

    valid_status = {s[0] for s in REVIEW_STATUSES}
    for supplier, product, _, _, status in PRODUCTS:
        if status not in valid_status:
            problems.append(f"{supplier}/{product}: unknown review status {status!r}")
        if status == "THIRD_PARTY_VERIFIED":
            problems.append(
                f"{supplier}/{product}: THIRD_PARTY_VERIFIED needs a verification "
                "body name and certificate reference, which dummy data cannot have"
            )

    for row in reconciliation().itertuples():
        if row.yield_gap_pct < 0:
            problems.append(
                f"{row.supplier}/{row.stream}: consumed less than the recipe "
                f"requires ({row.yield_gap_pct}%) -- impossible without stock")
        elif row.yield_gap_pct > 15:
            problems.append(
                f"{row.supplier}/{row.stream}: {row.yield_gap_pct}% gap is "
                "implausibly large")

    for frame, key, total_col, alloc_col in (
        (normalized_material(), ["supplier", "material"],
         "actual_consumed_kg", "allocated_kg"),
        (normalized_electricity(), ["supplier"],
         "production_electricity_kwh", "allocated_kwh"),
    ):
        for name, group in frame.groupby(key):
            if abs(group[alloc_col].sum() - group[total_col].iloc[0]) > 0.5:
                problems.append(f"{name}: normalization does not return what was used")

    for supplier, total, production, *_ in ENERGY:
        if production > total:
            problems.append(f"{supplier}: production electricity exceeds total")

    buyers = set(alloc["buyer"])
    for name, _, _, is_buyer, _ in COMPANIES:
        if is_buyer and name not in buyers:
            problems.append(f"{name} is marked a buyer but buys nothing")
    if "Company Y" not in buyers:
        problems.append("Company Y must demonstrate the unregistered-buyer report")

    return problems


# ---------------------------------------------------------------------------
# Write
# ---------------------------------------------------------------------------

PRODUCT_README = [
    ("Carbon Litmus — Product Data Sheet", ""),
    ("", ""),
    ("Period", PERIOD),
    ("Owner", "The supplier. This file is theirs to edit."),
    ("Pairs with", "Carbon_Emission_Data_Sheet.xlsx (reference factors)"),
    ("", ""),
    ("Sheet", "What it holds"),
    ("Companies", "who supplies, who buys, who has an account"),
    ("Products", "what each supplier makes, unit, price, review status"),
    ("Recipe_Materials", "kg of material per ONE unit — the spec's m_A"),
    ("Recipe_Electricity", "kWh per ONE unit"),
    ("Production", "good units made in the period — the spec's Q_A"),
    ("MaterialPurchases", "kg bought and kg left over"),
    ("EnergyUse", "total vs production electricity, plus on-site fuel"),
    ("BuyerAllocations", "% of each supplier's output going to each buyer"),
    ("Derived_Norm_Material", "quantity-weighted m_hat_A, computed"),
    ("Derived_Norm_Electricity", "same rule applied to electricity"),
    ("Derived_Reconciliation", "recipe vs actual, with the yield gap"),
    ("", ""),
    ("Review status", "SELF_DECLARED < EVIDENCE_ATTACHED < INTERNALLY_REVIEWED"),
    ("", "< THIRD_PARTY_VERIFIED."),
    ("", "Only an accredited body (TISI-accredited to ISO 14065/17029,"),
    ("", "registered with TGO) may set the last one, and it must be"),
    ("", "independent of whoever produced the figures. The platform"),
    ("", "cannot set it on its own output."),
    ("", ""),
    ("Key points", ""),
    ("Dual role", "A, B and C are each both supplier and buyer."),
    ("Unregistered buyers", "X and Y have no account and still get reports."),
    ("Conservation", "Buyer shares sum to exactly 100% per supplier product."),
    ("Yield gap", "Consumption exceeds the recipe by 2-4%: scrap, not an error."),
    ("Overhead electricity", "total minus production is NOT spread over products."),
    ("On-site fuel", "site-level, allocated pro-rata to production electricity."),
]

FACTOR_README = [
    ("Carbon Litmus — Carbon Emission Data Sheet", ""),
    ("", ""),
    ("Owner", "Carbon Litmus. Reference data, maintained centrally."),
    ("Editable by suppliers", "No. This is the read-only half of the pair."),
    ("Pairs with", "Product_Data_Sheet.xlsx (each company's own data)"),
    ("", ""),
    ("WARNING", "Every factor here is a PLACEHOLDER."),
    ("", "Material factors are industry averages, not TGO values."),
    ("", "Nothing computed from them is a real footprint, and no"),
    ("", "result may be called verified or certified."),
    ("", ""),
    ("Sheet", "What it holds"),
    ("EmissionFactors", "kgCO2e per unit, with source, year, version, scope"),
    ("CountryElectricity", "which grid factor applies in which country"),
    ("ProductTypes", "the controlled list a supplier picks from when"),
    ("", "registering a product. Longer than what anyone makes today,"),
    ("", "so there is always something new to register."),
    ("ReviewStatus", "the status ladder and what each level means"),
    ("", ""),
    ("Before production use", "Replace every row with a sourced TGO CFP value"),
    ("", "and record source, year, unit, country, method and page."),
]


def main() -> int:
    problems = check_everything()
    if problems:
        print("Dataset is inconsistent; nothing written:\n")
        for p in problems:
            print(f"  - {p}")
        return 1

    product_sheets = {
        "README": pd.DataFrame(PRODUCT_README, columns=["Item", "Detail"]),
        "Companies": pd.DataFrame(COMPANIES, columns=COMPANY_COLUMNS),
        "Products": pd.DataFrame(
            PRODUCTS,
            columns=["supplier", "product", "unit", "price_thb_per_unit",
                     "review_status"],
        ),
        "Recipe_Materials": pd.DataFrame(
            [{"product": p, "material": m, "kg_per_unit": v}
             for p, mats in BOM.items() for m, v in mats.items()]
        ),
        "Recipe_Electricity": pd.DataFrame(
            [{"product": p, "kwh_per_unit": v}
             for p, v in ELECTRICITY_PER_UNIT.items()]
        ),
        "Production": pd.DataFrame(
            [{"period": PERIOD, "supplier": s, "product": p, "good_units": q}
             for (s, p), q in PRODUCTION.items()]
        ),
        "MaterialPurchases": pd.DataFrame(
            [{"period": PERIOD, "supplier": s, "material": m,
              "bought_kg": b, "leftover_kg": l}
             for s, m, b, l in MATERIAL_PURCHASES]
        ),
        "EnergyUse": pd.DataFrame(
            [{"period": PERIOD, "supplier": s, "total_electricity_kwh": t,
              "production_electricity_kwh": p,
              "overhead_electricity_kwh": round(t - p, 4),
              "fuel_type": ft, "fuel_quantity": fq, "fuel_unit": fu}
             for s, t, p, ft, fq, fu in ENERGY]
        ),
        "BuyerAllocations": pd.DataFrame(
            BUYER_ALLOCATIONS,
            columns=["supplier", "product", "buyer", "share_pct"]),
        "Derived_Norm_Material": normalized_material(),
        "Derived_Norm_Electricity": normalized_electricity(),
        "Derived_Reconciliation": reconciliation(),
    }

    factor_sheets = {
        "README": pd.DataFrame(FACTOR_README, columns=["Item", "Detail"]),
        "EmissionFactors": pd.DataFrame(EMISSION_FACTORS, columns=FACTOR_COLUMNS),
        "CountryElectricity": pd.DataFrame(
            COUNTRY_ELECTRICITY, columns=["country", "factor_id"]),
        "ProductTypes": pd.DataFrame(
            PRODUCT_TYPES, columns=["product_type", "category", "default_unit"]),
        "ReviewStatus": pd.DataFrame(
            REVIEW_STATUSES, columns=["status", "meaning", "rank"]),
    }

    for path, sheets in ((PRODUCT_SHEET, product_sheets),
                         (FACTOR_SHEET, factor_sheets)):
        with pd.ExcelWriter(path, engine="openpyxl") as writer:
            for name, frame in sheets.items():
                frame.to_excel(writer, sheet_name=name, index=False)
                ws = writer.sheets[name]
                for cells in ws.columns:
                    longest = max(
                        (len(str(c.value)) for c in cells if c.value is not None),
                        default=10)
                    ws.column_dimensions[cells[0].column_letter].width = min(
                        max(longest + 2, 12), 62)
        print(f"Wrote {path.name}  ({len(sheets)} sheets)")

    print(f"  {len(BUYER_ALLOCATIONS)} buyer allocations, all conserving to 100%")
    print(f"  {len(PRODUCTS)} products across {len(PRODUCTION)} production lines")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
