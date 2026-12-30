"""
The stages beyond the factory's own materials, energy and fuel.

Transport in and out, packaging, waste, product use and end of life. They
are kept apart from the existing totals on purpose: a supplier who has not
entered them yet must not look cleaner than one who has, so comparisons
(Carbon Link, scope figures) keep meaning what they always meant.

Pure: no Streamlit, no files.

Data for one month, every part optional:
    {"inbound":  {"Truck": tonne-km},   "outbound": {"Ship": tonne-km},
     "packaging": {"Cardboard": kg},    "waste": {"Landfill": kg},
     "use": {product: kWh one unit uses over its life},
     "end_of_life": "Recycling"}
"""

from __future__ import annotations

import carbon_math as cm

MODES = {"Truck": "TRN_TRUCK", "Rail": "TRN_RAIL", "Ship": "TRN_SHIP",
         "Air": "TRN_AIR"}
PACKAGING = {"Cardboard": "PKG_CARDBOARD", "Plastic": "PKG_PLASTIC",
             "Wood": "PKG_WOOD"}
TREATMENTS = {"Recycling": "WST_RECYCLE", "Incineration": "WST_INCINERATE",
              "Landfill": "WST_LANDFILL",
              "Liquid (coolant, oil)": "WST_LIQUID"}
END_TREATMENTS = ["Recycling", "Incineration", "Landfill"]

STAGES = {
    "inbound": "Transport in",
    "outbound": "Transport out",
    "packaging": "Packaging",
    "waste": "Waste treatment",
    "use": "Product use",
    "end_of_life": "End of life",
}


def _factor(factor_id: str, value: float, unit: str) -> cm.EmissionFactor:
    return cm.EmissionFactor(
        factor_id=factor_id, value=value, denominator_unit=unit,
        version="0.1.0-placeholder", source="Illustrative placeholder")


# Placeholders, like the factor sheet's. Kept here so the sheet (and with it
# the audit hash of every earlier month) does not change.
DEFAULTS = {f.factor_id: f for f in [
    _factor("TRN_TRUCK", 0.10, "t-km"), _factor("TRN_RAIL", 0.028, "t-km"),
    _factor("TRN_SHIP", 0.016, "t-km"), _factor("TRN_AIR", 0.60, "t-km"),
    _factor("PKG_CARDBOARD", 0.94, "kg"), _factor("PKG_PLASTIC", 3.1, "kg"),
    _factor("PKG_WOOD", 0.31, "kg"), _factor("WST_RECYCLE", 0.021, "kg"),
    _factor("WST_INCINERATE", 0.90, "kg"), _factor("WST_LANDFILL", 0.45, "kg"),
    _factor("WST_LIQUID", 0.70, "kg"),
]}

NAMES = {
    **{fid: f"Transport by {n.lower()}" for n, fid in MODES.items()},
    **{fid: f"{n} packaging" for n, fid in PACKAGING.items()},
    **{fid: f"Waste: {n.lower()}" for n, fid in TREATMENTS.items()},
}


def factor_for(factors, factor_id: str) -> cm.EmissionFactor:
    """The catalogue's value (which may be overridden), else the default."""
    return factors.factors.get(factor_id) or DEFAULTS[factor_id]


def clean(data: dict | None) -> dict:
    """Only what was really entered: positive numbers and a chosen treatment."""
    out: dict = {}
    for stage, value in (data or {}).items():
        if stage == "end_of_life":
            if value in END_TREATMENTS:
                out[stage] = value
        elif stage in STAGES:
            kept = {k: float(v) for k, v in (value or {}).items() if v and v > 0}
            if kept:
                out[stage] = kept
    return out


def compute(data: dict | None, production: dict[str, float],
            recipe_material: dict[str, dict[str, float]], grid, factors):
    """(per product {stage: kgCO2e}, factor ids used per product, inputs used).

    Transport, packaging and waste belong to the whole site, so they are
    split over products by the mass of material in what was made. Use and end
    of life belong to each product.
    """
    data = clean(data)
    made = {c: n for c, n in production.items() if n > 0}
    per_product: dict[str, dict[str, float]] = {c: {} for c in made}
    used: dict[str, set] = {c: set() for c in made}
    if not made:
        return per_product, used, {}

    mass = {c: n * sum(recipe_material.get(c, {}).values()) for c, n in made.items()}
    weights = mass if sum(mass.values()) > 0 else made
    total_weight = sum(weights.values())

    def share(stage: str, factor_id: str, quantity: float) -> None:
        factor = factor_for(factors, factor_id)
        for code in made:
            value = quantity * factor.value * weights[code] / total_weight
            per_product[code][stage] = per_product[code].get(stage, 0.0) + value
            used[code].add(factor_id)

    for stage, ids in (("inbound", MODES), ("outbound", MODES),
                       ("packaging", PACKAGING), ("waste", TREATMENTS)):
        for name, quantity in sorted(data.get(stage, {}).items()):
            if name in ids:
                share(stage, ids[name], quantity)

    lifetime = {c: k for c, k in data.get("use", {}).items() if c in made}
    for code, kwh in lifetime.items():
        per_product[code]["use"] = made[code] * kwh * grid.value
        used[code].add(grid.factor_id)

    treatment = data.get("end_of_life")
    if treatment:
        factor = factor_for(factors, TREATMENTS[treatment])
        for code in made:
            per_product[code]["end_of_life"] = mass[code] * factor.value
            used[code].add(factor.factor_id)

    # Entries for products not made this month play no part, so they are not
    # part of what gets hashed either.
    if lifetime:
        data["use"] = lifetime
    else:
        data.pop("use", None)
    return per_product, used, data
