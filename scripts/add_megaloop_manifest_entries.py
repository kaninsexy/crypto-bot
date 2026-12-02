#!/usr/bin/env python
"""Append the 4 megaloop STAGE 2 entries (D1-D4) to the holdout manifest.

`backtest/holdout_manifest.json` is a sacred-harness FILE.  What CLAUDE.md
reserves to the human is a change to its SCHEMA ("holdout_manifest.json
field shape"); it states explicitly that "append-only data writes within
the established schema are governed elsewhere".  This script is an
append-only data write within the established schema, and it is the same
mechanism Phase 4.F used on 2026-09-02
(`scripts/add_binance_um_manifest_entries.py`, caller
`phase4f.manifest_add`) and the order-flow lab used on 2026-11-28.

Owner pre-authorization 2026-11-29: APPEND new entries only. Never edit
or delete an existing entry — the additive check below is what proves it.  It exists so the addition is PROVABLY additive
rather than asserted to be.

Guarantees, in order:

  1. refuses if any proposed key already exists — re-running after a
     successful apply is a no-op, never a silent overwrite;
  2. adds ONLY new top-level keys;
  3. proves additivity by comparing the canonical JSON of every
     pre-existing key before and after;
  4. re-validates the written file through `backtest.holdout.load_manifest`,
     so a malformed addition fails here and not at the next trial;
  5. appends one `"added": true` annotation per entry to
     `backtest/holdout_access.log`, caller `orderflow.manifest_add`.

Guarantee 5 matters more than it looks.  `holdout._has_prior_access`
treats every non-`regenerated` event carrying a `strategy_id` as a READ,
so without the `"added": true` / no-`n_rows` shape that
`holdout._is_non_read_annotation` recognises, these provenance rows
would consume the single-access flag for all four strategies before any of
them ran — `load_holdout` would refuse their first and only `final_gate`,
and the manifest addition would destroy the guarantee it exists to record.

Run with `--dry-run` to see the diff without writing.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

MANIFEST = REPO / "backtest" / "holdout_manifest.json"
PROPOSAL = REPO / "backtest" / "proposed_manifest_entries_megaloop_2026_11.json"
ACCESS_LOG = REPO / "backtest" / "holdout_access.log"

CALLER = "megaloop2026_11.manifest_add"


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dry-run", action="store_true",
                    help="report what would change; write nothing")
    args = ap.parse_args(argv[1:])

    if not PROPOSAL.exists():
        print(f"ABORT: proposal not found at {PROPOSAL}. Run "
              "the STAGE 2 proposal generator first.")
        return 1

    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    proposal = json.loads(PROPOSAL.read_text(encoding="utf-8"))
    entries = proposal["entries"]

    before = {k: json.dumps(v, sort_keys=True) for k, v in manifest.items()}

    clashes = [k for k in entries if k in manifest]
    if clashes:
        print(f"REFUSING: these keys already exist in the manifest: {clashes}")
        print("This script is additive-only. Nothing was written.")
        return 1

    for sid, entry in entries.items():
        manifest[sid] = entry
        substrate = entry.get("symbol") or ",".join(entry.get("symbols", []))
        print(f"  + {sid}  ({entry['timeframe']}, {substrate}, "
              f"dev_end {entry['dev_end'][:10]}, holdout_start "
              f"{entry['holdout_start'][:10]}, data_end {entry['data_end'][:10]})")

    after = {k: json.dumps(v, sort_keys=True) for k, v in manifest.items()}
    for k, v in before.items():
        if after.get(k) != v:
            print(f"ABORT: existing entry '{k}' would change. Nothing written.")
            return 1
    print(f"  additive check OK: {len(before)} existing entries unchanged")

    if args.dry_run:
        print("--dry-run: nothing written.")
        return 0

    MANIFEST.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    from backtest import holdout as _h

    _h._reset_manifest_cache()
    loaded = _h.load_manifest()
    missing = [k for k in entries if k not in loaded]
    if missing:
        print(f"ABORT: written manifest does not load back {missing}")
        return 1
    print(f"  load_manifest() OK: {len(loaded)} entries, all schema-valid")

    from backtest.logs import append_jsonl

    ts = datetime.now(timezone.utc).isoformat()
    for sid in entries:
        append_jsonl(ACCESS_LOG, {
            "ts": ts,
            "strategy_id": sid,
            "caller": CALLER,
            "reason": "megaloop 2026-11-29 STAGE 2 manifest entry added "
                      "(additive; no holdout data read)",
            "added": True,
            "regenerated": False,
        })
    print(f"  appended {len(entries)} 'added' events to {ACCESS_LOG.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
