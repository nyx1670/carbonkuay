"""
Machine-state energy modelling for a production line -- the step BEFORE EQ-01.

WHY THIS MODULE EXISTS
----------------------
EQ-01 is A x EF: it needs an activity quantity (kWh) to multiply. For a
machining line nobody hands you that number. You either meter it, or you
derive it from machine times and powers. This module derives it, and then
hands the kWh to engine.calculate_activity_emission so the x EF step and
the audit lineage stay in exactly one place.

SOURCE
------
Implements the method in "คู่มือคำนวณพลังงานและคาร์บอนของสายการผลิต CNC
สองเครื่อง" (Carbon Litmus x Uni Machine, Pilot 01, 13 Oct 2026), sections
3-7. The guide's worked example is reproduced verbatim in
tests/test_process_energy.py, so a regression here fails loudly.

DESIGN RULES (same family as engine.py: refuse rather than guess)
-----------------------------------------------------------------
1. METERED BEATS MODELLED. The guide is explicit -- "ถ้ามีมิเตอร์ให้ใช้
   วิธีนี้เป็นหลัก". Every result carries `basis` so a modelled figure can
   never be mistaken for a measured one downstream.
2. DIVIDE BY GOOD PARTS, NEVER TOTAL PARTS. Scrap consumed electricity but
   cannot be sold. good_parts <= 0 raises, matching
   engine.calculate_product_intensity.
3. NON-CUTTING IS A SUBSET, NOT AN ADDEND. `non_cutting_subtotal_kwh` is
   already inside each machine's total. The guide warns about exactly this
   double-count; the field name and docstring say so, and the invariant is
   tested.
4. ASSUMED INPUTS STAY VISIBLE. Every MachineSpec field carries a
   Provenance, and LineEnergy.assumed_inputs lists what was assumed -- the
   same discipline as uncertainty.propagate_activity_lines reporting
   assumed_cv_lines. The guide's own numbers are ALL teaching assumptions;
   this is what stops them being presented as measurements.
5. MASS BALANCE MUST CLOSE. It raises rather than normalising, matching
   engine.check_conservation.

NOT IN SCOPE HERE
-----------------
No emission factor lives in this module, deliberately. The guide's 0.50
kgCO2e/kWh is a demonstration value and must not become a default that
looks real. Callers pass an EmissionFactor to the engine themselves.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from .engine import ValidationError, _require_finite
from .types import ActivityLine, Scope

__all__ = [
    "EnergyBasis",
    "Provenance",
    "MachineSpec",
    "MachineCycleEnergy",
    "LineEnergy",
    "MassBalance",
    "MassBalanceError",
    "InfeasibleScheduleError",
    "MINUTES_PER_HOUR",
    "energy_from_power_time",
    "cycle_time_minutes",
    "throughput_per_hour",
    "operator_busy_minutes",
    "model_line_energy",
    "metered_line_energy",
    "to_activity_line",
    "mass_balance",
    "idle_power_sensitivity",
    "cutting_power_reduction",
]

MINUTES_PER_HOUR = 60.0

# Mass balance closes to within this many kg before we call it broken.
# Scales are not infinitely precise; 1 gram is tighter than any shop scale.
DEFAULT_MASS_TOLERANCE_KG = 1e-3


class EnergyBasis(str, Enum):
    """How an energy figure was obtained. METERED is always preferable."""

    METERED = "METERED"
    MODELLED = "MODELLED"


class Provenance(str, Enum):
    """Where a single input value came from.

    MANUFACTURER is deliberately distinct from MEASURED: the guide is blunt
    that a spindle motor rating is a capability of one part of the machine,
    not the average draw a meter would read (section 3, "ทำไมใช้กำลัง
    มอเตอร์จากโบรชัวร์แทนไม่ได้").
    """

    MEASURED = "MEASURED"
    MANUFACTURER = "MANUFACTURER"
    ASSUMED = "ASSUMED"


class MassBalanceError(ValidationError):
    """Input mass does not equal product + chips + declared losses."""


class InfeasibleScheduleError(ValidationError):
    """The operator cannot complete every changeover within one cycle."""


@dataclass(frozen=True)
class MachineSpec:
    """One machine's behaviour over one part.

    `changeover_minutes` is the time THIS machine is stopped for unload and
    load. It sets the cycle time together with cutting_minutes; it is not
    the same as the machine's total non-cutting time, which also includes
    waiting for the line (see MachineCycleEnergy.non_cutting_minutes).

    `meter_point` matters for double-counting: if a pump or controller is
    already inside this machine's measured draw, it must not be added again
    as a separate activity line. Recording the meter point is how that stays
    checkable (guide section 1, "ถ้าอุปกรณ์เหล่านี้รวมอยู่ในกำลังไฟเครื่อง
    แล้ว ห้ามบวกซ้ำ").
    """

    machine_id: str
    cutting_minutes: float
    cutting_power_kw: float
    idle_power_kw: float
    changeover_minutes: float = 0.0
    model: str = "UNSPECIFIED"
    meter_point: str = "UNSPECIFIED"
    # ASSUMPTION: provenance defaults to ASSUMED, not MEASURED. A caller who
    # has actually metered something has to say so. The safe default is the
    # one that understates confidence.
    cutting_time_provenance: Provenance = Provenance.ASSUMED
    cutting_power_provenance: Provenance = Provenance.ASSUMED
    idle_power_provenance: Provenance = Provenance.ASSUMED

    def __post_init__(self) -> None:
        _require_finite(self.cutting_minutes, f"{self.machine_id}.cutting_minutes")
        _require_finite(self.cutting_power_kw, f"{self.machine_id}.cutting_power_kw")
        _require_finite(self.idle_power_kw, f"{self.machine_id}.idle_power_kw")
        _require_finite(self.changeover_minutes, f"{self.machine_id}.changeover_minutes")
        if not str(self.machine_id).strip():
            raise ValidationError("machine_id must be a non-empty string")

    @property
    def occupancy_minutes(self) -> float:
        """How often this machine can start the next part: cut + changeover."""
        return self.cutting_minutes + self.changeover_minutes


@dataclass(frozen=True)
class MachineCycleEnergy:
    """One machine's energy over one full cycle.

    `non_cutting_minutes` is cycle_minutes - cutting_minutes: every machine
    is accounted for the WHOLE cycle, so changeover and waiting are both
    covered and nothing falls between the machines.
    """

    machine_id: str
    cutting_minutes: float
    non_cutting_minutes: float
    cutting_kwh: float
    non_cutting_kwh: float
    total_kwh: float
    share_of_line: float  # fraction of line total, 0..1


@dataclass(frozen=True)
class LineEnergy:
    """Energy per good part for the whole line.

    non_cutting_subtotal_kwh IS ALREADY INCLUDED in each machine's
    total_kwh and in energy_per_good_part_kwh. It is reported separately
    only so a hotspot view can show it. Adding it to the per-machine totals
    double-counts -- the guide flags this explicitly in section 6.
    """

    basis: EnergyBasis
    energy_per_good_part_kwh: float
    per_machine: tuple[MachineCycleEnergy, ...] = ()
    cycle_minutes: float | None = None
    throughput_parts_per_hour: float | None = None
    non_cutting_subtotal_kwh: float = 0.0
    good_parts: float | None = None
    assumed_inputs: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    @property
    def is_measured(self) -> bool:
        return self.basis is EnergyBasis.METERED


@dataclass(frozen=True)
class MassBalance:
    """Section 7. Yield here is MATERIAL yield (mass out / mass in).

    It is NOT the good-part rate (good parts / parts produced). The guide
    separates these deliberately because they are easy to confuse and mean
    different things.
    """

    input_kg: float
    product_kg: float
    chips_by_step_kg: tuple[float, ...]
    other_losses_kg: float
    total_chips_kg: float
    material_yield_percent: float


# ---------------------------------------------------------------------------
# Section 3 -- time to energy
# ---------------------------------------------------------------------------

def energy_from_power_time(power_kw: float, minutes: float) -> float:
    """E = P x t, with the minute->hour conversion done here so callers
    cannot forget it.

    The guide's step 3 exists because 8 kW x 12 min = 96 is the single most
    common error in this calculation: 12 is minutes, not hours.
    """
    p = _require_finite(power_kw, "power_kw")
    m = _require_finite(minutes, "minutes")
    return p * (m / MINUTES_PER_HOUR)


# ---------------------------------------------------------------------------
# Section 4 -- schedule and throughput
# ---------------------------------------------------------------------------

def cycle_time_minutes(machines: list[MachineSpec] | tuple[MachineSpec, ...]) -> float:
    """T = max over machines of (cutting + changeover).

    The bottleneck machine sets the pace of the line. Machines run
    concurrently on DIFFERENT parts, which is why this is a max and not a
    sum -- but each part still passes through every machine, which is why
    the ENERGY in model_line_energy is a sum.
    """
    if not machines:
        raise ValidationError("cycle_time_minutes needs at least one machine")
    t = max(m.occupancy_minutes for m in machines)
    if t <= 0:
        raise ValidationError(f"cycle time must be > 0, got {t!r}")
    return t


def throughput_per_hour(cycle_minutes: float) -> float:
    """Parts per hour in steady state: 60 / T.

    This is the continuous-running rate after the line has filled, not the
    number of parts finished in the first hour (guide section 4).
    """
    t = _require_finite(cycle_minutes, "cycle_minutes")
    if t <= 0:
        raise ValidationError(f"cycle_minutes must be > 0, got {t!r}")
    return MINUTES_PER_HOUR / t


def operator_busy_minutes(
    machines: list[MachineSpec] | tuple[MachineSpec, ...],
) -> float:
    """Total minutes one operator must spend on changeovers per cycle.

    The guide spends all of section 5 proving a single operator can keep up.
    If this exceeds the cycle time, the line cannot actually run at the
    modelled throughput and the energy-per-part figure is optimistic.
    """
    return sum(m.changeover_minutes for m in machines)


# ---------------------------------------------------------------------------
# Sections 5-6 -- line energy per good part
# ---------------------------------------------------------------------------

def _collect_assumed(machines: tuple[MachineSpec, ...]) -> tuple[str, ...]:
    assumed: list[str] = []
    for m in machines:
        if m.cutting_time_provenance is Provenance.ASSUMED:
            assumed.append(f"{m.machine_id}.cutting_minutes")
        if m.cutting_power_provenance is Provenance.ASSUMED:
            assumed.append(f"{m.machine_id}.cutting_power_kw")
        if m.idle_power_provenance is Provenance.ASSUMED:
            assumed.append(f"{m.machine_id}.idle_power_kw")
    return tuple(assumed)


def model_line_energy(
    machines: list[MachineSpec] | tuple[MachineSpec, ...],
    cycle_minutes: float | None = None,
    *,
    require_feasible_operator: bool = True,
) -> LineEnergy:
    """Energy per good part, modelled from machine times and powers.

    This is the FALLBACK path. Use metered_line_energy whenever a meter
    reading exists.

    Each machine is accounted for the full cycle: cutting at cutting_power,
    and everything else (changeover plus waiting) at idle_power. That is why
    the two machines in the guide's example have different non-cutting times
    (2 and 6 minutes) despite identical 2-minute changeovers.

    Raises InfeasibleScheduleError when one operator cannot complete every
    changeover within a cycle; pass require_feasible_operator=False to model
    a line with more than one operator.
    """
    machines = tuple(machines)
    if not machines:
        raise ValidationError("model_line_energy needs at least one machine")

    ids = [m.machine_id for m in machines]
    if len(set(ids)) != len(ids):
        raise ValidationError(f"machine_id values must be unique, got {ids!r}")

    t_cycle = cycle_time_minutes(machines) if cycle_minutes is None else _require_finite(
        cycle_minutes, "cycle_minutes"
    )
    if t_cycle <= 0:
        raise ValidationError(f"cycle_minutes must be > 0, got {t_cycle!r}")

    notes: list[str] = []
    busy = operator_busy_minutes(machines)
    if busy > t_cycle:
        msg = (
            f"one operator needs {busy:g} min of changeover per {t_cycle:g} min "
            f"cycle; the line cannot run at this rate with a single operator"
        )
        if require_feasible_operator:
            raise InfeasibleScheduleError(msg)
        notes.append(msg)

    rows: list[dict] = []
    for m in machines:
        if m.cutting_minutes > t_cycle:
            raise ValidationError(
                f"{m.machine_id} cuts for {m.cutting_minutes:g} min, longer than "
                f"the {t_cycle:g} min cycle"
            )
        non_cutting = t_cycle - m.cutting_minutes
        cutting_kwh = energy_from_power_time(m.cutting_power_kw, m.cutting_minutes)
        non_cutting_kwh = energy_from_power_time(m.idle_power_kw, non_cutting)
        rows.append(
            {
                "machine_id": m.machine_id,
                "cutting_minutes": m.cutting_minutes,
                "non_cutting_minutes": non_cutting,
                "cutting_kwh": cutting_kwh,
                "non_cutting_kwh": non_cutting_kwh,
                "total_kwh": cutting_kwh + non_cutting_kwh,
            }
        )

    total = sum(r["total_kwh"] for r in rows)
    if total <= 0:
        raise ValidationError(
            "line energy is zero -- every machine draws no power in every state"
        )

    per_machine = tuple(
        MachineCycleEnergy(share_of_line=r["total_kwh"] / total, **r) for r in rows
    )

    return LineEnergy(
        basis=EnergyBasis.MODELLED,
        energy_per_good_part_kwh=total,
        per_machine=per_machine,
        cycle_minutes=t_cycle,
        throughput_parts_per_hour=throughput_per_hour(t_cycle),
        non_cutting_subtotal_kwh=sum(r["non_cutting_kwh"] for r in rows),
        assumed_inputs=_collect_assumed(machines),
        notes=tuple(notes),
    )


def metered_line_energy(
    kwh_by_machine: dict[str, float],
    good_parts: float,
    *,
    wip_balanced: bool = True,
    unmetered_loads_kwh: float = 0.0,
) -> LineEnergy:
    """Energy per good part from meter readings. THE PREFERRED PATH.

    E_per_good_part = (sum of metered kWh + unmetered loads) / good parts

    The measurement window must cover waiting and changeover, not just
    cutting, and the good-part count must come from the same window.

    `wip_balanced` records whether work-in-progress at the start and end of
    the window was equal. When it is not, energy spent on parts that did not
    finish distorts the per-part figure; the guide's remedy is a longer
    window. We record the caveat rather than silently correcting it.
    """
    if not kwh_by_machine:
        raise ValidationError("metered_line_energy needs at least one meter reading")

    g = _require_finite(good_parts, "good_parts")
    if g <= 0:
        raise ValidationError(
            f"good_parts must be > 0, got {g!r} -- energy per good part is "
            "undefined when nothing saleable was produced"
        )

    extra = _require_finite(unmetered_loads_kwh, "unmetered_loads_kwh")
    total_kwh = extra
    rows: list[dict] = []
    for machine_id, kwh in kwh_by_machine.items():
        v = _require_finite(kwh, f"kwh_by_machine[{machine_id!r}]")
        total_kwh += v
        rows.append({"machine_id": machine_id, "kwh": v})

    if total_kwh <= 0:
        raise ValidationError("total metered energy must be > 0")

    per_machine = tuple(
        MachineCycleEnergy(
            machine_id=r["machine_id"],
            cutting_minutes=float("nan"),
            non_cutting_minutes=float("nan"),
            cutting_kwh=float("nan"),
            non_cutting_kwh=float("nan"),
            total_kwh=r["kwh"] / g,
            share_of_line=r["kwh"] / total_kwh,
        )
        for r in rows
    )

    notes: list[str] = []
    if not wip_balanced:
        notes.append(
            "work-in-progress was not balanced across the measurement window; "
            "energy per part may be distorted -- use a longer window"
        )
    if extra:
        notes.append(f"includes {extra:g} kWh of separately allocated loads")

    return LineEnergy(
        basis=EnergyBasis.METERED,
        energy_per_good_part_kwh=total_kwh / g,
        per_machine=per_machine,
        good_parts=g,
        notes=tuple(notes),
    )


def to_activity_line(
    line_energy: LineEnergy,
    line_id: str,
    *,
    parts: float = 1.0,
    activity_type: str = "ELECTRICITY",
    scope: Scope = Scope.SCOPE_2_LOCATION,
    relative_cv: float | None = None,
) -> ActivityLine:
    """Hand the modelled or metered kWh to EQ-01.

    Deliberately returns an ActivityLine rather than calling
    calculate_activity_emission directly: picking the emission factor is the
    caller's job, so there is no way for a demonstration factor to sneak in
    here as a default.
    """
    n = _require_finite(parts, "parts")
    if n <= 0:
        raise ValidationError(f"parts must be > 0, got {n!r}")
    return ActivityLine(
        line_id=line_id,
        activity_type=activity_type,
        quantity=line_energy.energy_per_good_part_kwh * n,
        unit="kWh",
        scope=scope,
        relative_cv=relative_cv,
    )


# ---------------------------------------------------------------------------
# Section 7 -- mass balance
# ---------------------------------------------------------------------------

def mass_balance(
    input_kg: float,
    masses_after_each_step_kg: list[float] | tuple[float, ...],
    *,
    other_losses_kg: float = 0.0,
    tolerance_kg: float = DEFAULT_MASS_TOLERANCE_KG,
) -> MassBalance:
    """Input mass = product mass + chips + other losses.

    `masses_after_each_step_kg` is the weight after each machine, in order,
    so [0.94, 0.92] means 0.06 kg of chips at step 1 and 0.02 at step 2.

    Raises when mass increases at a step (nothing is added on a lathe) or
    when the balance does not close. Never normalises -- same rule as
    engine.check_conservation, because a balance that silently closes is a
    balance that teaches you nothing.
    """
    m_in = _require_finite(input_kg, "input_kg")
    if m_in <= 0:
        raise ValidationError(f"input_kg must be > 0, got {m_in!r}")
    if not masses_after_each_step_kg:
        raise ValidationError("mass_balance needs at least one post-step mass")

    losses = _require_finite(other_losses_kg, "other_losses_kg")

    chips: list[float] = []
    previous = m_in
    for i, raw in enumerate(masses_after_each_step_kg, start=1):
        current = _require_finite(raw, f"masses_after_each_step_kg[{i}]")
        delta = previous - current
        if delta < -tolerance_kg:
            raise MassBalanceError(
                f"mass increased at step {i} ({previous:g} -> {current:g} kg); "
                "no material is added in machining -- check the scale, or weigh "
                "the part clean and dry of coolant"
            )
        chips.append(max(delta, 0.0))
        previous = current

    product = previous
    total_chips = sum(chips)
    residual = m_in - (product + total_chips + losses)
    if abs(residual) > tolerance_kg:
        raise MassBalanceError(
            f"mass balance does not close: {m_in:g} kg in vs "
            f"{product + total_chips + losses:g} kg accounted for "
            f"(product {product:g} + chips {total_chips:g} + other {losses:g}); "
            f"residual {residual:g} kg"
        )

    return MassBalance(
        input_kg=m_in,
        product_kg=product,
        chips_by_step_kg=tuple(chips),
        other_losses_kg=losses,
        total_chips_kg=total_chips,
        material_yield_percent=(product / m_in) * 100.0,
    )


# ---------------------------------------------------------------------------
# Section 9 -- sensitivity, and section 6 step 10 -- reduction scenarios
# ---------------------------------------------------------------------------

def idle_power_sensitivity(
    machines: list[MachineSpec] | tuple[MachineSpec, ...],
    idle_power_values_kw: list[float] | tuple[float, ...],
    cycle_minutes: float | None = None,
) -> tuple[tuple[float, float], ...]:
    """Recompute energy per good part across candidate idle powers.

    Returns ((idle_kw, kwh_per_part), ...).

    This is a sensitivity test -- it tells you which input is worth the cost
    of measuring. It is NOT a confidence interval; uncertainty.py does that.
    """
    machines = tuple(machines)
    out: list[tuple[float, float]] = []
    for raw in idle_power_values_kw:
        p = _require_finite(raw, "idle_power_kw")
        variant = tuple(
            MachineSpec(
                machine_id=m.machine_id,
                cutting_minutes=m.cutting_minutes,
                cutting_power_kw=m.cutting_power_kw,
                idle_power_kw=p,
                changeover_minutes=m.changeover_minutes,
                model=m.model,
                meter_point=m.meter_point,
                cutting_time_provenance=m.cutting_time_provenance,
                cutting_power_provenance=m.cutting_power_provenance,
                idle_power_provenance=m.idle_power_provenance,
            )
            for m in machines
        )
        result = model_line_energy(
            variant, cycle_minutes, require_feasible_operator=False
        )
        out.append((p, result.energy_per_good_part_kwh))
    return tuple(out)


def cutting_power_reduction(
    machines: list[MachineSpec] | tuple[MachineSpec, ...],
    machine_id: str,
    new_cutting_power_kw: float,
    cycle_minutes: float | None = None,
) -> tuple[LineEnergy, float, float]:
    """Model one machine cutting at a lower average power.

    Returns (new_line_energy, kwh_saved_per_part, percent_saved).

    HOLDS TIME, QUALITY AND THROUGHPUT CONSTANT. In reality cutting more
    gently often takes longer or changes the surface finish, which would
    claw the saving back. The guide is explicit that this must be tested and
    measured before anyone claims the saving is real.
    """
    machines = tuple(machines)
    if machine_id not in {m.machine_id for m in machines}:
        raise ValidationError(f"no machine with id {machine_id!r}")

    p_new = _require_finite(new_cutting_power_kw, "new_cutting_power_kw")
    base = model_line_energy(machines, cycle_minutes, require_feasible_operator=False)

    variant = tuple(
        MachineSpec(
            machine_id=m.machine_id,
            cutting_minutes=m.cutting_minutes,
            cutting_power_kw=p_new if m.machine_id == machine_id else m.cutting_power_kw,
            idle_power_kw=m.idle_power_kw,
            changeover_minutes=m.changeover_minutes,
            model=m.model,
            meter_point=m.meter_point,
            cutting_time_provenance=m.cutting_time_provenance,
            cutting_power_provenance=m.cutting_power_provenance,
            idle_power_provenance=m.idle_power_provenance,
        )
        for m in machines
    )
    after = model_line_energy(variant, cycle_minutes, require_feasible_operator=False)

    saved = base.energy_per_good_part_kwh - after.energy_per_good_part_kwh
    percent = (saved / base.energy_per_good_part_kwh) * 100.0
    return after, saved, percent
