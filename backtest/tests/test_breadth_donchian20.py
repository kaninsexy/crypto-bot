"""D5 BreadthDonchian20 — rule and look-ahead tests.

Pre-registration: `research/breadth-donchian20-literature.md` (`a2a62c4`).
Every check has a companion that plants the corresponding bug and proves
the check goes red (`.claude/rules/vertical_slice_loops.md`, the
discriminating-check rule).
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from strategies.breadth_donchian20 import (
    D5_MIN_LISTING_BARS,
    BreadthDonchian20,
    UniverseError,
    assert_usdt_perps,
)
from strategies.megaloop_2026_12 import BTCETHDonchian20

N = 400
PRE = 120          # out-of-band volume history before the replay panel


def _path(n, seed, start=100.0, drift=0.0015, vol=0.03):
    rng = np.random.default_rng(seed)
    return start * np.cumprod(1.0 + rng.normal(drift, vol, n))


def _book(n_syms=14, n=N, seed0=500):
    """Closes over the replay window; quote volume and history OUT OF BAND,
    starting PRE days earlier, as `_load_panels` supplies them."""
    idx = pd.date_range("2021-01-01", periods=n, freq="D", tz="UTC")
    qidx = pd.date_range(idx[0] - pd.Timedelta(days=PRE), idx[-1],
                         freq="D", tz="UTC")
    syms = [f"C{k:02d}USDT" for k in range(n_syms)]
    closes = pd.DataFrame(
        {s: _path(n, seed0 + k) for k, s in enumerate(syms)}, index=idx)
    qv = pd.DataFrame(
        {s: np.full(len(qidx), 1e8 * (n_syms - k)) for k, s in enumerate(syms)},
        index=qidx)
    hist = pd.DataFrame(
        {s: np.arange(len(qidx)) + 1_000 for s in syms}, index=qidx)
    return closes, qv, hist


def _replay_all(s, panel):
    return [dict(s.target_weights(panel.index[i], panel.iloc[: i + 1]))
            for i in range(len(panel))]


def _replay(s, panel, upto):
    out = {}
    for i in range(upto):
        out = s.target_weights(panel.index[i], panel.iloc[: i + 1])
    return out


# ── D2's rule, verbatim ─────────────────────────────────────────────────────

def _btceth():
    idx = pd.date_range("2021-01-01", periods=N, freq="D", tz="UTC")
    qidx = pd.date_range(idx[0] - pd.Timedelta(days=PRE), idx[-1],
                         freq="D", tz="UTC")
    closes = pd.DataFrame({"BTCUSDT": _path(N, 1),
                           "ETHUSDT": _path(N, 2, start=2000.0)}, index=idx)
    qv = pd.DataFrame({"BTCUSDT": np.full(len(qidx), 2e9),
                       "ETHUSDT": np.full(len(qidx), 1e9)}, index=qidx)
    hist = pd.DataFrame({"BTCUSDT": np.arange(len(qidx)) + 1_000,
                         "ETHUSDT": np.arange(len(qidx)) + 1_000}, index=qidx)
    return closes, qv, hist


def test_d5_on_a_btc_eth_universe_is_d2_bar_for_bar():
    """With the universe fixed at {BTC, ETH}, D5 IS D2: identical weights at
    every bar. This is what 'the only change is breadth' means."""
    closes, qv, hist = _btceth()
    d5 = _replay_all(BreadthDonchian20(qv, history_bars=hist, n_coins=2), closes)
    d2 = _replay_all(BTCETHDonchian20(), closes)
    assert any(d2), "fixture must produce trades"
    for i, (a, b) in enumerate(zip(d5, d2)):
        assert set(a) == set(b), f"bar {i}: symbol sets differ {a} vs {b}"
        for s in b:
            assert a[s] == pytest.approx(b[s], rel=1e-12), f"bar {i} {s}"


def test_d2_identity_check_can_fail():
    """Companion: a one-bar change to the entry window must break it."""
    closes, qv, hist = _btceth()
    d5 = _replay_all(BreadthDonchian20(qv, history_bars=hist, n_coins=2,
                                       entry_lookback=19), closes)
    d2 = _replay_all(BTCETHDonchian20(), closes)
    assert any(set(a) != set(b) or any(
        not np.isclose(a[s], b[s]) for s in b if s in a)
        for a, b in zip(d5, d2))


def test_long_only():
    closes, qv, hist = _book()
    for w in _replay_all(BreadthDonchian20(qv, history_bars=hist), closes):
        assert all(v >= 0 for v in w.values())


# ── Look-ahead: prefix invariance with the out-of-band panels truncated ─────

CUTS = [int(x) for x in np.linspace(130, N - 1, 16)]


def test_prefix_invariance_including_out_of_band_panels():
    closes, qv, hist = _book()
    full = _replay_all(BreadthDonchian20(qv, history_bars=hist), closes)
    for k in CUTS:
        cut = closes.index[k - 1]
        got = _replay(BreadthDonchian20(qv.loc[:cut], history_bars=hist.loc[:cut]),
                      closes, k)
        want = full[k - 1]
        assert set(got) == set(want), f"cut {k}: symbol set differs"
        for s in want:
            assert got[s] == pytest.approx(want[s], rel=1e-12), f"cut {k} {s}"


class _PeekVolume(BreadthDonchian20):
    """Planted bug: the ranking window runs to t+1 instead of t-1."""

    def _select_universe(self, t, panel_upto):
        saved = self._qv
        shifted = saved.copy()
        shifted.index = shifted.index - pd.Timedelta(days=2)
        self._qv = shifted
        try:
            return super()._select_universe(t, panel_upto)
        finally:
            self._qv = saved


T0 = pd.Timestamp("2021-06-01", tz="UTC")


def _boundary_book():
    """C10's 90-day median sits exactly on the rank-10 boundary at T0.

    C10 trades 1e8 until T0-44d and 1e9 from then on, against C09's 6e8.
    Window [T0-90, T0-1] holds 44 highs -> median 1e8 -> C10 out.
    A peek window [T0-88, T0+1] holds 46 highs -> median 1e9 -> C10 in.
    A peek truncated at T0 holds 45 -> median 5.5e8 < 6e8 -> C10 out.
    So only a peek BEYOND t can change the T0 universe.
    """
    closes, qv, hist = _book(n_syms=14)
    qv = qv.copy()
    qv["C09USDT"] = 6e8
    qv["C10USDT"] = np.where(qv.index >= T0 - pd.Timedelta(days=44), 1e9, 1e8)
    return closes, qv, hist


def _universe_at_t0(cls, closes, qv, hist, truncate: bool):
    k = closes.index.get_loc(T0) + 1
    if truncate:
        qv, hist = qv.loc[:T0], hist.loc[:T0]
    s = cls(qv, history_bars=hist)
    _replay(s, closes, k)
    return s._universe


def test_universe_selection_is_prefix_invariant():
    closes, qv, hist = _boundary_book()
    full = _universe_at_t0(BreadthDonchian20, closes, qv, hist, truncate=False)
    cut = _universe_at_t0(BreadthDonchian20, closes, qv, hist, truncate=True)
    assert full == cut
    assert "C10USDT" not in full and "C09USDT" in full


def test_prefix_invariance_catches_a_volume_peek():
    """Companion: the same comparison goes red for a ranking that reads
    t+1's volume."""
    closes, qv, hist = _boundary_book()
    full = _universe_at_t0(_PeekVolume, closes, qv, hist, truncate=False)
    cut = _universe_at_t0(_PeekVolume, closes, qv, hist, truncate=True)
    assert "C10USDT" in full, "fixture: the peek must see the T0+1 volume"
    assert full != cut, "a one-day volume peek went undetected"


# ── Universe rules ──────────────────────────────────────────────────────────

def test_universe_is_top_10_by_volume():
    closes, qv, hist = _book(n_syms=14)
    s = BreadthDonchian20(qv, history_bars=hist)
    _replay(s, closes, 60)
    assert s._universe == tuple(f"C{k:02d}USDT" for k in range(10))


def test_listing_age_filter_is_90_bars_and_counted_strictly_before_t():
    closes, qv, hist = _book(n_syms=12)
    hist = hist.copy()
    hist["C00USDT"] = D5_MIN_LISTING_BARS - 1       # one bar short
    hist["C01USDT"] = D5_MIN_LISTING_BARS            # exactly enough
    s = BreadthDonchian20(qv, history_bars=hist)
    _replay(s, closes, 40)
    assert "C00USDT" not in s._universe
    assert "C01USDT" in s._universe


def test_listing_filter_companion_one_year_would_empty_a_block():
    """BK-0028: with D1's 365-bar rule counted INSIDE a 146-bar block,
    nothing is ever selected. D5's 90-bar rule counted the same way is not
    blind. Proves the D5 choice is what keeps the universe populated."""
    closes, qv, _ = _book(n_syms=12, n=146)
    in_block_365 = BreadthDonchian20(qv, history_bars=None, min_listing_bars=365)
    _replay(in_block_365, closes, 146)
    assert in_block_365._universe == ()
    in_block_90 = BreadthDonchian20(qv, history_bars=None)
    _replay(in_block_90, closes, 146)
    assert len(in_block_90._universe) == 10


def test_a_coin_without_a_bar_on_the_prior_day_is_not_selected():
    """Reading 1: a delisted name with a finite trailing median is not a
    perp at the selection date."""
    closes, qv, hist = _book(n_syms=12)
    closes = closes.copy()
    closes.loc[closes.index >= "2021-02-20", "C00USDT"] = np.nan   # delisted
    s = BreadthDonchian20(qv, history_bars=hist)
    _replay(s, closes, 70)          # through the 2021-03-01 re-selection
    assert "C00USDT" not in s._universe


def test_churn_closes_a_position_that_leaves_the_universe():
    closes, qv, hist = _book(n_syms=12)
    rng = np.random.default_rng(9)
    up = 100.0 * np.cumprod(1.0 + rng.uniform(0.005, 0.02, N))
    closes = closes.copy()
    closes["C09USDT"] = up               # always at a new high, never exits
    qv = qv.copy()
    # From May its 90-day median sinks: still top-10 on June 1 (31 low
    # days of 90), out on July 1 (61 of 90).
    qv.loc[qv.index >= "2021-05-01", "C09USDT"] = 1.0
    s = BreadthDonchian20(qv, history_bars=hist)
    ws = _replay_all(s, closes)
    i_jun = closes.index.get_loc(pd.Timestamp("2021-06-30", tz="UTC"))
    i_jul = closes.index.get_loc(pd.Timestamp("2021-07-01", tz="UTC"))
    assert "C09USDT" in ws[i_jun]
    assert "C09USDT" not in ws[i_jul]
    assert s.n_churn_exits >= 1


def test_gross_cap_is_never_breached_and_scaling_is_proportional():
    closes, qv, hist = _book()
    s = BreadthDonchian20(qv, history_bars=hist)
    ws = _replay_all(s, closes)
    assert all(sum(abs(v) for v in w.values()) <= 2.0 + 1e-9 for w in ws)
    tight = BreadthDonchian20(qv, history_bars=hist, max_gross=0.01)
    wt = _replay_all(tight, closes)
    for a, b in zip(ws, wt):
        if len(a) >= 2 and set(a) == set(b):
            ra = np.array([a[k] for k in sorted(a)])
            rb = np.array([b[k] for k in sorted(b)])
            assert np.allclose(ra / ra.sum(), rb / rb.sum())


# ── BK-0027 guard ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("bad", ["BTCUSDT_210326", "ADABUSD", "ETHUSDT_220624"])
def test_delivery_futures_and_busd_are_refused(bad):
    with pytest.raises(UniverseError):
        assert_usdt_perps(["BTCUSDT", bad])
    closes, qv, hist = _book(n_syms=3)
    qv = qv.copy()
    qv[bad] = 1e12
    with pytest.raises(UniverseError):
        BreadthDonchian20(qv, history_bars=hist)


def test_clean_universe_is_accepted():
    """Companion: the guard is not a constant refusal."""
    assert_usdt_perps(["BTCUSDT", "ETHUSDT", "1000PEPEUSDT"])
