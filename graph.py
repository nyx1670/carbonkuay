"""
The node canvas, without any UI.

A GRAPH is a JSON-able dict:

    {"nodes": [{"id", "type", "x", "y", "data": {...}}],
     "edges": [{"from": node id, "to": node id}]}

A block counts only when it is wired through to the Footprint block:
Material -> Product -> Production -> Footprint <- Electricity, Fuel, Factors.
`compile_graph` turns the wired blocks into the same draft the step-by-step
guide uses, so both views share one set of checks and one calculation.

A blank field is None, which is not the same as zero. Field names listed in a
block's data["demo"] hold invented values.
"""

from __future__ import annotations

import hashlib
import json

import wizard

# What each block may be wired into.
OUTPUTS = {
    "material": "product", "product": "production", "production": "footprint",
    "energy": "footprint", "fuel": "footprint", "factors": "footprint",
    "footprint": "results", "results": "buyer",
}
SECTION = {
    "material": 0, "product": 0, "production": 0, "energy": 0, "fuel": 0,
    "file": 0, "bill": 0, "meter": 0,
    "factors": 1, "footprint": 2, "results": 3, "buyer": 4,
}
SECTION_WIDTH = 360


def empty_graph() -> dict:
    return {"nodes": [], "edges": []}


def fingerprint(value) -> str:
    """Tells whether a draft changed somewhere else since the graph was saved."""
    if not value:
        return ""
    keep = {k: v for k, v in value.items() if k != "step"}
    return hashlib.sha256(
        json.dumps(keep, sort_keys=True).encode("utf-8")).hexdigest()


def _number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if 0 <= value < float("inf") else None


class Compiled:
    def __init__(self):
        self.draft: dict = {}
        self.products: dict = {}      # code -> ProductRecord used this month
        self.new_products: list = []  # not registered yet; written on Save
        self.issues: list = []        # (node id or "", message, blocks save)
        self.step_nodes: dict = {}    # wizard step id -> node id

    def add(self, node: str, message: str, blocking: bool = True) -> None:
        self.issues.append((node, message, blocking))

    @property
    def blocked(self) -> bool:
        return any(blocking for _, _, blocking in self.issues)


def compile_graph(graph: dict, period: str, registered: dict, units: dict,
                  countries: list[str], home: str = "") -> Compiled:
    """`registered`: code -> ProductRecord. `units`: product type -> unit."""
    out = Compiled()
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    into: dict[str, list[str]] = {}
    for edge in graph.get("edges", []):
        a, b = edge.get("from"), edge.get("to")
        if a in nodes and b in nodes and OUTPUTS.get(nodes[a]["type"]) == nodes[b]["type"]:
            into.setdefault(b, []).append(a)

    def wired(target: str, kind: str) -> list[dict]:
        return [nodes[i] for i in into.get(target, []) if nodes[i]["type"] == kind]

    draft = {"period": period, "country": home, "production": {},
             "bought": {}, "left": {}, "sales": [], "demo": []}
    out.draft = draft
    used: set[str] = set()

    footprints = [n for n in nodes.values() if n["type"] == "footprint"]
    if not footprints:
        out.add("", "Add a Footprint block and wire your data into it.")
        return out
    if len(footprints) > 1:
        out.add(footprints[1]["id"], "Keep only one Footprint block.")
    foot = footprints[0]["id"]
    used.add(foot)

    factors = wired(foot, "factors")
    if factors:
        used.add(factors[0]["id"])
    else:
        out.add(foot, "Wire a Factors block into Footprint.")

    def mark(node: dict, key: str, step: str) -> None:
        out.step_nodes[step] = node["id"]
        if key in node["data"].get("demo", []):
            draft["demo"].append(step)

    def single(kind: str, label: str) -> dict | None:
        found = wired(foot, kind)
        if not found:
            out.add(foot, f"Wire a {label} block into Footprint.")
            return None
        for extra in found[1:]:
            same = extra["data"] == found[0]["data"]
            out.add(extra["id"], f"Two {label} blocks "
                    f"{'say the same thing' if same else 'disagree'}. Keep one.")
        used.update(n["id"] for n in found)
        return found[0]

    energy = single("energy", "Electricity")
    if energy:
        data = energy["data"]
        if data.get("country") in countries:
            draft["country"] = data["country"]
        else:
            out.add(energy["id"], "Choose the country.")
        if _number(data.get("total_kwh")) is not None:
            draft["total_kwh"] = _number(data["total_kwh"])
        mark(energy, "total_kwh", "kwh_total")
        if data.get("no_meter"):
            draft["no_submeter"] = True
            if _number(data.get("meter_kwh")) is not None:
                out.add(energy["id"], "A meter reading is entered, but 'no production "
                        "meter' is ticked. Clear one of them.")
        elif _number(data.get("meter_kwh")) is not None:
            draft["production_kwh"] = _number(data["meter_kwh"])
        mark(energy, "meter_kwh", "kwh_production")

    fuel = single("fuel", "Fuel")
    if fuel:
        data = fuel["data"]
        if data.get("fuel") in wizard.FUEL_UNITS or data.get("fuel") == wizard.NO_FUEL:
            draft["fuel_type"] = data["fuel"]
            if data["fuel"] == wizard.NO_FUEL:
                draft["fuel_quantity"] = 0.0
            elif _number(data.get("quantity")) is not None:
                draft["fuel_quantity"] = _number(data["quantity"])
        if data.get("fuel") in (None, "", wizard.NO_FUEL) and _number(data.get("quantity")):
            out.add(fuel["id"], "A quantity is entered but no fuel is chosen.")
        mark(fuel, "quantity", "fuel")

    seen_products: dict[str, str] = {}
    seen_materials: dict[str, str] = {}
    productions = wired(foot, "production")
    if not productions:
        out.add(foot, "Wire at least one Production block into Footprint.")

    for production in productions:
        used.add(production["id"])
        sources = wired(production["id"], "product")
        if len(sources) != 1:
            out.add(production["id"], "Wire exactly one Product block into this.")
            continue
        product = sources[0]
        used.add(product["id"])
        code = product["data"].get("product")
        if code not in units:
            out.add(product["id"], "Choose the product.")
            continue
        if code in seen_products:
            out.add(product["id"], f"{code} appears twice. Keep one chain for it.")
            continue
        seen_products[code] = product["id"]

        materials = wired(product["id"], "material")
        names = []
        for material in materials:
            used.add(material["id"])
            name = material["data"].get("material")
            if not name:
                out.add(material["id"], "Choose the material.")
                continue
            names.append(name)
            first = seen_materials.get(name)
            if first and first != material["id"]:
                same = material["data"] == nodes[first]["data"]
                out.add(material["id"], f"Two {name} blocks "
                        f"{'say the same thing' if same else 'disagree'}. Keep one "
                        "and wire it to every product that uses it.")
                continue
            seen_materials[name] = material["id"]
            for field, key, step in (("bought", "bought", f"bought:{name}"),
                                     ("left", "left", f"left:{name}")):
                if _number(material["data"].get(field)) is not None:
                    draft[key][name] = _number(material["data"][field])
                mark(material, field, step)

        record = registered.get(code)
        if record is not None:
            if record.effective_from and record.effective_from > period:
                out.add(product["id"], f"{code}'s recipe starts in "
                        f"{record.effective_from}, after {period}.")
                continue
            for name in sorted(set(record.recipe_materials) - set(names)):
                out.add(product["id"], f"{code} uses {name}: wire a {name} "
                        "Material block into it.")
            for name in sorted(set(names) - set(record.recipe_materials)):
                out.add(product["id"], f"{name} is wired in, but {code}'s "
                        "registered recipe does not use it.")
        else:
            kg = product["data"].get("kg") or {}
            per_unit = {m: _number(kg.get(m)) for m in names}
            kwh = _number(product["data"].get("kwh"))
            if not names:
                out.add(product["id"], f"Wire the materials {code} is made of.")
                continue
            missing = [m for m, v in per_unit.items() if not v]
            if missing or not kwh:
                out.add(product["id"], "Enter " + ", ".join(
                    [f"kg of {m}" for m in missing] + ([] if kwh else ["kWh"]))
                    + " per unit.")
                continue
            record = wizard.new_product(code, units[code], per_unit, kwh,
                                        draft["country"], period)
            out.new_products.append(record)
        out.products[code] = record
        made = _number(production["data"].get("made"))
        if made is not None:
            draft["production"][code] = made
        mark(production, "made", f"made:{code}")
        out.step_nodes[f"buyers:{code}"] = production["id"]

    results = [n for n in nodes.values()
               if n["type"] == "results" and foot in into.get(n["id"], [])]
    used.update(n["id"] for n in results)
    result_ids = {n["id"] for n in results}
    seen_buyers: set = set()
    for node in nodes.values():
        if node["type"] != "buyer" or not result_ids & set(into.get(node["id"], [])):
            continue
        used.add(node["id"])
        name = str(node["data"].get("buyer") or "").strip()
        pieces = {}
        for code, value in (node["data"].get("pieces") or {}).items():
            count = _number(value)
            if count and not draft["production"].get(code):
                out.add(node["id"], f"{code}: {count:,.0f} sold, but none was made.")
            elif count:
                pieces[code] = count
        if not name:
            if any(pieces.values()):
                out.add(node["id"], "Give the buyer a name.")
            continue
        for code, count in pieces.items():
            if not count:
                continue
            if (name, code) in seen_buyers:
                out.add(node["id"], f"{name} is listed twice for {code}. Keep one.")
                continue
            seen_buyers.add((name, code))
            draft["sales"].append(
                {"product": code, "buyer": name, "units_sold": count})
            out.step_nodes[f"buyers:{code}"] = node["id"]

    for node in nodes.values():
        if node["id"] not in used and node["type"] not in ("file", "bill", "meter"):
            out.add(node["id"], "Not wired through to Footprint, so it is ignored.",
                    blocking=False)
    return out


class Overlay:
    """The workspace plus products that exist only on the canvas so far."""

    def __init__(self, workspace, products: list):
        self._workspace = workspace
        self._extra = {r.profile.product_code: r for r in products}

    def __getattr__(self, name):
        return getattr(self._workspace, name)

    def list_products(self, user):
        return sorted(set(self._workspace.list_products(user)) | set(self._extra))

    def get_product(self, user, code):
        return self._extra.get(code) or self._workspace.get_product(user, code)

    def recipe_for(self, user, code, period=None):
        return self._extra.get(code) or self._workspace.recipe_for(user, code, period)


def home_country(workspace, user: str, period: str, countries: list[str]) -> str:
    """The country this factory is known to be in, or "" (never a guess)."""
    previous = wizard.previous_record(workspace, user, period)
    if previous and previous.country in countries:
        return previous.country
    for code in sorted(workspace.list_products(user)):
        location = workspace.get_product(user, code).location
        if location in countries:
            return location
    return ""


def evaluate(graph: dict, period: str, workspace, user: str, factors,
             units: dict, company: str) -> dict:
    """Compile, check and calculate. Nothing is written."""
    registered = {c: workspace.get_product(user, c)
                  for c in workspace.list_products(user)}
    countries = wizard.countries(factors)
    home = home_country(workspace, user, period, countries)
    found = compile_graph(graph, period, registered, units,
                          countries, home)
    draft, products = found.draft, found.products
    demo = bool(draft["demo"])
    record = report = None
    if not found.blocked:
        record = wizard.to_record(draft, products)
        blank = [] if demo else wizard.unanswered(draft, products)
        asked = {step for step, _ in blank}
        problems = blank + [p for p in wizard.check_record(record, products)
                            if p[0] not in asked]
        for step, message in problems:
            found.add(found.step_nodes.get(step, ""), message)
        if not problems:
            report, errors = wizard.preview(
                Overlay(workspace, found.new_products), user, record, factors,
                company, products)
            for _, message in errors:
                found.add("", message)
    return {"compiled": found, "record": record, "report": report, "demo": demo}


# ---------------------------------------------------------------------------
# Draft -> graph, keeping the positions the user chose
# ---------------------------------------------------------------------------

def _key(node: dict) -> tuple:
    data = node.get("data", {})
    return (node["type"], data.get("product") or data.get("material")
            or data.get("buyer") or "")


def graph_from_draft(draft: dict, products: dict, old: dict | None = None) -> dict:
    """Lay a draft out as wired blocks. `products`: code -> ProductRecord."""
    kept = {_key(n): (n["x"], n["y"]) for n in (old or {}).get("nodes", [])}
    nodes, edges = [], []
    height = [60] * 5

    def add(kind: str, data: dict, column: int | None = None, rows: int = 2) -> str:
        section = SECTION[kind]
        x = section * SECTION_WIDTH + 40
        if section == 0:
            x = 30 + (column or 0) * 250 - 500
        node = {"id": f"n{len(nodes) + 1}", "type": kind, "data": data,
                "x": x, "y": height[section if section else column or 0]}
        height[section if section else column or 0] += 110 + rows * 48
        node["x"], node["y"] = kept.get(_key(node), (node["x"], node["y"]))
        nodes.append(node)
        return node["id"]

    def demo(*pairs):
        return [field for field, step in pairs if step in draft.get("demo", [])]

    def wire(a: str, b: str) -> None:
        edges.append({"from": a, "to": b})

    made = {c: draft["production"].get(c) for c in sorted(products)
            if c in draft["production"]}
    material_nodes: dict[str, str] = {}
    for name in sorted({m for c in made for m in products[c].recipe_materials}):
        material_nodes[name] = add("material", {
            "material": name, "bought": draft["bought"].get(name),
            "left": draft["left"].get(name),
            "demo": demo(("bought", f"bought:{name}"), ("left", f"left:{name}")),
        }, column=0, rows=3)

    foot = add("footprint", {}, rows=3)
    wire(add("factors", {}, rows=4), foot)
    for code, count in made.items():
        record = products[code]
        product = add("product", {
            "product": code, "kg": dict(record.recipe_materials),
            "kwh": record.recipe_kwh_per_unit}, column=1,
            rows=2 + len(record.recipe_materials))
        for name in record.recipe_materials:
            wire(material_nodes[name], product)
        production = add("production", {
            "made": count, "demo": demo(("made", f"made:{code}"))},
            column=2, rows=1)
        wire(product, production)
        wire(production, foot)

    wire(add("energy", {
        "country": draft.get("country"), "total_kwh": draft.get("total_kwh"),
        "meter_kwh": draft.get("production_kwh"),
        "no_meter": bool(draft.get("no_submeter")),
        "demo": demo(("total_kwh", "kwh_total"), ("meter_kwh", "kwh_production")),
    }, column=2, rows=4), foot)
    wire(add("fuel", {"fuel": draft.get("fuel_type") or "",
                      "quantity": draft.get("fuel_quantity")}, column=2), foot)

    results = add("results", {}, rows=4)
    wire(foot, results)
    buyers: dict[str, dict] = {}
    for row in draft.get("sales", []):
        buyers.setdefault(row["buyer"], {})[row["product"]] = row["units_sold"]
    for buyer, pieces in buyers.items():
        wire(results, add("buyer", {"buyer": buyer, "pieces": pieces}))
    # Blocks the user left unconnected carry no data into a draft: keep them.
    linked = {e[end] for e in (old or {}).get("edges", []) for end in ("from", "to")}
    present = {_key(n) for n in nodes}
    for node in (old or {}).get("nodes", []):
        if node["id"] not in linked and _key(node) not in present:
            nodes.append({**node, "id": f"k{len(nodes) + 1}"})
    return {"nodes": nodes, "edges": edges}
