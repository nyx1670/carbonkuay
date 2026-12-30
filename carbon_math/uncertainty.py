"""
Uncertainty quantification: EQ-07 (Monte Carlo propagation) and EQ-08
(interval summary).

WHY MONTE CARLO AT ALL, WHEN THE MATH IS DETERMINISTIC
------------------------------------------------------
The equations are deterministic; our *knowledge of the inputs* is not. A
meter has a tolerance. A published grid emission factor is itself a
statistical estimate over an entire generation mix, not a physical
constant. EQ-07 doesn't simulate the value changing -- it asks: if the true
value could plausibly sit anywhere in this range, what range of final
emissions does that imply?

TODO(spec): MATHEMATICAL_MODEL.md says distributions and CVs are
"declared", but never says by whom or derived from what. Meter accuracy
class? Factor publisher's stated uncertainty? Evidence tier? Until that's
settled, this module takes them from the caller and applies the fallback
below, so nothing silently claims more precision than it has.
"""

from __future__ import annotations

import math

import numpy as np

from .types import ActivityLine, EmissionFactor

__all__ = [
    "UncertaintyError",
    "DEFAULT_RELATIVE_CV",
    "DEFAULT_DRAWS",
    "DEFAULT_SEED",
    "propagate_activity_lines",
    "summarize",
]


class UncertaintyError(ValueError):
    """An uncertainty input or result that fails EQ-07/EQ-08 validation."""


# ASSUMPTION: when neither an activity line nor its factor declares a CV,
# 10% relative standard deviation is used. This is a PLACEHOLDER chosen to
# be wide enough that nobody mistakes the output for a precise measurement,
# and it is reported as an assumption in the result so it can never be
# passed off as a declared value. Replace per-line with real values (meter
# accuracy class, factor publisher's stated uncertainty) as they arrive.
DEFAULT_RELATIVE_CV = 0.10

# The spec's worked example uses 5,000 draws and seed 42.
DEFAULT_DRAWS = 5_000
DEFAULT_SEED = 42


def _sample_lognormal(rng, mean: float, cv: float, size: int) -> np.ndarray:
    """Lognormal samples with the given arithmetic mean and coefficient of
    variation. Lognormal is the default because emissions inputs are
    non-negative and right-skewed -- a normal distribution would put mass
    below zero for a wide CV, which is physically meaningless.
    """
    if mean == 0:
        return np.zeros(size)
    sigma = math.sqrt(math.log(1.0 + cv * cv))
    mu = math.log(mean) - 0.5 * sigma * sigma
    return rng.lognormal(mean=mu, sigma=sigma, size=size)


def propagate_activity_lines(
    lines: list[ActivityLine],
    factors: dict[str, EmissionFactor],
    alphas: dict[str, float] | None = None,
    *,
    normalized_quantities: dict[str, float] | None = None,
    n_draws: int = DEFAULT_DRAWS,
    seed: int = DEFAULT_SEED,
) -> dict:
    """EQ-07: for each draw r, E_r = sum_k A_r,k x EF_r,k x alpha_k

    Returns {"samples": np.ndarray, "n_draws", "seed", "assumed_cv_lines"}
    where `assumed_cv_lines` lists every line that fell back to
    DEFAULT_RELATIVE_CV, so the caller can disclose it.

    `normalized_quantities` maps line_id -> quantity already converted into
    the factor's denominator unit (i.e. what EQ-01 computed). Pass it to
    avoid re-doing unit conversion; omit it and raw line.quantity is used,
    which is only correct when units already match.

    KNOWN LIMITATION, stated in the spec: lines are treated as independent.
    Real activity and factor errors are often correlated (one bad meter
    affects every month; one factor revision moves every line using it),
    and ignoring that generally UNDERSTATES the true interval. Do not
    present these bounds as a hard guarantee.
    """
    if n_draws < 2:
        raise UncertaintyError(f"n_draws must be >= 2, got {n_draws}")

    rng = np.random.default_rng(seed)
    alphas = alphas or {}
    normalized_quantities = normalized_quantities or {}

    totals = np.zeros(n_draws)
    assumed_cv_lines: list[str] = []

    for line in lines:
        factor = factors.get(line.activity_type)
        if factor is None:
            raise UncertaintyError(
                f"No factor for {line.activity_type!r} -- resolve EQ-01 routing "
                "before propagating uncertainty."
            )

        quantity = normalized_quantities.get(line.line_id, line.quantity)
        alpha = alphas.get(line.line_id, 1.0)

        a_cv = line.relative_cv
        f_cv = factor.relative_cv
        if a_cv is None or f_cv is None:
            assumed_cv_lines.append(line.line_id)
        a_cv = DEFAULT_RELATIVE_CV if a_cv is None else a_cv
        f_cv = DEFAULT_RELATIVE_CV if f_cv is None else f_cv

        if a_cv < 0 or f_cv < 0:
            raise UncertaintyError("Coefficients of variation must be >= 0.")

        a_samples = _sample_lognormal(rng, float(quantity), a_cv, n_draws)
        f_samples = _sample_lognormal(rng, float(factor.value), f_cv, n_draws)
        totals += a_samples * f_samples * factor.cf * alpha

    if not np.all(np.isfinite(totals)):
        raise UncertaintyError("Non-finite sample produced during propagation.")
    if np.any(totals < 0):
        raise UncertaintyError("Negative emissions sample produced -- check inputs.")

    return {
        "samples": totals,
        "n_draws": n_draws,
        "seed": seed,
        "assumed_cv_lines": assumed_cv_lines,
        "assumed_cv_value": DEFAULT_RELATIVE_CV if assumed_cv_lines else None,
    }


def summarize(samples) -> dict:
    """EQ-08: U_rel = (P95 - P05) / (2 x P50), when P50 > 0.

    Edge cases follow the spec exactly:
      - all-zero samples -> U_rel = 0.0 (a genuinely zero result is certain)
      - P50 == 0 with a non-zero interval -> raise, because the relative
        half-width is undefined there and any number we returned would be
        an invention rather than a measurement.
    """
    arr = np.asarray(samples, dtype=float)
    if arr.size == 0:
        raise UncertaintyError("No samples to summarize.")
    if not np.all(np.isfinite(arr)):
        raise UncertaintyError("Samples must all be finite.")
    if np.any(arr < 0):
        raise UncertaintyError("Samples must be non-negative.")

    p05, p50, p95 = (float(x) for x in np.percentile(arr, [5, 50, 95]))
    if not (p05 <= p50 <= p95):
        raise UncertaintyError(
            f"Percentiles out of order: P05={p05}, P50={p50}, P95={p95}"
        )

    if np.all(arr == 0):
        u_rel = 0.0
    elif p50 == 0:
        raise UncertaintyError(
            "Median is zero but the interval is not -- relative half-width is "
            "undefined. Report the absolute interval instead."
        )
    else:
        u_rel = (p95 - p05) / (2.0 * p50)

    return {
        "p05": p05,
        "p50": p50,
        "p95": p95,
        "mean": float(arr.mean()),
        "std": float(arr.std(ddof=1)) if arr.size > 1 else 0.0,
        "relative_half_width": u_rel,
    }
