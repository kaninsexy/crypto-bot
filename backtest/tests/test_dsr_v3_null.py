"""BK-0022 v3 null — the four checks the authorization requires.

Owner authorization 2026-11-29, option (f): sampling-variance null with a
Newey-West autocorrelation correction, forward-only, N stays per-family
with a 2x interim allowance for BK-0001.

Rule 4 of that authorization asks for exactly three properties; (d) below
is rule 5's numerical confirmation that the eq.9 moment terms are
negligible near SR = 0. Each is written so it CAN fail.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from backtest import families as F
from backtest import dsr as D


BPY_15M = D.bars_per_year_for_timeframe("15m")
T_DEV_4Y = int(4 * BPY_15M)


# ── rule 4(a): lrv=1, N=29, 4y 15m reproduces the 1.85 bar ──────────────────

def test_bar_reproduces_1p85_at_lrv_one():
    bar = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=1.0
    )
    assert bar == pytest.approx(1.85, abs=0.01), bar


def test_theory_variance_is_the_audits_own_se():
    """V's iid part must be bpy/(T-1) — the SE
    docs/gate_recalibration_audit_2026-06.md quotes for its own S2
    computation ("SE = sqrt(bpy/(T-1)) ~ 0.63-0.65"). If this drifts, the
    runtime path and the audit are measuring different things again, which
    is the defect BK-0022 is about."""
    v = D.sampling_sr_var_annualised(BPY_15M, T_DEV_4Y, 1.0)
    assert v == pytest.approx(BPY_15M / (T_DEV_4Y - 1))
    assert math.sqrt(v) == pytest.approx(0.5, abs=0.01)   # 4-year window


# ── rule 4(b): the bar scales as sqrt(lrv_ratio) ────────────────────────────

@pytest.mark.parametrize("lrv", [1.0, 1.5, 2.0, 4.0, 9.0])
def test_bar_scales_as_sqrt_lrv_exactly_when_the_moment_term_is_constant(lrv):
    """With ``skew=0, kurt=1`` the eq.9 variance term is identically 1, and
    the sqrt(lrv) scaling is then EXACT — which isolates the mechanism from
    the moment correction.

    The scaling is exact because the HAC factor multiplies eq.7's V and
    eq.9's variance, so both terms of
    ``required = sr_zero_pb + z * sr_std_pb`` carry sqrt(lrv).
    """
    kw = dict(bars_per_year=BPY_15M, t=T_DEV_4Y, skew=0.0, kurt=1.0)
    base = D.required_annual_sharpe_for_dsr(29, lrv_ratio=1.0, **kw)
    got = D.required_annual_sharpe_for_dsr(29, lrv_ratio=lrv, **kw)
    assert got == pytest.approx(base * math.sqrt(lrv), rel=1e-12)


@pytest.mark.parametrize("lrv", [1.5, 2.0, 4.0, 9.0])
def test_bar_scales_as_sqrt_lrv_to_order_sr_squared_in_the_gaussian_case(lrv):
    """Under the Gaussian default (kurt = 3) the eq.9 variance term is
    ``1 + 0.5 * sr_pb**2``, which grows with the bar itself, so the sqrt
    scaling holds only to O(sr_pb^2) rather than exactly.

    Measured here: the deviation is < 1e-4 relative even at lrv = 9, where
    the bar reaches ~5.56. The authorization's "raises the bar by
    sqrt(LRV_ratio)" is therefore correct to four decimal places, and this
    test records the exact size of the approximation rather than hiding it
    behind a loose tolerance.
    """
    base = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=1.0
    )
    got = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=lrv
    )
    predicted = base * math.sqrt(lrv)
    assert got == pytest.approx(predicted, rel=2e-4)
    # And the deviation is UPWARD: the moment term makes the real bar
    # slightly stricter than the sqrt rule, never looser.
    assert got >= predicted


def test_hac_applies_to_both_eq7_and_eq9():
    """The sqrt scaling above only holds because the SAME lrv multiplies
    eq.7's V and eq.9's variance. Applying it to one and not the other
    would break the identity — so this asserts the mechanism, not just the
    outcome."""
    rng = np.random.default_rng(4)
    r = rng.normal(0, 0.01, 4000)
    a = D.deflated_sharpe(1.0, r, 29, bars_per_year=BPY_15M,
                          null_model=D.NULL_V3_SAMPLING_HAC)
    # sr_var_trials echoes eq.7's V, sr_std echoes eq.9's SE.
    v_expected = D.sampling_sr_var_annualised(BPY_15M, r.size, a.lrv_ratio)
    assert a.sr_var_trials == pytest.approx(v_expected)
    # eq.9's per-bar SE must carry sqrt(lrv) too.
    b = D.deflated_sharpe(1.0, r, 29, bars_per_year=BPY_15M,
                          null_model=D.NULL_V2_FAMILY, sr_var_trials=1.0)
    assert a.sr_std == pytest.approx(b.sr_std * math.sqrt(a.lrv_ratio), rel=1e-9)


# ── rule 4(c): negative autocorrelation cannot loosen the gate ──────────────

def test_negative_autocorrelation_cannot_lower_the_bar():
    """A strongly mean-reverting series has LRV < sample variance, so an
    unfloored ratio would drop below 1.0 and make the gate LOOSER than the
    iid case. The floor forbids that."""
    rng = np.random.default_rng(5)
    e = rng.normal(0, 1, 20_000)
    # MA(1) with theta = -0.9: strong negative autocorrelation.
    x = e[1:] - 0.9 * e[:-1]
    ratio = D.newey_west_lrv_ratio(x, 48)
    assert ratio == 1.0, f"floor breached: {ratio}"

    bar = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=ratio
    )
    iid = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=1.0
    )
    assert bar >= iid


def test_floor_is_what_does_the_work():
    """Prove the floor is load-bearing: the UNfloored ratio on the same
    series really is below 1. Without this, the test above would pass even
    if the floor were removed and the estimator happened to return 1."""
    rng = np.random.default_rng(5)
    e = rng.normal(0, 1, 20_000)
    x = e[1:] - 0.9 * e[:-1]
    y = x - x.mean()
    t = y.size
    g0 = float(np.dot(y, y) / t)
    L = 48
    lrv = g0
    for k in range(1, L + 1):
        lrv += 2.0 * (1.0 - k / (L + 1.0)) * float(np.dot(y[k:], y[:-k]) / t)
    assert lrv / g0 < 1.0, "series is not negatively autocorrelated enough"


def test_positive_autocorrelation_raises_the_ratio():
    """And the correction must actually fire on the case it exists for:
    a held position induces positive serial correlation."""
    rng = np.random.default_rng(6)
    e = rng.normal(0, 1, 40_000)
    x = np.zeros_like(e)
    for i in range(1, x.size):
        x[i] = 0.9 * x[i - 1] + e[i]   # AR(1), phi = 0.9
    ratio = D.newey_west_lrv_ratio(x, 48)
    # Theoretical LRV/var for AR(1) is (1+phi)/(1-phi) = 19.
    assert ratio > 5.0, ratio


# ── rule 5: the eq.9 moment terms are negligible near SR = 0 ────────────────

def test_moment_terms_are_negligible_near_zero():
    """Rule 5 asks for this numerically. At per-bar SR ~ 0.01 the
    skew/kurtosis corrections shift the bar by << 0.01 annualised."""
    base = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=1.0,
        skew=0.0, kurt=3.0,
    )
    worst = 0.0
    for skew in (-1.0, -0.5, 0.0, 0.5, 1.0):
        for kurt in (3.0, 6.0, 12.0, 30.0):
            b = D.required_annual_sharpe_for_dsr(
                29, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=1.0,
                skew=skew, kurt=kurt,
            )
            worst = max(worst, abs(b - base))
    assert worst < 0.01, f"moment terms moved the bar by {worst:.4f}"


# ── default, validation, and the v2 path ────────────────────────────────────

def test_v3_is_the_default_for_new_trials():
    assert D.DEFAULT_NULL_MODEL == D.NULL_V3_SAMPLING_HAC


def test_v2_path_is_still_reachable_and_unchanged():
    """Forward-only means v2 must stay computable, so an existing row's
    arithmetic can be reproduced exactly."""
    rng = np.random.default_rng(7)
    r = rng.normal(0, 0.01, 3000)
    res = D.deflated_sharpe(1.0, r, 5, bars_per_year=BPY_15M,
                            sr_var_trials=6.407,
                            null_model=D.NULL_V2_FAMILY)
    assert res.lrv_ratio == 1.0
    assert res.hac_lag == 0
    assert res.sr_var_trials == pytest.approx(6.407)
    # sr_zero_expected = sqrt(V) * gumbel(N), unscaled by any HAC factor.
    assert res.sr_zero_expected == pytest.approx(
        math.sqrt(6.407) * D._gumbel_expected_max(5)
    )


def test_unknown_null_model_is_rejected():
    rng = np.random.default_rng(8)
    r = rng.normal(0, 0.01, 1000)
    with pytest.raises(D.DSRError, match="unknown null_model"):
        D.deflated_sharpe(1.0, r, 5, bars_per_year=BPY_15M,
                          null_model="v9_wishful")


def test_lrv_ratio_is_one_for_a_series_too_short_to_estimate():
    assert D.newey_west_lrv_ratio(np.array([0.1, -0.1]), 48) == 1.0
    assert D.newey_west_lrv_ratio(np.array([]), 48) == 1.0


# ── rule 2: the BK-0001 interim allowance ───────────────────────────────────

def test_n_interim_multiplier_is_two_and_documented():
    assert F.N_INTERIM_MULTIPLIER == 2


def test_doubling_n_costs_about_0p14_on_the_bar():
    """The authorization's claim that the 2x allowance is cheap, checked.
    The Gumbel term grows like sqrt(2 ln N), so doubling N barely moves
    the bar — which is what makes the interim allowance affordable."""
    single = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=1.0
    )
    doubled = D.required_annual_sharpe_for_dsr(
        58, bars_per_year=BPY_15M, t=T_DEV_4Y, lrv_ratio=1.0
    )
    assert doubled > single
    assert (doubled - single) == pytest.approx(0.14, abs=0.03), doubled - single


# ── rule 3: the notes marker ────────────────────────────────────────────────

def test_notes_marker_carries_every_required_field():
    rng = np.random.default_rng(9)
    r = rng.normal(0, 0.01, 3000)
    res = D.deflated_sharpe(1.0, r, 58, bars_per_year=BPY_15M,
                            null_model=D.NULL_V3_SAMPLING_HAC, n_family=29)
    marker = D.dsr_notes_marker(res)
    for field in ("dsr_null=v3_sampling_hac", "lrv_ratio=", "hac_lag=",
                  "n_family=29", "n_used=58", "dsr_v2="):
        assert field in marker, f"{field!r} missing from {marker!r}"
