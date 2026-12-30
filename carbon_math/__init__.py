"""
carbon_math -- reference implementation of MATHEMATICAL_MODEL.md v0.5.0.

Pure calculation only: no Streamlit, no I/O, no global state. The UI layer
(backend.py) should import from here and translate between widget state and
these functions, so the model can be tested, reused from an API, or swapped
without touching page code.

IMPLEMENTATION STATUS
---------------------
Implemented:  EQ-01..EQ-10, EQ-12..EQ-15
Not implemented: EQ-11 (raises NotImplementedError -- P/T/TR are named in
                 the spec but never defined; see evidence.combined_scores)

FINDING THE GAPS
----------------
    grep -rn "TODO(spec)" carbon_math/     # where the spec is genuinely silent
    grep -rn "ASSUMPTION" carbon_math/     # where a default was chosen for you

Nothing in this package invents a number silently. Where a value had to be
assumed, the assumption is named in the code and surfaced in the result
(e.g. uncertainty.propagate_activity_lines reports which lines fell back to
the default CV).
"""

from .audit import (
    CanonicalizationError,
    audit_hash,
    build_envelope,
    canonical_json,
)
from .engine import (
    MissingFactorError,
    OverAllocationError,
    ValidationError,
    aggregate_buyer_scope3,
    allocate_product_emission,
    allocate_to_buyers,
    allocation_ratio,
    calculate_activity_emission,
    calculate_product_intensity,
    check_conservation,
    scope_totals,
    validate_product_shares,
)
from .process_energy import (
    MINUTES_PER_HOUR,
    EnergyBasis,
    InfeasibleScheduleError,
    LineEnergy,
    MachineCycleEnergy,
    MachineSpec,
    MassBalance,
    MassBalanceError,
    Provenance,
    cutting_power_reduction,
    cycle_time_minutes,
    energy_from_power_time,
    idle_power_sensitivity,
    mass_balance,
    metered_line_energy,
    model_line_energy,
    operator_busy_minutes,
    throughput_per_hour,
    to_activity_line,
)
from .reconcile import (
    DEFAULT_MAX_YIELD_GAP_PCT,
    ProductUse,
    RecipeLine,
    StreamKind,
    StreamReconciliation,
    YieldGapError,
    allocate_site_level,
    reconcile_stream,
    split_metered_total,
)
from .product import (
    ELECTRICITY_ONLY_INCLUSIONS,
    GUIDE_DEFAULT_EXCLUSIONS,
    BoundaryError,
    ProductProfile,
)
from .evidence import (
    DEFAULT_COVERAGE_THRESHOLD,
    DEFAULT_DQS_WEIGHTS,
    DEFAULT_EVIDENCE_SCORES,
    DQS_DIMENSIONS,
    PolicyError,
    choose_route,
    combined_scores,
    data_quality_score,
    evidence_weighted_coverage,
    hybrid_intensity,
)
from .types import (
    DEFAULT_CATEGORY,
    DEFAULT_REPORTING_PERIOD,
    ActivityEmission,
    ActivityLine,
    AllocationMethod,
    BuyerAttribution,
    BuyerPurchase,
    EmissionFactor,
    ProductAllocation,
    Route,
    Scope,
    Scope2Method,
    ScopeTotals,
)
from .uncertainty import (
    DEFAULT_DRAWS,
    DEFAULT_RELATIVE_CV,
    DEFAULT_SEED,
    UncertaintyError,
    propagate_activity_lines,
    summarize,
)
from .units import IncompatibleUnitError, UnknownUnitError, convert

__version__ = "0.1.0"

__all__ = [
    "__version__",
    # types
    "Scope", "Scope2Method", "Route", "AllocationMethod",
    "EmissionFactor", "ActivityLine", "ActivityEmission",
    "ProductAllocation", "BuyerPurchase", "BuyerAttribution", "ScopeTotals",
    "DEFAULT_CATEGORY", "DEFAULT_REPORTING_PERIOD",
    # units
    "convert", "IncompatibleUnitError", "UnknownUnitError",
    # engine
    "calculate_activity_emission", "allocate_product_emission",
    "validate_product_shares", "scope_totals", "calculate_product_intensity",
    "allocate_to_buyers", "check_conservation", "allocation_ratio",
    "aggregate_buyer_scope3",
    "ValidationError", "MissingFactorError", "OverAllocationError",
    # uncertainty
    "propagate_activity_lines", "summarize", "UncertaintyError",
    "DEFAULT_RELATIVE_CV", "DEFAULT_DRAWS", "DEFAULT_SEED",
    # evidence / policy
    "evidence_weighted_coverage", "data_quality_score", "combined_scores",
    "choose_route", "hybrid_intensity", "PolicyError",
    "DQS_DIMENSIONS", "DEFAULT_DQS_WEIGHTS", "DEFAULT_COVERAGE_THRESHOLD",
    "DEFAULT_EVIDENCE_SCORES",
    # audit
    "canonical_json", "audit_hash", "build_envelope", "CanonicalizationError",
    # process energy (the step before EQ-01: deriving kWh from machine states)
    "MachineSpec", "MachineCycleEnergy", "LineEnergy", "MassBalance",
    "EnergyBasis", "Provenance", "MINUTES_PER_HOUR",
    "energy_from_power_time", "cycle_time_minutes", "throughput_per_hour",
    "operator_busy_minutes", "model_line_energy", "metered_line_energy",
    "to_activity_line", "mass_balance", "idle_power_sensitivity",
    "cutting_power_reduction",
    "MassBalanceError", "InfeasibleScheduleError",
    # product / boundary declaration
    "ProductProfile", "BoundaryError",
    "GUIDE_DEFAULT_EXCLUSIONS", "ELECTRICITY_ONLY_INCLUSIONS",
    # monthly reconciliation (recipe + actuals -> per-product use)
    "RecipeLine", "ProductUse", "StreamReconciliation", "StreamKind",
    "reconcile_stream", "split_metered_total", "allocate_site_level",
    "YieldGapError", "DEFAULT_MAX_YIELD_GAP_PCT",
]
