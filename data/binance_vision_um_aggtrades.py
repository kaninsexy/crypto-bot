"""Binance USDT-M (UM) perpetual **aggTrades** archive layer.

Companion to :mod:`data.binance_vision_um` (klines / fundingRate / metrics).
This module owns the *tick* substrate: the official public aggregate-trade
archive, which is the only free source that carries trade-level aggressor
direction and therefore the only one from which a true footprint
(volume-at-price) and a true delta can be built.

Source (verified 2026-11-28)
----------------------------
- Index page:  https://data.binance.vision
- Repository:  https://github.com/binance/binance-public-data  (MIT)
- Monthly zip:
  ``data/futures/um/monthly/aggTrades/{SYM}/{SYM}-aggTrades-{YYYY-MM}.zip``
- Checksum:    the same key with ``.CHECKSUM`` appended.  The body is
  ``"<sha256 hex>  <filename>\\n"``.  Verified 2026-11-28 against
  ``BTCUSDT-aggTrades-2020-01.zip``: the published digest
  ``d93f4201d012c74648d65727be0e17b2f7e38d2f6f9d8cb6817e8486b7ffe435``
  equals the SHA-256 of the downloaded bytes.

CSV schema (no header on early months; a header row appears on some
later months, so it is detected and skipped rather than assumed):

======  =========================  ====================================
index   column                     note
======  =========================  ====================================
0       ``agg_trade_id``           int
1       ``price``                  float
2       ``quantity``               float, base units
3       ``first_trade_id``         int
4       ``last_trade_id``          int
5       ``transact_time``          int epoch, ms (µs detected by size)
6       ``is_buyer_maker``         bool, ``true``/``false``
======  =========================  ====================================

**Aggressor convention.**  ``is_buyer_maker == true`` means the buyer was
resting (the maker), so the SELLER lifted/hit — the trade is
*sell-aggressor* volume.  ``false`` is *buy-aggressor* volume.  Verified
against the raw 2020-01 rows above; this is the sign convention the delta
in :mod:`data.orderflow` depends on, so it is asserted in the unit tests
rather than left as a comment.

HOLDOUT ENFORCEMENT — read this before using the module
-------------------------------------------------------
Like :mod:`data.binance_vision_um`, this is a RAW ARCHIVE LOADER.  It has
no code path that reads ``backtest.holdout`` and no code path that
bypasses ``backtest/cache.py``.  Holdout enforcement is applied by
CALLERS, via a ``holdout_manifest.json`` entry plus reads routed through
``backtest/holdout.py``.  Never call this module from a trial.

Fetch discipline (`.claude/rules/backtest.md` item 6)
-----------------------------------------------------
Independent GETs of static objects, so the serial bottleneck is
round-trip latency.  This module threads them.  It also honours a GLOBAL
byte-rate cap (owner constraint 2026-11-28: the Wi-Fi adapter drops when
the line is saturated), implemented as a shared token bucket across all
workers — so raising ``workers`` buys latency hiding, never extra
bandwidth.  Because the cap is the binding constraint here rather than
latency, the default worker count is deliberately small.

Resumability: each file lands at ``<name>.zip.part`` and is extended with
an HTTP ``Range`` request on a later run.  A ``.part`` is promoted to the
final name only after its SHA-256 matches the published ``.CHECKSUM``; a
mismatch deletes the ``.part`` and re-fetches once from zero (a truncated
or mis-ranged resume is the likely cause, and silently keeping corrupt
bytes is worse than paying for one re-download).

Public API
----------
``agg_url(symbol, month)``                       -> str
``checksum_url(symbol, month)``                  -> str
``published_months(symbol)``                     -> list[str]
``head_size(symbol, month)``                     -> int | None
``download_month(symbol, month, dest_dir, ...)`` -> DownloadResult
``prefetch(symbols, start, end, dest_dir, ...)`` -> list[DownloadResult]
``iter_agg_trades(path)``                        -> pyarrow Table batches
"""

from __future__ import annotations

import hashlib
import io
import re
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional, Sequence

import requests
from loguru import logger

# The S3 origin is used for data transfer: item 6 of .claude/rules/backtest.md
# measured 1.5 req/s via the CDN hostname against 39 req/s here.
S3_ENDPOINT = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
AGG_PREFIX = "data/futures/um/monthly/aggTrades"

# Documentation anchors, recorded so the report can cite them without a
# second lookup.
SOURCE_URLS: dict[str, str] = {
    "archive_index": "https://data.binance.vision",
    "archive_repo": "https://github.com/binance/binance-public-data",
    "agg_prefix": f"{S3_ENDPOINT}/{AGG_PREFIX}",
}

_HTTP_TIMEOUT = 120
_RETRIES = 4
_RETRY_BACKOFF = 2.0
_CHUNK = 1 << 20  # 1 MiB streaming chunk — also the token-bucket grain

AGG_COLUMNS: tuple[str, ...] = (
    "agg_trade_id",
    "price",
    "quantity",
    "first_trade_id",
    "last_trade_id",
    "transact_time",
    "is_buyer_maker",
)

# ms epochs are ~1.6e12 in the 2020s; µs epochs ~1.6e15.  Same threshold
# and rationale as data/binance_vision_um.py.
_US_THRESHOLD = 10 ** 14

_MONTH_RE = re.compile(r"-aggTrades-(\d{4}-\d{2})\.zip$")


# ── Rate limiting ────────────────────────────────────────────────────────────

class TokenBucket:
    """Shared byte-rate limiter.

    One instance is handed to every worker thread, so the cap is GLOBAL:
    N workers share ``rate_bps``, they do not each get it.  That is the
    point — the owner's constraint is on the link, not on the connection.

    ``rate_bps <= 0`` disables the cap (``consume`` returns immediately).
    """

    def __init__(self, rate_bps: float, capacity_bytes: Optional[float] = None):
        self.rate = float(rate_bps)
        self.capacity = float(capacity_bytes if capacity_bytes else max(rate_bps, 1.0))
        self._tokens = self.capacity
        self._last = time.monotonic()
        self._lock = threading.Lock()

    def consume(self, n: int) -> None:
        """Block until ``n`` bytes of allowance are available."""
        if self.rate <= 0:
            return
        while True:
            with self._lock:
                now = time.monotonic()
                self._tokens = min(
                    self.capacity, self._tokens + (now - self._last) * self.rate
                )
                self._last = now
                if self._tokens >= n:
                    self._tokens -= n
                    return
                deficit = n - self._tokens
                wait = deficit / self.rate
            time.sleep(min(wait, 1.0))


# ── URLs and listing ─────────────────────────────────────────────────────────

def _sym(symbol: str) -> str:
    return symbol.replace("/", "").replace("-", "").upper()


def agg_url(symbol: str, month: str) -> str:
    """URL of the monthly aggTrades zip for ``symbol`` and ``month`` (YYYY-MM)."""
    s = _sym(symbol)
    return f"{S3_ENDPOINT}/{AGG_PREFIX}/{s}/{s}-aggTrades-{month}.zip"


def checksum_url(symbol: str, month: str) -> str:
    """URL of the published SHA-256 checksum for that monthly zip."""
    return agg_url(symbol, month) + ".CHECKSUM"


def month_range(start: str, end: str) -> list[str]:
    """Inclusive list of ``YYYY-MM`` strings from ``start`` to ``end``."""
    sy, sm = (int(x) for x in start.split("-")[:2])
    ey, em = (int(x) for x in end.split("-")[:2])
    out: list[str] = []
    y, m = sy, sm
    while (y, m) <= (ey, em):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def published_months(symbol: str, session: Optional[requests.Session] = None) -> list[str]:
    """Every ``YYYY-MM`` for which the archive actually publishes a zip.

    Listed from S3 rather than inferred from a date range: the newest month
    is published only after it closes, and a symbol's history starts
    whenever it was listed.  Asking the archive is the only way to know
    both ends without guessing.
    """
    sess = session or requests.Session()
    s = _sym(symbol)
    prefix = f"{AGG_PREFIX}/{s}/"
    months: list[str] = []
    token: Optional[str] = None
    while True:
        params = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
        if token:
            params["continuation-token"] = token
        r = sess.get(S3_ENDPOINT, params=params, timeout=_HTTP_TIMEOUT)
        r.raise_for_status()
        import xml.etree.ElementTree as ET

        ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
        root = ET.fromstring(r.text)
        for c in root.iter(f"{ns}Contents"):
            key_el = c.find(f"{ns}Key")
            if key_el is None or key_el.text is None:
                continue
            m = _MONTH_RE.search(key_el.text)
            if m:
                months.append(m.group(1))
        trunc = root.find(f"{ns}IsTruncated")
        if trunc is None or (trunc.text or "").lower() != "true":
            break
        nxt = root.find(f"{ns}NextContinuationToken")
        token = nxt.text if nxt is not None else None
        if not token:
            break
    return sorted(set(months))


def head_size(
    symbol: str, month: str, session: Optional[requests.Session] = None
) -> Optional[int]:
    """Content-Length of the monthly zip, or ``None`` if it is not published."""
    sess = session or requests.Session()
    try:
        r = sess.head(agg_url(symbol, month), timeout=60, allow_redirects=True)
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    try:
        return int(r.headers["content-length"])
    except (KeyError, ValueError):
        return None


def fetch_checksum(
    symbol: str, month: str, session: Optional[requests.Session] = None
) -> Optional[str]:
    """Published SHA-256 hex digest for the monthly zip, or ``None``."""
    sess = session or requests.Session()
    try:
        r = sess.get(checksum_url(symbol, month), timeout=60)
    except requests.RequestException:
        return None
    if r.status_code != 200:
        return None
    parts = r.text.strip().split()
    if not parts or len(parts[0]) != 64:
        return None
    return parts[0].lower()


# ── Download ─────────────────────────────────────────────────────────────────

@dataclass
class DownloadResult:
    symbol: str
    month: str
    path: Optional[Path]
    n_bytes: int
    status: str  # "ok" | "cached" | "absent" | "checksum_fail" | "error"
    detail: str = ""


def _sha256_file(path: Path, bucket: Optional[TokenBucket] = None) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            b = f.read(1 << 22)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def download_month(
    symbol: str,
    month: str,
    dest_dir: Path,
    *,
    bucket: Optional[TokenBucket] = None,
    session: Optional[requests.Session] = None,
    verify: bool = True,
) -> DownloadResult:
    """Download one monthly aggTrades zip, resumably, and verify it.

    Returns a :class:`DownloadResult`.  Never raises for an expected
    condition (month not published, checksum mismatch, network error) —
    the caller aggregates statuses so one bad month cannot abort an
    82-month prefetch.
    """
    sess = session or requests.Session()
    s = _sym(symbol)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final = dest_dir / f"{s}-aggTrades-{month}.zip"
    part = dest_dir / f"{s}-aggTrades-{month}.zip.part"
    url = agg_url(symbol, month)

    expected = fetch_checksum(symbol, month, session=sess) if verify else None
    if verify and expected is None:
        # No checksum published => we cannot honour the owner's
        # verify-everything requirement, so we refuse rather than keep
        # unverifiable bytes.
        if head_size(symbol, month, session=sess) is None:
            return DownloadResult(s, month, None, 0, "absent", "no zip published")
        return DownloadResult(
            s, month, None, 0, "error", "zip published but no .CHECKSUM"
        )

    if final.exists():
        if not verify:
            return DownloadResult(s, month, final, final.stat().st_size, "cached")
        if _sha256_file(final) == expected:
            return DownloadResult(s, month, final, final.stat().st_size, "cached")
        logger.warning(f"[agg] {s} {month}: cached file failed checksum; refetching")
        final.unlink()

    for attempt in range(1, _RETRIES + 1):
        try:
            have = part.stat().st_size if part.exists() else 0
            headers = {"Range": f"bytes={have}-"} if have else {}
            with sess.get(
                url, headers=headers, stream=True, timeout=_HTTP_TIMEOUT
            ) as r:
                if r.status_code == 404:
                    return DownloadResult(s, month, None, 0, "absent", "404")
                if have and r.status_code == 200:
                    # Server ignored the Range header — restart cleanly.
                    have = 0
                    part.unlink(missing_ok=True)
                elif have and r.status_code != 206:
                    r.raise_for_status()
                else:
                    r.raise_for_status()
                mode = "ab" if have else "wb"
                with part.open(mode) as f:
                    for chunk in r.iter_content(chunk_size=_CHUNK):
                        if not chunk:
                            continue
                        if bucket is not None:
                            bucket.consume(len(chunk))
                        f.write(chunk)

            if verify:
                got = _sha256_file(part)
                if got != expected:
                    part.unlink(missing_ok=True)
                    if attempt == _RETRIES:
                        return DownloadResult(
                            s, month, None, 0, "checksum_fail",
                            f"expected {expected}, got {got}",
                        )
                    logger.warning(
                        f"[agg] {s} {month}: checksum mismatch, retry {attempt}"
                    )
                    continue
            part.replace(final)
            return DownloadResult(s, month, final, final.stat().st_size, "ok")

        except requests.RequestException as e:
            if attempt == _RETRIES:
                return DownloadResult(s, month, None, 0, "error", repr(e))
            time.sleep(_RETRY_BACKOFF * attempt)

    return DownloadResult(s, month, None, 0, "error", "retries exhausted")


def prefetch(
    symbols: Sequence[str],
    start: str,
    end: str,
    dest_dir: Path,
    *,
    rate_mbps: float = 12.0,
    workers: int = 4,
    verify: bool = True,
    progress_every: int = 1,
) -> list[DownloadResult]:
    """Download every published monthly aggTrades zip in ``[start, end]``.

    ``rate_mbps`` is a GLOBAL cap in MB/s shared by all workers (owner
    constraint: the Wi-Fi adapter drops on a saturated line).
    """
    bucket = TokenBucket(rate_mbps * 1e6, capacity_bytes=rate_mbps * 1e6)
    wanted = set(month_range(start, end))
    tasks: list[tuple[str, str]] = []
    for sym in symbols:
        avail = published_months(sym)
        keep = sorted(m for m in avail if m in wanted)
        logger.info(
            f"[agg] {_sym(sym)}: {len(keep)} published months in "
            f"[{start}, {end}] (archive has {len(avail)})"
        )
        tasks.extend((sym, m) for m in keep)

    results: list[DownloadResult] = []
    done = 0
    total = len(tasks)
    lock = threading.Lock()

    def _run(task: tuple[str, str]) -> DownloadResult:
        nonlocal done
        sess = requests.Session()
        res = download_month(
            task[0], task[1], dest_dir, bucket=bucket, session=sess, verify=verify
        )
        with lock:
            done += 1
            if progress_every and done % progress_every == 0:
                logger.info(
                    f"[agg] {done}/{total} {res.symbol} {res.month} "
                    f"{res.status} {res.n_bytes / 1e6:.0f}MB {res.detail}"
                )
        return res

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(_run, tasks))
    return results


# ── Reading ──────────────────────────────────────────────────────────────────

def read_agg_table(path: Path):
    """Read one monthly aggTrades zip into a pyarrow Table.

    Uses ``pyarrow.csv`` rather than pandas: these files decompress to
    3–5 GB of CSV each and the whole job is 164 of them, so parse
    throughput is the dominant cost of the entire build.

    Handles both shapes the archive ships — headerless (every month
    checked up to 2024) and header-bearing (some later months) — by
    sniffing the first line instead of assuming.
    """
    import pyarrow as pa
    from pyarrow import csv as pacsv

    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith(".csv")]
        if not names:
            raise ValueError(f"{path.name}: no CSV member")
        with z.open(names[0]) as f:
            raw = f.read()

    head = raw[:200].split(b"\n", 1)[0].decode("utf-8", "replace").lower()
    has_header = "agg_trade_id" in head or "transact_time" in head

    read_opts = pacsv.ReadOptions(
        column_names=None if has_header else list(AGG_COLUMNS),
        skip_rows=0,
        block_size=1 << 24,
    )
    convert_opts = pacsv.ConvertOptions(
        column_types={
            "agg_trade_id": pa.int64(),
            "price": pa.float64(),
            "quantity": pa.float64(),
            "first_trade_id": pa.int64(),
            "last_trade_id": pa.int64(),
            "transact_time": pa.int64(),
            "is_buyer_maker": pa.bool_(),
        },
        include_columns=["price", "quantity", "transact_time", "is_buyer_maker"],
    )
    table = pacsv.read_csv(
        io.BytesIO(raw), read_options=read_opts, convert_options=convert_opts
    )
    return table


def detect_time_unit(sample_ts: int) -> str:
    """``"us"`` if the epoch magnitude says microseconds, else ``"ms"``."""
    return "us" if abs(int(sample_ts)) >= _US_THRESHOLD else "ms"


def iter_agg_trades(paths: Sequence[Path]) -> Iterator[tuple[Path, object]]:
    """Yield ``(path, pyarrow.Table)`` for each zip in ``paths``."""
    for p in paths:
        yield p, read_agg_table(Path(p))
