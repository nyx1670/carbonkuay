"""
The "Delete this month" control, shared by the canvas and the step-by-step guide.
"""

from __future__ import annotations

import streamlit as st

import evidence_store


def _kept(workspace, user: str, period: str) -> list[str]:
    """What this month actually holds, in words."""
    found = []
    if period in workspace.list_periods(user):
        found.append("the saved month")
    if period in workspace.list_drafts(user):
        found.append("unfinished answers")
    if (workspace.get_graph(user, period) or {}).get("nodes"):
        found.append("the canvas blocks")
    if workspace.get_lifecycle(user, period):
        found.append("life-cycle entries")
    files = len(evidence_store.listing(workspace, user, period))
    if files:
        found.append(f"{files} evidence file{'s' if files > 1 else ''}")
    return found


def show_note() -> None:
    if "month_note" in st.session_state:
        st.success(st.session_state.pop("month_note"))


def render(workspace, user: str, period: str, where: str) -> bool:
    """True right after the month was deleted; the caller resets and reruns."""
    if where == "cv":
        show_note()
    found = _kept(workspace, user, period)
    if not found:
        return False
    with st.expander(f"Delete {period}"):
        st.warning(f"This permanently removes, for {period}: {', '.join(found)}. "
                   "It cannot be undone. Your products and other months stay.")
        sure = st.checkbox(f"Yes, permanently delete {period}",
                           key=f"sure:{where}:{period}")
        if not st.button("Delete permanently", disabled=not sure,
                         key=f"delm:{where}:{period}"):
            return False
    try:
        reset = workspace.delete_month(user, period)
    except OSError:
        st.error("An evidence file is in use, so nothing was deleted. Close it "
                 "and try again.")
        return False
    note = f"{period} was deleted."
    if reset:
        note += (f" {', '.join(reset)} now shows as self declared, because its "
                 "evidence is gone.")
    st.session_state["month_note"] = note
    for key in list(st.session_state):
        if str(key).startswith((f"sure:{where}:{period}", f"lc:{period}")):
            del st.session_state[key]
    return True
