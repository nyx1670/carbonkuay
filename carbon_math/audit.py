"""
Canonical audit hash: EQ-13.

H = SHA256(CanonicalJSON(input, factor snapshots, policy snapshot,
                         evidence checksums, code version))

WHAT THIS DOES AND DOESN'T PROVE
--------------------------------
It proves that a given result came from exactly these serialized inputs:
change any input, factor version, policy setting or code version, and the
digest changes completely. It does NOT prove the underlying documents are
genuine -- the spec says this outright ("hash does not prove truthfulness").
It is a tamper-evident seal derived from the contents, not a certification.

WHY CANONICALIZATION IS THE HARD PART
-------------------------------------
Hashing is trivial; making the INPUT byte-identical across runs is not.
Two runs with the same data can serialize differently through dict ordering
or float repr (90000.0 vs 9e4 vs 90000.00000000001), and a hash has no
notion of "close enough". Hence: sorted keys, a fixed decimal float format,
and a hard rejection of NaN/infinity (which JSON cannot represent portably
and which would otherwise serialize as invalid `NaN` tokens).
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any

__all__ = ["CanonicalizationError", "canonical_json", "audit_hash", "build_envelope"]

# Fixed-precision decimal formatting for every float. 12 significant digits
# is well beyond the meaningful precision of any emissions figure while
# staying safely inside float64's ~15-17 digit range, so the same value
# always renders to the same string on any platform.
_FLOAT_FORMAT = "{:.12g}"


class CanonicalizationError(ValueError):
    """A value that cannot be canonically serialized (NaN, infinity, or an
    unsupported type)."""


def _canonicalize(value: Any) -> Any:
    """Recursively convert to JSON-safe, deterministically-ordered values."""
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise CanonicalizationError(
                f"Cannot canonicalize non-finite float {value!r}: NaN and "
                "infinity have no portable JSON representation, and a result "
                "containing one is not reproducible."
            )
        # Render through a fixed format, then back, so 0.1+0.2 and 0.3 hash
        # identically instead of differing in the 17th digit.
        return _FLOAT_FORMAT.format(value)
    if isinstance(value, dict):
        return {str(k): _canonicalize(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonicalize(v) for v in value]
    if hasattr(value, "value") and hasattr(value, "name"):  # Enum
        return value.value
    if hasattr(value, "__dataclass_fields__"):
        from dataclasses import asdict

        return _canonicalize(asdict(value))
    raise CanonicalizationError(
        f"Cannot canonicalize type {type(value).__name__}. Convert it to a "
        "primitive, list, dict or dataclass first."
    )


def canonical_json(envelope: dict) -> str:
    """Deterministic JSON: sorted keys, fixed float format, no whitespace
    variation. Two envelopes with the same content produce the same string
    regardless of the order their keys were inserted.
    """
    return json.dumps(
        _canonicalize(envelope),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )


def audit_hash(envelope: dict) -> str:
    """EQ-13: the 64-character hex SHA-256 digest of the canonical envelope."""
    return hashlib.sha256(canonical_json(envelope).encode("utf-8")).hexdigest()


def build_envelope(
    *,
    inputs: dict,
    factor_snapshots: dict,
    policy_snapshot: dict,
    evidence_checksums: list[str] | None = None,
    code_version: str = "UNSPECIFIED",
    reporting_period: str = "UNSPECIFIED",
    seed: int | None = None,
    n_draws: int | None = None,
) -> dict:
    """Assemble the five things EQ-13 requires, plus the Monte Carlo seed
    and draw count (without those, a run containing EQ-07 output is not
    actually reproducible).

    NOTE: a run identifier is deliberately NOT part of the envelope. A per-run
    ID changes every execution, so including it would give two genuinely
    identical calculations different hashes -- destroying the "same envelope,
    same digest" property that makes the hash useful. Track run IDs alongside
    the hash, not inside it.
    """
    envelope: dict[str, Any] = {
        "inputs": inputs,
        "factor_snapshots": factor_snapshots,
        "policy_snapshot": policy_snapshot,
        "evidence_checksums": sorted(evidence_checksums or []),
        "code_version": code_version,
        "reporting_period": reporting_period,
    }
    if seed is not None:
        envelope["seed"] = seed
    if n_draws is not None:
        envelope["n_draws"] = n_draws
    return envelope
