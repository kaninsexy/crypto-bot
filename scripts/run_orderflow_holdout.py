#!/usr/bin/env python3
"""Holdout final gate for order-flow-lab dev survivors. ONE read each.

Runs only for setup variants that cleared every owner criterion on BOTH
symbols at BOTH cost levels on dev.  For each surviving (setup, symbol)
it performs the single audited `load_holdout` read, evaluates at both
cost levels, and writes one schema-v2 `final_gate` row.

Mirrors `backtest/runner.py::_run_strategy_final_gate` field for field —
the final_gate row shape is the project's, not this lab's — and differs
only in that the lab's cost model is installed around the run.

Refuses, loudly, rather than improvising, when:
  * the named strategy is not a dev survivor (the holdout is
    single-access; spending it on a design that already failed dev
    destroys the one read that mattered);
  * no prior `full_cpcv` row exists (a final_gate is not an entry point
    for an un-validated design);
  * the holdout has already been read for that strategy
    (`HoldoutAlreadyAccessed` from the harness itself).

Usage
-----
    python scripts/run_orderflow_holdout.py --dry-run
    python scripts/run_orderflow_holdout.py --confirm
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import backtest.holdout as _holdout  # noqa: E402
from backtest import families as _families  # noqa: E402
from backtest import trials as _trials  # noqa: E402
from backtest.dsr import (  # noqa: E402
    bars_per_year_for_timeframe,
    deflated_sharpe,
    dsr_notes_marker,
)
from backtest.trial_gates import (  # noqa: E402
    STAGE_FINAL_GATE,
    apply_trial_gates,
    assert_series_persisted,
)
from backtest.verdict import compute_verdict  # noqa: E402
from data.orderflow_costs import MIN_SLIPPAGE_TICKS, TICK_SIZE  # noqa: E402
from data.orderflow_frame import base_symbol  # noqa: E402
from data.orderflow_funding import assert_trade_times_are_bar_times  # noqa: E402
from scripts.orderflow_lab_common import (  # noqa: E402
    COST_MULTIPLIERS,
    ENGINE_WARM_UP,
    POT_USDT,
    _engine,
    _metrics,
    _factory,
    install_costs,
    quiet_logs,
)
from scripts.run_orderflow_lab import _criteria  # noqa: E402


def _median_hold_bars_holdout(trades: list, timeframe: str) -> int:
    """Median holding time in BARS, for the Bartlett lag. 0 when unknown,
    which leaves the 48-bar floor in charge rather than shrinking the lag."""
    from scripts.orderflow_lab_common import _median_hold_bars

    return _median_hold_bars(trades, timeframe)


def _latest_full_cpcv(strategy_id: str) -> dict | None:
    latest, latest_ts = None, ""
    for row in _trials.read_trials(
        strategy_id=strategy_id, trial_type="full_cpcv"
    ):
        ts = row.get("ts", "")
        if ts > latest_ts:
            latest, latest_ts = row, ts
    return latest


def run_one(strategy_id: str, out_dir: Path) -> dict:
    manifest = _holdout.load_manifest()
    entry = manifest[strategy_id]
    timeframe = entry["timeframe"]
    bpy = bars_per_year_for_timeframe(timeframe)

    prior = _latest_full_cpcv(strategy_id)
    if prior is None:
        raise RuntimeError(
            f"final_gate for {strategy_id!r}: no prior full_cpcv row. A "
            "final_gate is not the entry point for an un-validated design."
        )

    # THE single audited read.
    holdout_df = _holdout.load_holdout(
        strategy_id,
        caller=f"phase4.{strategy_id}.final_dsr",
        reason="order-flow lab final gate (dev survivor)",
    )
    holdout_df = holdout_df.drop(columns=["symbol"], errors="ignore")
    print(f"  holdout rows={len(holdout_df)} "
          f"{holdout_df.index[0]} .. {holdout_df.index[-1]}")

    per_cost: dict[float, dict] = {}
    for mult in COST_MULTIPLIERS:
        ctx = install_costs(entry["symbol"], mult)
        try:
            strat = _factory(strategy_id, entry["symbol"], timeframe)()
            res = _engine(entry["symbol"], mult).run(
                df=holdout_df, strategy=strat,
                period_label=f"final_gate-{strategy_id}-x{mult:g}",
            )
            fstats = ctx.hook.stats
            ctx.hook.assert_clean()
        finally:
            ctx.restore()
        assert_trade_times_are_bar_times(res.trade_history, holdout_df.index)
        slip_per_unit = (
            2.0 * MIN_SLIPPAGE_TICKS * TICK_SIZE[base_symbol(entry["symbol"])]
            * mult
        )
        per_cost[mult] = {
            "result": res,
            "metrics": _metrics(
                res.equity_curve, res.trade_history,
                slip_per_unit=slip_per_unit,
            ),
            "funding": fstats,
        }

    std = per_cost[1.0]
    res = std["result"]
    returns = res.equity_curve.pct_change().dropna().values.astype(float)
    fam = _families.family_sharpe_stats(strategy_id)
    # BK-0022 rule 2. The 2x BK-0001 allowance lives inside
    # dsr_from_cpcv_result, but compute_verdict takes n_trials from ITS
    # CALLER and calls deflated_sharpe directly — so a final_gate would
    # otherwise be gated at the un-doubled N while a dev trial was gated at
    # 2N. Applying it here keeps the two stages on the same null.
    n_family = max(fam.n_trials + 1, 1)
    n_used = _families.n_trials_allowance(fam.family, n_family)
    verdict = compute_verdict(
        strategy_id=strategy_id,
        sr_candidate=float(res.metrics.sharpe_ratio),
        returns=returns,
        total_trades=int(res.metrics.total_trades),
        baseline_df=holdout_df,
        n_trials=n_used,
        bars_per_year=bpy,
        sr_var_trials=fam.sr_var,
    )
    # Rebuild the DSRResult for the rule-3 notes marker, with the SAME
    # inputs compute_verdict used, then assert the two agree. A marker that
    # described a different computation from the one that produced the
    # verdict would be worse than no marker.
    _dsr_for_marker = deflated_sharpe(
        sr_candidate=float(res.metrics.sharpe_ratio),
        returns=returns,
        n_trials=n_used,
        bars_per_year=bpy,
        sr_var_trials=fam.sr_var,
        n_family=n_family,
    )
    if math.isfinite(verdict.dsr) and not math.isclose(
        _dsr_for_marker.dsr, verdict.dsr, rel_tol=1e-9, abs_tol=1e-12
    ):
        raise AssertionError(
            f"notes-marker DSR {_dsr_for_marker.dsr} disagrees with the "
            f"verdict's {verdict.dsr}; the marker would misdescribe the row"
        )
    dsr_holdout = (
        float(verdict.dsr) if not math.isnan(verdict.dsr) else float("nan")
    )

    # STAGE 0c: one shared gate, benchmark REQUIRED. BTC buy-and-hold at
    # this lab's 15m timeframe, over exactly the holdout window.
    from data.orderflow_frame import load_orderflow_signal_frame

    btc = load_orderflow_signal_frame("OFBTCUSDT")
    bench = btc["close"].loc[
        (btc.index >= holdout_df.index[0]) & (btc.index <= holdout_df.index[-1])
    ]
    from backtest.gate_config import annualised_sharpe

    gate = apply_trial_gates(
        strategy_id=strategy_id,
        stage=STAGE_FINAL_GATE,
        sr_candidate=float(res.metrics.sharpe_ratio),
        per_bar_returns=returns,
        bars_per_year=bpy,
        median_hold_bars=_median_hold_bars_holdout(res.trade_history, timeframe),
        benchmark_close=bench,
        strategy_equity=res.equity_curve,
        net_profit_usdt=std["metrics"]["net_profit_usdt"],
        profit_factor=std["metrics"]["profit_factor"],
        n_trades=std["metrics"]["n_trades"],
        max_dd_pct=std["metrics"]["max_drawdown_pct"],
        sharpe_1x=annualised_sharpe(res.equity_curve, bpy),
        sharpe_2x=annualised_sharpe(per_cost[2.0]["result"].equity_curve, bpy),
    )
    c1 = dict(gate.economic["criteria"])
    c2 = _criteria(per_cost[2.0]["metrics"])

    event = {
        "strategy_id": strategy_id,
        "variation_id": prior.get("variation_id", "final_gate"),
        "trial_type": "final_gate",
        "params": prior.get("params", {}),
        "hypothesis": prior.get("hypothesis", "order-flow lab final gate"),
        "split_holdout_start": prior.get(
            "split_holdout_start", entry["holdout_start"]
        ),
        "symbols": prior.get("symbols", [entry["symbol"]]),
        "n_trades": int(res.metrics.total_trades),
        "sharpe": float(res.metrics.sharpe_ratio),
        "cpcv": prior["cpcv"],
        "dsr_validation": prior["dsr_validation"],
        "dsr_holdout": dsr_holdout,
        "verdict": verdict.verdict,
        "trade_count_pass": verdict.trade_count_pass,
        "mintrl_pass": verdict.mintrl_pass,
        "mt_mean_pass": verdict.mt_mean_pass,
        "baseline_pass": verdict.baseline_pass,
        "sr_zero_expected_at_eval": verdict.sr_zero_expected_at_eval,
        "mintrl_required_at_eval": verdict.mintrl_required_at_eval,
        "baseline_sharpe_at_eval": verdict.baseline_sharpe_at_eval,
        "total_trades": int(res.metrics.total_trades),
        "notes": (
            f"{strategy_id}: order-flow lab HOLDOUT final gate, single "
            "audited read via backtest/holdout.py. Owner criteria at "
            f"standard costs: {c1}; at 2x costs: {c2}. Net "
            f"{std['metrics']['net_profit_usdt']:+.2f} USDT, pf "
            f"{std['metrics']['profit_factor']:.2f}, dd "
            f"{std['metrics']['max_drawdown_pct']:.1f}%, "
            f"{std['metrics']['n_trades']} trades, funding "
            f"{std['metrics']['total_funding_usdt']:+.2f}. NOTE: the DSR "
            "criterion was established UNREACHABLE for this family before "
            "any trial ran (dev annualised SR of 6.00 required; see "
            "research/orderflow_lab_power_preflight.json and BK-0022), so "
            "dsr_holdout is forensic here, not the gate. "
            # BK-0022 rule 3.
            + gate.notes_marker
            + (" GATE: " + "; ".join(gate.reasons) if gate.reasons else "")
        ),
    }
    per_bar = res.equity_curve.pct_change().dropna()
    _trials.record_trial(
        event,
        per_bar_returns=per_bar.values.astype(float),
        per_bar_benchmark=(
            holdout_df["close"].pct_change().dropna().values.astype(float)
        ),
        per_bar_index=per_bar.index,
    )

    assert_series_persisted(event["trial_id"])
    summary = {
        "strategy_id": strategy_id,
        "trial_id": event["trial_id"],
        "verdict": verdict.verdict,
        "sharpe": float(res.metrics.sharpe_ratio),
        "dsr_holdout": dsr_holdout,
        "gate": {
            "all_pass_per_trial": gate.all_pass_per_trial,
            "dsr_pass": gate.dsr_pass, "economic_pass": gate.economic_pass,
            "reasons": list(gate.reasons),
        },
        "x1": {**std["metrics"], "criteria": c1,
               "all_pass": gate.economic_pass, "funding": std["funding"]},
        "x2": {**per_cost[2.0]["metrics"], "criteria": c2,
               "all_pass": bool(c2.get("_all_pass"))},
        "holdout_rows": int(len(holdout_df)),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{strategy_id}_holdout.json").write_text(
        json.dumps(summary, indent=2, default=str), encoding="utf-8"
    )
    print(f"  verdict={verdict.verdict} sr={res.metrics.sharpe_ratio:.3f} "
          f"net={std['metrics']['net_profit_usdt']:+.1f} "
          f"pf={std['metrics']['profit_factor']:.2f} "
          f"dd={std['metrics']['max_drawdown_pct']:.1f}% "
          f"n={std['metrics']['n_trades']} | trial {event['trial_id']}")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", default="research/orderflow_runs")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--confirm", action="store_true",
                    help="required to actually consume holdout reads")
    args = ap.parse_args()

    quiet_logs()
    runs = ROOT / args.runs
    batch_path = runs / "_batch_summary.json"
    if not batch_path.exists():
        print(f"ABORT: {batch_path} not found. Run the dev batch first.")
        return 1
    batch = json.loads(batch_path.read_text(encoding="utf-8"))
    survivors = batch.get("survivors") or []

    print("=" * 72)
    print("ORDER-FLOW LAB -- HOLDOUT FINAL GATE")
    print("=" * 72)
    if not survivors:
        print("No dev survivors. NO holdout read is performed.")
        print("This is the correct outcome, not a skipped step: the holdout "
              "is single-access per strategy, and spending a read on a "
              "design that already failed dev destroys the one read that "
              "would have mattered later.")
        (runs / "_holdout_summary.json").write_text(
            json.dumps({
                "survivors": [],
                "holdout_reads_performed": 0,
                "reason": "no dev survivor cleared the owner criteria on "
                          "both symbols at both cost levels",
            }, indent=2),
            encoding="utf-8",
        )
        return 0

    targets = [f"{s}_{sym}" for s in survivors for sym in ("BTC", "ETH")]
    print(f"dev survivors: {survivors}")
    print(f"holdout reads to perform ({len(targets)}): {targets}")
    if args.dry_run or not args.confirm:
        print("\n--dry-run (or --confirm absent): nothing read, nothing "
              "written.")
        return 0

    out: dict[str, dict] = {}
    for sid in targets:
        print(f"\n{sid}")
        try:
            out[sid] = run_one(sid, runs)
        except Exception as exc:  # noqa: BLE001
            print(f"  FAILED: {type(exc).__name__}: {exc}")
            out[sid] = {"strategy_id": sid, "error": repr(exc)}

    (runs / "_holdout_summary.json").write_text(
        json.dumps({
            "survivors": survivors,
            "holdout_reads_performed": sum(1 for v in out.values()
                                           if "error" not in v),
            "results": out,
        }, indent=2, default=str),
        encoding="utf-8",
    )
    print(f"\nwritten -> {args.runs}/_holdout_summary.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
