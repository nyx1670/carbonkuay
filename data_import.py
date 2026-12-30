"""
Load the two workbooks into typed objects.

    Carbon_Emission_Data_Sheet.xlsx -> FactorCatalogue  (reference, read-only)
    Product_Data_Sheet.xlsx         -> Dataset          (each company's data)

WHY THIS IS NOT INSIDE carbon_math
----------------------------------
carbon_math promises pure calculation: no I/O, no dependencies. Reading
Excel needs pandas and openpyxl, and a package that imports them is no
longer testable in a tenth of a second or reusable from a worker process.
This module is the boundary layer, the same role backend.py plays for
Streamlit.

VALIDATION IS THE POINT
-----------------------
A spreadsheet filled in by hand arrives with merged cells, text in numeric
columns, units baked into headers and trailing spaces in names. Every
failure here names the sheet and the row, and nothing is coerced silently:
"8 kW" in a numeric column is an error, not an invitation to guess.

AUDIT
-----
Each workbook's SHA-256 is recorded on load, so a result can be traced back
to the exact file that produced it. That digest belongs in the audit
envelope alongside the factor version and the code version.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

import carbon_math as cm

__all__ = [
    "ImportError_",
    "FactorCatalogue",
    "ProductRow",
    "SupplierData",
    "Dataset",
    "REVIEW_RANK",
    "file_digest",
    "load_factors",
    "load_products",
    "load_vocabularies",
    "Vocabularies",
]


class ImportError_(Exception):
    """A workbook could not be read, or failed validation."""


# The honest ladder. Only an accredited, INDEPENDENT body may set the top
# rung, and when it does it must carry its own name and certificate
# reference -- which is why the platform cannot set it on its own output.
REVIEW_RANK = {
    "SELF_DECLARED": 0,
    "EVIDENCE_ATTACHED": 1,
    "INTERNALLY_REVIEWED": 2,
    "THIRD_PARTY_VERIFIED": 3,
}


def file_digest(path: Path | str) -> str:
    """SHA-256 of a file, for the audit trail."""
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Sheet reading helpers
# ---------------------------------------------------------------------------

def _read_sheet(path: Path, sheet: str, required: list[str]) -> pd.DataFrame:
    try:
        frame = pd.read_excel(path, sheet_name=sheet)
    except ValueError as exc:
        raise ImportError_(f"{path.name}: no sheet named {sheet!r}") from exc
    except FileNotFoundError as exc:
        raise ImportError_(f"{path} does not exist") from exc

    frame.columns = [str(c).strip() for c in frame.columns]
    missing = [c for c in required if c not in frame.columns]
    if missing:
        raise ImportError_(
            f"{path.name} / {sheet}: missing column(s) {missing}. "
            f"Found: {list(frame.columns)}"
        )
    return frame


def _text(frame: pd.DataFrame, sheet: str, column: str, index: int) -> str:
    value = frame.at[index, column]
    if pd.isna(value):
        raise ImportError_(f"{sheet} row {index + 2}: {column} is empty")
    return str(value).strip()


def _number(frame: pd.DataFrame, sheet: str, column: str, index: int,
            *, allow_zero: bool = True) -> float:
    raw = frame.at[index, column]
    if pd.isna(raw):
        raise ImportError_(f"{sheet} row {index + 2}: {column} is empty")
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ImportError_(
            f"{sheet} row {index + 2}: {column} is {raw!r}, expected a number. "
            "Remove units and spaces from the cell."
        ) from None
    if value < 0:
        raise ImportError_(
            f"{sheet} row {index + 2}: {column} is {value}, which cannot be negative"
        )
    if value == 0 and not allow_zero:
        raise ImportError_(f"{sheet} row {index + 2}: {column} must be greater than 0")
    return value


def _flag(frame: pd.DataFrame, sheet: str, column: str, index: int) -> bool:
    raw = frame.at[index, column]
    if isinstance(raw, bool):
        return raw
    text = str(raw).strip().lower()
    if text in {"true", "yes", "y", "1"}:
        return True
    if text in {"false", "no", "n", "0"}:
        return False
    raise ImportError_(
        f"{sheet} row {index + 2}: {column} is {raw!r}, expected TRUE or FALSE"
    )


# ---------------------------------------------------------------------------
# Carbon_Emission_Data_Sheet.xlsx
# ---------------------------------------------------------------------------

@dataclass
class FactorCatalogue:
    """The reference library. Suppliers read it; they never edit it."""

    factors: dict[str, cm.EmissionFactor]
    by_name: dict[str, str]
    country_electricity: dict[str, str]
    source_file: str
    source_sha256: str

    def for_material(self, material: str) -> cm.EmissionFactor:
        factor_id = self.by_name.get(material.strip())
        if factor_id is None:
            raise ImportError_(
                f"no emission factor named {material!r} in {self.source_file}. "
                "Add it to the Carbon Emission Data Sheet rather than guessing."
            )
        return self.factors[factor_id]

    def for_country_electricity(self, country: str) -> cm.EmissionFactor:
        factor_id = self.country_electricity.get(country.strip())
        if factor_id is None:
            raise ImportError_(
                f"no grid emission factor for {country!r}. Add it to the "
                "CountryElectricity sheet."
            )
        return self.factors[factor_id]

    @property
    def all_placeholder(self) -> bool:
        """True while every factor is still a placeholder.

        Used to decide whether a report must carry the "not a real
        footprint" banner. It should be False only once real sourced values
        are in place.
        """
        return all("placeholder" in f.version.lower()
                   or f.version.startswith("self-entered")
                   for f in self.factors.values())


def load_factors(path: Path | str) -> FactorCatalogue:
    path = Path(path)
    frame = _read_sheet(
        path, "EmissionFactors",
        ["factor_id", "name", "kgco2e_per_unit", "unit", "source", "year", "version"],
    )

    factors: dict[str, cm.EmissionFactor] = {}
    by_name: dict[str, str] = {}

    for i in frame.index:
        factor_id = _text(frame, "EmissionFactors", "factor_id", i)
        name = _text(frame, "EmissionFactors", "name", i)
        if factor_id in factors:
            raise ImportError_(
                f"EmissionFactors row {i + 2}: duplicate factor_id {factor_id!r}"
            )
        if name in by_name:
            raise ImportError_(
                f"EmissionFactors row {i + 2}: duplicate name {name!r}"
            )
        factors[factor_id] = cm.EmissionFactor(
            factor_id=factor_id,
            value=_number(frame, "EmissionFactors", "kgco2e_per_unit", i,
                          allow_zero=False),
            denominator_unit=_text(frame, "EmissionFactors", "unit", i),
            version=_text(frame, "EmissionFactors", "version", i),
            source=_text(frame, "EmissionFactors", "source", i),
            published=_text(frame, "EmissionFactors", "year", i),
        )
        by_name[name] = factor_id

    country = _read_sheet(path, "CountryElectricity", ["country", "factor_id"])
    grid: dict[str, str] = {}
    for i in country.index:
        name = _text(country, "CountryElectricity", "country", i)
        factor_id = _text(country, "CountryElectricity", "factor_id", i)
        if factor_id not in factors:
            raise ImportError_(
                f"CountryElectricity row {i + 2}: factor_id {factor_id!r} is not "
                "in the EmissionFactors sheet"
            )
        grid[name] = factor_id

    return FactorCatalogue(
        factors=factors,
        by_name=by_name,
        country_electricity=grid,
        source_file=path.name,
        source_sha256=file_digest(path),
    )



@dataclass
class Vocabularies:
    """The controlled lists a supplier picks from.

    Free text is what kills a marketplace: Carbon Link can only compare
    "Nuts from A" with "Nuts from B" if both suppliers typed the same word.
    Materials are constrained for a second reason -- a material with no
    emission factor cannot be selected, so factor lookup can never fail at
    report time.
    """

    materials: list[str]
    product_types: list[str]
    product_categories: dict[str, str]
    default_units: dict[str, str]

    def unit_for(self, product_type: str) -> str:
        return self.default_units.get(product_type, "piece")


def load_vocabularies(path: Path | str) -> Vocabularies:
    """Materials and product types, both from the read-only factor sheet."""
    path = Path(path)
    factors = _read_sheet(path, "EmissionFactors", ["kind", "name"])
    materials = sorted(
        _text(factors, "EmissionFactors", "name", i)
        for i in factors.index
        if str(factors.at[i, "kind"]).strip() == "material"
    )

    try:
        types = _read_sheet(
            path, "ProductTypes", ["product_type", "category", "default_unit"])
    except ImportError_:
        # An older factor sheet has no vocabulary. Rather than fail, fall
        # back to an empty list -- My listings then has nothing to edit.
        return Vocabularies(materials, [], {}, {})

    product_types, categories, units = [], {}, {}
    for i in types.index:
        name = _text(types, "ProductTypes", "product_type", i)
        product_types.append(name)
        categories[name] = _text(types, "ProductTypes", "category", i)
        units[name] = _text(types, "ProductTypes", "default_unit", i)

    return Vocabularies(materials, sorted(product_types), categories, units)


# ---------------------------------------------------------------------------
# Product_Data_Sheet.xlsx
# ---------------------------------------------------------------------------

@dataclass
class ProductRow:
    product: str
    unit: str
    price: float
    review_status: str

    @property
    def review_rank(self) -> int:
        return REVIEW_RANK[self.review_status]


@dataclass
class SupplierData:
    company: str
    country: str
    products: dict[str, ProductRow] = field(default_factory=dict)
    production: dict[str, float] = field(default_factory=dict)
    purchases: dict[str, tuple[float, float]] = field(default_factory=dict)
    total_electricity_kwh: float = 0.0
    production_electricity_kwh: float = 0.0
    fuel_type: str = ""
    fuel_quantity: float = 0.0
    fuel_unit: str = ""
    buyer_shares: list[tuple[str, str, float]] = field(default_factory=list)


@dataclass
class Dataset:
    period: str
    suppliers: dict[str, SupplierData]
    buyers: dict[str, dict]
    recipe_material: dict[str, dict[str, float]]
    recipe_electricity: dict[str, float]
    source_file: str
    source_sha256: str

    def supplier(self, name: str) -> SupplierData:
        try:
            return self.suppliers[name]
        except KeyError:
            raise ImportError_(
                f"no supplier {name!r}; have {sorted(self.suppliers)}"
            ) from None

    def buyers_of(self, supplier: str) -> list[str]:
        return sorted({b for _, b, _ in self.supplier(supplier).buyer_shares})


def load_products(path: Path | str) -> Dataset:
    path = Path(path)

    companies = _read_sheet(
        path, "Companies",
        ["company", "country", "is_supplier", "is_buyer", "registered"])
    suppliers: dict[str, SupplierData] = {}
    buyers: dict[str, dict] = {}
    for i in companies.index:
        name = _text(companies, "Companies", "company", i)
        country = _text(companies, "Companies", "country", i)
        if _flag(companies, "Companies", "is_supplier", i):
            suppliers[name] = SupplierData(company=name, country=country)
        if _flag(companies, "Companies", "is_buyer", i):
            buyers[name] = {
                "country": country,
                "registered": _flag(companies, "Companies", "registered", i),
            }

    if not suppliers:
        raise ImportError_("Companies: nobody is marked as a supplier")

    products = _read_sheet(
        path, "Products",
        ["supplier", "product", "unit", "price_thb_per_unit", "review_status"])
    for i in products.index:
        supplier = _text(products, "Products", "supplier", i)
        if supplier not in suppliers:
            raise ImportError_(
                f"Products row {i + 2}: {supplier!r} is not a supplier")
        status = _text(products, "Products", "review_status", i)
        if status not in REVIEW_RANK:
            raise ImportError_(
                f"Products row {i + 2}: review_status {status!r} is not one of "
                f"{sorted(REVIEW_RANK)}")
        product = _text(products, "Products", "product", i)
        suppliers[supplier].products[product] = ProductRow(
            product=product,
            unit=_text(products, "Products", "unit", i),
            price=_number(products, "Products", "price_thb_per_unit", i),
            review_status=status,
        )

    materials = _read_sheet(
        path, "Recipe_Materials", ["product", "material", "kg_per_unit"])
    recipe_material: dict[str, dict[str, float]] = {}
    for i in materials.index:
        product = _text(materials, "Recipe_Materials", "product", i)
        material = _text(materials, "Recipe_Materials", "material", i)
        recipe_material.setdefault(product, {})[material] = _number(
            materials, "Recipe_Materials", "kg_per_unit", i, allow_zero=False)

    electricity = _read_sheet(
        path, "Recipe_Electricity", ["product", "kwh_per_unit"])
    recipe_electricity = {
        _text(electricity, "Recipe_Electricity", "product", i):
            _number(electricity, "Recipe_Electricity", "kwh_per_unit", i)
        for i in electricity.index
    }

    production = _read_sheet(
        path, "Production", ["period", "supplier", "product", "good_units"])
    periods = {str(p).strip() for p in production["period"].dropna()}
    if len(periods) != 1:
        raise ImportError_(
            f"Production: expected one reporting period, found {sorted(periods)}")
    period = periods.pop()

    for i in production.index:
        supplier = _text(production, "Production", "supplier", i)
        if supplier not in suppliers:
            raise ImportError_(
                f"Production row {i + 2}: {supplier!r} is not a supplier")
        product = _text(production, "Production", "product", i)
        if product not in suppliers[supplier].products:
            raise ImportError_(
                f"Production row {i + 2}: {supplier} does not list {product!r} "
                "on the Products sheet")
        if product not in recipe_material:
            raise ImportError_(
                f"Production row {i + 2}: {product!r} has no bill of materials")
        if product not in recipe_electricity:
            raise ImportError_(
                f"Production row {i + 2}: {product!r} has no per-unit electricity")
        suppliers[supplier].production[product] = _number(
            production, "Production", "good_units", i)

    purchases = _read_sheet(
        path, "MaterialPurchases",
        ["period", "supplier", "material", "bought_kg", "leftover_kg"])
    for i in purchases.index:
        supplier = _text(purchases, "MaterialPurchases", "supplier", i)
        if supplier not in suppliers:
            raise ImportError_(
                f"MaterialPurchases row {i + 2}: {supplier!r} is not a supplier")
        material = _text(purchases, "MaterialPurchases", "material", i)
        bought = _number(purchases, "MaterialPurchases", "bought_kg", i)
        leftover = _number(purchases, "MaterialPurchases", "leftover_kg", i)
        if leftover > bought:
            raise ImportError_(
                f"MaterialPurchases row {i + 2}: {leftover} kg left over is more "
                f"than the {bought} kg bought")
        suppliers[supplier].purchases[material] = (bought, leftover)

    energy = _read_sheet(
        path, "EnergyUse",
        ["period", "supplier", "total_electricity_kwh",
         "production_electricity_kwh", "fuel_type", "fuel_quantity", "fuel_unit"])
    for i in energy.index:
        supplier = _text(energy, "EnergyUse", "supplier", i)
        if supplier not in suppliers:
            raise ImportError_(f"EnergyUse row {i + 2}: {supplier!r} is not a supplier")
        data = suppliers[supplier]
        data.total_electricity_kwh = _number(
            energy, "EnergyUse", "total_electricity_kwh", i)
        data.production_electricity_kwh = _number(
            energy, "EnergyUse", "production_electricity_kwh", i)
        if data.production_electricity_kwh > data.total_electricity_kwh:
            raise ImportError_(
                f"EnergyUse row {i + 2}: production electricity exceeds the total")
        data.fuel_type = _text(energy, "EnergyUse", "fuel_type", i)
        data.fuel_quantity = _number(energy, "EnergyUse", "fuel_quantity", i)
        data.fuel_unit = _text(energy, "EnergyUse", "fuel_unit", i)

    allocations = _read_sheet(
        path, "BuyerAllocations", ["supplier", "product", "buyer", "share_pct"])
    for i in allocations.index:
        supplier = _text(allocations, "BuyerAllocations", "supplier", i)
        if supplier not in suppliers:
            raise ImportError_(
                f"BuyerAllocations row {i + 2}: {supplier!r} is not a supplier")
        product = _text(allocations, "BuyerAllocations", "product", i)
        buyer = _text(allocations, "BuyerAllocations", "buyer", i)
        if buyer == supplier:
            raise ImportError_(
                f"BuyerAllocations row {i + 2}: {buyer} cannot buy its own product")
        if product not in suppliers[supplier].production:
            raise ImportError_(
                f"BuyerAllocations row {i + 2}: {supplier} did not produce "
                f"{product!r} this period")
        suppliers[supplier].buyer_shares.append(
            (product, buyer, _number(allocations, "BuyerAllocations", "share_pct", i))
        )

    # Over-allocation is refused, never scaled down -- same rule as
    # engine.validate_product_shares. Under 100% is allowed: the remainder
    # is unsold or went to customers the supplier chose not to name.
    for supplier, data in suppliers.items():
        totals: dict[str, float] = {}
        for product, _buyer, share in data.buyer_shares:
            totals[product] = totals.get(product, 0.0) + share
        for product, total in totals.items():
            if total > 100.0 + 1e-9:
                raise ImportError_(
                    f"BuyerAllocations: {supplier}/{product} allocates "
                    f"{total}% of its output, which is more than exists"
                )

    return Dataset(
        period=period,
        suppliers=suppliers,
        buyers=buyers,
        recipe_material=recipe_material,
        recipe_electricity=recipe_electricity,
        source_file=path.name,
        source_sha256=file_digest(path),
    )
