#!/usr/bin/env python3
"""STAGE 3 — White Reality Check across all four designs, on one basis.

Why this is a separate script, and why it writes no trial row
-------------------------------------------------------------
The batch runner computes the Reality Check from each design's
CPCV-block return series. D2 and D3 raised `CPCVError` (fewer than 5
trades in more than half their blocks), so they have no block series, and
the batch RC therefore covered only D1 and D4 — two of four.

The pre-registration says the Reality Check is across D1-D4. To get all
four onto ONE basis this script re-runs the four 1x engines and uses the
FULL-WINDOW per-bar return series, which every design has regardless of
whether its CPCV succeeded.

Re-running the engine is not a new trial. A trial is a `trials.log` row
stating a hypothesis and a verdict, and all four rows are already written
and immutable. Nothing here tests a new hypothesis, chooses a parameter,
or changes a verdict; it computes a batch-level statistic over the same
four designs from the same dev window. No row is appended, and the four
rows' `notes` point here.

Both numbers are reported rather than one replacing the other. They answer
slightly different questions, and the CPCV-basis one is the stricter of
the two because its blocks are purged.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from loguru import logger  # noqa: E402

from backtest.engine_cs import SLIPPAGE, run_engine_cs  # noqa: E402
from backtest.holdout import load_manifest  # noqa: E402
from backtest.reality_check import align_performance, reality_check  # noqa: E402

import scripts.run_megaloop_batch_2026_12 as B  # noqa: E402

OUT = ROOT / "research" / "megaloop_2026_11" / "stage3_reality_check.json"


def main() -> int:
    logger.remove()
    logger.add(sys.stderr, level="ERROR")

    entry = load_manifest()["TrendEnsembleDonchian"]
    panels = B._load_panels(
        pd.Timestamp(entry["data_start"]), pd.Timestamp(entry["holdout_start"])
    )

    series: list[np.ndarray] = []
    labels: list[str] = []
    detail: dict = {}
    for make in B.DESIGNS:
        d = make(panels)
        sid = d["strategy_id"]
        res = run_engine_cs(
            d["frames"], d["factory"](), period_label="rc-1x",
            funding=d["funding"], leverage=B.LEVERAGE,
            max_gross_weight=d["max_gross"], fee_multiplier=1.0,
            slippage=SLIPPAGE,
        )
        r = res.equity_curve.pct_change().dropna().to_numpy(dtype=float)
        r = r[np.isfinite(r)]
        series.append(r)
        labels.append(sid)
        detail[sid] = {
            "n_periods": int(r.size),
            "mean_per_bar": float(np.mean(r)) if r.size else float("nan"),
            "n_trades": int(getattr(res, "n_trades", 0)),
        }
        print(f"{sid:32} n_periods={r.size:5d} "
              f"mean={detail[sid]['mean_per_bar']:+.6f}")

    aligned = align_performance(series)
    rc = reality_check(
        aligned, block_mean=B.RC_BLOCK_MEAN,
        n_bootstrap=B.RC_BOOTSTRAP, seed=B.RC_SEED,
    )
    rc = dict(rc) if isinstance(rc, dict) else dict(rc.__dict__)
    out = {
        "stage": 3,
        "basis": "full_window_1x_per_bar_returns",
        "run_on": "2026-12-02",
        "candidates": labels,
        "best": labels[int(rc.get("best_index", 0))] if labels else None,
        "params": {
            "block_mean": B.RC_BLOCK_MEAN,
            "n_bootstrap": B.RC_BOOTSTRAP,
            "seed": B.RC_SEED,
        },
        "reality_check": {
            k: (float(v) if isinstance(v, (int, float, np.floating)) else v)
            for k, v in rc.items()
        },
        "per_design": detail,
        "note": (
            "Full-window basis so all four designs are comparable: D2 and "
            "D3 raised CPCVError and so have no purged block series. The "
            "batch runner's CPCV-basis Reality Check, over D1 and D4 only, "
            "is in stage3_summary_all.json and is the stricter of the two. "
            "No trials.log row is written by this script; the four rows "
            "were written by the batch runner and are unchanged."
        ),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    print(f"\nReality Check (full-window basis, {len(labels)} candidates):")
    print(f"  best       = {out['best']}")
    print(f"  V observed = {out['reality_check'].get('v_observed')}")
    print(f"  p-value    = {out['reality_check'].get('p_value')}")
    print(f"  null q     = {out['reality_check'].get('v_null_quantiles')}")
    print(f"\nwritten -> {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
