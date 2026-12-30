"""
The Monthly Report's flow diagram: what went in, which scope it counts under,
and where it ended up.

Pure: a report and its month in, rows and an SVG string out.
"""

from __future__ import annotations

from html import escape

import lifecycle

# Columns, left to right.
SOURCE, SCOPE, TOTAL, WHERE, BUYER = range(5)
BAR_X = (172, 452, 660, 860, 1080)
CARD_W, CARD_H, GAP, BAR_W = 158, 52, 10, 9
WIDTH, FLOW_PX = 1256, 420          # FLOW_PX: height of the whole total
MAX_BUYERS = 8

SCOPE_1, SCOPE_2, SCOPE_3 = "#2a78d6", "#eb6834", "#1baf7a"
TOTAL_COLOUR, SOLD, KEPT = "#0F7C54", "#4a3aa7", "#8a8f98"


def mass(kg: float) -> str:
    return f"{kg / 1000:,.2f} t CO₂e" if kg >= 1000 else f"{kg:,.0f} kg CO₂e"


def build(report, month) -> tuple[list[dict], list[dict]]:
    """(nodes, links). Every column adds up to report.life_cycle_total."""
    nodes: list[dict] = []
    links: list[dict] = []

    def node(key, column, name, value, colour, note=""):
        nodes.append({"key": key, "column": column, "name": name,
                      "value": value, "colour": colour, "note": note})

    def link(a, b, value, colour):
        links.append({"from": a, "to": b, "value": value, "colour": colour})

    scopes = report.by_scope()
    stages = report.by_stage()
    used = {r.stream: r.actual_consumed for r in report.reconciliations}
    materials: dict[str, float] = {}
    for product in report.products.values():
        for name, value in product.material_kgco2e.items():
            materials[name] = materials.get(name, 0.0) + value

    overhead = report.overhead_kgco2e
    sources = [
        ("fuel", "s1", f"Fuel: {month.fuel_type}", scopes["SCOPE_1"],
         f"{month.fuel_quantity:,.0f} {month.fuel_unit}", SCOPE_1),
        ("power", "s2", "Electricity: production",
         scopes["SCOPE_2_LOCATION"] - overhead,
         f"{month.total_electricity_kwh - report.overhead_electricity_kwh:,.0f} kWh",
         SCOPE_2),
        ("overhead", "s2", "Electricity: rest of site", overhead,
         f"{report.overhead_electricity_kwh:,.0f} kWh", SCOPE_2),
    ]
    sources += [(f"m:{name}", "s3", name, value,
                 f"{used.get(name, 0):,.0f} kg used", SCOPE_3)
                for name, value in sorted(materials.items(), key=lambda i: -i[1])]
    sources += [(f"g:{stage}", "s3", lifecycle.STAGES[stage], value,
                 "from Life cycle", SCOPE_3)
                for stage, value in stages.items()]

    totals = {"s1": 0.0, "s2": 0.0, "s3": 0.0}
    for key, scope, name, value, note, colour in sources:
        if value > 0:
            node(key, SOURCE, name, value, colour, note)
            link(key, scope, value, colour)
            totals[scope] += value
    for key, name, colour in (("s1", "Scope 1: direct", SCOPE_1),
                              ("s2", "Scope 2: electricity", SCOPE_2),
                              ("s3", "Scope 3: value chain", SCOPE_3)):
        if totals[key] > 0:
            node(key, SCOPE, name, totals[key], colour)
            link(key, "total", totals[key], colour)

    node("total", TOTAL, "Total emissions", report.life_cycle_total,
         TOTAL_COLOUR, f"{report.period}")

    buyers: dict[str, float] = {}
    for a in report.attributions:
        buyers[a.buyer_id] = buyers.get(a.buyer_id, 0.0) + a.life_cycle_kgco2e
    sold = sum(buyers.values())
    kept = sum(p.life_cycle_kgco2e for p in report.products.values()) - sold
    for key, name, value, colour, note in (
            ("sold", "Sold to buyers", sold, SOLD, ""),
            ("kept", "Unsold or unnamed", kept, KEPT, "stays with you"),
            ("site", "Not in any product", overhead, KEPT, "site overhead")):
        if value > 0.5:                 # below that it is rounding
            node(key, WHERE, name, value, colour, note)
            link("total", key, value, colour)

    ranked = sorted(buyers.items(), key=lambda i: (-i[1], i[0]))
    if len(ranked) > MAX_BUYERS:
        rest = ranked[MAX_BUYERS - 1:]
        ranked = ranked[:MAX_BUYERS - 1] + [
            (f"{len(rest)} other buyers", sum(v for _, v in rest))]
    for name, value in ranked:
        if value > 0:
            node(f"b:{name}", BUYER, name, value, SOLD)
            link("sold", f"b:{name}", value, SOLD)
    return nodes, links


def _place(nodes: list[dict], scale: float) -> float:
    """Give every node a top and a bar height; returns the drawing's height."""
    columns = [[n for n in nodes if n["column"] == c] for c in range(5)]
    slots = [[max(n["value"] * scale, CARD_H) for n in col] for col in columns]
    height = max(sum(s) + GAP * (len(s) - 1) for s in slots if s) + 24
    for column, sizes in zip(columns, slots):
        if not column:
            continue
        # Buyers line up beside "Sold"; everything else is centred.
        top = (12 if column[0]["column"] in (WHERE, BUYER)
               else (height - sum(sizes) - GAP * (len(sizes) - 1)) / 2)
        for n, size in zip(column, sizes):
            n["bar"] = max(n["value"] * scale, 1.5)
            n["y"] = top + (size - n["bar"]) / 2
            top += size + GAP
    return height


def _short(text: str, limit: int = 25) -> str:
    return text if len(text) <= limit else text[:limit - 1] + "…"


def svg(nodes: list[dict], links: list[dict]) -> str:
    total = next(n["value"] for n in nodes if n["key"] == "total")
    height = _place(nodes, FLOW_PX / total if total else 0)
    at = {n["key"]: n for n in nodes}
    out_at = {k: n["y"] for k, n in at.items()}
    in_at = dict(out_at)
    ribbons = []
    for item in links:
        a, b = at[item["from"]], at[item["to"]]
        width = max(item["value"] * FLOW_PX / total, 1.5)
        y1, y2 = out_at[a["key"]], in_at[b["key"]]
        out_at[a["key"]] += width
        in_at[b["key"]] += width
        x1, x2 = BAR_X[a["column"]] + BAR_W, BAR_X[b["column"]]
        mid = (x1 + x2) / 2
        # A filled shape: a thick stroked line folds back on itself in bends.
        ribbons.append(
            f"<path d='M{x1},{y1:.1f} C{mid},{y1:.1f} {mid},{y2:.1f} {x2},{y2:.1f} "
            f"V{y2 + width:.1f} C{mid},{y2 + width:.1f} {mid},{y1 + width:.1f} "
            f"{x1},{y1 + width:.1f} Z' fill='{item['colour']}' fill-opacity='0.75'>"
            f"<title>{escape(a['name'])} → {escape(b['name'])}: "
            f"{mass(item['value'])}</title></path>")

    cards = []
    for n in nodes:
        x = BAR_X[n["column"]]
        card_x = x + BAR_W + 4 if n["column"] >= WHERE else x - CARD_W - 4
        centre = n["y"] + n["bar"] / 2
        top = centre - CARD_H / 2
        mid = card_x + CARD_W / 2
        lines = [(_short(n["name"]), 12, "700", "#14202b"),
                 (mass(n["value"]), 12, "400", "#14202b")]
        if n["note"]:
            lines.append((_short(n["note"], 30), 10, "400", "#5b6773"))
        first = centre - (len(lines) - 1) * 7.5 + 4
        text = "".join(
            f"<text x='{mid}' y='{first + i * 15:.1f}' text-anchor='middle' "
            f"font-size='{size}' font-weight='{weight}' fill='{fill}'>"
            f"{escape(value)}</text>"
            for i, (value, size, weight, fill) in enumerate(lines))
        cards.append(
            f"<g><title>{escape(n['name'])}: {mass(n['value'])}</title>"
            f"<rect x='{x}' y='{n['y']:.1f}' width='{BAR_W}' height='{n['bar']:.1f}' "
            f"fill='{n['colour']}'/>"
            f"<rect x='{card_x}' y='{top:.1f}' width='{CARD_W}' height='{CARD_H}' "
            f"rx='8' fill='#ffffff' stroke='#d5dde3'/>{text}</g>")

    return (
        "<div style='background:#ffffff;border-radius:10px;padding:8px;"
        "overflow-x:auto'>"
        f"<svg viewBox='0 0 {WIDTH} {height:.0f}' role='img' "
        "aria-label='Where the emissions came from and went' "
        "style='width:100%;min-width:900px;display:block;"
        "font-family:sans-serif'>"
        + "".join(ribbons) + "".join(cards) + "</svg></div>")
