"""
Seed the local store with a working demo: three suppliers, their products
and recipes, and 2026-10 monthly data.

WHY THIS EXISTS
---------------
Carbon Link computes its listings from recipe + monthly data. With an empty
store it shows nothing, so a fresh clone looks broken rather than new. This
fills it with the same scenario as the workbooks, through the ordinary
storage API -- no special cases, no fixtures the app itself cannot produce.

Run:
    python3 seed_demo_data.py            # create accounts and data
    python3 seed_demo_data.py --reset    # wipe and recreate

Accounts created (password is the same for all three, for demo only):

    company-a / demo-password-2026
    company-b / demo-password-2026
    company-c / demo-password-2026

THE DELIBERATE GAP
------------------
The controlled product list in the Carbon Emission Data Sheet is longer
than what these three suppliers make -- Frying Pans, Metal Pencil Cases,
Wires, Hinges and more are unused. That is on purpose: it leaves something
to register live when demonstrating a new product.
"""

from __future__ import annotations

import sys
from pathlib import Path

from auth import UserExistsError, UserStore
from carbon_math.product import (
    ELECTRICITY_ONLY_INCLUSIONS,
    GUIDE_DEFAULT_EXCLUSIONS,
    ProductProfile,
)
from storage import DEFAULT_DATA_DIR, MonthlyRecord, ProductRecord, Workspace

PERIOD = "2026-10"
DEMO_PASSWORD = "demo-password-2026"

# username -> (display name, country)
SUPPLIERS = {
    "company-a": ("Company A", "Thailand"),
    "company-b": ("Company B", "Thailand"),
    "company-c": ("Company C", "Japan"),
}

# product -> (materials kg/unit, kWh/unit)
RECIPES = {
    "Nuts": ({"Steel": 0.012}, 0.05),
    "Bolts": ({"Steel": 0.045}, 0.12),
    "Screws": ({"Steel": 0.008}, 0.03),
    "Hammers": ({"Steel": 0.620}, 1.80),
    "Drink Cans": ({"Aluminium": 0.0145}, 0.12),
    "Copper Mallets": ({"Copper": 0.850, "Steel": 0.250}, 3.50),
}

# username -> product -> (price THB, review status, listed on Carbon Link)
CATALOGUE = {
    "company-a": {
        "Nuts": (1.80, "EVIDENCE_ATTACHED", True),
        "Bolts": (5.20, "EVIDENCE_ATTACHED", True),
        "Drink Cans": (2.40, "SELF_DECLARED", True),
        "Hammers": (185.00, "SELF_DECLARED", True),
    },
    "company-b": {
        "Nuts": (1.65, "SELF_DECLARED", True),
        "Bolts": (5.60, "INTERNALLY_REVIEWED", True),
        "Hammers": (172.00, "SELF_DECLARED", True),
        "Screws": (1.10, "EVIDENCE_ATTACHED", True),
    },
    "company-c": {
        "Nuts": (2.05, "EVIDENCE_ATTACHED", True),
        "Hammers": (240.00, "INTERNALLY_REVIEWED", True),
        "Drink Cans": (2.75, "EVIDENCE_ATTACHED", True),
        "Copper Mallets": (920.00, "SELF_DECLARED", True),
    },
}

PRODUCTION = {
    "company-a": {"Nuts": 1_200_000, "Bolts": 400_000,
                  "Drink Cans": 2_000_000, "Hammers": 15_000},
    "company-b": {"Nuts": 800_000, "Bolts": 600_000,
                  "Hammers": 20_000, "Screws": 1_500_000},
    "company-c": {"Nuts": 500_000, "Hammers": 30_000,
                  "Drink Cans": 900_000, "Copper Mallets": 8_000},
}

# material -> [bought kg, leftover kg]. Consumption runs 2-4% above the
# recipe: scrap and yield loss, which the reconciliation distributes.
PURCHASES = {
    "company-a": {"Steel": [45_000.0, 1_800.0], "Aluminium": [31_000.0, 800.0]},
    "company-b": {"Steel": [66_000.0, 2_500.0]},
    "company-c": {"Steel": [28_500.0, 1_100.0], "Aluminium": [14_000.0, 600.0],
                  "Copper": [7_200.0, 250.0]},
}

# total kWh, production sub-metered kWh, fuel type, quantity, unit
ENERGY = {
    "company-a": (465_000.0, 394_000.0, "Diesel", 3_200.0, "L"),
    "company-b": (240_000.0, 203_000.0, "LPG", 1_800.0, "kg"),
    "company-c": (268_000.0, 226_000.0, "Natural gas", 12_000.0, "m3"),
}

# % of that product's output. Sums to 100 per product; nobody buys their own.
SALES = {
    "company-a": [
        ("Nuts", "Company B", 25.0), ("Nuts", "Company Y", 30.0),
        ("Nuts", "Company X", 45.0),
        ("Bolts", "Company C", 20.0), ("Bolts", "Company Y", 15.0),
        ("Bolts", "Company X", 65.0),
        ("Drink Cans", "Company B", 40.0), ("Drink Cans", "Company Y", 25.0),
        ("Drink Cans", "Company X", 35.0),
        ("Hammers", "Company C", 30.0), ("Hammers", "Company X", 70.0),
    ],
    "company-b": [
        ("Nuts", "Company A", 20.0), ("Nuts", "Company C", 15.0),
        ("Nuts", "Company X", 65.0),
        ("Bolts", "Company A", 35.0), ("Bolts", "Company C", 10.0),
        ("Bolts", "Company Y", 20.0), ("Bolts", "Company X", 35.0),
        ("Screws", "Company A", 80.0), ("Screws", "Company C", 20.0),
        ("Hammers", "Company Y", 40.0), ("Hammers", "Company X", 60.0),
    ],
    "company-c": [
        ("Nuts", "Company A", 30.0), ("Nuts", "Company X", 70.0),
        ("Hammers", "Company A", 25.0), ("Hammers", "Company B", 20.0),
        ("Hammers", "Company Y", 15.0), ("Hammers", "Company X", 40.0),
        ("Drink Cans", "Company B", 30.0), ("Drink Cans", "Company X", 70.0),
        ("Copper Mallets", "Company A", 10.0),
        ("Copper Mallets", "Company B", 15.0),
        ("Copper Mallets", "Company Y", 35.0),
        ("Copper Mallets", "Company X", 40.0),
    ],
}


def _profile(product: str, period: str) -> ProductProfile:
    return ProductProfile(
        product_code=product,
        good_part_criteria="Passes final dimensional and surface inspection",
        included=ELECTRICITY_ONLY_INCLUSIONS,
        excluded=GUIDE_DEFAULT_EXCLUSIONS,
        reporting_period=period,
        factor_source="PLACEHOLDER (not TGO-sourced)",
        factor_year="2023",
        factor_version="0.1.0-placeholder",
    )


def check() -> list[str]:
    problems = []
    for username, sales in SALES.items():
        totals: dict[str, float] = {}
        for product, buyer, share in sales:
            totals[product] = totals.get(product, 0.0) + share
            if buyer == SUPPLIERS[username][0]:
                problems.append(f"{buyer} buys its own {product}")
        for product, total in totals.items():
            if abs(total - 100.0) > 1e-9:
                problems.append(f"{username}/{product}: shares total {total}%")
        for product in totals:
            if product not in PRODUCTION[username]:
                problems.append(f"{username} sells {product} but did not make it")
    for username, made in PRODUCTION.items():
        for product in made:
            if product not in RECIPES:
                problems.append(f"{product} has no recipe")
            if product not in CATALOGUE[username]:
                problems.append(f"{username}/{product} is not in the catalogue")
    return problems


def seed(reset: bool = False) -> int:
    problems = check()
    if problems:
        print("Seed data is inconsistent; nothing written:\n")
        for p in problems:
            print(f"  - {p}")
        return 1

    data_dir = Path(DEFAULT_DATA_DIR)
    if reset:
        for name in ("users.json", "workspace.json",
                     "users.json.bak", "workspace.json.bak"):
            (data_dir / name).unlink(missing_ok=True)
        print("Cleared the existing store.")

    users = UserStore()
    workspace = Workspace()

    for username, (display, country) in SUPPLIERS.items():
        try:
            users.create_user(username, DEMO_PASSWORD, display)
            print(f"Created account {username}")
        except UserExistsError:
            print(f"Account {username} already exists, leaving it alone")

        for product, (price, status, listed) in CATALOGUE[username].items():
            materials, kwh = RECIPES[product]
            workspace.save_product(
                username,
                ProductRecord(
                    profile=_profile(product, PERIOD),
                    production_quantity=PRODUCTION[username].get(product, 0.0),
                    production_unit="piece",
                    location=country,
                    product_type=product,
                    recipe_materials=dict(materials),
                    recipe_kwh_per_unit=kwh,
                    effective_from=PERIOD,
                    price=price,
                    review_status=status,
                    listed_on_carbon_link=listed,
                ),
            )

        total, production, fuel_type, fuel_qty, fuel_unit = ENERGY[username]
        workspace.save_monthly(
            username,
            MonthlyRecord(
                period=PERIOD,
                country=country,
                production={
                    k: float(v) for k, v in PRODUCTION[username].items()
                },
                material_purchases={
                    k: list(v) for k, v in PURCHASES[username].items()
                },
                total_electricity_kwh=total,
                production_electricity_kwh=production,
                fuel_type=fuel_type,
                fuel_quantity=fuel_qty,
                fuel_unit=fuel_unit,
                # Stored as PIECES, not percentages: that is what a
                # supervisor actually knows. The share is derived at
                # report time.
                sales=[
                    {
                        "product": p,
                        "buyer": b,
                        "units_sold": round(PRODUCTION[username][p] * s / 100.0),
                    }
                    for p, b, s in SALES[username]
                ],
            ),
        )
        print(f"  {len(CATALOGUE[username])} products + {PERIOD} data")

    listings = workspace.marketplace_listings()
    print(f"\nSeeded. Carbon Link has {len(listings)} listings.")
    print(f"Sign in as any of: {', '.join(SUPPLIERS)}")
    print(f"Password: {DEMO_PASSWORD}")
    return 0


if __name__ == "__main__":
    raise SystemExit(seed(reset="--reset" in sys.argv))
