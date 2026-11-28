"""Tests for White's Reality Check over a stationary bootstrap.

Each test is built so it CAN fail: a pure-noise family must not be
rejected, a genuinely strong family must be, and ignoring serial
dependence must visibly over-reject. A gate that says "significant" for
every input is not a gate.
"""

from __future__ import annotations

import numpy as np
import pytest

from backtest.reality_check import (
    RealityCheckError,
    align_performance,
    reality_check,
    stationary_bootstrap_indices,
)


# ── the bootstrap draw itself ───────────────────────────────────────────────

def test_bootstrap_indices_shape_and_range():
    rng = np.random.default_rng(1)
    idx = stationary_bootstrap_indices(500, 20.0, rng)
    assert idx.shape == (500,)
    assert idx.min() >= 0 and idx.max() < 500


def test_bootstrap_block_mean_controls_contiguity():
    """A larger mean block length must produce longer runs of +1 steps.

    This is the property the stationary bootstrap exists for; if it did
    not hold, `block_mean` would be a dead parameter and the serial
    dependence correction would be cosmetic.
    """
    rng = np.random.default_rng(2)

    def contiguous_frac(bm: float) -> float:
        idx = stationary_bootstrap_indices(20_000, bm, rng)
        steps = (np.diff(idx) == 1)
        return float(steps.mean())

    assert contiguous_frac(2.0) < contiguous_frac(50.0)


def test_bootstrap_rejects_bad_block_mean():
    rng = np.random.default_rng(3)
    with pytest.raises(RealityCheckError):
        stationary_bootstrap_indices(100, 0.5, rng)


# ── the test's size (it must NOT reject noise) ───────────────────────────────

def test_pure_noise_family_is_not_rejected():
    rng = np.random.default_rng(10)
    f = rng.normal(0.0, 1.0, size=(12, 2000))
    res = reality_check(f, block_mean=10.0, n_bootstrap=500)
    assert res.p_value > 0.10, f"noise rejected at p={res.p_value}"
    assert res.n_candidates == 12 and res.n_periods == 2000


def test_many_noisy_candidates_do_not_manufacture_significance():
    """The whole point of the Reality Check: the MAXIMUM of many noisy
    candidates is large by construction, and the null must know that."""
    rng = np.random.default_rng(11)
    f = rng.normal(0.0, 1.0, size=(60, 1500))
    res = reality_check(f, block_mean=10.0, n_bootstrap=500)
    assert res.p_value > 0.10, (
        f"60 noise candidates produced p={res.p_value}; the null is not "
        "accounting for the maximum"
    )


# ── the test's power (it MUST reject a real edge) ────────────────────────────

def test_strong_edge_is_rejected():
    rng = np.random.default_rng(12)
    f = rng.normal(0.0, 1.0, size=(12, 2000))
    f[7] += 0.20  # a large, genuine mean shift
    res = reality_check(f, block_mean=10.0, n_bootstrap=500)
    assert res.best_index == 7
    assert res.p_value < 0.01, f"real edge not detected (p={res.p_value})"


def test_p_value_is_monotone_in_effect_size():
    rng = np.random.default_rng(13)
    base = rng.normal(0.0, 1.0, size=(8, 1500))
    ps = []
    for shift in (0.0, 0.03, 0.10):
        f = base.copy()
        f[3] += shift
        ps.append(reality_check(f, block_mean=10.0, n_bootstrap=400).p_value)
    assert ps[0] >= ps[1] >= ps[2], f"p-value not monotone in effect: {ps}"


# ── dependence handling ─────────────────────────────────────────────────────

def test_ignoring_serial_dependence_over_rejects():
    """On autocorrelated series, block_mean=1 (an iid bootstrap) must give
    a SMALLER p-value than a dependence-aware block length.

    This is the Phase 4.F run-3 lesson in miniature: treating dependent
    observations as independent inflates significance. If this assertion
    failed, `block_mean` would not be doing the job it is in the
    pre-registration to do.
    """
    rng = np.random.default_rng(14)
    n, t, phi = 6, 3000, 0.95
    f = np.zeros((n, t))
    for k in range(n):
        e = rng.normal(0, 1, t)
        x = np.zeros(t)
        for i in range(1, t):
            x[i] = phi * x[i - 1] + e[i]
        f[k] = x
    f[0] += 0.08

    p_iid = reality_check(f, block_mean=1.0, n_bootstrap=400).p_value
    p_block = reality_check(f, block_mean=200.0, n_bootstrap=400).p_value
    assert p_iid < p_block, (
        f"iid bootstrap p={p_iid} not smaller than block p={p_block}; "
        "the dependence correction is inert"
    )


# ── input validation ────────────────────────────────────────────────────────

def test_rejects_short_series():
    with pytest.raises(RealityCheckError, match="too short"):
        reality_check(np.zeros((3, 10)), block_mean=5.0, n_bootstrap=50)


def test_rejects_non_finite():
    f = np.zeros((2, 100))
    f[0, 5] = np.nan
    with pytest.raises(RealityCheckError, match="non-finite"):
        reality_check(f, block_mean=5.0, n_bootstrap=50)


def test_rejects_wrong_dimensionality():
    with pytest.raises(RealityCheckError, match="2-D"):
        reality_check(np.zeros(100), block_mean=5.0, n_bootstrap=50)


def test_reproducible_for_a_fixed_seed():
    rng = np.random.default_rng(15)
    f = rng.normal(0, 1, size=(5, 800))
    a = reality_check(f, block_mean=10.0, n_bootstrap=300, seed=99)
    b = reality_check(f, block_mean=10.0, n_bootstrap=300, seed=99)
    assert a.p_value == b.p_value


# ── alignment ───────────────────────────────────────────────────────────────

def test_align_truncates_to_the_shortest():
    m = align_performance([np.arange(100.0), np.arange(60.0), np.arange(80.0)])
    assert m.shape == (3, 60)
    # Truncation keeps the LAST T periods, so the long series' tail survives.
    assert m[0, -1] == 99.0


def test_align_rejects_an_empty_series():
    with pytest.raises(RealityCheckError):
        align_performance([np.arange(10.0), np.array([])])
