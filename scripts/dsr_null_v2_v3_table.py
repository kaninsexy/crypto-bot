#!/usr/bin/env python3
"""BK-0022 rule 5 — the v2-vs-v3 bar table, per family.

The authorization requires, before BK-0022 can be closed: *a table per
family showing the bar under v2 vs v3, using LRV ratios measured on the
existing returns where they are available.*

LRV ratios are measured from the per-bar return series persisted under
`backtest/reports/per_bar_returns/<trial_id>.parquet` (gate spec v2).
Only trials run after that store was added have them, so coverage is
partial and this script reports the coverage rather than quietly
substituting a default.

Lag: `max(48 bars, median trade holding time in bars)` per rule 1. Holding
time is not persisted per trial, so the measured median hold from the
order-flow lab (2.25 h at 15 m = 9 bars) is used as the reference — well
below the 48-bar floor, so **the floor binds for every series available**.
That is stated in the output rather than assumed silently.

Usage
-----
    python scripts/dsr_null_v2_v3_table.py
    python scripts/dsr_null_v2_v3_table.py --out docs/bk0022_v2_v3_table.md
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest import dsr as D  # noqa: E402
from backtest import families as F  # noqa: E402
from backtest.holdout import load_manifest  # noqa: E402

PER_BAR = ROOT / "backtest" / "reports" / "per_bar_returns"
REFERENCE_MEDIAN_HOLD_BARS = 9   # measured, order-flow lab (2.25 h at 15 m)


def _dev_bars(entry: dict, bars_per_year: float) -> int:
    """Dev-window length in bars, from the manifest's own dates.

    Used when a trial has no persisted per-bar series, so T is derived
    rather than assumed.
    """
    import pandas as pd

    start = pd.Timestamp(entry["data_start"])
    end = pd.Timestamp(entry["holdout_start"])
    years = (end - start).total_seconds() / (365.25 * 24 * 3600)
    return max(int(years * bars_per_year), 100)


def _load_series(trial_id: str) -> np.ndarray | None:
    p = PER_BAR / f"{trial_id}.parquet"
    if not p.exists():
        return None
    try:
        import pandas as pd

        df = pd.read_parquet(p)
    except Exception:
        return None
    for col in ("strategy_returns", "returns", "strategy"):
        if col in df.columns:
            return df[col].to_numpy(dtype=float)
    return df.iloc[:, 0].to_numpy(dtype=float)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/bk0022_v2_v3_table.md")
    args = ap.parse_args()

    manifest = load_manifest()
    rows = defaultdict(list)
    with (ROOT / "backtest" / "trials.log").open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            e = json.loads(line)
            fam = F.family_of(e.get("strategy_id", ""))
            if (
                fam is None
                or e.get("trial_type") not in ("full_cpcv", "final_gate")
                or e.get("superseded_by")
            ):
                continue
            sh = e.get("sharpe")
            if not isinstance(sh, (int, float)) or not math.isfinite(sh):
                continue
            rows[fam].append(e)

    out_lines: list[str] = []
    print(f"{'family':<26}{'N':>4}{'Nused':>6}{'V_v2':>8}{'bar_v2':>8}"
          f"{'lrv':>7}{'cov':>8}{'bar_v3':>8}{'delta':>8}")
    print("-" * 84)

    table = []
    for fam in sorted(rows):
        evs = rows[fam]
        sharpes = [float(e["sharpe"]) for e in evs]
        n = len(sharpes)
        n_family = n + 1
        n_used = F.n_trials_allowance(fam, n_family)

        if n >= 2:
            m = sum(sharpes) / n
            v2 = sum((x - m) ** 2 for x in sharpes) / n
        else:
            v2 = 1.0

        # PER-TRIAL bars (then take the family median), because
        # bars_per_year and T must come from the SAME trial. An earlier
        # version picked one representative timeframe for the family and a
        # median T across all of its trials; in `carry`, which mixes a 1h
        # and a 1d member, that paired a DAILY bars_per_year with an HOURLY
        # series length and produced a bar of 0.35 — a units mismatch, not
        # a result.
        per_trial_v2, per_trial_v3, lrvs, tfs_seen = [], [], [], set()
        for e in evs:
            sid = e["strategy_id"]
            entry = manifest.get(sid)
            if entry is None:
                continue
            tf = entry["timeframe"]
            tfs_seen.add(tf)
            bpy_i = D.bars_per_year_for_timeframe(tf)

            arr = _load_series(e.get("trial_id", ""))
            if arr is not None and arr.size >= 100 and np.all(np.isfinite(arr)):
                t_i = int(arr.size)
                lrv_i = D.newey_west_lrv_ratio(arr, D.HAC_MIN_LAG)
                lrvs.append(lrv_i)
            else:
                # No persisted series: derive T from the manifest's own dev
                # window and this trial's timeframe, rather than guessing.
                t_i = _dev_bars(entry, bpy_i)
                lrv_i = None

            per_trial_v2.append(D.required_annual_sharpe_for_dsr(
                n_family, bars_per_year=bpy_i, t=t_i,
                sr_var_trials=v2, null_model=D.NULL_V2_FAMILY,
            ))
            per_trial_v3.append(D.required_annual_sharpe_for_dsr(
                n_used, bars_per_year=bpy_i, t=t_i,
                lrv_ratio=1.0 if lrv_i is None else lrv_i,
                null_model=D.NULL_V3_SAMPLING_HAC,
            ))

        if not per_trial_v2:
            continue
        cov = f"{len(lrvs)}/{n}"
        lrv = statistics.median(lrvs) if lrvs else float("nan")
        tf = ",".join(sorted(tfs_seen))
        t_rep = 0
        bar_v2 = statistics.median(per_trial_v2)
        bar_v3 = statistics.median(per_trial_v3)
        lrv_used = 1.0 if math.isnan(lrv) else lrv
        lrv_s = "n/a" if math.isnan(lrv) else f"{lrv:.2f}"
        # Item 1 (2026-11-29): zero LRV coverage means lrv=1.0 was ASSUMED,
        # and 1.0 is the FLOOR -- the least strict value available. Such a
        # bar is PROVISIONAL, not measured.
        provisional = not lrvs
        flag = "PROVISIONAL" if provisional else ""
        print(f"{fam:<26}{n:>4}{n_used:>6}{v2:>8.3f}{bar_v2:>8.2f}"
              f"{lrv_s:>7}{cov:>8}{bar_v3:>8.2f}{bar_v3 - bar_v2:>+8.2f}"
              f"  {flag}")
        table.append({
            "family": fam, "n": n, "n_family": n_family, "n_used": n_used,
            "timeframe": tf, "t_representative": t_rep,
            "v2_sr_var": v2, "bar_v2": bar_v2,
            "lrv_measured": None if math.isnan(lrv) else lrv,
            "lrv_used": lrv_used, "lrv_coverage": cov,
            "bar_v3": bar_v3, "delta": bar_v3 - bar_v2,
            "provisional": provisional,
        })

    best = 2.899  # highest dev Sharpe in trials.log (FundingRateHarvest_BTC)
    print()
    print(f"Reference: highest dev Sharpe ever recorded = +{best:.3f}")
    print(f"v2 bars above it: "
          f"{sum(1 for r in table if r['bar_v2'] > best)}/{len(table)}")
    print(f"v3 bars above it: "
          f"{sum(1 for r in table if r['bar_v3'] > best)}/{len(table)}")
    print(f"LRV floor note: the 48-bar floor binds for every measured "
          f"series (reference median hold "
          f"{REFERENCE_MEDIAN_HOLD_BARS} bars < 48).")

    md = ["# BK-0022 — bar under the v2 vs v3 null, per family", "",
          "Generated by `scripts/dsr_null_v2_v3_table.py`. Rule 5 of the",
          "2026-11-29 authorization.", "",
          "`bar` = minimum dev annualised Sharpe reaching DSR >= 0.95.",
          "`N used` is the BK-0001 per-family allowance (v3 only):",
          "max(2*N, N + 1.5*estimated_missing), permanent as of",
          "2026-11-29 — see backtest/families.py and",
          "scripts/bk0001_missing_trials_estimate.py.",
          "`lrv` is the MEDIAN Newey-West ratio measured on the family's",
          "persisted per-bar return series; `cov` is how many of the",
          "family's trials have one. Where none do, lrv = 1.0 is used and",
          "the column reads `n/a` — that is a coverage gap, not a",
          "measurement.", "",
          "**A bar marked PROVISIONAL rests on an ASSUMED lrv of 1.0, and",
          "1.0 is the FLOOR — the least strict value available. It is not a",
          "conservative default: a family with no persisted per-bar series",
          "gets the loosest possible gate. Every new trial must persist its",
          "series (BK-0001 item 1, 2026-11-29); a trial whose series is",
          "missing fails pre-flight.**", "",
          "| family | N | N used | V v2 | bar v2 | lrv | cov | bar v3 | delta | status |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in table:
        lrv_s = "n/a" if r["lrv_measured"] is None else f"{r['lrv_measured']:.2f}"
        md.append(
            f"| `{r['family']}` | {r['n']} | {r['n_used']} | "
            f"{r['v2_sr_var']:.3f} | {r['bar_v2']:.2f} | {lrv_s} | "
            f"{r['lrv_coverage']} | {r['bar_v3']:.2f} | "
            f"{r['delta']:+.2f} | "
            f"{'**PROVISIONAL**' if r['provisional'] else 'measured'} |"
        )
    prov = [r["family"] for r in table if r["provisional"]]
    md += ["",
           f"PROVISIONAL families ({len(prov)} of {len(table)}): "
           + (", ".join(f"`{x}`" for x in prov) if prov else "none") + ".",
           f"Highest dev Sharpe ever recorded in `trials.log`: **+{best:.3f}** "
           "(`FundingRateHarvest_BTC`).",
           f"- v2 bars above that unreachable line: "
           f"**{sum(1 for r in table if r['bar_v2'] > best)}/{len(table)}**",
           f"- v3 bars above it: "
           f"**{sum(1 for r in table if r['bar_v3'] > best)}/{len(table)}**",
           "",
           "The 48-bar Bartlett floor binds for every series measured: the "
           f"reference median holding time is {REFERENCE_MEDIAN_HOLD_BARS} "
           "bars (2.25 h at 15 m, measured in the order-flow lab), well "
           "below 48, so `max(48, median hold)` resolves to 48 throughout.",
           ""]
    out = ROOT / args.out
    out.write_text("\n".join(md), encoding="utf-8")
    print(f"\nwritten -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
