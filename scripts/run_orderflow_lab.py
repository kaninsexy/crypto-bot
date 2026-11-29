#!/usr/bin/env python3
"""STEP 5 — run the order-flow lab's 24 pre-registered dev attempts.

Runs them in the ledger order of
`research/orderflow_lab_preregistration_2026-11.md` section 5, writes one
`full_cpcv` row per attempt, then computes the family-level Reality Check
across all 24 return series and the setup-variant verdicts.

**Sequential by design.** Each trial's DSR reads the family's trial count
and cross-trial Sharpe variance out of `trials.log`, so N grows as the
batch proceeds. Running the attempts in parallel would make every DSR
depend on which process happened to append first — a non-reproducible
gate. Slower and deterministic is the right trade.

Holdout is NOT touched here. `--holdout` is a separate invocation and
only runs for dev survivors.

Usage
-----
    python scripts/run_orderflow_lab.py --out research/orderflow_runs
    python scripts/run_orderflow_lab.py --only OFSweepReclaim_BTC
    python scripts/run_orderflow_lab.py --reality-check-only
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest.gate_config import (  # noqa: E402
    GATE_VERSION,
    GATE_VERSION_NOTE,
    MAX_DRAWDOWN_PCT,
    MIN_NET_SHARPE_1X,
    MIN_NET_SHARPE_2X,
    MIN_PROFIT_FACTOR,
    MIN_TRADES,
    evaluate_economic_gate,
)
from backtest.reality_check import align_performance, reality_check  # noqa: E402
from scripts.orderflow_lab_common import (  # noqa: E402
    CPCV_PURGE_BARS,
    quiet_logs,
    run_attempt,
)

# Ledger order from the pre-registration, section 5.
SETUPS = [
    "OFSweepReclaim", "OFSweepReclaimF",
    "OFFvgLvn", "OFFvgLvnF",
    "OFOrderBlockHvn", "OFOrderBlockHvnF",
    "OFBreakoutAcceptance", "OFBreakoutAcceptanceF",
    "OFVwapTrend", "OFVwapTrendF",
    "OFVwapReversion", "OFVwapReversionF",
]
ATTEMPTS = [f"{s}_{sym}" for s in SETUPS for sym in ("BTC", "ETH")]

# Pre-registered Reality Check parameters (section 3.4). Fixed here so
# they cannot drift once the statistic is visible.
RC_BLOCK_MEAN = float(CPCV_PURGE_BARS)   # 48 bars, the longest time stop
RC_BOOTSTRAP = 2000
RC_SEED = 20261128

# Thresholds now live in backtest/gate_config.py, versioned and dated.
# They used to be module constants here, which made them invisible to any
# other runner and impossible to version — and since BK-0022 removed the
# accidental economic bar the old DSR null supplied, these criteria are
# load-bearing in a way they were not before.


def _criteria(
    x: dict,
    *,
    sharpe_1x: float = float("nan"),
    sharpe_2x: float = float("nan"),
    strategy_equity=None,
    benchmark_close=None,
    bars_per_year: float = 0.0,
) -> dict:
    """Apply the versioned economic gate to one cost level's metrics."""
    res = evaluate_economic_gate(
        net_profit_usdt=x["net_profit_usdt"],
        profit_factor=x["profit_factor"],
        n_trades=x["n_trades"],
        max_dd_pct=x["max_drawdown_pct"],
        sharpe_1x=sharpe_1x,
        sharpe_2x=sharpe_2x,
        strategy_equity=strategy_equity,
        benchmark_close=benchmark_close,
        bars_per_year=bars_per_year,
    )
    out = dict(res["criteria"])
    out["_values"] = res["values"]
    out["_all_pass"] = res["all_pass"]
    return out


def summarise(results: dict[str, dict]) -> dict:
    """Roll per-(setup, symbol) results up to setup-variant verdicts."""
    out: dict[str, dict] = {}
    for setup in SETUPS:
        per_sym = {}
        for sym in ("BTC", "ETH"):
            sid = f"{setup}_{sym}"
            r = results.get(sid)
            if r is None or "x1" not in r:
                per_sym[sym] = {"present": False}
                continue
            s1 = r["x1"].get("net_sharpe", float("nan"))
            s2 = r["x2"].get("net_sharpe", float("nan"))
            c1 = _criteria(r["x1"], sharpe_1x=s1, sharpe_2x=s2)
            c2 = _criteria(r["x2"], sharpe_1x=s1, sharpe_2x=s2)
            per_sym[sym] = {
                "present": True,
                "x1": {**{k: r["x1"][k] for k in (
                    "sharpe", "dsr", "net_profit_usdt", "profit_factor",
                    "max_drawdown_pct", "n_trades", "win_rate_pct",
                    "total_fees_usdt", "total_funding_usdt",
                    "total_slippage_usdt", "worst_losing_streak_usdt",
                )}, "criteria": c1, "all_pass": bool(c1["_all_pass"])},
                "x2": {**{k: r["x2"][k] for k in (
                    "sharpe", "dsr", "net_profit_usdt", "profit_factor",
                    "max_drawdown_pct", "n_trades",
                )}, "criteria": c2, "all_pass": bool(c2["_all_pass"])},
                "dev_verdict": r["dev_verdict"],
            }
        both = [per_sym[s] for s in ("BTC", "ETH")]
        passes = (
            all(s.get("present") for s in both)
            and all(s["x1"]["all_pass"] for s in both)
            and all(s["x2"]["all_pass"] for s in both)
        )
        out[setup] = {
            "per_symbol": per_sym,
            "passes_owner_criteria_both_symbols_both_costs": bool(passes),
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="research/orderflow_runs")
    ap.add_argument("--only", action="append", default=None)
    ap.add_argument("--reality-check-only", action="store_true")
    args = ap.parse_args()

    quiet_logs()
    out_dir = ROOT / args.out
    out_dir.mkdir(parents=True, exist_ok=True)

    todo = args.only if args.only else ATTEMPTS
    results: dict[str, dict] = {}

    if not args.reality_check_only:
        t0 = time.monotonic()
        for i, sid in enumerate(todo, 1):
            el = (time.monotonic() - t0) / 60.0
            print(f"\n[{i}/{len(todo)}] {sid}   (elapsed {el:.1f} min)",
                  flush=True)
            try:
                results[sid] = run_attempt(sid, out_dir=out_dir)
            except Exception as exc:  # noqa: BLE001
                print(f"  ATTEMPT FAILED: {type(exc).__name__}: {exc}",
                      flush=True)
                results[sid] = {"strategy_id": sid, "error": repr(exc)}
        print(f"\nbatch wall time: {(time.monotonic() - t0) / 60:.1f} min")
    else:
        for sid in ATTEMPTS:
            p = out_dir / f"{sid}.json"
            if p.exists():
                results[sid] = json.loads(p.read_text(encoding="utf-8"))

    # ── Reality Check across every attempt that produced a series ──────
    series: list[np.ndarray] = []
    labels: list[str] = []
    for sid in ATTEMPTS:
        p = out_dir / f"{sid}_blocks.npy"
        if not p.exists():
            continue
        arr = np.load(p)
        if arr.size >= 30 and np.all(np.isfinite(arr)):
            series.append(arr)
            labels.append(sid)

    rc_payload = None
    if len(series) >= 2:
        mat = align_performance(series)
        rc = reality_check(
            mat, block_mean=RC_BLOCK_MEAN,
            n_bootstrap=RC_BOOTSTRAP, seed=RC_SEED,
        )
        rc_payload = {
            "p_value": rc.p_value,
            "v_observed": rc.v_observed,
            "best_candidate": labels[rc.best_index],
            "n_candidates": rc.n_candidates,
            "n_periods": rc.n_periods,
            "n_bootstrap": rc.n_bootstrap,
            "block_mean": rc.block_mean,
            "null_quantiles": rc.v_null_quantiles,
            "candidates": labels,
        }
        print("\n" + "=" * 72)
        print("REALITY CHECK (White 2000, stationary bootstrap)")
        print("=" * 72)
        print(f"candidates    : {rc.n_candidates}")
        print(f"periods (T)   : {rc.n_periods}")
        print(f"block mean    : {rc.block_mean}")
        print(f"best          : {labels[rc.best_index]}")
        print(f"V observed    : {rc.v_observed:.4f}")
        print(f"null p90/95/99: {rc.v_null_quantiles}")
        print(f"p-value       : {rc.p_value:.4f}")
    else:
        print("\nReality Check skipped: fewer than 2 usable return series.")

    rollup = summarise(results)
    survivors = [k for k, v in rollup.items()
                 if v["passes_owner_criteria_both_symbols_both_costs"]]

    print("\n" + "=" * 72)
    print("SETUP-VARIANT ROLLUP (owner criteria, both symbols, both costs)")
    print("=" * 72)
    for setup, v in rollup.items():
        bits = []
        for sym in ("BTC", "ETH"):
            s = v["per_symbol"][sym]
            if not s.get("present"):
                bits.append(f"{sym}:absent")
                continue
            x = s["x1"]
            bits.append(
                f"{sym}: net={x['net_profit_usdt']:+.0f} "
                f"pf={x['profit_factor']:.2f} dd={x['max_drawdown_pct']:.0f}% "
                f"n={x['n_trades']}"
            )
        flag = "PASS" if v["passes_owner_criteria_both_symbols_both_costs"] else "fail"
        print(f"  {setup:<24} {flag:<4} | " + " | ".join(bits))
    print(f"\ndev survivors: {survivors if survivors else 'NONE'}")

    payload = {
        "attempts": results,
        "rollup": rollup,
        "survivors": survivors,
        "reality_check": rc_payload,
        "criteria": {
            "gate_version": GATE_VERSION,
            "gate_version_note": GATE_VERSION_NOTE,
            "min_trades": MIN_TRADES,
            "min_profit_factor": MIN_PROFIT_FACTOR,
            "max_drawdown_pct": MAX_DRAWDOWN_PCT,
            "min_net_sharpe_1x": MIN_NET_SHARPE_1X,
            "min_net_sharpe_2x": MIN_NET_SHARPE_2X,
        },
    }
    (out_dir / "_batch_summary.json").write_text(
        json.dumps(payload, indent=2, default=str), encoding="utf-8"
    )
    print(f"\nwritten -> {args.out}/_batch_summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
