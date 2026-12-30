"""Tests for the guided monthly entry (wizard.py) and what it relies on."""

import io
from pathlib import Path

import pandas as pd
import pytest

import wizard
from data_import import load_factors
from monthly import buyer_view
from storage import MonthlyRecord, Workspace

SHEET = Path(__file__).parent / "Carbon_Emission_Data_Sheet.xlsx"
USER = "guest"


@pytest.fixture(scope="module")
def factors():
    return load_factors(SHEET)


@pytest.fixture
def workspace(tmp_path):
    ws = Workspace(tmp_path)
    ws.save_product(USER, wizard.new_product(
        "Nuts", "piece", {"Steel": 0.01}, 0.02, "Thailand", "2026-10"))
    return ws


def typed(period="2026-10"):
    draft = wizard.new_draft(period, None, "Thailand")
    for step, value in [("made:Nuts", 100000), ("bought:Steel", 1100),
                        ("left:Steel", 50), ("kwh_total", 3000),
                        ("kwh_production", 2100)]:
        wizard.set_answer(draft, step, value)
    draft["fuel_type"], draft["fuel_quantity"] = wizard.NO_FUEL, 0.0
    draft["sales"] = [{"product": "Nuts", "buyer": "Acme", "units_sold": 40000.0}]
    return draft


def products(ws, period="2026-10"):
    return wizard.usable_products(ws, USER, period)


def run(ws, record, factors):
    return wizard.preview(ws, USER, record, factors, "Guest",
                          products(ws, record.period))


def test_next_period_and_year_rollover():
    assert wizard.next_period(["2026-09", "2026-12"]) == "2027-01"
    import datetime as dt
    assert wizard.next_period([], dt.date(2027, 1, 5)) == "2026-12"


@pytest.mark.parametrize("count", [0, 1, 2])
def test_step_list_follows_products_made(count, tmp_path):
    ws = Workspace(tmp_path)
    for name, material in [("Nuts", "Steel"), ("Wires", "Copper")][:count]:
        ws.save_product(USER, wizard.new_product(
            name, "piece", {material: 0.01}, 0.02, "Thailand", "2026-10"))
    recipes = products(ws)
    draft = wizard.new_draft("2026-10", None, "Thailand")
    before = wizard.steps(draft, recipes)
    assert len([s for s in before if s.startswith("made:")]) == count
    assert not [s for s in before if s.startswith(("bought:", "buyers:"))]
    for name in recipes:
        wizard.set_answer(draft, f"made:{name}", 10)
    after = wizard.steps(draft, recipes)
    assert len([s for s in after if s.startswith("bought:")]) == count
    assert after[-4:] == ["factors", "review", "results", "share"]


def test_preview_equals_saved_report(workspace, factors):
    record = wizard.to_record(typed(), products(workspace))
    before, problems = run(workspace, record, factors)
    assert problems == []
    assert workspace.list_periods(USER) == []          # preview saved nothing
    workspace.save_monthly(USER, record)
    after, _ = run(workspace, workspace.get_monthly(USER, "2026-10"), factors)
    assert after.total_kgco2e == before.total_kgco2e
    assert after.audit_hash == before.audit_hash


@pytest.mark.parametrize("step, value, expected", [
    ("bought:Steel", 900, "bought:Steel"),
    ("bought:Steel", 5000, "bought:Steel"),
    ("left:Steel", 2000, "left:Steel"),
    ("kwh_production", 100, "kwh_production"),
    ("kwh_production", 9999, "kwh_production"),
])
def test_bad_answers_point_to_their_question(workspace, step, value, expected):
    draft = typed()
    wizard.set_answer(draft, step, value)
    recipes = products(workspace)
    found = wizard.check_record(wizard.to_record(draft, recipes), recipes)
    assert expected in [s for s, _ in found]
    assert not any("allow_under_consumption" in m for _, m in found)


def test_demo_values_are_tagged_until_replaced(workspace, factors):
    recipes = products(workspace)
    draft = wizard.new_draft("2026-10", None, "Thailand")
    wizard.demo_fill(draft, recipes, "meter", None)
    assert wizard.has_demo(draft, recipes)
    record = wizard.to_record(draft, recipes)
    assert run(workspace, record, factors)[1] == []    # can be previewed
    for step in list(draft["demo"]):
        wizard.set_answer(draft, step, wizard.answer(draft, step))
    assert not wizard.has_demo(draft, recipes)


def test_bill_photo_demo_can_be_previewed(workspace, factors):
    recipes = products(workspace)
    draft = wizard.new_draft("2026-10", None, "Thailand")
    wizard.demo_fill(draft, recipes, "photo", None)
    assert run(workspace, wizard.to_record(draft, recipes), factors)[1] == []
    assert wizard.has_demo(draft, recipes)


def test_upload_matches_typing(workspace):
    recipes = products(workspace)
    blank = wizard.new_draft("2026-10", None, "Thailand")
    frame = wizard.template_rows(blank, recipes).astype(str)
    values = {("made", "Nuts"): "100,000", ("bought", "Steel"): "1100",
              ("left_over", "Steel"): "50", ("energy", "total"): "3000",
              ("energy", "production_meter"): "2100", ("sold", "Nuts"): "40000"}
    for key, value in values.items():
        row = (frame.section == key[0]) & (frame["item"] == key[1])
        frame.loc[row, "value"] = value
    frame.loc[frame.section == "sold", "buyer"] = "Acme"
    csv = frame.to_csv(index=False).encode()
    xlsx = io.BytesIO()
    frame.to_excel(xlsx, index=False, engine="openpyxl")
    expected = wizard.to_record(typed(), recipes)
    for data, name in [(csv, "m.csv"), (xlsx.getvalue(), "m.xlsx")]:
        draft, errors = wizard.parse_upload(data, name, blank, recipes,
                                            ["Japan", "Thailand"])
        assert errors == []
        assert wizard.to_record(draft, recipes) == expected
        # The template's "None" for fuel must count as an answer.
        assert draft["fuel_type"] == wizard.NO_FUEL
        assert wizard.unanswered(draft, recipes) == []


def test_upload_errors_name_the_row(workspace):
    recipes = products(workspace)
    data = pd.DataFrame([["made", "Nuts", "", "lots", ""],
                         ["sold", "Nuts", "", "5", ""]],
                        columns=wizard.TEMPLATE_COLUMNS).to_csv(index=False).encode()
    draft, errors = wizard.parse_upload(
        data, "m.csv", wizard.new_draft("2026-10", None, "Thailand"),
        recipes, ["Thailand"])
    assert draft is None
    assert errors[0].startswith("Row 2") and errors[1].startswith("Row 3")


def test_drafts_are_not_months(workspace, tmp_path):
    workspace.save_draft(USER, "2026-11", typed("2026-11"))
    assert workspace.list_periods(USER) == []
    assert workspace.list_drafts(USER) == ["2026-11"]
    assert (tmp_path / "drafts.json").exists()
    workspace.delete_draft(USER, "2026-11")
    assert workspace.get_draft(USER, "2026-11") is None


def test_old_records_load_without_the_new_field():
    record = MonthlyRecord.from_dict({"period": "2026-01"})
    assert record.production_kwh_estimated is False


def test_estimated_electricity_reaches_the_buyer(workspace, factors):
    draft = typed()
    wizard.set_answer(draft, "kwh_production", None)
    record = wizard.to_record(draft, products(workspace))
    workspace.save_monthly(USER, record)
    report, problems = run(workspace, record, factors)
    assert problems == []
    assert report.overhead_electricity_kwh == pytest.approx(3000 - 2000)
    view = buyer_view(report, "Acme")
    assert view.electricity_estimated and "estimated" in view.boundary_note

    # A changed recipe is picked up: nothing stale was stored.
    nuts = workspace.get_product(USER, "Nuts")
    nuts.recipe_kwh_per_unit = 0.025
    workspace.save_product(USER, nuts)
    report, problems = run(workspace, record, factors)
    assert report.overhead_electricity_kwh == pytest.approx(3000 - 2500)

    nuts.recipe_kwh_per_unit = 0.04
    workspace.save_product(USER, nuts)
    assert run(workspace, record, factors)[1][0][0] == "kwh_total"


def test_later_product_does_not_break_an_older_month(workspace, factors):
    workspace.save_monthly(USER, wizard.to_record(typed(), products(workspace)))
    workspace.save_product(USER, wizard.new_product(
        "Wires", "kg", {"Copper": 1.0}, 0.1, "Thailand", "2026-11"))
    record = workspace.get_monthly(USER, "2026-10")
    assert run(workspace, record, factors)[1] == []


def test_saved_month_can_be_edited(workspace):
    recipes = products(workspace)
    record = wizard.to_record(typed(), recipes)
    draft = wizard.draft_from_record(record, recipes)
    assert wizard.to_record(draft, recipes) == record
    assert wizard.unanswered(draft, recipes) == []


def test_blank_answers_are_not_zeros(workspace):
    recipes = products(workspace)
    draft = typed()
    assert wizard.unanswered(draft, recipes) == []
    del draft["left"]["Steel"]
    assert [s for s, _ in wizard.unanswered(draft, recipes)] == ["left:Steel"]
    draft = typed()
    draft["fuel_type"] = "Diesel"          # carried over, quantity never given
    del draft["fuel_quantity"]
    assert [s for s, _ in wizard.unanswered(draft, recipes)] == ["fuel"]


def test_first_month_uses_the_products_country(workspace):
    allowed = ["Japan", "Thailand"]
    assert wizard.default_country(products(workspace), allowed) == "Thailand"
    assert wizard.default_country({}, allowed) == "Japan"
