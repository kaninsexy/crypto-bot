#!/usr/bin/env python3
"""Build 1m bars + 5m footprint from the Binance UM aggTrades archive.

STEP 2a of the order-flow lab.  One pass over the raw zips; the raw
archive is never read again after this.

Outputs, per symbol, under ``--out``:

``bars_1m/{SYM}_{YYYY-MM}.parquet``
    UTC-indexed 1-minute bars:
    ``open high low close volume buy_vol sell_vol delta n_trades
    pv p2v`` where ``buy_vol`` is BUY-AGGRESSOR base volume
    (``is_buyer_maker == False``), ``delta = buy_vol - sell_vol``,
    ``pv = sum(price*qty)`` and ``p2v = sum(price^2*qty)``.  The last two
    are kept so a session VWAP and its volume-weighted standard
    deviation are exact running sums rather than a re-derivation from
    bar closes.

``footprint_5m/{SYM}_{YYYY-MM}.parquet``
    Long-form volume-at-price: ``ts`` (5-minute bar open), ``bucket``
    (integer price bucket), ``buy_vol``, ``sell_vol``.

Bucketing.  ``bucket = floor(price / (bucket_ticks * tick_size))``.  Ten
ticks by default: $1.00 for BTCUSDT, $0.10 for ETHUSDT.  A bucket count
in TICKS rather than a fixed dollar width is what makes the profile
shape comparable across a 2020-2026 price range that moves ~25x, and it
is what lets the same spec run on CME micro futures.

Memory.  Each monthly zip decompresses to 3-5 GB of CSV, so the member
is streamed through ``pyarrow.csv.open_csv`` in record batches and
aggregated incrementally.  Nothing larger than one batch is ever
resident, which is what allows several worker processes at once.

Usage
-----
    python scripts/build_orderflow_bars.py \
        --raw D:/crypto-bot-data/binance_um_aggtrades \
        --out D:/crypto-bot-data/orderflow \
        --workers 4
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data.binance_vision_um_aggtrades import AGG_COLUMNS  # noqa: E402
from data.orderflow_costs import TICK_SIZE  # noqa: E402

BUCKET_TICKS_DEFAULT = 10
_BATCH_BYTES = 1 << 24  # 16 MiB CSV blocks


def _bucket_width(symbol: str, bucket_ticks: int) -> float:
    return TICK_SIZE[symbol] * bucket_ticks


def _open_csv_reader(member, has_header: bool):
    import pyarrow as pa
    from pyarrow import csv as pacsv

    read_opts = pacsv.ReadOptions(
        column_names=None if has_header else list(AGG_COLUMNS),
        block_size=_BATCH_BYTES,
    )
    convert_opts = pacsv.ConvertOptions(
        column_types={
            "price": pa.float64(),
            "quantity": pa.float64(),
            "transact_time": pa.int64(),
            "is_buyer_maker": pa.bool_(),
        },
        include_columns=["price", "quantity", "transact_time", "is_buyer_maker"],
    )
    return pacsv.open_csv(member, read_options=read_opts, convert_options=convert_opts)


def _sniff_header(path: Path) -> tuple[bool, str]:
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise ValueError(f"{path.name}: no CSV member")
        with z.open(names[0]) as f:
            first = f.readline(400).decode("utf-8", "replace").lower()
    return ("transact_time" in first or "agg_trade_id" in first), names[0]


def build_one(
    path_str: str, symbol: str, month: str, out_dir: str, bucket_ticks: int
) -> dict:
    """Aggregate one monthly aggTrades zip into 1m bars + 5m footprint."""
    path = Path(path_str)
    out = Path(out_dir)
    bars_path = out / "bars_1m" / f"{symbol}_{month}.parquet"
    fp_path = out / "footprint_5m" / f"{symbol}_{month}.parquet"
    bars_path.parent.mkdir(parents=True, exist_ok=True)
    fp_path.parent.mkdir(parents=True, exist_ok=True)

    if bars_path.exists() and fp_path.exists():
        return {"symbol": symbol, "month": month, "status": "cached"}

    t0 = time.monotonic()
    width = _bucket_width(symbol, bucket_ticks)
    has_header, member_name = _sniff_header(path)

    bar_parts: list[pd.DataFrame] = []
    fp_parts: list[pd.DataFrame] = []
    n_rows = 0
    unit: str | None = None

    with zipfile.ZipFile(path) as z, z.open(member_name) as member:
        reader = _open_csv_reader(member, has_header)
        for batch in reader:
            df = batch.to_pandas(zero_copy_only=False)
            if df.empty:
                continue
            n_rows += len(df)
            if unit is None:
                # µs epochs are ~1.6e15, ms ~1.6e12. Detected, not assumed.
                unit = "us" if int(df["transact_time"].iloc[0]) >= 10 ** 14 else "ms"
            div = 1_000_000 if unit == "us" else 1_000
            secs = df["transact_time"].to_numpy() // div
            price = df["price"].to_numpy()
            qty = df["quantity"].to_numpy()
            # is_buyer_maker=True -> buyer was the maker -> SELLER was the
            # aggressor. So buy-aggressor volume is the False rows.
            is_sell_aggr = df["is_buyer_maker"].to_numpy(dtype=bool)

            minute = (secs // 60).astype(np.int64)
            work = pd.DataFrame(
                {
                    "minute": minute,
                    "price": price,
                    "qty": qty,
                    "buy_vol": np.where(is_sell_aggr, 0.0, qty),
                    "sell_vol": np.where(is_sell_aggr, qty, 0.0),
                    "pv": price * qty,
                    "p2v": price * price * qty,
                }
            )
            g = work.groupby("minute", sort=False)
            part = pd.DataFrame(
                {
                    "open": g["price"].first(),
                    "high": g["price"].max(),
                    "low": g["price"].min(),
                    "close": g["price"].last(),
                    "volume": g["qty"].sum(),
                    "buy_vol": g["buy_vol"].sum(),
                    "sell_vol": g["sell_vol"].sum(),
                    "n_trades": g.size(),
                    "pv": g["pv"].sum(),
                    "p2v": g["p2v"].sum(),
                }
            )
            bar_parts.append(part)

            work["fp_ts"] = (minute // 5) * 5
            work["bucket"] = np.floor(price / width).astype(np.int64)
            fg = work.groupby(["fp_ts", "bucket"], sort=False)
            fp_parts.append(
                pd.DataFrame(
                    {"buy_vol": fg["buy_vol"].sum(), "sell_vol": fg["sell_vol"].sum()}
                )
            )

    if not bar_parts:
        return {"symbol": symbol, "month": month, "status": "empty"}

    # A minute can straddle two CSV blocks, so the per-batch frames are
    # re-reduced. open/close must respect batch ORDER, not value, so they
    # are taken as the first/last occurrence across the concatenated parts.
    allb = pd.concat(bar_parts)
    allb = allb.reset_index().rename(columns={"index": "minute"})
    gb = allb.groupby("minute", sort=True)
    bars = pd.DataFrame(
        {
            "open": gb["open"].first(),
            "high": gb["high"].max(),
            "low": gb["low"].min(),
            "close": gb["close"].last(),
            "volume": gb["volume"].sum(),
            "buy_vol": gb["buy_vol"].sum(),
            "sell_vol": gb["sell_vol"].sum(),
            "n_trades": gb["n_trades"].sum(),
            "pv": gb["pv"].sum(),
            "p2v": gb["p2v"].sum(),
        }
    )
    bars["delta"] = bars["buy_vol"] - bars["sell_vol"]
    bars.index = pd.to_datetime(bars.index * 60, unit="s", utc=True)
    bars.index.name = "ts"
    bars = bars.astype(
        {
            "open": "float64", "high": "float64", "low": "float64",
            "close": "float64", "volume": "float64", "buy_vol": "float64",
            "sell_vol": "float64", "delta": "float64", "pv": "float64",
            "p2v": "float64", "n_trades": "int64",
        }
    )
    bars.to_parquet(bars_path, compression="zstd")

    allf = pd.concat(fp_parts).reset_index()
    fp = (
        allf.groupby(["fp_ts", "bucket"], sort=True)[["buy_vol", "sell_vol"]]
        .sum()
        .reset_index()
    )
    fp["ts"] = pd.to_datetime(fp["fp_ts"] * 60, unit="s", utc=True)
    fp = fp[["ts", "bucket", "buy_vol", "sell_vol"]].astype(
        {"bucket": "int32", "buy_vol": "float32", "sell_vol": "float32"}
    )
    fp.to_parquet(fp_path, index=False, compression="zstd")

    return {
        "symbol": symbol,
        "month": month,
        "status": "ok",
        "trades": int(n_rows),
        "bars": int(len(bars)),
        "fp_rows": int(len(fp)),
        "secs": round(time.monotonic() - t0, 1),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="D:/crypto-bot-data/binance_um_aggtrades")
    ap.add_argument("--out", default="D:/crypto-bot-data/orderflow")
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT")
    ap.add_argument("--bucket-ticks", type=int, default=BUCKET_TICKS_DEFAULT)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) // 2))
    ap.add_argument("--limit", type=int, default=0, help="first N files only (smoke)")
    args = ap.parse_args()

    raw = Path(args.raw)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]

    tasks: list[tuple[str, str, str]] = []
    for sym in symbols:
        for p in sorted(raw.glob(f"{sym}-aggTrades-*.zip")):
            month = p.stem.split("-aggTrades-")[1]
            tasks.append((str(p), sym, month))
    if args.limit:
        tasks = tasks[: args.limit]

    print(f"[of] {len(tasks)} monthly files, {args.workers} workers", flush=True)
    results: list[dict] = []
    t0 = time.monotonic()
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        futs = {
            ex.submit(build_one, p, s, m, str(out), args.bucket_ticks): (s, m)
            for p, s, m in tasks
        }
        for i, fut in enumerate(as_completed(futs), 1):
            s, m = futs[fut]
            try:
                r = fut.result()
            except Exception as e:  # noqa: BLE001
                r = {"symbol": s, "month": m, "status": "error", "detail": repr(e)}
            results.append(r)
            print(
                f"[of] {i}/{len(tasks)} {r.get('symbol')} {r.get('month')} "
                f"{r.get('status')} trades={r.get('trades','-')} "
                f"bars={r.get('bars','-')} {r.get('secs','-')}s "
                f"{r.get('detail','')}",
                flush=True,
            )

    elapsed = time.monotonic() - t0
    bad = [r for r in results if r["status"] in ("error", "empty")]
    summary = {
        "elapsed_s": round(elapsed, 1),
        "bucket_ticks": args.bucket_ticks,
        "n_files": len(tasks),
        "n_ok": sum(1 for r in results if r["status"] == "ok"),
        "n_cached": sum(1 for r in results if r["status"] == "cached"),
        "total_trades": sum(r.get("trades", 0) for r in results),
        "failures": bad,
    }
    (out / "_build_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(f"[of] done in {elapsed / 60:.1f} min: {summary}", flush=True)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
