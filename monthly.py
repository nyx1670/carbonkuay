"""
The monthly pipeline: recipe + actuals + factors -> per-product, per-buyer.

This is the "Report Monthly Data" box on the flow diagram, as code. Pure --
no Streamlit, no file reading -- so it can be tested directly and reused
from an API. Pages render what it returns.

THE PIPELINE
------------
    1. reconcile each stream   (carbon_math.reconcile)
         material: bought - leftover, split by recipe x quantity
         electricity: sub-metered production figure, same rule
         fuel: site-level, allocated on a declared proxy
    2. x emission factor       (carbon_math.engine, EQ-01)
    3. per product             -> intensity per good unit
    4. x buyer share           -> each buyer's attributed emissions
    5. privacy scope           -> buyer_view() strips everything else

WHAT STAYS OUT OF A PRODUCT'S FOOTPRINT
---------------------------------------
Overhead electricity -- metered total minus the production sub-meter --
is computed, reported, and deliberately NOT attributed to any product.
Spreading the canteen lights across nuts would make every figure slightly
wrong in a way nobody could later unpick.

PRIVACY
-------
buyer_view() is the function that makes the product sellable. A supplier
will not upload their customer list to a system that shows Buyer A what
Buyer B purchased. The test suite asserts that a buyer view contains no
other buyer's name, no other buyer's quantity, and not the supplier's
total output.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import carbon_math as cm
import lifecycle
from carbon_math.reconcile import (
    RecipeLine,
    StreamKind,
    StreamReconciliation,
    allocate_site_level,
    reconcile_stream,
    split_metered_total,
)

__all__ = [
    "ProductFootprint",
    "BuyerAttribution",
    "MonthlyReport",
    "BuyerReport",
    "build_monthly_report",
    "buyer_view",
]


@dataclass
class ProductFootprint:
    """One product's emissions for the period."""

    product_id: str
    units_produced: float
    unit: str
    review_status: str
    material_kgco2e: dict[str, float] = field(default_factory=dict)
    electricity_kgco2e: float = 0.0
    fuel_kgco2e: float = 0.0
    # Life-cycle stages beyond the three above, kept out of the totals that
    # are compared between suppliers.
    stage_kgco2e: dict[str, float] = field(default_factory=dict)
    factor_ids: set = field(default_factory=set)

    @property
    def total_kgco2e(self) -> float:
        return sum(self.material_kgco2e.values()) + self.electricity_kgco2e + self.fuel_kgco2e

    @property
    def life_cycle_kgco2e(self) -> float:
        return self.total_kgco2e + sum(self.stage_kgco2e.values())

    @property
    def per_unit_kgco2e(self) -> float:
        """The number a buyer actually wants. Zero production raises upstream."""
        return self.total_kgco2e / self.units_produced if self.units_produced else 0.0

    def by_scope(self) -> dict[str, float]:
        return {
            "SCOPE_1": self.fuel_kgco2e,
            "SCOPE_2_LOCATION": self.electricity_kgco2e,
            "SCOPE_3_UPSTREAM": sum(self.material_kgco2e.values()),
        }


@dataclass
class BuyerAttribution:
    """What one buyer takes from one product."""

    buyer_id: str
    product_id: str
    share_pct: float
    units: float
    kgco2e: float
    stage_kgco2e: float = 0.0

    @property
    def life_cycle_kgco2e(self) -> float:
        return self.kgco2e + self.stage_kgco2e


@dataclass
class MonthlyReport:
    """The supplier's full view. Never shown to a buyer."""

    supplier: str
    country: str
    period: str
    products: dict[str, ProductFootprint]
    reconciliations: tuple[StreamReconciliation, ...]
    attributions: tuple[BuyerAttribution, ...]
    overhead_electricity_kwh: float
    overhead_kgco2e: float
    factor_source: str
    factors_are_placeholder: bool
    notes: tuple[str, ...] = ()
    audit_hash: str = ""
    electricity_estimated: bool = False
    # Factors used this month that the supplier changed, for the audit trail.
    self_entered: tuple = ()

    def by_stage(self) -> dict[str, float]:
        """Life-cycle stages with something in them, in life-cycle order."""
        return {
            stage: total for stage in lifecycle.STAGES
            if (total := sum(p.stage_kgco2e.get(stage, 0.0)
                             for p in self.products.values()))
        }

    @property
    def life_cycle_total(self) -> float:
        return self.total_kgco2e + sum(self.by_stage().values())

    @property
    def total_kgco2e(self) -> float:
        """Products plus unallocated overhead -- the site total."""
        return sum(p.total_kgco2e for p in self.products.values()) + self.overhead_kgco2e

    @property
    def allocated_kgco2e(self) -> float:
        return sum(a.kgco2e for a in self.attributions)

    def by_scope(self) -> dict[str, float]:
        totals = {"SCOPE_1": 0.0, "SCOPE_2_LOCATION": 0.0, "SCOPE_3_UPSTREAM": 0.0}
        for product in self.products.values():
            for scope, value in product.by_scope().items():
                totals[scope] += value
        totals["SCOPE_2_LOCATION"] += self.overhead_kgco2e
        return totals

    def buyers(self) -> list[str]:
        return sorted({a.buyer_id for a in self.attributions})


@dataclass
class BuyerReport:
    """What ONE buyer receives. Deliberately narrow.

    Carries no other buyer's name, no other buyer's volume, and not the
    supplier's total output or site emissions.
    """

    buyer_id: str
    supplier: str
    period: str
    lines: tuple[BuyerAttribution, ...]
    product_intensity: dict[str, float]
    product_review_status: dict[str, str]
    factor_source: str
    factors_are_placeholder: bool
    boundary_note: str
    audit_hash: str = ""
    electricity_estimated: bool = False
    stages: dict[str, float] = field(default_factory=dict)
    self_entered_factors: int = 0

    @property
    def total_kgco2e(self) -> float:
        return sum(line.kgco2e for line in self.lines)

    @property
    def life_cycle_kgco2e(self) -> float:
        return sum(line.life_cycle_kgco2e for line in self.lines)


def build_monthly_report(dataset, factors, supplier_name: str) -> MonthlyReport:
    """Run the whole pipeline for one supplier and one period.

    `dataset` and `factors` come from data_import. Kept untyped here so
    carbon_math-side code never has to import the Excel layer.
    """
    data = dataset.supplier(supplier_name)
    notes: list[str] = []

    products = {
        name: ProductFootprint(
            product_id=name,
            units_produced=units,
            unit=data.products[name].unit,
            review_status=data.products[name].review_status,
        )
        for name, units in data.production.items()
    }
    if not products:
        raise cm.ValidationError(f"{supplier_name} produced nothing this period")

    reconciliations: list[StreamReconciliation] = []

    # The Excel loader has no such field, hence getattr.
    estimated = getattr(data, "production_kwh_estimated", False)
    if estimated:
        notes.append(
            "Production electricity is estimated from the recipes (no "
            "sub-meter); the rest of the metered total is treated as overhead"
        )

    # --- 1. materials -----------------------------------------------------
    for material, (bought, leftover) in data.purchases.items():
        recipe = [
            RecipeLine(
                product_id=name,
                per_unit=dataset.recipe_material[name][material],
                units_produced=units,
            )
            for name, units in data.production.items()
            if material in dataset.recipe_material.get(name, {})
        ]
        if not recipe:
            notes.append(
                f"{material}: bought but used by no product this period; "
                "treated as stock, not attributed"
            )
            continue

        result = reconcile_stream(
            material, recipe, bought - leftover,
            kind=StreamKind.MATERIAL, unit="kg",
            input_quantity=bought, unallocated_quantity=leftover,
        )
        reconciliations.append(result)

        factor = factors.for_material(material)
        for use in result.per_product:
            line = cm.ActivityLine(
                line_id=f"{supplier_name}/{use.product_id}/{material}",
                activity_type=material,
                quantity=use.allocated,
                unit="kg",
                scope=cm.Scope.SCOPE_3_UPSTREAM,
            )
            emission = cm.calculate_activity_emission(line, factor)
            products[use.product_id].material_kgco2e[material] = emission.emissions_kgco2e

    # --- 2. electricity ---------------------------------------------------
    production_kwh, overhead_kwh = split_metered_total(
        data.total_electricity_kwh, data.production_electricity_kwh
    )
    grid = factors.for_country_electricity(data.country)

    electricity_recipe = [
        RecipeLine(
            product_id=name,
            per_unit=dataset.recipe_electricity[name],
            units_produced=units,
        )
        for name, units in data.production.items()
    ]
    electricity_result = reconcile_stream(
        "Electricity", electricity_recipe, production_kwh,
        kind=StreamKind.ELECTRICITY, unit="kWh",
        input_quantity=data.total_electricity_kwh,
        unallocated_quantity=overhead_kwh,
    )
    reconciliations.append(electricity_result)

    for use in electricity_result.per_product:
        line = cm.ActivityLine(
            line_id=f"{supplier_name}/{use.product_id}/electricity",
            activity_type="Electricity",
            quantity=use.allocated,
            unit="kWh",
            scope=cm.Scope.SCOPE_2_LOCATION,
        )
        products[use.product_id].electricity_kgco2e = (
            cm.calculate_activity_emission(line, grid).emissions_kgco2e
        )

    overhead_emission = cm.calculate_activity_emission(
        cm.ActivityLine(
            line_id=f"{supplier_name}/overhead/electricity",
            activity_type="Electricity",
            quantity=overhead_kwh,
            unit="kWh",
            scope=cm.Scope.SCOPE_2_LOCATION,
        ),
        grid,
    )
    if overhead_kwh > 0:
        notes.append(
            f"{overhead_kwh:,.0f} kWh of site overhead is reported separately "
            "and is NOT included in any product's footprint"
        )

    # --- 3. on-site fuel (Scope 1), allocated on a declared proxy ---------
    if data.fuel_quantity > 0:
        fuel_factor = factors.for_material(data.fuel_type)
        weights = {
            use.product_id: use.allocated
            for use in electricity_result.per_product
        }
        try:
            split = allocate_site_level(
                data.fuel_quantity, weights,
                stream=data.fuel_type, basis="production electricity",
            )
        except cm.ValidationError:
            notes.append(
                f"{data.fuel_type}: no basis to allocate on, left unattributed"
            )
        else:
            notes.append(
                f"{data.fuel_type} is site-level and was allocated in proportion "
                "to production electricity -- an allocation choice, not a "
                "measurement"
            )
            for product_id, quantity in split.items():
                line = cm.ActivityLine(
                    line_id=f"{supplier_name}/{product_id}/fuel",
                    activity_type=data.fuel_type,
                    quantity=quantity,
                    unit=data.fuel_unit,
                    scope=cm.Scope.SCOPE_1,
                )
                products[product_id].fuel_kgco2e = (
                    cm.calculate_activity_emission(line, fuel_factor).emissions_kgco2e
                )

    # --- 3b. which factors each product leans on, and later stages --------
    for name, footprint in products.items():
        footprint.factor_ids = {
            factors.for_material(m).factor_id for m in footprint.material_kgco2e}
        footprint.factor_ids.add(grid.factor_id)
        if footprint.fuel_kgco2e:
            footprint.factor_ids.add(factors.for_material(data.fuel_type).factor_id)

    stages, stage_ids, stage_inputs = lifecycle.compute(
        getattr(data, "lifecycle", None), data.production,
        dataset.recipe_material, grid, factors)
    for name, footprint in products.items():
        footprint.stage_kgco2e = stages.get(name, {})
        footprint.factor_ids |= stage_ids.get(name, set())

    # --- 4. buyers --------------------------------------------------------
    attributions: list[BuyerAttribution] = []
    for product_id, buyer_id, share_pct in data.buyer_shares:
        footprint = products[product_id]
        fraction = share_pct / 100.0
        attributions.append(
            BuyerAttribution(
                buyer_id=buyer_id,
                product_id=product_id,
                share_pct=share_pct,
                units=footprint.units_produced * fraction,
                kgco2e=footprint.total_kgco2e * fraction,
                stage_kgco2e=sum(footprint.stage_kgco2e.values()) * fraction,
            )
        )

    unsold = {
        product_id: 100.0 - sum(
            s for p, _b, s in data.buyer_shares if p == product_id
        )
        for product_id in products
    }
    for product_id, remainder in unsold.items():
        if remainder > 1e-9:
            notes.append(
                f"{product_id}: {remainder:.1f}% of output is unsold or went to "
                "customers not named; its emissions stay with the supplier"
            )

    report = MonthlyReport(
        supplier=supplier_name,
        country=data.country,
        period=dataset.period,
        products=products,
        reconciliations=tuple(reconciliations),
        attributions=tuple(attributions),
        overhead_electricity_kwh=overhead_kwh,
        overhead_kgco2e=overhead_emission.emissions_kgco2e,
        factor_source=factors.source_file,
        factors_are_placeholder=factors.all_placeholder,
        notes=tuple(notes),
        electricity_estimated=estimated,
    )

    used_stage_factors = set().union(*stage_ids.values())
    changed = []
    for fid in sorted(set().union(*(p.factor_ids for p in products.values()))):
        factor = lifecycle.factor_for(factors, fid)
        if factor.version.startswith("self-entered"):
            changed.append({
                "factor": fid, "value": factor.value,
                "unit": factor.denominator_unit, "source": factor.source,
                "from": factor.published,
                "entered": factor.version.removeprefix("self-entered ")})
    report.self_entered = tuple(changed)
    if changed:
        report.notes += (
            f"{len(changed)} emission factor(s) were entered by the supplier "
            "and have not been verified",)

    # EQ-13: hash the INPUTS, the factor versions, the policy and the code
    # version -- never the results. Same inputs must give the same digest,
    # which is the property that makes the hash checkable by a third party.
    used_factor_ids = sorted(
        {factors.for_material(m).factor_id for m in data.purchases}
        | {grid.factor_id}
        | ({factors.for_material(data.fuel_type).factor_id}
           if data.fuel_quantity > 0 else set())
    )
    used_factor_ids = sorted(set(used_factor_ids) | used_stage_factors)
    report.audit_hash = cm.audit_hash(
        cm.build_envelope(
            inputs={
                "supplier": supplier_name,
                "country": data.country,
                "production": dict(sorted(data.production.items())),
                "purchases": {k: list(v) for k, v in sorted(data.purchases.items())},
                "total_electricity_kwh": data.total_electricity_kwh,
                "production_electricity_kwh": data.production_electricity_kwh,
                "fuel": [data.fuel_type, data.fuel_quantity, data.fuel_unit],
                "buyer_shares": sorted(data.buyer_shares),
                # Added only when true, so earlier hashes do not change.
                **({"production_electricity_estimated": True} if estimated else {}),
                **({"life_cycle": stage_inputs} if stage_inputs else {}),
            },
            factor_snapshots={
                fid: {
                    "value": f.value,
                    "unit": f.denominator_unit,
                    "version": f.version,
                    "source": f.source,
                }
                for fid in used_factor_ids
                for f in [lifecycle.factor_for(factors, fid)]
            },
            policy_snapshot={
                "material_allocation": "recipe x quantity (quantity-weighted)",
                "electricity_allocation": "recipe x quantity (quantity-weighted)",
                "overhead_treatment": "reported separately, not attributed",
                "fuel_allocation_basis": "production electricity",
                "over_allocation": "refused, never normalized",
            },
            # Both workbooks' digests: a result traces back to the exact
            # files it came from.
            evidence_checksums=[dataset.source_sha256, factors.source_sha256],
            code_version=cm.__version__,
            reporting_period=dataset.period,
        )
    )
    return report


def boundary_text(stages) -> str:
    """What a report covers, built from the stages that were really entered."""
    entered = [lifecycle.STAGES[s].lower() for s in lifecycle.STAGES if stages.get(s)]
    missing = [name for keys, name in (
        (("inbound", "outbound"), "transport"), (("packaging",), "packaging"),
        (("waste",), "waste treatment"), (("use",), "product use"),
        (("end_of_life",), "end-of-life"))
        if not any(stages.get(k) for k in keys)]
    text = ("Covers purchased materials, production electricity and on-site "
            "fuel for the products listed. ")
    if entered:
        text += (f"Also covers, from the supplier's own entries: "
                 f"{', '.join(entered)}. ")
    left_out = ["site overhead"] + missing
    joined = ", ".join(left_out[:-1]) + (" and " if left_out[:-1] else "") + left_out[-1]
    return (text + f"{joined[0].upper()}{joined[1:]} "
            f"{'are' if left_out[:-1] else 'is'} not included. This is a partial "
            "footprint, not a full product carbon footprint, and it has not "
            "been verified by an accredited third party.")


def buyer_view(report: MonthlyReport, buyer_id: str) -> BuyerReport:
    """The privacy-scoped slice for one buyer.

    Everything not belonging to this buyer is dropped here rather than
    hidden in the UI, so no later rendering mistake can leak it.
    """
    lines = tuple(a for a in report.attributions if a.buyer_id == buyer_id)
    if not lines:
        raise cm.ValidationError(
            f"{buyer_id} bought nothing from {report.supplier} in {report.period}"
        )

    bought = {line.product_id for line in lines}
    # This buyer's share of each later stage, for their products only.
    stages: dict[str, float] = {}
    for line in lines:
        for stage, value in report.products[line.product_id].stage_kgco2e.items():
            stages[stage] = stages.get(stage, 0.0) + value * line.share_pct / 100.0
    leaned_on = set().union(*(report.products[p].factor_ids for p in bought))
    changed = sum(1 for f in report.self_entered if f["factor"] in leaned_on)
    return BuyerReport(
        buyer_id=buyer_id,
        supplier=report.supplier,
        period=report.period,
        lines=lines,
        product_intensity={
            product_id: report.products[product_id].per_unit_kgco2e
            for product_id in bought
        },
        product_review_status={
            product_id: report.products[product_id].review_status
            for product_id in bought
        },
        factor_source=report.factor_source,
        factors_are_placeholder=report.factors_are_placeholder,
        boundary_note=boundary_text(stages)
        + (
            " Production electricity is estimated from per-unit recipes, "
            "not metered."
            if report.electricity_estimated else ""
        )
        + (
            f" {changed} emission factor(s) were entered by the supplier and "
            "have not been verified."
            if changed else ""
        ),
        stages={s: stages[s] for s in lifecycle.STAGES if stages.get(s)},
        self_entered_factors=changed,
        audit_hash=report.audit_hash,
        electricity_estimated=report.electricity_estimated,
    )
