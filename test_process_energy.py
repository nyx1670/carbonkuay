"""
Tests for carbon_math.process_energy and carbon_math.product.

THE FIXTURES ARE THE GUIDE'S OWN WORKED EXAMPLE
------------------------------------------------
Every expected value below is taken from "คู่มือคำนวณพลังงานและคาร์บอนของ
สายการผลิต CNC สองเครื่อง" (Carbon Litmus x Uni Machine, Pilot 01,
13 Oct 2026). If these pass, the code reproduces the document the team
reviewed, so a reviewer can argue about the METHOD instead of hunting for
arithmetic slips.

The guide's inputs are teaching assumptions, not measurements of the
factory. That is the point of test_every_guide_input_is_flagged_assumed.
"""

from __future__ import annotations

import math

import pytest

from carbon_math import EmissionFactor, Scope, calculate_activity_emission
from carbon_math.engine import ValidationError
from carbon_math.process_energy import (
    EnergyBasis,
    InfeasibleScheduleError,
    MachineSpec,
    MassBalanceError,
    Provenance,
    cutting_power_reduction,
    cycle_time_minutes,
    energy_from_power_time,
    idle_power_sensitivity,
    mass_balance,
    metered_line_energy,
    model_line_energy,
    operator_busy_minutes,
    throughput_per_hour,
    to_activity_line,
)
from carbon_math.product import (
    ELECTRICITY_ONLY_INCLUSIONS,
    GUIDE_DEFAULT_EXCLUSIONS,
    BoundaryError,
    ProductProfile,
)

# --- the guide's Pilot 01 line (section 2 assumptions table) ---------------

CNC1 = MachineSpec(
    machine_id="CNC1",
    cutting_minutes=12.0,
    cutting_power_kw=8.0,
    idle_power_kw=1.5,
    changeover_minutes=2.0,
    model="DMG MORI NLX 2500/700",
)
CNC2 = MachineSpec(
    machine_id="CNC2",
    cutting_minutes=8.0,
    cutting_power_kw=6.0,
    idle_power_kw=1.5,
    changeover_minutes=2.0,
    model="DMG MORI NLX 2500/700",
)
LINE = (CNC1, CNC2)

# The guide's demonstration factor. NOT a Thai grid value -- section 6 says
# so explicitly, and section 10 confirms the document contains no verified
# Thai EF at all.
DEMO_EF = EmissionFactor(
    factor_id="DEMO_ELECTRICITY",
    value=0.50,
    denominator_unit="kWh",
    version="0.0.0-demo",
    source="GUIDE DEMONSTRATION VALUE (not a national factor)",
)


# ===========================================================================
# Section 3 -- time to energy
# ===========================================================================

def test_energy_from_power_time_converts_minutes():
    # Guide step 2: E1 = 8 x (12/60) = 1.60, E2 = 6 x (8/60) = 0.80
    assert energy_from_power_time(8.0, 12.0) == pytest.approx(1.60)
    assert energy_from_power_time(6.0, 8.0) == pytest.approx(0.80)


def test_exercise_1_from_the_guide():
    # 5 kW for 9 minutes = 0.75 kWh
    assert energy_from_power_time(5.0, 9.0) == pytest.approx(0.75)


def test_minutes_are_not_treated_as_hours():
    """Guide step 3's warning: 8 x 12 = 96 kWh is the classic error."""
    assert energy_from_power_time(8.0, 12.0) != pytest.approx(96.0)


# ===========================================================================
# Section 4 -- schedule and throughput
# ===========================================================================

def test_cycle_time_is_the_bottleneck_not_the_sum():
    # max(12 + 2, 8 + 2) = 14, NOT 12 + 8 = 20
    assert cycle_time_minutes(LINE) == pytest.approx(14.0)


def test_throughput_matches_the_guide():
    assert throughput_per_hour(14.0) == pytest.approx(4.2857, abs=1e-4)


def test_one_operator_can_keep_up():
    # Section 5 proves this minute by minute: 2 + 2 = 4 min per 14 min cycle
    assert operator_busy_minutes(LINE) == pytest.approx(4.0)
    assert operator_busy_minutes(LINE) < cycle_time_minutes(LINE)


def test_infeasible_operator_schedule_raises():
    """Short cuts with long changeovers: the operator becomes the bottleneck.

    Cycle = max(1 + 10, 1 + 10) = 11 min, but one operator needs 20 min of
    changeover per cycle. The line cannot run at this rate.
    """
    a = MachineSpec("CNC1", 1.0, 8.0, 1.5, changeover_minutes=10.0)
    b = MachineSpec("CNC2", 1.0, 6.0, 1.5, changeover_minutes=10.0)
    with pytest.raises(InfeasibleScheduleError):
        model_line_energy((a, b))


def test_infeasible_schedule_can_be_modelled_with_more_operators():
    a = MachineSpec("CNC1", 1.0, 8.0, 1.5, changeover_minutes=10.0)
    b = MachineSpec("CNC2", 1.0, 6.0, 1.5, changeover_minutes=10.0)
    r = model_line_energy((a, b), require_feasible_operator=False)
    assert any("single operator" in n for n in r.notes)


# ===========================================================================
# Sections 5-6 -- energy per good part
# ===========================================================================

def test_line_energy_reproduces_the_guide():
    r = model_line_energy(LINE)
    assert r.energy_per_good_part_kwh == pytest.approx(2.60)
    assert r.cycle_minutes == pytest.approx(14.0)
    assert r.throughput_parts_per_hour == pytest.approx(4.2857, abs=1e-4)
    assert r.basis is EnergyBasis.MODELLED


def test_per_machine_totals_match_the_guide():
    by_id = {m.machine_id: m for m in model_line_energy(LINE).per_machine}
    assert by_id["CNC1"].total_kwh == pytest.approx(1.65)
    assert by_id["CNC2"].total_kwh == pytest.approx(0.95)
    # CNC2 waits: 14 - 8 = 6 non-cutting minutes despite a 2-minute changeover
    assert by_id["CNC2"].non_cutting_minutes == pytest.approx(6.0)
    assert by_id["CNC1"].non_cutting_minutes == pytest.approx(2.0)


def test_hotspot_shares_match_the_guide():
    by_id = {m.machine_id: m for m in model_line_energy(LINE).per_machine}
    assert by_id["CNC1"].share_of_line * 100 == pytest.approx(63.46, abs=0.01)
    assert by_id["CNC2"].share_of_line * 100 == pytest.approx(36.54, abs=0.01)


def test_non_cutting_is_a_subset_not_an_addend():
    """Guide section 6: 'ห้ามบวกแถวนี้เข้ากับ 1.65 และ 0.95 อีกครั้ง'.

    The subtotal must already be inside the per-machine totals, or a hotspot
    chart will double-count it.
    """
    r = model_line_energy(LINE)
    assert r.non_cutting_subtotal_kwh == pytest.approx(0.20)
    assert r.non_cutting_subtotal_kwh / r.energy_per_good_part_kwh * 100 == pytest.approx(
        7.69, abs=0.01
    )
    assert sum(m.total_kwh for m in r.per_machine) == pytest.approx(
        r.energy_per_good_part_kwh
    )


def test_hourly_cross_check():
    """Guide step 7: 2.60 x 60/14 = 11.14 kWh per hour of continuous running."""
    r = model_line_energy(LINE)
    hourly = r.energy_per_good_part_kwh * r.throughput_parts_per_hour
    assert hourly == pytest.approx(11.14, abs=0.01)


def test_cutting_longer_than_the_cycle_raises():
    with pytest.raises(ValidationError):
        model_line_energy(LINE, cycle_minutes=10.0)


def test_duplicate_machine_ids_raise():
    with pytest.raises(ValidationError):
        model_line_energy((CNC1, CNC1))


# ===========================================================================
# Provenance -- the guide's numbers are assumptions, and must look like it
# ===========================================================================

def test_every_guide_input_is_flagged_assumed():
    r = model_line_energy(LINE)
    assert set(r.assumed_inputs) == {
        "CNC1.cutting_minutes",
        "CNC1.cutting_power_kw",
        "CNC1.idle_power_kw",
        "CNC2.cutting_minutes",
        "CNC2.cutting_power_kw",
        "CNC2.idle_power_kw",
    }


def test_measured_inputs_drop_out_of_the_assumed_list():
    measured = MachineSpec(
        machine_id="CNC1",
        cutting_minutes=12.0,
        cutting_power_kw=8.0,
        idle_power_kw=1.5,
        changeover_minutes=2.0,
        cutting_time_provenance=Provenance.MEASURED,
        cutting_power_provenance=Provenance.MEASURED,
        idle_power_provenance=Provenance.MEASURED,
    )
    r = model_line_energy((measured, CNC2))
    assert not any(a.startswith("CNC1.") for a in r.assumed_inputs)


def test_manufacturer_data_is_not_counted_as_measured():
    """Section 3: a brochure spindle rating is not an average meter reading."""
    brochure = MachineSpec(
        machine_id="CNC1",
        cutting_minutes=12.0,
        cutting_power_kw=8.0,
        idle_power_kw=1.5,
        changeover_minutes=2.0,
        cutting_power_provenance=Provenance.MANUFACTURER,
    )
    assert brochure.cutting_power_provenance is not Provenance.MEASURED


# ===========================================================================
# Metered path -- the one the guide prefers
# ===========================================================================

def test_metered_reading_matches_the_guide():
    """Section 10: meters read 33.0 and 19.0 kWh over 20 good parts."""
    r = metered_line_energy({"CNC1": 33.0, "CNC2": 19.0}, good_parts=20)
    assert r.energy_per_good_part_kwh == pytest.approx(2.60)
    assert r.basis is EnergyBasis.METERED
    assert r.is_measured


def test_exercise_2_and_3_from_the_guide():
    r = metered_line_energy({"LINE": 156.0}, good_parts=60)
    assert r.energy_per_good_part_kwh == pytest.approx(2.60)
    line = to_activity_line(r, line_id="L1")
    e = calculate_activity_emission(line, DEMO_EF)
    assert e.emissions_kgco2e == pytest.approx(1.30)


def test_scrap_divides_by_good_parts_only():
    """Section 7: 260 kWh over 95 good parts out of 100 produced."""
    r = metered_line_energy({"LINE": 260.0}, good_parts=95)
    assert r.energy_per_good_part_kwh == pytest.approx(2.737, abs=0.001)
    e = calculate_activity_emission(to_activity_line(r, "L1"), DEMO_EF)
    assert e.emissions_kgco2e == pytest.approx(1.368, abs=0.001)
    # Dividing by all 100 parts would understate it
    assert r.energy_per_good_part_kwh > 260.0 / 100.0


def test_zero_good_parts_raises_rather_than_returning_zero():
    with pytest.raises(ValidationError):
        metered_line_energy({"LINE": 260.0}, good_parts=0)


def test_unbalanced_wip_is_recorded_not_silently_corrected():
    r = metered_line_energy({"LINE": 52.0}, good_parts=20, wip_balanced=False)
    assert r.energy_per_good_part_kwh == pytest.approx(2.60)
    assert any("work-in-progress" in n for n in r.notes)


# ===========================================================================
# EQ-01 handoff
# ===========================================================================

def test_modelled_energy_flows_into_eq01():
    r = model_line_energy(LINE)
    line = to_activity_line(r, line_id="CNC_LINE", scope=Scope.SCOPE_2_LOCATION)
    assert line.unit == "kWh"
    assert line.quantity == pytest.approx(2.60)
    e = calculate_activity_emission(line, DEMO_EF)
    assert e.emissions_kgco2e == pytest.approx(1.30)
    assert e.factor_id == "DEMO_ELECTRICITY"


def test_activity_line_scales_to_a_batch():
    r = model_line_energy(LINE)
    line = to_activity_line(r, line_id="CNC_LINE", parts=100)
    assert line.quantity == pytest.approx(260.0)


def test_no_emission_factor_is_hidden_in_this_module():
    """A demonstration factor must never become a silent default."""
    r = model_line_energy(LINE)
    assert not hasattr(r, "emission_factor")
    assert not hasattr(r, "kgco2e")


# ===========================================================================
# Section 7 -- mass balance
# ===========================================================================

def test_mass_balance_matches_the_guide():
    mb = mass_balance(1.00, [0.94, 0.92])
    assert mb.chips_by_step_kg[0] == pytest.approx(0.06)
    assert mb.chips_by_step_kg[1] == pytest.approx(0.02)
    assert mb.total_chips_kg == pytest.approx(0.08)
    assert mb.product_kg == pytest.approx(0.92)
    assert mb.material_yield_percent == pytest.approx(92.0)


def test_exercise_4_from_the_guide():
    mb = mass_balance(1.20, [0.90])
    assert mb.total_chips_kg == pytest.approx(0.30)
    assert mb.material_yield_percent == pytest.approx(75.0)


def test_mass_increase_raises():
    with pytest.raises(MassBalanceError):
        mass_balance(1.00, [1.05])


def test_unclosed_balance_raises_rather_than_normalizing():
    with pytest.raises(MassBalanceError):
        mass_balance(1.00, [0.92], other_losses_kg=0.50)


def test_material_yield_is_not_the_good_part_rate():
    """Guide section 7 separates these deliberately."""
    mb = mass_balance(1.00, [0.94, 0.92])
    good_part_rate = 95 / 100 * 100
    assert mb.material_yield_percent != pytest.approx(good_part_rate)


# ===========================================================================
# Section 9 -- sensitivity, and the reduction scenario
# ===========================================================================

def test_idle_power_sensitivity_matches_the_guide():
    rows = dict(idle_power_sensitivity(LINE, [0.5, 1.5, 3.0], cycle_minutes=14.0))
    assert rows[0.5] == pytest.approx(2.467, abs=0.001)
    assert rows[1.5] == pytest.approx(2.600, abs=0.001)
    assert rows[3.0] == pytest.approx(2.800, abs=0.001)


def test_cutting_power_reduction_matches_the_guide():
    """Step 10: CNC1 from 8 to 7.2 kW saves 0.16 kWh and 6.15% of the total."""
    after, saved, percent = cutting_power_reduction(LINE, "CNC1", 7.2)
    assert saved == pytest.approx(0.16)
    assert after.energy_per_good_part_kwh == pytest.approx(2.44)
    assert percent == pytest.approx(6.15, abs=0.01)


def test_reduction_on_unknown_machine_raises():
    with pytest.raises(ValidationError):
        cutting_power_reduction(LINE, "CNC9", 7.2)


# ===========================================================================
# ProductProfile -- boundary declaration
# ===========================================================================

def _pilot_profile(**overrides) -> ProductProfile:
    kwargs = dict(
        product_code="UNI-0001",
        good_part_criteria="passes dimensional inspection after CNC2",
        included=ELECTRICITY_ONLY_INCLUSIONS,
        excluded=GUIDE_DEFAULT_EXCLUSIONS,
        machines=LINE,
        reporting_period="2026-10",
    )
    kwargs.update(overrides)
    return ProductProfile(**kwargs)


def test_profile_accepts_a_declared_partial_boundary():
    p = _pilot_profile()
    assert not p.is_full_pcf
    assert p.result_label == "Partial footprint (declared boundary only)"


def test_undeclared_boundary_is_refused():
    with pytest.raises(BoundaryError):
        _pilot_profile(included=())


def test_silence_about_exclusions_is_refused():
    """The whole point: a partial figure cannot pass as a full PCF."""
    with pytest.raises(BoundaryError):
        _pilot_profile(excluded=(), declared_complete=False)


def test_claiming_completeness_while_listing_exclusions_is_refused():
    with pytest.raises(BoundaryError):
        _pilot_profile(declared_complete=True)


def test_complete_boundary_is_labelled_a_pcf():
    p = _pilot_profile(excluded=(), declared_complete=True)
    assert p.is_full_pcf
    assert p.result_label == "Product carbon footprint"


def test_good_part_criteria_is_required():
    with pytest.raises(BoundaryError):
        _pilot_profile(good_part_criteria="   ")


def test_boundary_statement_names_the_exclusions():
    text = _pilot_profile().boundary_statement()
    assert "Excluded" in text
    assert "Compressed air" in text
    assert "UNI-0001" in text
    # Placeholder factor provenance must be visible, not implied
    assert "PLACEHOLDER" in text


def test_shared_meter_point_is_surfaced():
    a = MachineSpec("CNC1", 12.0, 8.0, 1.5, 2.0, meter_point="MDB-3")
    b = MachineSpec("CNC2", 8.0, 6.0, 1.5, 2.0, meter_point="MDB-3")
    p = _pilot_profile(machines=(a, b))
    assert p.shared_meter_points() == ("MDB-3",)


def test_separate_meter_points_are_not_flagged():
    a = MachineSpec("CNC1", 12.0, 8.0, 1.5, 2.0, meter_point="MDB-3")
    b = MachineSpec("CNC2", 8.0, 6.0, 1.5, 2.0, meter_point="MDB-4")
    assert _pilot_profile(machines=(a, b)).shared_meter_points() == ()


# ===========================================================================
# End-to-end: the sentence the guide says is safe to put on a slide
# ===========================================================================

def test_pilot_01_slide_claim():
    """Section 9's approved slide text, recomputed from scratch."""
    r = model_line_energy(LINE)
    e = calculate_activity_emission(to_activity_line(r, "CNC_LINE"), DEMO_EF)
    assert r.energy_per_good_part_kwh == pytest.approx(2.60)
    assert e.emissions_kgco2e == pytest.approx(1.30)
    assert r.throughput_parts_per_hour == pytest.approx(4.29, abs=0.01)
    # ...and it is still an assumption-based, partial result
    assert r.assumed_inputs
    assert not _pilot_profile().is_full_pcf
