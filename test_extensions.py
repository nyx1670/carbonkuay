"""Changed factors, life-cycle stages, evidence files and the chart numbers."""

import os
from pathlib import Path

import pytest

import analytics
import evidence_store
import factors as factor_book
import lifecycle
import wizard
from data_import import load_factors, load_vocabularies
from monthly import build_monthly_report, buyer_view
from reports_pdf import buyer_report_pdf, supplier_report_pdf
from storage import MonthlyRecord, Workspace
from workspace_dataset import build_dataset

SHEET_PATH = Path(__file__).with_name("Carbon_Emission_Data_Sheet.xlsx")
SHEET = load_factors(SHEET_PATH)

STAGES = {
    "inbound": {"Truck": 500.0},
    "outbound": {"Ship": 2000.0},
    "packaging": {"Cardboard": 100.0},
    "waste": {"Liquid (coolant, oil)": 80.0},
    "use": {"Nuts": 0.001},
    "end_of_life": "Recycling",
}


@pytest.fixture
def ws(tmp_path):
    workspace = Workspace(tmp_path)
    workspace.save_product("u", wizard.new_product(
        "Nuts", "piece", {"Steel": 0.01}, 0.02, "Thailand", "2026-10"))
    for period in ("2026-10", "2026-11"):
        workspace.save_monthly("u", MonthlyRecord(
            period=period, country="Thailand", production={"Nuts": 100000},
            material_purchases={"Steel": [1100, 50]},
            total_electricity_kwh=3000, production_electricity_kwh=2100,
            fuel_type="Diesel", fuel_quantity=100, fuel_unit="L",
            sales=[{"product": "Nuts", "buyer": "Acme", "units_sold": 40000},
                   {"product": "Nuts", "buyer": "Zed", "units_sold": 60000}]))
    return workspace


def report(ws, period="2026-10"):
    return build_monthly_report(
        build_dataset(ws, "u", period, supplier_name="Co"),
        factor_book.factors_for(ws, "u", period, SHEET), "Co")


def change(ws, value, period, factor="MAT_STEEL"):
    factor_book.add_change(ws, "u", factor, value, period, "test source", "Co")


def steel_id():
    return SHEET.for_material("Steel").factor_id


def test_change_applies_from_its_month_only(ws):
    before = report(ws, "2026-10")
    later = report(ws, "2026-11")
    change(ws, SHEET.for_material("Steel").value * 2, "2026-11", steel_id())

    assert report(ws, "2026-10").audit_hash == before.audit_hash
    after = report(ws, "2026-11")
    assert after.total_kgco2e > later.total_kgco2e
    assert after.self_entered and after.factors_are_placeholder


def test_back_to_reference_restores_the_value(ws):
    reference = report(ws)
    change(ws, 9.0, "2026-10", steel_id())
    change(ws, None, "2026-10", steel_id())
    assert report(ws).total_kgco2e == reference.total_kgco2e


@pytest.mark.parametrize("value, source", [(0, "s"), (-1, "s"), (2.0, "  ")])
def test_bad_change_is_refused(ws, value, source):
    with pytest.raises(ValueError):
        factor_book.add_change(ws, "u", steel_id(), value, "2026-10", source, "Co")


def test_empty_lifecycle_changes_nothing(ws):
    before = report(ws)
    ws.save_lifecycle("u", "2026-10", lifecycle.clean(
        {"inbound": {"Truck": 0.0}, "end_of_life": "Not entered"}))
    after = report(ws)
    assert after.audit_hash == before.audit_hash
    assert after.life_cycle_total == after.total_kgco2e


def test_stages_are_added_beside_the_core_figures(ws):
    before = report(ws)
    ws.save_lifecycle("u", "2026-10", STAGES)
    after = report(ws)

    assert after.total_kgco2e == before.total_kgco2e
    assert after.by_scope() == before.by_scope()
    assert after.products["Nuts"].per_unit_kgco2e == before.products["Nuts"].per_unit_kgco2e
    assert after.audit_hash != before.audit_hash

    value = lambda fid: lifecycle.DEFAULTS[fid].value
    grid = SHEET.for_country_electricity("Thailand").value
    mass = 100000 * 0.01
    assert after.by_stage() == pytest.approx({
        "inbound": 500 * value("TRN_TRUCK"),
        "outbound": 2000 * value("TRN_SHIP"),
        "packaging": 100 * value("PKG_CARDBOARD"),
        "waste": 80 * value("WST_LIQUID"),
        "use": 100000 * 0.001 * grid,
        "end_of_life": mass * value("WST_RECYCLE"),
    })
    assert after.life_cycle_total == pytest.approx(
        after.total_kgco2e + sum(after.by_stage().values()))


def test_buyer_gets_only_their_share_of_stages(ws):
    ws.save_lifecycle("u", "2026-10", STAGES)
    change(ws, 9.0, "2026-10", steel_id())
    full = report(ws)
    acme, zed = buyer_view(full, "Acme"), buyer_view(full, "Zed")
    for stage, total in full.by_stage().items():
        assert acme.stages[stage] == pytest.approx(total * 0.4)
        assert zed.stages[stage] == pytest.approx(total * 0.6)
    assert "Zed" not in str(acme)
    assert buyer_report_pdf(acme).startswith(b"%PDF")
    assert supplier_report_pdf(full).startswith(b"%PDF")


def test_charts_add_up_to_the_report(ws):
    ws.save_lifecycle("u", "2026-10", STAGES)
    full = report(ws)
    total = lambda rows: sum(r["kgCO2e"] for r in rows)
    assert total(analytics.by_source(full)) == pytest.approx(full.life_cycle_total)
    assert total(analytics.trend_rows("2026-10", full)) == pytest.approx(
        full.life_cycle_total)
    grids = {c: SHEET.for_country_electricity(c).value
             for c in SHEET.country_electricity}
    own = [r for r in analytics.by_country(full, grids) if r["Yours"]]
    assert own[0]["kgCO2e"] == pytest.approx(full.total_kgco2e)


def test_evidence_round_trip_and_month_delete(ws):
    name = evidence_store.save(ws, "u", "2026-10", "bill ใบเสร็จ.pdf", b"%PDF-1.4 x")
    assert [i["name"] for i in evidence_store.listing(ws, "u", "2026-10")] == [name]
    assert evidence_store.read(ws, "u", "2026-10", name) == b"%PDF-1.4 x"
    ws.save_lifecycle("u", "2026-10", STAGES)
    ws.delete_monthly("u", "2026-10")
    assert evidence_store.listing(ws, "u", "2026-10") == []
    assert ws.get_lifecycle("u", "2026-10") == {}


@pytest.mark.parametrize("name, data", [
    ("virus.exe", b"MZ"), ("fake.pdf", b"not a pdf"), ("..", b"%PDF"),
])
def test_evidence_refuses_bad_files(ws, name, data):
    with pytest.raises(evidence_store.EvidenceError):
        evidence_store.save(ws, "u", "2026-10", name, data)


def test_evidence_stays_in_its_folder(ws):
    name = evidence_store.save(ws, "u", "2026-10", "../../escape.pdf", b"%PDF")
    assert name == "escape.pdf"
    assert (evidence_store.folder(ws, "u", "2026-10") / name).exists()


def test_marketplace_figure_ignores_own_factors_and_stages(ws):
    """Carbon Link builds with the raw sheet and shows per_unit_kgco2e."""
    def listed():
        r = build_monthly_report(
            build_dataset(ws, "u", "2026-10", supplier_name="Co"), SHEET, "Co")
        return r.products["Nuts"].per_unit_kgco2e

    before = listed()
    change(ws, 0.01, "2026-10", steel_id())
    ws.save_lifecycle("u", "2026-10", STAGES)
    assert listed() == before
    assert report(ws).products["Nuts"].per_unit_kgco2e < before


def test_same_file_name_keeps_both_bills(ws):
    first = evidence_store.save(ws, "u", "2026-10", "image.jpg", b"\xff\xd8\xff one")
    second = evidence_store.save(ws, "u", "2026-10", "image.jpg", b"\xff\xd8\xff two")
    again = evidence_store.save(ws, "u", "2026-10", "image.jpg", b"\xff\xd8\xff one")
    assert (first, second, again) == ("image.jpg", "image (2).jpg", "image.jpg")
    assert len(evidence_store.listing(ws, "u", "2026-10")) == 2


def test_each_user_has_their_own_folder(ws):
    folders = {evidence_store.folder(ws, user, "2026-10")
               for user in ("a.b", "a_b", "สมชาย", "สมหญิง", "..")}
    assert len(folders) == 5
    root = (ws.data_dir / "evidence").resolve()
    assert all(f.resolve().parent.parent == root for f in folders)


def test_mock_month_uploads_cleanly(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "make_mock", Path(__file__).parent / "docs" / "mock_production" / "make_mock.py")
    mock = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mock)

    workspace = Workspace(tmp_path)
    for code, (material, kg, kwh, _) in mock.PRODUCTS.items():
        workspace.save_product("u", wizard.new_product(
            code, "piece", {material: kg}, kwh, mock.COUNTRY, mock.PERIOD))
    products = wizard.usable_products(workspace, "u", mock.PERIOD)
    draft, errors = wizard.parse_upload(
        mock.XLSX.read_bytes(), mock.XLSX.name,
        wizard.new_draft(mock.PERIOD, None, mock.COUNTRY), products,
        wizard.countries(SHEET))
    assert errors == []
    record = wizard.to_record(draft, products)
    assert wizard.check_record(record, products) == []

    workspace.save_monthly("u", record)
    entries: dict = {}
    names = {"Transport in": "inbound", "Transport out": "outbound",
             "Packaging": "packaging", "Waste": "waste"}
    for section, box, value, *_ in mock.LIFE_CYCLE:
        if section == "End of life":
            entries["end_of_life"] = value
        else:
            entries.setdefault(names[section], {})[box] = value
    workspace.save_lifecycle("u", mock.PERIOD, lifecycle.clean(entries))
    out = build_monthly_report(
        build_dataset(workspace, "u", mock.PERIOD, supplier_name="Co"),
        factor_book.factors_for(workspace, "u", mock.PERIOD, SHEET), "Co")
    assert set(out.by_stage()) == {
        "inbound", "outbound", "packaging", "waste", "end_of_life"}
    print("MOCK", out.total_kgco2e, out.life_cycle_total, out.by_scope(), out.by_stage())


def test_saved_month_stays_saved_when_sales_reorder(ws):
    from dataclasses import replace

    from canvas_view import _same
    saved = ws.get_monthly("u", "2026-10")
    assert _same(replace(saved, sales=list(reversed(saved.sales))), saved)
    assert not _same(replace(saved, sales=saved.sales[:1]), saved)


# -- reading files and deleting months ----------------------------------------

def _mock():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "make_mock", Path(__file__).parent / "docs" / "mock_production" / "make_mock.py")
    mock = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mock)
    return mock


def _read(workspace, data, name="f.xlsx"):
    return wizard.read_file(
        data, name, workspace, "u", load_vocabularies(SHEET_PATH), "2026-12",
        "Japan", wizard.countries(SHEET))


def _csv(*rows):
    lines = ["section,item,buyer,value,unit"] + [",".join(r) for r in rows]
    return "\n".join(lines).encode("utf-8")


def test_mock_file_loads_without_setting_products_up(tmp_path):
    workspace = Workspace(tmp_path)
    workspace.save_product("u", wizard.new_product(
        "Bolts", "piece", {"Aluminum": 0.02}, 0.03, "Japan", "2026-10"))
    mock = _mock()
    draft, new, errors = _read(workspace, mock.XLSX.read_bytes())
    assert errors == []
    assert sorted(new) == ["Nuts", "Screws", "Washers"]
    assert draft["period"] == "2026-10" and draft["country"] == "Thailand"
    record = wizard.to_record(draft, new)
    assert wizard.check_record(record, new) == []
    assert workspace.list_products("u") == ["Bolts"]      # nothing saved yet


def test_file_never_changes_a_registered_recipe(tmp_path):
    workspace = Workspace(tmp_path)
    workspace.save_product("u", wizard.new_product(
        "Nuts", "piece", {"Steel": 0.5}, 0.03, "Japan", "2026-01"))
    draft, new, errors = _read(workspace, _mock().XLSX.read_bytes())
    assert draft is None and any("differs" in e for e in errors)


def test_unknown_products_give_one_message(tmp_path):
    data = _csv(("made", "Screws", "", "10", "piece"),
                ("bought", "Steel", "", "5", "kg"),
                ("sold", "Screws", "A", "1", "piece"))
    _, _, errors = _read(Workspace(tmp_path), data, "f.csv")
    assert len(errors) == 1 and errors[0].startswith("Screws: not set up")


@pytest.mark.parametrize("row, word", [
    (("energy", "total", "", "97", "MWh"), "MWh"),
    (("energy", "total", "", '"10,5"', "kWh"), "not a number"),
    (("energy", "total", "", '"1.234,5"', "kWh"), "not a number"),
])
def test_values_that_would_be_misread_are_refused(tmp_path, row, word):
    _, _, errors = _read(Workspace(tmp_path), _csv(row), "f.csv")
    assert len(errors) == 1 and word in errors[0]


def test_fuel_unit_and_duplicates_are_refused(tmp_path):
    ws_ = Workspace(tmp_path)
    _, _, errors = _read(ws_, _csv(("fuel", "quantity", "", "5", "L"),
                                   ("fuel", "type", "", "Natural gas", "")), "f.csv")
    assert any("m3" in e for e in errors)
    _, _, errors = _read(ws_, _csv(("energy", "total", "", "5", "kWh"),
                                   ("energy", "total", "", "6", "kWh")), "f.csv")
    assert any("twice" in e for e in errors)
    draft, _, errors = _read(ws_, _csv(
        ("energy", "total", "", '"10,500"', ""),
        ("fuel", "quantity", "", "5", '"L, kg or m3"')), "f.csv")
    assert errors == [] and draft["total_kwh"] == 10500


def test_template_round_trips_with_its_recipes(tmp_path):
    workspace = Workspace(tmp_path)
    nuts = wizard.new_product("Nuts", "piece", {"Steel": 0.01}, 0.012,
                              "Japan", "2026-01")
    workspace.save_product("u", nuts)
    data = wizard.template_xlsx({"period": "2026-12", "country": "Japan"},
                                {"Nuts": nuts})
    assert wizard.read_recipes(data, "f.xlsx")[0]["Nuts"] == ({"Steel": 0.01}, 0.012)
    _, new, errors = _read(workspace, data)
    assert errors == [] and new == {}


def test_delete_month_removes_everything_and_only_that_month(ws):
    import evidence_store
    record = ws.get_monthly("u", "2026-10")
    from dataclasses import replace
    ws.save_monthly("u", replace(record, period="2026-11"))
    ws.save_draft("u", "2026-11", {"period": "2026-11"})
    ws.save_graph("u", "2026-11", {"nodes": [], "edges": []})
    ws.save_lifecycle("u", "2026-11", {"end_of_life": "Recycling"})
    evidence_store.save(ws, "u", "2026-11", "bill.pdf", b"%PDF-1")
    code = ws.list_products("u")[0]
    product = ws.get_product("u", code)
    product.review_status = "EVIDENCE_ATTACHED"
    ws.save_product("u", product)

    assert ws.delete_month("u", "2026-11") == [code]
    assert ws.list_periods("u") == ["2026-10"]
    assert ws.get_draft("u", "2026-11") is None
    assert ws.get_graph("u", "2026-11") is None
    assert ws.get_lifecycle("u", "2026-11") == {}
    assert evidence_store.listing(ws, "u", "2026-11") == []
    assert ws.get_monthly("u", "2026-10") == record
    assert code in ws.list_products("u")
    ws.delete_month("u", "2026-10")              # the only month
    ws.save_draft("u", "2027-01", {"period": "2027-01"})
    ws.delete_month("u", "2027-01")              # never saved
    assert ws.list_periods("u") == [] and ws.list_drafts("u") == []


def test_later_start_month_gives_one_usable_message(tmp_path):
    workspace = Workspace(tmp_path)
    workspace.save_product("u", wizard.new_product(
        "Nuts", "piece", {"Steel": 0.5}, 0.03, "Japan", "2026-11"))
    data = _csv(("month", "period", "", "2026-10", ""),
                ("made", "Nuts", "", "10", "piece"),
                ("bought", "Steel", "", "9", "kg"))
    _, _, errors = _read(workspace, data, "f.csv")
    assert len(errors) == 1 and "add it again" in errors[0]


@pytest.mark.skipif(os.name != "nt", reason="Windows locks open files")
def test_open_evidence_file_stops_the_whole_delete(ws):
    import evidence_store
    for name in ("a.pdf", "b.pdf"):
        evidence_store.save(ws, "u", "2026-11", name, b"%PDF-1" + name.encode())
    with open(evidence_store.folder(ws, "u", "2026-11") / "b.pdf", "rb"):
        with pytest.raises(OSError):
            ws.delete_month("u", "2026-11")
    assert len(evidence_store.listing(ws, "u", "2026-11")) == 2
    assert "2026-11" in ws.list_periods("u")


def test_flow_diagram_balances_and_escapes_names(ws):
    import flow_chart
    from dataclasses import replace
    record = ws.get_monthly("u", "2026-11")
    ws.save_monthly("u", replace(record, sales=[
        {"product": "Nuts", "buyer": "<script>x</script>", "units_sold": 30000}]))
    ws.save_lifecycle("u", "2026-11", {"end_of_life": "Recycling"})
    out = build_monthly_report(
        build_dataset(ws, "u", "2026-11", supplier_name="Co"), SHEET, "Co")
    nodes, links = flow_chart.build(out, ws.get_monthly("u", "2026-11"))
    for column in (flow_chart.SOURCE, flow_chart.SCOPE, flow_chart.TOTAL,
                   flow_chart.WHERE):
        assert sum(n["value"] for n in nodes if n["column"] == column) \
            == pytest.approx(out.life_cycle_total)
    drawing = flow_chart.svg(nodes, links)
    assert "<script>" not in drawing and "&lt;script&gt;" in drawing
