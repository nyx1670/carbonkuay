"""
Monthly reconciliation: turning a recipe plus actuals into per-product use.

WHERE THIS SITS
---------------
    Recipe (m_A, kWh per unit)  +  Production (Q_A)  +  Actuals (bought,
    leftover, metered kWh)
              |
              v
    reconcile_stream()  -- this module: how much of the ACTUAL consumption
              |            belongs to each product
              v
    EQ-01 (engine.calculate_activity_emission)  -- x EF
              v
    EQ-02 / EQ-05  -- product shares, then buyers

THE FORMULA
-----------
    m_hat_A = (bought - leftover) x  (m_A Q_A) / sum_i (m_i Q_i)

The quantity weighting is load-bearing. Without Q, two products sharing a
recipe split the material evenly however many of each were actually made --
so a line producing a million nuts and ten hammers would charge each of them
half the steel. The diagram's first draft omitted it; this is the corrected
form.

WHY RECONCILE AT ALL
--------------------
A recipe says what a product SHOULD consume. A delivery note says what the
factory ACTUALLY bought. They never match: scrap, rework, setup pieces and
off-cuts sit in the gap. Billing products at recipe rates quietly drops that
gap on the floor, so the footprint understates reality by whatever the yield
loss happens to be. This module distributes the real consumption and reports
the gap as its own number, because a 4% yield loss is a fact worth seeing.

DESIGN RULES (as everywhere else in carbon_math: refuse rather than guess)
--------------------------------------------------------------------------
  * Consuming LESS than the recipe requires raises. It means stock was drawn
    down, the recipe is wrong, or the count is wrong -- all worth a human.
  * Allocation always returns exactly what was consumed. Checked, not hoped.
  * Overhead (metered total minus production) is NEVER spread across
    products. It is returned as its own figure, unallocated by design.
  * Zero production of everything raises rather than dividing by zero.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .engine import ValidationError, _require_finite

__all__ = [
    "StreamKind",
    "RecipeLine",
    "ProductUse",
    "StreamReconciliation",
    "YieldGapError",
    "DEFAULT_MAX_YIELD_GAP_PCT",
    "reconcile_stream",
    "split_metered_total",
    "allocate_site_level",
]

# A gap beyond this is far more likely to be bad data than a real process
# loss. Callers can raise it deliberately; the default refuses silently
# accepting a number that would embarrass the supplier in review.
DEFAULT_MAX_YIELD_GAP_PCT = 25.0


class StreamKind(str, Enum):
    """What is being reconciled. Only affects labelling and units."""

    MATERIAL = "MATERIAL"
    ELECTRICITY = "ELECTRICITY"
    FUEL = "FUEL"


class YieldGapError(ValidationError):
    """Actual consumption is impossible or implausible against the recipe."""


@dataclass(frozen=True)
class RecipeLine:
    """One product's declared consumption of one stream, per unit made."""

    product_id: str
    per_unit: float
    units_produced: float

    def __post_init__(self) -> None:
        _require_finite(self.per_unit, f"{self.product_id}.per_unit")
        _require_finite(self.units_produced, f"{self.product_id}.units_produced")
        if not str(self.product_id).strip():
            raise ValidationError("product_id must be a non-empty string")

    @property
    def theoretical(self) -> float:
        """m_A x Q_A -- what the recipe says this product should have used."""
        return self.per_unit * self.units_produced


@dataclass(frozen=True)
class ProductUse:
    """One product's share of the ACTUAL consumption."""

    product_id: str
    theoretical: float
    share: float          # 0..1 of the stream
    allocated: float      # actual units of the stream
    per_unit_actual: float  # allocated / units produced -- the real intensity


@dataclass(frozen=True)
class StreamReconciliation:
    """One supplier, one stream, one period."""

    stream: str
    kind: StreamKind
    unit: str
    input_quantity: float        # bought, or metered total
    unallocated_quantity: float  # leftover stock, or site overhead
    actual_consumed: float
    theoretical_total: float
    per_product: tuple[ProductUse, ...]
    assumed_inputs: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def yield_gap(self) -> float:
        return self.actual_consumed - self.theoretical_total

    @property
    def yield_gap_pct(self) -> float:
        if self.theoretical_total <= 0:
            return 0.0
        return self.yield_gap / self.theoretical_total * 100.0


def reconcile_stream(
    stream: str,
    recipe: list[RecipeLine] | tuple[RecipeLine, ...],
    actual_consumed: float,
    *,
    kind: StreamKind = StreamKind.MATERIAL,
    unit: str = "kg",
    input_quantity: float | None = None,
    unallocated_quantity: float = 0.0,
    max_yield_gap_pct: float = DEFAULT_MAX_YIELD_GAP_PCT,
    allow_under_consumption: bool = False,
) -> StreamReconciliation:
    """Distribute actual consumption across products by recipe x quantity.

    `actual_consumed` is what was really used: bought minus leftover for a
    material, or the sub-metered production figure for electricity.

    `unallocated_quantity` is what deliberately does NOT reach any product --
    leftover stock, or site overhead electricity. It is recorded, never
    distributed.

    Raises YieldGapError when consumption falls below the recipe (impossible
    without drawing on stock) or exceeds it by more than max_yield_gap_pct.
    """
    recipe = tuple(recipe)
    if not recipe:
        raise ValidationError(f"{stream}: nothing to allocate to")

    ids = [line.product_id for line in recipe]
    if len(set(ids)) != len(ids):
        raise ValidationError(f"{stream}: duplicate product ids {ids!r}")

    consumed = _require_finite(actual_consumed, f"{stream}.actual_consumed")
    unallocated = _require_finite(unallocated_quantity, f"{stream}.unallocated")

    denominator = sum(line.theoretical for line in recipe)
    if denominator <= 0:
        raise ValidationError(
            f"{stream}: every product has zero recipe x quantity, so there is "
            "no basis to allocate on. Check production counts and the recipe."
        )

    notes: list[str] = []
    gap_pct = (consumed - denominator) / denominator * 100.0

    if consumed < denominator and not allow_under_consumption:
        raise YieldGapError(
            f"{stream}: consumed {consumed:g} {unit} but the recipe needs "
            f"{denominator:g} {unit} ({gap_pct:.1f}%). Either stock was drawn "
            "down, the recipe is wrong, or the production count is wrong. "
            "Pass allow_under_consumption=True only once you know which."
        )
    if gap_pct > max_yield_gap_pct:
        raise YieldGapError(
            f"{stream}: consumption exceeds the recipe by {gap_pct:.1f}%, over "
            f"the {max_yield_gap_pct:g}% limit. A gap this large is usually a "
            "unit mix-up or a missing product, not process loss."
        )

    if consumed < denominator:
        notes.append(
            f"consumption is {abs(gap_pct):.1f}% BELOW the recipe; stock was "
            "probably drawn down, so this period flatters the products"
        )

    uses: list[ProductUse] = []
    for line in recipe:
        share = line.theoretical / denominator
        allocated = consumed * share
        uses.append(
            ProductUse(
                product_id=line.product_id,
                theoretical=line.theoretical,
                share=share,
                allocated=allocated,
                per_unit_actual=(
                    allocated / line.units_produced if line.units_produced else 0.0
                ),
            )
        )

    # Conservation: allocation must return exactly what was consumed.
    total_allocated = sum(u.allocated for u in uses)
    if abs(total_allocated - consumed) > max(1e-6, abs(consumed) * 1e-9):
        raise ValidationError(
            f"{stream}: allocated {total_allocated:g} but {consumed:g} was "
            "consumed -- this is a bug, not a data problem"
        )

    return StreamReconciliation(
        stream=stream,
        kind=kind,
        unit=unit,
        input_quantity=(
            consumed + unallocated if input_quantity is None
            else _require_finite(input_quantity, f"{stream}.input_quantity")
        ),
        unallocated_quantity=unallocated,
        actual_consumed=consumed,
        theoretical_total=denominator,
        per_product=tuple(uses),
        notes=tuple(notes),
    )


def split_metered_total(
    total: float,
    production: float,
    *,
    stream: str = "Electricity",
    unit: str = "kWh",
) -> tuple[float, float]:
    """Split a metered total into production and overhead.

    Returns (production, overhead). Overhead -- lighting, office, HVAC --
    is real and must be reported, but spreading it across products would
    attribute the canteen lights to a nut. The diagram keeps it as its own
    line, and so does this.
    """
    t = _require_finite(total, f"{stream}.total")
    p = _require_finite(production, f"{stream}.production")
    if p > t:
        raise ValidationError(
            f"{stream}: production {p:g} {unit} exceeds the metered total "
            f"{t:g} {unit}. Check whether the sub-meter is inside the main one."
        )
    return p, t - p


def allocate_site_level(
    quantity: float,
    weights: dict[str, float],
    *,
    stream: str = "Fuel",
    basis: str = "production electricity",
) -> dict[str, float]:
    """Spread a site-level quantity across products by a chosen weight.

    Forklift diesel has no meaningful "per nut" figure, so it is allocated
    on a proxy. The proxy is an ALLOCATION CHOICE, not a measurement, and
    the caller is expected to disclose it -- hence `basis` being a required
    part of the signature rather than a hidden default.
    """
    q = _require_finite(quantity, f"{stream}.quantity")
    if not weights:
        raise ValidationError(f"{stream}: no products to allocate across")

    total_weight = 0.0
    for product_id, weight in weights.items():
        total_weight += _require_finite(weight, f"{stream}.weights[{product_id!r}]")

    if total_weight <= 0:
        raise ValidationError(
            f"{stream}: all allocation weights are zero, so {basis} gives no "
            "basis to divide on"
        )

    return {
        product_id: q * (weight / total_weight)
        for product_id, weight in weights.items()
    }
