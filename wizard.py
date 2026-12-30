"""
Logic behind the guided monthly entry. No Streamlit here, so it can be tested.

A DRAFT is a plain JSON-able dict of the worker's answers so far. A key that
is absent means "not answered", which is different from zero:

    period, country, fuel_type, fuel_quantity, total_kwh, production_kwh,
    no_submeter, production{code}, bought{material}, left{material},
    sales[{product, buyer, units_sold}], demo[step ids], step

`demo` lists the answers that were invented by a demo connector. A draft with
any of them can be previewed but never saved.

Steps are identified by name ("made:Nuts", "bought:Steel"), never by
position, because the list changes with the answers.
"""

from __future__ import annotations

import datetime as dt
import io
import math
import re

import pandas as pd

import carbon_math as cm
from carbon_math.reconcile import DEFAULT_MAX_YIELD_GAP_PCT
from carbon_math.product import (
    ELECTRICITY_ONLY_INCLUSIONS,
    GUIDE_DEFAULT_EXCLUSIONS,
    ProductProfile,
)
from data_import import ImportError_
from monthly import build_monthly_report
from storage import MonthlyRecord, ProductRecord, StorageError
from workspace_dataset import build_dataset

FUEL_UNITS = {"Diesel": "L", "LPG": "kg", "Natural gas": "m3"}
NO_FUEL = "None"
UNUSUAL_CHANGE = 0.30
STAGES = ("Data", "Factors", "Calculate", "Results", "Share")
TEMPLATE_COLUMNS = ["section", "item", "buyer", "value", "unit"]


# ---------------------------------------------------------------------------
# Months and products
# ---------------------------------------------------------------------------

def countries(factors) -> list[str]:
    """Only countries that have a grid factor can be calculated."""
    return sorted(factors.country_electricity)


def valid_period(period: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", period or ""))


def next_period(saved: list[str], today: dt.date | None = None) -> str:
    """The month after the last saved one, else last calendar month."""
    valid = [p for p in saved if valid_period(p)]
    if valid:
        year, month = map(int, max(valid).split("-"))
        month += 1
    else:
        today = today or dt.date.today()
        year, month = today.year, today.month - 1
    if month > 12:
        year, month = year + 1, 1
    if month < 1:
        year, month = year - 1, 12
    return f"{year:04d}-{month:02d}"


def previous_record(workspace, user: str, period: str) -> MonthlyRecord | None:
    earlier = [p for p in workspace.list_periods(user) if p < period]
    return workspace.get_monthly(user, max(earlier)) if earlier else None


def usable_products(workspace, user: str, period: str) -> dict[str, ProductRecord]:
    """Products that have a recipe already in force in `period`."""
    out = {}
    for code in workspace.list_products(user):
        record = workspace.get_product(user, code)
        if record.has_recipe and not (
            record.effective_from and record.effective_from > period
        ):
            out[code] = record
    return out


def new_product(product_type: str, unit: str, materials: dict[str, float],
                kwh_per_unit: float, location: str,
                effective_from: str) -> ProductRecord:
    """Same shape My listings edits. Not listed on Carbon Link."""
    return ProductRecord(
        profile=ProductProfile(
            product_code=product_type,
            good_part_criteria="Passes final dimensional and surface inspection",
            included=ELECTRICITY_ONLY_INCLUSIONS,
            excluded=GUIDE_DEFAULT_EXCLUSIONS,
            declared_unit=f"1 {unit}",
            reporting_period=effective_from,
        ),
        production_unit=unit,
        location=location,
        product_type=product_type,
        recipe_materials=dict(materials),
        recipe_kwh_per_unit=kwh_per_unit,
        effective_from=effective_from,
        listed_on_carbon_link=False,
    )


# ---------------------------------------------------------------------------
# Drafts and steps
# ---------------------------------------------------------------------------

def new_draft(period: str, previous: MonthlyRecord | None, default_country: str) -> dict:
    """Carries over only what rarely changes. Quantities start unanswered."""
    draft = {"period": period, "country": default_country,
             "production": {}, "bought": {}, "left": {}, "sales": [],
             "demo": []}
    if previous:
        draft["country"] = previous.country
        if previous.fuel_type:
            draft["fuel_type"] = previous.fuel_type
    return draft


def default_country(products: dict, allowed: list[str]) -> str:
    """Where the registered products are made, for a first month."""
    for code in sorted(products):
        if products[code].location in allowed:
            return products[code].location
    return allowed[0]


def unanswered(draft: dict, products: dict) -> list[tuple[str, str]]:
    """Questions with no answer. A blank is not a zero.

    Buyers are optional, and "no production meter" is an answer.
    """
    out = []
    for step in steps(draft, products):
        kind = step.partition(":")[0]
        if kind in ("made", "bought", "left", "kwh_total"):
            missing = answer(draft, step) is None
        elif kind == "kwh_production":
            missing = not draft.get("no_submeter") and "production_kwh" not in draft
        elif kind == "fuel":
            fuel = draft.get("fuel_type")
            missing = not fuel or (fuel != NO_FUEL and draft.get("fuel_quantity") is None)
        else:
            continue
        if missing:
            out.append((step, "This question has no answer yet (0 is a valid answer)."))
    return out


def draft_from_record(record: MonthlyRecord, products: dict | None = None) -> dict:
    """For changing a month that is already saved."""
    draft = {
        "period": record.period, "country": record.country,
        # A saved month omits products with nothing made: those are zeros.
        "production": {**{c: 0.0 for c in (products or {})}, **record.production},
        "bought": {m: v[0] for m, v in record.material_purchases.items()},
        "left": {m: v[1] for m, v in record.material_purchases.items()},
        "total_kwh": record.total_electricity_kwh,
        "fuel_type": record.fuel_type if record.fuel_quantity else NO_FUEL,
        "fuel_quantity": record.fuel_quantity,
        "sales": [], "demo": [],
    }
    if record.production_kwh_estimated:
        draft["no_submeter"] = True
    else:
        draft["production_kwh"] = record.production_electricity_kwh
    for row in record.sales or []:
        units = row.get("units_sold")
        if units is None and row.get("share_pct") is not None:
            units = record.production.get(row.get("product"), 0.0) * row["share_pct"] / 100.0
        draft["sales"].append({"product": row.get("product"),
                               "buyer": row.get("buyer"),
                               "units_sold": float(units or 0)})
    return draft


def made(draft: dict, products: dict) -> dict[str, float]:
    return {c: float(draft["production"][c]) for c in sorted(products)
            if draft["production"].get(c, 0) > 0}


def needed_kg(draft: dict, products: dict) -> dict[str, float]:
    """Material the recipes require for what was made."""
    out: dict[str, float] = {}
    units = made(draft, products)
    materials = sorted({m for c in units for m in products[c].recipe_materials})
    for material in materials:
        out[material] = sum(
            products[c].recipe_materials[material] * n
            for c, n in units.items() if material in products[c].recipe_materials
        )
    return out


def recipe_kwh(draft: dict, products: dict) -> float:
    return sum(products[c].recipe_kwh_per_unit * n
               for c, n in made(draft, products).items())


def steps(draft: dict, products: dict) -> list[str]:
    out = ["country"] + [f"made:{c}" for c in sorted(products)]
    for material in needed_kg(draft, products):
        out += [f"bought:{material}", f"left:{material}"]
    out += ["kwh_total", "kwh_production", "fuel"]
    out += [f"buyers:{c}" for c in made(draft, products)]
    return out + ["factors", "review", "results", "share"]


def stage_of(step: str) -> str:
    return {"factors": "Factors", "review": "Calculate",
            "results": "Results", "share": "Share"}.get(step, "Data")


def previous_value(step: str, previous: MonthlyRecord | None) -> float | None:
    """Last month's number for a question, or None if there is none."""
    if previous is None:
        return None
    kind, _, name = step.partition(":")
    if kind == "made":
        return previous.production.get(name)
    if kind in ("bought", "left"):
        pair = previous.material_purchases.get(name)
        return None if pair is None else pair[0 if kind == "bought" else 1]
    if kind == "kwh_total":
        return previous.total_electricity_kwh
    if kind == "kwh_production":
        return None if previous.production_kwh_estimated else previous.production_electricity_kwh
    if kind == "fuel":
        return previous.fuel_quantity
    return None


def is_unusual(value: float, last: float | None) -> bool:
    return bool(last) and abs(value - last) / last > UNUSUAL_CHANGE


def set_answer(draft: dict, step: str, value) -> None:
    """Record a worker's answer. Answering replaces any demo value."""
    kind, _, name = step.partition(":")
    if kind == "made":
        draft["production"][name] = float(value)
    elif kind in ("bought", "left"):
        draft[kind][name] = float(value)
    elif kind == "kwh_total":
        draft["total_kwh"] = float(value)
    elif kind == "kwh_production":
        if value is None:                       # "We don't have one"
            draft["no_submeter"] = True
            draft.pop("production_kwh", None)
        else:
            draft["no_submeter"] = False
            draft["production_kwh"] = float(value)
    elif kind == "country":
        draft["country"] = value
    else:
        raise ValueError(f"not an answer step: {step}")
    if step in draft["demo"]:
        draft["demo"].remove(step)


def answer(draft: dict, step: str):
    kind, _, name = step.partition(":")
    if kind == "made":
        return draft["production"].get(name)
    if kind in ("bought", "left"):
        return draft[kind].get(name)
    if kind == "kwh_total":
        return draft.get("total_kwh")
    if kind == "kwh_production":
        return draft.get("production_kwh")
    if kind == "fuel":
        return draft.get("fuel_quantity")
    return draft.get(kind)


def has_demo(draft: dict, products: dict) -> bool:
    return any(s in draft["demo"] for s in steps(draft, products))


# ---------------------------------------------------------------------------
# Record, checks and preview
# ---------------------------------------------------------------------------

def to_record(draft: dict, products: dict) -> MonthlyRecord:
    units = made(draft, products)
    purchases = {}
    for material in needed_kg(draft, products):
        bought = float(draft["bought"].get(material) or 0)
        if bought > 0:
            purchases[material] = [bought, float(draft["left"].get(material) or 0)]
    fuel_type = draft.get("fuel_type") or ""
    fuel_quantity = float(draft.get("fuel_quantity") or 0)
    if fuel_type == NO_FUEL or fuel_type not in FUEL_UNITS:
        fuel_type, fuel_quantity = "", 0.0
    estimated = bool(draft.get("no_submeter"))
    return MonthlyRecord(
        period=draft["period"], country=draft["country"], production=units,
        material_purchases=purchases,
        total_electricity_kwh=float(draft.get("total_kwh") or 0),
        production_electricity_kwh=0.0 if estimated else float(draft.get("production_kwh") or 0),
        production_kwh_estimated=estimated,
        fuel_type=fuel_type, fuel_quantity=fuel_quantity,
        fuel_unit=FUEL_UNITS.get(fuel_type, ""),
        sales=[dict(r) for r in draft["sales"]
               if r.get("buyer") and r.get("units_sold", 0) > 0
               and r.get("product") in units],
    )


def check_record(record: MonthlyRecord, products: dict) -> list[tuple[str, str]]:
    """Everything that would stop the report, as (question, plain message)."""
    problems: list[tuple[str, str]] = []
    units = {c: n for c, n in record.production.items() if n > 0 and c in products}
    if not units:
        first = sorted(products)[0] if products else ""
        return [(f"made:{first}", "Enter how many you made of at least one product.")]

    limit = 1 + DEFAULT_MAX_YIELD_GAP_PCT / 100.0
    materials = sorted({m for c in units for m in products[c].recipe_materials})
    for material in materials:
        need = sum(products[c].recipe_materials[material] * n
                   for c, n in units.items() if material in products[c].recipe_materials)
        bought, left = record.material_purchases.get(material, [0.0, 0.0])
        step = f"bought:{material}"
        if bought <= 0:
            problems.append((step, f"Enter how much {material} was bought. "
                             f"You need about {need:,.0f} kg for what you made."))
        elif left > bought:
            problems.append((f"left:{material}", f"{material}: you cannot have more "
                             f"left over ({left:,.0f} kg) than you bought ({bought:,.0f} kg)."))
        elif bought - left < need:
            problems.append((step, f"{material}: {bought - left:,.0f} kg used, but "
                             f"the products need at least {need:,.0f} kg. Check the "
                             "amounts and the number made. If you used stock bought "
                             "in an earlier month, this system cannot record that yet."))
        elif bought - left > need * limit:
            problems.append((step, f"{material}: {bought - left:,.0f} kg used is far "
                             f"more than the {need:,.0f} kg the products need. Check "
                             "for a unit mistake or a product you have not entered."))

    total = record.total_electricity_kwh
    expected = sum(products[c].recipe_kwh_per_unit * n for c, n in units.items())
    if total <= 0:
        problems.append(("kwh_total", "Enter the electricity total from the bill."))
    elif record.production_kwh_estimated:
        if expected > total:
            problems.append(("kwh_total", f"The products should use about {expected:,.0f} "
                             f"kWh, which is more than the bill total of {total:,.0f} kWh. "
                             "Check the total, the numbers made, or the kWh per unit "
                             "under My listings on Carbon Link."))
    else:
        metered = record.production_electricity_kwh
        if metered <= 0:
            problems.append(("kwh_production", "Enter the production meter reading, "
                             "or choose \"We don't have a production meter\"."))
        elif metered > total:
            problems.append(("kwh_production", "The production meter cannot read more "
                             "than the whole-site total."))
        elif metered < expected:
            problems.append(("kwh_production", f"The production meter shows {metered:,.0f} "
                             f"kWh, but the products need at least {expected:,.0f} kWh."))
        elif metered > expected * limit:
            problems.append(("kwh_production", f"The production meter shows {metered:,.0f} "
                             f"kWh, far more than the {expected:,.0f} kWh expected. "
                             "Check the reading."))

    sold: dict[str, float] = {}
    for row in record.sales:
        sold[row["product"]] = sold.get(row["product"], 0.0) + row["units_sold"]
    for code, count in sold.items():
        if code not in units:
            problems.append((f"made:{code}", f"{code} is sold but none was made."))
        elif count > units[code] + 1e-9:
            problems.append((f"buyers:{code}", f"{code}: {count:,.0f} sold but only "
                             f"{units[code]:,.0f} made."))
    return problems


def preview(workspace, user: str, record: MonthlyRecord, factors,
            company: str, products: dict):
    """Run the real report pipeline on an unsaved record.

    Returns (report, []) or (None, [(question, message), ...]).
    """
    problems = check_record(record, products)
    if problems:
        return None, problems
    try:
        dataset = build_dataset(workspace, user, record.period,
                                supplier_name=company, month=record)
        return build_monthly_report(dataset, factors, company), []
    except (cm.ValidationError, ImportError_, StorageError) as exc:
        return None, [("review", f"The report cannot be calculated: {exc}")]


# ---------------------------------------------------------------------------
# File upload
# ---------------------------------------------------------------------------

def template_rows(draft: dict, products: dict) -> pd.DataFrame:
    rows = [["month", "period", "", draft["period"], "YYYY-MM"],
            ["month", "country", "", draft["country"], ""]]
    for code, record in sorted(products.items()):
        rows.append(["made", code, "", "", record.production_unit])
    materials = sorted({m for r in products.values() for m in r.recipe_materials})
    for material in materials:
        rows.append(["bought", material, "", "", "kg"])
        rows.append(["left_over", material, "", "", "kg"])
    rows += [["energy", "total", "", "", "kWh"],
             ["energy", "production_meter", "", "", "kWh or 'none'"],
             ["fuel", "type", "", NO_FUEL, " / ".join(FUEL_UNITS)],
             ["fuel", "quantity", "", "", "L, kg or m3"]]
    for code, record in sorted(products.items()):
        rows.append(["sold", code, "", "", record.production_unit])
    return pd.DataFrame(rows, columns=TEMPLATE_COLUMNS)


RECIPE_SHEET = "Recipes"
RECIPE_COLUMNS = ["Product", "Material", "kg per piece", "kWh per piece"]
# The template writes a choice in two unit cells; leaving them is fine.
UNIT_PLACEHOLDERS = {"kwh or 'none'", "l, kg or m3"}
GROUPED = re.compile(r"-?\d{1,3}(,\d{3})+(\.\d*)?")


def template_xlsx(draft: dict, products: dict) -> bytes:
    buffer = io.BytesIO()
    recipes = [[code, material, kg, record.recipe_kwh_per_unit]
               for code, record in sorted(products.items())
               for material, kg in record.recipe_materials.items()]
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        template_rows(draft, products).to_excel(writer, index=False)
        pd.DataFrame(recipes, columns=RECIPE_COLUMNS).to_excel(
            writer, index=False, sheet_name=RECIPE_SHEET)
    return buffer.getvalue()


def _frame(data: bytes, filename: str) -> pd.DataFrame:
    # keep_default_na=False: pandas would otherwise read the word "None"
    # (our "no fuel" answer) as an empty cell.
    if filename.lower().endswith(".csv"):
        return pd.read_csv(io.BytesIO(data), dtype=str, encoding="utf-8-sig",
                           keep_default_na=False)
    return pd.read_excel(io.BytesIO(data), dtype=str, keep_default_na=False)


def _number_from(text: str) -> float:
    """"10,500" is ten thousand five hundred; "10,5" is refused, not 105."""
    if "," in text and not GROUPED.fullmatch(text):
        raise ValueError(text)
    return float(text.replace(",", ""))


def file_cell(data: bytes, filename: str, item: str) -> str:
    """The file's month or country, or "" if it cannot be told."""
    try:
        for row in _frame(data, filename).fillna("").to_dict("records"):
            if str(row.get("section")).strip() == "month" \
                    and str(row.get("item")).strip() == item:
                return str(row.get("value")).strip()
    except Exception:  # parse_upload reports an unreadable file
        pass
    return ""


def read_recipes(data: bytes, filename: str):
    """({code: (kg per material, kWh)}, errors) from the optional Recipes sheet."""
    if filename.lower().endswith(".csv"):
        return {}, []
    try:
        book = pd.ExcelFile(io.BytesIO(data))
        if RECIPE_SHEET not in book.sheet_names:
            return {}, []
        rows = book.parse(RECIPE_SHEET, header=None, dtype=str,
                          keep_default_na=False).fillna("").values.tolist()
    except Exception:
        return {}, []
    rows = [[str(v).strip() for v in row[:4]] for row in rows]
    start = next((i for i, row in enumerate(rows)
                  if [v.lower() for v in row[:2]] == ["product", "material"]), None)
    if start is None:
        return {}, ["Recipes sheet: the header row (Product, Material, "
                    "kg per piece, kWh per piece) is missing."]
    out: dict = {}
    errors: list[str] = []
    for number, row in enumerate(rows[start + 1:], start=start + 2):
        if not any(row):
            continue
        code, material, kg_text, kwh_text = (row + [""] * 4)[:4]
        where = f"Recipes row {number} ({code} {material})"
        try:
            kg, kwh = _number_from(kg_text), _number_from(kwh_text)
        except ValueError:
            errors.append(f"{where}: give kg and kWh per piece as numbers.")
            continue
        if not code or not material or not (0 < kg < float("inf")) \
                or not (0 < kwh < float("inf")):
            errors.append(f"{where}: product, material, kg and kWh are all needed, "
                          "above zero.")
            continue
        materials, first_kwh = out.setdefault(code, ({}, kwh))
        if material in materials or not math.isclose(kwh, first_kwh):
            errors.append(f"{where}: {code} is listed twice for one material, or "
                          "with two different kWh figures.")
            continue
        materials[material] = kg
    return out, errors


def read_file(data: bytes, filename: str, workspace, user: str, vocab,
              period: str, country: str, allowed: list[str], extra=None):
    """Read an upload, including products it describes that are not set up.

    Returns (draft, {code: new ProductRecord}, errors). Nothing is saved.
    A registered recipe is never changed by a file.
    """
    month = file_cell(data, filename, "period")[:7]
    month = month if valid_period(month) else period
    usable = {**usable_products(workspace, user, month), **(extra or {})}
    registered = workspace.list_products(user)
    recipes, errors = read_recipes(data, filename)
    try:
        rows = _frame(data, filename).fillna("").to_dict("records")
    except Exception:
        rows = []
    named = {str(r.get("item")).strip() for r in rows
             if str(r.get("section")).strip() in ("made", "sold")
             and str(r.get("value")).strip()}
    new: dict[str, ProductRecord] = {}
    place = file_cell(data, filename, "country")
    explained: set = set()      # codes that already have their own message
    for code in sorted(named - set(usable)):
        if code not in registered:
            continue
        record = workspace.get_product(user, code)
        explained.add(code)
        if not record.has_recipe:
            errors.append(f"{code} has no recipe yet. Add it under My listings, "
                          "Advanced.")
        else:           # a start month cannot be edited, only re-entered
            errors.append(
                f"{code} is set up from {record.effective_from}, after {month}. To "
                f"use it for {month}, delete it under My listings, Advanced, and "
                "add it again from that month.")
    for code in sorted((named & set(recipes)) - explained):
        materials, kwh = recipes[code]
        if code in registered:
            record = workspace.get_product(user, code)
            if set(materials) != set(record.recipe_materials) \
                    or not math.isclose(kwh, record.recipe_kwh_per_unit) \
                    or any(not math.isclose(v, record.recipe_materials[m])
                           for m, v in materials.items()):
                errors.append(f"{code}: the file's recipe differs from the one you "
                              "set up. Change it under My listings, or take its "
                              "rows off the Recipes sheet.")
            continue
        unknown = sorted(set(materials) - set(vocab.materials))
        explained.add(code)
        if code not in vocab.product_types:
            errors.append(f"Recipes: {code!r} is not a product this system knows.")
        elif unknown:
            errors.append(f"Recipes ({code}): unknown material {', '.join(unknown)}.")
        elif place not in allowed:
            errors.append("Write the country in the month, country row "
                          f"({' or '.join(allowed)}) to set up {code}.")
        else:
            new[code] = new_product(code, vocab.unit_for(code), materials, kwh,
                                    place, month)
    draft, found = parse_upload(
        data, filename, {"period": month, "country": country},
        {**usable, **new}, allowed, explained)
    errors = list(dict.fromkeys(errors + found))
    if errors:
        return None, {}, errors
    return draft, new, []


def parse_upload(data: bytes, filename: str, draft: dict,
                 products: dict, allowed_countries: list[str],
                 explained: set = frozenset()):
    """Read a filled template. Returns (new draft, []) or (None, errors)."""
    try:
        frame = _frame(data, filename)
    except Exception as exc:  # any unreadable file is the same message
        return None, [f"The file could not be read ({type(exc).__name__})."]
    missing = [c for c in TEMPLATE_COLUMNS if c not in frame.columns]
    if missing:
        return None, [f"Missing column(s): {', '.join(missing)}. Use the template."]

    out = new_draft(draft["period"], None, draft["country"])
    materials = {m for r in products.values() for m in r.recipe_materials}
    errors: list[str] = []
    strangers: list[str] = []      # products the file names but nobody set up
    orphans: list[str] = []        # material lines no known recipe uses
    seen: set = set()
    fuel_unit = ("", "")

    for number, row in enumerate(frame.fillna("").to_dict("records"), start=2):
        section, item, buyer, value, unit = (
            str(row[c]).strip() for c in TEMPLATE_COLUMNS)
        if not value:
            continue
        unit = unit.replace("³", "3")       # m³ is how a bill writes m3
        where = f"Row {number} ({section} {item})"
        key = (section, item, buyer if section == "sold" else "")
        if key in seen:
            errors.append(f"{where}: this line is in the file twice. Keep one.")
            continue
        seen.add(key)

        if section == "month" and item == "period":
            period = value[:7]
            if not valid_period(period):
                errors.append(f"{where}: write the month as YYYY-MM.")
            else:
                out["period"] = period
            continue
        if section == "month" and item == "country":
            if value not in allowed_countries:
                errors.append(f"{where}: use {' or '.join(allowed_countries)}.")
            else:
                out["country"] = value
            continue
        if section == "fuel" and item == "type":
            if value not in FUEL_UNITS and value != NO_FUEL:
                errors.append(f"{where}: unknown fuel {value!r}.")
            else:
                out["fuel_type"] = value
            continue

        if section in ("made", "sold") and item not in products:
            strangers.append(item)
            continue
        if section in ("bought", "left_over") and item not in materials:
            orphans.append(f"{where}: not a known line for your products.")
            continue

        if section in ("made", "sold"):
            expected = products[item].production_unit
        elif section in ("bought", "left_over"):
            expected = "kg"
        elif section == "energy":
            expected = "kWh"
        else:
            expected = ""
        if section == "fuel" and item == "quantity":
            fuel_unit = (where, unit)
        elif expected and unit and unit.lower() not in UNIT_PLACEHOLDERS \
                and unit.lower() != expected.lower():
            errors.append(f"{where}: give this in {expected}, not {unit}. "
                          "Nothing is converted for you.")
            continue

        if section == "energy" and item == "production_meter" and value.lower() == "none":
            out["no_submeter"] = True
            continue
        try:
            amount = _number_from(value)
        except ValueError:
            errors.append(f"{where}: {value!r} is not a number. Use a point for "
                          "decimals.")
            continue
        if not 0 <= amount < float("inf"):
            errors.append(f"{where}: the number must be zero or more.")
            continue

        if section == "made":
            out["production"][item] = amount
        elif section in ("bought", "left_over"):
            out["bought" if section == "bought" else "left"][item] = amount
        elif section == "energy" and item == "total":
            out["total_kwh"] = amount
        elif section == "energy" and item == "production_meter":
            out["production_kwh"] = amount
        elif section == "fuel" and item == "quantity":
            out["fuel_quantity"] = amount
        elif section == "sold":
            if not buyer:
                errors.append(f"{where}: write the buyer's name.")
            else:
                out["sales"].append({"product": item, "buyer": buyer,
                                     "units_sold": amount})
        else:
            errors.append(f"{where}: not a known line for your products.")

    where, unit = fuel_unit
    expected = FUEL_UNITS.get(out.get("fuel_type", ""), "")
    if expected and unit and unit.lower() not in UNIT_PLACEHOLDERS \
            and unit.lower() != expected.lower():
        errors.append(f"{where}: give this in {expected}, not {unit}. "
                      "Nothing is converted for you.")
    unexplained = [c for c in dict.fromkeys(strangers) if c not in explained]
    if unexplained:
        names = ", ".join(unexplained)
        errors.append(
            f"{names}: not set up as products for {out['period']}. Add them under "
            "Step by step, 'Add another product', or give their recipes on a "
            "'Recipes' sheet in the file.")
    elif not strangers:   # with unknown products, their materials are unknown too
        errors += orphans

    return (None, errors) if errors else (out, [])


# ---------------------------------------------------------------------------
# Demo connectors (nothing is read or contacted)
# ---------------------------------------------------------------------------

def demo_fill(draft: dict, products: dict, source: str,
              previous: MonthlyRecord | None) -> None:
    """Put invented, recipe-based values in the draft and tag them.

    source "photo" fills what a bill would show. "meter" also fills the
    production counts. Both are stand-ins for connections that do not exist.
    """
    tagged: list[str] = []
    if source == "meter" or not made(draft, products):
        for code in sorted(products):
            if source == "meter" or code not in draft["production"]:
                last = previous.production.get(code) if previous else None
                draft["production"][code] = float(round(last or 1000))
                tagged.append(f"made:{code}")
    for material, need in needed_kg(draft, products).items():
        draft["bought"][material] = float(round(need * 1.05 + 0.5))
        draft["left"][material] = 0.0
        tagged += [f"bought:{material}", f"left:{material}"]
    expected = recipe_kwh(draft, products)
    draft["total_kwh"] = float(round(expected * 1.3 + 0.5))
    tagged.append("kwh_total")
    if source == "meter" or (
            "production_kwh" not in draft and not draft.get("no_submeter")):
        draft["production_kwh"] = float(round(expected * 1.05 + 0.5))
        draft["no_submeter"] = False
        tagged.append("kwh_production")
    draft["demo"] = sorted(set(draft["demo"]) | set(tagged))
