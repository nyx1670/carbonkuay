"""
Tests for carbon_math.reconcile.

Expected values come from the generated dummy dataset
(Product_Data_Sheet.xlsx), so the engine and the test fixtures cannot drift
apart without one of them failing.
"""

from __future__ import annotations

import pytest

from carbon_math.engine import ValidationError
from carbon_math.reconcile import (
    RecipeLine,
    StreamKind,
    YieldGapError,
    allocate_site_level,
    reconcile_stream,
    split_metered_total,
)

# Company C's steel, from the dummy data:
#   Nuts            500,000 x 0.012 =  6,000 kg
#   Hammers          30,000 x 0.620 = 18,600 kg
#   Copper Mallets    8,000 x 0.250 =  2,000 kg
#                                      26,600 kg theoretical
#   bought 28,500, leftover 1,100  -> 27,400 kg actually consumed
COMPANY_C_STEEL = (
    RecipeLine("Nuts", 0.012, 500_000),
    RecipeLine("Hammers", 0.620, 30_000),
    RecipeLine("Copper Mallets", 0.250, 8_000),
)


def _by_id(result):
    return {u.product_id: u for u in result.per_product}


# ===========================================================================
# The core formula
# ===========================================================================

def test_matches_the_dummy_dataset():
    r = reconcile_stream("Steel", COMPANY_C_STEEL, 27_400.0,
                         input_quantity=28_500.0, unallocated_quantity=1_100.0)
    assert r.theoretical_total == pytest.approx(26_600.0)
    assert r.yield_gap == pytest.approx(800.0)
    assert r.yield_gap_pct == pytest.approx(3.01, abs=0.01)

    use = _by_id(r)
    assert use["Nuts"].allocated == pytest.approx(6_180.45, abs=0.01)
    assert use["Hammers"].allocated == pytest.approx(19_159.40, abs=0.01)
    assert use["Copper Mallets"].allocated == pytest.approx(2_060.15, abs=0.01)


def test_allocation_returns_exactly_what_was_consumed():
    r = reconcile_stream("Steel", COMPANY_C_STEEL, 27_400.0)
    assert sum(u.allocated for u in r.per_product) == pytest.approx(27_400.0)


def test_shares_sum_to_one():
    r = reconcile_stream("Steel", COMPANY_C_STEEL, 27_400.0)
    assert sum(u.share for u in r.per_product) == pytest.approx(1.0)


def test_quantity_weighting_is_applied():
    """The correction made in review.

    Two products with identical recipes but wildly different volumes must
    NOT split the stream evenly. Without the Q weighting both would get 50%.
    """
    recipe = (
        RecipeLine("HighVolume", 1.0, 1_000),
        RecipeLine("LowVolume", 1.0, 10),
    )
    use = _by_id(reconcile_stream("Steel", recipe, 1_010.0))
    assert use["HighVolume"].share == pytest.approx(1000 / 1010)
    assert use["LowVolume"].share == pytest.approx(10 / 1010)
    assert use["HighVolume"].share != pytest.approx(0.5)


def test_per_unit_actual_exceeds_the_recipe_by_the_yield_gap():
    """The number that actually matters to a buyer: real kg per real part."""
    use = _by_id(reconcile_stream("Steel", COMPANY_C_STEEL, 27_400.0))
    assert use["Nuts"].per_unit_actual > 0.012
    assert use["Nuts"].per_unit_actual == pytest.approx(0.01236, abs=1e-5)


def test_a_product_that_made_nothing_gets_nothing():
    recipe = (
        RecipeLine("Made", 1.0, 100),
        RecipeLine("NotMade", 1.0, 0),
    )
    use = _by_id(reconcile_stream("Steel", recipe, 100.0))
    assert use["NotMade"].allocated == pytest.approx(0.0)
    assert use["Made"].allocated == pytest.approx(100.0)


# ===========================================================================
# Refusals
# ===========================================================================

def test_consuming_less_than_the_recipe_raises():
    """Impossible without drawing on stock, so a human should look."""
    with pytest.raises(YieldGapError) as exc:
        reconcile_stream("Steel", COMPANY_C_STEEL, 20_000.0)
    assert "recipe needs" in str(exc.value)


def test_under_consumption_can_be_allowed_deliberately():
    r = reconcile_stream("Steel", COMPANY_C_STEEL, 20_000.0,
                         allow_under_consumption=True)
    assert sum(u.allocated for u in r.per_product) == pytest.approx(20_000.0)
    assert any("BELOW the recipe" in n for n in r.notes)


def test_an_implausible_yield_gap_raises():
    with pytest.raises(YieldGapError) as exc:
        reconcile_stream("Steel", COMPANY_C_STEEL, 100_000.0)
    assert "unit mix-up" in str(exc.value)


def test_zero_production_everywhere_raises_rather_than_dividing_by_zero():
    recipe = (RecipeLine("A", 1.0, 0), RecipeLine("B", 2.0, 0))
    with pytest.raises(ValidationError):
        reconcile_stream("Steel", recipe, 100.0)


def test_empty_recipe_raises():
    with pytest.raises(ValidationError):
        reconcile_stream("Steel", (), 100.0)


def test_duplicate_product_ids_raise():
    recipe = (RecipeLine("Nuts", 1.0, 10), RecipeLine("Nuts", 2.0, 10))
    with pytest.raises(ValidationError):
        reconcile_stream("Steel", recipe, 100.0)


def test_negative_production_raises():
    with pytest.raises(ValidationError):
        RecipeLine("Nuts", 1.0, -5)


# ===========================================================================
# Electricity: production vs overhead
# ===========================================================================

def test_overhead_is_split_out_not_allocated():
    """Company A: 465,000 kWh metered, 394,000 sub-metered to production."""
    production, overhead = split_metered_total(465_000.0, 394_000.0)
    assert production == pytest.approx(394_000.0)
    assert overhead == pytest.approx(71_000.0)


def test_production_above_total_raises():
    with pytest.raises(ValidationError) as exc:
        split_metered_total(100.0, 150.0)
    assert "sub-meter" in str(exc.value)


def test_electricity_reconciles_like_material():
    """Company C: 215,000 kWh theoretical, 226,000 sub-metered."""
    recipe = (
        RecipeLine("Nuts", 0.05, 500_000),
        RecipeLine("Hammers", 1.80, 30_000),
        RecipeLine("Drink Cans", 0.12, 900_000),
        RecipeLine("Copper Mallets", 3.50, 8_000),
    )
    production, overhead = split_metered_total(268_000.0, 226_000.0)
    r = reconcile_stream(
        "Electricity", recipe, production,
        kind=StreamKind.ELECTRICITY, unit="kWh",
        input_quantity=268_000.0, unallocated_quantity=overhead,
    )
    assert r.theoretical_total == pytest.approx(215_000.0)
    assert r.yield_gap_pct == pytest.approx(5.12, abs=0.01)
    assert r.unallocated_quantity == pytest.approx(42_000.0)
    assert sum(u.allocated for u in r.per_product) == pytest.approx(226_000.0)


def test_overhead_never_reaches_a_product():
    recipe = (RecipeLine("Nuts", 0.05, 500_000),)
    r = reconcile_stream(
        "Electricity", recipe, 26_000.0,
        kind=StreamKind.ELECTRICITY, unit="kWh",
        input_quantity=40_000.0, unallocated_quantity=14_000.0,
    )
    assert sum(u.allocated for u in r.per_product) == pytest.approx(26_000.0)
    assert r.input_quantity == pytest.approx(40_000.0)
    assert r.unallocated_quantity == pytest.approx(14_000.0)


# ===========================================================================
# Site-level allocation
# ===========================================================================

def test_site_fuel_splits_on_the_given_weights():
    out = allocate_site_level(3_200.0, {"Nuts": 60_000.0, "Hammers": 27_000.0})
    assert sum(out.values()) == pytest.approx(3_200.0)
    assert out["Nuts"] == pytest.approx(3_200.0 * 60_000 / 87_000)


def test_site_allocation_with_no_weight_raises():
    with pytest.raises(ValidationError) as exc:
        allocate_site_level(100.0, {"Nuts": 0.0, "Bolts": 0.0})
    assert "no basis" in str(exc.value)


def test_site_allocation_with_no_products_raises():
    with pytest.raises(ValidationError):
        allocate_site_level(100.0, {})


# ===========================================================================
# End to end against the dummy dataset's own derived sheet
# ===========================================================================

def test_company_a_steel_matches_the_workbook():
    recipe = (
        RecipeLine("Nuts", 0.012, 1_200_000),
        RecipeLine("Bolts", 0.045, 400_000),
        RecipeLine("Hammers", 0.620, 15_000),
    )
    r = reconcile_stream("Steel", recipe, 43_200.0,
                         input_quantity=45_000.0, unallocated_quantity=1_800.0)
    assert r.theoretical_total == pytest.approx(41_700.0)
    assert r.yield_gap_pct == pytest.approx(3.60, abs=0.01)
    use = _by_id(r)
    assert use["Nuts"].share == pytest.approx(14_400 / 41_700)
    assert use["Bolts"].share == pytest.approx(18_000 / 41_700)
    assert use["Hammers"].share == pytest.approx(9_300 / 41_700)


def test_single_product_takes_everything():
    """Company C's aluminium: only Drink Cans use it."""
    recipe = (RecipeLine("Drink Cans", 0.0145, 900_000),)
    r = reconcile_stream("Aluminium", recipe, 13_400.0,
                         input_quantity=14_000.0, unallocated_quantity=600.0)
    use = _by_id(r)
    assert use["Drink Cans"].share == pytest.approx(1.0)
    assert use["Drink Cans"].allocated == pytest.approx(13_400.0)
