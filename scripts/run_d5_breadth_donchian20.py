#!/usr/bin/env python3
"""STAGE 3 of the crypto follow-up loop 2026-12-02 — run D5 on DEV only.

Pre-registration, committed BEFORE this script existed:
`research/breadth-donchian20-literature.md` (`a2a62c4`), with the manifest
entry `BreadthDonchian20` appended in the same commit.

What is reused, and why
-----------------------
The panel loader, the frame builder, the metric definitions, the CPCV shape
(10 blocks, k=2, declared warmup 90, 30 tradeable bars) and the Reality
Check parameters are IMPORTED from `scripts/run_megaloop_batch_2026_12.py`,
the runner D2 went through. D5's only pre-registered change from D2 is
universe breadth, so its harness must be D2's harness, not a re-typing of
it.

What differs from the 2026-11 runner
------------------------------------
* The White Reality Check is computed BEFORE the row is written and ANDed
  into the verdict. The 2026-11 runner wrote each row from the per-trial
  gate and ran the Reality Check afterwards; with one design there is no
  batch to wait for.
* §7's diagnostics: BTC+ETH share of trade PnL, churn share of exits, cap-
  bound share of days, top-5 concentration.

It never touches holdout. The dev window comes from the manifest entry.
Run once. Every experiment counts: a second run writes a second row.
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
from backtest.engine_cs import SLIPPAGE, run_engine_cs  # noqa: E402
from backtest.gate_config import annualised_sharpe  # noqa: E402
from backtest.holdout import load_manifest  # noqa: E402
from backtest.reality_check import align_performance, reality_check  # noqa: E402
from backtest.trial_gates import (  # noqa: E402
    STAGE_DEV,
    apply_trial_gates,
    assert_series_persisted,
    btc_benchmark_close,
)
from scripts.run_megaloop_batch_2026_12 import (  # noqa: E402
    CPCV_BLOCKS,
    CPCV_K_HELD_OUT,
    CPCV_MIN_TRADEABLE,
    CPCV_WARMUP,
    LEVERAGE,
    RC_BLOCK_MEAN,
    RC_BOOTSTRAP,
    RC_SEED,
    _design_diagnostics,
    _frames,
    _load_panels,
    _median_hold_bars,
    _metrics_from,
)
from strategies.breadth_donchian20 import (  # noqa: E402
    D5_MIN_LISTING_BARS,
    D5_N_COINS,
    D5_VOLUME_WINDOW,
    BreadthDonchian20,
    assert_usdt_perps,
)
from strategies.megaloop_2026_12 import MAX_GROSS  # noqa: E402

SID = "BreadthDonchian20"
VID = "followup-2026-12-d5-breadth-donchian20-v1"
TAG = "crypto-followup-2026-12-02"
OUT_DIR = ROOT / "research" / "followup_2026_12"

#: §5: the single-candidate Reality Check passes at p <= 0.05.
RC_ALPHA = 0.05

HYPOTHESIS = (
    "D2's 20-day Donchian breakout rule (enter long when close >= highest "
    "close of the prior 20 days, exit when close <= lowest close of the "
    "prior 10 days, long/flat, each position sized to 25% annualised vol "
    "from sigma_90, gross cap 2.0) applied independently to each of the "
    "monthly top 10 USDT-M perps by 90-day median quote volume (listing age "
    ">= 90 days) earns a positive risk-adjusted return after costs and "
    "funding on enough round trips (>= 200) to be measurable. Only change "
    "from D2 is universe breadth. Sources: as D2 (Quantpedia 20-day-high "
    "study; AUT ACFR TSMOM) plus docs/crypto_research_megaloop_2026-11_report.md. "
    "Pre-registered in research/breadth-donchian20-literature.md (a2a62c4)."
)

PARAMS = {
    "entry_lookback": 20, "exit_lookback": 10, "target_vol_annual": 0.25,
    "sigma_window": 90, "max_gross": MAX_GROSS, "direction": "long_only",
    "n_coins": D5_N_COINS, "volume_window": D5_VOLUME_WINDOW,
    "min_listing_bars": D5_MIN_LISTING_BARS, "reselect": "monthly",
    "churn": "close_on_exit_from_universe",
    "universe_source": "_daily_universe_coverage.json",
}


def _extra_diagnostics(strat: BreadthDonchian20, result) -> dict:
    """§7's design-specific quantities, from the 1x full-window run."""
    pnl_by_sym: dict[str, float] = {}
    n_by_sym: dict[str, int] = {}
    for tr in result.trade_history:
        s = str(getattr(tr, "symbol", ""))
        pnl_by_sym[s] = pnl_by_sym.get(s, 0.0) + float(tr.pnl)
        n_by_sym[s] = n_by_sym.get(s, 0) + 1
    total = sum(pnl_by_sym.values())
    btceth = pnl_by_sym.get("BTCUSDT", 0.0) + pnl_by_sym.get("ETHUSDT", 0.0)
    exits = (strat.n_signal_exits + strat.n_churn_exits
             + strat.n_missing_price_exits)
    months = sorted(strat.universe_history.items())
    return {
        "n_entries": strat.n_entries,
        "n_signal_exits": strat.n_signal_exits,
        "n_churn_exits": strat.n_churn_exits,
        "n_missing_price_exits": strat.n_missing_price_exits,
        "churn_share_of_strategy_exits": (
            strat.n_churn_exits / exits if exits else float("nan")),
        "cap_bound_days": strat.n_cap_bound_days,
        "cap_bound_share_of_days": (
            strat.n_cap_bound_days / strat.n_days if strat.n_days
            else float("nan")),
        "btc_eth_trade_pnl": btceth,
        "total_trade_pnl": total,
        "btc_eth_share_of_trade_pnl": (
            btceth / total if total != 0 else float("nan")),
        "n_symbols_traded": len(n_by_sym),
        "trades_by_symbol": dict(sorted(n_by_sym.items(),
                                        key=lambda kv: -kv[1])),
        "pnl_by_symbol": {k: round(v, 2) for k, v in sorted(
            pnl_by_sym.items(), key=lambda kv: -kv[1])},
        "n_selection_months": len(months),
        "first_nonempty_universe": next(
            (str(t.date()) for t, u in months if u), None),
        "distinct_symbols_ever_selected": len(
            {s for _, u in months for s in u}),
    }


def main() -> int:
    logger.remove()
    logger.add(sys.stderr, level="ERROR")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    already = list(_trials.read_trials(strategy_id=SID))
    if already:
        raise SystemExit(
            f"REFUSING: {len(already)} {SID} row(s) already in trials.log. "
            "Every experiment counts; a re-run would write a duplicate."
        )

    manifest = load_manifest()
    entry = manifest[SID]
    dev_start = pd.Timestamp(entry["data_start"])
    dev_end = pd.Timestamp(entry["holdout_start"])
    tf = entry["timeframe"]
    bpy = bars_per_year_for_timeframe(tf)
    print(f"dev window from the MANIFEST: {dev_start.date()} -> "
          f"{dev_end.date()} (exclusive)")

    panels = _load_panels(dev_start, dev_end)
    close = panels["close"]
    assert_usdt_perps(close.columns)
    assert close.index.max() < dev_end, "dev panel reaches the holdout"
    print(f"panels: {close.shape[1]} symbols x {close.shape[0]} bars, "
          f"funding for {len(panels['funding'])} symbols")

    def make() -> BreadthDonchian20:
        return BreadthDonchian20(
            panels["quote_volume"], history_bars=panels["history_bars"])

    frames = _frames(panels)
    funding = panels["funding"]

    s1, s2 = make(), make()
    std = run_engine_cs(frames, s1, period_label="dev-1x", funding=funding,
                        leverage=LEVERAGE, max_gross_weight=MAX_GROSS,
                        fee_multiplier=1.0, slippage=SLIPPAGE)
    dbl = run_engine_cs(frames, s2, period_label="dev-2x", funding=funding,
                        leverage=LEVERAGE, max_gross_weight=MAX_GROSS,
                        fee_multiplier=2.0, slippage=SLIPPAGE * 2.0)
    met, met_2x = _metrics_from(std), _metrics_from(dbl)
    sr = float(annualised_sharpe(std.equity_curve, bpy))
    sr_2x = float(annualised_sharpe(dbl.equity_curve, bpy))
    hold = _median_hold_bars(std.trade_history, std.equity_curve.index)
    diag = {**_design_diagnostics({}, std), **_extra_diagnostics(s1, std)}
    print(f"1x: SR {sr:+.4f} net {met['net_profit_usdt']:+.2f} pf "
          f"{met['profit_factor']:.3f} n {met['n_trades']} dd "
          f"{met['max_drawdown_pct']:.1f}%")
    print(f"   price {met['price_pnl']:+.2f} funding {met['funding_pnl']:+.2f} "
          f"fees {met['total_fees']:.2f}")
    print(f"2x: SR {sr_2x:+.4f} net {met_2x['net_profit_usdt']:+.2f} price "
          f"{met_2x['price_pnl']:+.2f} funding {met_2x['funding_pnl']:+.2f} "
          f"fees {met_2x['total_fees']:.2f}")
    print("diagnostics:", json.dumps(
        {k: v for k, v in diag.items()
         if k not in ("trades_by_symbol", "pnl_by_symbol")}, default=str))

    cfg = CPCVConfig(
        n_blocks=CPCV_BLOCKS, k_held_out=CPCV_K_HELD_OUT,
        purge_periods=0, embargo_periods=0,
        strategy_warmup_candles=CPCV_WARMUP,
        min_tradeable_candles_per_block=CPCV_MIN_TRADEABLE,
    )
    cpcv_err, cpcv_result = None, None
    try:
        cpcv_result = run_cpcv_cs(
            frames, make(), cfg, funding=funding, leverage=LEVERAGE,
            max_gross_weight=MAX_GROSS, reference_symbol="BTCUSDT",
            period_prefix=f"cpcv-cs-{SID}")
        print(f"cpcv: {cpcv_result.n_paths} paths, "
              f"{cpcv_result.sharpe_distribution}")
    except CPCVError as exc:
        cpcv_err = str(exc)
        print(f"CPCVError: {exc}")

    traded = sorted({str(t.symbol) for t in std.trade_history
                     if getattr(t, "symbol", None)}) or ["BTCUSDT"]
    base = {
        "strategy_id": SID, "variation_id": VID, "trial_type": "full_cpcv",
        "params": PARAMS, "hypothesis": HYPOTHESIS,
        "split_holdout_start": entry["holdout_start"], "symbols": traded,
        "buy_and_hold_sharpe": float("nan"), "mintrl": None,
        "n_trades": int(met["n_trades"]), "sharpe": sr,
    }
    decomposition = (
        f"Decomposition 1x: price PnL {met['price_pnl']:+.2f}, funding "
        f"{met['funding_pnl']:+.2f}, fees {met['total_fees']:.2f}, net "
        f"{met['net_profit_usdt']:+.2f}; 2x: price {met_2x['price_pnl']:+.2f}, "
        f"funding {met_2x['funding_pnl']:+.2f}, fees "
        f"{met_2x['total_fees']:.2f}, net {met_2x['net_profit_usdt']:+.2f}."
    )
    summary: dict = {
        "tag": TAG, "strategy_id": SID, "variation_id": VID,
        "dev_start": str(dev_start), "dev_end": str(dev_end),
        "n_symbols_panel": int(close.shape[1]), "sharpe_1x": sr,
        "sharpe_2x": sr_2x, "metrics": met, "metrics_2x": met_2x,
        "median_hold_bars": hold, "diagnostics": diag,
    }

    if cpcv_result is None:
        nanq = {k: float("nan") for k in ("p05", "p25", "p50", "p75", "p95")}
        ev = {**base,
              "cpcv": {"n_paths": 0, "n_blocks": CPCV_BLOCKS,
                       "k_held_out": CPCV_K_HELD_OUT, "purge_periods": 0,
                       "embargo_periods": 0,
                       "sharpe_distribution": {"mean": float("nan"),
                                               "std": float("nan"),
                                               "quantiles": nanq}},
              "dsr_validation": float("nan"),
              "notes": (f"{SID} {TAG} STAGE 3: CPCVError - {cpcv_err}. "
                        f"Full-window 1x SR {sr:+.4f} 2x {sr_2x:+.4f}, n "
                        f"{met['n_trades']}. {decomposition} Diagnostics: "
                        f"{json.dumps(diag, default=str)}"),
              "verdict": "retire"}
        _trials.record_trial(ev)
        summary.update(trial_id=ev["trial_id"], verdict="retire",
                       cpcv_error=cpcv_err)
    else:
        valid = [r for r in cpcv_result.per_block_returns if r.size > 0]
        concat = np.concatenate(valid) if valid else np.array([])
        bench = btc_benchmark_close(
            close.index[0], close.index[-1] + pd.Timedelta(days=1),
            timeframe=tf, substrate="binance_um")
        gate = apply_trial_gates(
            strategy_id=SID, stage=STAGE_DEV, sr_candidate=sr,
            per_bar_returns=concat, bars_per_year=bpy, median_hold_bars=hold,
            benchmark_close=bench, strategy_equity=std.equity_curve,
            net_profit_usdt=met["net_profit_usdt"],
            profit_factor=met["profit_factor"], n_trades=met["n_trades"],
            max_dd_pct=met["max_drawdown_pct"], sharpe_1x=sr,
            sharpe_2x=sr_2x, cpcv_result=cpcv_result)
        rc = reality_check(align_performance([concat]),
                           block_mean=RC_BLOCK_MEAN, n_bootstrap=RC_BOOTSTRAP,
                           seed=RC_SEED)
        rc_d = {k: (float(v) if isinstance(v, (int, float, np.floating))
                    else v)
                for k, v in (rc.items() if isinstance(rc, dict)
                             else rc.__dict__.items())
                if not isinstance(v, np.ndarray)}
        rc_p = float(rc_d.get("p_value", float("nan")))
        rc_pass = bool(math.isfinite(rc_p) and rc_p <= RC_ALPHA)
        keep = bool(gate.all_pass_per_trial and rc_pass)
        print(f"gate: dsr={gate.dsr.dsr:.4f} pass={gate.dsr_pass} econ="
              f"{gate.economic_pass} N {gate.n_family}->{gate.n_used} lrv "
              f"{gate.dsr.lrv_ratio:.3f} | RC p={rc_p:.4f} pass={rc_pass}")
        for r in gate.reasons:
            print("   -", r)
        note = (
            f"{SID} {TAG} STAGE 3 dev trial, pre-registered at a2a62c4 "
            f"before any code. 1x SR {sr:+.4f}, pf {met['profit_factor']:.3f}, "
            f"dd {met['max_drawdown_pct']:.1f}%, n {met['n_trades']} across "
            f"{len(traded)} symbols; 2x SR {sr_2x:+.4f}. {decomposition} "
            f"Gate: dsr_pass={gate.dsr_pass} economic_pass="
            f"{gate.economic_pass}"
            + (f" ({'; '.join(gate.reasons)})" if gate.reasons else "")
            + f"; single-candidate White Reality Check p={rc_p:.4f} "
            f"(block_mean {RC_BLOCK_MEAN}, B {RC_BOOTSTRAP}, seed {RC_SEED}) "
            f"pass={rc_pass}. Diagnostics: {json.dumps(diag, default=str)}. "
            + gate.notes_marker
        )
        ev = {**base,
              "cpcv": {"n_paths": len(cpcv_result.per_block_returns),
                       "n_blocks": CPCV_BLOCKS,
                       "k_held_out": CPCV_K_HELD_OUT, "purge_periods": 0,
                       "embargo_periods": 0,
                       "sharpe_distribution": cpcv_result.sharpe_distribution},
              "dsr_validation": float(gate.dsr.dsr),
              "notes": note,
              "verdict": "keep" if keep else "retire"}
        _trials.record_trial(
            ev, per_bar_returns=concat,
            per_bar_benchmark=bench.pct_change().dropna().values.astype(float))
        assert_series_persisted(ev["trial_id"])
        np.save(OUT_DIR / f"{SID}_blocks.npy", concat)
        summary.update(
            trial_id=ev["trial_id"], verdict=ev["verdict"], cpcv_error=None,
            gate={"dsr": float(gate.dsr.dsr), "dsr_pass": gate.dsr_pass,
                  "economic_pass": gate.economic_pass,
                  "all_pass_per_trial": gate.all_pass_per_trial,
                  "n_family": gate.n_family, "n_used": gate.n_used,
                  "lrv_ratio": float(gate.dsr.lrv_ratio),
                  "criteria": gate.economic["criteria"],
                  "values": gate.economic["values"],
                  "reasons": list(gate.reasons)},
            reality_check={**rc_d, "pass": rc_pass, "alpha": RC_ALPHA},
            cpcv={"n_paths": len(cpcv_result.per_block_returns),
                  "sharpe_distribution": cpcv_result.sharpe_distribution,
                  "concat_len": int(concat.size)})

    out = OUT_DIR / "d5_stage3_summary.json"
    out.write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print(f"\nrow {summary['trial_id']} verdict={summary['verdict']}")
    print(f"written -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
