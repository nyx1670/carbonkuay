"""
Carbon Litmus — Carbon Footprint Management (guided monthly entry)

One question per screen, in five stages: Data, Factors, Calculate, Results,
Share. The rules live in wizard.py; this file only draws screens.

Widgets lose their value once they leave the screen, so every answer is
copied into a draft on Next, and the draft is saved to disk so a worker can
close the phone and carry on later.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import canvas_view
import lifecycle_view
import month_delete
import graph
import wizard
from data_import import load_factors, load_vocabularies
from factors import factors_for
from listings import open_listings_button
from monthly import buyer_view, build_monthly_report
from reports_pdf import buyer_report_pdf, supplier_report_pdf
from storage import StorageError, Workspace
from ui_auth import render_sidebar_account, require_login
from ui_common import inject_global_styles, render_navbar
from workspace_dataset import build_dataset

st.set_page_config(
    page_title="Carbon Litmus – Carbon Footprint Management",
    layout="wide",
    initial_sidebar_state="collapsed",
)

inject_global_styles(hide_sidebar=False)
render_navbar(active="Data Entry")

user = require_login()
render_sidebar_account()
company = st.session_state.get("auth_display_name", user)

FACTOR_SHEET = Path(__file__).resolve().parent.parent / "Carbon_Emission_Data_Sheet.xlsx"


@st.cache_data(show_spinner=False)
def _factors(mtime: float):
    return load_factors(FACTOR_SHEET)


@st.cache_data(show_spinner=False)
def _vocab(mtime: float):
    return load_vocabularies(FACTOR_SHEET)


sheet = _factors(FACTOR_SHEET.stat().st_mtime)
vocab = _vocab(FACTOR_SHEET.stat().st_mtime)
COUNTRIES = wizard.countries(sheet)
workspace = Workspace()


def factors_at(period: str):
    """The factors in force that month, including the supplier's changes."""
    return factors_for(workspace, user, period, sheet)


wz = st.session_state.setdefault("wz", {"screen": "start", "nonce": 0})

st.markdown(
    "<style>"
    ".st-key-wizard { max-width: 640px; margin: 0 auto; }"
    "@media screen and (max-width: 600px) { .st-key-wizard {"
    " width: calc(100vw - 32px); margin-left: 50%; transform: translateX(-50%); } }"
    ".st-key-wizard button, .st-key-wizard [data-testid='stPageLink'] a "
    "{ min-height: 52px; }"
    ".st-key-wizard .wz-bar { display: flex; gap: 4px; margin-bottom: 20px; }"
    ".st-key-wizard .wz-bar div { flex: 1; text-align: center; padding: 8px 2px;"
    " font-size: 13px; font-weight: 700; color: #B9C7D6;"
    " border-bottom: 4px solid rgba(255,255,255,0.18); }"
    ".st-key-wizard .wz-bar div.done { border-color: #0F7C54; }"
    ".st-key-wizard .wz-bar div.now { color: #FFFFFF; border-color: #6EDCA8; }"
    ".st-key-wizard .wz-q { font-size: 28px; font-weight: 700; line-height: 1.35;"
    " color: #FFFFFF; margin: 4px 0 8px 0; }"
    # Streamlit pulls the next element up by 1rem, which overlaps long titles.
    ".st-key-wizard [data-testid='stMarkdownContainer'] { margin-bottom: 0; }"
    ".st-key-wizard .wz-card { border: 1px solid rgba(110, 220, 168,0.3);"
    " padding: 14px 16px; margin-bottom: 8px; }"
    ".st-key-wizard .wz-card b { font-size: 18px; color: #FFFFFF; }"
    ".st-key-wizard .wz-card div { font-size: 16px; line-height: 1.6; }"
    "</style>",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def title(text: str) -> None:
    st.markdown(f"<div class='wz-q'>{text}</div>", unsafe_allow_html=True)


def bar(stage: str) -> None:
    at = wizard.STAGES.index(stage)
    cells = "".join(
        f"<div class='{'now' if i == at else 'done' if i < at else ''}'>{name}</div>"
        for i, name in enumerate(wizard.STAGES)
    )
    st.markdown(f"<div class='wz-bar'>{cells}</div>", unsafe_allow_html=True)


def show(screen: str) -> None:
    wz["screen"] = screen
    wz["nonce"] += 1
    wz.pop("confirm", None)
    st.rerun()


def persist() -> None:
    if wz.get("dirty"):
        period = wz["draft"]["period"]
        on_disk = graph.fingerprint(workspace.get_draft(user, period))
        if wz.get("synced") is not None and on_disk != wz["synced"]:
            # Someone edited this month elsewhere: reload, do not overwrite.
            wz.pop("dirty")
            wz["notice"] = f"{period} was changed on another screen. Open it again."
            show("start")
        wz["draft"]["step"] = wz["step"]
        workspace.save_draft(user, period, wz["draft"])
        wz["synced"] = graph.fingerprint(wz["draft"])


def goto(step: str, *, from_review: bool = False) -> None:
    wz["step"] = step
    wz["from_review"] = from_review
    persist()
    show("flow")


def products_now() -> dict:
    return wizard.usable_products(workspace, user, wz["draft"]["period"])


def open_draft(draft: dict, step: str, *, dirty: bool) -> None:
    wz["draft"], wz["dirty"] = draft, dirty
    wz["synced"] = graph.fingerprint(
        workspace.get_draft(user, draft["period"]))
    goto(step)


def fresh_draft(period: str) -> dict:
    previous = wizard.previous_record(workspace, user, period)
    usable = wizard.usable_products(workspace, user, period)
    return wizard.new_draft(period, previous,
                            wizard.default_country(usable, COUNTRIES))


def mass(kg: float) -> str:
    return f"{kg / 1000:,.1f} tCO₂e" if abs(kg) >= 1000 else f"{kg:,.0f} kgCO₂e"


def start_method(method: str, period: str) -> None:
    """Begin the chosen way of filling a month (products already exist)."""
    draft = fresh_draft(period)
    if method == "type":
        open_draft(draft, "country", dirty=False)
    wz["draft"], wz["dirty"] = draft, False
    wz["synced"] = graph.fingerprint(workspace.get_draft(user, period))
    show(method)


def choose(method: str, period: str) -> None:
    if method == "saved":
        record = workspace.get_monthly(user, period)
        products = wizard.usable_products(workspace, user, period)
        open_draft(wizard.draft_from_record(record, products), "review", dirty=False)
    elif method == "upload" or wizard.usable_products(workspace, user, period):
        start_method(method, period)        # a file can describe its products
    else:
        begin_setup(method)


def ask_or_choose(method: str, period: str, drafts: list[str]) -> None:
    """Never replace a worker's unfinished answers without asking."""
    if period in drafts:
        wz["pending"] = (method, period)
        show("start")
    choose(method, period)


# ---------------------------------------------------------------------------
# Start
# ---------------------------------------------------------------------------

def screen_start() -> None:
    bar("Data")
    title("Which month?")
    if wz.get("notice"):
        st.warning(wz.pop("notice"))
    saved = workspace.list_periods(user)
    drafts = workspace.list_drafts(user)
    default = wz.get("period") or (drafts[-1] if drafts else wizard.next_period(saved))
    period = st.text_input("Month (YYYY-MM)", value=default,
                           key=f"period:{wz['nonce']}").strip()
    if not wizard.valid_period(period):
        st.error("Write the month as YYYY-MM, for example 2026-11.")
        return
    wz["period"] = period

    month_delete.show_note()
    if month_delete.render(workspace, user, period, "wz"):
        wz.clear()
        wz.update(screen="start", nonce=0, period=period)
        st.rerun()

    canvas = workspace.get_graph(user, period)
    if canvas and canvas.get("new_products"):
        st.warning(f"{period} has new products added on the canvas "
                   f"({', '.join(canvas['new_products'])}). Finish it on a computer.")
        return

    pending = wz.get("pending")
    if pending and pending[1] == period:
        st.warning(f"You have unfinished answers for {period}. Replace them?")
        if st.button("Yes, replace them", type="primary", use_container_width=True):
            wz.pop("pending")
            workspace.delete_draft(user, period)
            choose(pending[0], period)
        if st.button("No, keep them", use_container_width=True):
            wz.pop("pending")
            show("start")
        return

    if period in drafts:
        if st.button("Continue where you stopped", type="primary",
                     use_container_width=True):
            draft = workspace.get_draft(user, period)
            open_draft(draft, draft.get("step", "country"), dirty=True)
        if st.button("Discard the unfinished answers", use_container_width=True):
            workspace.delete_draft(user, period)
            wz.pop("period", None)
            show("start")
    if period in saved:
        st.info(f"{period} is already saved. Saving again replaces it.")
        if st.button("See or change the saved answers", use_container_width=True):
            ask_or_choose("saved", period, drafts)

    usable = wizard.usable_products(workspace, user, period)
    if not usable:
        later = sorted({
            workspace.get_product(user, c).effective_from
            for c in workspace.list_products(user)
        })
        if later:
            st.warning(f"No product has a recipe in force for {period}. Yours "
                       f"start from {', '.join(later)}.")
        else:
            st.info("First time: tell us what you make. You only do this once.")

    title("How do you want to fill it in?")
    choices = [("type", "Answer questions"), ("upload", "Upload a file"),
               ("photo", "Photo of a bill (Demo)"), ("meter", "Meter or ERP (Demo)")]
    for method, label in choices:
        if st.button(label, use_container_width=True, key=f"m:{method}",
                     type="primary" if method == "type" and period not in drafts
                     else "secondary"):
            ask_or_choose(method, period, drafts)

    if usable:
        if st.button("Add another product", use_container_width=True):
            begin_setup("start")
        st.page_link("pages/11_Table_Entry.py", label="Edit as a table")


# ---------------------------------------------------------------------------
# First-time product setup
# ---------------------------------------------------------------------------

def begin_setup(then: str) -> None:
    wz["setup"] = {"at": 0, "then": then, "kg": {}}
    show("setup")


def screen_setup() -> None:
    setup = wz["setup"]
    ids = (["type", "materials"]
           + [f"kg:{m}" for m in setup.get("materials", [])]
           + ["kwh", "country", "from"])
    step = ids[setup["at"]]
    kind, _, material = step.partition(":")
    bar("Data")
    st.caption(f"New product · question {setup['at'] + 1} of {len(ids)}")
    key = f"s:{step}:{wz['nonce']}"

    with st.form(f"setup:{wz['nonce']}", border=False):
        if kind == "type":
            title("What do you make?")
            unused = [t for t in vocab.product_types
                      if t not in workspace.list_products(user)]
            value = st.selectbox("Product", unused, key=key)
        elif kind == "materials":
            title("What is it made of?")
            value = st.multiselect("Materials", vocab.materials,
                                   default=setup.get("materials", []), key=key)
        elif kind == "kg":
            title(f"How many kg of {material} go into one {setup['type']}?")
            value = st.number_input("kg per unit", min_value=0.0, format="%.4f",
                                    value=setup["kg"].get(material), key=key)
        elif kind == "kwh":
            title("How much electricity does one unit take?")
            value = st.number_input("kWh per unit", min_value=0.0, format="%.4f",
                                    value=setup.get("kwh"), key=key)
        elif kind == "country":
            title("Which country is it made in?")
            chosen = setup.get("country")
            value = st.selectbox(
                "Country", COUNTRIES, placeholder="Choose a country",
                index=COUNTRIES.index(chosen) if chosen else None, key=key)
        else:
            title("From which month is this true?")
            value = st.text_input("Month (YYYY-MM)", value=wz["period"], key=key)
        submitted = st.form_submit_button("Next", type="primary",
                                          use_container_width=True)

    if st.button("Back", use_container_width=True):
        if setup["at"] == 0:
            show("start")
        setup["at"] -= 1
        show("setup")

    if not submitted:
        return
    if not value or (kind == "from" and not wizard.valid_period(value.strip())):
        st.error("Please answer before going on.")
        return
    if kind == "kg":
        setup["kg"][material] = float(value)
    elif kind == "materials":
        setup["materials"] = list(value)
    elif kind == "from":
        unit = vocab.unit_for(setup["type"])
        workspace.save_product(user, wizard.new_product(
            setup["type"], unit,
            {m: setup["kg"][m] for m in setup["materials"]},
            setup["kwh"], setup["country"],
            value.strip()))
        usable = wizard.usable_products(workspace, user, wz["period"])
        if setup["then"] == "start" or not usable:
            show("start")
        start_method(setup["then"], wz["period"])
    else:
        setup[kind] = value
    setup["at"] += 1
    show("setup")


# ---------------------------------------------------------------------------
# Upload and demo connectors
# ---------------------------------------------------------------------------

def screen_upload() -> None:
    bar("Data")
    title("Upload this month's file")
    draft, products = wz["draft"], products_now()
    st.caption("1. Download the template. 2. Fill the value column. 3. Upload it. "
               "For a second buyer, copy the 'sold' line. Lines left empty are "
               "listed on the next screen for you to answer.")
    st.download_button("Download template (Excel)",
                       data=wizard.template_xlsx(draft, products),
                       file_name=f"CarbonLitmus_{draft['period']}.xlsx",
                       use_container_width=True)
    st.download_button("Download template (CSV)",
                       data=wizard.template_rows(draft, products).to_csv(index=False)
                       .encode("utf-8-sig"),
                       file_name=f"CarbonLitmus_{draft['period']}.csv",
                       mime="text/csv", use_container_width=True)
    uploaded = st.file_uploader("Filled template", type=["xlsx", "csv"],
                                key=f"up:{wz['nonce']}")
    if uploaded is not None:
        result, new, errors = wizard.read_file(
            uploaded.getvalue(), uploaded.name, workspace, user, vocab,
            draft["period"], draft["country"], COUNTRIES)
        for error in errors:
            st.error(error)
        if result and result["period"] in workspace.list_drafts(user):
            st.warning(f"Your unfinished answers for {result['period']} "
                       "will be replaced.")
        if result and result["period"] != draft["period"]:
            st.warning(f"The file is for {result['period']}, not {draft['period']}. "
                       "It will be filled in as the file's month.")
        if new:
            st.info("This file describes products you have not set up yet:\n\n"
                    + "\n".join(
                        f"- **{code}**: "
                        + ", ".join(f"{kg:g} kg {m}"
                                    for m, kg in r.recipe_materials.items())
                        + f", {r.recipe_kwh_per_unit:g} kWh per {r.production_unit}, "
                          f"{r.location}, from {r.effective_from}"
                        for code, r in new.items()))
        label = "Add these products and check my answers" if new else "Check my answers"
        ready = result and (
            new or wizard.usable_products(workspace, user, result["period"]))
        if ready and st.button(label, type="primary", use_container_width=True):
            for product in new.values():
                workspace.save_product(user, product)
            wz["period"] = result["period"]
            open_draft(result, "review", dirty=True)
    if not products:
        st.info("You have no product for this month yet. Upload a file with a "
                "'Recipes' sheet, or set one up here first.")
        if st.button("Set up a product", use_container_width=True):
            begin_setup("upload")
    if st.button("Back", use_container_width=True):
        show("start")


def screen_demo(source: str) -> None:
    bar("Data")
    title("Photo of a bill (Demo)" if source == "photo" else "Meter or ERP (Demo)")
    st.warning(
        "**This is a demonstration.** "
        + ("Your photo is not read, stored or sent anywhere. "
           if source == "photo" else
           "No meter or business system is connected. ")
        + "The numbers are invented from your recipes. You can preview results, "
        "but cannot save or share until you replace them with real ones."
    )
    ready = True
    if source == "photo":
        ready = st.file_uploader("Bill photo", type=["jpg", "jpeg", "png"],
                                 key=f"ph:{wz['nonce']}") is not None
    if st.button("Fill in demo values" if source == "photo" else "Connect (Demo)",
                 type="primary", use_container_width=True, disabled=not ready):
        draft = wz["draft"]
        previous = wizard.previous_record(workspace, user, draft["period"])
        wizard.demo_fill(draft, products_now(), source, previous)
        open_draft(draft, "review", dirty=True)
    if st.button("Back", use_container_width=True):
        show("start")


# ---------------------------------------------------------------------------
# The questions
# ---------------------------------------------------------------------------

def advance(order: list[str]) -> None:
    if wz.get("from_review"):
        goto("review")
    goto(order[order.index(wz["step"]) + 1])


def go_back(order: list[str]) -> None:
    if wz.get("from_review"):
        goto("review")
    at = order.index(wz["step"])
    if at == 0:
        show("start")
    goto(order[at - 1])


def screen_question(step: str, order: list[str], products: dict) -> None:
    draft = wz["draft"]
    kind, _, name = step.partition(":")
    previous = wizard.previous_record(workspace, user, draft["period"])
    last = wizard.previous_value(step, previous)
    is_demo = step in draft["demo"]
    current = None if is_demo else wizard.answer(draft, step)
    key = f"w:{step}:{wz['nonce']}"
    total = sum(1 for s in order if s not in ("factors", "review", "results", "share"))
    st.caption(f"{draft['period']} · question {order.index(step) + 1} of {total}")

    unit, help_text = "kWh", ""
    if kind == "made":
        unit = products[name].production_unit
        question = f"How many good {name} did you make?"
        help_text = "Good units only. Leave scrap out."
    elif kind in ("bought", "left"):
        unit = "kg"
        need = wizard.needed_kg(draft, products)[name]
        if kind == "bought":
            question = f"How much {name} was bought?"
            help_text = f"What you made needs at least {need:,.0f} kg."
        else:
            question = f"How much {name} is left over?"
            help_text = "Type 0 if none is left."
    elif kind == "kwh_total":
        question = "Total electricity on the bill?"
    elif kind == "kwh_production":
        question = "What does the production meter show?"
        help_text = (f"The products should use about "
                     f"{wizard.recipe_kwh(draft, products):,.0f} kWh.")
    elif kind == "fuel":
        question = "Did you burn any fuel on site?"
    else:
        question = "Where is the factory?"

    with st.form(f"q:{key}", border=False):
        title(question)
        if help_text:
            st.caption(help_text)
        if kind == "country":
            index = COUNTRIES.index(draft["country"]) if draft["country"] in COUNTRIES else None
            value = st.selectbox("Country", COUNTRIES, index=index, key=key,
                                 placeholder="Choose a country")
        elif kind == "fuel":
            options = [wizard.NO_FUEL] + list(wizard.FUEL_UNITS)
            chosen = draft.get("fuel_type")
            fuel = st.radio("Fuel", options, key=key + "t",
                            index=options.index(chosen) if chosen in options else 0)
            value = st.number_input(
                "Quantity (Diesel in L, LPG in kg, Natural gas in m3)",
                min_value=0.0, value=draft.get("fuel_quantity"), key=key)
        else:
            value = st.number_input(f"Amount ({unit})", min_value=0.0,
                                    value=current, key=key, placeholder="Type a number")
        if is_demo:
            st.caption(f"Demo value: {wizard.answer(draft, step):,.0f}. Type the "
                       "real number, or press Next to keep the demo one.")
        submitted = st.form_submit_button("Next", type="primary",
                                          use_container_width=True)

    if last is not None and (kind != "fuel" or last > 0):
        shown = f"{last:,.0f} " + (
            wizard.FUEL_UNITS.get(previous.fuel_type, "") if kind == "fuel" else unit)
        if st.button(f"Same as last month: {shown}", use_container_width=True):
            if kind == "fuel":
                draft["fuel_type"], draft["fuel_quantity"] = previous.fuel_type, last
            else:
                wizard.set_answer(draft, step, last)
            wz["dirty"] = True
            advance(wizard.steps(draft, products))
    if kind == "kwh_production":
        if st.button("We don't have a production meter", use_container_width=True):
            wizard.set_answer(draft, step, None)
            wz["dirty"] = True
            advance(order)
        if draft.get("no_submeter"):
            st.caption("Current answer: no production meter. It will be estimated "
                       "from your recipes and marked as an estimate.")
    if st.button("Back", use_container_width=True):
        go_back(order)

    if not submitted:
        return
    if kind == "country":
        if not value:
            st.error("Choose the country.")
            return
        wizard.set_answer(draft, step, value)
    elif kind == "fuel":
        if fuel != wizard.NO_FUEL and not value:
            st.error("Enter how much fuel was used.")
            return
        draft["fuel_type"] = fuel
        draft["fuel_quantity"] = float(value or 0) if fuel != wizard.NO_FUEL else 0.0
    elif value is None:
        keeps_old = is_demo or (kind == "kwh_production" and draft.get("no_submeter"))
        if not keeps_old:
            st.error("Type a number (0 is fine).")
            return
    else:
        if wizard.is_unusual(value, last) and wz.get("confirm") != (step, value):
            wz["confirm"] = (step, value)
            st.warning(f"That is very different from last month ({last:,.0f}). "
                       "Press Next again if it is correct.")
            return
        wizard.set_answer(draft, step, value)
    wz["dirty"] = True
    advance(wizard.steps(draft, products))


def screen_buyers(step: str, order: list[str], products: dict) -> None:
    draft = wz["draft"]
    code = step.partition(":")[2]
    unit = products[code].production_unit
    units = draft["production"][code]
    previous = wizard.previous_record(workspace, user, draft["period"])
    mine = [r for r in draft["sales"] if r["product"] == code]
    names = {r["buyer"] for r in mine}
    known = [r for r in (previous.sales if previous else [])
             if r.get("product") == code and r.get("buyer") not in names]

    st.caption(f"{draft['period']} · buyers are optional")
    title(f"Who bought your {code}?")
    st.caption(f"You made {units:,.0f}.")
    for index, row in enumerate(mine):
        if st.button(f"Remove {row['buyer']}: {row['units_sold']:,.0f} {unit}",
                     key=f"rm:{step}:{index}", use_container_width=True):
            draft["sales"].remove(row)
            wz["dirty"] = True
            goto(step, from_review=wz.get("from_review", False))

    with st.form(f"b:{step}:{wz['nonce']}", border=False):
        entries = []
        for index, row in enumerate(known):
            hint = f" (last month {row['units_sold']:,.0f})" if row.get("units_sold") else ""
            entries.append((row["buyer"], st.number_input(
                f"Pieces to {row['buyer']}{hint}", min_value=0.0, value=None,
                key=f"k:{step}:{index}:{wz['nonce']}")))
        new_name = st.text_input("Another buyer's name", key=f"n:{step}:{wz['nonce']}")
        new_units = st.number_input(f"How many ({unit})", min_value=0.0, value=None,
                                    key=f"u:{step}:{wz['nonce']}")
        submitted = st.form_submit_button("Next", type="primary",
                                          use_container_width=True)
        more = st.form_submit_button("Add one more buyer", use_container_width=True)
    if st.button("Back", use_container_width=True):
        go_back(order)

    if not (submitted or more):
        return
    if bool(new_name.strip()) != bool(new_units):
        st.error("Give both the buyer's name and how many.")
        return
    entries.append((new_name.strip(), new_units))
    for buyer, count in entries:
        if buyer and count:
            draft["sales"] = [r for r in draft["sales"]
                              if not (r["product"] == code and r["buyer"] == buyer)]
            draft["sales"].append({"product": code, "buyer": buyer,
                                   "units_sold": float(count)})
            wz["dirty"] = True
    if more:
        goto(step, from_review=wz.get("from_review", False))
    advance(order)


# ---------------------------------------------------------------------------
# Factors, review, results, share
# ---------------------------------------------------------------------------

def screen_factors(order: list[str], products: dict) -> None:
    draft = wz["draft"]
    title("Emission factors (chosen for you)")
    record = wizard.to_record(draft, products)
    used = [factors.for_material(m) for m in record.material_purchases]
    names = list(record.material_purchases)
    used.append(factors.for_country_electricity(record.country))
    names.append(f"Electricity ({record.country})")
    if record.fuel_quantity:
        used.append(factors.for_material(record.fuel_type))
        names.append(record.fuel_type)
    st.dataframe(pd.DataFrame([
        {"For": n, "kgCO₂e": f.value, "per": f.denominator_unit}
        for n, f in zip(names, used)
    ]), hide_index=True, use_container_width=True)
    if factors.all_placeholder:
        st.warning("These factors are placeholders or your own unverified "
                   "values. The result is an illustration, not a real or "
                   "verified footprint.")
    st.page_link("pages/13_Emission_Factors.py", label="Change a factor")
    if st.button("Next", type="primary", use_container_width=True):
        goto("review")
    if st.button("Back", use_container_width=True):
        goto(order[order.index("factors") - 1])


def describe(step: str, draft: dict, products: dict) -> tuple[str, str]:
    kind, _, name = step.partition(":")
    value = wizard.answer(draft, step)
    number = (f"{value:,.0f}" if isinstance(value, (int, float))
              else "not answered")
    if kind == "made":
        return f"{name} made", number
    if kind == "bought":
        return f"{name} bought (kg)", number
    if kind == "left":
        return f"{name} left over (kg)", number
    if kind == "kwh_total":
        return "Electricity on the bill (kWh)", number
    if kind == "kwh_production":
        if draft.get("no_submeter"):
            return ("Production electricity (kWh)",
                    f"estimated {wizard.recipe_kwh(draft, products):,.0f}, no meter")
        return "Production meter (kWh)", number
    if kind == "fuel":
        fuel = draft.get("fuel_type") or wizard.NO_FUEL
        if fuel == wizard.NO_FUEL:
            return "Fuel", "none"
        return "Fuel", f"{fuel}, {draft.get('fuel_quantity') or 0:,.0f} {wizard.FUEL_UNITS[fuel]}"
    if kind == "buyers":
        rows = [f"{r['buyer']} {r['units_sold']:,.0f}"
                for r in draft["sales"] if r["product"] == name]
        return f"{name} buyers", ", ".join(rows) or "none"
    return "Country", draft["country"]


def screen_review(order: list[str], products: dict) -> None:
    draft = wz["draft"]
    title(f"Check {draft['period']}")
    for step in order[:order.index("factors")]:
        label, text = describe(step, draft, products)
        if step in draft["demo"]:
            text += " (demo)"
        left, right = st.columns([3, 1])
        left.markdown(f"**{label}**  \n{text}")
        if right.button("Change", key=f"c:{step}", use_container_width=True):
            goto(step, from_review=True)

    record = wizard.to_record(draft, products)
    report, problems = wizard.preview(
        workspace, user, record, factors, company, products)
    demo = wizard.has_demo(draft, products)
    # A blank must be answered before a real save; a demo preview may skip it.
    blank = [] if demo else wizard.unanswered(draft, products)
    asked = {step for step, _ in blank}
    problems = blank + [p for p in problems if p[0] not in asked]
    for index, (step, message) in enumerate(problems):
        if step in order and step != "review":
            message = f"**{describe(step, draft, products)[0]}:** {message}"
        st.error(message)
        if step in order and step != "review":
            if st.button("Fix this", key=f"fix:{index}", use_container_width=True):
                goto(step, from_review=True)

    if demo:
        st.warning("Demo values are in this month. You can preview, not save.")
    if st.button("Preview results" if demo else "Calculate and save",
                 type="primary", use_container_width=True,
                 disabled=report is None or bool(blank)):
        if not demo:
            workspace.save_monthly(user, record)
            workspace.delete_draft(user, record.period)
            wz["dirty"] = False
        goto("results")
    if st.button("Back", use_container_width=True):
        goto("factors")
    st.page_link("pages/11_Table_Entry.py", label="Edit as a table")


def current_report(products: dict):
    record = wizard.to_record(wz["draft"], products)
    report, problems = wizard.preview(
        workspace, user, record, factors, company, products)
    if problems:
        goto("review")
    return report


def screen_results(products: dict) -> None:
    draft = wz["draft"]
    demo = wizard.has_demo(draft, products)
    report = current_report(products)
    title(f"{draft['period']}: {mass(report.total_kgco2e)}")
    st.caption("Materials, energy and fuel for the site, including overhead "
               "electricity.")
    if report.by_stage():
        st.metric("Life cycle, including the stages you entered",
                  mass(report.life_cycle_total))
    if demo:
        st.warning("**Preview with demo values.** Nothing was saved.")
    else:
        st.success("Saved.")
    if factors.all_placeholder:
        st.warning("Placeholder or unverified factors: an illustration, "
                   "not a real footprint.")
    if report.electricity_estimated:
        st.info("Production electricity is estimated (no production meter).")

    # Cards, not a table: a table hides columns on a phone.
    for p in report.products.values():
        st.markdown(
            f"<div class='wz-card'><b>{p.product_id}</b>"
            f"<div>{p.per_unit_kgco2e:.4f} kgCO₂e per {p.unit}</div>"
            f"<div>{p.units_produced:,.0f} made · {mass(p.total_kgco2e)}</div></div>",
            unsafe_allow_html=True)

    previous = wizard.previous_record(workspace, user, draft["period"])
    if previous:
        try:
            before = build_monthly_report(
                build_dataset(workspace, user, previous.period,
                              supplier_name=company),
                factors_at(previous.period), company)
        except (ValueError, StorageError):
            st.caption(f"{previous.period} cannot be calculated, so no comparison.")
        else:
            change = (report.total_kgco2e / before.total_kgco2e - 1) * 100
            st.metric(f"Change from {previous.period}", f"{change:+.1f}%")

    if demo:
        st.caption("Sharing is blocked until the demo values are replaced.")
    elif st.button("Next: share", type="primary", use_container_width=True):
        goto("share")
    if st.button("Back to my answers", use_container_width=True):
        goto("review")
    if not demo:
        st.page_link("pages/6_Monthly_Report.py", label="Open the full report")


def screen_share(products: dict) -> None:
    draft = wz["draft"]
    if wizard.has_demo(draft, products) or wz.get("dirty"):
        goto("review")
    report = current_report(products)
    title("Send it on")
    if not report.buyers():
        st.info("No buyers recorded for this month.")
    for buyer in report.buyers():
        st.download_button(
            f"Statement for {buyer} (PDF)",
            data=lambda b=buyer: buyer_report_pdf(buyer_view(report, b)),
            file_name=f"CarbonLitmus_{buyer}_{report.period}.pdf".replace(" ", "_"),
            mime="application/pdf", key=f"pdf:{buyer}", use_container_width=True)
    st.download_button(
        "Your own full report (PDF)", data=lambda: supplier_report_pdf(report),
        file_name=f"CarbonLitmus_report_{report.period}.pdf",
        mime="application/pdf", use_container_width=True)

    title("Carbon Link")
    for code, record in products.items():
        status = "listed" if record.listed_on_carbon_link else "not listed"
        st.markdown(f"**{code}**: {status}")
    st.caption("Listing is your choice. Change it under My listings.")
    open_listings_button()
    if st.button("Finish", type="primary", use_container_width=True):
        wz.clear()
        wz.update(screen="start", nonce=0)
        st.rerun()
    if st.button("Back", use_container_width=True):
        goto("results")


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

# Canvas on a computer, one question per screen on a phone. The switch is
# there because some tablets identify as computers.
phone = "Mobi" in st.context.headers.get("User-Agent", "")
view = st.radio("View", ["Canvas", "Step by step", "Life cycle"], horizontal=True,
                index=1 if phone else 0, key="view", label_visibility="collapsed")

if view == "Canvas":
    # Forget the guide's copy of the month, so it reloads what the canvas saves.
    st.session_state.pop("wz", None)
    canvas_view.render(user, company, workspace, factors_at, vocab)
    st.stop()

st.session_state.pop("cv", None)

if view == "Life cycle":
    lifecycle_view.render(user, company, workspace, factors_at)
    st.stop()

# The month being filled in decides which factors apply.
if wz.get("draft"):
    factors = factors_at(wz["draft"]["period"])

with st.container(key="wizard"):
    screen = wz["screen"]
    if screen == "start":
        screen_start()
    elif screen == "setup":
        screen_setup()
    elif screen == "upload":
        screen_upload()
    elif screen in ("photo", "meter"):
        screen_demo(screen)
    else:
        draft = wz["draft"]
        products = products_now()
        if not products:
            show("start")
        order = wizard.steps(draft, products)
        step = wz["step"] if wz["step"] in order else order[0]
        wz["step"] = step
        bar(wizard.stage_of(step))
        if step == "factors":
            screen_factors(order, products)
        elif step == "review":
            screen_review(order, products)
        elif step == "results":
            screen_results(products)
        elif step == "share":
            screen_share(products)
        elif step.startswith("buyers:"):
            screen_buyers(step, order, products)
        else:
            screen_question(step, order, products)

# A new screen starts at the top; without this a phone keeps the old scroll
# position and lands below the answer. The comment changes per screen, which
# is what makes the script run again.
components.html(
    "<script>const m = window.parent.document.querySelector('[data-testid=\"stMain\"]');"
    "if (m) m.scrollTo(0, 0); window.parent.scrollTo(0, 0);</script>"
    f"<!-- {wz['screen']} {wz.get('step')} {wz['nonce']} -->",
    height=0,
)
