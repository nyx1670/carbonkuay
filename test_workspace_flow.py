"""
Tests for the store-backed flow: recipes, monthly periods, and the
marketplace read that crosses user boundaries.

These cover the demo path specifically — register a product, save a month,
see it on Carbon Link — because that is the sequence most likely to break
silently when the schema moves.
"""

from __future__ import annotations

from pathlib import Path

import pytest

import carbon_math as cm
from carbon_math.product import (
    ELECTRICITY_ONLY_INCLUSIONS,
    GUIDE_DEFAULT_EXCLUSIONS,
    ProductProfile,
)
from data_import import load_factors, load_vocabularies
from monthly import build_monthly_report, buyer_view
from storage import MonthlyRecord, ProductRecord, StorageError, Workspace
from workspace_dataset import build_dataset

HERE = Path(__file__).parent
FACTOR_SHEET = HERE / "Carbon_Emission_Data_Sheet.xlsx"

pytestmark = pytest.mark.skipif(
    not FACTOR_SHEET.exists(), reason="run make_dummy_data.py first"
)


def _profile(code: str, period: str = "2026-10") -> ProductProfile:
    return ProductProfile(
        product_code=code,
        good_part_criteria="Passes final inspection",
        included=ELECTRICITY_ONLY_INCLUSIONS,
        excluded=GUIDE_DEFAULT_EXCLUSIONS,
        reporting_period=period,
    )


def _nuts(listed: bool = True) -> ProductRecord:
    return ProductRecord(
        profile=_profile("Nuts"),
        production_unit="piece",
        location="Japan",
        product_type="Nuts",
        recipe_materials={"Steel": 0.012},
        recipe_kwh_per_unit=0.05,
        effective_from="2026-10",
        price=2.05,
        review_status="EVIDENCE_ATTACHED",
        listed_on_carbon_link=listed,
    )


def _october() -> MonthlyRecord:
    return MonthlyRecord(
        period="2026-10",
        country="Japan",
        production={"Nuts": 500_000.0},
        material_purchases={"Steel": [6_300.0, 100.0]},
        total_electricity_kwh=32_000.0,
        production_electricity_kwh=26_000.0,
        fuel_type="Natural gas",
        fuel_quantity=1_000.0,
        fuel_unit="m3",
        sales=[
            {"product": "Nuts", "buyer": "Company X", "units_sold": 350_000.0},
            {"product": "Nuts", "buyer": "Company Y", "units_sold": 150_000.0},
        ],
    )


@pytest.fixture
def ws(tmp_path):
    return Workspace(tmp_path)


# ===========================================================================
# Controlled vocabularies
# ===========================================================================

def test_vocabulary_offers_more_than_anyone_makes():
    """There must always be something left to register in a demo."""
    vocab = load_vocabularies(FACTOR_SHEET)
    assert len(vocab.product_types) >= 15
    for expected in ("Frying Pans", "Metal Pencil Cases", "Wires"):
        assert expected in vocab.product_types


def test_every_material_in_the_vocabulary_has_a_factor():
    """A material with no factor must not be selectable."""
    vocab = load_vocabularies(FACTOR_SHEET)
    factors = load_factors(FACTOR_SHEET)
    for material in vocab.materials:
        assert factors.for_material(material).value > 0


def test_product_types_carry_a_default_unit():
    vocab = load_vocabularies(FACTOR_SHEET)
    assert vocab.unit_for("Nuts") == "piece"
    assert vocab.unit_for("Wires") == "kg"


# ===========================================================================
# Recipes
# ===========================================================================

def test_product_without_a_recipe_is_flagged(ws):
    bare = ProductRecord(profile=_profile("Bolts"))
    ws.save_product("alice", bare)
    assert ws.get_product("alice", "Bolts").has_recipe is False


def test_recipe_round_trips(ws):
    ws.save_product("alice", _nuts())
    got = ws.get_product("alice", "Nuts")
    assert got.recipe_materials == {"Steel": 0.012}
    assert got.recipe_kwh_per_unit == pytest.approx(0.05)
    assert got.listed_on_carbon_link is True


def test_recipe_from_the_future_is_refused(ws):
    """Reporting September with an October recipe would rewrite history."""
    record = _nuts()
    record.effective_from = "2026-10"
    ws.save_product("alice", record)
    with pytest.raises(StorageError) as exc:
        ws.recipe_for("alice", "Nuts", period="2026-09")
    assert "rewrite history" in str(exc.value)


def test_recipe_in_force_is_returned(ws):
    ws.save_product("alice", _nuts())
    assert ws.recipe_for("alice", "Nuts", period="2026-11").has_recipe


# ===========================================================================
# Monthly periods
# ===========================================================================

def test_periods_accumulate(ws):
    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())
    november = _october()
    november.period = "2026-11"
    ws.save_monthly("alice", november)
    assert ws.list_periods("alice") == ["2026-10", "2026-11"]


def test_resaving_a_period_leaves_others_alone(ws):
    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())
    november = _october()
    november.period = "2026-11"
    november.production = {"Nuts": 999.0}
    ws.save_monthly("alice", november)

    october = _october()
    october.production = {"Nuts": 123.0}
    ws.save_monthly("alice", october)

    assert ws.get_monthly("alice", "2026-10").production["Nuts"] == 123.0
    assert ws.get_monthly("alice", "2026-11").production["Nuts"] == 999.0


def test_missing_period_raises_with_what_exists(ws):
    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())
    with pytest.raises(StorageError) as exc:
        ws.get_monthly("alice", "2026-01")
    assert "2026-10" in str(exc.value)


# ===========================================================================
# The store feeds the same pipeline as the workbook
# ===========================================================================

def test_store_data_runs_through_the_pipeline(ws):
    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())

    dataset = build_dataset(ws, "alice", "2026-10", supplier_name="Alice Metals")
    report = build_monthly_report(dataset, load_factors(FACTOR_SHEET), "Alice Metals")

    assert report.products["Nuts"].units_produced == 500_000
    assert report.products["Nuts"].per_unit_kgco2e > 0
    assert report.overhead_electricity_kwh == pytest.approx(6_000.0)
    assert sorted(report.buyers()) == ["Company X", "Company Y"]


def test_production_without_a_recipe_raises(ws):
    ws.save_product("alice", ProductRecord(profile=_profile("Bolts")))
    month = _october()
    month.production["Bolts"] = 100.0
    ws.save_monthly("alice", month)
    with pytest.raises(StorageError) as exc:
        build_dataset(ws, "alice", "2026-10")
    assert "no material recipe" in str(exc.value)


def test_production_of_an_unregistered_product_raises(ws):
    ws.save_product("alice", _nuts())
    month = _october()
    month.production["Ghost Widget"] = 10.0
    ws.save_monthly("alice", month)
    with pytest.raises(StorageError) as exc:
        build_dataset(ws, "alice", "2026-10")
    assert "not a registered product" in str(exc.value)


def test_unregistered_buyer_still_gets_a_report(ws):
    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())
    dataset = build_dataset(ws, "alice", "2026-10", supplier_name="Alice Metals")
    report = build_monthly_report(dataset, load_factors(FACTOR_SHEET), "Alice Metals")
    view = buyer_view(report, "Company Y")
    assert view.total_kgco2e > 0
    assert "Company X" not in str(view.lines)


# ===========================================================================
# Marketplace: the one cross-user read
# ===========================================================================

def test_marketplace_spans_suppliers(ws):
    ws.save_product("alice", _nuts())
    bob_nuts = _nuts()
    bob_nuts.price = 1.80
    ws.save_product("bob", bob_nuts)

    owners = {row["owner"] for row in ws.marketplace_listings()}
    assert owners == {"alice", "bob"}


def test_listing_is_opt_in(ws):
    ws.save_product("alice", _nuts(listed=False))
    assert ws.marketplace_listings() == []


def test_listing_exposes_no_volumes_or_buyers(ws):
    """Publishing intensity is a choice; publishing your order book is not."""
    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())
    row = ws.marketplace_listings()[0]
    assert set(row) == {
        "owner", "product_code", "product_type", "unit",
        "price", "location", "review_status",
    }
    assert "production" not in row
    assert "sales" not in row


def test_missing_review_status_reads_as_self_declared(ws):
    """A missing status must never read as a verified one."""
    record = _nuts()
    record.review_status = ""
    ws.save_product("alice", record)
    assert ws.marketplace_listings()[0]["review_status"] == "SELF_DECLARED"


# ===========================================================================
# The live demo: register something new, add it to an existing month
# ===========================================================================

def test_register_a_new_product_into_an_existing_month(ws):
    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())

    vocab = load_vocabularies(FACTOR_SHEET)
    assert "Frying Pans" in vocab.product_types
    assert "Frying Pans" not in ws.list_products("alice")

    ws.save_product("alice", ProductRecord(
        profile=_profile("Frying Pans"),
        production_unit="piece", location="Japan", product_type="Frying Pans",
        recipe_materials={"Aluminium": 0.95},
        recipe_kwh_per_unit=2.4, effective_from="2026-10",
        price=1450.0, review_status="EVIDENCE_ATTACHED",
        listed_on_carbon_link=True,
    ))

    month = ws.get_monthly("alice", "2026-10")
    month.production["Frying Pans"] = 12_000.0
    month.material_purchases["Aluminium"] = [11_900.0, 300.0]
    month.total_electricity_kwh += 30_000.0
    month.production_electricity_kwh += 29_600.0
    month.sales.append(
        {"product": "Frying Pans", "buyer": "Company Y", "share_pct": 100.0})
    ws.save_monthly("alice", month)

    dataset = build_dataset(ws, "alice", "2026-10", supplier_name="Alice Metals")
    report = build_monthly_report(dataset, load_factors(FACTOR_SHEET), "Alice Metals")

    assert "Frying Pans" in report.products
    assert report.products["Frying Pans"].per_unit_kgco2e > 0
    assert len(ws.marketplace_listings()) == 2

    # the new product reaches its buyer, and nothing else leaks
    view = buyer_view(report, "Company Y")
    assert "Frying Pans" in {line.product_id for line in view.lines}


# ===========================================================================
# Sales entered as pieces, shares derived
# ===========================================================================

def test_pieces_become_percentages(ws):
    """A supervisor enters 150,000 nuts; the engine works out 30%."""
    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())
    dataset = build_dataset(ws, "alice", "2026-10", supplier_name="Alice Metals")
    shares = dict(
        (buyer, share) for _product, buyer, share in
        dataset.supplier("Alice Metals").buyer_shares
    )
    assert shares["Company Y"] == pytest.approx(30.0)
    assert shares["Company X"] == pytest.approx(70.0)


def test_legacy_percentage_rows_still_work(ws):
    """Months saved before the change keep their stored percentage."""
    ws.save_product("alice", _nuts())
    month = _october()
    month.sales = [{"product": "Nuts", "buyer": "Company Z", "share_pct": 42.0}]
    ws.save_monthly("alice", month)
    dataset = build_dataset(ws, "alice", "2026-10", supplier_name="Alice Metals")
    _p, buyer, share = dataset.supplier("Alice Metals").buyer_shares[0]
    assert buyer == "Company Z"
    assert share == pytest.approx(42.0)


def test_selling_part_of_output_leaves_a_remainder(ws):
    ws.save_product("alice", _nuts())
    month = _october()
    month.sales = [
        {"product": "Nuts", "buyer": "Company Y", "units_sold": 100_000.0}
    ]
    ws.save_monthly("alice", month)
    dataset = build_dataset(ws, "alice", "2026-10", supplier_name="Alice Metals")
    report = build_monthly_report(dataset, load_factors(FACTOR_SHEET), "Alice Metals")
    assert report.attributions[0].share_pct == pytest.approx(20.0)
    assert report.allocated_kgco2e < report.products["Nuts"].total_kgco2e


def test_sales_of_a_product_with_no_production_are_dropped(ws):
    ws.save_product("alice", _nuts())
    month = _october()
    month.sales.append(
        {"product": "Ghost", "buyer": "Company Y", "units_sold": 10.0})
    ws.save_monthly("alice", month)
    dataset = build_dataset(ws, "alice", "2026-10", supplier_name="Alice Metals")
    assert all(
        product != "Ghost"
        for product, _b, _s in dataset.supplier("Alice Metals").buyer_shares
    )


# ===========================================================================
# PDFs
# ===========================================================================

def test_supplier_and_buyer_pdfs_build(ws):
    from reports_pdf import buyer_report_pdf, supplier_report_pdf

    ws.save_product("alice", _nuts())
    ws.save_monthly("alice", _october())
    dataset = build_dataset(ws, "alice", "2026-10", supplier_name="Alice Metals")
    report = build_monthly_report(dataset, load_factors(FACTOR_SHEET), "Alice Metals")

    supplier = supplier_report_pdf(report)
    assert supplier.startswith(b"%PDF")

    buyer = buyer_report_pdf(buyer_view(report, "Company Y"))
    assert buyer.startswith(b"%PDF")
    # a buyer PDF must be the smaller document -- it carries one slice
    assert len(buyer) < len(supplier)
