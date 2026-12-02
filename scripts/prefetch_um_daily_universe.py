#!/usr/bin/env python3
"""Prefetch DAILY klines (+ funding) for the WHOLE Binance UM perp universe.

STAGE 2 data build for the 2026-11-29 megaloop.

Why this exists rather than `prefetch_binance_um.py --all`
----------------------------------------------------------
Two reasons, both about survivorship.

1. `--all` selects every **non-delisted** symbol. That is precisely the
   survivorship-biased universe: a strategy backtested only on coins that
   still exist in 2026 never meets the ones that went to zero. D1's monthly
   re-selection and D4's new-listing short both need the delisted ones.
2. The `delisted` flag in the cached universe table is unreliable anyway —
   read 2026-11-29 it marked all 832 USDT perps delisted, an artefact of
   the delisting-slack rule comparing against the cache's own stale notion
   of the latest month. A build that trusted it would have fetched nothing.

So this script enumerates the universe table and fetches **every** symbol
in it, delisted or not, and the `delisted` column is treated as metadata
rather than as a filter.

What it verifies
----------------
Coverage is reported per symbol (first/last bar, bar count) and written to
`backtest/cache/binance_um/_daily_universe_coverage.json`, so the
survivorship claim in each literature file can point at measured
coverage instead of an assertion.

Usage
-----
    python scripts/prefetch_um_daily_universe.py --refresh-universe
    python scripts/prefetch_um_daily_universe.py --funding
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from data.binance_vision_um import (  # noqa: E402
    DEFAULT_CACHE_DIR,
    fetch_funding,
    fetch_klines,
    universe_table,
)

START = "2020-01"
UNTIL = "2026-12-01"
INTERVAL = "1d"


def _one(sym: str, do_funding: bool) -> dict:
    out = {"symbol": sym}
    kdir = DEFAULT_CACHE_DIR / "klines"
    kdir.mkdir(parents=True, exist_ok=True)
    kpath = kdir / f"{sym}_{INTERVAL}.parquet"
    try:
        df = fetch_klines(sym, INTERVAL, START, UNTIL[:7], until=UNTIL)
        if df is None or len(df) == 0:
            out["klines"] = 0
            return out
        df.to_parquet(kpath)
        out["klines"] = int(len(df))
        out["first"] = str(df.index.min())[:10]
        out["last"] = str(df.index.max())[:10]
    except Exception as exc:  # noqa: BLE001
        out["klines"] = -1
        out["error"] = repr(exc)[:160]
        return out

    if do_funding:
        fdir = DEFAULT_CACHE_DIR / "funding"
        fdir.mkdir(parents=True, exist_ok=True)
        try:
            fd = fetch_funding(sym, START, UNTIL[:7], until=UNTIL)
            if fd is not None and len(fd):
                fd.to_parquet(fdir / f"{sym}.parquet")
                out["funding"] = int(len(fd))
        except Exception as exc:  # noqa: BLE001
            out["funding_error"] = repr(exc)[:120]
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh-universe", action="store_true")
    ap.add_argument("--funding", action="store_true")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    logger.remove()
    logger.add(sys.stderr, level="ERROR")

    t = universe_table(force=args.refresh_universe, perp_only=True, quote="USDT")
    syms = sorted(t["symbol"].tolist())
    if args.limit:
        syms = syms[: args.limit]
    print(f"universe: {len(syms)} USDT perps (delisted INCLUDED by design)")

    done = 0
    results = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        for r in ex.map(lambda s: _one(s, args.funding), syms):
            results.append(r)
            done += 1
            if done % 50 == 0:
                print(f"  {done}/{len(syms)}", flush=True)

    ok = [r for r in results if r.get("klines", 0) > 0]
    bad = [r for r in results if r.get("klines", 0) < 0]
    empty = [r for r in results if r.get("klines", 0) == 0]
    lasts = pd.Series([r["last"] for r in ok])
    print(f"\nfetched: {len(ok)} ok, {len(empty)} empty, {len(bad)} error")
    if ok:
        print(f"bar counts: min {min(r['klines'] for r in ok)} "
              f"median {int(pd.Series([r['klines'] for r in ok]).median())} "
              f"max {max(r['klines'] for r in ok)}")
        print(f"last-bar months: {lasts.str[:7].value_counts().head(6).to_dict()}")
    for r in bad[:8]:
        print(f"  ERROR {r['symbol']}: {r.get('error')}")

    cov = {
        "built_on": "2026-11-29",
        "interval": INTERVAL,
        "start": START,
        "until": UNTIL,
        "n_universe": len(syms),
        "n_with_data": len(ok),
        "n_empty": len(empty),
        "n_error": len(bad),
        "survivorship_note": (
            "Every symbol in the archive's USDT-perp universe is fetched, "
            "DELISTED ONES INCLUDED. The universe comes from the archive's "
            "own S3 listing, not from a live-symbols endpoint, so a coin "
            "that went to zero and was removed still has its files and "
            "still appears here. The `delisted` column is metadata only and "
            "is NOT used as a filter: read 2026-11-29 it marked all 832 "
            "symbols delisted, an artefact of the delisting-slack rule, so "
            "a build that trusted it would have fetched nothing."
        ),
        "symbols": results,
    }
    out = DEFAULT_CACHE_DIR / "_daily_universe_coverage.json"
    out.write_text(json.dumps(cov, indent=2), encoding="utf-8")
    print(f"\nwritten -> {out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
