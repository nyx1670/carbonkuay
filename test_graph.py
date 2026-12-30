"""Tests for the node canvas logic (graph.py)."""

import pytest

import canvas_view
import graph as g
import wizard
from storage import Workspace
from test_wizard import SHEET, USER, factors, products, typed, workspace  # noqa: F401

UNITS = {"Nuts": "piece", "Bolts": "piece"}


def evaluate(ws, graph, factors, period="2026-10"):
    return g.evaluate(graph, period, ws, USER, factors, UNITS, "Guest")


def built(ws):
    return g.graph_from_draft(typed(), products(ws))


def block(graph, kind):
    return next(n for n in graph["nodes"] if n["type"] == kind)


def messages(out):
    return " | ".join(m for _, m, b in out["compiled"].issues if b)


def test_same_numbers_give_the_same_report_as_the_guide(workspace, factors):
    out = evaluate(workspace, built(workspace), factors)
    assert messages(out) == ""
    record = wizard.to_record(typed(), products(workspace))
    report, _ = wizard.preview(workspace, USER, record, factors, "Guest",
                               products(workspace))
    assert out["record"] == record
    assert out["report"].audit_hash == report.audit_hash


def test_blank_canvas_says_what_to_add(workspace, factors):
    out = evaluate(workspace, g.empty_graph(), factors)
    assert out["report"] is None and "Footprint" in messages(out)


def test_new_product_previews_without_being_written(workspace, factors):
    draft = typed()
    draft["production"] = {"Bolts": 100000}
    draft["sales"] = []
    bolts = wizard.new_product("Bolts", "piece", {"Steel": 0.01}, 0.02,
                               "Thailand", "2026-10")
    out = evaluate(workspace, g.graph_from_draft(draft, {"Bolts": bolts}), factors)
    assert messages(out) == "" and out["report"] is not None
    assert [r.profile.product_code for r in out["compiled"].new_products] == ["Bolts"]
    assert workspace.list_products(USER) == ["Nuts"]


def test_unwired_block_is_ignored_and_flagged(workspace, factors):
    graph = built(workspace)
    graph["nodes"].append({"id": "x", "type": "material", "x": 0, "y": 0,
                           "data": {"material": "Copper", "bought": 5, "left": 0}})
    out = evaluate(workspace, graph, factors)
    assert out["report"] is not None
    assert ("x", False) in [(n, b) for n, _, b in out["compiled"].issues]


@pytest.mark.parametrize("bought", [1100, 1300])
def test_two_blocks_for_one_material_block_saving(workspace, factors, bought):
    graph = built(workspace)
    product = block(graph, "product")
    graph["nodes"].append({"id": "x", "type": "material", "x": 0, "y": 0, "data":
                           {**block(graph, "material")["data"], "bought": bought}})
    graph["edges"].append({"from": "x", "to": product["id"]})
    out = evaluate(workspace, graph, factors)
    assert out["record"] is None and "Two Steel blocks" in messages(out)


@pytest.mark.parametrize("kind, data, expected", [
    ("material", {"left": None}, "no answer"),
    ("material", {"left": 5000}, "left over"),
    ("production", {"made": None}, "none was made"),
    ("energy", {"no_meter": True}, "Clear one"),
    ("fuel", {"fuel": "", "quantity": 4}, "no fuel is chosen"),
    ("buyer", {"pieces": {"Nuts": 10**9}}, "sold but only"),
])
def test_contradictions_are_reported(workspace, factors, kind, data, expected):
    graph = built(workspace)
    block(graph, kind)["data"].update(data)
    out = evaluate(workspace, graph, factors)
    assert out["report"] is None and expected in messages(out)


def test_wrong_material_wired_to_a_registered_product(workspace, factors):
    graph = built(workspace)
    block(graph, "material")["data"]["material"] = "Copper"
    text = messages(evaluate(workspace, graph, factors))
    assert "uses Steel" in text and "does not use it" in text


def test_demo_values_stay_marked(workspace, factors):
    draft = wizard.new_draft("2026-10", None, "Thailand")
    wizard.demo_fill(draft, products(workspace), "meter", None)
    draft["fuel_type"] = wizard.NO_FUEL
    out = evaluate(workspace, g.graph_from_draft(draft, products(workspace)), factors)
    assert out["demo"] and out["report"] is not None


def test_positions_and_loose_blocks_survive_a_rebuild(workspace):
    graph = built(workspace)
    block(graph, "footprint").update(x=999, y=888)
    graph["nodes"].append({"id": "x", "type": "material", "x": 1, "y": 2,
                           "data": {"material": "Copper"}})
    again = g.graph_from_draft(typed(), products(workspace), graph)
    assert (block(again, "footprint")["x"], block(again, "footprint")["y"]) == (999, 888)
    assert any(n["data"].get("material") == "Copper" for n in again["nodes"])


def test_graphs_are_stored_apart(workspace, tmp_path):
    workspace.save_graph(USER, "2026-10", built(workspace))
    assert workspace.list_periods(USER) == []
    assert (tmp_path / "graphs.json").exists()
    assert Workspace(tmp_path).get_graph(USER, "2026-10")["nodes"]


def test_saved_month_still_matches_after_reload(workspace, factors):
    record = evaluate(workspace, built(workspace), factors)["record"]
    workspace.save_monthly(USER, record)
    stored = workspace.get_monthly(USER, record.period)
    fresh = evaluate(workspace, built(workspace), factors)["record"]
    assert fresh != stored                 # only the save timestamps differ
    assert canvas_view._same(fresh, stored)


def test_action_from_another_month_is_ignored():
    state = {"version": 2, "last_id": None}
    assert not canvas_view._is_new({"id": "a", "version": 1}, state)
    assert canvas_view._is_new({"id": "b", "version": 2}, state)
    assert not canvas_view._is_new(None, state)


def test_empty_month_assumes_the_factory_country(workspace, factors):
    out = evaluate(workspace, g.empty_graph(), factors, "2027-01")
    assert out["compiled"].draft["country"] == "Thailand"


def test_first_time_user_is_asked_for_the_country(tmp_path, factors):
    ws = Workspace(tmp_path)
    assert g.home_country(ws, USER, "2027-01", wizard.countries(factors)) == ""
    graph = g.empty_graph()
    graph["nodes"] += [
        {"id": "f", "type": "footprint", "x": 0, "y": 0, "data": {}},
        {"id": "e", "type": "energy", "x": 0, "y": 0, "data": {"country": ""}}]
    graph["edges"].append({"from": "e", "to": "f"})
    out = evaluate(ws, graph, factors, "2027-01")
    assert out["compiled"].draft["country"] == ""
    assert "Choose the country" in messages(out)


def test_canvas_notices_a_draft_written_elsewhere(workspace):
    workspace.save_draft(USER, "2026-10", typed())
    state = {"sync": g.fingerprint(canvas_view._stored(workspace, USER, "2026-10"))}
    assert not canvas_view._changed_elsewhere(workspace, USER, "2026-10", state)
    other = typed()
    other["total_kwh"] = 1
    workspace.save_draft(USER, "2026-10", other)
    assert canvas_view._changed_elsewhere(workspace, USER, "2026-10", state)
