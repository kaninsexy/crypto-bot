#!/usr/bin/env python3
"""BK-0033 diagnostic — block-Sharpe distribution with warm-up exclusion OFF vs ON.

DIAGNOSTIC ONLY. Writes no trials.log row, re-verdicts nothing, never reads
the holdout: the dev window comes from the manifest entry and every panel is
asserted to end before `holdout_start`.

For D5 (BreadthDonchian20, row ef28f00c…) and D2 (BTCETHDonchian20, row
17f23b0a…) it re-runs `run_cpcv_cs` with the SAME config the batch runners
used, once with `exclude_warmup=False` (the pre-2026-12-03 rule, which must
reproduce the stored row) and once with `exclude_warmup=True` (the new
default).

D2's stored row is a CPCVError (valid 1/10 blocks: 58 trades in 4 years).
The warm-up switch does not change trade counts, so D2 errors both ways; for
the table this script ALSO reports every block's Sharpe with the
>=5-trades-per-block floor lifted. Those numbers are descriptive only — the
floor exists because they are not reliable — and are labelled as such.

Usage:  python scripts/diag_bk0033_warmup.py
Output: research/followup_2026_12/bk0033_diagnostic.json
"""

from __future__ import annotations

import dataclasses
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

import backtest.cpcv_cs as _cpcv_cs  # noqa: E402
from backtest.cpcv_common import CPCVConfig, CPCVError, summarize  # noqa: E402
from backtest.holdout import load_manifest  # noqa: E402
from scripts.run_megaloop_batch_2026_12 import (  # noqa: E402
    CPCV_BLOCKS,
    CPCV_K_HELD_OUT,
    CPCV_MIN_TRADEABLE,
    CPCV_WARMUP,
    LEVERAGE,
    _design_d2,
    _frames,
    _load_panels,
)
from scripts.run_d5_breadth_donchian20 import MAX_GROSS as D5_MAX_GROSS  # noqa: E402
from strategies.breadth_donchian20 import BreadthDonchian20  # noqa: E402

OUT = ROOT / "research" / "followup_2026_12" / "bk0033_diagnostic.json"
D5_ROW = "ef28f00c126d4f57a604956cccac6694"
D2_ROW = "17f23b0a903d465585cc757fd756e2f2"


def _cfg(exclude_warmup: bool) -> CPCVConfig:
    return CPCVConfig(
        n_blocks=CPCV_BLOCKS, k_held_out=CPCV_K_HELD_OUT,
        purge_periods=0, embargo_periods=0,
        strategy_warmup_candles=CPCV_WARMUP,
        min_tradeable_candles_per_block=CPCV_MIN_TRADEABLE,
        exclude_warmup=exclude_warmup,
    )


def _run(frames, factory, funding, max_gross, *, exclude_warmup: bool,
         lift_floor: bool = False) -> dict:
    """One run_cpcv_cs call; `lift_floor` sets the per-block trade floor to 0
    (descriptive only, for a design that CPCVErrors under the real floor)."""
    saved = _cpcv_cs._MIN_EVENTS_PER_BLOCK
    if lift_floor:
        _cpcv_cs._MIN_EVENTS_PER_BLOCK = 0
    try:
        res = _cpcv_cs.run_cpcv_cs(
            frames, factory(), _cfg(exclude_warmup), funding=funding,
            leverage=LEVERAGE, max_gross_weight=max_gross,
            reference_symbol="BTCUSDT" if "BTCUSDT" in frames else None,
            period_prefix="diag-bk0033")
    except CPCVError as exc:
        return {"cpcv_error": str(exc)}
    finally:
        _cpcv_cs._MIN_EVENTS_PER_BLOCK = saved
    valid = [r for r in res.per_block_returns if r.size > 0]
    concat = np.concatenate(valid) if valid else np.array([])
    return {
        "per_block_sharpes": [None if math.isnan(s) else float(s)
                              for s in res.per_block_sharpes],
        "trades_per_block": list(res.trades_per_path),
        "returns_per_block": [int(r.size) for r in res.per_block_returns],
        "sharpe_distribution": res.sharpe_distribution,
        "T": int(concat.size),
        "_concat": concat,
    }


def _matches_stored(off: dict, row: dict, per_bar_path: Path) -> dict:
    stored = row["cpcv"]["sharpe_distribution"]
    got = off["sharpe_distribution"]
    keys = [("mean",), ("std",)] + [("quantiles", q) for q in
                                     ("p05", "p25", "p50", "p75", "p95")]
    diffs = {}
    for k in keys:
        a = stored
        b = got
        for part in k:
            a, b = a[part], b[part]
        diffs[".".join(k)] = abs(float(a) - float(b))
    out = {"max_abs_diff_distribution": max(diffs.values())}
    if per_bar_path.exists():
        pb = pd.read_parquet(per_bar_path)["strategy_return"].to_numpy(float)
        same_len = pb.size == off["_concat"].size
        out["per_bar_T_stored"] = int(pb.size)
        out["per_bar_identical"] = bool(
            same_len and np.array_equal(pb, off["_concat"]))
    return out


def _read_row(trial_id: str) -> dict:
    with open(ROOT / "backtest" / "trials.log", encoding="utf-8") as fh:
        for line in fh:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("trial_id") == trial_id:
                return r
    raise SystemExit(f"row {trial_id} not found")


def _public(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def main() -> int:
    logger.remove()
    logger.add(sys.stderr, level="ERROR")
    manifest = load_manifest()
    entry = manifest["BreadthDonchian20"]
    assert entry["holdout_start"] == manifest["BTCETHDonchian20"]["holdout_start"]
    dev_start = pd.Timestamp(entry["data_start"])
    dev_end = pd.Timestamp(entry["holdout_start"])
    panels = _load_panels(dev_start, dev_end)
    assert panels["close"].index.max() < dev_end, "dev panel reaches the holdout"
    print(f"dev {dev_start.date()} -> {dev_end.date()} (exclusive); "
          f"{panels['close'].shape[1]} symbols x {panels['close'].shape[0]} bars")

    report: dict = {"generated_by": "scripts/diag_bk0033_warmup.py",
                    "dev_start": str(dev_start), "dev_end": str(dev_end),
                    "cpcv": {"n_blocks": CPCV_BLOCKS,
                             "strategy_warmup_candles": CPCV_WARMUP,
                             "min_tradeable_candles_per_block":
                                 CPCV_MIN_TRADEABLE},
                    "designs": {}}

    # ── D5 ──
    frames = _frames(panels)

    def make_d5():
        return BreadthDonchian20(panels["quote_volume"],
                                 history_bars=panels["history_bars"])

    d5_off = _run(frames, make_d5, panels["funding"], D5_MAX_GROSS,
                  exclude_warmup=False)
    d5_on = _run(frames, make_d5, panels["funding"], D5_MAX_GROSS,
                 exclude_warmup=True)
    check = _matches_stored(
        d5_off, _read_row(D5_ROW),
        ROOT / "backtest" / "reports" / "per_bar_returns" / f"{D5_ROW}.parquet")
    report["designs"]["D5 BreadthDonchian20"] = {
        "row": D5_ROW, "off": _public(d5_off), "on": _public(d5_on),
        "off_reproduces_stored_row": check}
    print("D5 OFF vs stored:", check)

    # ── D2 ──
    d2 = _design_d2(panels)
    rec: dict = {"row": D2_ROW}
    for flag, name in ((False, "off"), (True, "on")):
        rec[name] = _public(_run(d2["frames"], d2["factory"], d2["funding"],
                                 d2["max_gross"], exclude_warmup=flag))
        rec[name + "_floor_lifted_descriptive"] = _public(
            _run(d2["frames"], d2["factory"], d2["funding"], d2["max_gross"],
                 exclude_warmup=flag, lift_floor=True))
    stored_note = _read_row(D2_ROW)["notes"]
    rec["off_reproduces_stored_row"] = {
        "stored_is_cpcv_error": "CPCVError" in stored_note,
        "off_error": rec["off"].get("cpcv_error"),
        "same_error_text": (rec["off"].get("cpcv_error") or "") in stored_note,
    }
    report["designs"]["D2 BTCETHDonchian20"] = rec
    print("D2 OFF vs stored:", rec["off_reproduces_stored_row"])

    OUT.write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    for name, d in report["designs"].items():
        for k in ("off", "on", "off_floor_lifted_descriptive",
                  "on_floor_lifted_descriptive"):
            if k in d:
                v = d[k]
                if "cpcv_error" in v:
                    print(f"{name:24} {k:30} CPCVError: {v['cpcv_error'][:70]}")
                else:
                    sd = v["sharpe_distribution"]
                    q = sd["quantiles"]
                    print(f"{name:24} {k:30} mean {sd['mean']:+.3f} p50 "
                          f"{q['p50']:+.3f} p05 {q['p05']:+.3f} p95 "
                          f"{q['p95']:+.3f} T {v['T']}")
    print(f"written -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
