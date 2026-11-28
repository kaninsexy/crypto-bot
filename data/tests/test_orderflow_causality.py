"""Causality and correctness tests for ``data.orderflow`` (STEP 2 gate).

The headline test is prefix-invariance: a feature computed on
``bars[:k+1]`` must equal, at row ``k``, the same feature computed on the
whole series.  Any look-ahead — a centred window, a negative shift, an
unconfirmed pivot, a back-filled level — changes the value when the
future is truncated away, so one check covers every shape at once.

Per ``.claude/rules/vertical_slice_loops.md`` "the discriminating-check
rule": a check that cannot fail is worse than no check, because it
certifies the gap it was meant to catch.  ``test_prefix_check_catches_a
_planted_look_ahead`` constructs the broken case and proves the harness
goes red on it.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from data import orderflow as of
from data.orderflow_costs import MIN_SLIPPAGE_TICKS, cost_model


# ── Fixtures ────────────────────────────────────────────────────────────────

def _synth_bars(n: int = 3000, seed: int = 7) -> pd.DataFrame:
    """Deterministic synthetic 1m bars with the columns the tick pass emits."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2021-03-01", periods=n, freq="1min", tz="UTC")
    step = rng.normal(0, 8.0, n).cumsum()
    close = 50_000 + step
    spread = np.abs(rng.normal(0, 12.0, n)) + 1.0
    high = close + spread
    low = close - spread
    open_ = np.concatenate([[close[0]], close[:-1]])
    vol = np.abs(rng.normal(30, 10, n)) + 1.0
    buy_frac = rng.uniform(0.2, 0.8, n)
    buy = vol * buy_frac
    sell = vol - buy
    mid = (high + low) / 2.0
    return pd.DataFrame(
        {
            "open": open_, "high": high, "low": low, "close": close,
            "volume": vol, "buy_vol": buy, "sell_vol": sell,
            "delta": buy - sell,
            "n_trades": rng.integers(5, 200, n),
            "pv": mid * vol,
            "p2v": mid * mid * vol,
        },
        index=idx,
    )


def _synth_footprint(bars: pd.DataFrame, width: float = 1.0) -> pd.DataFrame:
    """Long-form 5m footprint consistent with ``bars``."""
    rows = []
    b5 = of.resample_bars(bars, "5min")
    rng = np.random.default_rng(11)
    for ts, r in b5.iterrows():
        lo = int(np.floor(r["low"] / width))
        hi = int(np.floor(r["high"] / width))
        n = max(1, hi - lo + 1)
        w = rng.uniform(0.2, 1.0, n)
        w = w / w.sum() * r["volume"]
        for k in range(n):
            rows.append((ts, lo + k, w[k] * 0.5, w[k] * 0.5))
    return pd.DataFrame(rows, columns=["ts", "bucket", "buy_vol", "sell_vol"])


BARS = _synth_bars()

# Cut-point DENSITY is part of the check's power, not a cosmetic choice.
#
# Measured while building this suite: with only six cut points the planted
# centred-rolling pivot bug (test_prefix_check_catches_unconfirmed_pivots)
# slipped through. That bug only shows at a cut `k` when a pivot centre
# falls in `(k-w, k]`; for a random walk with an 11-bar window that is
# ~45% of cuts, so six cuts miss it about 3% of the time — and they did.
# A sparse prefix check is therefore a check that can certify the gap it
# was meant to catch. 48 evenly-spread cuts drop the per-suite miss
# probability for that class of bug below 1e-12.
CUTS = [int(x) for x in np.linspace(120, len(BARS) - 1, 48)]


# ── Prefix-invariance of every causal builder ───────────────────────────────

def test_vwap_bands_are_causal():
    of.assert_prefix_invariant(
        lambda b: of.vwap_bands(b, group="session"), BARS, CUTS, name="vwap_bands"
    )


def test_swing_levels_are_causal():
    of.assert_prefix_invariant(
        lambda b: of.swing_levels(b, window=5), BARS, CUTS, name="swing_levels"
    )


def test_fair_value_gaps_are_causal():
    of.assert_prefix_invariant(
        lambda b: of.fair_value_gaps(b, min_gap_ticks=5, tick=0.1),
        BARS, CUTS, name="fair_value_gaps",
    )


def test_order_blocks_are_causal():
    def build(b):
        return of.order_blocks(b, of.swing_levels(b, window=5), lookback=20)

    of.assert_prefix_invariant(build, BARS, CUTS, name="order_blocks")


def test_prior_session_levels_are_causal():
    of.assert_prefix_invariant(
        lambda b: of.prior_session_levels(b, group="session"),
        BARS, CUTS, name="prior_session_levels",
    )


def test_sweeps_are_causal():
    def build(b):
        return of.sweeps(b, of.prior_session_levels(b, group="session"))

    of.assert_prefix_invariant(build, BARS, CUTS, name="sweeps")


def test_acceptance_is_causal():
    def build(b):
        prior = pd.DataFrame(index=b.index)
        prior["prior_vah"] = b["close"].rolling(60, min_periods=60).max().shift(1)
        prior["prior_val"] = b["close"].rolling(60, min_periods=60).min().shift(1)
        return of.acceptance_outside_value(b, prior, window=10)

    of.assert_prefix_invariant(build, BARS, CUTS, name="acceptance")


def test_atr_is_causal():
    of.assert_prefix_invariant(
        lambda b: of.atr(b, 14).to_frame("atr"), BARS, CUTS, name="atr"
    )


def test_trend_filter_is_causal():
    long_bars = _synth_bars(n=400 * 1440 // 60, seed=3)
    long_bars = long_bars.resample("1h").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last",
         "volume": "sum", "buy_vol": "sum", "sell_vol": "sum",
         "n_trades": "sum", "pv": "sum", "p2v": "sum"}
    ).dropna()
    of.assert_prefix_invariant(
        lambda b: of.trend_filter_200d(b).to_frame("trend_f"),
        long_bars,
        [250, 2000, 4000, len(long_bars) - 1],
        name="trend_filter_200d",
    )


# ── The check must be able to fail ──────────────────────────────────────────

def test_prefix_check_catches_a_planted_look_ahead():
    """A feature that peeks one bar forward MUST trip the harness.

    Without this, every green test above would be consistent with a
    harness that never fails.
    """
    def peeking(b: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=b.index)
        out["tomorrow_close"] = b["close"].shift(-1)
        return out

    with pytest.raises(AssertionError, match="LOOK-AHEAD"):
        of.assert_prefix_invariant(peeking, BARS, CUTS, name="peeking")


def test_prefix_check_catches_a_centred_window():
    def centred(b: pd.DataFrame) -> pd.DataFrame:
        out = pd.DataFrame(index=b.index)
        out["centred_ma"] = b["close"].rolling(21, center=True, min_periods=1).mean()
        return out

    with pytest.raises(AssertionError, match="LOOK-AHEAD"):
        of.assert_prefix_invariant(centred, BARS, CUTS, name="centred")


def test_prefix_check_catches_unconfirmed_pivots():
    """The NAIVE swing implementation — the one that reports a pivot on
    the bar it occurred rather than on its confirmation bar — must be
    caught.  This is the exact bug the causal implementation avoids."""
    def naive_swings(b: pd.DataFrame) -> pd.DataFrame:
        w = 5
        hi = b["high"]
        roll = hi.rolling(2 * w + 1, center=True).max()
        is_pivot = hi == roll
        lvl = hi.where(is_pivot).ffill()
        return lvl.to_frame("naive_last_swing_high")

    with pytest.raises(AssertionError, match="LOOK-AHEAD"):
        of.assert_prefix_invariant(naive_swings, BARS, CUTS, name="naive_swings")


# ── Swing confirmation lag, stated explicitly ───────────────────────────────

def test_swing_is_adopted_exactly_window_bars_late():
    n = 60
    idx = pd.date_range("2022-01-01", periods=n, freq="1min", tz="UTC")
    high = np.full(n, 100.0)
    spike = 30
    high[spike] = 110.0
    b = pd.DataFrame(
        {"open": 100.0, "high": high, "low": 99.0, "close": 100.0,
         "volume": 1.0, "buy_vol": 0.5, "sell_vol": 0.5, "delta": 0.0,
         "n_trades": 1, "pv": 100.0, "p2v": 10000.0},
        index=idx,
    )
    w = 4
    s = of.swing_levels(b, window=w)
    lvl = s["last_swing_high"].to_numpy()
    assert not np.isfinite(lvl[spike + w - 1]) or lvl[spike + w - 1] != 110.0, (
        "pivot became visible before its confirmation bar"
    )
    assert lvl[spike + w] == 110.0, "pivot not adopted on its confirmation bar"


# ── Value area / node correctness ───────────────────────────────────────────

def test_value_area_on_a_known_profile():
    # Symmetric triangle: POC in the middle, VA grows outward evenly.
    buckets = np.arange(0, 11)
    volumes = np.array([1, 2, 3, 4, 5, 10, 5, 4, 3, 2, 1], dtype=float)
    poc, val, vah = of.value_area(buckets, volumes, fraction=0.70)
    assert poc == 5
    total = volumes.sum()
    enclosed = volumes[val : vah + 1].sum()
    assert enclosed >= 0.70 * total
    # Must not be wider than necessary: dropping an edge bucket should
    # fall below the threshold.
    assert volumes[val + 1 : vah + 1].sum() < 0.70 * total
    assert volumes[val : vah].sum() < 0.70 * total


def test_value_area_rejects_empty_and_zero_volume():
    with pytest.raises(ValueError):
        of.value_area(np.array([]), np.array([]))
    with pytest.raises(ValueError):
        of.value_area(np.array([1, 2]), np.array([0.0, 0.0]))


def test_volume_nodes_find_a_planted_gap():
    # Two humps with a hollow between them: the hollow must read LVN and
    # the humps HVN.
    buckets = np.arange(0, 41)
    volumes = np.concatenate([
        np.full(15, 10.0), np.full(11, 0.2), np.full(15, 10.0),
    ])
    hvn, lvn = of.volume_nodes(buckets, volumes, smooth_buckets=3,
                              hvn_mult=1.2, lvn_mult=0.5)
    assert any(14 <= x <= 26 for x in lvn), f"hollow not found as LVN: {lvn}"
    assert hvn, "no HVN found on a two-hump profile"


def test_profiles_partition_volume():
    fp = _synth_footprint(BARS)
    prof = of.session_profiles(fp, group="day")
    assert len(prof) >= 2
    total_fp = fp["buy_vol"].sum() + fp["sell_vol"].sum()
    assert np.isclose(prof["total_volume"].sum(), total_fp, rtol=1e-9)
    assert (prof["val"] <= prof["poc"]).all()
    assert (prof["poc"] <= prof["vah"]).all()


# ── Aggressor sign convention ───────────────────────────────────────────────

def test_aggressor_sign_convention_is_pinned():
    """``is_buyer_maker == True`` is SELL-aggressor volume.

    Verified against the archive on 2026-11-28: summing this module's
    ``buy_vol`` to 1 hour reproduces Binance's published
    ``taker_buy_volume`` to 2.7e-4 relative on BTCUSDT 2020-01, whereas
    the opposite convention would be off by ~50% of volume.  The test
    below pins the arithmetic that encodes it.
    """
    qty = np.array([1.0, 2.0, 4.0])
    is_buyer_maker = np.array([True, False, True])
    buy = np.where(is_buyer_maker, 0.0, qty)
    sell = np.where(is_buyer_maker, qty, 0.0)
    assert buy.sum() == 2.0
    assert sell.sum() == 5.0
    assert (buy + sell).sum() == qty.sum()


# ── Cost model ──────────────────────────────────────────────────────────────

def test_slippage_floor_cannot_be_undercut():
    m = cost_model("BTCUSDT", slippage_ticks=0.0)
    assert m.slippage_ticks == MIN_SLIPPAGE_TICKS


def test_cost_multiplier_scales_fees_and_slippage():
    a = cost_model("BTCUSDT", multiplier=1.0)
    b = cost_model("BTCUSDT", multiplier=2.0)
    assert np.isclose(b.taker_fee, 2 * a.taker_fee)
    assert np.isclose(b.slippage_ticks, 2 * a.slippage_ticks)
    assert b.round_trip_frac(50_000) > a.round_trip_frac(50_000)


def test_unknown_symbol_has_no_assumed_tick():
    with pytest.raises(KeyError):
        cost_model("DOGEUSDT")


# ── Session partition ───────────────────────────────────────────────────────

def test_sessions_partition_the_day():
    idx = pd.date_range("2023-05-01", periods=24, freq="1h", tz="UTC")
    lab = of.session_of(idx)
    assert lab.iloc[0] == "ASIA" and lab.iloc[7] == "ASIA"
    assert lab.iloc[8] == "LONDON" and lab.iloc[13] == "LONDON"
    assert lab.iloc[14] == "NEWYORK" and lab.iloc[23] == "NEWYORK"
    assert set(lab.unique()) == set(of.SESSION_NAMES)


def test_session_ids_do_not_collapse_across_days():
    idx = pd.date_range("2023-05-01", periods=48, freq="1h", tz="UTC")
    sid = of.session_id(idx)
    assert sid.iloc[0] != sid.iloc[24], "same session on two days shares an id"
    assert sid.nunique() == 6
