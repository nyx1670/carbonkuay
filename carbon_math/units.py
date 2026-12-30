"""
Unit normalization — the step that must happen BEFORE EQ-01 multiplies.

MATHEMATICAL_MODEL.md's opening section says "Activity units are converted
before multiplication", and EQ-01's validation rules say incompatible
dimensions and unknown cross-symbol conversions are rejected, while
"Exact-match custom units are allowed; implicit custom conversion is not."

That last rule is the important one and the reason this module exists
rather than a dict of conversion factors: the system must REFUSE to guess.
If an activity is in liters and the factor is priced per kg, we do not
silently apply a density — we raise. A wrong-but-plausible number is worse
than an error, because nobody downstream can tell it happened.
"""

from __future__ import annotations

import math

__all__ = [
    "IncompatibleUnitError",
    "UnknownUnitError",
    "convert",
    "same_dimension",
    "dimension_of",
]


class UnknownUnitError(ValueError):
    """A unit symbol that isn't in the registry at all."""


class IncompatibleUnitError(ValueError):
    """Two units that exist but measure different physical dimensions
    (e.g. liters -> kg), so no conversion can be inferred."""


# Each unit maps to (dimension, multiplier-to-base-unit-of-that-dimension).
# Base units: energy -> kWh, mass -> kg, volume -> L, distance -> km,
# tonne-km -> tkm, count -> unit.
#
# Deliberately small. Add entries as real factors need them rather than
# pre-loading everything -- an unused conversion is an untested conversion.
_REGISTRY: dict[str, tuple[str, float]] = {
    # energy
    "kWh": ("energy", 1.0),
    "MWh": ("energy", 1_000.0),
    "GJ": ("energy", 277.777_777_777_778),  # 1 GJ = 1e9 J / 3.6e6 J per kWh
    "MJ": ("energy", 0.277_777_777_777_778),
    # mass
    "kg": ("mass", 1.0),
    "t": ("mass", 1_000.0),
    "tonne": ("mass", 1_000.0),
    "g": ("mass", 0.001),
    # volume
    "L": ("volume", 1.0),
    "liter": ("volume", 1.0),
    "litre": ("volume", 1.0),
    "m3": ("volume", 1_000.0),
    # distance
    "km": ("distance", 1.0),
    "m": ("distance", 0.001),
    # freight
    "tkm": ("tonne_km", 1.0),
    # dimensionless counts
    "unit": ("count", 1.0),
    "piece": ("count", 1.0),
}


def dimension_of(unit: str) -> str:
    """The physical dimension a unit measures ('energy', 'mass', ...).

    Unregistered units are treated as *custom* units with their own
    private dimension, namespaced so two different custom units can never
    accidentally look compatible. This is what implements the spec's
    "exact-match custom units are allowed, implicit conversion is not":
    'widgets' converts to 'widgets' (factor 1.0) and to nothing else.
    """
    if unit in _REGISTRY:
        return _REGISTRY[unit][0]
    return f"custom:{unit}"


def same_dimension(unit_a: str, unit_b: str) -> bool:
    return dimension_of(unit_a) == dimension_of(unit_b)


def convert(value: float, from_unit: str, to_unit: str) -> float:
    """Convert `value` from one unit to another within the same dimension.

    Raises IncompatibleUnitError across dimensions (liters -> kg), and for
    two different custom units. Raises UnknownUnitError never on its own --
    unknown symbols become custom units -- but the name is exported because
    a future stricter mode may want it.
    """
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError(f"value must be numeric, got {type(value).__name__}")
    if not math.isfinite(value):
        raise ValueError(f"value must be finite, got {value!r}")

    if from_unit == to_unit:
        return float(value)

    if not same_dimension(from_unit, to_unit):
        raise IncompatibleUnitError(
            f"Cannot convert {from_unit!r} to {to_unit!r}: different dimensions "
            f"({dimension_of(from_unit)} vs {dimension_of(to_unit)}). "
            "Conversions are never inferred -- supply the activity in the "
            "factor's own denominator unit, or add an explicit conversion."
        )

    # Same custom dimension but different symbols is unreachable (a custom
    # dimension is keyed on the symbol itself), so both units are registered.
    _, from_mult = _REGISTRY[from_unit]
    _, to_mult = _REGISTRY[to_unit]
    return float(value) * from_mult / to_mult
