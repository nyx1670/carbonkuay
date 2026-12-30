"""
Evidence, data quality, policy scoring and routing:
EQ-09, EQ-10, EQ-11 (stub), EQ-12.

Note the boundary this module sits on. EQ-09/EQ-10 are ACCOUNTING-adjacent
quality measures. EQ-11 is explicitly BUYER POLICY -- the spec is emphatic
that grades and PASS/FAIL are procurement policy, not certification, and
that changing a policy must never change an accounting result. Keeping them
in one module is fine; letting policy leak into engine.py would not be.
"""

from __future__ import annotations

import math

from .types import Route

__all__ = [
    "PolicyError",
    "DQS_DIMENSIONS",
    "DEFAULT_DQS_WEIGHTS",
    "DEFAULT_COVERAGE_THRESHOLD",
    "DEFAULT_EVIDENCE_SCORES",
    "evidence_weighted_coverage",
    "data_quality_score",
    "combined_scores",
    "choose_route",
    "hybrid_intensity",
]


class PolicyError(ValueError):
    """Invalid policy configuration (weights, bands, thresholds)."""


# EQ-10's eight dimensions, verbatim from the spec.
DQS_DIMENSIONS = (
    "completeness",
    "evidence",
    "temporal",
    "geographic",
    "technological",
    "methodological",
    "factor_specificity",
    "verification_status",
)

# ASSUMPTION: the spec says weights are versioned buyer/category config and
# does not give defaults. Equal weighting (1/8 each) is used as the neutral
# starting point -- it asserts no opinion about which dimension matters
# most, which is the honest default when the buyer hasn't said.
DEFAULT_DQS_WEIGHTS = {d: 1.0 / len(DQS_DIMENSIONS) for d in DQS_DIMENSIONS}

# ASSUMPTION: EQ-12's coverage gate threshold is policy, unspecified in the
# spec. 0.60 is a placeholder -- high enough that a mostly-unevidenced
# submission cannot reach HYBRID, low enough to be reachable in practice.
# The spec's own worked example routes coverage 0.72 to HYBRID, so the real
# threshold is somewhere at or below 0.72; 0.60 is consistent with that.
DEFAULT_COVERAGE_THRESHOLD = 0.60

# ASSUMPTION: a starting rubric for EQ-09's v_k, which the spec leaves
# undefined. Keyed by evidence tier so the reviewer UI can map to it later.
DEFAULT_EVIDENCE_SCORES = {
    "metered_bill": 1.0,      # official utility/fuel bill, machine-readable
    "invoice": 0.8,           # supplier invoice or receipt
    "photo_of_bill": 0.6,     # legible photo, not yet verified
    "self_reported": 0.3,     # typed number, no document
    "none": 0.0,              # nothing attached
}


def _require_unit_interval(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PolicyError(f"{name} must be numeric, got {type(value).__name__}")
    if not math.isfinite(value):
        raise PolicyError(f"{name} must be finite, got {value!r}")
    if not (0.0 <= value <= 1.0):
        raise PolicyError(f"{name} must be within [0, 1], got {value!r}")
    return float(value)


# ---------------------------------------------------------------------------
# EQ-09 -- Emission-weighted evidence coverage
# ---------------------------------------------------------------------------

def evidence_weighted_coverage(
    emissions: list[float],
    evidence_scores: list[float],
) -> float:
    """EQ-09: EC = sum_k(e_k x v_k) / sum_k(e_k)

    The point of weighting by EMISSIONS rather than counting documents: a
    naive "% of lines with a receipt" score is gameable by attaching many
    small, low-value receipts while the single biggest source stays
    unverified. Here a large unevidenced source drags the score down hard,
    which is exactly the risk the score exists to surface.

    Worked example from the spec: 80kg with score 0 and 20kg with score 1
    gives EC = 0.20 -- not 0.50, which is what document-counting would say.

    TODO(spec): where v_k comes from is undefined. The notation declares an
    evidence-item index `j` that appears in no equation, so how MULTIPLE
    documents backing ONE line collapse into a single v_k is unspecified.
    DEFAULT_EVIDENCE_SCORES above is a starting rubric, not the spec's.
    """
    if len(emissions) != len(evidence_scores):
        raise PolicyError(
            f"emissions and evidence_scores must align: "
            f"{len(emissions)} vs {len(evidence_scores)}"
        )
    if not emissions:
        raise PolicyError("At least one line is required.")

    total = 0.0
    weighted = 0.0
    for i, (e, v) in enumerate(zip(emissions, evidence_scores)):
        if isinstance(e, bool) or not isinstance(e, (int, float)) or not math.isfinite(e):
            raise PolicyError(f"emissions[{i}] must be a finite number, got {e!r}")
        score = _require_unit_interval(v, f"evidence_scores[{i}]")
        total += float(e)
        weighted += float(e) * score

    if total == 0:
        # Spec: zero total emissions returns zero coverage. There is nothing
        # to evidence, so no coverage claim can be made either way.
        return 0.0
    return weighted / total


# ---------------------------------------------------------------------------
# EQ-10 -- Data Quality Score
# ---------------------------------------------------------------------------

def data_quality_score(
    dimension_scores: dict[str, float],
    weights: dict[str, float] | None = None,
) -> float:
    """EQ-10: DQS = 100 x sum_d(w_d x q_d), weights summing to exactly 1.

    Requires the exact eight dimension keys -- a typo'd or missing
    dimension would otherwise silently drop out of the weighted sum and
    quietly inflate the score.
    """
    w = dict(DEFAULT_DQS_WEIGHTS if weights is None else weights)

    if set(w) != set(DQS_DIMENSIONS):
        missing = set(DQS_DIMENSIONS) - set(w)
        extra = set(w) - set(DQS_DIMENSIONS)
        raise PolicyError(
            f"weights must cover exactly the 8 DQS dimensions. "
            f"Missing: {sorted(missing) or 'none'}. Unexpected: {sorted(extra) or 'none'}."
        )
    if set(dimension_scores) != set(DQS_DIMENSIONS):
        missing = set(DQS_DIMENSIONS) - set(dimension_scores)
        extra = set(dimension_scores) - set(DQS_DIMENSIONS)
        raise PolicyError(
            f"dimension_scores must cover exactly the 8 DQS dimensions. "
            f"Missing: {sorted(missing) or 'none'}. Unexpected: {sorted(extra) or 'none'}."
        )

    weight_sum = 0.0
    for d in DQS_DIMENSIONS:
        wd = _require_unit_interval(w[d], f"weight[{d}]")
        weight_sum += wd
    if abs(weight_sum - 1.0) > 1e-9:
        raise PolicyError(f"weights must sum to 1.0, got {weight_sum!r}")

    score = 0.0
    for d in DQS_DIMENSIONS:
        qd = _require_unit_interval(dimension_scores[d], f"dimension_scores[{d}]")
        score += w[d] * qd
    return 100.0 * score


# ---------------------------------------------------------------------------
# EQ-11 -- Combined policy score and grade  (NOT IMPLEMENTED)
# ---------------------------------------------------------------------------

def combined_scores(*args, **kwargs):
    """EQ-11: S = w_P x P + w_D x DQS + w_T x T + w_TR x TR

    NOT IMPLEMENTED ON PURPOSE.

    TODO(spec): the spec names P (performance), T (trend) and TR
    (traceability) and gives the weighted-sum formula, but never defines how
    any of the three are actually computed -- unlike DQS, which gets its own
    equation. Best reading from context:
      - P  : the supplier's intensity (EQ-04) against some benchmark
      - T  : the supplier's own trajectory across multiple periods
      - TR : completeness of the audit chain (EQ-13 envelope present/valid)

    Those are inferences, not the spec. Implementing them from a guess would
    produce grades that look authoritative while resting on invented
    definitions -- and a grade is the most visible output in the whole
    system. Better to fail loudly here until Senpai confirms the definitions.

    Note also that P and T both need data this system does not yet hold: a
    benchmark to compare against, and at least two prior periods for a trend.
    """
    raise NotImplementedError(
        "EQ-11 is not implemented: P (performance), T (trend) and TR "
        "(traceability) are named in MATHEMATICAL_MODEL.md but never defined. "
        "Confirm their definitions before grades are shown to any buyer."
    )


# ---------------------------------------------------------------------------
# EQ-12 -- Route selection
# ---------------------------------------------------------------------------

def choose_route(
    gates_pass: bool,
    coverage: float,
    fallback_available: bool,
    coverage_threshold: float = DEFAULT_COVERAGE_THRESHOLD,
) -> Route:
    """EQ-12, in the spec's stated priority order:

        1. all hard gates pass                      -> SUPPLIER_SPECIFIC
        2. enough coverage AND approved fallback    -> HYBRID
        3. approved fallback available              -> SECONDARY_FALLBACK
        4. otherwise                                -> NEEDS_REVIEW

    Crucially, NEEDS_REVIEW is not "zero emissions". The spec states FAIL
    never means zero -- a submission that fails its gates still has its
    calculated supplier emissions retained; what changes is whether a final
    buyer-facing value is reported.

    TODO(spec): `coverage` is presumably EQ-09's output (both are called
    "coverage"), but the spec never states the link explicitly. The
    threshold is buyer policy; see DEFAULT_COVERAGE_THRESHOLD.
    """
    c = _require_unit_interval(coverage, "coverage")
    _require_unit_interval(coverage_threshold, "coverage_threshold")

    if gates_pass:
        return Route.SUPPLIER_SPECIFIC
    if c >= coverage_threshold and fallback_available:
        return Route.HYBRID
    if fallback_available:
        return Route.SECONDARY_FALLBACK
    return Route.NEEDS_REVIEW


def hybrid_intensity(
    coverage: float,
    ci_supplier: float,
    ci_fallback: float,
) -> float:
    """EQ-12's blend: CI_hybrid = c x CI_supplier + (1 - c) x CI_fallback

    Reads as: trust the supplier's own data for the share of their footprint
    that is actually evidenced, and fill the remaining gap with the generic
    fallback factor (e.g. a TGO average) rather than assuming the gap is
    clean.
    """
    c = _require_unit_interval(coverage, "coverage")
    for name, value in (("ci_supplier", ci_supplier), ("ci_fallback", ci_fallback)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PolicyError(f"{name} must be numeric, got {type(value).__name__}")
        if not math.isfinite(value):
            raise PolicyError(f"{name} must be finite, got {value!r}")
    return c * float(ci_supplier) + (1.0 - c) * float(ci_fallback)
