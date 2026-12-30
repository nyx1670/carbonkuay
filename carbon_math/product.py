"""
Product and system-boundary declaration -- the step before any calculation.

WHY THIS EXISTS
---------------
Section 1 of the CNC guide is "กำหนดระบบก่อนกดเครื่องคิดเลข" -- define the
system before touching the calculator. Declared unit, good-part criteria
and boundary are not paperwork: without them a number means nothing and
cannot be compared with anything.

THE REAL REASON IT IS A DATACLASS AND NOT A UI CAPTION
------------------------------------------------------
The guide is blunt that an electricity-only result is NOT a product carbon
footprint:

    "ผลไฟฟ้านี้ยังไม่ใช่คาร์บอนฟุตพรินต์ครบวงจรของผลิตภัณฑ์"

A caption saying so can be dropped, forgotten, or cropped out of a
screenshot. A required field cannot. ProductProfile refuses to exist
without a declared boundary, so every downstream report can state its own
exclusions automatically and nobody can accidentally present a partial
figure as a full PCF.

This is the same principle as engine.MissingFactorError: the gap must stay
visible, not be filled in silently.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .engine import ValidationError
from .process_energy import MachineSpec
from .types import DEFAULT_REPORTING_PERIOD

__all__ = [
    "ProductProfile",
    "BoundaryError",
    "GUIDE_DEFAULT_EXCLUSIONS",
    "ELECTRICITY_ONLY_INCLUSIONS",
]


class BoundaryError(ValidationError):
    """The system boundary was not declared, or claims to be complete while
    listing exclusions."""


# The guide's own exclusion list (section 1, "ขอบเขตของผลตัวอย่าง"). Offered
# as a starting point for an electricity-only pilot -- NOT applied
# automatically, because an exclusion list copied without being read is
# exactly as bad as no list at all.
GUIDE_DEFAULT_EXCLUSIONS: tuple[str, ...] = (
    "Upstream metal production (cradle-to-gate of the raw billet)",
    "Compressed air from the central system",
    "Coolant and cutting fluid consumed",
    "Tooling (inserts, holders) consumed",
    "Inbound and outbound transport",
    "Waste treatment and scrap handling",
    "Facility lighting, HVAC and other site overheads",
    "Manufacture of the machines themselves (capital goods)",
)

ELECTRICITY_ONLY_INCLUSIONS: tuple[str, ...] = (
    "Electricity drawn by the listed machines while cutting",
    "Electricity drawn by the listed machines while not cutting "
    "(changeover, waiting, warm-up)",
    "Auxiliary equipment already inside the same metering point",
)


@dataclass(frozen=True)
class ProductProfile:
    """What is being measured, per what unit, within what boundary.

    `declared_complete` must be set True only when the boundary genuinely
    covers the full cradle-to-gate product footprint. Leaving it False with
    a populated `excluded` list is the honest state for a pilot, and it is
    what lets a report label itself a partial result.
    """

    product_code: str
    good_part_criteria: str
    included: tuple[str, ...]
    excluded: tuple[str, ...] = ()
    declared_unit: str = "1 good part"
    reporting_period: str = DEFAULT_REPORTING_PERIOD
    machines: tuple[MachineSpec, ...] = ()
    # Factor lineage. The guide requires source, year, unit, country, method
    # and page/link recorded for EVERY factor used (section 10). These
    # defaults mirror backend.FACTOR_SOURCE so a placeholder cannot quietly
    # read as a real TGO value.
    factor_source: str = "PLACEHOLDER (not TGO-sourced)"
    factor_year: str = "UNSPECIFIED"
    factor_version: str = "UNSPECIFIED"
    declared_complete: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        if not str(self.product_code).strip():
            raise BoundaryError("product_code must be a non-empty string")
        if not str(self.good_part_criteria).strip():
            raise BoundaryError(
                "good_part_criteria must be stated -- 'per good part' is "
                "meaningless until 'good' is defined"
            )
        if not self.included:
            raise BoundaryError(
                "included must list what the boundary covers; an undeclared "
                "boundary makes the result uninterpretable and incomparable"
            )
        if self.declared_complete and self.excluded:
            raise BoundaryError(
                "declared_complete=True contradicts a non-empty excluded list: "
                f"{list(self.excluded)!r}"
            )
        if not self.declared_complete and not self.excluded:
            raise BoundaryError(
                "either list what is excluded, or set declared_complete=True. "
                "Silence about exclusions is how a partial figure gets "
                "mistaken for a full product carbon footprint"
            )

        ids = [m.machine_id for m in self.machines]
        if len(set(ids)) != len(ids):
            raise BoundaryError(f"machine_id values must be unique, got {ids!r}")

    # -- derived views -----------------------------------------------------

    @property
    def is_full_pcf(self) -> bool:
        """True only for a complete cradle-to-gate boundary."""
        return self.declared_complete and not self.excluded

    @property
    def result_label(self) -> str:
        """What a report is allowed to call this number."""
        if self.is_full_pcf:
            return "Product carbon footprint"
        return "Partial footprint (declared boundary only)"

    def shared_meter_points(self) -> tuple[str, ...]:
        """Meter points serving more than one machine.

        A shared meter means the machines' readings cannot simply be added
        without checking what the meter actually covers -- the guide's
        "ห้ามบวกซ้ำ" warning. Returns the offending points so the UI can ask.
        """
        seen: dict[str, int] = {}
        for m in self.machines:
            if m.meter_point and m.meter_point != "UNSPECIFIED":
                seen[m.meter_point] = seen.get(m.meter_point, 0) + 1
        return tuple(sorted(p for p, n in seen.items() if n > 1))

    def boundary_statement(self) -> str:
        """Human-readable boundary, for the report footer and the PDF.

        Built from the declared fields so it can never drift out of step
        with what was actually calculated.
        """
        lines = [
            f"{self.result_label} for {self.product_code}",
            f"Declared unit: {self.declared_unit} "
            f"({self.good_part_criteria})",
            f"Reporting period: {self.reporting_period}",
            f"Emission factors: {self.factor_source} "
            f"(year {self.factor_year}, version {self.factor_version})",
            "",
            "Included:",
        ]
        lines += [f"  - {item}" for item in self.included]
        if self.excluded:
            lines += ["", "Excluded (NOT counted in this result):"]
            lines += [f"  - {item}" for item in self.excluded]
        if self.notes:
            lines += ["", "Notes:"]
            lines += [f"  - {note}" for note in self.notes]
        return "\n".join(lines)
