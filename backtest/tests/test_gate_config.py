"""The v2 economic gate, the per-bar series requirement, and the HAC lag.

Owner authorization 2026-11-29 (BK-0022 follow-up). Each criterion gets a
test that CAN fail: one input that clears it and one that does not, so a
threshold silently going missing shows up here.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from backtest import dsr as D
from backtest import families as F
from backtest import gate_config as G


BPY_15M = D.bars_per_year_for_timeframe("15m")


def _equity(returns: np.ndarray, pot: float = 10_000.0) -> pd.Series:
    idx = pd.date_range("2020-01-01", periods=returns.size + 1,
                        freq="15min", tz="UTC")
    return pd.Series(pot * np.cumprod(np.concatenate([[1.0], 1.0 + returns])),
                     index=idx)


def _flat_metrics(**over) -> dict:
    base = dict(
        net_profit_usdt=1_000.0, profit_factor=1.5, n_trades=500,
        max_dd_pct=20.0, sharpe_1x=1.0, sharpe_2x=0.4,
    )
    base.update(over)
    return base


# ── item 3: the drawdown cap moved 30 -> 50 ─────────────────────────────────

def test_drawdown_cap_is_fifty_not_thirty():
    assert G.MAX_DRAWDOWN_PCT == 50.0


def test_drawdown_between_thirty_and_fifty_now_passes():
    """The owner's stated tolerance: a loss under 50% is acceptable if the
    expected profit is data-backed. A 40% drawdown failed under v1 and
    passes under v2 — which is the whole point of the change, so it is
    asserted rather than assumed."""
    r = G.evaluate_economic_gate(**_flat_metrics(max_dd_pct=40.0))
    assert r["criteria"]["drawdown_ok"] is True


def test_drawdown_above_fifty_still_fails():
    r = G.evaluate_economic_gate(**_flat_metrics(max_dd_pct=50.1))
    assert r["criteria"]["drawdown_ok"] is False
    assert r["all_pass"] is False


# ── item 3: the new net-Sharpe floors ───────────────────────────────────────

def test_net_sharpe_1x_floor_is_half():
    assert G.MIN_NET_SHARPE_1X == 0.5
    assert G.evaluate_economic_gate(
        **_flat_metrics(sharpe_1x=0.5))["criteria"]["net_sharpe_1x_ok"] is True
    assert G.evaluate_economic_gate(
        **_flat_metrics(sharpe_1x=0.49))["criteria"]["net_sharpe_1x_ok"] is False


def test_net_sharpe_2x_must_be_strictly_positive():
    """Strictly > 0, not >= 0: a design that merely breaks even at double
    costs has no margin at all."""
    assert G.evaluate_economic_gate(
        **_flat_metrics(sharpe_2x=0.0))["criteria"]["net_sharpe_2x_ok"] is False
    assert G.evaluate_economic_gate(
        **_flat_metrics(sharpe_2x=0.01))["criteria"]["net_sharpe_2x_ok"] is True


def test_non_finite_sharpe_fails_rather_than_passes():
    """A NaN Sharpe must not sneak through a `>=` comparison."""
    r = G.evaluate_economic_gate(**_flat_metrics(sharpe_1x=float("nan")))
    assert r["criteria"]["net_sharpe_1x_ok"] is False


# ── item 3: the benchmark criterion ─────────────────────────────────────────

def test_beats_benchmark_on_sharpe():
    rng = np.random.default_rng(1)
    # Strategy: steady positive drift, low vol -> high Sharpe.
    strat = _equity(rng.normal(2e-5, 1e-4, 4000))
    # Benchmark: same drift, far more vol -> lower Sharpe.
    bm_close = _equity(rng.normal(2e-5, 1e-3, 4000))
    r = G.evaluate_economic_gate(
        **_flat_metrics(),
        strategy_equity=strat, benchmark_close=bm_close,
        bars_per_year=BPY_15M,
    )
    assert r["criteria"]["beats_benchmark"] is True
    assert r["values"]["benchmark"]["beats_on_sharpe"] is True


def test_loses_to_benchmark_on_both_fails():
    rng = np.random.default_rng(2)
    strat = _equity(rng.normal(-1e-5, 1e-3, 4000))      # negative drift
    bm_close = _equity(rng.normal(5e-5, 1e-4, 4000))    # strong, smooth
    r = G.evaluate_economic_gate(
        **_flat_metrics(),
        strategy_equity=strat, benchmark_close=bm_close,
        bars_per_year=BPY_15M,
    )
    assert r["criteria"]["beats_benchmark"] is False
    assert r["all_pass"] is False


def test_benchmark_is_skipped_not_passed_when_absent():
    """A missing benchmark must read as UNDECIDED. Defaulting it to True
    would let an absent input clear a criterion."""
    r = G.evaluate_economic_gate(**_flat_metrics())
    assert r["criteria"]["beats_benchmark"] is None
    assert "beats_benchmark" in r["undecided"]


def test_calmar_is_cagr_over_drawdown():
    idx = pd.date_range("2020-01-01", periods=1001, freq="15min", tz="UTC")
    # Monotone growth: zero drawdown -> Calmar undefined, not infinite.
    eq = pd.Series(np.linspace(10_000, 12_000, 1001), index=idx)
    assert math.isnan(G.calmar(eq, BPY_15M))
    # With a drawdown, Calmar is finite and equals cagr/dd.
    eq2 = eq.copy()
    eq2.iloc[500:600] *= 0.8
    c = G.calmar(eq2, BPY_15M)
    assert math.isfinite(c)
    assert c == pytest.approx(
        G.cagr_pct(eq2, BPY_15M) / G.max_drawdown_pct(eq2)
    )


def test_cagr_is_nan_for_a_wiped_out_pot():
    """A pot that reaches zero has no meaningful growth rate; reporting one
    would be fiction."""
    idx = pd.date_range("2020-01-01", periods=100, freq="15min", tz="UTC")
    eq = pd.Series(np.linspace(10_000, 0.0, 100), index=idx)
    assert math.isnan(G.cagr_pct(eq, BPY_15M))


# ── item 3: unchanged criteria stay unchanged ───────────────────────────────

def test_profit_factor_and_trade_floor_are_unchanged():
    assert G.MIN_PROFIT_FACTOR == 1.2
    assert G.MIN_TRADES == 200
    assert G.evaluate_economic_gate(
        **_flat_metrics(profit_factor=1.19))["criteria"]["profit_factor_ok"] is False
    assert G.evaluate_economic_gate(
        **_flat_metrics(n_trades=199))["criteria"]["trade_count_ok"] is False


def test_gate_version_is_recorded_on_every_evaluation():
    r = G.evaluate_economic_gate(**_flat_metrics())
    assert r["values"]["gate_version"] == G.GATE_VERSION
    assert "2026-11-29" in G.GATE_VERSION


# ── item 1: the per-bar series requirement ──────────────────────────────────

def test_missing_per_bar_series_raises(tmp_path):
    with pytest.raises(G.GateError, match="per-bar return series missing"):
        G.assert_per_bar_series_persisted("deadbeef", directory=tmp_path)


def test_present_per_bar_series_passes(tmp_path):
    (tmp_path / "abc123.parquet").write_bytes(b"not really parquet")
    assert G.assert_per_bar_series_persisted(
        "abc123", directory=tmp_path
    ).name == "abc123.parquet"


def test_the_error_says_why_it_matters():
    """lrv_ratio=1.0 is the FLOOR, so a missing series buys the loosest
    gate. The message has to say that, or the next person will treat the
    check as bureaucracy and disable it."""
    try:
        G.assert_per_bar_series_persisted("x", directory="does/not/exist")
    except G.GateError as e:
        msg = str(e)
    assert "FLOOR" in msg and "loosest" in msg


# ── item 2: the median-hold term in the HAC lag ─────────────────────────────

def test_floor_binds_for_a_fast_design():
    rng = np.random.default_rng(10)
    r = rng.normal(0, 0.01, 4000)
    out = D.deflated_sharpe(1.0, r, 29, bars_per_year=BPY_15M,
                            median_hold_bars=9)
    assert out.hac_lag == D.HAC_MIN_LAG == 48
    assert out.median_hold_bars == 9


def test_median_hold_binds_above_the_floor():
    """The case the owner named: a 15m strategy holding over 12 h, or a 1h
    trend strategy holding over 2 days, exceeds 48 BARS — so the
    median-hold term, not the floor, sets the lag."""
    rng = np.random.default_rng(11)
    r = rng.normal(0, 0.01, 6000)
    # 15m bars, 12h hold = 48 bars exactly -> floor still binds.
    assert D.deflated_sharpe(
        1.0, r, 29, bars_per_year=BPY_15M, median_hold_bars=48
    ).hac_lag == 48
    # 15m bars, 24h hold = 96 bars -> the hold term binds.
    assert D.deflated_sharpe(
        1.0, r, 29, bars_per_year=BPY_15M, median_hold_bars=96
    ).hac_lag == 96
    # 1h bars, 2 days = 48 bars; 4 days = 96 bars -> binds.
    bpy_1h = D.bars_per_year_for_timeframe("1h")
    assert D.deflated_sharpe(
        1.0, r, 29, bars_per_year=bpy_1h, median_hold_bars=96
    ).hac_lag == 96


def test_a_longer_lag_sees_more_dependence_and_is_stricter():
    """On a long-memory series, a lag that covers the holding period finds
    autocorrelation that a 48-bar lag misses — so the bar rises. If this
    failed, the median-hold term would be decorative."""
    rng = np.random.default_rng(12)
    e = rng.normal(0, 1, 60_000)
    x = np.zeros_like(e)
    for i in range(1, x.size):
        x[i] = 0.995 * x[i - 1] + e[i]       # very persistent
    short = D.newey_west_lrv_ratio(x, 48)
    long_ = D.newey_west_lrv_ratio(x, 400)
    assert long_ > short > 1.0
    bar_short = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=x.size, lrv_ratio=short
    )
    bar_long = D.required_annual_sharpe_for_dsr(
        29, bars_per_year=BPY_15M, t=x.size, lrv_ratio=long_
    )
    assert bar_long > bar_short


def test_marker_carries_median_hold_bars():
    rng = np.random.default_rng(13)
    r = rng.normal(0, 0.01, 3000)
    out = D.deflated_sharpe(1.0, r, 29, bars_per_year=BPY_15M,
                            median_hold_bars=77, n_family=15)
    assert "median_hold_bars=77" in D.dsr_notes_marker(out)


# ── item 4: the per-family permanent allowance ──────────────────────────────

def test_allowance_is_at_least_twice_the_family_count():
    for fam in ("carry", "reversal", "trend-tsmom", "microstructure-orderflow"):
        for n in (1, 3, 10, 29):
            assert F.n_trials_allowance(fam, n) >= 2 * n


def test_allowance_uses_the_estimate_where_it_exceeds_the_floor():
    """trend-tsmom has 5 documented missing pre-2026-05-05 trials, so at a
    small family count the estimate term beats the 2x floor."""
    n = 3
    assert F.ESTIMATED_MISSING_PRE_20260505["trend-tsmom"] == 5
    assert F.n_trials_allowance("trend-tsmom", n) == math.ceil(n + 1.5 * 5)
    assert F.n_trials_allowance("trend-tsmom", n) > 2 * n


def test_allowance_falls_back_to_the_floor_for_an_unlisted_family():
    assert F.n_trials_allowance("microstructure-orderflow", 29) == 58
    assert F.n_trials_allowance(None, 5) == 10


def test_estimate_totals_ten_documented_trials():
    """The ten Phase 3c dev_cpcv verdicts of 2026-04-26, one per
    original-portfolio strategy."""
    assert sum(F.ESTIMATED_MISSING_PRE_20260505.values()) == 10
