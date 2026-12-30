"""
Carbon Litmus — Counterfactual & Savings Calculation Engine

Implements Section 6 "Calculation Specification" of the Carbon Litmus Team
Action Plan (owner: Jakradul, Mathematical & Counterfactual Engine Lead).
Every public function/class below is labelled with the doc section it
implements (e.g. "S6.8") so it can be traced back to the spec.

Math target (S6.2): estimate the energy that *would have* occurred in the
post-intervention period under a "no intervention" counterfactual, given
the real post-period operating conditions, then compare that estimate to
what was actually measured — with an uncertainty interval and model
quality checks attached, since Y_t(0) and Y_t(1) can never both be
observed at the same t.

This is a distinct calculation domain from backend.py, which is the
country/adsorbent life-cycle screening demo for the CarbonLens Streamlit
prototype — this module is the industrial energy M&V engine the actual
Carbon Litmus MVP is built around, per Section 3 of the action plan.
It has no dependency on backend.py or on Streamlit.
"""

from dataclasses import asdict, dataclass, field
from typing import Callable, Optional

import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import ElasticNet, ElasticNetCV
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.model_selection import TimeSeriesSplit
from sklearn.preprocessing import SplineTransformer


# ---------------------------------------------------------------------------
# S6.1 — canonical observation frame
# ---------------------------------------------------------------------------

# Every DataFrame passed into this module is expected to carry at least
# these columns. Optional extras: mix_<product> columns (product-mix share,
# 0-1, used by BaselineModel's mix_columns), D (regime/downtime/holiday
# label, categorical), F (fuel quantity, for the physics-informed functions).
REQUIRED_COLUMNS = ["t", "E", "P", "H", "N_CIP", "T_amb", "I"]


def validate_frame(df: pd.DataFrame, require_energy: bool = True) -> None:
    """S6.1 — raise a clear error if a frame is missing the canonical
    columns, rather than failing deep inside a model fit with an obscure
    KeyError.
    """
    required = list(REQUIRED_COLUMNS)
    if not require_energy:
        required = [c for c in required if c != "E"]
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"Frame is missing required column(s): {missing}")


def _lag1_autocorr(residuals: np.ndarray) -> float:
    r = np.asarray(residuals, dtype=float)
    if len(r) < 3:
        return float("nan")
    r0 = r[:-1] - r[:-1].mean()
    r1 = r[1:] - r[1:].mean()
    denom = np.sqrt((r0**2).sum() * (r1**2).sum())
    return float((r0 * r1).sum() / denom) if denom else float("nan")


# ---------------------------------------------------------------------------
# S6.2 — causal target
# ---------------------------------------------------------------------------

def pointwise_savings(y_counterfactual, y_observed) -> np.ndarray:
    """S6.2 — S_t = Ŷ_t(0) − E_t,obs, positive when actual use is below
    the no-intervention counterfactual."""
    return np.asarray(y_counterfactual, dtype=float) - np.asarray(y_observed, dtype=float)


def total_savings(y_counterfactual, y_observed) -> float:
    """S6.2 — S_total = Σ_t [Ŷ_t(0) − E_t,obs] over the reporting period."""
    return float(np.sum(pointwise_savings(y_counterfactual, y_observed)))


def reduction_pct(y_counterfactual, y_observed) -> float:
    """S6.8 — Reduction_% = 100 × Σ_t S_t / Σ_t Ŷ_t(0)."""
    y_cf = np.asarray(y_counterfactual, dtype=float)
    denom = float(np.sum(y_cf))
    if denom == 0:
        return float("nan")
    return 100.0 * total_savings(y_counterfactual, y_observed) / denom


# ---------------------------------------------------------------------------
# S6.3 / S6.4 — interpretable regularized-regression baseline
# ---------------------------------------------------------------------------

@dataclass
class ModelMetrics:
    """S6.4 — the minimum standard set of fit diagnostics the spec calls
    for: MAE, RMSE, CV(RMSE), NMBE, and residual autocorrelation."""

    mae: float
    rmse: float
    cvrmse_pct: float
    nmbe_pct: float
    residual_autocorr_lag1: float
    n_obs: int
    n_features: int


class BaselineModel:
    """S6.3/S6.4 — interpretable regularized baseline:

        Ê_t = β0 + βP·P_t + Σ_k βk·x_{k,t}·P_t + βH·H_t + βCIP·N_CIP,t
              + f_T(T_amb,t) + βD·D_t + ε_t

    f_T(.) is a natural cubic spline basis on ambient temperature (the spec
    allows spline or piecewise; spline is the smoother default). Penalty
    strength is Elastic Net, tuned with *blocked* time-series
    cross-validation (sklearn's TimeSeriesSplit — contiguous folds, never
    shuffled) per S6.4's explicit warning against random-shuffle CV, which
    would leak future information into the training folds.

    `mix_columns`, if given, are product-mix share columns (0-1, summing to
    ~1 across columns for each row). The first column is treated as the
    reference product — its rate is absorbed into the P_t coefficient — and
    each remaining column gets an interaction term for its incremental rate
    relative to the reference, avoiding the exact collinearity of including
    every product's interaction term alongside P_t (shares summing to 1
    means Σ_k x_{k,t}·P_t ≡ P_t). Separating per-product effects still
    requires the *baseline* period to contain real mix variation — a
    baseline with a constant mix can't identify per-product rates, and a
    post-period mix shift in that case is an extrapolation case (S6.14),
    not something this model can safely adjust for.
    """

    def __init__(
        self,
        mix_columns: Optional[list] = None,
        regime_column: Optional[str] = "D",
        n_temp_knots: int = 4,
        cv_splits: int = 5,
        l1_ratios: tuple = (0.1, 0.5, 0.7, 0.9, 0.95, 1.0),
        random_state: int = 0,
    ):
        self.mix_columns = mix_columns or []
        self.regime_column = regime_column
        self.n_temp_knots = n_temp_knots
        self.cv_splits = cv_splits
        self.l1_ratios = l1_ratios
        self.random_state = random_state

        self._spline: Optional[SplineTransformer] = None
        self._regime_categories: Optional[list] = None
        self._feature_names: Optional[list] = None
        self.model = None  # ElasticNetCV or ElasticNet after fit()
        self.metrics: Optional[ModelMetrics] = None
        self._X_train: Optional[np.ndarray] = None
        self._resid_train: Optional[np.ndarray] = None
        self._sigma2: Optional[float] = None
        self._XtX_inv: Optional[np.ndarray] = None

    # -- design matrix ------------------------------------------------

    def _base_features(self, df: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=df.index)
        out["P"] = df["P"].astype(float)
        # Drop-first encoding for product mix: an interaction term for
        # *every* mix column would be exactly collinear with P_t (mix
        # shares sum to 1, so Σ_k x_{k,t}·P_t ≡ P_t). Keeping P as the
        # first/"reference" product's rate and adding interaction terms
        # only for the remaining columns captures each other product's
        # *incremental* rate relative to the reference — enough degrees of
        # freedom to separate a genuine product-mix shift from a real
        # efficiency change (S6.3, acceptance test T4), as long as the
        # baseline period itself contains some mix variation to learn from.
        for k in self.mix_columns[1:]:
            out[f"mix_{k}_x_P"] = df[k].astype(float) * df["P"].astype(float)
        out["H"] = df["H"].astype(float)
        out["N_CIP"] = df["N_CIP"].astype(float)
        return out

    def _temp_spline(self, df: pd.DataFrame, fit: bool) -> pd.DataFrame:
        t = df[["T_amb"]].astype(float).values
        if fit:
            self._spline = SplineTransformer(
                n_knots=self.n_temp_knots, degree=3, include_bias=False
            )
            basis = self._spline.fit_transform(t)
        else:
            basis = self._spline.transform(t)
        cols = [f"T_amb_spline_{i}" for i in range(basis.shape[1])]
        return pd.DataFrame(basis, index=df.index, columns=cols)

    def _regime_dummies(self, df: pd.DataFrame, fit: bool) -> pd.DataFrame:
        if self.regime_column is None or self.regime_column not in df.columns:
            return pd.DataFrame(index=df.index)
        raw = df[self.regime_column]
        if fit:
            self._regime_categories = sorted(raw.dropna().unique().tolist())
            known = raw
        else:
            # A regime label never seen during fit (e.g. S6.9's "permanent
            # new production line" example) maps to NaN here, which
            # pd.Categorical then encodes as all-zero dummies -- i.e. the
            # reference regime -- instead of raising or silently keeping a
            # category the fitted dummy columns don't have room for.
            known = raw.where(raw.isin(self._regime_categories), other=np.nan)
        cat = pd.Categorical(known, categories=self._regime_categories)
        dummies = pd.get_dummies(cat, prefix="D", drop_first=True)
        dummies.index = df.index
        return dummies.astype(float)

    def _design_matrix(self, df: pd.DataFrame, fit: bool = False) -> pd.DataFrame:
        parts = [
            self._base_features(df),
            self._temp_spline(df, fit),
            self._regime_dummies(df, fit),
        ]
        X = pd.concat(parts, axis=1)
        if fit:
            self._feature_names = list(X.columns)
        else:
            # Unseen regime categories at predict time become all-zero
            # dummies (treated as the reference regime) rather than an error.
            X = X.reindex(columns=self._feature_names, fill_value=0.0)
        return X

    # -- fit / predict --------------------------------------------------

    def fit(
        self,
        df_pre: pd.DataFrame,
        alpha: Optional[float] = None,
        l1_ratio: Optional[float] = None,
    ) -> "BaselineModel":
        """Fit on the pre-intervention (baseline) period.

        If `alpha`/`l1_ratio` are omitted (the normal path), they're chosen
        by blocked time-series CV per S6.4. If supplied, fitting skips the
        CV search and refits at that fixed penalty — used internally by
        `moving_block_bootstrap` (S6.11-C) so each of hundreds of
        bootstrap replicates doesn't re-run a full hyperparameter search.
        """
        validate_frame(df_pre)
        df_pre = df_pre.sort_values("t").reset_index(drop=True)
        X = self._design_matrix(df_pre, fit=True)
        y = df_pre["E"].astype(float).values
        n, p = X.shape

        if alpha is None or l1_ratio is None:
            n_splits = max(2, min(self.cv_splits, n // 10 or 2))
            cv = TimeSeriesSplit(n_splits=n_splits)
            self.model = ElasticNetCV(
                l1_ratio=list(self.l1_ratios),
                cv=cv,
                # Deliberately not passing alphas/n_alphas: newer sklearn
                # accepts an int for `alphas` (candidate count), older
                # sklearn only accepts an explicit array or None -- leaving
                # it as the default (None) auto-computes a candidate path
                # and works across sklearn versions without a version check.
                max_iter=20000,
                random_state=self.random_state,
            )
        else:
            self.model = ElasticNet(alpha=alpha, l1_ratio=l1_ratio, max_iter=20000)

        self.model.fit(X.values, y)

        y_hat = self.model.predict(X.values)
        resid = y - y_hat
        self._X_train = X.values
        self._resid_train = resid
        self._sigma2 = float(np.sum(resid**2) / max(n - p, 1))
        self._XtX_inv = np.linalg.pinv(self._X_train.T @ self._X_train)

        mae = float(mean_absolute_error(y, y_hat))
        rmse = float(np.sqrt(mean_squared_error(y, y_hat)))
        mean_e = float(np.mean(y))
        cvrmse = 100.0 * rmse / mean_e if mean_e else float("nan")
        nmbe = 100.0 * float(np.sum(resid)) / (max(n - p, 1) * mean_e) if mean_e else float("nan")
        self.metrics = ModelMetrics(
            mae=mae,
            rmse=rmse,
            cvrmse_pct=cvrmse,
            nmbe_pct=nmbe,
            residual_autocorr_lag1=_lag1_autocorr(resid),
            n_obs=n,
            n_features=p,
        )
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        validate_frame(df, require_energy=False)
        X = self._design_matrix(df, fit=False)
        return self.model.predict(X.values)

    def counterfactual(self, df_post: pd.DataFrame) -> np.ndarray:
        """S6.8 — Ŷ_t(0) = f_β̂(X_t^post): apply the baseline-period model
        to real post-period covariates."""
        return self.predict(df_post)

    def prediction_se(self, df: pd.DataFrame) -> np.ndarray:
        """S6.11(A) — SE_pred,t = σ̂ √[1 + x_tᵀ(XᵀX)⁻¹x_t].

        This closed form is exact for an unpenalized linear (OLS) baseline;
        the spec notes it's an approximation once Elastic Net regularization
        is active, and recommends block bootstrap / conformal intervals as
        the more defensible MVP choice in that case (see
        `moving_block_bootstrap`, S6.11-C). Kept here as the fast diagnostic
        used for per-row anomaly detection (S6.15).
        """
        if self.model is None or self._sigma2 is None:
            raise RuntimeError("fit() must be called before prediction_se()")
        X = self._design_matrix(df, fit=False).values
        sigma = np.sqrt(self._sigma2)
        leverage = np.einsum("ij,jk,ik->i", X, self._XtX_inv, X)
        return sigma * np.sqrt(np.clip(1.0 + leverage, a_min=0.0, a_max=None))

    def baseline_design(self):
        """Training design matrix + column names, exposed for S6.14's
        extrapolation guardrail (which needs the baseline covariate
        distribution, not just the fitted coefficients)."""
        if self._X_train is None:
            raise RuntimeError("fit() must be called first")
        return self._X_train, list(self._feature_names)


def top_confounders(model: BaselineModel, k: int = 5) -> list:
    """S6.17 `top_confounders` field — ranks design-matrix terms by
    |coefficient x training-feature std|, a standard way to compare a
    linear/elastic-net model's terms on a common scale (raw coefficients
    alone aren't comparable across features with different units/ranges).
    """
    if model.model is None or model._X_train is None:
        raise RuntimeError("model must be fit before ranking confounders")
    coefs = np.asarray(model.model.coef_, dtype=float)
    stds = model._X_train.std(axis=0)
    impact = np.abs(coefs * stds)
    order = np.argsort(impact)[::-1][:k]
    return [
        {"name": model._feature_names[i], "impact": float(impact[i])}
        for i in order
        if impact[i] > 0
    ]


# ---------------------------------------------------------------------------
# S6.5 / S6.6 — physics-informed prior for boiler/steam systems
# ---------------------------------------------------------------------------
# General engineering mass-energy balance equations, developed fresh for the
# factory use case (see the action plan's IP boundary, Section 4) — not the
# adsorption/TSA model.

def steam_energy_load(m_steam, h_steam, h_feedwater):
    """S6.5 — Q̇_steam = ṁ_s · [h_s(p_s) − h_fw(T_fw)].

    Caller supplies steam and feedwater specific enthalpies already
    evaluated at the relevant pressure/temperature (e.g. via IAPWS steam
    tables) — this function is just the mass-energy balance itself.
    """
    return np.asarray(m_steam, dtype=float) * (
        np.asarray(h_steam, dtype=float) - np.asarray(h_feedwater, dtype=float)
    )


def fuel_energy(fuel_qty, lhv):
    """S6.5 — Q_fuel = F × LHV. `lhv` must be recorded with an explicit
    source and unit consistent with `fuel_qty` — never hard-coded silently
    (same audit-trail requirement the spec applies to emission factors,
    S6.12)."""
    return np.asarray(fuel_qty, dtype=float) * lhv


def boiler_efficiency(q_steam, q_fuel):
    """S6.5 — η_b = Q_steam / Q_fuel, energy-balance boiler efficiency."""
    q_fuel = np.asarray(q_fuel, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(q_fuel > 0, np.asarray(q_steam, dtype=float) / q_fuel, np.nan)


def virtual_steam_flow(eta_boiler_hat, q_fuel, q_aux, q_loss, h_steam, h_feedwater):
    """S6.6 — virtual sensor for steam mass flow when there's no physical
    steam meter:

        ṁ_s ≈ [η̂_b·Q̇_fuel − Q̇_aux − Q̇_loss] / [h_s(p_s) − h_fw(T_fw)]

    `q_loss` should start from a simplified prior, and per S6.6 its
    uncertainty must be reported alongside the estimate — never displayed
    as if it were an exact measured value. Signal-availability is
    Phichamon's ownership per the action plan; the estimator and its
    uncertainty are Jakradul's.
    """
    denom = np.asarray(h_steam, dtype=float) - np.asarray(h_feedwater, dtype=float)
    numer = (
        np.asarray(eta_boiler_hat, dtype=float) * np.asarray(q_fuel, dtype=float)
        - np.asarray(q_aux, dtype=float)
        - np.asarray(q_loss, dtype=float)
    )
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(denom != 0, numer / denom, np.nan)


# ---------------------------------------------------------------------------
# S6.7 — hybrid model: physics + data residual correction
# ---------------------------------------------------------------------------

class HybridModel:
    """S6.7 — Ê_t = E_phys(X_t; φ) + g_θ(X_t).

    E_phys is a first-principles approximation (e.g. built from the S6.5
    boiler equations); g_θ is a data-driven residual correction. For the
    MVP, g_θ is `BaselineModel` (linear/spline), not a neural network, per
    the spec's explicit MVP guidance in S6.7.
    """

    def __init__(self, physics_fn: Callable[[pd.DataFrame], np.ndarray], residual_model: Optional[BaselineModel] = None):
        self.physics_fn = physics_fn
        self.residual_model = residual_model or BaselineModel()

    def fit(self, df: pd.DataFrame, y: Optional[np.ndarray] = None) -> "HybridModel":
        y = df["E"].astype(float).values if y is None else np.asarray(y, dtype=float)
        e_phys = np.asarray(self.physics_fn(df), dtype=float)
        df_residual = df.copy()
        df_residual["E"] = y - e_phys
        self.residual_model.fit(df_residual)
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        e_phys = np.asarray(self.physics_fn(df), dtype=float)
        return e_phys + self.residual_model.predict(df)

    def counterfactual(self, df_post: pd.DataFrame) -> np.ndarray:
        return self.predict(df_post)


# ---------------------------------------------------------------------------
# S6.9 — Non-Routine Adjustment
# ---------------------------------------------------------------------------

@dataclass
class NonRoutineAdjustment:
    """S6.9 — e.g. a new production line, a permanent recipe change, a
    plant-area change, or a schedule shift that pushes operations outside
    baseline support. Every NRA must be justified with separate evidence,
    never hidden as an invisible manual correction, and the UI must show
    which projects carry one and who approved it.
    """

    reason: str
    approved_by: str
    value: float = 0.0  # flat additive adjustment applied every period, unless per_period is given
    evidence_ref: Optional[str] = None
    per_period: Optional[pd.Series] = None  # index-aligned per-t adjustment, overrides `value`


def apply_non_routine_adjustment(y_counterfactual, adjustments: list, index=None):
    """S6.9 — Ŷ_t,adj(0) = f_β̂(X_t^post) + A_t^NRA.

    Returns (y_adjusted, audit_log) — audit_log is a list of dicts, one per
    adjustment applied, meant to be surfaced in the UI per the spec's
    "who approved it" requirement.
    """
    y_adj = np.asarray(y_counterfactual, dtype=float).copy()
    audit_log = []
    for adj in adjustments:
        if adj.per_period is not None:
            arr = (
                adj.per_period.reindex(index).fillna(0.0).values
                if index is not None
                else adj.per_period.values
            )
            y_adj = y_adj + arr
        else:
            y_adj = y_adj + adj.value
        audit_log.append(
            {
                "reason": adj.reason,
                "approved_by": adj.approved_by,
                "evidence_ref": adj.evidence_ref,
                "value": adj.value,
            }
        )
    return y_adj, audit_log


# ---------------------------------------------------------------------------
# S6.10 — Difference-in-Differences (with a control line)
# ---------------------------------------------------------------------------

def difference_in_differences(treatment_pre, treatment_post, control_pre, control_post) -> float:
    """S6.10 — τ̂_DiD = (Ȳ_T,post − Ȳ_T,pre) − (Ȳ_C,post − Ȳ_C,pre).

    T = treatment line, C = a comparable control line. Only valid when the
    parallel-trends assumption is reasonable — plot pre-period trends for
    treatment vs. control before trusting this estimate (S6.10). Used as an
    evidence booster on top of the baseline-model estimate when a genuine
    control line exists, not as a replacement for it.
    """
    t_pre, t_post = float(np.mean(treatment_pre)), float(np.mean(treatment_post))
    c_pre, c_post = float(np.mean(control_pre)), float(np.mean(control_post))
    return (t_post - t_pre) - (c_post - c_pre)


# ---------------------------------------------------------------------------
# S6.11(B) / (C) — savings uncertainty
# ---------------------------------------------------------------------------

def savings_uncertainty(u_yhat, u_eobs, cov_terms=0.0) -> float:
    """S6.11(B) — u²(S_total) ≈ Σu²(Ŷ_t(0)) + Σu²(E_t,obs) + 2·ΣCov_terms.

    Valid when a normal approximation is reasonable. Since energy time
    series residuals are usually autocorrelated, the spec recommends
    `moving_block_bootstrap` over this for a production MVP — this is kept
    for the simpler independence-assumption case.
    """
    u_yhat = np.asarray(u_yhat, dtype=float)
    u_eobs = np.asarray(u_eobs, dtype=float)
    variance = float(np.sum(u_yhat**2) + np.sum(u_eobs**2) + 2 * np.sum(np.atleast_1d(cov_terms)))
    return float(np.sqrt(max(variance, 0.0)))


def savings_ci_normal(s_total: float, u_s_total: float, z: float = 1.96) -> tuple:
    """S6.11(B) — 95% CI ≈ S_total ± 1.96·u(S_total)."""
    return (s_total - z * u_s_total, s_total + z * u_s_total)


def moving_block_bootstrap(
    df_pre: pd.DataFrame,
    df_post: pd.DataFrame,
    model_factory: Callable[[], BaselineModel] = BaselineModel,
    block_length: int = 24,
    n_boot: int = 500,
    random_state: int = 0,
) -> dict:
    """S6.11(C) — moving-block bootstrap for S_total, preserving residual
    autocorrelation instead of assuming independence:

        1. Fit the baseline model, keep the residual sequence e_t
        2. Resample contiguous blocks of length L (not single points)
        3. Build E_t* = Ê_t + e_t*, refit
        4. Compute S_total*, repeat B times (spec recommends 500-2,000)
        5. 95% interval = [2.5th, 97.5th] percentile of S_total*

    Each replicate refits at the *same* Elastic Net penalty found by the
    point-estimate's CV search, rather than re-running the full
    hyperparameter search B times — that's what makes B in the
    hundreds-to-low-thousands tractable. Runtime still scales with
    n_boot x len(df_pre), so for very large datasets start with a smaller
    n_boot while iterating and raise it for the final reported interval.
    """
    validate_frame(df_pre)
    validate_frame(df_post)
    rng = np.random.default_rng(random_state)

    df_pre_sorted = df_pre.sort_values("t").reset_index(drop=True)
    base = model_factory().fit(df_pre_sorted)
    alpha_, l1_ratio_ = base.model.alpha_, base.model.l1_ratio_

    y_hat_pre = base.predict(df_pre_sorted)
    residuals = df_pre_sorted["E"].astype(float).values - y_hat_pre
    n = len(residuals)
    if n == 0:
        raise ValueError("df_pre must have at least one row")

    y_cf_post_point = base.counterfactual(df_post)
    s_total_point = total_savings(y_cf_post_point, df_post["E"].astype(float).values)

    block_length = max(1, min(block_length, n))
    n_blocks = int(np.ceil(n / block_length))

    totals = np.empty(n_boot)
    for b in range(n_boot):
        starts = rng.integers(0, n - block_length + 1, size=n_blocks)
        boot_resid = np.concatenate([residuals[s : s + block_length] for s in starts])[:n]
        y_star = y_hat_pre + boot_resid

        df_star = df_pre_sorted.copy()
        df_star["E"] = y_star
        m_star = model_factory().fit(df_star, alpha=alpha_, l1_ratio=l1_ratio_)
        y_cf_star = m_star.counterfactual(df_post)
        totals[b] = total_savings(y_cf_star, df_post["E"].astype(float).values)

    ci_low, ci_high = np.percentile(totals, [2.5, 97.5])
    return {
        "s_total_point": s_total_point,
        "bootstrap_totals": totals,
        "ci_low": float(ci_low),
        "ci_high": float(ci_high),
        "block_length": block_length,
        "n_boot": n_boot,
    }


# ---------------------------------------------------------------------------
# S6.12 — energy savings -> CO2e
# ---------------------------------------------------------------------------

@dataclass
class EmissionFactor:
    """S6.12 — an emission factor with the audit-trail metadata the spec
    requires: source, version, publication date. For the Thai market, link
    to the appropriate official source (e.g. TGO) — never hard-code a value
    with no version attached.
    """

    carrier: str  # e.g. "electricity", "natural_gas", "lpg", "biomass"
    value: float  # kg CO2e per unit of S_f (must match S_f's energy unit)
    unit: str  # e.g. "kgCO2e/kWh"
    source: str  # e.g. "TGO"
    version: str
    publication_date: str
    uncertainty: Optional[float] = None  # u(EF_f), same relative unit as value


def savings_to_co2e(
    savings_by_carrier: dict,
    factors: dict,
    u_savings_by_carrier: Optional[dict] = None,
) -> dict:
    """S6.12 — ΔCO2e = Σ_f S_f × EF_f, where f ranges over energy carriers
    in scope (electricity, natural gas, LPG, biomass, ...), with

        u²(ΔCO2e) ≈ Σ_f [(EF_f·u(S_f))² + (S_f·u(EF_f))²]

    assuming independence between savings and emission factor per carrier
    (the spec's stated assumption for this formula).
    """
    missing = set(savings_by_carrier) - set(factors)
    if missing:
        raise ValueError(f"No emission factor supplied for carrier(s): {sorted(missing)}")

    co2e_by_carrier = {}
    variance = 0.0
    ef_metadata = {}
    for carrier, s_f in savings_by_carrier.items():
        ef = factors[carrier]
        co2e_by_carrier[carrier] = s_f * ef.value
        ef_metadata[carrier] = {
            "source": ef.source,
            "version": ef.version,
            "publication_date": ef.publication_date,
            "unit": ef.unit,
        }
        if u_savings_by_carrier and carrier in u_savings_by_carrier:
            u_s = u_savings_by_carrier[carrier]
            u_ef = ef.uncertainty or 0.0
            variance += (ef.value * u_s) ** 2 + (s_f * u_ef) ** 2

    total = float(sum(co2e_by_carrier.values()))
    return {
        "co2e_by_carrier": co2e_by_carrier,
        "co2e_total": total,
        "co2e_uncertainty": float(np.sqrt(variance)) if variance else None,
        "ef_metadata": ef_metadata,
    }


# ---------------------------------------------------------------------------
# S6.13 — Evidence Quality Score
# ---------------------------------------------------------------------------

def evidence_quality_score(
    c_data: float,
    c_support: float,
    c_fit: float,
    c_stability: float,
    c_traceability: float,
    weights: Optional[dict] = None,
) -> float:
    """S6.13 — Q = 100·[w1·C_data + w2·C_support + w3·C_fit + w4·C_stability
    + w5·C_traceability], Σw_i = 1, each component in [0,1].

    Deliberately named "Evidence Quality" (or "Model Reliability"), never
    "Verified by Carbon Litmus" — the spec is explicit that the latter
    implies a status and verification process the MVP doesn't have yet.

    Components (per S6.13):
      - c_data: coverage/completeness of the input data
      - c_support: how much post-period covariates sit inside baseline support
      - c_fit: cross-validation performance
      - c_stability: coefficient/residual stability across time folds
      - c_traceability: source, unit, version, adjustment log completeness
    """
    default_weights = {
        "data": 0.2,
        "support": 0.2,
        "fit": 0.2,
        "stability": 0.2,
        "traceability": 0.2,
    }
    w = weights or default_weights
    if not np.isclose(sum(w.values()), 1.0, atol=1e-6):
        raise ValueError(f"weights must sum to 1.0, got {sum(w.values())}")

    components = {
        "data": c_data,
        "support": c_support,
        "fit": c_fit,
        "stability": c_stability,
        "traceability": c_traceability,
    }
    for name, val in components.items():
        if not (0.0 <= val <= 1.0):
            raise ValueError(f"component {name!r} must be in [0,1], got {val}")

    return float(100.0 * sum(w[name] * components[name] for name in components))


# ---------------------------------------------------------------------------
# S6.14 — extrapolation guardrail
# ---------------------------------------------------------------------------

def mahalanobis_distance(X, mu, cov_inv) -> np.ndarray:
    """S6.14 — d² = (x − μ)ᵀ Σ⁻¹ (x − μ), per-row."""
    X = np.atleast_2d(X)
    diff = X - mu
    return np.einsum("ij,jk,ik->i", diff, cov_inv, diff)


def extrapolation_flags(X_baseline, X_post, threshold: Optional[float] = None, confidence: float = 0.975):
    """S6.14 — flag post-period rows whose covariates fall outside the
    baseline domain, using Mahalanobis distance against the baseline
    covariate distribution.

    `threshold` defaults to the chi-square quantile for `confidence` at
    df = number of covariates, a standard cutoff for Mahalanobis-distance
    outlier flags. Per S6.14, flagged rows must lower the Evidence Quality
    Score and must not be shown in the UI with the same confident styling
    as in-support rows.

    Returns (d2_baseline, d2_post, threshold, flags); flags is a boolean
    array over X_post's rows (True = low support / extrapolating).
    """
    X_baseline = np.atleast_2d(X_baseline)
    X_post = np.atleast_2d(X_post)
    mu = X_baseline.mean(axis=0)
    cov = np.atleast_2d(np.cov(X_baseline, rowvar=False))
    cov_inv = np.linalg.pinv(cov)

    d2_baseline = mahalanobis_distance(X_baseline, mu, cov_inv)
    d2_post = mahalanobis_distance(X_post, mu, cov_inv)

    if threshold is None:
        threshold = float(stats.chi2.ppf(confidence, df=X_baseline.shape[1]))

    flags = d2_post > threshold
    return d2_baseline, d2_post, threshold, flags


# ---------------------------------------------------------------------------
# S6.15 — anomaly detection
# ---------------------------------------------------------------------------

def residual_zscore(e_obs, e_hat, se_pred) -> np.ndarray:
    """S6.15 — r_t = (E_t − Ê_t) / SE_pred,t. abs(r_t) > 3 flags an anomaly."""
    e_obs = np.asarray(e_obs, dtype=float)
    e_hat = np.asarray(e_hat, dtype=float)
    se_pred = np.asarray(se_pred, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(se_pred > 0, (e_obs - e_hat) / se_pred, np.nan)


def stuck_sensor_flags(series, window: int = 6, var_threshold: float = 1e-6) -> np.ndarray:
    """S6.15 — additional stuck-sensor check via rolling variance near zero."""
    s = pd.Series(series, dtype=float)
    rolling_var = s.rolling(window=window, min_periods=window).var()
    return rolling_var.lt(var_threshold).fillna(False).values


def cusum(residual_z, k: float = 0.5, h: float = 5.0):
    """S6.15 — simple one-sided CUSUM for regime-change / drift detection:

        g_t = max(0, g_{t-1} + r_t − k); flag when g_t > h

    Returns (g, flags), both aligned to `residual_z`.
    """
    r = np.asarray(residual_z, dtype=float)
    g = np.zeros(len(r))
    running = 0.0
    for i, ri in enumerate(r):
        running = max(0.0, running + (ri if not np.isnan(ri) else 0.0) - k)
        g[i] = running
    return g, g > h


# ---------------------------------------------------------------------------
# S6.17 — API contract between the calculation engine and the UX layer
# ---------------------------------------------------------------------------

@dataclass
class ProjectResult:
    """S6.17 — the agreed payload shape between Jakradul's engine and
    Nathapol's UX layer. `to_api_dict()` is the JSON-serializable form the
    frontend should receive.
    """

    project_id: str
    period_start: str
    period_end: str
    counterfactual_energy: float
    counterfactual_energy_unit: str
    observed_energy: float
    observed_energy_unit: str
    savings_point: float
    savings_unit: str
    savings_pct: float
    ci_low: float
    ci_high: float
    co2e_point: float
    co2e_ci_low: float
    co2e_ci_high: float
    top_confounders: list = field(default_factory=list)  # [{"name": str, "impact": float}, ...]
    quality_score: float = 0.0
    quality_flags: list = field(default_factory=list)
    extrapolation_share: float = 0.0
    model_metrics: dict = field(default_factory=dict)  # {"mae":..., "rmse":..., "cvrmse_pct":..., "nmbe_pct":...}
    ef_metadata: dict = field(default_factory=dict)

    def to_api_dict(self) -> dict:
        return asdict(self)
