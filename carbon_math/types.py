"""
Shared data structures for the carbon_math package.

Kept in their own module so engine/uncertainty/evidence/audit can all
import them without importing each other.

DEFAULTS AND FRONT-END READINESS
--------------------------------
Several fields here don't exist as inputs in the Streamlit UI yet
(reporting_period, scope, scope2_method, category, q_available/q_produced,
alpha). Every one of them has a safe default chosen so the current UI keeps
working unchanged, and so that when the supplier/buyer interfaces do start
sending real values, nothing here needs restructuring.

Where a default is a *guess* rather than a spec requirement, it's marked
ASSUMPTION in the field comment. Search the package for "ASSUMPTION" to see
every place a decision was made for you, and "TODO(spec)" for every place
MATHEMATICAL_MODEL.md is genuinely silent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

__all__ = [
    "Scope",
    "Scope2Method",
    "Route",
    "AllocationMethod",
    "EmissionFactor",
    "ActivityLine",
    "ActivityEmission",
    "ProductAllocation",
    "BuyerPurchase",
    "BuyerAttribution",
    "ScopeTotals",
    "DEFAULT_CATEGORY",
    "DEFAULT_REPORTING_PERIOD",
]


class Scope(str, Enum):
    """EQ-03's `s`. Note Scope 2 is TWO values, not one -- GHG Protocol's
    Scope 2 Guidance requires dual reporting (location-based and
    market-based) and the spec says they are "never silently summed"."""

    SCOPE_1 = "SCOPE_1"
    SCOPE_2_LOCATION = "SCOPE_2_LOCATION"
    SCOPE_2_MARKET = "SCOPE_2_MARKET"
    SCOPE_3_UPSTREAM = "SCOPE_3_UPSTREAM"


class Scope2Method(str, Enum):
    """Which Scope 2 result feeds the reported total (EQ-03's
    `scope2_method_for_total`). The other is still disclosed separately."""

    LOCATION = "LOCATION"
    MARKET = "MARKET"


class Route(str, Enum):
    """EQ-12's four outcomes, best to worst."""

    SUPPLIER_SPECIFIC = "SUPPLIER_SPECIFIC"
    HYBRID = "HYBRID"
    SECONDARY_FALLBACK = "SECONDARY_FALLBACK"
    NEEDS_REVIEW = "NEEDS_REVIEW"


class AllocationMethod(str, Enum):
    """EQ-02's supported allocation labels, verbatim from the spec:
    "physical mass, energy content, production quantity, machine hours,
    economic, direct metering, and user-defined"."""

    PHYSICAL_MASS = "PHYSICAL_MASS"
    ENERGY_CONTENT = "ENERGY_CONTENT"
    PRODUCTION_QUANTITY = "PRODUCTION_QUANTITY"
    MACHINE_HOURS = "MACHINE_HOURS"
    ECONOMIC = "ECONOMIC"
    DIRECT_METERING = "DIRECT_METERING"
    USER_DEFINED = "USER_DEFINED"


# ASSUMPTION: the UI has no category picker yet, and for an SME supplying
# physical goods to a buyer, GHG Protocol Category 1 (Purchased Goods and
# Services) is the overwhelmingly common case. Defaulting here keeps EQ-14
# working before the buyer interface ships. A transport/logistics supplier
# is Category 4 and MUST be set explicitly once that input exists.
DEFAULT_CATEGORY = "CATEGORY_1"

# ASSUMPTION: no reporting-period input exists yet. "UNSPECIFIED" is used
# rather than today's date so that a missing period is visible in the audit
# envelope instead of silently looking like a real, deliberate value.
DEFAULT_REPORTING_PERIOD = "UNSPECIFIED"


@dataclass(frozen=True)
class EmissionFactor:
    """EQ-01's EF[k,t,v], with the lineage metadata EQ-13 hashes.

    `value` is kgCO2e per one `denominator_unit` (e.g. 0.5562 per "kWh").
    `cf` is EQ-01's CF: a dimensionless multiplier reserved for cases where
    a factor is expressed in a raw gas rather than CO2e and needs a GWP
    conversion. It defaults to 1.0, matching the spec's note that the
    prototype passes CF=1 while keeping the parameter explicit.
    """

    factor_id: str
    value: float
    denominator_unit: str
    version: str
    source: str = "UNSPECIFIED"  # e.g. "TGO CFP 2026-07"
    published: str = "UNSPECIFIED"
    cf: float = 1.0
    # Optional uncertainty hint consumed by EQ-07. None means "no declared
    # uncertainty" -- see uncertainty.py for how that is handled.
    relative_cv: float | None = None


@dataclass(frozen=True)
class ActivityLine:
    """One reported activity: EQ-01's A[i,k,t] plus what's needed to pick
    its factor and place it in a scope bucket."""

    line_id: str
    activity_type: str  # key used to look up the factor
    quantity: float
    unit: str
    # ASSUMPTION: the UI does not ask the supplier which scope an activity
    # belongs to (deliberately -- SMEs don't know GHG taxonomy). The caller
    # derives it from activity_type. SCOPE_2_LOCATION is the default only
    # because grid electricity is the most common first line; anything
    # burned on-site is SCOPE_1 and must be set by the caller.
    scope: Scope = Scope.SCOPE_2_LOCATION
    # EQ-07 input. None = no declared uncertainty for the activity itself.
    relative_cv: float | None = None


@dataclass(frozen=True)
class ActivityEmission:
    """EQ-01's output for one line, carrying factor lineage forward."""

    line_id: str
    scope: Scope
    emissions_kgco2e: float
    normalized_quantity: float
    normalized_unit: str
    factor_id: str
    factor_version: str


@dataclass(frozen=True)
class ProductAllocation:
    """EQ-02: what share of one source line belongs to one product."""

    line_id: str
    product_id: str
    alpha: float
    method: AllocationMethod = AllocationMethod.USER_DEFINED
    # The spec requires justification/approver/effective date recorded with
    # every allocation input. Defaulted so existing callers don't break.
    justification: str = "UNSPECIFIED"
    approved_by: str = "UNSPECIFIED"


@dataclass(frozen=True)
class BuyerPurchase:
    """One buyer's purchase from one supplier/product in one period.

    NOTE ON quantity VS income
    --------------------------
    EQ-05 is CI x Q_buyer, i.e. PHYSICAL QUANTITY. The current Streamlit UI
    collects buyer *income* instead and allocates by revenue share. Both are
    legitimate (economic allocation is a named EQ-02 method), but only
    quantity supports EQ-06/EQ-15's conservation checks, because only
    quantity has an independent ground truth (Q_produced) to check against.

    Both fields exist here so the front end can migrate at its own pace:
      - quantity set  -> EQ-05 and the conservation checks both work
      - income only   -> engine falls back to economic allocation and the
                         conservation checks are skipped with a warning
    """

    buyer_id: str
    quantity: float | None = None
    income: float | None = None
    category: str = DEFAULT_CATEGORY


@dataclass(frozen=True)
class BuyerAttribution:
    """EQ-05's output, tagged with the category EQ-14 needs.

    TODO(spec): EQ-05 as written has no category index, but EQ-14 consumes
    E[b<-i,p,t,category]. Tagging at the transaction level (here) is the
    natural fix since a single supplier can be Category 1 for goods and
    Category 4 for delivery -- but confirm this is the intended reading.
    """

    buyer_id: str
    product_id: str
    category: str
    emissions_kgco2e: float
    basis: str  # "quantity" or "income", for traceability


@dataclass
class ScopeTotals:
    """EQ-03's output. Both Scope 2 methods are always reported; exactly
    one is included in `total`."""

    scope_1: float
    scope_2_location: float
    scope_2_market: float
    scope_3_upstream: float
    scope2_method: Scope2Method
    total: float
    per_line: list = field(default_factory=list)
