"""
backtest/dsr.py — Deflated Sharpe Ratio (sacred harness).

Reference: Bailey, D.H. & López de Prado, M. (2014).
"The Deflated Sharpe Ratio".

This module is part of the validation harness — modifying it requires
human approval per CLAUDE.md.  The 2026-06-11 gate-spec-v2 contract
change (explicit `bars_per_year`; eq.7 cross-trial variance scaling)
was human-pre-authorized in the 2026-06-11 work order implementing
docs/gate_recalibration_audit_2026-06.md.

Methodology
───────────
DSR adjusts an observed Sharpe for:
  - Number of trials N (multiple-testing inflation, BLP eq. 7),
    scaled by the realized cross-trial Sharpe dispersion
    sqrt(V[{SR_n}]) (per-family; see `backtest/families.py`)
  - Skewness and kurtosis of the underlying return series
    (non-Gaussian variance correction, BLP eq. 9)
  - Sample size T (finite-T variance of the SR estimator, BLP eq. 9)

Output: P(SR* > 0 | observed SR, N trials), the probability that the
observed Sharpe is non-spurious given the multiple-testing context.

This is the keep/reject gate per docs/validation_framework.md
§ "Deflated Sharpe Ratio".

Units (gate spec v2, 2026-06-11)
────────────────────────────────
BLP eq. 9 (SR-estimator variance) and eq. 13 (MinTRL) operate in
PER-BAR units: the SR in those formulas must be on the same period
basis as the return series whose skew/kurt/T they consume.  Every
caller in this codebase reports ANNUALISED Sharpes (engine.py
`sharpe_ratio` docstring: "Annualised Sharpe (rf = 0)").  The pre-v2
implementation plugged the annualised SR straight into the per-bar
formulas, inflating the eq.9 z-score by ~sqrt(bars_per_year) (≈19× at
1d, ≈94× at 1h) — which is why every positive-Sharpe trial recorded
dsr_validation = 1.0 and absurdly small mintrl values.  See
docs/gate_recalibration_audit_2026-06.md §1 "Additional finding".

v2 contract: callers pass the engine-reported ANNUALISED Sharpe plus
an explicit `bars_per_year`; this module converts to per-bar
(sr_pb = sr_ann / sqrt(bars_per_year)) before the BLP formulas and
echoes both unit systems on the result dataclasses.  All persisted
`dsr_validation` / `mintrl` values written BEFORE this change are
units-invalid and must not be compared against post-fix values
(docs/validation_framework.md § Gate spec v2).

Provenance
──────────
The same `deflated_sharpe` function backs both trials.log fields:

  dsr_validation:  inputs from CPCV block-Sharpe machinery via
                   `dsr_from_cpcv_result`. Concatenated valid-block
                   returns drive T/skew/kurt; the headline full-dev-
                   window Sharpe is passed by the caller as
                   `sr_candidate`.

  dsr_holdout:     inputs from a single holdout-window engine.run.
                   Caller passes the run's reported Sharpe and the
                   per-bar returns (eq.curve.pct_change().dropna())
                   directly to `deflated_sharpe`. CPCV is bypassed
                   entirely — the holdout is a single window with
                   no block distribution.
"""

import math
from dataclasses import dataclass, replace
from typing import Optional

import numpy as np
from scipy import stats

from backtest.cpcv import CPCVResult


# ── Constants ────────────────────────────────────────────────────────────────

# Below this T, the BLP variance formula's finite-sample assumption
# is too thin for the result to mean anything. Hard-floored at 30 by
# convention; calibration of a stricter floor is a Phase 3b item.
_MIN_SAMPLE_SIZE: int = 30

# Euler–Mascheroni constant, used in the Gumbel approximation of
# E[max | null] for N > 1 (BLP eq. 7).
_EULER_MASCHERONI: float = 0.5772156649015329

# Hours in a (mean) year — matches engine.py / baseline.py / cpcv
# annualisation (365.25 * 24).
_HOURS_PER_YEAR: float = 365.25 * 24

_TIMEFRAME_HOURS: dict[str, float] = {
    "1m": 1 / 60, "5m": 5 / 60, "15m": 15 / 60, "30m": 0.5,
    "1h": 1.0, "2h": 2.0, "4h": 4.0, "8h": 8.0, "12h": 12.0,
    "1d": 24.0, "1w": 168.0,
}


def bars_per_year_from_candle_hours(candle_hours: float) -> float:
    """Bars per year for a candle duration in hours (engine
    annualisation convention: 365.25 × 24 hours per year)."""
    if candle_hours <= 0 or not math.isfinite(candle_hours):
        raise DSRError(
            f"candle_hours must be finite and > 0; got {candle_hours}"
        )
    return _HOURS_PER_YEAR / candle_hours


def bars_per_year_for_timeframe(timeframe: str) -> float:
    """Bars per year for a manifest timeframe string ('1h', '4h',
    '1d', ...).  Raises DSRError on an unknown timeframe."""
    h = _TIMEFRAME_HOURS.get(timeframe)
    if h is None:
        raise DSRError(
            f"unknown timeframe {timeframe!r}; known: "
            f"{sorted(_TIMEFRAME_HOURS)}"
        )
    return _HOURS_PER_YEAR / h


# ── Null models (BK-0022, owner-authorized 2026-11-29) ───────────────────────
#
# v2_family  — eq.7 scaled by sqrt(V) where V is the realized cross-trial
#              variance of ANNUALISED Sharpes in the strategy's family
#              (`backtest/families.py`). The 2026-06 gate-spec-v2 rule.
# v3_sampling_hac — eq.7 scaled by sqrt(V) where V is the candidate trial's
#              OWN sampling variance of its annualised Sharpe,
#              V = (bars_per_year / (T-1)) * lrv_ratio, with lrv_ratio a
#              Newey-West HAC inflation factor. The same lrv_ratio also
#              multiplies the eq.9 denominator variance.
#
# Why v3. Eq.7 estimates E[max of N Sharpe ESTIMATES under a no-skill null],
# so its variance term wants the variance of the Sharpe ESTIMATOR — sampling
# noise. The realized dispersion of observed trial Sharpes measures
# Var(true SR across strategies) + Var(sampling error); BLP's prescription to
# use it is sound in THEIR setting, where the N trials are variations of one
# strategy over a grid so the first term vanishes. A crypto-bot FAMILY groups
# different mechanisms with genuinely different expected Sharpes, so the first
# term dominated and the gate inherited it: measured 2026-11-29, family
# `microstructure-orderflow` had V = 1.427 against a theoretical 0.250, and
# V = 6.41 when the family held only four rows. The resulting bar (3.28
# annualised dev Sharpe) exceeded the highest Sharpe ever recorded in this
# repo's trials.log (+2.899), so a DSR failure under it described the gate's
# calibration rather than the strategy.
# Full analysis: docs/investigations/2026-11-29-dsr-variance-scaling.md.
#
# FORWARD-ONLY. Rows written under v2 are never re-verdicted; the two nulls
# are kept comparable by recording both values in each new row's notes field
# (`dsr_notes_marker`), which needs no trials.log schema change.

NULL_V2_FAMILY: str = "v2_family"
NULL_V3_SAMPLING_HAC: str = "v3_sampling_hac"
_VALID_NULL_MODELS: frozenset[str] = frozenset(
    {NULL_V2_FAMILY, NULL_V3_SAMPLING_HAC}
)
#: Default for every NEW trial. v2 remains reachable for reproducing an
#: existing row's arithmetic.
DEFAULT_NULL_MODEL: str = NULL_V3_SAMPLING_HAC

#: Minimum Bartlett lag, in bars. 48 bars is the longest time stop the
#: order-flow spec uses (12 h at 15 m); a lag shorter than one holding
#: period cannot see the autocorrelation a held position induces.
HAC_MIN_LAG: int = 48


def _gumbel_expected_max(n_trials: int) -> float:
    """BLP eq.7's E[max | null, N] (Gumbel approximation). 0.0 at N <= 1,
    where the approximation is degenerate (norm.ppf(1 - 1/1) = +inf)."""
    if n_trials <= 1:
        return 0.0
    n = float(n_trials)
    return (
        (1.0 - _EULER_MASCHERONI) * stats.norm.ppf(1.0 - 1.0 / n)
        + _EULER_MASCHERONI * stats.norm.ppf(1.0 - 1.0 / (n * math.e))
    )


def newey_west_lrv_ratio(
    returns: np.ndarray, lag: Optional[int] = None
) -> float:
    """Newey-West long-run variance / sample variance, FLOORED AT 1.0.

    Bartlett kernel:

        LRV = g(0) + 2 * sum_{k=1..L} (1 - k/(L+1)) * g(k)

    with ``g(k)`` the sample autocovariance at lag ``k``.  The returned
    ratio inflates the Sharpe estimator's variance for serial dependence:
    a strategy that holds a position for many bars produces autocorrelated
    per-bar returns, and treating them as independent understates the
    estimator's variance and so overstates significance.  This is the
    BK-0018 concern (Phase 4.F run 3 measured a design effect of 4.55x
    from episode clustering) applied to the Sharpe SE.

    **Floored at 1.0 by design.** Negative autocorrelation would produce a
    ratio below one and make the gate LOOSER than the iid case, which is
    not a direction this correction is allowed to move: the floor means
    the HAC adjustment can only ever be conservative.

    Returns 1.0 for a series too short to estimate the kernel.
    """
    arr = np.asarray(returns, dtype=float)
    t = arr.size
    if t < 3:
        return 1.0
    L = int(HAC_MIN_LAG if lag is None else max(lag, HAC_MIN_LAG))
    # The kernel cannot reach past the sample.
    L = min(L, t - 2)
    if L < 1:
        return 1.0

    x = arr - arr.mean()
    g0 = float(np.dot(x, x) / t)
    if g0 <= 0 or not math.isfinite(g0):
        return 1.0

    lrv = g0
    for k in range(1, L + 1):
        gk = float(np.dot(x[k:], x[:-k]) / t)
        lrv += 2.0 * (1.0 - k / (L + 1.0)) * gk

    if not math.isfinite(lrv) or lrv <= 0:
        return 1.0
    return max(1.0, lrv / g0)


def sampling_sr_var_annualised(
    bars_per_year: float, t: int, lrv_ratio: float = 1.0
) -> float:
    """Sampling variance of the ANNUALISED Sharpe estimator.

    ``V = (bars_per_year / (T - 1)) * lrv_ratio``.

    The iid part is the same SE that
    ``docs/gate_recalibration_audit_2026-06.md`` already uses for its own
    S2 computation ("SE = sqrt(bpy/(T-1)) ~ 0.63-0.65"), so this makes the
    runtime path agree with the audit instead of using a different and much
    larger variance notion.
    """
    if t < 2:
        raise DSRError(f"t must be >= 2 to form a sampling variance; got {t}")
    return (float(bars_per_year) / (t - 1)) * float(lrv_ratio)


# ── Result + exception ───────────────────────────────────────────────────────

@dataclass(frozen=True)
class DSRResult:
    """Outcome of one DSR computation.

    Annualised-unit fields (engine convention — comparable with
    trials.log `sharpe` and `buy_and_hold_sharpe`):
      sr_candidate:          The annualised Sharpe being deflated
                             (echoed back).
      sr_zero_expected:      sqrt(V[{SR_n}]) × E[max | null, N]
                             (BLP eq. 7), in ANNUALISED units —
                             directly comparable with sr_candidate.
                             Exactly 0.0 when N == 1.
      sr_std_annualised:     SE of the ANNUALISED SR estimator
                             (= sr_std × sqrt(bars_per_year)).

    Per-bar fields (the units the BLP formulas run in):
      sr_candidate_per_bar:  sr_candidate / sqrt(bars_per_year).
      sr_zero_expected_per_bar: sr_zero_expected / sqrt(bars_per_year).
      sr_std:                SE of the PER-BAR SR estimator (BLP
                             eq. 9, sqrt of variance term).  Field
                             name kept from v1; the v1 value was
                             unit-corrupt, not differently-scaled —
                             do not compare across the fix.

    Shared:
      dsr:               P(SR* > 0 | observed SR, N trials) ∈ [0, 1].
                         The keep/reject gate.  z is computed in
                         per-bar units; Φ(z) is unit-free.
      t:                 Sample size used (return count after any
                         caller-side trimming).
      skew:              Pearson skew of the per-bar returns.
      kurt:              Pearson kurtosis (Gaussian = 3).
      n_trials:          Multiple-testing trial count passed in
                         (per-FAMILY under gate spec v2).
      sr_var_trials:     V[{SR_n}] used in the eq.7 scaling
                         (annualised-Sharpe units; 1.0 fallback).
      bars_per_year:     The conversion factor used.
    """
    dsr: float
    sr_candidate: float
    sr_std: float
    sr_zero_expected: float
    t: int
    skew: float
    kurt: float
    n_trials: int
    bars_per_year: float
    sr_candidate_per_bar: float
    sr_zero_expected_per_bar: float
    sr_std_annualised: float
    sr_var_trials: float
    # ── BK-0022 v3 fields (additive, defaulted so v2 callers are unaffected)
    #: Which null produced `dsr`. NULL_V2_FAMILY or NULL_V3_SAMPLING_HAC.
    null_model: str = NULL_V2_FAMILY
    #: Newey-West inflation applied to eq.7's V and eq.9's variance.
    #: 1.0 under v2 (no HAC correction), >= 1.0 under v3.
    lrv_ratio: float = 1.0
    #: Bartlett lag actually used (0 when no HAC correction was applied).
    hac_lag: int = 0
    #: Median trade holding time in bars, as supplied by the caller. Feeds
    #: the lag via max(HAC_MIN_LAG, median_hold_bars); 0 when unknown.
    median_hold_bars: int = 0
    #: Family trial count including this trial, before the BK-0001 allowance.
    n_family: int = 0
    #: The N actually fed to the Gumbel term (families.N_INTERIM_MULTIPLIER).
    n_used: int = 0
    #: DSR under the v2 family null, for the transition record; NaN if unset.
    dsr_v2: float = float("nan")


class DSRError(RuntimeError):
    """A DSR runtime problem: insufficient sample, non-finite inputs,
    n_trials < 1, bad bars_per_year / sr_var_trials, or sr_var
    non-positive (skew/kurt/SR combination that breaks the BLP
    variance formula).  Indicates the deflation is statistically
    meaningless on these inputs."""


# ── Core computation ─────────────────────────────────────────────────────────

def deflated_sharpe(
    sr_candidate: float,
    returns: np.ndarray,
    n_trials: int,
    *,
    bars_per_year: float,
    sr_var_trials: float = 1.0,
    null_model: Optional[str] = None,
    hac_lag: Optional[int] = None,
    median_hold_bars: int = 0,
    n_family: int = 0,
) -> DSRResult:
    """Compute the Deflated Sharpe Ratio.

    Args:
      sr_candidate:  The ANNUALISED Sharpe being put forward as the
                     claim.  Pass the engine-reported full-window
                     Sharpe (the headline backtest number), NOT a
                     block-Sharpe mean or other CV statistic.  This
                     keeps `dsr_validation` and `dsr_holdout`
                     symmetric — both deflate the headline claim,
                     only the return series differs in provenance.
      returns:       Per-bar return series underlying the candidate.
                     For `dsr_validation`: concatenate
                     `CPCVResult.per_block_returns`, skipping empty
                     arrays.  For `dsr_holdout`: holdout-window
                     `equity_curve.pct_change().dropna()`.
                     T = len(this).
      n_trials:      Multiple-testing trial count.  Gate spec v2:
                     the per-FAMILY count from
                     `backtest.families.family_sharpe_stats` plus 1
                     for the trial being deflated.  Must be ≥ 1.
      bars_per_year: REQUIRED (v2 contract change).  Bars per year of
                     the return series, e.g. 8766 for 1h, 365.25 for
                     1d.  Use `bars_per_year_for_timeframe` /
                     `bars_per_year_from_candle_hours`.  The
                     annualised `sr_candidate` is converted to
                     per-bar before the BLP eq.7/9 formulas.
      sr_var_trials: V[{SR_n}] — realized variance of observed
                     ANNUALISED Sharpes across trials in the same
                     strategy family (BLP eq.7's variance term).
                     Default 1.0 = the conservative fallback for
                     families with < 2 finite trials.  Must be ≥ 0.

    Returns:
      DSRResult with `dsr` ∈ [0, 1] and intermediate quantities in
      both unit systems.

    Raises:
      DSRError: T < 30, n_trials < 1, non-finite inputs, bad
                bars_per_year / sr_var_trials, or sr_var
                non-positive.
    """
    # 1. Input validation.
    if n_trials < 1:
        raise DSRError(f"n_trials must be ≥ 1; got {n_trials}")
    if not math.isfinite(bars_per_year) or bars_per_year <= 0:
        raise DSRError(
            f"bars_per_year must be finite and > 0; got {bars_per_year}"
        )
    if not math.isfinite(sr_var_trials) or sr_var_trials < 0:
        raise DSRError(
            f"sr_var_trials must be finite and ≥ 0; got {sr_var_trials}"
        )
    # Resolved at CALL time (not frozen as a def-time default) so the
    # active null can be pinned by setting DEFAULT_NULL_MODEL — which is how
    # the legacy v2 tests keep asserting the v2 arithmetic they were written
    # for, without this module having to carry two code paths at every site.
    null_model = DEFAULT_NULL_MODEL if null_model is None else null_model
    if null_model not in _VALID_NULL_MODELS:
        raise DSRError(
            f"unknown null_model {null_model!r}; expected one of "
            f"{sorted(_VALID_NULL_MODELS)}"
        )
    arr = np.asarray(returns, dtype=float)
    t = arr.size
    if t < _MIN_SAMPLE_SIZE:
        raise DSRError(
            f"sample size T = {t} below floor of {_MIN_SAMPLE_SIZE}; "
            "DSR not statistically meaningful"
        )
    if not math.isfinite(sr_candidate) or not np.all(np.isfinite(arr)):
        raise DSRError(
            "non-finite values in inputs (sr_candidate or returns)"
        )

    # 2. Per-bar conversion (v2 units fix).  All BLP formulas below
    #    run on sr_pb; annualised echoes are derived at the end.
    sqrt_bpy = math.sqrt(bars_per_year)
    sr_pb = sr_candidate / sqrt_bpy

    # 2b. Null-model selection (BK-0022). Under v3 the eq.7 variance is the
    #     candidate's OWN sampling variance with a HAC inflation, and the
    #     SAME inflation multiplies the eq.9 denominator variance. One
    #     correction applied consistently to both terms is what makes the
    #     required Sharpe scale exactly as sqrt(lrv_ratio).
    if null_model == NULL_V3_SAMPLING_HAC:
        # Rule 1's lag is max(48 bars, MEDIAN TRADE HOLDING TIME in bars).
        # The 48-bar floor binds for a fast design, but the median-hold term
        # is what covers a slower one: a 15m strategy holding over 12h, or a
        # 1h trend strategy holding over 2 days, both exceed 48 BARS, and a
        # Bartlett lag shorter than one holding period cannot see the
        # autocorrelation that holding induces.
        _want = max(HAC_MIN_LAG, int(median_hold_bars or 0))
        if hac_lag is not None:
            _want = max(_want, int(hac_lag))
        lrv = newey_west_lrv_ratio(arr, _want)
        lag_used = int(min(max(_want, 1), max(t - 2, 1)))
        sr_var_eq7 = sampling_sr_var_annualised(bars_per_year, t, lrv)
    else:
        lrv = 1.0
        lag_used = 0
        sr_var_eq7 = float(sr_var_trials)

    # 3. Higher moments (Pearson convention; Gaussian kurt = 3).
    skew = float(stats.skew(arr))
    kurt = float(stats.kurtosis(arr, fisher=False))

    # 4. SE of the per-bar SR estimator (BLP eq. 9).
    sr_var = lrv * (
        1.0
        - skew * sr_pb
        + (kurt - 1.0) / 4.0 * sr_pb ** 2
    ) / (t - 1)
    if sr_var <= 0 or not math.isfinite(sr_var):
        raise DSRError(
            f"sr_var = {sr_var} non-positive or non-finite "
            f"(skew={skew}, kurt={kurt}, sr_pb={sr_pb}, T={t})"
        )
    sr_std_pb = math.sqrt(sr_var)

    # 5. E[max | null, N trials] (BLP eq. 7), scaled by the realized
    #    cross-trial Sharpe dispersion.  V[{SR_n}] is measured on
    #    ANNUALISED Sharpes (that is what trials.log records), so the
    #    Gumbel product is annualised; convert to per-bar for the z.
    if n_trials == 1:
        # No multiple-testing inflation: skip the Gumbel approximation
        # (degenerate at N=1, since norm.ppf(1 - 1/1) = +inf) and
        # deflate against a null Sharpe of zero.
        sr_zero_ann = 0.0
    else:
        sr_zero_ann = math.sqrt(sr_var_eq7) * _gumbel_expected_max(n_trials)
    sr_zero_pb = sr_zero_ann / sqrt_bpy

    z_score = (sr_pb - sr_zero_pb) / sr_std_pb
    dsr = float(stats.norm.cdf(z_score))

    return DSRResult(
        dsr=dsr,
        sr_candidate=float(sr_candidate),
        sr_std=float(sr_std_pb),
        sr_zero_expected=float(sr_zero_ann),
        t=int(t),
        skew=skew,
        kurt=kurt,
        n_trials=int(n_trials),
        bars_per_year=float(bars_per_year),
        sr_candidate_per_bar=float(sr_pb),
        sr_zero_expected_per_bar=float(sr_zero_pb),
        sr_std_annualised=float(sr_std_pb * sqrt_bpy),
        sr_var_trials=float(sr_var_eq7),
        null_model=null_model,
        lrv_ratio=float(lrv),
        hac_lag=int(lag_used),
        median_hold_bars=int(median_hold_bars or 0),
        n_family=int(n_family),
        n_used=int(n_trials),
    )


def required_annual_sharpe_for_dsr(
    n_trials: int,
    *,
    bars_per_year: float,
    t: int,
    lrv_ratio: float = 1.0,
    sr_var_trials: Optional[float] = None,
    null_model: Optional[str] = None,
    dsr_target: float = 0.95,
    skew: float = 0.0,
    kurt: float = 3.0,
) -> float:
    """The minimum ANNUALISED Sharpe that reaches ``dsr_target``.

    The gate inverted. This is the "bar" the BK-0022 investigation and the
    pre-flight power gate both quote, and it lives here rather than in a
    script so the number the gate enforces and the number a report claims
    come from one implementation.

    Under ``v3_sampling_hac`` the bar scales EXACTLY as
    ``sqrt(lrv_ratio)``, because the HAC factor multiplies both eq.7's V
    and eq.9's variance — that identity is what
    ``test_bar_scales_as_sqrt_lrv`` pins.

    ``skew=0, kurt=3`` is the Gaussian case; the moment terms shift the
    result by O(sr_pb) and are negligible near SR = 0 (confirmed
    numerically in ``test_moment_terms_are_negligible_near_zero``).
    """
    null_model = DEFAULT_NULL_MODEL if null_model is None else null_model
    if null_model not in _VALID_NULL_MODELS:
        raise DSRError(f"unknown null_model {null_model!r}")
    if t < 2:
        raise DSRError(f"t must be >= 2; got {t}")
    sqrt_bpy = math.sqrt(bars_per_year)
    z_req = float(stats.norm.ppf(dsr_target))

    if null_model == NULL_V3_SAMPLING_HAC:
        v_eq7 = sampling_sr_var_annualised(bars_per_year, t, lrv_ratio)
        hac = float(lrv_ratio)
    else:
        if sr_var_trials is None:
            raise DSRError("v2 requires an explicit sr_var_trials")
        v_eq7 = float(sr_var_trials)
        hac = 1.0

    sr_zero_pb = (
        0.0 if n_trials <= 1
        else math.sqrt(max(v_eq7, 0.0)) * _gumbel_expected_max(n_trials) / sqrt_bpy
    )

    sr_pb = sr_zero_pb
    for _ in range(60):
        var_term = 1.0 - skew * sr_pb + (kurt - 1.0) / 4.0 * sr_pb ** 2
        sr_std_pb = math.sqrt(hac * max(var_term, 1e-12) / (t - 1))
        sr_pb = sr_zero_pb + z_req * sr_std_pb
    return sr_pb * sqrt_bpy


# ── CPCV adapter ─────────────────────────────────────────────────────────────

def _bars_per_year_from_cpcv(
    result: CPCVResult,
    bars_per_year: Optional[float],
) -> float:
    """Resolve bars_per_year for a CPCV adapter call: explicit wins;
    otherwise derive exactly from the CPCVResult's candle duration
    (populated by every v2 runner).  Raises DSRError when neither is
    available — silently guessing a frequency is how the v1 units bug
    survived for a year."""
    if bars_per_year is not None:
        return float(bars_per_year)
    cdh = getattr(result, "candle_duration_h", None)
    if cdh is None:
        raise DSRError(
            "bars_per_year not supplied and CPCVResult.candle_duration_h "
            "is unset (pre-v2 result object?).  Pass bars_per_year "
            "explicitly, e.g. bars_per_year_for_timeframe('1d')."
        )
    return bars_per_year_from_candle_hours(float(cdh))


def dsr_from_cpcv_result(
    result: CPCVResult,
    strategy_id: str,
    sr_candidate: float,
    bars_per_year: Optional[float] = None,
    *,
    null_model: Optional[str] = None,
    hac_lag: Optional[int] = None,
    median_hold_bars: int = 0,
) -> DSRResult:
    """Compute DSR from a CPCV block-Sharpe run plus trials.log lookup.

    Concatenates valid (non-empty) per-block return arrays into a
    single return series, fetches the per-FAMILY trial count and
    cross-trial Sharpe variance via
    `backtest.families.family_sharpe_stats` (gate spec v2; the
    pre-v2 per-strategy `count_trials_for_dsr` underestimated N for
    families probed through many sibling strategies), and delegates
    to `deflated_sharpe`.

    Args:
      result:        CPCVResult from `run_cpcv`.
      strategy_id:   Strategy ID for the family lookup.
      sr_candidate:  REQUIRED.  Pass the engine-reported full-dev-
                     window ANNUALISED Sharpe (headline number from
                     the iteration backtest), NOT
                     `result.sharpe_distribution['mean']`.  The mean
                     across blocks is a CV statistic; the headline
                     is what's being claimed and what BLP deflates.
      bars_per_year: Optional explicit bar frequency.  When omitted,
                     derived exactly from
                     `result.candle_duration_h` (set by every v2
                     CPCV runner from the data's own index).

    Returns:
      DSRResult.

    Raises:
      DSRError: all blocks empty, missing frequency information,
                plus everything `deflated_sharpe` raises.
    """
    # Lazy import to dodge any future circular-import risk.
    from backtest import families as _families

    valid = [r for r in result.per_block_returns if r.size > 0]
    if not valid:
        raise DSRError(
            "CPCVResult has no valid (non-empty) per-block returns; "
            "DSR cannot be computed.  Did run_cpcv enter the > 50 % "
            "NaN branch?"
        )
    concat = np.concatenate(valid)
    bpy = _bars_per_year_from_cpcv(result, bars_per_year)

    null_model = DEFAULT_NULL_MODEL if null_model is None else null_model
    stats_f = _families.family_sharpe_stats(strategy_id)
    # +1: the trial being deflated is itself part of the budget
    # (pre-append convention, same as the May-2026 trial scripts).
    n_family = max(stats_f.n_trials + 1, 1)
    # BK-0001 allowance, now PER FAMILY and permanent; see
    # families.n_trials_allowance.
    n_used = _families.n_trials_allowance(stats_f.family, n_family)

    result = deflated_sharpe(
        sr_candidate=sr_candidate,
        returns=concat,
        n_trials=n_used if null_model == NULL_V3_SAMPLING_HAC else n_family,
        bars_per_year=bpy,
        sr_var_trials=stats_f.sr_var,
        null_model=null_model,
        hac_lag=hac_lag,
        median_hold_bars=median_hold_bars,
        n_family=n_family,
    )

    # Compute the OLD null's value alongside, so every new row can carry
    # both and the two nulls stay comparable without a schema change
    # (BK-0022 rule 3). Never allowed to fail the trial: the v2 number is a
    # transition record, not a gate.
    dsr_v2 = float("nan")
    if null_model == NULL_V3_SAMPLING_HAC:
        try:
            dsr_v2 = deflated_sharpe(
                sr_candidate=sr_candidate,
                returns=concat,
                n_trials=n_family,
                bars_per_year=bpy,
                sr_var_trials=stats_f.sr_var,
                null_model=NULL_V2_FAMILY,
            ).dsr
        except DSRError:
            pass
    return replace(result, dsr_v2=dsr_v2)


def dsr_notes_marker(result: DSRResult) -> str:
    """The BK-0022 rule-3 transition marker for a trial row's notes field.

    Returns, e.g.::

        dsr_null=v3_sampling_hac; lrv_ratio=1.0683; hac_lag=48;
        median_hold_bars=9; n_family=29; n_used=58; dsr_v2=0.000000

    Rule 3 requires every new row to record which null produced its DSR and
    what the old rule would have said, so the two are on file together. That
    is a NOTES convention rather than a trials.log schema change — the
    schema is sacred and this needed none.

    It lives here, not in each trial script, for the reason mandate D gives
    about constraints that are not in the prompt: a format every caller
    re-types is a format that drifts. One caller omitting ``dsr_v2`` would
    silently break the comparability the rule exists to guarantee.
    """
    return (
        f"dsr_null={result.null_model}; "
        f"lrv_ratio={result.lrv_ratio:.4f}; "
        f"hac_lag={result.hac_lag}; "
        f"median_hold_bars={result.median_hold_bars}; "
        f"n_family={result.n_family}; "
        f"n_used={result.n_used}; "
        f"dsr_v2={result.dsr_v2:.6f}"
    )


# ── Minimum Track Record Length (BLP eq. 13) ─────────────────────────────────
#
# MinTRL answers a different question from DSR: "given an observed Sharpe,
# how many bars of data do I need before I can call that Sharpe
# statistically distinguishable from zero?"  When T_observed < MinTRL the
# strategy is *under-tested* — a third gate state distinct from
# pass/fail per docs/validation_framework.md § "Minimum Track Record
# Length".  The Phase 3c gate logic decides what to do (typically: keep
# on paper, do not deploy live).
#
# This belongs in dsr.py because the math is from the same paper as DSR
# (Bailey & López de Prado 2014, eq. 13 vs eqs. 7+9) and it consumes the
# same skew/kurt/T inputs.  The "sacred harness" restriction is on
# semantics (validation correctness), not file boundaries.


@dataclass(frozen=True)
class MinTRLResult:
    """Outcome of one MinTRL computation.

    Attributes:
      min_trl:        Minimum required sample size, in bars (per-bar
                      units — v2 units fix; pre-fix persisted values
                      are units-invalid).
      t_observed:     The actual sample size of the input returns.
      under_tested:   True iff t_observed < min_trl.  This is the
                      third gate state per validation_framework.md
                      § Minimum Track Record Length — distinct from
                      DSR pass/fail and used by Phase 3c gate logic.
      sr_candidate:   The ANNUALISED Sharpe being judged (echoed for
                      trials.log consistency).
      sr_candidate_per_bar:  sr_candidate / sqrt(bars_per_year) — the
                      value eq.13 actually ran on.
      bars_per_year:  The conversion factor used.
      min_trl_years:  min_trl / bars_per_year — calendar-time reading
                      (frequency-independent to first order; see the
                      audit's MinTRL pre-check).
      skew:           Pearson skew of returns.
      kurt:           Pearson kurtosis (Gaussian = 3).
      confidence:     Confidence level (1 - α) used to derive Z_α.
                      Default 0.95 (one-sided), Z_α ≈ 1.6449.
    """
    min_trl: float
    t_observed: int
    under_tested: bool
    sr_candidate: float
    skew: float
    kurt: float
    confidence: float
    bars_per_year: float
    sr_candidate_per_bar: float
    min_trl_years: float


def min_track_record_length(
    sr_candidate: float,
    returns: np.ndarray,
    confidence: float = 0.95,
    *,
    bars_per_year: float,
) -> MinTRLResult:
    """Compute the minimum track record length for the candidate Sharpe.

    BLP eq. 13 (per-bar units):
        MinTRL = 1 + (1 - skew·SR_pb + (kurt-1)/4 · SR_pb²) · (Z_α / SR_pb)²

    Args:
      sr_candidate:  The ANNUALISED Sharpe being judged.  Pass the
                     engine-reported full-window Sharpe (same
                     convention as `deflated_sharpe`'s
                     `sr_candidate`) — the headline claim, not a CV
                     mean.  Converted to per-bar internally (v2
                     units fix).
      returns:       Per-bar return series.  T_observed = len(returns).
                     For dsr_validation context: concatenated
                     `CPCVResult.per_block_returns` (skip empty
                     entries).  For dsr_holdout context:
                     holdout-window
                     `equity_curve.pct_change().dropna()`.
      confidence:    One-sided confidence level (1 - α) for Z_α.
                     Default 0.95 → Z_α ≈ 1.6449.  Override with 0.99
                     for stricter under-tested triage.
      bars_per_year: REQUIRED (v2 contract change).  Bars per year of
                     the return series.

    Returns:
      MinTRLResult with `min_trl` (in bars), `t_observed`,
      `under_tested` flag, and the moments used.

    Raises:
      DSRError: T < 30, sr_candidate ≈ 0 (formula has SR in
                denominator — undefined at zero), non-finite inputs,
                confidence not in (0, 1), bad bars_per_year, or
                variance term non-positive.
    """
    if not (0.0 < confidence < 1.0):
        raise DSRError(
            f"confidence must be in (0, 1); got {confidence}"
        )
    if not math.isfinite(sr_candidate):
        raise DSRError("sr_candidate is non-finite")
    if not math.isfinite(bars_per_year) or bars_per_year <= 0:
        raise DSRError(
            f"bars_per_year must be finite and > 0; got {bars_per_year}"
        )
    if abs(sr_candidate) < 1e-9:
        raise DSRError(
            f"sr_candidate ≈ 0 ({sr_candidate}); MinTRL undefined "
            "(formula has SR in denominator — 'how long to be sure "
            "the Sharpe is non-zero' is undefined when the Sharpe "
            "itself is zero)"
        )

    arr = np.asarray(returns, dtype=float)
    t_observed = arr.size
    if t_observed < _MIN_SAMPLE_SIZE:
        raise DSRError(
            f"T_observed = {t_observed} below floor of "
            f"{_MIN_SAMPLE_SIZE}; moments unreliable"
        )
    if not np.all(np.isfinite(arr)):
        raise DSRError("non-finite values in returns")

    sqrt_bpy = math.sqrt(bars_per_year)
    sr_pb = sr_candidate / sqrt_bpy

    skew_val = float(stats.skew(arr))
    kurt_val = float(stats.kurtosis(arr, fisher=False))
    z_alpha = float(stats.norm.ppf(confidence))

    # Eq. 13 squares (Z_α / SR), so the formula is symmetric in |SR|.
    # Use abs() on the SR term so the result stays positive for
    # negative-edge strategies — same number, different
    # interpretation (length to be confidently negative).
    sr_abs = abs(sr_pb)
    variance_term = (
        1.0
        - skew_val * sr_pb
        + (kurt_val - 1.0) / 4.0 * sr_pb ** 2
    )
    if variance_term <= 0 or not math.isfinite(variance_term):
        raise DSRError(
            f"variance term {variance_term} non-positive or "
            f"non-finite (skew={skew_val}, kurt={kurt_val}, "
            f"sr_pb={sr_pb}); MinTRL undefined"
        )

    min_trl = 1.0 + variance_term * (z_alpha / sr_abs) ** 2
    under_tested = t_observed < min_trl

    return MinTRLResult(
        min_trl=float(min_trl),
        t_observed=int(t_observed),
        under_tested=bool(under_tested),
        sr_candidate=float(sr_candidate),
        skew=skew_val,
        kurt=kurt_val,
        confidence=float(confidence),
        bars_per_year=float(bars_per_year),
        sr_candidate_per_bar=float(sr_pb),
        min_trl_years=float(min_trl / bars_per_year),
    )


def mintrl_from_cpcv_result(
    result: CPCVResult,
    sr_candidate: float,
    confidence: float = 0.95,
    bars_per_year: Optional[float] = None,
) -> MinTRLResult:
    """Compute MinTRL from a CPCV block-Sharpe run.

    Same input contract as `dsr_from_cpcv_result`: concatenate valid
    (non-empty) per-block return arrays into a single return series,
    delegate to `min_track_record_length`.  No `trials.log` lookup —
    MinTRL is per-strategy, not multi-test.

    Args:
      result:        CPCVResult from `run_cpcv`.
      sr_candidate:  REQUIRED.  Engine-reported full-dev-window
                     ANNUALISED Sharpe — the headline number, not a
                     CV mean.
      confidence:    Forwarded to `min_track_record_length`.
      bars_per_year: Optional explicit bar frequency; derived from
                     `result.candle_duration_h` when omitted.

    Returns:
      MinTRLResult.

    Raises:
      DSRError: all blocks empty, missing frequency information, plus
                everything `min_track_record_length` raises.
    """
    valid = [r for r in result.per_block_returns if r.size > 0]
    if not valid:
        raise DSRError(
            "CPCVResult has no valid per-block returns; MinTRL "
            "cannot be computed."
        )
    concat = np.concatenate(valid)
    bpy = _bars_per_year_from_cpcv(result, bars_per_year)
    return min_track_record_length(
        sr_candidate=sr_candidate,
        returns=concat,
        confidence=confidence,
        bars_per_year=bpy,
    )
