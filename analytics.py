"""
The numbers behind the Charts page. Pure: takes reports, returns rows.
"""

from __future__ import annotations

import lifecycle

# Comparison only. Sweden is not a factory country in the factor sheet; the
# value is the placeholder the first version used.
EXTRA_GRIDS = {"Sweden": 0.04}


def by_source(report) -> list[dict]:
    """Where the life-cycle total comes from. Sums to report.life_cycle_total."""
    rows: dict[str, float] = {}
    for product in report.products.values():
        for material, value in product.material_kgco2e.items():
            rows[material] = rows.get(material, 0.0) + value
    scopes = report.by_scope()
    rows["Electricity (production)"] = (
        scopes["SCOPE_2_LOCATION"] - report.overhead_kgco2e)
    rows["Electricity (site overhead)"] = report.overhead_kgco2e
    rows["Fuel"] = scopes["SCOPE_1"]
    # Fuel with no basis to share out is not in any product, so it is not here
    # either: the rows match the report's own total.
    for stage, value in report.by_stage().items():
        rows[lifecycle.STAGES[stage]] = value
    return [{"Source": k, "kgCO2e": v} for k, v in rows.items() if v > 0]


def by_product(report) -> list[dict]:
    return [{"Product": name, "kgCO2e": p.total_kgco2e,
             "Per unit": p.per_unit_kgco2e}
            for name, p in sorted(report.products.items())]


def by_buyer(report) -> list[dict]:
    totals: dict[str, float] = {}
    for a in report.attributions:
        totals[a.buyer_id] = totals.get(a.buyer_id, 0.0) + a.kgco2e
    return [{"Buyer": k, "kgCO2e": v} for k, v in totals.items()]


def trend_rows(period: str, report) -> list[dict]:
    scopes = report.by_scope()
    parts = [("Fuel (Scope 1)", scopes["SCOPE_1"]),
             ("Electricity (Scope 2)", scopes["SCOPE_2_LOCATION"]),
             ("Materials (Scope 3)", scopes["SCOPE_3_UPSTREAM"]),
             ("Other stages", sum(report.by_stage().values()))]
    return [{"Month": period, "Part": name, "kgCO2e": value}
            for name, value in parts]


def by_country(report, grids: dict[str, float]) -> list[dict]:
    """The same month with only the factory's electricity grid changed.

    `grids`: country -> kgCO2e per kWh, and must include the report's own.
    """
    electricity = report.by_scope()["SCOPE_2_LOCATION"]
    own = grids[report.country]
    rows = []
    for country, factor in grids.items():
        total = report.total_kgco2e - electricity + electricity * factor / own
        rows.append({"Country": country, "kgCO2e": total, "Grid factor": factor,
                     "Yours": country == report.country})
    return rows
