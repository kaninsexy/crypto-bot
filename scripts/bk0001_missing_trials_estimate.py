#!/usr/bin/env python3
"""BK-0001 — estimate the pre-2026-05-05 trials missing from this trials.log.

Owner authorization 2026-11-29 (BK-0022 follow-up, item 4): with no Mac
copy available at ``imports/``, estimate the missing pre-2026-05-05 trial
count per family from the docs and git history, set the per-family N
allowance to

    max(2 * N_family, N_family + 1.5 * estimated_missing)

make it permanent, and document the estimate and its sources.

This script IS that documentation: it recomputes the estimate from the
repository rather than leaving a number in a comment, so the figure in
``backtest/families.py`` can be checked against its evidence at any time.

THE EVIDENCE
------------
This machine's ``backtest/trials.log`` holds **zero** rows stamped before
2026-05-05 (verified below); the earliest is 2026-05. That is BK-0001:
the pre-2026-05-05 rows exist only on the Mac file.

What ran before that date, and is therefore missing:

1. **Phase 3c dev_cpcv, 2026-04-26 — 10 strategies, one trial each.**
   Sourced from the ten ``Phase 3c verdict (2026-04-26)`` entries in
   ``docs/strategies.md`` (one per original-portfolio strategy) and the
   ``2026-04-26 — Phase 3c dev_cpcv all-strategies result`` entry in
   ``docs/research_log.md``.

2. **BearShort's pre-fix row is NOT counted.** ``docs/strategies.md``
   records both a ``Phase 3c original (2026-04-26 pre-fix, simulator
   bug)`` verdict and a post-fix re-run, and states the pre-fix row was
   *"Superseded by the post-fix re-run on commit 25bd843"*.
   ``count_trials_for_dsr`` excludes rows carrying ``superseded_by``, so
   a superseded row would not have contributed to N even if it were
   present. Counting it would inflate the allowance on a row the gate
   itself ignores.

3. **Smoke rows are NOT counted.** ``count_trials_for_dsr`` admits only
   ``full_cpcv`` and ``final_gate``, so Phase 3a/3b smoke runs are
   irrelevant to N however many there were.

Net: **10** non-superseded, DSR-counting trials are missing, distributed
over four families by the taxonomy in
``backtest/strategy_families.json``.

WHY THIS IS A FLOOR, NOT A GUESS AT THE TRUTH
---------------------------------------------
It counts only what the docs name explicitly. Any pre-2026-05-05 trial
that was run but never written up is invisible here and absent from the
estimate, so the real missing count can only be HIGHER. The ``1.5 x``
factor in the allowance formula is what covers that gap; the ``2 x``
floor is what covers a family the docs happen to say nothing about.

Usage
-----
    python scripts/bk0001_missing_trials_estimate.py
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest import families as F  # noqa: E402

CUTOFF = "2026-05-05"

#: The ten original-portfolio strategies that carry a Phase 3c dev_cpcv
#: verdict dated 2026-04-26 in docs/strategies.md. BearShort appears once:
#: its pre-fix row is superseded and so does not count toward N.
PHASE_3C_STRATEGIES: tuple[str, ...] = (
    "DCA", "Supertrend", "MeanReversion", "GridTrading", "Breakout",
    "TrendFollowing", "BearShort", "VWAP", "VolatilityBreakout",
    "DualMomentum",
)

SOURCES: tuple[str, ...] = (
    "docs/strategies.md — ten 'Phase 3c verdict (2026-04-26)' entries",
    "docs/strategies.md — 'Phase 3c original (2026-04-26 pre-fix, simulator "
    "bug) ... Superseded by the post-fix re-run on commit 25bd843'",
    "docs/research_log.md — '2026-04-26 — Phase 3c dev_cpcv all-strategies "
    "result + structural diagnosis'",
    "docs/research_log.md — '2026-04-26 — Simulator short-pnl fix and "
    "BearShort dev_cpcv re-run'",
    "backtest/trials.log — zero rows stamped before 2026-05-05 (BK-0001)",
)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true", help="emit JSON only")
    args = ap.parse_args()

    # (0) Confirm the premise: nothing pre-cutoff is present locally.
    n_pre = 0
    months: Counter = Counter()
    with (ROOT / "backtest" / "trials.log").open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            ts = str(json.loads(line).get("ts", ""))
            months[ts[:7]] += 1
            if ts < CUTOFF:
                n_pre += 1

    # (1) Distribute the ten Phase 3c trials over families.
    missing: Counter = Counter()
    unmapped = []
    for sid in PHASE_3C_STRATEGIES:
        fam = F.family_of(sid)
        if fam is None:
            unmapped.append(sid)
            continue
        missing[fam] += 1

    # (2) Current family counts, exactly as the gate sees them.
    allowances = {}
    for fam in sorted(set(list(missing) + _all_families())):
        n_family = _family_n_plus_one(fam)
        est = missing.get(fam, 0)
        allowances[fam] = {
            "n_family": n_family,
            "estimated_missing": est,
            "allowance": F.n_trials_allowance(fam, n_family),
            "floor_2x": 2 * n_family,
            "estimate_term": math.ceil(n_family + 1.5 * est),
        }

    report = {
        "computed_on": "2026-11-29",
        "cutoff": CUTOFF,
        "rows_before_cutoff_present_locally": n_pre,
        "rows_by_month": dict(sorted(months.items())),
        "phase_3c_strategies": list(PHASE_3C_STRATEGIES),
        "estimated_missing_per_family": dict(missing),
        "total_estimated_missing": sum(missing.values()),
        "unmapped_strategies": unmapped,
        "allowances": allowances,
        "sources": list(SOURCES),
        "note": (
            "The estimate counts only trials the docs name explicitly, so it "
            "is a FLOOR: an unwritten-up trial is invisible here. The 1.5x "
            "factor covers that gap and the 2x floor covers a family the "
            "docs say nothing about."
        ),
    }

    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print("=" * 74)
    print("BK-0001 — missing pre-2026-05-05 trials, per family")
    print("=" * 74)
    print(f"rows before {CUTOFF} present in this trials.log: {n_pre}")
    print(f"rows by month: {dict(sorted(months.items()))}")
    if unmapped:
        print(f"WARNING unmapped strategies: {unmapped}")
    print()
    print(f"{'family':<28}{'N_fam':>7}{'est':>5}{'2xN':>6}"
          f"{'N+1.5e':>8}{'allowance':>11}")
    print("-" * 74)
    for fam, a in sorted(allowances.items()):
        print(f"{fam:<28}{a['n_family']:>7}{a['estimated_missing']:>5}"
              f"{a['floor_2x']:>6}{a['estimate_term']:>8}{a['allowance']:>11}")
    print()
    print(f"total estimated missing: {sum(missing.values())}")
    print("\nsources:")
    for s in SOURCES:
        print(f"  - {s}")
    print(f"\n{report['note']}")
    return 0


def _all_families() -> list[str]:
    fams = F.load_families()
    return sorted({
        v["family"] for v in fams.values()
        if isinstance(v, dict) and "family" in v
    })


def _family_n_plus_one(fam: str) -> int:
    """Family trial count + 1, the convention the gate uses."""
    fams = F.load_families()
    member = next(
        (sid for sid, v in fams.items()
         if isinstance(v, dict) and v.get("family") == fam),
        None,
    )
    if member is None:
        return 1
    return max(F.family_sharpe_stats(member).n_trials + 1, 1)


if __name__ == "__main__":
    sys.exit(main())
