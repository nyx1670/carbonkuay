"""
Local JSON store -- the development stand-in for the cloud database.

WHAT THIS IS FOR
----------------
Streamlit's session_state dies on refresh, so nothing a supplier types
survives a page reload. This module gives the app somewhere to put data
until the real backing store lands, and it is deliberately boring: plain
JSON files on disk, readable and editable in any text editor.

WHY JSON AND NOT EXCEL
----------------------
Excel is the right format to IMPORT bulk machine data from and to EXPORT
reports to. It is the wrong format to use as a store: it needs openpyxl,
it cannot hold nested records without flattening them, and a crash
mid-write leaves a corrupt workbook. JSON is stdlib, nests naturally, and
a text editor is a perfectly good admin UI.

WHAT THIS IS NOT
----------------
Not a database. There is no transaction isolation: two Streamlit sessions
writing the same product at the same moment can lose one of the writes
(last writer wins). Writes are at least ATOMIC -- a crash can never leave
a half-written file -- but concurrency needs the real store.

NO SECRETS IN HERE
------------------
The data directory is gitignored. Nothing in this module should ever be
committed: it holds supplier production data, which is exactly the
commercially sensitive material the product exists to protect.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from carbon_math.process_energy import MachineSpec, Provenance
from carbon_math.product import ProductProfile

__all__ = [
    "SCHEMA_VERSION",
    "DEFAULT_DATA_DIR",
    "StorageError",
    "SchemaVersionError",
    "JsonStore",
    "Workspace",
    "ProductRecord",
    "MonthlyRecord",
    "product_profile_to_dict",
    "product_profile_from_dict",
    "machine_spec_to_dict",
    "machine_spec_from_dict",
    "utc_now_iso",
]

# Bump when the on-disk shape changes. A file from the future is refused
# rather than guessed at -- same rule as the rest of the codebase.
SCHEMA_VERSION = 1

DEFAULT_DATA_DIR = Path(__file__).parent / "data"


class StorageError(Exception):
    """Something went wrong reading or writing the store."""


class SchemaVersionError(StorageError):
    """The file on disk was written by a different version of the app."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# Serialization: carbon_math dataclasses <-> plain JSON dicts
# ---------------------------------------------------------------------------

def machine_spec_to_dict(m: MachineSpec) -> dict:
    return {
        "machine_id": m.machine_id,
        "cutting_minutes": m.cutting_minutes,
        "cutting_power_kw": m.cutting_power_kw,
        "idle_power_kw": m.idle_power_kw,
        "changeover_minutes": m.changeover_minutes,
        "model": m.model,
        "meter_point": m.meter_point,
        "cutting_time_provenance": m.cutting_time_provenance.value,
        "cutting_power_provenance": m.cutting_power_provenance.value,
        "idle_power_provenance": m.idle_power_provenance.value,
    }


def machine_spec_from_dict(d: dict) -> MachineSpec:
    """Rebuild a MachineSpec, defaulting provenance to ASSUMED.

    ASSUMED is the safe default on the way IN as well as on the way out: a
    record written before provenance existed must not silently read back as
    a measurement.
    """
    def prov(key: str) -> Provenance:
        raw = d.get(key, Provenance.ASSUMED.value)
        try:
            return Provenance(raw)
        except ValueError as exc:
            raise StorageError(
                f"unknown provenance {raw!r} for {key!r} on machine "
                f"{d.get('machine_id')!r}"
            ) from exc

    try:
        return MachineSpec(
            machine_id=d["machine_id"],
            cutting_minutes=float(d["cutting_minutes"]),
            cutting_power_kw=float(d["cutting_power_kw"]),
            idle_power_kw=float(d["idle_power_kw"]),
            changeover_minutes=float(d.get("changeover_minutes", 0.0)),
            model=d.get("model", "UNSPECIFIED"),
            meter_point=d.get("meter_point", "UNSPECIFIED"),
            cutting_time_provenance=prov("cutting_time_provenance"),
            cutting_power_provenance=prov("cutting_power_provenance"),
            idle_power_provenance=prov("idle_power_provenance"),
        )
    except KeyError as exc:
        raise StorageError(f"machine record is missing field {exc}") from exc


def product_profile_to_dict(p: ProductProfile) -> dict:
    return {
        "product_code": p.product_code,
        "good_part_criteria": p.good_part_criteria,
        "included": list(p.included),
        "excluded": list(p.excluded),
        "declared_unit": p.declared_unit,
        "reporting_period": p.reporting_period,
        "machines": [machine_spec_to_dict(m) for m in p.machines],
        "factor_source": p.factor_source,
        "factor_year": p.factor_year,
        "factor_version": p.factor_version,
        "declared_complete": p.declared_complete,
        "notes": list(p.notes),
    }


def product_profile_from_dict(d: dict) -> ProductProfile:
    """Rebuild a ProductProfile.

    ProductProfile's own __post_init__ validates the boundary, so a stored
    record with no declared boundary is refused on read rather than quietly
    producing an unlabelled result later.
    """
    try:
        return ProductProfile(
            product_code=d["product_code"],
            good_part_criteria=d["good_part_criteria"],
            included=tuple(d.get("included", ())),
            excluded=tuple(d.get("excluded", ())),
            declared_unit=d.get("declared_unit", "1 good part"),
            reporting_period=d.get("reporting_period", "UNSPECIFIED"),
            machines=tuple(machine_spec_from_dict(m) for m in d.get("machines", [])),
            factor_source=d.get("factor_source", "PLACEHOLDER (not TGO-sourced)"),
            factor_year=d.get("factor_year", "UNSPECIFIED"),
            factor_version=d.get("factor_version", "UNSPECIFIED"),
            declared_complete=bool(d.get("declared_complete", False)),
            notes=tuple(d.get("notes", ())),
        )
    except KeyError as exc:
        raise StorageError(f"product record is missing field {exc}") from exc


@dataclass
class ProductRecord:
    """One product as stored: boundary, recipe, and commercial details.

    THE RECIPE IS THE PART THAT RARELY CHANGES
    ------------------------------------------
    `recipe_materials` (kg per one unit) and `recipe_kwh_per_unit` are
    registered once and reused every month. `effective_from` exists so a
    recipe change does not silently rewrite history: a report for an earlier
    period must keep using the recipe that was in force then, or re-running
    an old month produces a different number and the audit hash stops
    meaning anything.

    `listed_on_carbon_link` is opt-in per product. Publishing a per-unit
    intensity tells competitors how efficient you are, so it is the
    supplier's choice, not a default.
    """

    profile: ProductProfile
    activity_lines: list[dict] = field(default_factory=list)
    buyers: list[dict] = field(default_factory=list)
    production_quantity: float = 0.0
    production_unit: str = "piece"
    location: str = "Japan"
    product_type: str = ""
    recipe_materials: dict[str, float] = field(default_factory=dict)
    recipe_kwh_per_unit: float = 0.0
    effective_from: str = ""
    price: float = 0.0
    review_status: str = "SELF_DECLARED"
    listed_on_carbon_link: bool = False
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return {
            "profile": product_profile_to_dict(self.profile),
            "activity_lines": self.activity_lines,
            "buyers": self.buyers,
            "production_quantity": self.production_quantity,
            "production_unit": self.production_unit,
            "location": self.location,
            "product_type": self.product_type,
            "recipe_materials": self.recipe_materials,
            "recipe_kwh_per_unit": self.recipe_kwh_per_unit,
            "effective_from": self.effective_from,
            "price": self.price,
            "review_status": self.review_status,
            "listed_on_carbon_link": self.listed_on_carbon_link,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "ProductRecord":
        return cls(
            profile=product_profile_from_dict(d["profile"]),
            activity_lines=list(d.get("activity_lines", [])),
            buyers=list(d.get("buyers", [])),
            production_quantity=float(d.get("production_quantity", 0.0)),
            production_unit=d.get("production_unit", "piece"),
            location=d.get("location", "Japan"),
            product_type=d.get("product_type", ""),
            recipe_materials={
                str(k): float(v)
                for k, v in (d.get("recipe_materials") or {}).items()
            },
            recipe_kwh_per_unit=float(d.get("recipe_kwh_per_unit", 0.0)),
            effective_from=d.get("effective_from", ""),
            price=float(d.get("price", 0.0)),
            review_status=d.get("review_status", "SELF_DECLARED"),
            listed_on_carbon_link=bool(d.get("listed_on_carbon_link", False)),
            created_at=d.get("created_at", ""),
            updated_at=d.get("updated_at", ""),
        )

    @property
    def has_recipe(self) -> bool:
        """A product with no recipe cannot reach the monthly report."""
        return bool(self.recipe_materials) and self.recipe_kwh_per_unit > 0


@dataclass
class MonthlyRecord:
    """One supplier's actuals for one period.

    Four blocks, matching what the engine needs: what was made, what
    material was bought and left over, what energy was used, and who bought
    the output. Sales alone are not enough -- without production and
    purchases there is nothing to allocate.
    """

    period: str
    country: str = "Japan"
    production: dict[str, float] = field(default_factory=dict)
    material_purchases: dict[str, list[float]] = field(default_factory=dict)
    total_electricity_kwh: float = 0.0
    production_electricity_kwh: float = 0.0
    # No production sub-meter: the kWh is worked out from the recipes each
    # time, so it is never stored.
    production_kwh_estimated: bool = False
    fuel_type: str = ""
    fuel_quantity: float = 0.0
    fuel_unit: str = ""
    sales: list[dict] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        return {
            "period": self.period,
            "country": self.country,
            "production": self.production,
            "material_purchases": self.material_purchases,
            "total_electricity_kwh": self.total_electricity_kwh,
            "production_electricity_kwh": self.production_electricity_kwh,
            "production_kwh_estimated": self.production_kwh_estimated,
            "fuel_type": self.fuel_type,
            "fuel_quantity": self.fuel_quantity,
            "fuel_unit": self.fuel_unit,
            "sales": self.sales,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "MonthlyRecord":
        return cls(
            period=d["period"],
            country=d.get("country", "Japan"),
            production={str(k): float(v) for k, v in (d.get("production") or {}).items()},
            material_purchases={
                str(k): [float(v[0]), float(v[1])]
                for k, v in (d.get("material_purchases") or {}).items()
            },
            total_electricity_kwh=float(d.get("total_electricity_kwh", 0.0)),
            production_electricity_kwh=float(d.get("production_electricity_kwh", 0.0)),
            production_kwh_estimated=bool(d.get("production_kwh_estimated", False)),
            fuel_type=d.get("fuel_type", ""),
            fuel_quantity=float(d.get("fuel_quantity", 0.0)),
            fuel_unit=d.get("fuel_unit", ""),
            sales=list(d.get("sales", [])),
            created_at=d.get("created_at", ""),
            updated_at=d.get("updated_at", ""),
        )



def _review_status_of(profile: dict, record: dict) -> str:
    """Review status for a listing.

    Stored on the record; falls back to SELF_DECLARED, which is the safe
    direction -- a missing status must never read as a verified one.
    """
    return record.get("review_status") or "SELF_DECLARED"

# ---------------------------------------------------------------------------
# The file itself
# ---------------------------------------------------------------------------

class JsonStore:
    """A single JSON file, read and written atomically.

    ATOMICITY: writes go to a temporary file in the same directory and are
    then renamed over the target. os.replace is atomic on POSIX and Windows,
    so a crash mid-write leaves the PREVIOUS good file intact -- never a
    truncated one. This matters more than it sounds: a corrupt store means
    a supplier loses a morning's data entry.
    """

    def __init__(self, path: Path | str, *, default: dict | None = None):
        self.path = Path(path)
        self._default = default if default is not None else {
            "schema_version": SCHEMA_VERSION
        }

    def exists(self) -> bool:
        return self.path.exists()

    def read(self) -> dict:
        if not self.path.exists():
            return json.loads(json.dumps(self._default))  # deep copy

        try:
            raw = self.path.read_text(encoding="utf-8")
        except OSError as exc:
            raise StorageError(f"cannot read {self.path}: {exc}") from exc

        if not raw.strip():
            return json.loads(json.dumps(self._default))

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StorageError(
                f"{self.path} is not valid JSON (line {exc.lineno}, "
                f"column {exc.colno}): {exc.msg}. A backup of the previous "
                "good file may exist alongside it with a .bak suffix."
            ) from exc

        if not isinstance(data, dict):
            raise StorageError(f"{self.path} must contain a JSON object")

        found = data.get("schema_version")
        if found is None:
            data["schema_version"] = SCHEMA_VERSION
        elif found > SCHEMA_VERSION:
            raise SchemaVersionError(
                f"{self.path} was written by a newer version of the app "
                f"(schema {found}, this build understands {SCHEMA_VERSION}). "
                "Update the app rather than editing the file."
            )
        return data

    def write(self, data: dict) -> None:
        if not isinstance(data, dict):
            raise StorageError("store contents must be a dict")
        payload = dict(data)
        payload["schema_version"] = SCHEMA_VERSION

        self.path.parent.mkdir(parents=True, exist_ok=True)

        # Keep one generation of backup. Cheap insurance while this is the
        # only copy of a supplier's data.
        if self.path.exists():
            try:
                shutil.copy2(self.path, self.path.with_suffix(self.path.suffix + ".bak"))
            except OSError:
                pass  # a missing backup must never block the write itself

        try:
            fd, tmp_name = tempfile.mkstemp(
                dir=str(self.path.parent), prefix=f".{self.path.name}.", suffix=".tmp"
            )
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as handle:
                    json.dump(payload, handle, indent=2, ensure_ascii=False, sort_keys=True)
                    handle.write("\n")
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp_name, self.path)
            except Exception:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
                raise
        except OSError as exc:
            raise StorageError(f"cannot write {self.path}: {exc}") from exc


# ---------------------------------------------------------------------------
# Products, per user
# ---------------------------------------------------------------------------

class Workspace:
    """Per-user product storage -- the multi-product layer.

    Shape on disk:

        {
          "schema_version": 1,
          "users": {
            "<username>": {
              "products": {
                "<product_code>": { ...ProductRecord... }
              }
            }
          }
        }

    Keyed by product_code so a user can keep as many products as they like,
    which is the whole point: a consultant charges per SKU, and one
    subscription covering every SKU is the value story.
    """

    def __init__(self, data_dir: Path | str = DEFAULT_DATA_DIR,
                 filename: str = "workspace.json"):
        self.store = JsonStore(
            Path(data_dir) / filename,
            default={"schema_version": SCHEMA_VERSION, "users": {}},
        )
        # Half-finished months live apart: saving one on every step must not
        # overwrite the only backup of the real data.
        self.drafts = JsonStore(
            Path(data_dir) / "drafts.json",
            default={"schema_version": SCHEMA_VERSION, "users": {}},
        )
        # Where the blocks sit on the node canvas, and what is wired.
        self.graphs = JsonStore(
            Path(data_dir) / "graphs.json",
            default={"schema_version": SCHEMA_VERSION, "users": {}},
        )
        # Changed emission factors, and the life-cycle entries per month.
        # Apart from the monthly record, so no screen that rewrites a month
        # can drop them.
        self.overrides = JsonStore(
            Path(data_dir) / "factors.json",
            default={"schema_version": SCHEMA_VERSION, "users": {}},
        )
        self.lifecycle = JsonStore(
            Path(data_dir) / "lifecycle.json",
            default={"schema_version": SCHEMA_VERSION, "users": {}},
        )
        self.data_dir = Path(data_dir)

    # -- internals ---------------------------------------------------------

    def _read(self) -> dict:
        data = self.store.read()
        data.setdefault("users", {})
        return data

    @staticmethod
    def _user_block(data: dict, username: str) -> dict:
        block = data["users"].setdefault(username, {})
        block.setdefault("products", {})
        return block

    # -- product CRUD ------------------------------------------------------

    def list_products(self, username: str) -> list[str]:
        """Product codes for this user, sorted."""
        data = self._read()
        block = data["users"].get(username, {})
        return sorted(block.get("products", {}).keys())

    def product_summaries(self, username: str) -> list[dict]:
        """Lightweight rows for a product-picker table.

        Avoids rebuilding every ProductProfile just to render a list -- a
        stored record with a broken boundary would otherwise make the whole
        page unopenable instead of just that one product.
        """
        data = self._read()
        products = data["users"].get(username, {}).get("products", {})
        rows = []
        for code, record in sorted(products.items()):
            profile = record.get("profile", {})
            rows.append(
                {
                    "product_code": code,
                    "declared_unit": profile.get("declared_unit", ""),
                    "reporting_period": profile.get("reporting_period", ""),
                    "machines": len(profile.get("machines", [])),
                    "activity_lines": len(record.get("activity_lines", [])),
                    "buyers": len(record.get("buyers", [])),
                    "complete_boundary": bool(profile.get("declared_complete", False)),
                    "updated_at": record.get("updated_at", ""),
                }
            )
        return rows

    def get_product(self, username: str, product_code: str) -> ProductRecord:
        data = self._read()
        products = data["users"].get(username, {}).get("products", {})
        if product_code not in products:
            raise StorageError(
                f"no product {product_code!r} for user {username!r}"
            )
        return ProductRecord.from_dict(products[product_code])

    def save_product(self, username: str, record: ProductRecord) -> ProductRecord:
        """Create or overwrite a product. Keyed on record.profile.product_code."""
        code = record.profile.product_code
        data = self._read()
        block = self._user_block(data, username)

        now = utc_now_iso()
        existing = block["products"].get(code)
        record.created_at = (existing or {}).get("created_at") or record.created_at or now
        record.updated_at = now

        block["products"][code] = record.to_dict()
        self.store.write(data)
        return record

    def delete_product(self, username: str, product_code: str) -> None:
        data = self._read()
        products = data["users"].get(username, {}).get("products", {})
        if product_code not in products:
            raise StorageError(f"no product {product_code!r} for user {username!r}")
        del products[product_code]
        self.store.write(data)

    def duplicate_product(self, username: str, product_code: str,
                          new_code: str) -> ProductRecord:
        """Copy a product under a new code.

        The common real case: twenty part numbers made on the same line with
        the same boundary. Copying beats retyping, and retyping is where
        transcription errors come from.
        """
        if not str(new_code).strip():
            raise StorageError("new product code must not be empty")
        if new_code in self.list_products(username):
            raise StorageError(f"product {new_code!r} already exists")

        source = self.get_product(username, product_code)
        clone = ProductRecord.from_dict(source.to_dict())
        profile = source.profile
        clone.profile = ProductProfile(
            product_code=new_code,
            good_part_criteria=profile.good_part_criteria,
            included=profile.included,
            excluded=profile.excluded,
            declared_unit=profile.declared_unit,
            reporting_period=profile.reporting_period,
            machines=profile.machines,
            factor_source=profile.factor_source,
            factor_year=profile.factor_year,
            factor_version=profile.factor_version,
            declared_complete=profile.declared_complete,
            notes=profile.notes,
        )
        clone.created_at = ""
        return self.save_product(username, clone)


    # -- monthly data ------------------------------------------------------

    def list_periods(self, username: str) -> list[str]:
        """Reporting periods this user has data for, newest last."""
        data = self._read()
        block = data["users"].get(username, {})
        return sorted(block.get("monthly", {}).keys())

    def get_monthly(self, username: str, period: str) -> MonthlyRecord:
        data = self._read()
        months = data["users"].get(username, {}).get("monthly", {})
        if period not in months:
            raise StorageError(
                f"no data for {period!r} under user {username!r}; "
                f"have {sorted(months)}"
            )
        return MonthlyRecord.from_dict(months[period])

    def save_monthly(self, username: str, record: MonthlyRecord) -> MonthlyRecord:
        """Create or replace one period. Other periods are untouched.

        Uploads ACCUMULATE: re-uploading October does not disturb September.
        """
        if not str(record.period).strip():
            raise StorageError("monthly record needs a period")

        data = self._read()
        block = self._user_block(data, username)
        months = block.setdefault("monthly", {})

        now = utc_now_iso()
        existing = months.get(record.period)
        record.created_at = (existing or {}).get("created_at") or record.created_at or now
        record.updated_at = now

        months[record.period] = record.to_dict()
        self.store.write(data)
        return record

    def delete_monthly(self, username: str, period: str) -> None:
        if period not in self._read()["users"].get(username, {}).get("monthly", {}):
            raise StorageError(f"no data for {period!r} under user {username!r}")
        self.delete_month(username, period)

    def delete_month(self, username: str, period: str) -> list[str]:
        """Remove everything kept for a month, saved or not. Products stay.

        Returns the products that lost their "evidence attached" claim.
        """
        import evidence_store

        # Files first: if one is locked, nothing else has been removed yet.
        evidence_store.delete_month(self, username, period)
        data = self._read()
        months = data["users"].get(username, {}).get("monthly", {})
        latest = bool(months) and period == max(months)
        if months.pop(period, None) is not None:
            self.store.write(data)
        # A month entered again must not inherit any of these.
        self.delete_draft(username, period)
        graphs = self.graphs.read()
        if graphs.get("users", {}).get(username, {}).pop(period, None) is not None:
            self.graphs.write(graphs)
        self.save_lifecycle(username, period, {})

        # Buyers are told evidence backs the latest saved month.
        reset: list[str] = []
        if latest and not (months and evidence_store.listing(
                self, username, max(months))):
            for code in self.list_products(username):
                record = self.get_product(username, code)
                if record.review_status == "EVIDENCE_ATTACHED":
                    record.review_status = "SELF_DECLARED"
                    self.save_product(username, record)
                    reset.append(code)
        return reset

    # -- unfinished months ------------------------------------------------

    def list_drafts(self, username: str) -> list[str]:
        data = self.drafts.read()
        return sorted(data.get("users", {}).get(username, {}).keys())

    def get_draft(self, username: str, period: str) -> dict | None:
        data = self.drafts.read()
        return data.get("users", {}).get(username, {}).get(period)

    def save_draft(self, username: str, period: str, draft: dict) -> None:
        data = self.drafts.read()
        data.setdefault("users", {}).setdefault(username, {})[period] = draft
        self.drafts.write(data)

    def delete_draft(self, username: str, period: str) -> None:
        data = self.drafts.read()
        if data.get("users", {}).get(username, {}).pop(period, None) is not None:
            self.drafts.write(data)

    # -- canvas layouts ---------------------------------------------------

    def get_graph(self, username: str, period: str) -> dict | None:
        data = self.graphs.read()
        return data.get("users", {}).get(username, {}).get(period)

    def save_graph(self, username: str, period: str, graph: dict) -> None:
        data = self.graphs.read()
        data.setdefault("users", {}).setdefault(username, {})[period] = graph
        self.graphs.write(data)

    def list_graphs(self, username: str) -> list[str]:
        data = self.graphs.read()
        return sorted(data.get("users", {}).get(username, {}).keys())

    # -- changed emission factors -----------------------------------------

    def get_overrides(self, username: str) -> dict:
        data = self.overrides.read()
        return data.get("users", {}).get(username, {})

    def add_override(self, username: str, factor_id: str, entry: dict) -> None:
        data = self.overrides.read()
        data.setdefault("users", {}).setdefault(username, {}).setdefault(
            factor_id, []).append(entry)
        self.overrides.write(data)

    # -- life-cycle entries -----------------------------------------------

    def get_lifecycle(self, username: str, period: str) -> dict:
        data = self.lifecycle.read()
        return data.get("users", {}).get(username, {}).get(period, {})

    def save_lifecycle(self, username: str, period: str, entries: dict) -> None:
        data = self.lifecycle.read()
        months = data.setdefault("users", {}).setdefault(username, {})
        if entries:
            months[period] = entries
        else:
            months.pop(period, None)
        self.lifecycle.write(data)

    # -- recipes, pinned to a period --------------------------------------

    def recipe_for(self, username: str, product_code: str,
                   period: str | None = None) -> ProductRecord:
        """The recipe in force for a period.

        Today one recipe per product, with effective_from recorded. When a
        product gains a second recipe version, this is the one place that
        has to learn to pick by date -- callers already ask the right
        question.
        """
        record = self.get_product(username, product_code)
        if (
            period
            and record.effective_from
            and record.effective_from > period
        ):
            raise StorageError(
                f"{product_code}: the stored recipe takes effect from "
                f"{record.effective_from}, which is after {period}. Reporting "
                "an earlier period with a later recipe would rewrite history."
            )
        return record

    # -- marketplace: the one place that reads ACROSS users ----------------

    def marketplace_listings(self) -> list[dict]:
        """Every product opted in to Carbon Link, across all suppliers.

        Returns listing metadata only -- never production volumes, buyer
        names or site totals. Those stay in the owner's private report.
        """
        data = self._read()
        rows = []
        for username, block in data.get("users", {}).items():
            for code, raw in block.get("products", {}).items():
                if not raw.get("listed_on_carbon_link"):
                    continue
                profile = raw.get("profile", {})
                rows.append({
                    "owner": username,
                    "product_code": code,
                    "product_type": raw.get("product_type", code),
                    "unit": raw.get("production_unit", "piece"),
                    "price": float(raw.get("price", 0.0)),
                    "location": raw.get("location", ""),
                    "review_status": _review_status_of(profile, raw),
                })
        return rows

    # -- bulk -------------------------------------------------------------

    def export_products(self, username: str) -> dict:
        """Everything for one user, as a plain dict ready for json.dump."""
        data = self._read()
        return {
            "schema_version": SCHEMA_VERSION,
            "exported_at": utc_now_iso(),
            "username": username,
            "products": data["users"].get(username, {}).get("products", {}),
        }

    def import_products(self, username: str, payload: dict,
                        *, overwrite: bool = False) -> list[str]:
        """Load an export back in. Returns the codes actually written.

        Refuses to clobber by default: an import that silently replaced a
        product the supplier had been editing would be unrecoverable, since
        there is no history here.
        """
        incoming = payload.get("products")
        if not isinstance(incoming, dict):
            raise StorageError("import payload has no 'products' object")

        found = payload.get("schema_version", SCHEMA_VERSION)
        if found > SCHEMA_VERSION:
            raise SchemaVersionError(
                f"export was written by a newer app (schema {found})"
            )

        data = self._read()
        block = self._user_block(data, username)
        written: list[str] = []
        skipped: list[str] = []

        for code, record in incoming.items():
            if code in block["products"] and not overwrite:
                skipped.append(code)
                continue
            ProductRecord.from_dict(record)  # validate before accepting
            block["products"][code] = record
            written.append(code)

        if written:
            self.store.write(data)
        if skipped and not written:
            raise StorageError(
                f"nothing imported; these already exist: {sorted(skipped)}. "
                "Pass overwrite=True to replace them."
            )
        return sorted(written)
