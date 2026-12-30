"""
Adapter: make the local store look like a loaded workbook.

WHY
---
monthly.build_monthly_report() takes a dataset with a known shape -- it was
written against the Excel loader. Rather than give it a second code path
for storage (two paths means two sets of bugs, and only one gets tested),
this module builds the same shape out of Workspace records.

So there is exactly one pipeline. The Excel importer and the app's own
store are just two ways of filling the same struct.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from storage import MonthlyRecord, ProductRecord, StorageError, Workspace

__all__ = ["WorkspaceDataset", "build_dataset"]


@dataclass
class _SupplierView:
    """Mirrors data_import.SupplierData."""

    company: str
    country: str
    products: dict = field(default_factory=dict)
    production: dict[str, float] = field(default_factory=dict)
    purchases: dict[str, tuple[float, float]] = field(default_factory=dict)
    total_electricity_kwh: float = 0.0
    production_electricity_kwh: float = 0.0
    production_kwh_estimated: bool = False
    fuel_type: str = ""
    fuel_quantity: float = 0.0
    fuel_unit: str = ""
    buyer_shares: list[tuple[str, str, float]] = field(default_factory=list)
    lifecycle: dict = field(default_factory=dict)


@dataclass
class _ProductView:
    """Mirrors data_import.ProductRow."""

    product: str
    unit: str
    price: float
    review_status: str


@dataclass
class WorkspaceDataset:
    """Mirrors data_import.Dataset, built from the local store."""

    period: str
    suppliers: dict[str, _SupplierView]
    buyers: dict[str, dict]
    recipe_material: dict[str, dict[str, float]]
    recipe_electricity: dict[str, float]
    source_file: str
    source_sha256: str

    def supplier(self, name: str) -> _SupplierView:
        try:
            return self.suppliers[name]
        except KeyError:
            raise StorageError(
                f"no supplier {name!r}; have {sorted(self.suppliers)}"
            ) from None

    def buyers_of(self, supplier: str) -> list[str]:
        return sorted({b for _, b, _ in self.supplier(supplier).buyer_shares})


def _buyer_shares(
    sales: list[dict], produced: dict[str, float]
) -> list[tuple[str, str, float]]:
    """Turn sales rows into (product, buyer, share %) for the engine.

    SALES ARE ENTERED AS PIECES, NOT PERCENTAGES
    --------------------------------------------
    A shop-floor supervisor knows they shipped 360,000 nuts to one customer.
    Asking them to work out 30% is arithmetic the computer should do, and
    arithmetic a human does in their head is arithmetic that goes wrong.

    So `units_sold` is the stored truth and the share is derived here. Rows
    written before this change still carry `share_pct`, and those are
    honoured as-is rather than being migrated silently.
    """
    out: list[tuple[str, str, float]] = []
    for row in sales:
        product = row.get("product")
        if product not in produced:
            continue
        buyer = row.get("buyer")
        if not buyer:
            continue

        units = row.get("units_sold")
        if units is not None:
            made = produced[product]
            if made <= 0:
                continue
            share = float(units) / made * 100.0
        elif row.get("share_pct") is not None:
            share = float(row["share_pct"])  # legacy row
        else:
            continue

        if share > 0:
            out.append((product, buyer, share))
    return out


def build_dataset(
    workspace: Workspace,
    username: str,
    period: str,
    *,
    supplier_name: str | None = None,
    month: MonthlyRecord | None = None,
    with_lifecycle: bool = True,
) -> WorkspaceDataset:
    """Assemble one supplier's period from the store.

    Raises rather than guessing when a product has production but no
    recipe: without kg-per-unit there is no basis to allocate material on,
    and a silent zero would understate the footprint.
    """
    # `month` lets an unsaved record be run through the same pipeline.
    if month is None:
        month = workspace.get_monthly(username, period)
    company = supplier_name or username

    recipe_material: dict[str, dict[str, float]] = {}
    recipe_electricity: dict[str, float] = {}
    products: dict[str, _ProductView] = {}

    for code in workspace.list_products(username):
        # The recipe date only matters for what was actually made: a product
        # added later must not break an older month.
        record: ProductRecord = (
            workspace.recipe_for(username, code, period)
            if month.production.get(code, 0) > 0
            else workspace.get_product(username, code)
        )
        products[code] = _ProductView(
            product=code,
            unit=record.production_unit,
            price=record.price,
            review_status=record.review_status,
        )
        if record.recipe_materials:
            recipe_material[code] = dict(record.recipe_materials)
        recipe_electricity[code] = record.recipe_kwh_per_unit

    produced = {k: v for k, v in month.production.items() if v > 0}
    for code in produced:
        if code not in products:
            raise StorageError(
                f"{period}: production recorded for {code!r}, which is not a "
                "registered product. Register it first, or remove the line."
            )
        if code not in recipe_material:
            raise StorageError(
                f"{code}: produced in {period} but has no material recipe. "
                "Add kg-per-unit under My listings -- a missing recipe "
                "would silently understate this product's footprint."
            )
        if not recipe_electricity.get(code):
            raise StorageError(
                f"{code}: produced in {period} but has no kWh-per-unit."
            )

    production_kwh = month.production_electricity_kwh
    if month.production_kwh_estimated:
        production_kwh = sum(
            recipe_electricity[code] * units for code, units in produced.items()
        )

    supplier = _SupplierView(
        company=company,
        country=month.country,
        products=products,
        production=dict(produced),
        purchases={
            material: (float(values[0]), float(values[1]))
            for material, values in month.material_purchases.items()
        },
        total_electricity_kwh=month.total_electricity_kwh,
        production_electricity_kwh=production_kwh,
        production_kwh_estimated=month.production_kwh_estimated,
        fuel_type=month.fuel_type,
        fuel_quantity=month.fuel_quantity,
        fuel_unit=month.fuel_unit,
        buyer_shares=_buyer_shares(month.sales, produced),
        lifecycle=(workspace.get_lifecycle(username, period)
                   if with_lifecycle else {}),
    )

    buyers = {
        row["buyer"]: {"country": "", "registered": False}
        for row in month.sales
    }

    return WorkspaceDataset(
        period=period,
        suppliers={company: supplier},
        buyers=buyers,
        recipe_material=recipe_material,
        recipe_electricity=recipe_electricity,
        source_file=f"local store ({username})",
        source_sha256="",
    )
