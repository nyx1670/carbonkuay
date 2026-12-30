"""
Tests for carbon_math, built around MATHEMATICAL_MODEL.md's own worked
examples wherever the spec provides them -- those are the closest thing to
an independent ground truth we have.

    pytest test_carbon_math.py -v
"""

import math

import pytest

import carbon_math as cm


# ---------------------------------------------------------------------------
# units
# ---------------------------------------------------------------------------

def test_convert_within_dimension():
    assert cm.convert(180, "MWh", "kWh") == pytest.approx(180_000)
    assert cm.convert(1, "t", "kg") == pytest.approx(1_000)
    assert cm.convert(1, "m3", "L") == pytest.approx(1_000)


def test_convert_refuses_across_dimensions():
    # liters -> kg would need a density. The spec forbids inferring it.
    with pytest.raises(cm.IncompatibleUnitError):
        cm.convert(100, "L", "kg")


def test_custom_units_exact_match_only():
    assert cm.convert(5, "widgets", "widgets") == 5.0
    with pytest.raises(cm.IncompatibleUnitError):
        cm.convert(5, "widgets", "gadgets")


# ---------------------------------------------------------------------------
# EQ-01
# ---------------------------------------------------------------------------

def test_eq01_spec_worked_example():
    """Spec: 180 MWh x 1,000 kWh/MWh x 0.5 kgCO2e/kWh = 90,000 kgCO2e."""
    line = cm.ActivityLine("L1", "electricity", 180, "MWh")
    factor = cm.EmissionFactor("EF-ELEC", 0.5, "kWh", "v1")
    result = cm.calculate_activity_emission(line, factor)
    assert result.emissions_kgco2e == pytest.approx(90_000)
    assert result.normalized_quantity == pytest.approx(180_000)
    assert result.factor_version == "v1"


def test_eq01_missing_factor_raises_never_zero():
    line = cm.ActivityLine("L1", "unknown_fuel", 100, "L")
    with pytest.raises(cm.MissingFactorError):
        cm.calculate_activity_emission(line, None)


def test_eq01_rejects_negative_and_nonfinite():
    factor = cm.EmissionFactor("EF", 0.5, "kWh", "v1")
    with pytest.raises(cm.ValidationError):
        cm.calculate_activity_emission(cm.ActivityLine("L", "e", -5, "kWh"), factor)
    with pytest.raises(cm.ValidationError):
        cm.calculate_activity_emission(
            cm.ActivityLine("L", "e", float("nan"), "kWh"), factor
        )


# ---------------------------------------------------------------------------
# EQ-02
# ---------------------------------------------------------------------------

def test_eq02_spec_worked_example():
    """Spec: 90,000 x 0.60 = 54,000 kgCO2e."""
    assert cm.allocate_product_emission(90_000, 0.60) == pytest.approx(54_000)


def test_eq02_shares_may_sum_below_one():
    """Unallocated residual is explicitly allowed -- NOT forced to equal 1."""
    allocs = [
        cm.ProductAllocation("L1", "P1", 0.5),
        cm.ProductAllocation("L1", "P2", 0.2),
    ]
    cm.validate_product_shares(allocs)  # 0.7 total is fine


def test_eq02_shares_above_one_rejected():
    allocs = [
        cm.ProductAllocation("L1", "P1", 0.6),
        cm.ProductAllocation("L1", "P2", 0.6),
    ]
    with pytest.raises(cm.ValidationError):
        cm.validate_product_shares(allocs)


def test_eq02_shares_are_per_line_not_global():
    """Two lines each fully allocated is fine; the constraint is per line."""
    allocs = [
        cm.ProductAllocation("L1", "P1", 1.0),
        cm.ProductAllocation("L2", "P1", 1.0),
    ]
    cm.validate_product_shares(allocs)


# ---------------------------------------------------------------------------
# EQ-03
# ---------------------------------------------------------------------------

def test_eq03_spec_worked_example():
    """Spec: 19,440 + 54,000 + 45,000 = 118,440 using location-based."""
    allocated = [
        (cm.Scope.SCOPE_1, 19_440.0),
        (cm.Scope.SCOPE_2_LOCATION, 54_000.0),
        (cm.Scope.SCOPE_3_UPSTREAM, 45_000.0),
    ]
    totals = cm.scope_totals(allocated, cm.Scope2Method.LOCATION)
    assert totals.total == pytest.approx(118_440)


def test_eq03_scope2_methods_never_summed_together():
    allocated = [
        (cm.Scope.SCOPE_2_LOCATION, 100.0),
        (cm.Scope.SCOPE_2_MARKET, 10.0),
    ]
    loc = cm.scope_totals(allocated, cm.Scope2Method.LOCATION)
    mkt = cm.scope_totals(allocated, cm.Scope2Method.MARKET)
    assert loc.total == pytest.approx(100.0)
    assert mkt.total == pytest.approx(10.0)
    # Both still disclosed regardless of which was selected.
    assert loc.scope_2_market == pytest.approx(10.0)
    assert mkt.scope_2_location == pytest.approx(100.0)


def test_eq03_rejects_when_selected_method_has_no_data():
    allocated = [(cm.Scope.SCOPE_2_LOCATION, 100.0)]
    with pytest.raises(cm.ValidationError):
        cm.scope_totals(allocated, cm.Scope2Method.MARKET)


# ---------------------------------------------------------------------------
# EQ-04
# ---------------------------------------------------------------------------

def test_eq04_spec_worked_example():
    """Spec: 118,440 / 100,000 = 1.1844 kgCO2e/kg-product."""
    assert cm.calculate_product_intensity(118_440, 100_000) == pytest.approx(1.1844)


def test_eq04_zero_production_raises_not_zero_intensity():
    with pytest.raises(cm.ValidationError):
        cm.calculate_product_intensity(118_440, 0)


# ---------------------------------------------------------------------------
# EQ-05 / EQ-06 / EQ-15
# ---------------------------------------------------------------------------

def test_eq05_spec_worked_example_quantity_mode():
    """Spec: Buyer A receives 50,000 x 1.1844 = 59,220 kgCO2e."""
    purchases = [cm.BuyerPurchase("BUYER-A", quantity=50_000)]
    out = cm.allocate_to_buyers(1.1844, purchases)
    assert out[0].emissions_kgco2e == pytest.approx(59_220)
    assert out[0].basis == "quantity"


def test_eq05_income_mode_matches_current_ui_behaviour():
    """Economic allocation: 10k/20k/40k income splits total by revenue share."""
    purchases = [
        cm.BuyerPurchase("B1", income=10_000),
        cm.BuyerPurchase("B2", income=20_000),
        cm.BuyerPurchase("B3", income=40_000),
    ]
    total = 700.0
    out = cm.allocate_to_buyers(0.0, purchases, total_emissions=total)
    got = {a.buyer_id: a.emissions_kgco2e for a in out}
    assert got["B1"] == pytest.approx(100.0)
    assert got["B2"] == pytest.approx(200.0)
    assert got["B3"] == pytest.approx(400.0)
    # Conservation: allocation must sum back to the total.
    assert sum(got.values()) == pytest.approx(total)
    assert all(a.basis == "income" for a in out)


def test_eq05_duplicate_buyer_ids_rejected():
    purchases = [
        cm.BuyerPurchase("B1", quantity=10),
        cm.BuyerPurchase("B1", quantity=20),
    ]
    with pytest.raises(cm.ValidationError):
        cm.allocate_to_buyers(1.0, purchases)


def test_eq06_spec_worked_example_passes():
    """Spec: 50,000 + 30,000 = 80,000 <= 90,000 <= 100,000."""
    purchases = [
        cm.BuyerPurchase("A", quantity=50_000),
        cm.BuyerPurchase("B", quantity=30_000),
    ]
    cm.check_conservation(purchases, q_available=90_000, q_produced=100_000)


def test_eq06_over_allocation_raises_and_never_normalizes():
    purchases = [
        cm.BuyerPurchase("A", quantity=60_000),
        cm.BuyerPurchase("B", quantity=50_000),
    ]
    with pytest.raises(cm.OverAllocationError):
        cm.check_conservation(purchases, q_available=90_000, q_produced=100_000)


def test_eq06_skipped_when_quantities_not_collected_yet():
    """Income-mode purchases: nothing quantity-based to conserve, no crash."""
    purchases = [cm.BuyerPurchase("A", income=1000)]
    cm.check_conservation(purchases, q_available=None, q_produced=None)


def test_eq15_spec_worked_example():
    """Spec: 80,000 / 90,000 = 0.8889."""
    purchases = [
        cm.BuyerPurchase("A", quantity=50_000),
        cm.BuyerPurchase("B", quantity=30_000),
    ]
    assert cm.allocation_ratio(purchases, 90_000) == pytest.approx(0.8889, abs=1e-4)


def test_eq15_ratio_above_one_raises():
    purchases = [cm.BuyerPurchase("A", quantity=100)]
    with pytest.raises(cm.OverAllocationError):
        cm.allocation_ratio(purchases, 50)


# ---------------------------------------------------------------------------
# EQ-14
# ---------------------------------------------------------------------------

def test_eq14_spec_worked_example_keeps_categories_separate():
    """Spec: Buyer 1 records (Cat1=10, Cat4=3, Cat1=2) -> Cat1=12, Cat4=3."""
    attrs = [
        cm.BuyerAttribution("B1", "P1", "CATEGORY_1", 10.0, "quantity"),
        cm.BuyerAttribution("B1", "P2", "CATEGORY_4", 3.0, "quantity"),
        cm.BuyerAttribution("B1", "P3", "CATEGORY_1", 2.0, "quantity"),
    ]
    out = cm.aggregate_buyer_scope3(attrs)
    assert out[("B1", "CATEGORY_1")] == pytest.approx(12.0)
    assert out[("B1", "CATEGORY_4")] == pytest.approx(3.0)


# ---------------------------------------------------------------------------
# EQ-07 / EQ-08
# ---------------------------------------------------------------------------

def test_eq07_is_reproducible_with_same_seed():
    lines = [cm.ActivityLine("L1", "electricity", 1000, "kWh")]
    factors = {"electricity": cm.EmissionFactor("EF", 0.5, "kWh", "v1")}
    a = cm.propagate_activity_lines(lines, factors, n_draws=500, seed=42)
    b = cm.propagate_activity_lines(lines, factors, n_draws=500, seed=42)
    assert (a["samples"] == b["samples"]).all()


def test_eq07_different_seeds_differ():
    lines = [cm.ActivityLine("L1", "electricity", 1000, "kWh")]
    factors = {"electricity": cm.EmissionFactor("EF", 0.5, "kWh", "v1")}
    a = cm.propagate_activity_lines(lines, factors, n_draws=500, seed=42)
    b = cm.propagate_activity_lines(lines, factors, n_draws=500, seed=7)
    assert not (a["samples"] == b["samples"]).all()


def test_eq07_reports_assumed_cv_lines():
    """A line with no declared CV must be flagged, not silently defaulted."""
    lines = [cm.ActivityLine("L1", "electricity", 1000, "kWh")]
    factors = {"electricity": cm.EmissionFactor("EF", 0.5, "kWh", "v1")}
    out = cm.propagate_activity_lines(lines, factors, n_draws=200, seed=1)
    assert out["assumed_cv_lines"] == ["L1"]
    assert out["assumed_cv_value"] == cm.DEFAULT_RELATIVE_CV


def test_eq07_centres_near_deterministic_value():
    """Median of the simulated total should sit near 1000 x 0.5 = 500."""
    lines = [cm.ActivityLine("L1", "electricity", 1000, "kWh")]
    factors = {"electricity": cm.EmissionFactor("EF", 0.5, "kWh", "v1")}
    out = cm.propagate_activity_lines(lines, factors, n_draws=20_000, seed=42)
    s = cm.summarize(out["samples"])
    assert s["p50"] == pytest.approx(500, rel=0.05)
    assert s["p05"] < s["p50"] < s["p95"]


def test_eq08_ordering_and_relative_half_width():
    samples = [100.0] * 100
    s = cm.summarize(samples)
    assert s["p05"] == s["p50"] == s["p95"] == 100.0
    assert s["relative_half_width"] == pytest.approx(0.0)


def test_eq08_all_zero_samples_give_zero_half_width():
    assert cm.summarize([0.0] * 50)["relative_half_width"] == 0.0


def test_eq08_rejects_negative_samples():
    with pytest.raises(cm.UncertaintyError):
        cm.summarize([-1.0, 2.0, 3.0])


# ---------------------------------------------------------------------------
# EQ-09 / EQ-10 / EQ-11 / EQ-12
# ---------------------------------------------------------------------------

def test_eq09_spec_worked_example():
    """Spec: 80kg score 0, 20kg score 1 -> EC = 0.20 (not 0.50)."""
    assert cm.evidence_weighted_coverage([80, 20], [0.0, 1.0]) == pytest.approx(0.20)


def test_eq09_cannot_be_gamed_by_many_small_receipts():
    """Many small evidenced lines must NOT outweigh one big unevidenced one."""
    emissions = [900.0] + [10.0] * 10
    scores = [0.0] + [1.0] * 10
    ec = cm.evidence_weighted_coverage(emissions, scores)
    assert ec == pytest.approx(0.10)  # document-counting would say ~0.91


def test_eq09_zero_total_emissions_returns_zero():
    assert cm.evidence_weighted_coverage([0.0, 0.0], [1.0, 1.0]) == 0.0


def test_eq10_default_weights_sum_to_one():
    assert sum(cm.DEFAULT_DQS_WEIGHTS.values()) == pytest.approx(1.0)


def test_eq10_all_perfect_scores_give_100():
    scores = {d: 1.0 for d in cm.DQS_DIMENSIONS}
    assert cm.data_quality_score(scores) == pytest.approx(100.0)


def test_eq10_rejects_weights_not_summing_to_one():
    scores = {d: 1.0 for d in cm.DQS_DIMENSIONS}
    bad = {d: 0.5 for d in cm.DQS_DIMENSIONS}
    with pytest.raises(cm.PolicyError):
        cm.data_quality_score(scores, bad)


def test_eq10_rejects_missing_dimension():
    scores = {d: 1.0 for d in cm.DQS_DIMENSIONS[:-1]}
    with pytest.raises(cm.PolicyError):
        cm.data_quality_score(scores)


def test_eq11_raises_not_implemented_on_purpose():
    with pytest.raises(NotImplementedError):
        cm.combined_scores()


def test_eq12_route_priority_order():
    assert cm.choose_route(True, 0.0, False) is cm.Route.SUPPLIER_SPECIFIC
    assert cm.choose_route(False, 0.72, True) is cm.Route.HYBRID
    assert cm.choose_route(False, 0.10, True) is cm.Route.SECONDARY_FALLBACK
    assert cm.choose_route(False, 0.10, False) is cm.Route.NEEDS_REVIEW


def test_eq12_spec_worked_example_hybrid():
    """Spec: coverage 0.72 plus fallback selects HYBRID when a gate fails."""
    assert cm.choose_route(False, 0.72, True) is cm.Route.HYBRID


def test_eq12_hybrid_blend():
    assert cm.hybrid_intensity(0.72, 1.0, 2.6) == pytest.approx(0.72 + 0.28 * 2.6)
    # Boundaries reduce to the pure cases.
    assert cm.hybrid_intensity(1.0, 1.0, 2.6) == pytest.approx(1.0)
    assert cm.hybrid_intensity(0.0, 1.0, 2.6) == pytest.approx(2.6)


# ---------------------------------------------------------------------------
# EQ-13
# ---------------------------------------------------------------------------

def test_eq13_same_envelope_same_digest():
    env = cm.build_envelope(
        inputs={"a": 1, "b": 2.0},
        factor_snapshots={"EF": "v1"},
        policy_snapshot={"threshold": 0.6},
    )
    assert cm.audit_hash(env) == cm.audit_hash(env)


def test_eq13_key_order_does_not_change_digest():
    e1 = {"inputs": {"a": 1, "b": 2}, "policy_snapshot": {}, "factor_snapshots": {}}
    e2 = {"factor_snapshots": {}, "policy_snapshot": {}, "inputs": {"b": 2, "a": 1}}
    assert cm.audit_hash(e1) == cm.audit_hash(e2)


def test_eq13_changing_any_input_changes_digest():
    base = cm.build_envelope(
        inputs={"quantity": 1000.0},
        factor_snapshots={"EF": "v1"},
        policy_snapshot={"threshold": 0.6},
    )
    changed_input = cm.build_envelope(
        inputs={"quantity": 1000.1},
        factor_snapshots={"EF": "v1"},
        policy_snapshot={"threshold": 0.6},
    )
    changed_factor = cm.build_envelope(
        inputs={"quantity": 1000.0},
        factor_snapshots={"EF": "v2"},
        policy_snapshot={"threshold": 0.6},
    )
    changed_policy = cm.build_envelope(
        inputs={"quantity": 1000.0},
        factor_snapshots={"EF": "v1"},
        policy_snapshot={"threshold": 0.7},
    )
    digests = {
        cm.audit_hash(base),
        cm.audit_hash(changed_input),
        cm.audit_hash(changed_factor),
        cm.audit_hash(changed_policy),
    }
    assert len(digests) == 4  # all different


def test_eq13_float_representation_is_stable():
    """0.1 + 0.2 and 0.3 must hash identically despite float repr."""
    e1 = {"inputs": {"v": 0.1 + 0.2}}
    e2 = {"inputs": {"v": 0.3}}
    assert cm.audit_hash(e1) == cm.audit_hash(e2)


def test_eq13_rejects_non_finite():
    with pytest.raises(cm.CanonicalizationError):
        cm.audit_hash({"inputs": {"v": float("inf")}})
    with pytest.raises(cm.CanonicalizationError):
        cm.audit_hash({"inputs": {"v": float("nan")}})


def test_eq13_digest_is_64_hex_chars():
    h = cm.audit_hash({"inputs": {}})
    assert len(h) == 64
    assert all(c in "0123456789abcdef" for c in h)


# ---------------------------------------------------------------------------
# End-to-end: the spec's worked example, EQ-01 through EQ-05
# ---------------------------------------------------------------------------

def test_end_to_end_spec_chain():
    """Chains the spec's own numbers: 180 MWh -> 90,000 -> 54,000 ->
    118,440 total -> CI 1.1844 -> Buyer A 59,220."""
    elec_line = cm.ActivityLine("L1", "electricity", 180, "MWh", scope=cm.Scope.SCOPE_2_LOCATION)
    elec_factor = cm.EmissionFactor("EF-ELEC", 0.5, "kWh", "2026.1")

    e = cm.calculate_activity_emission(elec_line, elec_factor)
    assert e.emissions_kgco2e == pytest.approx(90_000)

    allocated_elec = cm.allocate_product_emission(e.emissions_kgco2e, 0.60)
    assert allocated_elec == pytest.approx(54_000)

    totals = cm.scope_totals(
        [
            (cm.Scope.SCOPE_1, 19_440.0),
            (cm.Scope.SCOPE_2_LOCATION, allocated_elec),
            (cm.Scope.SCOPE_3_UPSTREAM, 45_000.0),
        ],
        cm.Scope2Method.LOCATION,
    )
    assert totals.total == pytest.approx(118_440)

    ci = cm.calculate_product_intensity(totals.total, 100_000)
    assert ci == pytest.approx(1.1844)

    purchases = [
        cm.BuyerPurchase("BUYER-A", quantity=50_000),
        cm.BuyerPurchase("BUYER-B", quantity=30_000),
    ]
    cm.check_conservation(purchases, q_available=90_000, q_produced=100_000)
    assert cm.allocation_ratio(purchases, 90_000) == pytest.approx(0.8889, abs=1e-4)

    attrs = cm.allocate_to_buyers(ci, purchases)
    by_buyer = {a.buyer_id: a.emissions_kgco2e for a in attrs}
    assert by_buyer["BUYER-A"] == pytest.approx(59_220)
    assert by_buyer["BUYER-B"] == pytest.approx(35_532)

    agg = cm.aggregate_buyer_scope3(attrs)
    assert agg[("BUYER-A", cm.DEFAULT_CATEGORY)] == pytest.approx(59_220)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))
