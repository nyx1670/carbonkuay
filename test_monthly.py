"""
Tests for data_import and monthly, run against the real dummy workbooks.

These are integration tests on purpose: the two workbooks are the contract
between the spreadsheet a factory fills in and the engine, and a test that
mocks that boundary away would not catch a renamed column.

THE PRIVACY TESTS ARE THE IMPORTANT ONES
----------------------------------------
A supplier will not upload their customer list to a system that might show
Buyer A what Buyer B bought. test_buyer_view_leaks_nothing asserts that on
the actual object, not on a rendered page, so no later UI mistake can
reintroduce the leak.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import carbon_math as cm
from data_import import ImportError_, load_factors, load_products
from monthly import build_monthly_report, buyer_view

HERE = Path(__file__).parent
PRODUCT_SHEET = HERE / "Product_Data_Sheet.xlsx"
FACTOR_SHEET = HERE / "Carbon_Emission_Data_Sheet.xlsx"

pytestmark = pytest.mark.skipif(
    not PRODUCT_SHEET.exists() or not FACTOR_SHEET.exists(),
    reason="run make_dummy_data.py first",
)


@pytest.fixture(scope="module")
def factors():
    return load_factors(FACTOR_SHEET)


@pytest.fixture(scope="module")
def dataset():
    return load_products(PRODUCT_SHEET)


@pytest.fixture(scope="module")
def report_c(dataset, factors):
    return build_monthly_report(dataset, factors, "Company C")


# ===========================================================================
# Loading
# ===========================================================================

def test_factors_load(factors):
    assert factors.for_material("Steel").value == pytest.approx(1.92)
    assert factors.for_country_electricity("Thailand").value == pytest.approx(0.5562)
    assert factors.for_country_electricity("Japan").value == pytest.approx(0.48)


def test_every_factor_is_still_a_placeholder(factors):
    """The banner must stay on until real sourced values replace these."""
    assert factors.all_placeholder is True


def test_factor_lineage_survives_the_import(factors):
    steel = factors.for_material("Steel")
    assert "worldsteel" in steel.source
    assert steel.published == "2023"
    assert "placeholder" in steel.version


def test_unknown_material_raises_rather_than_defaulting(factors):
    with pytest.raises(ImportError_) as exc:
        factors.for_material("Unobtainium")
    assert "rather than guessing" in str(exc.value)


def test_unknown_country_raises(factors):
    with pytest.raises(ImportError_):
        factors.for_country_electricity("Atlantis")


def test_dataset_loads(dataset):
    assert dataset.period == "2026-10"
    assert sorted(dataset.suppliers) == ["Company A", "Company B", "Company C"]


def test_suppliers_are_also_buyers(dataset):
    """One account type, two capabilities -- A, B and C are both."""
    assert set(dataset.suppliers) <= set(dataset.buyers)


def test_unregistered_buyers_are_present(dataset):
    assert dataset.buyers["Company Y"]["registered"] is False
    assert dataset.buyers["Company X"]["registered"] is False
    assert dataset.buyers["Company A"]["registered"] is True


def test_workbook_digests_are_recorded(dataset, factors):
    """A result must trace back to the exact files that produced it."""
    assert len(dataset.source_sha256) == 64
    assert len(factors.source_sha256) == 64
    assert dataset.source_sha256 != factors.source_sha256


# ===========================================================================
# The pipeline
# ===========================================================================

def test_every_supplier_produces_a_report(dataset, factors):
    for name in dataset.suppliers:
        report = build_monthly_report(dataset, factors, name)
        assert report.products
        assert report.total_kgco2e > 0


def test_material_reconciliation_matches_the_workbook(report_c):
    steel = next(r for r in report_c.reconciliations if r.stream == "Steel")
    assert steel.theoretical_total == pytest.approx(26_600.0)
    assert steel.actual_consumed == pytest.approx(27_400.0)
    assert steel.yield_gap_pct == pytest.approx(3.01, abs=0.01)


def test_overhead_is_reported_but_never_attributed(report_c):
    assert report_c.overhead_electricity_kwh == pytest.approx(42_000.0)
    assert report_c.overhead_kgco2e == pytest.approx(42_000.0 * 0.48)
    # no product carries any of it
    product_total = sum(p.total_kgco2e for p in report_c.products.values())
    assert report_c.total_kgco2e == pytest.approx(
        product_total + report_c.overhead_kgco2e)


def test_site_total_equals_products_plus_overhead(dataset, factors):
    for name in dataset.suppliers:
        r = build_monthly_report(dataset, factors, name)
        assert r.total_kgco2e == pytest.approx(
            sum(p.total_kgco2e for p in r.products.values()) + r.overhead_kgco2e)


def test_scopes_are_separated(report_c):
    scopes = report_c.by_scope()
    assert scopes["SCOPE_1"] > 0           # on-site natural gas
    assert scopes["SCOPE_2_LOCATION"] > 0  # purchased electricity
    assert scopes["SCOPE_3_UPSTREAM"] > 0  # purchased materials
    assert sum(scopes.values()) == pytest.approx(report_c.total_kgco2e)


def test_copper_only_reaches_the_product_that_uses_it(report_c):
    assert "Copper" in report_c.products["Copper Mallets"].material_kgco2e
    for name in ("Nuts", "Hammers", "Drink Cans"):
        assert "Copper" not in report_c.products[name].material_kgco2e


def test_japan_grid_factor_is_applied_to_a_japanese_supplier(report_c):
    electricity = next(
        r for r in report_c.reconciliations if r.stream == "Electricity")
    allocated = {u.product_id: u.allocated for u in electricity.per_product}
    expected = allocated["Nuts"] * 0.48
    assert report_c.products["Nuts"].electricity_kgco2e == pytest.approx(expected)


def test_per_unit_intensity_is_computed(report_c):
    mallet = report_c.products["Copper Mallets"]
    assert mallet.per_unit_kgco2e == pytest.approx(
        mallet.total_kgco2e / mallet.units_produced)
    # copper plus 3.5 kWh a unit makes mallets the heaviest thing C makes
    assert mallet.per_unit_kgco2e > report_c.products["Nuts"].per_unit_kgco2e


def test_fuel_allocation_is_disclosed_as_a_choice(report_c):
    assert any("allocation choice, not a" in n for n in report_c.notes)


def test_overhead_exclusion_is_disclosed(report_c):
    assert any("NOT included in any product" in n for n in report_c.notes)


# ===========================================================================
# Audit
# ===========================================================================

def test_audit_hash_is_stable_for_identical_inputs(dataset, factors):
    a = build_monthly_report(dataset, factors, "Company C")
    b = build_monthly_report(dataset, factors, "Company C")
    assert a.audit_hash == b.audit_hash
    assert len(a.audit_hash) == 64


def test_different_suppliers_hash_differently(dataset, factors):
    hashes = {
        build_monthly_report(dataset, factors, name).audit_hash
        for name in dataset.suppliers
    }
    assert len(hashes) == len(dataset.suppliers)


# ===========================================================================
# Buyers
# ===========================================================================

def test_unregistered_buyer_gets_reports_from_every_supplier(dataset, factors):
    """Company Y has no account and still receives three reports."""
    got = []
    for name in dataset.suppliers:
        report = build_monthly_report(dataset, factors, name)
        if "Company Y" in report.buyers():
            got.append(buyer_view(report, "Company Y"))
    assert len(got) == 3
    assert all(v.total_kgco2e > 0 for v in got)


def test_buyer_attribution_matches_its_share(report_c):
    mallets = report_c.products["Copper Mallets"]
    line = next(
        a for a in report_c.attributions
        if a.buyer_id == "Company Y" and a.product_id == "Copper Mallets")
    assert line.share_pct == pytest.approx(35.0)
    assert line.units == pytest.approx(mallets.units_produced * 0.35)
    assert line.kgco2e == pytest.approx(mallets.total_kgco2e * 0.35)


def test_allocated_never_exceeds_produced(dataset, factors):
    for name in dataset.suppliers:
        r = build_monthly_report(dataset, factors, name)
        product_total = sum(p.total_kgco2e for p in r.products.values())
        assert r.allocated_kgco2e <= product_total + 1e-6


def test_nobody_buys_their_own_product(dataset, factors):
    for name in dataset.suppliers:
        r = build_monthly_report(dataset, factors, name)
        assert all(a.buyer_id != name for a in r.attributions)


def test_a_buyer_who_bought_nothing_raises(report_c):
    with pytest.raises(cm.ValidationError):
        buyer_view(report_c, "Company Z")


# ===========================================================================
# PRIVACY -- the tests that make the product sellable
# ===========================================================================

def test_buyer_view_leaks_nothing(report_c):
    """Serialize the whole buyer report and check what is NOT in it."""
    view = buyer_view(report_c, "Company Y")
    blob = json.dumps(view, default=lambda o: getattr(o, "__dict__", str(o)))

    others = {a.buyer_id for a in report_c.attributions} - {"Company Y"}
    assert others, "fixture must have other buyers for this test to mean anything"
    for other in others:
        assert other not in blob, f"{other} leaked into Company Y's report"

    # the supplier's own totals must not appear
    assert str(round(report_c.total_kgco2e, 2)) not in blob
    assert str(int(report_c.products["Hammers"].units_produced)) not in blob


def test_buyer_view_only_lists_products_that_buyer_bought(report_c):
    view = buyer_view(report_c, "Company B")
    bought = {line.product_id for line in view.lines}
    assert bought == {"Hammers", "Drink Cans", "Copper Mallets"}
    assert "Nuts" not in view.product_intensity


def test_buyer_view_carries_no_site_total(report_c):
    view = buyer_view(report_c, "Company Y")
    assert not hasattr(view, "total_production")
    assert not hasattr(view, "overhead_kgco2e")
    assert view.total_kgco2e < report_c.total_kgco2e


def test_two_buyers_of_the_same_product_cannot_see_each_other(report_c):
    a = buyer_view(report_c, "Company A")
    b = buyer_view(report_c, "Company B")
    assert "Company B" not in json.dumps(a, default=lambda o: getattr(o, "__dict__", str(o)))
    assert "Company A" not in json.dumps(b, default=lambda o: getattr(o, "__dict__", str(o)))


def test_buyer_report_states_its_boundary_and_its_limits(report_c):
    view = buyer_view(report_c, "Company Y")
    assert "partial footprint" in view.boundary_note
    assert "not been verified" in view.boundary_note
    assert view.factors_are_placeholder is True


def test_buyer_report_carries_the_audit_hash(report_c):
    """The buyer can check their figure came from the supplier's own run."""
    view = buyer_view(report_c, "Company Y")
    assert view.audit_hash == report_c.audit_hash


def test_buyer_sees_the_review_status_of_what_they_bought(report_c):
    """Carbon Link ranking needs this, or sloppy numbers outrank careful ones."""
    view = buyer_view(report_c, "Company A")
    assert view.product_review_status["Hammers"] == "INTERNALLY_REVIEWED"
    assert view.product_review_status["Copper Mallets"] == "SELF_DECLARED"
