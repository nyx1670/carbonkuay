"""
Emission factors a supplier has changed.

The factor sheet stays read-only. A change is stored beside it with the month
it starts from, its source, who made it and when; nothing is ever edited in
place, so earlier months keep the value they were calculated with unless a
change is deliberately dated back to them.

A changed factor is "self-entered": nobody has verified it, and reports say so.
"""

from __future__ import annotations

from dataclasses import replace

import lifecycle
from storage import utc_now_iso

SELF_ENTERED = "self-entered"
FLAG_ABOVE = 0.10      # further than this from the reference value is flagged


def with_stages(sheet):
    """The sheet's factors plus the life-cycle placeholders."""
    return replace(sheet, factors={**lifecycle.DEFAULTS, **sheet.factors})


def in_force(entries: list[dict], period: str) -> dict | None:
    """The change that applies to a month: latest start, then newest.

    None means the reference value (no change yet, or set back to it).
    """
    eligible = [(e["from"], i, e) for i, e in enumerate(entries)
                if e["from"] <= period]
    if not eligible:
        return None
    entry = max(eligible, key=lambda row: row[:2])[2]
    return entry if entry.get("value") is not None else None


def factors_for(workspace, user: str, period: str, sheet):
    """The catalogue as it stands for this user and month."""
    out = with_stages(sheet)
    for factor_id, entries in workspace.get_overrides(user).items():
        entry = in_force(entries, period)
        if entry is None or factor_id not in out.factors:
            continue
        out.factors[factor_id] = replace(
            out.factors[factor_id], value=float(entry["value"]),
            version=f"{SELF_ENTERED} {entry['changed_at']}",
            source=entry["source"], published=entry["from"])
    return out


def is_self_entered(factor) -> bool:
    return factor.version.startswith(SELF_ENTERED)


def is_flagged(value: float, reference: float) -> bool:
    return abs(value - reference) > FLAG_ABOVE * reference


def add_change(workspace, user: str, factor_id: str, value: float | None,
               period: str, source: str, who: str) -> None:
    """Record a change. value=None goes back to the reference from that month."""
    if value is not None and not (0 < value < float("inf")):
        raise ValueError("A factor must be a number above zero.")
    if value is not None and not source.strip():
        raise ValueError("Say where the value comes from.")
    workspace.add_override(user, factor_id, {
        "value": value, "from": period, "source": source.strip(),
        "changed_by": who, "changed_at": utc_now_iso()})
