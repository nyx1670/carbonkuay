"""
The node canvas on the Carbon Footprint Management page (computer view).

The browser owns the graph while the user edits; this module checks and
calculates it on every change, stores it, and pushes a new graph only when
something on the server side builds one (month change, upload, demo).
"""

from __future__ import annotations

import base64
from dataclasses import replace
from pathlib import Path

import streamlit as st
import streamlit.components.v1 as components

import graph as g
import lifecycle
import month_delete
import wizard
from monthly import buyer_view
from reports_pdf import buyer_report_pdf, supplier_report_pdf

_component = components.declare_component(
    "node_canvas", path=str(Path(__file__).parent / "canvas"))


def _mass(kg: float) -> str:
    return f"{kg / 1000:,.2f} tCO2e" if abs(kg) >= 1000 else f"{kg:,.0f} kgCO2e"


def _same(record, saved) -> bool:
    """Equal answers; a stored month also carries save timestamps, and its
    sales lines can come back in another order."""
    def plain(r):
        sales = sorted(r.sales or [], key=lambda row: (row["buyer"], row["product"]))
        return replace(r, created_at="", updated_at="", sales=sales)

    return (record is not None and saved is not None
            and plain(record) == plain(saved))


def _is_new(event, state: dict) -> bool:
    """One unhandled action on the graph now shown.

    Streamlit keeps the component's last value, so after the month changes it
    still holds an action made on the other month's blocks.
    """
    return bool(event) and event.get("version") == state["version"] \
        and event.get("id") != state["last_id"]


def _changed_elsewhere(workspace, user, period, state: dict) -> bool:
    """The guide or the table wrote this month since the canvas last read it."""
    return g.fingerprint(_stored(workspace, user, period)) != state["sync"]


def _registry(workspace, user, factors, vocab, period) -> dict:
    products = {}
    for code in workspace.list_products(user):
        record = workspace.get_product(user, code)
        products[code] = {"kg": record.recipe_materials,
                          "kwh": record.recipe_kwh_per_unit}
    return {
        "products": products,
        "product_types": list(dict.fromkeys(list(vocab.product_types) + list(products))),
        "materials": list(vocab.materials),
        "countries": wizard.countries(factors),
        "home": g.home_country(workspace, user, period, wizard.countries(factors)),
        "fuels": [wizard.NO_FUEL] + list(wizard.FUEL_UNITS),
        "fuel_units": wizard.FUEL_UNITS,
    }


def _stored(workspace, user, period):
    """The month's answers as they stand outside the canvas."""
    draft = workspace.get_draft(user, period)
    if draft:
        return draft
    if period in workspace.list_periods(user):
        record = workspace.get_monthly(user, period)
        return wizard.draft_from_record(record, _records(workspace, user))
    return None


def _records(workspace, user) -> dict:
    return {c: workspace.get_product(user, c) for c in workspace.list_products(user)}


def _open(workspace, user, period) -> dict:
    saved_graph = workspace.get_graph(user, period)
    current = _stored(workspace, user, period)
    if saved_graph and saved_graph.get("sync") == g.fingerprint(current):
        return saved_graph
    if current:                      # changed in the guide or table: rebuild
        return g.graph_from_draft(current, _records(workspace, user), saved_graph)
    return saved_graph or g.empty_graph()


def _store(workspace, user, period, graph, outcome) -> None:
    """Keep the layout, and share the values with the step-by-step guide."""
    found = outcome["compiled"]
    draft = found.draft
    has_values = bool(draft.get("production") or draft.get("bought")
                      or "total_kwh" in draft)
    saved = None
    if period in workspace.list_periods(user):
        saved = workspace.get_monthly(user, period)
    if has_values and not _same(outcome["record"], saved):
        workspace.save_draft(user, period, draft)
    else:
        workspace.delete_draft(user, period)
    graph["sync"] = g.fingerprint(_stored(workspace, user, period))
    graph["new_products"] = [r.profile.product_code for r in found.new_products]
    workspace.save_graph(user, period, graph)


def _result(outcome, factors, rev: int, saved_now: bool) -> dict:
    """What the browser shows on each block."""
    found, record, report = outcome["compiled"], outcome["record"], outcome["report"]
    nodes: dict[str, dict] = {}

    def at(node_id):
        return nodes.setdefault(node_id, {"info": [], "issues": []})

    general = []
    for node_id, message, blocking in found.issues:
        if node_id:
            at(node_id)["issues"].append([message, blocking])
        elif blocking:
            general.append(message)

    by_type: dict[str, list] = {}
    for node in outcome["graph"].get("nodes", []):
        by_type.setdefault(node["type"], []).append(node)

    if record is not None:
        lines = []
        try:
            for name in record.material_purchases:
                f = factors.for_material(name)
                lines.append(f"{name}: {f.value} per {f.denominator_unit}")
            grid = factors.for_country_electricity(record.country)
            lines.append(f"Electricity ({record.country}): {grid.value} per kWh")
            if record.fuel_quantity:
                f = factors.for_material(record.fuel_type)
                lines.append(f"{record.fuel_type}: {f.value} per {f.denominator_unit}")
        except ValueError:
            pass
        if factors.all_placeholder:
            lines.append("Placeholder or self-entered values, not verified.")
        for node in by_type.get("factors", []):
            at(node["id"])["info"] = lines

    if report is not None:
        scopes = report.by_scope()
        for node in by_type.get("footprint", []):
            at(node["id"])["info"] = [
                f"Materials: {_mass(scopes['SCOPE_3_UPSTREAM'])}",
                f"Electricity: {_mass(scopes['SCOPE_2_LOCATION'])}",
                f"Fuel: {_mass(scopes['SCOPE_1'])}",
            ] + (["Production kWh is estimated."] if report.electricity_estimated else []) \
              + [f"{lifecycle.STAGES[s]}: {_mass(v)}" for s, v in report.by_stage().items()]
        for node in by_type.get("results", []):
            at(node["id"])["info"] = [f"Total: {_mass(report.total_kgco2e)}"] + [
                f"{p.product_id}: {p.per_unit_kgco2e:.4f} kg per {p.unit}"
                for p in report.products.values()]
            if report.by_stage():
                at(node["id"])["info"].append(
                    f"Life cycle: {_mass(report.life_cycle_total)}")
        for node in by_type.get("buyer", []):
            name = str(node["data"].get("buyer") or "").strip()
            if name in report.buyers():
                view = buyer_view(report, name)
                at(node["id"])["info"] = [f"Their share: {_mass(view.total_kgco2e)}"]
                if view.stages:
                    at(node["id"])["info"].append(
                        f"Life cycle: {_mass(view.life_cycle_kgco2e)}")

    problems = sum(1 for _, _, blocking in found.issues if blocking)
    ok = report is not None and not found.blocked
    if ok and outcome["demo"]:
        status = "Preview with demo values: cannot save"
    elif ok and saved_now:
        status = f"Saved · {_mass(report.total_kgco2e)}"
    elif ok:
        status = f"Ready to save · {_mass(report.total_kgco2e)}"
    elif general:
        status = general[0]
    else:
        status = f"{problems} thing{'s' if problems != 1 else ''} to fix (red blocks)"
    return {"rev": rev, "nodes": nodes, "ok": ok, "status": status,
            "can_save": ok and not outcome["demo"] and not saved_now}


def render(user: str, company: str, workspace, factors_at, vocab) -> None:
    units = {t: vocab.unit_for(t) for t in vocab.product_types}
    for code in workspace.list_products(user):
        units.setdefault(code, workspace.get_product(user, code).production_unit)

    saved = workspace.list_periods(user)
    unfinished = sorted(set(workspace.list_drafts(user)))
    default = unfinished[-1] if unfinished else wizard.next_period(saved)
    month_col, note_col = st.columns([1, 3])
    with month_col:
        period = st.text_input("Month (YYYY-MM)", value=default, key="cv_month").strip()
    if not wizard.valid_period(period):
        st.error("Write the month as YYYY-MM, for example 2026-11.")
        return
    factors = factors_at(period)

    state = st.session_state.get("cv")
    if not state or state["period"] != period:
        state = st.session_state["cv"] = {
            "period": period, "graph": _open(workspace, user, period),
            "version": (state or {}).get("version", 0) + 1,
            "history": (state or {}).get("version", 0) + 1,
            "rev": 0, "last_id": None, "messages": [],
            "sync": g.fingerprint(_stored(workspace, user, period))}

    def push(graph):
        state["graph"] = graph
        state["version"] += 1

    def outcome_of(graph):
        out = g.evaluate(graph, period, workspace, user, factors, units, company)
        out["graph"] = graph
        return out

    # An open canvas must not write over what was entered on another screen.
    if _changed_elsewhere(workspace, user, period, state):
        push(_open(workspace, user, period))
        state["history"] = state["version"]
        state["sync"] = g.fingerprint(_stored(workspace, user, period))
        state["messages"] = [
            ("warning", f"{period} was changed on another screen. The blocks now "
             "show that version; your last change here was not applied.")]

    # The component's last value is already in session state on this run.
    event = st.session_state.get("cv_canvas")
    if _is_new(event, state):
        state["last_id"] = event["id"]
        state["rev"] = event["rev"]
        state["messages"] = []
        graph = event["graph"]
        state["graph"] = graph
        kind = event["kind"]
        previous = wizard.previous_record(workspace, user, period)

        if kind in ("upload", "demo"):
            found = outcome_of(graph)["compiled"]
            products = {**_records(workspace, user), **found.products}
            usable = found.products or wizard.usable_products(workspace, user, period)
            if kind == "upload":      # a file may name or describe any product
                draft, new, errors = wizard.read_file(
                    base64.b64decode(event["file"]["b64"]), event["file"]["name"],
                    workspace, user, vocab, period, found.draft["country"],
                    wizard.countries(factors), found.products)
                if errors:
                    state["messages"] += [("error", e) for e in errors]
                elif draft["period"] != period:
                    state["messages"].append(
                        ("error", f"The file is for {draft['period']}. Change the "
                         "month above to that, then upload it again."))
                else:
                    push(g.graph_from_draft(draft, {**products, **new}, graph))
                    if new:
                        state["messages"].append(
                            ("info", f"New from the file: {', '.join(new)}. Check "
                             "their Product blocks; Save month registers them."))
            elif not usable:
                state["messages"].append(
                    ("error", "First add a Product block (with its materials), "
                     "so the numbers have something to belong to."))
            else:
                draft = found.draft
                wizard.demo_fill(draft, usable, event["source"], previous)
                push(g.graph_from_draft(draft, products, graph))
        elif kind == "layout" and previous:
            records = _records(workspace, user)
            draft = wizard.draft_from_record(previous)
            draft.update(period=period, production={
                c: None for c in draft["production"] if c in records},
                bought={}, left={}, sales=[])
            for key in ("total_kwh", "production_kwh", "fuel_quantity"):
                draft.pop(key, None)
            push(g.graph_from_draft(draft, records))

        outcome = outcome_of(state["graph"])
        if kind == "save" and outcome["report"] is not None and not outcome["demo"] \
                and not outcome["compiled"].blocked:
            for product in outcome["compiled"].new_products:
                if product.profile.product_code not in workspace.list_products(user):
                    workspace.save_product(user, product)
            workspace.save_monthly(user, outcome["record"])
            workspace.delete_draft(user, period)
            state["messages"].append(("success", f"{period} is saved."))
        _store(workspace, user, period, state["graph"], outcome)
        state["sync"] = state["graph"]["sync"]
    else:
        outcome = outcome_of(state["graph"])

    # "Saved" means the canvas shows exactly what is on disk.
    saved_now = (period in workspace.list_periods(user)
                 and _same(outcome["record"], workspace.get_monthly(user, period)))

    with note_col:
        st.caption("Data → Factors → Calculate → Results → Share. Add blocks, "
                   "wire them left to right, and red blocks tell you what disagrees.")
    # One fixed slot: a message that comes and goes would move the canvas and
    # make the browser rebuild it, losing the undo history.
    with st.container():
        for level, message in state["messages"]:
            getattr(st, level)(message)

    _component(
        graph=state["graph"], graph_version=state["version"],
        history_key=f"{period}:{state['history']}",
        registry=_registry(workspace, user, factors, vocab, period),
        result=_result(outcome, factors, state["rev"], saved_now),
        has_previous=wizard.previous_record(workspace, user, period) is not None,
        key="cv_canvas", default=None)

    _share(outcome, saved_now, workspace, user, factors, vocab, period)

    if month_delete.render(workspace, user, period, "cv"):
        # Keep the version counting up: the browser still holds an action made
        # on the deleted blocks, and it must not be taken as a new one.
        state["graph"] = g.empty_graph()
        state["version"] += 1
        state["history"] = state["version"]
        state["sync"] = g.fingerprint(_stored(workspace, user, period))
        state["messages"] = []
        st.rerun()


def _share(outcome, saved_now, workspace, user, factors, vocab, period) -> None:
    report = outcome["report"]
    draft = outcome["compiled"].draft
    records = _records(workspace, user)
    with st.expander("Downloads and links"):
        usable = wizard.usable_products(workspace, user, period)
        if usable:
            st.download_button(
                "Excel template for the File block",
                data=wizard.template_xlsx(
                    {"period": period, "country": draft.get("country")}, usable),
                file_name=f"CarbonLitmus_{period}.xlsx")
        if saved_now and report is not None:
            for buyer in report.buyers():
                st.download_button(
                    f"Statement for {buyer} (PDF)",
                    # Built on click: a PDF takes seconds to make.
                    data=lambda b=buyer: buyer_report_pdf(buyer_view(report, b)),
                    file_name=f"CarbonLitmus_{buyer}_{period}.pdf".replace(" ", "_"),
                    mime="application/pdf", key=f"cv_pdf:{buyer}")
            st.download_button(
                "Your own full report (PDF)", data=lambda: supplier_report_pdf(report),
                file_name=f"CarbonLitmus_report_{period}.pdf", mime="application/pdf")
            st.page_link("pages/6_Monthly_Report.py", label="Open the full report")
        else:
            st.caption("PDF statements appear here once the month is saved.")
        if records:
            st.page_link("pages/7_Carbon_Link.py", label="Carbon Link")
        st.page_link("pages/11_Table_Entry.py", label="Edit as a table")
        st.page_link("pages/13_Emission_Factors.py", label="Change an emission factor")
        st.caption("Transport, packaging, waste, use and end of life are under "
                   "Life cycle at the top of this page.")
