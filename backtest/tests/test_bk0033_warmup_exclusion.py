"""BK-0033 — warm-up bars must not enter CPCV block returns as zero returns.

Ported from ibkr-bot 5d65033 and extended to `cpcv_cs` (the runner D1-D5 went
through), which has no engine-level warm-up marker and therefore uses the
DECLARED `strategy_warmup_candles`, capped at the leading exactly-flat run.

`CPCVConfig.exclude_warmup` defaults True (every run from 2026-12-03 on);
False reproduces rows written before that date — proved here against the
stored D5 row `ef28f00c…` when the Binance UM cache is present.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from backtest.cpcv_common import (
    CPCVConfig,
    _apply_purge_embargo,
    _sharpe_from_returns,
    equity_returns,
    trim_declared_warmup,
)
from backtest.cpcv_cs import run_cpcv_cs

REPO = Path(__file__).resolve().parents[2]


class _Res:
    def __init__(self, eq: pd.Series, w=None):
        self.equity_curve = eq
        self.warmup_end_ts = w


# ── primitives ───────────────────────────────────────────────────────────────

def test_default_is_on_and_switch_turns_it_off():
    assert CPCVConfig().exclude_warmup is True
    assert CPCVConfig(exclude_warmup=False).exclude_warmup is False


def test_equity_returns_drops_leading_warmup_bars():
    idx = pd.date_range("2024-01-01", periods=8, freq="D")
    eq = pd.Series([100, 100, 100, 100, 101, 102, 101.5, 103.0], index=idx)
    r = _Res(eq, idx[3])                       # bars 0..3 flat warm-up
    old = equity_returns(r, exclude_warmup=False)
    new = equity_returns(r, exclude_warmup=True)
    assert old.size == 7 and np.all(old[:3] == 0.0)
    assert new.size == 4 and new[0] == pytest.approx(0.01)
    # Nothing marked: the switch is a no-op, i.e. the old series exactly.
    assert np.array_equal(equity_returns(_Res(eq, None), exclude_warmup=True), old)


def test_purge_embargo_trim_vs_zero():
    x = np.arange(1.0, 11.0)
    z = _apply_purge_embargo(x, 2, 3)
    assert z.size == 10 and np.all(z[:2] == 0) and np.all(z[-3:] == 0)
    t = _apply_purge_embargo(x, 2, 3, trim=True)
    assert np.array_equal(t, np.arange(3.0, 8.0))
    assert _apply_purge_embargo(x, 6, 6, trim=True).size == 0


def test_declared_trim_never_drops_a_real_return():
    # Strategy trades INSIDE its declared warm-up of 10: only the 3 leading
    # exact zeros may go, not the real return at position 3.
    r = np.array([0.0, 0.0, 0.0, 0.02, 0.0, -0.01, 0.0, 0.0, 0.0, 0.0, 0.01])
    out = trim_declared_warmup(r, 10)
    assert np.array_equal(out, r[3:])
    # Fully flat warm-up of W bars -> exactly W-1 returns removed.
    r2 = np.r_[np.zeros(9), [0.01, -0.005, 0.02]]
    assert np.array_equal(trim_declared_warmup(r2, 10), r2[9:])
    assert np.array_equal(trim_declared_warmup(r2, 0), r2)


def test_zero_warmup_returns_lower_a_positive_block_sharpe():
    rng = np.random.default_rng(7)
    real = 0.003 + 0.01 * rng.standard_normal(56)
    diluted = np.r_[np.zeros(89), real]
    assert _sharpe_from_returns(real, 24.0) > _sharpe_from_returns(diluted, 24.0)


# ── the toy series end to end through run_cpcv_cs ────────────────────────────

class _ToyWarmupStrategy:
    """Flat for `warmup` bars of the block (cannot see enough history), then
    toggles long/flat every 2 bars so each block clears the 5-trade floor."""

    def __init__(self, warmup: int):
        self.warmup = warmup

    def target_weights(self, t, panel_upto):
        n = len(panel_upto)
        if n <= self.warmup:
            return {}
        return {"BTCUSDT": 1.0} if ((n - self.warmup) // 2) % 2 == 0 else {}


def _toy_data(n=600, seed=11):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2021-01-01", periods=n, freq="D", tz="UTC")
    close = 100.0 * np.exp(np.cumsum(0.004 + 0.01 * rng.standard_normal(n)))
    df = pd.DataFrame({"open": close, "high": close * 1.001,
                       "low": close * 0.999, "close": close,
                       "volume": 1.0}, index=idx)
    return {"BTCUSDT": df}


def test_toy_old_code_gives_lower_block_sharpe_than_new_code():
    W = 20
    data = _toy_data()
    kw = dict(n_blocks=5, k_held_out=1, strategy_warmup_candles=W,
              min_tradeable_candles_per_block=30)
    old = run_cpcv_cs(data, _ToyWarmupStrategy(W),
                      CPCVConfig(**kw, exclude_warmup=False),
                      reference_symbol="BTCUSDT")
    new = run_cpcv_cs(data, _ToyWarmupStrategy(W),
                      CPCVConfig(**kw, exclude_warmup=True),
                      reference_symbol="BTCUSDT")
    assert old.trades_per_path == new.trades_per_path      # same trades
    for o_r, n_r, o_s, n_s in zip(old.per_block_returns, new.per_block_returns,
                                  old.per_block_sharpes, new.per_block_sharpes):
        assert n_r.size == o_r.size - (W - 1)              # warm-up gone
        assert np.all(o_r[: W - 1] == 0.0)                  # ...and was zeros
        assert np.array_equal(n_r, o_r[W - 1:])            # nothing else moved
        assert o_s > 0 and n_s > o_s                       # dilution removed
    assert new.sharpe_distribution["mean"] > old.sharpe_distribution["mean"]


# ── engines mark their own warm-up ───────────────────────────────────────────

def test_engine_multi_marks_formation_window():
    from backtest.engine_multi import run_engine_multi
    from strategies.trend_following_multi import TrendFollowingMultiStrategy
    rng = np.random.default_rng(3)
    idx = pd.date_range("2022-01-01", periods=80, freq="D", tz="UTC")
    data = {}
    for s in ("AAA", "BBB"):
        c = 50.0 * np.exp(np.cumsum(0.003 + 0.02 * rng.standard_normal(80)))
        data[s] = pd.DataFrame({"open": c, "high": c, "low": c, "close": c,
                                "volume": 1.0}, index=idx)
    lb = 10
    res = run_engine_multi(data, TrendFollowingMultiStrategy(
        symbols=["AAA", "BBB"], lookback_days=lb))
    # bars k with k+1 < lb+2 (k <= lb) are flat cash before any signal.
    assert res.warmup_end_ts == idx[lb]
    eq = res.equity_curve
    assert eq.loc[:idx[lb]].nunique() == 1
    assert equity_returns(res, exclude_warmup=True).size == len(eq) - 1 - lb


def test_engine_and_engine_perp_default_marker_is_none_when_no_skip():
    from backtest.engine import BacktestResult
    import dataclasses
    f = {x.name: x for x in dataclasses.fields(BacktestResult)}
    assert "warmup_end_ts" in f and f["warmup_end_ts"].default is None
    from backtest.engine_cs import CrossSectionalResult
    assert CrossSectionalResult.__dataclass_fields__["warmup_end_ts"].default is None


# ── regression: switch OFF reproduces the stored D5 row exactly ─────────────

_D5_ROW = "ef28f00c126d4f57a604956cccac6694"
_UM_CACHE = REPO / "backtest" / "cache" / "binance_um" / "klines"


@pytest.mark.skipif(not _UM_CACHE.exists(),
                    reason="Binance UM kline cache not present (not in git)")
def test_switch_off_reproduces_stored_d5_row_exactly():
    from backtest.holdout import load_manifest
    from scripts.run_d5_breadth_donchian20 import MAX_GROSS
    from scripts.run_megaloop_batch_2026_12 import (
        CPCV_BLOCKS, CPCV_K_HELD_OUT, CPCV_MIN_TRADEABLE, CPCV_WARMUP,
        LEVERAGE, _frames, _load_panels)
    from strategies.breadth_donchian20 import BreadthDonchian20

    row = None
    with open(REPO / "backtest" / "trials.log", encoding="utf-8") as fh:
        for line in fh:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("trial_id") == _D5_ROW:
                row = r
    assert row is not None, "stored D5 row missing from trials.log"

    entry = load_manifest()["BreadthDonchian20"]
    dev_end = pd.Timestamp(entry["holdout_start"])
    panels = _load_panels(pd.Timestamp(entry["data_start"]), dev_end)
    assert panels["close"].index.max() < dev_end
    cfg = CPCVConfig(n_blocks=CPCV_BLOCKS, k_held_out=CPCV_K_HELD_OUT,
                     purge_periods=0, embargo_periods=0,
                     strategy_warmup_candles=CPCV_WARMUP,
                     min_tradeable_candles_per_block=CPCV_MIN_TRADEABLE,
                     exclude_warmup=False)
    res = run_cpcv_cs(
        _frames(panels),
        BreadthDonchian20(panels["quote_volume"],
                          history_bars=panels["history_bars"]),
        cfg, funding=panels["funding"], leverage=LEVERAGE,
        max_gross_weight=MAX_GROSS, reference_symbol="BTCUSDT",
        period_prefix=f"cpcv-cs-BreadthDonchian20")

    stored = row["cpcv"]["sharpe_distribution"]
    got = res.sharpe_distribution
    assert got["mean"] == stored["mean"]
    assert got["std"] == stored["std"]
    assert got["quantiles"] == stored["quantiles"]
    assert len(res.per_block_returns) == row["cpcv"]["n_paths"]

    concat = np.concatenate([r for r in res.per_block_returns if r.size > 0])
    pb = REPO / "backtest" / "reports" / "per_bar_returns" / f"{_D5_ROW}.parquet"
    if pb.exists():
        stored_rets = pd.read_parquet(pb)["strategy_return"].to_numpy(float)
        assert np.array_equal(concat, stored_rets)
