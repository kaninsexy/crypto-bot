#!/usr/bin/env python3
"""STAGE 3 — run D1-D4 on dev through `apply_trial_gates`.

Pre-registrations, all committed BEFORE this script ran a bar:

* D1 `research/trend-ensemble-donchian-literature.md`
* D2 / D3 `research/btceth-donchian20-literature.md`
* D4 `research/new-listing-short-literature.md`
* substrate facts + the two guards `docs/stage3_data_verification_2026-12-02.md`
  (committed at `303e7ed`)

Order is FIXED at D1, D2, D3, D4 because D1-D3 share the `trend-tsmom`
family: each row raises N for the next, so running them in a different
order would hand a different design the looser bar. D1 first is what the
pre-registration says.

What this script does NOT do
---------------------------
It never touches holdout. `load_dev` only, and the dev window comes from
the manifest entry, never from a literal in this file.

Gross-vs-net decomposition
--------------------------
`engine_cs` reports `price_pnl`, `funding_pnl` and `total_fees` separately,
so the order-flow lab's decisive question — is this edge-free or
cost-killed? — is answerable per design without a second run. The lab had
to infer it; here it is a field.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from loguru import logger  # noqa: E402

from backtest import trials as _trials  # noqa: E402
from backtest.cpcv_common import CPCVConfig, CPCVError  # noqa: E402
from backtest.cpcv_cs import run_cpcv_cs  # noqa: E402
from backtest.dsr import bars_per_year_for_timeframe  # noqa: E402
from backtest.engine_cs import (  # noqa: E402
    FEE_TAKER_PERP,
    SLIPPAGE,
    run_engine_cs,
)
from backtest.gate_config import annualised_sharpe  # noqa: E402
from backtest.holdout import load_manifest  # noqa: E402
from backtest.reality_check import align_performance, reality_check  # noqa: E402
from backtest.trial_gates import (  # noqa: E402
    STAGE_DEV,
    PreflightError,
    apply_trial_gates,
    assert_series_persisted,
    btc_benchmark_close,
)
from strategies.megaloop_2026_12 import (  # noqa: E402
    MAX_GROSS,
    BTCETHDonchian20,
    NewListingShort,
    TrendEnsembleDonchian,
)

BATCH_TAG = "megaloop-2026-11-29"
OUT_DIR = ROOT / "research" / "megaloop_2026_11"
CACHE = ROOT / "backtest" / "cache" / "binance_um"

#: Reality Check parameters, fixed here BEFORE any statistic is visible.
#: The block mean is the longest holding period in the batch: D1's 360-day
#: lookback can hold far longer, but 30 is the horizon the shortest-lived
#: design (D4, 20 days) and the overlay window (D3, 30 days) share, and a
#: block mean longer than a design's whole holding period destroys the
#: bootstrap's ability to resample it.
RC_BLOCK_MEAN = 30.0
RC_BOOTSTRAP = 2000
RC_SEED = 20261202

#: Per-leg leverage. 1.0 DISABLES the engine's liquidation check so that
#: no pre-registered exit rule is pre-empted by a margin call the design
#: never specified. See `backtest/cpcv_cs.run_cpcv_cs`'s docstring.
LEVERAGE = 1.0

#: CPCV shape, the same as the Stage 1 replications used.
CPCV_BLOCKS = 10
CPCV_K_HELD_OUT = 2

#: Warmup DECLARED to the harness rather than left implicit. Every design
#: here sizes from a 90-day volatility window, and `vol_target_weight`
#: returns 0 with fewer than 91 closes — so a block shorter than the warmup
#: produces no trades BY CONSTRUCTION, and the resulting NaN block would be
#: indistinguishable from "the design did nothing". Declaring it lets
#: `compute_effective_n_blocks` downshift the block count instead.
CPCV_WARMUP = 90

#: Tradeable bars required AFTER the warmup inside each block.
CPCV_MIN_TRADEABLE = 30


# ── Panel loading ───────────────────────────────────────────────────────────

def _load_panels(dev_start: pd.Timestamp, dev_end: pd.Timestamp) -> dict:
    """Build close / high / quote-volume / funding panels over the dev window.

    Reads the archive cache directly rather than through `load_dev`, because
    D1's and D4's manifest entries carry a single reference `symbol` while
    their universe is, by pre-registration, enumerated from the archive's own
    listing. The WINDOW still comes from the manifest — it is passed in — so
    the dev/holdout boundary remains manifest-governed, which is the part
    that must not be decided by a script.
    """
    kdir = CACHE / "klines"
    fdir = CACHE / "funding"
    closes, highs, qvols, funding, listing = {}, {}, {}, {}, {}
    archive_index: dict = {}
    #: BK-0004: the published settlement interval, per symbol, per
    #: settlement. Not always 8h and not always constant for one symbol.
    intervals: dict = {}

    # THE UNIVERSE IS THE COVERAGE MANIFEST, NOT THE DIRECTORY LISTING.
    #
    # Globbing `*_1d.parquet` returns 986 files against the archive's 923
    # USDT perps. The 63 extras are not in the pre-registered universe and
    # two kinds of them are actively dangerous:
    #
    #   * BUSD-quoted perps (ADABUSD, BTCBUSD, ...). D1 §3 says "all USDT
    #     perps"; a BUSD contract is a different quote asset.
    #   * QUARTERLY DELIVERY futures (BTCUSDT_210326, BTCUSDT_220624, ...).
    #     These are not perpetuals at all. For D4 each one's first kline
    #     looks exactly like a new listing, and its price converges to spot
    #     as expiry approaches — a structurally profitable short that has
    #     nothing whatever to do with "new listings decay". Including them
    #     would have MANUFACTURED a D4 edge out of the delivery basis.
    #
    # So the symbol set comes from `_daily_universe_coverage.json`, which is
    # what `universe_table(perp_only=True, quote="USDT")` produced, and the
    # directory is only consulted for those symbols' files.
    cov_path = CACHE / "_daily_universe_coverage.json"
    if not cov_path.exists():
        raise SystemExit(
            f"{cov_path} is missing. Run "
            "scripts/prefetch_um_daily_universe.py --refresh-universe "
            "--funding first: the universe must come from the measured "
            "coverage manifest, never from a directory glob."
        )
    cov = json.loads(cov_path.read_text(encoding="utf-8"))
    universe = sorted(
        r["symbol"] for r in cov["symbols"] if int(r.get("klines", 0)) > 0
    )
    files = []
    missing = []
    for sym in universe:
        f = kdir / f"{sym}_1d.parquet"
        (files if f.exists() else missing).append(f if f.exists() else sym)
    if missing:
        raise SystemExit(
            f"{len(missing)} universe symbols have no kline file, e.g. "
            f"{missing[:5]}"
        )
    print(f"universe: {len(files)} USDT perps from the coverage manifest "
          f"({len(sorted(kdir.glob('*_1d.parquet'))) - len(files)} "
          f"non-universe files in the cache ignored: BUSD pairs and "
          f"quarterly delivery futures)")

    for f in files:
        sym = f.name[: -len("_1d.parquet")]
        df = pd.read_parquet(f)
        if df.empty:
            continue
        df = df.sort_index()
        if df.index.tz is None:
            df.index = df.index.tz_localize("UTC")
        # Listing date is the FIRST bar in the WHOLE archive for that
        # symbol, not the first inside the window: a coin listed in 2019
        # is not newly listed on the window's first day.
        listing[sym] = df.index.min()
        archive_index[sym] = df.index
        sl = df.loc[(df.index >= dev_start) & (df.index < dev_end)]
        if sl.empty:
            continue
        closes[sym] = sl["close"].astype(float)
        if "high" in sl.columns:
            highs[sym] = sl["high"].astype(float)
        qcol = next(
            (c for c in ("quote_volume", "quote_asset_volume", "quote_vol")
             if c in sl.columns),
            None,
        )
        if qcol is not None:
            qvols[sym] = sl[qcol].astype(float)
        elif "volume" in sl.columns:
            # Fall back to base volume x close. Recorded rather than
            # silently substituted: it is the same quantity to within the
            # intrabar price path.
            qvols[sym] = (sl["volume"].astype(float)
                          * sl["close"].astype(float))

        fp = fdir / f"{sym}.parquet"
        if fp.exists():
            fd = pd.read_parquet(fp)
            if not fd.empty:
                fd = fd.sort_index()
                if fd.index.tz is None:
                    fd.index = fd.index.tz_localize("UTC")
                col = next(
                    (c for c in ("last_funding_rate", "funding_rate", "rate",
                                 "fundingRate")
                     if c in fd.columns),
                    fd.columns[0],
                )
                s = pd.to_numeric(fd[col], errors="coerce").dropna()
                s = s.loc[s.index < dev_end]
                if len(s):
                    funding[sym] = s
                if "funding_interval_hours" in fd.columns:
                    iv = pd.to_numeric(
                        fd["funding_interval_hours"], errors="coerce").dropna()
                    iv = iv.loc[iv.index < dev_end]
                    if len(iv):
                        intervals[sym] = iv

    close = pd.DataFrame(closes).sort_index()

    # Bars of archived history strictly before each dev date, counted over
    # the WHOLE archive. D1's "at least 1 year of history at the selection
    # date" is a property of the symbol, not of the replay window, and
    # counting it inside a 146-bar CPCV block makes it unsatisfiable by
    # construction. See TrendEnsembleDonchian.__init__ for the full note.
    hist = pd.DataFrame(
        0, index=close.index, columns=close.columns, dtype=int)
    for sym in close.columns:
        first = pd.Timestamp(archive_index[sym].min())
        n_before_window = int((archive_index[sym] < dev_start).sum())
        in_window = close[sym].notna().cumsum().shift(1).fillna(0)
        hist[sym] = (in_window + n_before_window).astype(int)
        del first
    return {
        "close": close,
        "high": pd.DataFrame(highs).reindex(index=close.index),
        "quote_volume": pd.DataFrame(qvols).reindex(index=close.index),
        "history_bars": hist,
        "funding": funding,
        "funding_interval_hours": intervals,
        "listing": listing,
    }


def _frames(panels: dict, symbols: list[str] | None = None) -> dict:
    """`{symbol: DataFrame(close, high, low)}` for `engine_cs` / `cpcv_cs`."""
    close, high = panels["close"], panels["high"]
    cols = list(close.columns) if symbols is None else [
        s for s in symbols if s in close.columns]
    out = {}
    for sym in cols:
        c = close[sym].dropna()
        if len(c) < 2:
            continue
        df = pd.DataFrame({"close": c})
        if sym in high.columns:
            df["high"] = high[sym].reindex(c.index)
            df["low"] = np.nan
        out[sym] = df
    return out


# ── Metrics (identical definitions to the Stage 1 replications) ─────────────

def _median_hold_bars(trades: list, index) -> int:
    if not trades or len(index) < 2:
        return 0
    step_h = (index[1] - index[0]).total_seconds() / 3600.0
    if step_h <= 0:
        return 0
    spans = []
    for t in trades:
        e, x = pd.Timestamp(t.entry_time), pd.Timestamp(t.exit_time)
        if pd.isna(e) or pd.isna(x) or x < e:
            continue
        spans.append((x - e).total_seconds() / 3600.0 / step_h)
    return int(max(1, round(float(np.median(spans))))) if spans else 0


def _metrics_from(result) -> dict:
    eq = result.equity_curve
    pnls = np.array([float(t.pnl) for t in result.trade_history], dtype=float)
    wins = float(pnls[pnls > 0].sum()) if pnls.size else 0.0
    losses = float(-pnls[pnls < 0].sum()) if pnls.size else 0.0
    n_trades = int(getattr(result, "n_trades", 0) or result.metrics.total_trades)
    return {
        "net_profit_usdt": float(eq.iloc[-1] - eq.iloc[0]) if len(eq) else 0.0,
        "profit_factor": (
            wins / losses if losses > 0 else (math.inf if wins > 0 else 0.0)
        ),
        "n_trades": n_trades,
        "max_drawdown_pct": float(result.metrics.max_drawdown_pct),
        "win_rate_pct": float(result.metrics.win_rate_pct),
        "gross_profit": wins,
        "gross_loss": losses,
        # The order-flow lab's decisive decomposition, as fields.
        "price_pnl": float(getattr(result, "price_pnl", float("nan"))),
        "funding_pnl": float(getattr(result, "funding_pnl", float("nan"))),
        "total_fees": float(getattr(result, "total_fees", float("nan"))),
        "total_penalties": float(getattr(result, "total_penalties", 0.0)),
        "total_turnover": float(getattr(result, "total_turnover", float("nan"))),
        "n_liquidations": int(len(getattr(result, "liquidation_events", []))),
        "n_forced_closes": int(len(getattr(result, "forced_close_events", []))),
    }


# ── Designs ─────────────────────────────────────────────────────────────────

def _design_d1(panels):
    return {
        "strategy_id": "TrendEnsembleDonchian",
        "variation_id": "megaloop-d1-trend-ensemble-donchian-v1",
        "hypothesis": (
            "A breadth ensemble of Donchian breakouts across 9 lookbacks and "
            "a monthly top-20-by-volume universe of USDT-M perps earns a "
            "positive risk-adjusted return after costs, because averaging "
            "across horizons converts a noisy single-lookback trend signal "
            "into a position that scales with how many horizons agree. "
            "Source: Zarattini, Pagani & Barbon (2025), Catching Crypto "
            "Trends. Pre-registered in "
            "research/trend-ensemble-donchian-literature.md."
        ),
        "params": {
            "lookbacks": [5, 10, 20, 30, 60, 90, 150, 250, 360],
            "n_coins": 20, "target_vol_annual": 0.25,
            "sigma_window": 90, "max_gross": MAX_GROSS,
            "min_median_quote_volume_usdt": 2_000_000,
            "min_history_bars": 365, "reselect": "monthly",
            "direction": "long_only",
        },
        "factory": lambda: TrendEnsembleDonchian(
            panels["quote_volume"], history_bars=panels["history_bars"],
            n_coins=20),
        "frames": _frames(panels),
        "funding": panels["funding"],
        "max_gross": MAX_GROSS,
        "symbols_label": "binance_um_top20_monthly",
    }


def _design_d2(panels):
    return {
        "strategy_id": "BTCETHDonchian20",
        "variation_id": "megaloop-d2-btceth-donchian20-v1",
        "hypothesis": (
            "A 20-day Donchian breakout on BTCUSDT and ETHUSDT perps, "
            "volatility-targeted at 25% annualised and long/flat only, earns "
            "a positive risk-adjusted return after costs. The narrowest, "
            "fewest-degrees-of-freedom form of the crypto trend claim. "
            "Sources: Quantpedia, Revisiting Trend-Following and "
            "Mean-Reversion Strategies in Bitcoin; AUT ACFR, Time Series and "
            "Cross Sectional Momentum in the Cryptocurrency Market. "
            "Pre-registered in research/btceth-donchian20-literature.md."
        ),
        "params": {
            "symbols": ["BTCUSDT", "ETHUSDT"], "entry_lookback": 20,
            "exit_lookback": 10, "target_vol_annual": 0.25,
            "sigma_window": 90, "max_gross": MAX_GROSS,
            "direction": "long_only", "allocation": "50/50",
        },
        "factory": lambda: BTCETHDonchian20(),
        "frames": _frames(panels, ["BTCUSDT", "ETHUSDT"]),
        "funding": {k: v for k, v in panels["funding"].items()
                    if k in ("BTCUSDT", "ETHUSDT")},
        "max_gross": MAX_GROSS,
        "symbols_label": "BTCUSDT,ETHUSDT",
    }


def _design_d3(panels):
    d = _design_d2(panels)
    fund = {k: v for k, v in panels["funding"].items()
            if k in ("BTCUSDT", "ETHUSDT")}
    d.update({
        "strategy_id": "BTCETHDonchian20_NegFunding",
        "variation_id": "megaloop-d3-btceth-donchian20-negfunding-v1",
        "hypothesis": (
            "D2, with exposure raised from a 25% to a 37.5% annualised "
            "volatility target whenever a coin's 30-day average funding rate "
            "(window ending the prior day) is negative. The mechanism is "
            "POSITIONING, not trend: sustained negative funding marks a "
            "crowded short, and such regimes have been followed by positive "
            "forward returns. Source: K33 Research on negative-funding "
            "regimes via Brave New Coin - SIX episodes since 2018, "
            "clustered in drawdowns, so pre-registered as WEAKLY EVIDENCED. "
            "D3 is judged on whether it beats D2. Pre-registered in "
            "research/btceth-donchian20-literature.md."
        ),
        "params": {
            **d["params"],
            "overlay_target_vol_annual": 0.375,
            "overlay_funding_window_days": 30,
            "overlay_window_ends": "prior_day",
        },
        "factory": lambda: BTCETHDonchian20(funding=fund),
    })
    return d


def _design_d4(panels):
    intervals = panels["funding_interval_hours"]
    return {
        "strategy_id": "NewListingShort",
        "variation_id": "megaloop-d4-new-listing-short-v1",
        "hypothesis": (
            "Newly listed USDT-M perps are systematically overpriced at "
            "listing relative to three weeks later, because listing "
            "coincides with peak attention and the start of unlock-driven "
            "supply while the float is at its smallest. Short the day-2 "
            "close, exit the day-20 close or on a +50% stop checked against "
            "the daily high, 5% of equity per position, at most 10 open, "
            "skipping entries where funding is below -0.10%/8h or annualises "
            "above 300%. Counterparty: late momentum buyers and "
            "zero-cost-basis airdrop recipients. Sources: Keyrock airdrop "
            "study via DL News; CryptoRank/Memento/Delphi TGE data; BitMEX "
            "2025 Q1 Derivatives Report; HackerNoon funding squeeze-trap "
            "screen. NOTE: a NEW family, so this design faces the LOWEST "
            "bar in the batch. Pre-registered in "
            "research/new-listing-short-literature.md."
        ),
        "params": {
            "entry_day": 2, "exit_day": 20, "stop_multiple": 1.50,
            "weight_per_position": 0.05, "max_open": 10,
            "funding_floor_per_8h": -0.0010,
            "funding_annual_ceiling": 3.00,
            "listing_date_source": "first_kline",
            "listing_floor": "2020-02-01",
            "direction": "short_only",
        },
        "factory": lambda: NewListingShort(
            panels["listing"], panels["high"],
            funding=panels["funding"], funding_interval_hours=intervals),
        "frames": _frames(panels),
        "funding": panels["funding"],
        "max_gross": 1.0,
        "symbols_label": "binance_um_new_listings",
    }


DESIGNS = [_design_d1, _design_d2, _design_d3, _design_d4]


# ── One trial ───────────────────────────────────────────────────────────────

def _run_one(design: dict, entry: dict, panels: dict) -> dict:
    sid = design["strategy_id"]
    tf = entry["timeframe"]
    bpy = bars_per_year_for_timeframe(tf)
    frames = design["frames"]
    funding = design["funding"]
    mg = design["max_gross"]
    print(f"\n=== {sid} | {len(frames)} symbols ===", flush=True)

    if not frames:
        raise PreflightError(f"{sid}: no usable symbol frames")

    ref = "BTCUSDT" if "BTCUSDT" in frames else None
    idx = (frames[ref].index if ref
           else panels["close"].index)

    # 1x and 2x full-window runs. "2x costs" doubles the FEE AND the
    # slippage: doubling the fee alone is a weaker stress than the gate's
    # own wording claims.
    std = run_engine_cs(
        frames, design["factory"](), period_label="dev-1x",
        funding=funding, leverage=LEVERAGE, max_gross_weight=mg,
        fee_multiplier=1.0, slippage=SLIPPAGE,
    )
    dbl = run_engine_cs(
        frames, design["factory"](), period_label="dev-2x",
        funding=funding, leverage=LEVERAGE, max_gross_weight=mg,
        fee_multiplier=2.0, slippage=SLIPPAGE * 2.0,
    )
    met = _metrics_from(std)
    met_2x = _metrics_from(dbl)
    sr = float(annualised_sharpe(std.equity_curve, bpy))
    sr_2x = float(annualised_sharpe(dbl.equity_curve, bpy))
    hold = _median_hold_bars(std.trade_history, std.equity_curve.index)
    print(f"  1x: SR {sr:+.4f} net {met['net_profit_usdt']:+.2f} "
          f"pf {met['profit_factor']:.2f} n {met['n_trades']} "
          f"dd {met['max_drawdown_pct']:.1f}%")
    print(f"  decomposition: price {met['price_pnl']:+.2f} "
          f"funding {met['funding_pnl']:+.2f} fees {met['total_fees']:.2f}")
    print(f"  2x: SR {sr_2x:+.4f} net {met_2x['net_profit_usdt']:+.2f}")

    cfg = CPCVConfig(
        n_blocks=CPCV_BLOCKS, k_held_out=CPCV_K_HELD_OUT,
        purge_periods=0, embargo_periods=0,
        strategy_warmup_candles=CPCV_WARMUP,
        min_tradeable_candles_per_block=CPCV_MIN_TRADEABLE,
    )
    diag = _design_diagnostics(design, std)

    cpcv_err = None
    cpcv_result = None
    try:
        cpcv_result = run_cpcv_cs(
            frames, design["factory"](), cfg,
            funding=funding, leverage=LEVERAGE, max_gross_weight=mg,
            reference_symbol=ref, period_prefix=f"cpcv-cs-{sid}",
        )
        print(f"  cpcv: {cpcv_result.n_paths} paths, "
              f"mean {cpcv_result.sharpe_distribution.get('mean')}")
    except CPCVError as exc:
        cpcv_err = str(exc)
        print(f"  CPCVError: {exc}")

    bench = btc_benchmark_close(
        idx[0], idx[-1] + pd.Timedelta(days=1),
        timeframe=tf, substrate="binance_um",
    )

    # trials.log requires `symbols` to be a LIST of strings. For D1 and D4
    # the universe is dynamic by pre-registration, so the truthful value is
    # the set the design actually TRADED, not the manifest's single
    # reference symbol and not a label describing the rule. Recording the
    # realised set is also what makes the row auditable: a later reader can
    # check the survivorship claim against the names themselves.
    traded = sorted({
        str(tr.symbol) for tr in std.trade_history
        if getattr(tr, "symbol", None)
    })
    if not traded:
        traded = sorted(frames.keys())

    base_ev = {
        "strategy_id": sid,
        "variation_id": design["variation_id"],
        "trial_type": "full_cpcv",
        "params": dict(design["params"]),
        "hypothesis": design["hypothesis"],
        "split_holdout_start": entry["holdout_start"],
        "symbols": traded,
        "buy_and_hold_sharpe": float("nan"),
        "mintrl": None,
    }

    # ── CPCVError: a clean retire row, per .claude/rules/backtest.md ──
    if cpcv_result is None:
        # trials._QUANTILE_KEYS, exactly: p05/p25/p50/p75/p95.
        nanq = {k: float("nan") for k in ("p05", "p25", "p50", "p75", "p95")}
        ev = {
            **base_ev,
            "n_trades": int(met["n_trades"]),
            "sharpe": sr,
            "cpcv": {
                "n_paths": 0, "n_blocks": CPCV_BLOCKS,
                "k_held_out": CPCV_K_HELD_OUT,
                "purge_periods": 0, "embargo_periods": 0,
                "sharpe_distribution": {
                    "mean": float("nan"), "std": float("nan"),
                    "quantiles": nanq,
                },
            },
            "dsr_validation": float("nan"),
            "notes": (
                f"{sid} {BATCH_TAG} STAGE 3: CPCVError — {cpcv_err}. "
                f"Full-window 1x SR {sr:+.4f}, n {met['n_trades']} across "
                f"{len(traded)} symbols ({design['symbols_label']}), net "
                f"{met['net_profit_usdt']:+.2f}, price PnL "
                f"{met['price_pnl']:+.2f}, funding {met['funding_pnl']:+.2f}, "
                f"fees {met['total_fees']:.2f}. This is a SAMPLE-SIZE "
                "outcome, not a verdict on the mechanism — the design was "
                "pre-registered with this failure mode named. "
                f"Diagnostics: {json.dumps(diag, default=str)}"
            ),
            "verdict": "retire",
        }
        _trials.record_trial(ev)
        return {
            "strategy_id": sid, "trial_id": ev["trial_id"],
            "verdict": "retire", "cpcv_error": cpcv_err,
            "sharpe_1x": sr, "sharpe_2x": sr_2x,
            "metrics": met, "metrics_2x": met_2x, "diagnostics": diag,
            "gate": None, "series": None,
        }

    valid = [r for r in cpcv_result.per_block_returns if r.size > 0]
    concat = np.concatenate(valid) if valid else np.array([])

    gate = apply_trial_gates(
        strategy_id=sid, stage=STAGE_DEV, sr_candidate=sr,
        per_bar_returns=concat, bars_per_year=bpy, median_hold_bars=hold,
        benchmark_close=bench, strategy_equity=std.equity_curve,
        net_profit_usdt=met["net_profit_usdt"],
        profit_factor=met["profit_factor"], n_trades=met["n_trades"],
        max_dd_pct=met["max_drawdown_pct"],
        sharpe_1x=sr, sharpe_2x=sr_2x,
        cpcv_result=cpcv_result,
    )
    print(f"  gate: dsr={gate.dsr.dsr:.4g} pass={gate.dsr_pass} | "
          f"econ={gate.economic_pass} | per-trial={gate.all_pass_per_trial} "
          f"| N {gate.n_family}->{gate.n_used} lrv {gate.dsr.lrv_ratio:.3f}")
    for r in gate.reasons:
        print(f"    - {r}")

    note = (
        f"{sid} {BATCH_TAG} STAGE 3 dev trial. Pre-registered BEFORE the run "
        f"(see the design's literature file; substrate facts and the two "
        f"data guards at 303e7ed). Engine: backtest/engine_cs.py via the new "
        f"backtest/cpcv_cs.py, leverage 1.0 so the engine's liquidation "
        f"check never pre-empts a pre-registered exit. "
        f"1x SR {sr:+.4f}, net {met['net_profit_usdt']:+.2f}, pf "
        f"{met['profit_factor']:.2f}, dd {met['max_drawdown_pct']:.1f}%, "
        f"n {met['n_trades']} across {len(traded)} symbols "
        f"({design['symbols_label']}); 2x SR {sr_2x:+.4f} net "
        f"{met_2x['net_profit_usdt']:+.2f}. Decomposition: price PnL "
        f"{met['price_pnl']:+.2f}, funding {met['funding_pnl']:+.2f}, fees "
        f"{met['total_fees']:.2f} (2x fees {met_2x['total_fees']:.2f}). "
        f"Gate: dsr_pass={gate.dsr_pass} economic_pass={gate.economic_pass}"
        + (f" ({'; '.join(gate.reasons)})" if gate.reasons else "")
        + f". Diagnostics: {json.dumps(diag, default=str)}. "
        + gate.notes_marker
    )
    ev = {
        **base_ev,
        "n_trades": int(met["n_trades"]),
        "sharpe": sr,
        "cpcv": {
            "n_paths": len(cpcv_result.per_block_returns),
            "n_blocks": CPCV_BLOCKS,
            "k_held_out": CPCV_K_HELD_OUT,
            "purge_periods": 0, "embargo_periods": 0,
            "sharpe_distribution": cpcv_result.sharpe_distribution,
        },
        "dsr_validation": float(gate.dsr.dsr),
        "notes": note,
        "verdict": "keep" if gate.all_pass_per_trial else "retire",
    }
    _trials.record_trial(
        ev, per_bar_returns=concat,
        per_bar_benchmark=bench.pct_change().dropna().values.astype(float),
    )
    assert_series_persisted(ev["trial_id"])
    print(f"  row {ev['trial_id']}  verdict={ev['verdict']}")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    np.save(OUT_DIR / f"{sid}_blocks.npy", concat)
    return {
        "strategy_id": sid, "trial_id": ev["trial_id"],
        "verdict": ev["verdict"], "cpcv_error": None,
        "sharpe_1x": sr, "sharpe_2x": sr_2x,
        "metrics": met, "metrics_2x": met_2x,
        "median_hold_bars": hold, "diagnostics": diag,
        "gate": {
            "dsr": float(gate.dsr.dsr), "dsr_pass": gate.dsr_pass,
            "economic_pass": gate.economic_pass,
            "all_pass_per_trial": gate.all_pass_per_trial,
            "n_family": gate.n_family, "n_used": gate.n_used,
            "lrv_ratio": float(gate.dsr.lrv_ratio),
            "criteria": gate.economic["criteria"],
            "values": gate.economic["values"],
            "reasons": list(gate.reasons),
        },
        "series": str(OUT_DIR / f"{sid}_blocks.npy"),
    }


def _design_diagnostics(design: dict, result) -> dict:
    """The quantities each literature file's §7 says must be reported."""
    out: dict = {
        "n_forced_closes": len(getattr(result, "forced_close_events", [])),
        "n_liquidations": len(getattr(result, "liquidation_events", [])),
    }
    pnls = sorted(
        (float(t.pnl) for t in result.trade_history), reverse=True)
    if pnls:
        total = sum(pnls)
        top5 = sum(pnls[:5])
        out["top5_pnl"] = top5
        out["total_trade_pnl"] = total
        out["top5_share_of_total"] = (
            top5 / total if total != 0 else float("nan"))
    wh = getattr(result, "weights_history", {}) or {}
    if wh:
        months = {(pd.Timestamp(t).year, pd.Timestamp(t).month)
                  for t, w in wh.items() if w}
        out["n_active_months"] = len(months)
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--only", default="",
        help=(
            "Comma-separated strategy_ids to run. EVERY EXPERIMENT COUNTS: a "
            "design whose row already landed must NOT be re-run, because a "
            "second row for one experiment inflates the multiple-testing "
            "count with a duplicate. This flag exists so a mid-batch schema "
            "failure can be fixed and the REMAINING designs run, instead of "
            "re-running the whole batch."
        ),
    )
    args = ap.parse_args(argv)
    only = {s.strip() for s in args.only.split(",") if s.strip()}

    logger.remove()
    logger.add(sys.stderr, level="ERROR")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest()
    entry0 = manifest["TrendEnsembleDonchian"]
    dev_start = pd.Timestamp(entry0["data_start"])
    dev_end = pd.Timestamp(entry0["holdout_start"])
    print(f"dev window from the MANIFEST: {dev_start.date()} -> "
          f"{dev_end.date()} (exclusive)")

    panels = _load_panels(dev_start, dev_end)
    close = panels["close"]
    print(f"panels: {close.shape[1]} symbols x {close.shape[0]} bars "
          f"({close.index.min().date()} -> {close.index.max().date()}), "
          f"funding for {len(panels['funding'])} symbols")

    results = []
    for make in DESIGNS:
        design = make(panels)
        if only and design["strategy_id"] not in only:
            print(f"skipping {design['strategy_id']} (not in --only)")
            continue
        try:
            results.append(_run_one(design, manifest[design["strategy_id"]],
                                    panels))
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            results.append({
                "strategy_id": design["strategy_id"],
                "error": f"{type(exc).__name__}: {exc}",
            })

    # ── White Reality Check across the batch ──
    series, labels = [], []
    for r in results:
        p = r.get("series")
        if p and Path(p).exists():
            arr = np.load(p)
            if arr.size > 1:
                series.append(arr)
                labels.append(r["strategy_id"])
    rc = None
    if len(series) >= 2:
        aligned = align_performance(series)
        rc = reality_check(
            aligned, block_mean=RC_BLOCK_MEAN,
            n_bootstrap=RC_BOOTSTRAP, seed=RC_SEED,
        )
        rc = {
            k: (float(v) if isinstance(v, (int, float, np.floating)) else v)
            for k, v in (rc.items() if isinstance(rc, dict) else
                         rc.__dict__.items())
        }
        rc["candidates"] = labels
        print(f"\nReality Check across {len(labels)}: {rc}")
    else:
        print(f"\nReality Check SKIPPED: only {len(series)} usable series")

    summary = {
        "batch": BATCH_TAG, "stage": 3, "run_on": "2026-12-02",
        "dev_start": str(dev_start), "dev_end": str(dev_end),
        "n_symbols": int(close.shape[1]), "n_bars": int(close.shape[0]),
        "leverage": LEVERAGE,
        "reality_check": rc,
        "reality_check_params": {
            "block_mean": RC_BLOCK_MEAN, "n_bootstrap": RC_BOOTSTRAP,
            "seed": RC_SEED,
        },
        "results": results,
    }
    tag = "_".join(sorted(only)) if only else "all"
    out = OUT_DIR / f"stage3_summary_{tag}.json"
    out.write_text(json.dumps(summary, indent=2, default=str),
                   encoding="utf-8")
    print(f"\nwritten -> {out}")

    print("\n=== STAGE 3 verdict table ===")
    print(f"{'design':32} {'n':>6} {'SR1x':>8} {'SR2x':>8} {'DSR':>8} "
          f"{'econ':>5} {'verdict':>8}")
    for r in results:
        if r.get("error"):
            print(f"{r['strategy_id']:32} {'ERROR':>6} {r['error'][:40]}")
            continue
        g = r.get("gate") or {}
        print(f"{r['strategy_id']:32} {r['metrics']['n_trades']:>6} "
              f"{r['sharpe_1x']:>+8.4f} {r['sharpe_2x']:>+8.4f} "
              f"{(g.get('dsr', float('nan'))):>8.4f} "
              f"{str(g.get('economic_pass')):>5} {r['verdict']:>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
