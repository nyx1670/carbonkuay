"""
Core accounting: EQ-01 to EQ-06, EQ-14, EQ-15.

Every function here is pure -- no Streamlit, no I/O, no global state -- so
it can be unit-tested directly and reused from an API later.

DESIGN RULE THROUGHOUT: refuse rather than guess. A missing factor raises
instead of contributing zero; an over-allocation raises instead of being
normalized down; zero production raises instead of yielding zero intensity.
Each of these is an explicit requirement in MATHEMATICAL_MODEL.md, and each
exists because a silently-wrong number is undetectable downstream.
"""

from __future__ import annotations

import math

from .types import (
    ActivityEmission,
    ActivityLine,
    BuyerAttribution,
    BuyerPurchase,
    EmissionFactor,
    ProductAllocation,
    Scope,
    Scope2Method,
    ScopeTotals,
)
from .units import convert

__all__ = [
    "MissingFactorError",
    "OverAllocationError",
    "ValidationError",
    "calculate_activity_emission",
    "allocate_product_emission",
    "validate_product_shares",
    "scope_totals",
    "calculate_product_intensity",
    "allocate_to_buyers",
    "check_conservation",
    "allocation_ratio",
    "aggregate_buyer_scope3",
]


class ValidationError(ValueError):
    """An input that fails one of the spec's stated validation rules."""


class MissingFactorError(ValidationError):
    """No emission factor for this activity. EQ-01's edge-case rule is
    explicit: NEEDS_REVIEW, never substitute 0."""


class OverAllocationError(ValidationError):
    """EQ-06/EQ-15: more was allocated than exists. Never normalized."""


def _require_finite(value: float, name: str, *, allow_negative: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{name} must be numeric, got {type(value).__name__}")
    if not math.isfinite(value):
        raise ValidationError(f"{name} must be finite, got {value!r}")
    if not allow_negative and value < 0:
        raise ValidationError(f"{name} must be >= 0, got {value!r}")
    return float(value)


# ---------------------------------------------------------------------------
# EQ-01 -- Emissions by activity
# ---------------------------------------------------------------------------

def calculate_activity_emission(
    line: ActivityLine,
    factor: EmissionFactor | None,
) -> ActivityEmission:
    """EQ-01: e[i,k,t] = A[i,k,t] x EF[k,t,v] x CF[k]

    The activity is converted into the factor's denominator unit first --
    that conversion is a separate step (units.convert), not a third
    multiplicand. The "x 1,000" in the spec's worked example
    (180 MWh x 1,000 x 0.5) is this conversion, not CF.

    Raises MissingFactorError when `factor` is None, per EQ-01's edge case
    "no factor -> NEEDS_REVIEW; never substitute 0".
    """
    if factor is None:
        raise MissingFactorError(
            f"No emission factor for activity {line.activity_type!r} "
            f"(line {line.line_id!r}). Route this to NEEDS_REVIEW or an "
            "approved fallback -- it must not be treated as zero emissions."
        )

    quantity = _require_finite(line.quantity, f"line {line.line_id} quantity")
    factor_value = _require_finite(factor.value, f"factor {factor.factor_id} value")
    cf = _require_finite(factor.cf, f"factor {factor.factor_id} cf")

    normalized = convert(quantity, line.unit, factor.denominator_unit)
    emissions = normalized * factor_value * cf

    return ActivityEmission(
        line_id=line.line_id,
        scope=line.scope,
        emissions_kgco2e=emissions,
        normalized_quantity=normalized,
        normalized_unit=factor.denominator_unit,
        factor_id=factor.factor_id,
        factor_version=factor.version,
    )


# ---------------------------------------------------------------------------
# EQ-02 -- Product allocation
# ---------------------------------------------------------------------------

def allocate_product_emission(emissions_kgco2e: float, alpha: float) -> float:
    """EQ-02: e[i,p,k,t] = e[i,k,t] x alpha[i,p,k,t], with 0 <= alpha <= 1."""
    e = _require_finite(emissions_kgco2e, "emissions", allow_negative=True)
    a = _require_finite(alpha, "alpha")
    if a > 1.0:
        raise ValidationError(f"alpha must be <= 1, got {a!r}")
    return e * a


def validate_product_shares(allocations: list[ProductAllocation]) -> None:
    """EQ-02's constraint: sum_p alpha <= 1 PER SOURCE LINE.

    Note this is `<=`, not `==`. An unallocated residual is legitimate and
    expected -- a facility's electricity may also power an office or a
    product that isn't being assessed. Forcing equality would inflate the
    assessed products to absorb 100% of a shared resource. The spec states
    this directly: "Unallocated residual is allowed and remains outside the
    assessed product."
    """
    by_line: dict[str, float] = {}
    for alloc in allocations:
        a = _require_finite(alloc.alpha, f"alpha for {alloc.line_id}/{alloc.product_id}")
        if a > 1.0:
            raise ValidationError(
                f"alpha for line {alloc.line_id!r} product {alloc.product_id!r} "
                f"is {a!r}; must be within [0, 1]"
            )
        by_line[alloc.line_id] = by_line.get(alloc.line_id, 0.0) + a

    for line_id, total in by_line.items():
        # Small tolerance so floating-point sums of e.g. 0.3+0.3+0.4 don't
        # trip the check at 1.0000000000000002.
        if total > 1.0 + 1e-9:
            raise ValidationError(
                f"Allocation shares for source line {line_id!r} sum to {total:.6f}, "
                "which exceeds 1.0. Emissions cannot be created by allocation."
            )


# ---------------------------------------------------------------------------
# EQ-03 -- Scope totals and Scope 2 method disclosure
# ---------------------------------------------------------------------------

def scope_totals(
    allocated: list[tuple[Scope, float]],
    scope2_method: Scope2Method = Scope2Method.LOCATION,
) -> ScopeTotals:
    """EQ-03: sum per scope, include exactly ONE Scope 2 method in the total.

    `allocated` is a list of (scope, product-allocated emissions) pairs --
    i.e. EQ-02's output, not raw EQ-01 output.

    Raises if any Scope 2 line exists but the selected method has none:
    the spec says to reject rather than silently omit Scope 2, because a
    missing Scope 2 looks identical to a genuinely zero Scope 2 in the
    output, and those mean very different things.

    ASSUMPTION: scope2_method defaults to LOCATION because it's the method
    every reporter can always compute (it only needs a grid average), while
    MARKET requires contractual instruments the supplier may not have.
    """
    totals = {s: 0.0 for s in Scope}
    for scope, value in allocated:
        v = _require_finite(value, f"{scope.value} emissions", allow_negative=True)
        totals[scope] += v

    has_any_scope2 = any(
        scope in (Scope.SCOPE_2_LOCATION, Scope.SCOPE_2_MARKET) for scope, _ in allocated
    )
    selected_scope = (
        Scope.SCOPE_2_LOCATION
        if scope2_method is Scope2Method.LOCATION
        else Scope.SCOPE_2_MARKET
    )
    has_selected = any(scope is selected_scope for scope, _ in allocated)

    if has_any_scope2 and not has_selected:
        raise ValidationError(
            f"Scope 2 data was supplied, but none for the selected method "
            f"({scope2_method.value}). Supply {selected_scope.value} lines or "
            "switch the method -- omitting Scope 2 silently is not allowed."
        )

    total = (
        totals[Scope.SCOPE_1]
        + totals[selected_scope]
        + totals[Scope.SCOPE_3_UPSTREAM]
    )

    return ScopeTotals(
        scope_1=totals[Scope.SCOPE_1],
        scope_2_location=totals[Scope.SCOPE_2_LOCATION],
        scope_2_market=totals[Scope.SCOPE_2_MARKET],
        scope_3_upstream=totals[Scope.SCOPE_3_UPSTREAM],
        scope2_method=scope2_method,
        total=total,
    )


# ---------------------------------------------------------------------------
# EQ-04 -- Product carbon intensity
# ---------------------------------------------------------------------------

def calculate_product_intensity(total_emissions: float, production_quantity: float) -> float:
    """EQ-04: CI = E_total / Q, with Q strictly positive.

    Zero production is a validation error, not an intensity of zero -- the
    spec is explicit that "zero production is not converted to zero
    intensity". Dividing nothing by nothing is undefined, and reporting 0
    would read as "perfectly clean product".
    """
    e = _require_finite(total_emissions, "total emissions", allow_negative=True)
    q = _require_finite(production_quantity, "production quantity")
    if q <= 0:
        raise ValidationError(
            "Production quantity must be strictly positive to compute intensity. "
            "Zero production has undefined intensity, not zero intensity."
        )
    return e / q


# ---------------------------------------------------------------------------
# EQ-05 / EQ-06 / EQ-15 -- Buyer attribution and conservation
# ---------------------------------------------------------------------------

def allocate_to_buyers(
    intensity: float,
    purchases: list[BuyerPurchase],
    product_id: str = "PRODUCT",
    *,
    total_emissions: float | None = None,
) -> list[BuyerAttribution]:
    """EQ-05: E[b<-i,p,t] = CI x Q[b<-i,p,t]

    Two modes, chosen by what the purchases actually carry:

    1. QUANTITY mode (spec-faithful) -- every purchase has `quantity`.
       Each buyer gets CI x their quantity. Conservation (EQ-06) is
       checkable separately against Q_available/Q_produced.

    2. INCOME mode (what the current Streamlit UI collects) -- purchases
       have `income` instead. This is economic allocation: each buyer gets
       total_emissions x (their income / total income). It is a legitimate
       EQ-02 allocation method, but note the limitation below.

       LIMITATION (worth knowing before relying on it): income mode has no
       independent ground truth. Quantity mode can be checked against
       Q_produced -- if a buyer is omitted, the numbers stop adding up.
       With income, an omitted buyer just shrinks the denominator, which
       silently INFLATES every remaining buyer's share with nothing to
       detect it. Prefer quantity mode where the data exists.

    Buyer IDs must be unique and non-empty (EQ-05 validation).
    """
    if not purchases:
        return []

    seen: set[str] = set()
    for p in purchases:
        if not p.buyer_id or not p.buyer_id.strip():
            raise ValidationError("Buyer IDs must be non-empty.")
        if p.buyer_id in seen:
            raise ValidationError(f"Duplicate buyer ID {p.buyer_id!r}.")
        seen.add(p.buyer_id)

    use_quantity = all(p.quantity is not None for p in purchases)

    if use_quantity:
        ci = _require_finite(intensity, "intensity", allow_negative=True)
        out = []
        for p in purchases:
            q = _require_finite(p.quantity, f"buyer {p.buyer_id} quantity")
            out.append(
                BuyerAttribution(
                    buyer_id=p.buyer_id,
                    product_id=product_id,
                    category=p.category,
                    emissions_kgco2e=ci * q,
                    basis="quantity",
                )
            )
        return out

    # Income mode
    if total_emissions is None:
        raise ValidationError(
            "Income-based allocation needs `total_emissions`. Either supply it, "
            "or give every purchase a `quantity` to use EQ-05 directly."
        )
    e_total = _require_finite(total_emissions, "total emissions", allow_negative=True)

    incomes = []
    for p in purchases:
        if p.income is None:
            raise ValidationError(
                f"Buyer {p.buyer_id!r} has neither quantity nor income. "
                "Mixing the two bases within one allocation is not supported, "
                "because the shares would not be comparable."
            )
        incomes.append(_require_finite(p.income, f"buyer {p.buyer_id} income"))

    total_income = sum(incomes)
    if total_income <= 0:
        raise ValidationError(
            "Total buyer income must be positive for economic allocation."
        )

    return [
        BuyerAttribution(
            buyer_id=p.buyer_id,
            product_id=product_id,
            category=p.category,
            emissions_kgco2e=e_total * (inc / total_income),
            basis="income",
        )
        for p, inc in zip(purchases, incomes)
    ]


def check_conservation(
    purchases: list[BuyerPurchase],
    q_available: float | None = None,
    q_produced: float | None = None,
) -> None:
    """EQ-06: sum_b Q[b] <= Q_available <= Q_produced

    Raises OverAllocationError on breach. Never normalizes the quantities
    down to fit -- the spec says "quantities are never silently normalized",
    because an over-allocation is a data error someone needs to see, not a
    rounding artifact to absorb.

    ASSUMPTION / front-end readiness: `q_available` and `q_produced` are not
    collected by the UI yet. When either is None the corresponding check is
    SKIPPED rather than failing -- so today's income-based flow still runs.
    Once the supplier interface collects them, pass them and the guarantee
    switches on with no other change.
    """
    quantities = [p.quantity for p in purchases if p.quantity is not None]
    if not quantities:
        # Income-mode allocation -- nothing quantity-based to conserve.
        return

    allocated = sum(_require_finite(q, "buyer quantity") for q in quantities)

    if q_available is not None:
        avail = _require_finite(q_available, "q_available")
        if allocated > avail + 1e-9:
            raise OverAllocationError(
                f"Buyers were allocated {allocated:g} in total, but only "
                f"{avail:g} is available. The same production cannot be sold twice."
            )
        if q_produced is not None:
            produced = _require_finite(q_produced, "q_produced")
            if avail > produced + 1e-9:
                raise OverAllocationError(
                    f"Available quantity {avail:g} exceeds produced quantity "
                    f"{produced:g}."
                )


def allocation_ratio(
    purchases: list[BuyerPurchase],
    q_available: float | None = None,
) -> float:
    """EQ-15: R_alloc = sum_b Q[b] / Q_available

    Exposes pool utilization as an inspectable number rather than a bare
    pass/fail. 0/0 returns 0.0; a positive allocation against zero
    availability, or any ratio above 1, raises.

    Returns 0.0 when q_available is None (not yet collected by the UI) or
    when allocation is income-based -- there is no pool to ratio against.
    """
    quantities = [p.quantity for p in purchases if p.quantity is not None]
    if not quantities or q_available is None:
        return 0.0

    allocated = sum(_require_finite(q, "buyer quantity") for q in quantities)
    avail = _require_finite(q_available, "q_available")

    if avail == 0:
        if allocated == 0:
            return 0.0
        raise OverAllocationError(
            f"Allocated {allocated:g} against zero available quantity."
        )

    ratio = allocated / avail
    if ratio > 1.0 + 1e-9:
        raise OverAllocationError(
            f"Allocation ratio {ratio:.6f} exceeds 1.0 -- over-allocated."
        )
    return ratio


# ---------------------------------------------------------------------------
# EQ-14 -- Buyer Scope 3 aggregation
# ---------------------------------------------------------------------------

def aggregate_buyer_scope3(
    attributions: list[BuyerAttribution],
) -> dict[tuple[str, str], float]:
    """EQ-14: E[b,t,category] = sum_i sum_p E[b<-i,p,t,category]

    Returns {(buyer_id, category): total_kgco2e}. Categories stay separate:
    the spec forbids merging Category 1 and Category 4 silently, since they
    answer different questions in a buyer's inventory. A caller that wants a
    grand total per buyer must sum across categories deliberately.
    """
    out: dict[tuple[str, str], float] = {}
    for a in attributions:
        if not a.buyer_id or not a.category:
            raise ValidationError("Buyer ID and category labels must be non-empty.")
        e = _require_finite(a.emissions_kgco2e, f"buyer {a.buyer_id} emissions")
        key = (a.buyer_id, a.category)
        out[key] = out.get(key, 0.0) + e
    return out
