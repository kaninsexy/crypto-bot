#!/usr/bin/env python3
"""STAGE 1b/1c — replicate the two pre-registered candidates.

Pre-registration: `docs/replication_list_2026-11-29.md`, committed at
`ce65b2b` BEFORE this script ran.

Each candidate is re-run ONCE with the SAME parameters, through
`backtest.trial_gates.apply_trial_gates`, writing one new `full_cpcv` row
tagged `replication-2026-11-29`.

Why a new script rather than re-running the 2026-05 ones
--------------------------------------------------------
Those scripts are grandfathered: they write a row without passing through
the shared gate (STAGE 0d's allowlist exists for exactly them). Re-running
them would reproduce the OLD gate, which is the thing STAGE 1 is trying to
re-measure. So this script reuses each design's own `PARAMS` and
`_build_strategy` — imported, never re-typed, so a replication cannot
silently become a variation — and applies the current gate around them.

Parameters are imported, not copied. If a parameter had been re-typed here
and drifted by one digit, the row would be a new variation wearing a
replication's label, which is the one thing a replication must not be.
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
from backtest.cpcv_multi import run_cpcv_multi  # noqa: E402
from backtest.dsr import bars_per_year_for_timeframe  # noqa: E402
from backtest.engine_multi import run_engine_multi  # noqa: E402
from backtest.gate_config import annualised_sharpe  # noqa: E402
from backtest.holdout import load_dev, load_manifest  # noqa: E402
from backtest.reality_check import align_performance, reality_check  # noqa: E402
from backtest.trial_gates import (  # noqa: E402
    STAGE_DEV,
    PreflightError,
    apply_trial_gates,
    assert_series_persisted,
    btc_benchmark_close,
)

import paper_trading.simulator as _sim  # noqa: E402

REPLICATION_TAG = "replication-2026-11-29"
OUT_DIR = ROOT / "research" / "replication_2026_11_29"

#: Reality Check parameters, fixed before the statistic is visible.
RC_BLOCK_MEAN = 30.0     # the longer of the two designs' holding periods
RC_BOOTSTRAP = 2000
RC_SEED = 20261129


def _per_symbol(raw: pd.DataFrame, symbols: list[str]) -> dict:
    return {
        sym: raw[raw["symbol"] == sym].drop(columns=["symbol"]).sort_index()
        for sym in symbols
    }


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
    return {
        "net_profit_usdt": float(eq.iloc[-1] - eq.iloc[0]) if len(eq) else 0.0,
        "profit_factor": (
            wins / losses if losses > 0 else (math.inf if wins > 0 else 0.0)
        ),
        "n_trades": int(result.metrics.total_trades),
        "max_drawdown_pct": float(result.metrics.max_drawdown_pct),
        "total_fees_usdt": float(result.metrics.total_fees_usdt),
        "win_rate_pct": float(result.metrics.win_rate_pct),
        "gross_profit": wins,
        "gross_loss": losses,
    }


# ── per-design adapters: data prep + factory, imported from the originals ───

def _prep_r1():
    import scripts.run_crypto_dual_momentum_trial as m

    entry = load_manifest()[m.STRATEGY_ID]
    symbols = list(entry["symbols"])
    data = _per_symbol(load_dev(m.STRATEGY_ID), symbols)
    cfg = CPCVConfig(
        n_blocks=10, k_held_out=2, purge_periods=0, embargo_periods=0,
        strategy_warmup_candles=int(entry["strategy_warmup_candles"]),
        min_tradeable_candles_per_block=int(
            entry["min_tradeable_candles_per_block"]
        ),
    )
    return m, entry, symbols, data, cfg, (lambda: m._build_strategy(symbols))


def _prep_r2():
    import scripts.run_cross_sectional_funding_rate_carry_trial as m

    entry = load_manifest()[m.STRATEGY_ID]
    symbols = list(entry["symbols"])
    data = _per_symbol(load_dev(m.STRATEGY_ID), symbols)
    holdout_start = pd.Timestamp(entry["holdout_start"])
    funding = {}
    for sym in symbols:
        funding[sym] = m._load_funding_for_symbol(
            sym, data[sym].index, holdout_start
        )
    cfg = CPCVConfig(
        n_blocks=10, k_held_out=2, purge_periods=0, embargo_periods=0,
        strategy_warmup_candles=int(entry.get("strategy_warmup_candles", 0)),
        min_tradeable_candles_per_block=int(
            entry.get("min_tradeable_candles_per_block", 0)
        ),
    )
    return (
        m, entry, symbols, data, cfg,
        (lambda: m._build_strategy(symbols, funding)),
    )


DESIGNS = {"R1": _prep_r1, "R2": _prep_r2}


def _run_one(tag: str) -> dict:
    m, entry, symbols, data, cfg, factory = DESIGNS[tag]()
    sid = m.STRATEGY_ID
    tf = entry["timeframe"]
    bpy = bars_per_year_for_timeframe(tf)

    print("=" * 72)
    print(f"{tag} — {sid} — replication (same params, current gate)")
    print("=" * 72)
    idx = data[symbols[0]].index
    print(f"dev: {len(idx)} bars {idx[0]} .. {idx[-1]}  symbols={len(symbols)}")

    # Headline at 1x and 2x costs.
    orig_m, orig_l = _sim.FEE_MARKET, _sim.FEE_LIMIT
    results = {}
    try:
        for mult in (1.0, 2.0):
            _sim.FEE_MARKET, _sim.FEE_LIMIT = orig_m * mult, orig_l * mult
            results[mult] = run_engine_multi(
                data=data, strategy=factory(),
                period_label=f"{sid}-replication-x{mult:g}",
                initial_balance=10_000.0,
            )
    finally:
        _sim.FEE_MARKET, _sim.FEE_LIMIT = orig_m, orig_l

    std, dbl = results[1.0], results[2.0]
    met = _metrics_from(std)
    sr = float(std.metrics.sharpe_ratio)
    hold = _median_hold_bars(std.trade_history, idx)
    print(f"headline x1: SR={sr:+.4f} n={met['n_trades']} "
          f"net={met['net_profit_usdt']:+.1f} dd={met['max_drawdown_pct']:.1f}% "
          f"median_hold={hold} bars")

    # CPCV at 1x.
    try:
        _sim.FEE_MARKET, _sim.FEE_LIMIT = orig_m, orig_l
        cpcv_result = run_cpcv_multi(
            data=data, strategy=factory(), config=cfg, initial_balance=10_000.0,
        )
    except CPCVError as exc:
        nanq = {q: float("nan") for q in ("p05", "p25", "p50", "p75", "p95")}
        note = (
            f"{sid} {REPLICATION_TAG}: CPCVError: {exc}. Retire row written "
            "via the sentinel handler per .claude/rules/backtest.md. "
            "Pre-registered in docs/replication_list_2026-11-29.md."
        )
        print(f"CPCVError: {exc}")
        ev = {
            "strategy_id": sid, "variation_id": m.VARIATION_ID,
            "trial_type": "full_cpcv", "params": dict(m.PARAMS),
            "hypothesis": getattr(m, "HYPOTHESIS_TEXT", f"{sid} replication"),
            "split_holdout_start": entry["holdout_start"],
            "symbols": symbols, "n_trades": 0, "sharpe": float("nan"),
            "cpcv": {
                "n_paths": 0, "n_blocks": 0, "k_held_out": int(cfg.k_held_out),
                "purge_periods": int(cfg.purge_periods),
                "embargo_periods": int(cfg.embargo_periods),
                "sharpe_distribution": {
                    "mean": float("nan"), "std": float("nan"),
                    "quantiles": nanq,
                },
            },
            "dsr_validation": float("nan"), "mintrl": None,
            "buy_and_hold_sharpe": float("nan"),
            "notes": note, "verdict": "retire",
        }
        _trials.record_trial(ev)
        return {"tag": tag, "strategy_id": sid, "verdict": "retire",
                "cpcv_error": str(exc), "trial_id": ev["trial_id"]}

    valid = [r for r in cpcv_result.per_block_returns if r.size > 0]
    concat = np.concatenate(valid) if valid else np.array([])

    bench = btc_benchmark_close(
        idx[0], idx[-1] + (idx[-1] - idx[-2]), timeframe=tf, substrate="okx",
    )
    gate = apply_trial_gates(
        strategy_id=sid, stage=STAGE_DEV, sr_candidate=sr,
        per_bar_returns=concat, bars_per_year=bpy, median_hold_bars=hold,
        benchmark_close=bench, strategy_equity=std.equity_curve,
        net_profit_usdt=met["net_profit_usdt"],
        profit_factor=met["profit_factor"], n_trades=met["n_trades"],
        max_dd_pct=met["max_drawdown_pct"],
        sharpe_1x=annualised_sharpe(std.equity_curve, bpy),
        sharpe_2x=annualised_sharpe(dbl.equity_curve, bpy),
        cpcv_result=cpcv_result,
    )
    print(f"  gate: dsr={gate.dsr.dsr:.4g} pass={gate.dsr_pass} | "
          f"econ={gate.economic_pass} | per-trial={gate.all_pass_per_trial}")
    for r in gate.reasons:
        print(f"    - {r}")

    note = (
        f"{sid} {REPLICATION_TAG}: same parameters as the 2026-05 row, "
        "re-run under the CURRENT gate (DSR v3 sampling+HAC null with the "
        "per-family BK-0001 N allowance, economic gate v2 including the BTC "
        "buy-and-hold benchmark). Pre-registered in "
        "docs/replication_list_2026-11-29.md at ce65b2b BEFORE this run. "
        f"x1 SR {sr:+.4f}, net {met['net_profit_usdt']:+.2f}, pf "
        f"{met['profit_factor']:.2f}, dd {met['max_drawdown_pct']:.1f}%, "
        f"n {met['n_trades']}; x2 SR {dbl.metrics.sharpe_ratio:+.4f}. "
        f"Gate: dsr_pass={gate.dsr_pass} economic_pass={gate.economic_pass}"
        + (f" ({'; '.join(gate.reasons)})" if gate.reasons else "")
        + ". This replication ADDS to N for its family. " + gate.notes_marker
    )
    ev = {
        "strategy_id": sid, "variation_id": m.VARIATION_ID,
        "trial_type": "full_cpcv", "params": dict(m.PARAMS),
        "hypothesis": getattr(m, "HYPOTHESIS_TEXT", f"{sid} replication"),
        "split_holdout_start": entry["holdout_start"],
        "symbols": symbols,
        "n_trades": int(met["n_trades"]),
        "sharpe": sr,
        "cpcv": {
            "n_paths": len(cpcv_result.per_block_returns),
            "n_blocks": int(getattr(cpcv_result, "n_blocks", cfg.n_blocks)),
            "k_held_out": int(cfg.k_held_out),
            "purge_periods": int(cfg.purge_periods),
            "embargo_periods": int(cfg.embargo_periods),
            "sharpe_distribution": cpcv_result.sharpe_distribution,
        },
        "dsr_validation": float(gate.dsr.dsr),
        "mintrl": None,
        "buy_and_hold_sharpe": float("nan"),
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
    out = {
        "tag": tag, "strategy_id": sid, "trial_id": ev["trial_id"],
        "verdict": ev["verdict"], "sharpe_1x": sr,
        "sharpe_2x": float(dbl.metrics.sharpe_ratio),
        "metrics": met, "median_hold_bars": hold,
        "gate": {
            "dsr": float(gate.dsr.dsr), "dsr_pass": gate.dsr_pass,
            "economic_pass": gate.economic_pass,
            "all_pass_per_trial": gate.all_pass_per_trial,
            "n_family": gate.n_family, "n_used": gate.n_used,
            "lrv_ratio": gate.dsr.lrv_ratio,
            "criteria": gate.economic["criteria"],
            "values": gate.economic["values"],
            "reasons": list(gate.reasons),
        },
    }
    (OUT_DIR / f"{tag}_{sid}.json").write_text(
        json.dumps(out, indent=2, default=str), encoding="utf-8"
    )
    np.save(OUT_DIR / f"{tag}_{sid}_blocks.npy", concat)
    return out


def main() -> int:
    logger.remove()
    logger.add(sys.stderr, level="ERROR")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    results = {}
    for tag in ("R1", "R2"):
        try:
            results[tag] = _run_one(tag)
        except (PreflightError, Exception) as exc:  # noqa: BLE001
            print(f"{tag} FAILED: {type(exc).__name__}: {exc}")
            results[tag] = {"tag": tag, "error": repr(exc)}

    # Reality Check across the stage's candidates.
    series, labels = [], []
    for tag, r in results.items():
        p = OUT_DIR / f"{tag}_{r.get('strategy_id','')}_blocks.npy"
        if p.exists():
            a = np.load(p)
            if a.size >= 30 and np.all(np.isfinite(a)):
                series.append(a)
                labels.append(r["strategy_id"])
    rc = None
    if len(series) >= 2:
        res = reality_check(
            align_performance(series), block_mean=RC_BLOCK_MEAN,
            n_bootstrap=RC_BOOTSTRAP, seed=RC_SEED,
        )
        rc = {
            "p_value": res.p_value, "v_observed": res.v_observed,
            "best": labels[res.best_index], "n_candidates": res.n_candidates,
            "n_periods": res.n_periods, "block_mean": res.block_mean,
            "null_quantiles": res.v_null_quantiles, "candidates": labels,
            "caveat": (
                "Only 2 candidates: the maximum of 2 is close to the maximum "
                "of 1, so this test has very little power. Pre-registered as "
                "weak in docs/replication_list_2026-11-29.md."
            ),
        }
        print("\n" + "=" * 72)
        print("REALITY CHECK (2 candidates — weak by construction)")
        print(f"  p={res.p_value:.4f}  V={res.v_observed:.5f}  "
              f"best={labels[res.best_index]}  T={res.n_periods}")
    else:
        print("\nReality Check skipped: fewer than 2 usable series.")

    passers = [
        r["strategy_id"] for r in results.values()
        if r.get("gate", {}).get("all_pass_per_trial")
    ]
    payload = {
        "stage": "1b",
        "pre_registration": "docs/replication_list_2026-11-29.md",
        "results": results,
        "reality_check": rc,
        "dev_passers": passers,
    }
    (OUT_DIR / "_stage1_summary.json").write_text(
        json.dumps(payload, indent=2, default=str), encoding="utf-8"
    )

    print("\n" + "=" * 72)
    print("STAGE 1b ROLLUP")
    for tag, r in results.items():
        if "error" in r:
            print(f"  {tag} ERROR {r['error'][:90]}")
            continue
        g = r.get("gate", {})
        print(f"  {tag} {r['strategy_id']:<34} verdict={r['verdict']:<7} "
              f"dsr={g.get('dsr', float('nan')):.4g} "
              f"econ={g.get('economic_pass')} n={r.get('metrics',{}).get('n_trades')}")
    print(f"\ndev passers -> final_gate: {passers if passers else 'NONE'}")
    print(f"written -> {OUT_DIR.relative_to(ROOT)}/_stage1_summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
