#!/usr/bin/env python3
"""Prefetch the Binance USDT-M aggTrades archive for the order-flow lab.

Owner decision 2026-11-28 (docs/orderflow_setups_spec.md): the lab needs
trade-level aggressor direction, which only the aggTrades archive carries.

What this does, in order:

1. Lists the published months from S3 (never infers them from a date
   range) and HEADs each one, so the total size is MEASURED.
2. Checks free space on the destination drive and REFUSES if the download
   would need more than ``--max-free-frac`` of it (default 0.60, the
   owner's constraint).  On refusal with two symbols it reports and, with
   ``--btc-first``, proceeds with BTCUSDT alone.
3. Downloads resumably with a GLOBAL byte-rate cap (default 12 MB/s) and
   verifies every file against the published ``.CHECKSUM``.

Download time does not count against the 4-hour compute circuit breaker
(`.claude/rules/backtest.md` "Compute budget circuit breaker").

Usage
-----
    python scripts/prefetch_um_aggtrades.py --estimate-only
    python scripts/prefetch_um_aggtrades.py --dest D:/crypto-bot-data/binance_um_aggtrades
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from loguru import logger

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.binance_vision_um_aggtrades import (  # noqa: E402
    SOURCE_URLS,
    head_size,
    month_range,
    prefetch,
    published_months,
)

DEFAULT_DEST = Path("D:/crypto-bot-data/binance_um_aggtrades")
DEFAULT_SYMBOLS = ("BTCUSDT", "ETHUSDT")


def estimate(symbols, start: str, end: str) -> dict:
    """Measure the total download size by HEADing every published month."""
    wanted = set(month_range(start, end))
    out: dict[str, dict] = {}
    for sym in symbols:
        avail = [m for m in published_months(sym) if m in wanted]
        sess = requests.Session()
        with ThreadPoolExecutor(max_workers=24) as ex:
            sizes = list(ex.map(lambda m: head_size(sym, m, session=sess), avail))
        per = {m: s for m, s in zip(avail, sizes) if s}
        out[sym] = {
            "months": len(per),
            "first": min(per) if per else None,
            "last": max(per) if per else None,
            "bytes": sum(per.values()),
            "missing": [m for m, s in zip(avail, sizes) if not s],
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    ap.add_argument("--start", default="2020-01")
    ap.add_argument("--end", default="2026-12")
    ap.add_argument("--dest", default=str(DEFAULT_DEST))
    ap.add_argument("--rate-mbps", type=float, default=12.0)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--max-free-frac", type=float, default=0.60)
    ap.add_argument("--btc-first", action="store_true",
                    help="on a space refusal, fall back to BTCUSDT alone")
    ap.add_argument("--estimate-only", action="store_true")
    ap.add_argument("--no-verify", action="store_true")
    args = ap.parse_args()

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)

    est = estimate(symbols, args.start, args.end)
    total = sum(v["bytes"] for v in est.values())
    free = shutil.disk_usage(dest).free

    logger.info(f"[agg] source: {SOURCE_URLS['agg_prefix']}")
    for sym, v in est.items():
        logger.info(
            f"[agg] {sym}: {v['months']} months {v['first']}..{v['last']} "
            f"= {v['bytes'] / 1e9:.1f} GB" +
            (f"  MISSING {v['missing']}" if v["missing"] else "")
        )
    logger.info(
        f"[agg] total {total / 1e9:.1f} GB; dest {dest} free {free / 1e9:.1f} GB "
        f"({total / free:.1%} of free space, cap {args.max_free_frac:.0%})"
    )

    report = {
        "source": SOURCE_URLS,
        "dest": str(dest),
        "free_bytes": free,
        "total_bytes": total,
        "frac_of_free": total / free if free else None,
        "per_symbol": est,
    }
    (dest / "_size_estimate.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )

    if total > args.max_free_frac * free:
        logger.error(
            f"[agg] REFUSED: {total / 1e9:.1f} GB exceeds "
            f"{args.max_free_frac:.0%} of {free / 1e9:.1f} GB free on {dest}."
        )
        if not args.btc_first or "BTCUSDT" not in symbols:
            return 2
        symbols = ["BTCUSDT"]
        logger.warning("[agg] falling back to BTCUSDT only per --btc-first")

    if args.estimate_only:
        return 0

    results = prefetch(
        symbols,
        args.start,
        args.end,
        dest,
        rate_mbps=args.rate_mbps,
        workers=args.workers,
        verify=not args.no_verify,
    )

    by_status: dict[str, int] = {}
    for r in results:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    got = sum(r.n_bytes for r in results)
    logger.info(f"[agg] done: {by_status}; {got / 1e9:.1f} GB on disk")

    (dest / "_prefetch_report.json").write_text(
        json.dumps(
            {
                "by_status": by_status,
                "bytes": got,
                "files": [
                    {
                        "symbol": r.symbol, "month": r.month,
                        "status": r.status, "bytes": r.n_bytes,
                        "detail": r.detail,
                    }
                    for r in results
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    bad = [r for r in results if r.status in ("checksum_fail", "error")]
    if bad:
        for r in bad:
            logger.error(f"[agg] FAILED {r.symbol} {r.month}: {r.status} {r.detail}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
