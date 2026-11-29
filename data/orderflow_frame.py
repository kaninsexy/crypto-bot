"""Build the 15-minute order-flow SIGNAL FRAME for the order-flow lab.

Consumes the artifacts of ``scripts/build_orderflow_bars.py`` (1-minute
bars + 5-minute footprint) and produces one rectangular, fully-causal
frame per symbol — the substrate the engine iterates.

The frame is what ``backtest/holdout.py`` serves through ``load_dev`` /
``load_holdout``; the dev/holdout windowing is applied THERE, by the
manifest, not here.  This module returns the full cached range, exactly
as ``backtest.cache.load_binance_vision_signal_frame`` does for the
Phase 4.E spot substrate.

HOLDOUT ENFORCEMENT
-------------------
This module reads only the derived parquet archive.  It contains no
holdout logic and must never be called from a trial directly — a trial
reaches it through ``backtest/holdout.py``, which owns the window and the
single-access audit.

Why the profiles are built per MONTH
------------------------------------
The 5-minute footprint is ~42 M rows per symbol over the full window.  A
UTC day never spans two monthly files, so grouping day profiles inside
each month is EXACT while keeping peak memory at one month.  Session
profiles have the same property.  This is the only reason the loop exists;
it is not an approximation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger

from data import orderflow as of
from data.orderflow_costs import TICK_SIZE

# Derived-archive root.  The raw zips and these parquets live off the repo
# drive (owner constraint: keep bulk data on the drive with the most free
# space); the path is overridable for tests.
ORDERFLOW_ROOT: Path = Path("D:/crypto-bot-data/orderflow")

SIGNAL_TIMEFRAME: str = "15min"
BUCKET_TICKS: int = 10

# Feature parameters — these are the spec's locked tool parameters
# (docs/orderflow_setups_spec.md section 3), not per-setup knobs.
SWING_WINDOW: int = 5
FVG_MIN_GAP_TICKS: float = 5.0
OB_LOOKBACK: int = 20
ATR_PERIOD: int = 14
ACCEPTANCE_WINDOW: int = 8
PROFILE_SMOOTH_BUCKETS: int = 5
HVN_MULT: float = 1.5
LVN_MULT: float = 0.5

_OF_PREFIX = "OF"

# The manifest and `backtest.dsr._TIMEFRAME_HOURS` spell intervals the
# project's way ("15m", "1h", "1d"); pandas needs its own offset aliases
# and rejects a bare "m" outright ("'m' is no longer supported for
# offsets"). Translating here, at the one boundary where a manifest
# timeframe meets pandas, keeps both spellings valid for callers and
# keeps the cache keyed on a single normalised form — so the frame a
# trial loads through the manifest ("15m") is byte-identical to the one
# a direct call builds ("15min") rather than a second, differently-named
# copy.
_PANDAS_RULE: dict[str, str] = {
    "1m": "1min", "3m": "3min", "5m": "5min", "15m": "15min",
    "30m": "30min", "1h": "1h", "2h": "2h", "4h": "4h", "6h": "6h",
    "8h": "8h", "12h": "12h", "1d": "1D", "1w": "1W",
}


def pandas_rule(timeframe: str) -> str:
    """Normalise a manifest timeframe to a pandas offset alias."""
    tf = str(timeframe)
    if tf in _PANDAS_RULE:
        return _PANDAS_RULE[tf]
    if tf in _PANDAS_RULE.values():
        return tf
    raise KeyError(
        f"unknown timeframe {timeframe!r}; known manifest forms "
        f"{sorted(_PANDAS_RULE)} or pandas aliases "
        f"{sorted(set(_PANDAS_RULE.values()))}"
    )


def is_orderflow_symbol(symbol: str) -> bool:
    """True for the lab's manifest symbol keys (``OFBTCUSDT``, ...).

    The prefix is an EXPLICIT routing tag, not an inference from the
    symbol's shape.  ``backtest/holdout.py`` already learned, in Phase
    4.F, that shape alone cannot separate two substrates that share the
    concatenated-ticker form — the spot 1m cache and the UM perp archive
    both answer to ``BTCUSDT``.  A distinct key is what keeps a lab trial
    from silently loading spot bars.
    """
    s = symbol.replace("/", "").upper()
    return s.startswith(_OF_PREFIX) and s[len(_OF_PREFIX):] in TICK_SIZE


def base_symbol(symbol: str) -> str:
    """``OFBTCUSDT`` -> ``BTCUSDT``."""
    s = symbol.replace("/", "").upper()
    if not is_orderflow_symbol(s):
        raise KeyError(f"{symbol!r} is not an order-flow lab symbol")
    return s[len(_OF_PREFIX):]


# ── Loading the derived archive ─────────────────────────────────────────────

def _bars_1m(sym: str, root: Path) -> pd.DataFrame:
    files = sorted((root / "bars_1m").glob(f"{sym}_*.parquet"))
    if not files:
        raise FileNotFoundError(
            f"No 1m bars for {sym} under {root / 'bars_1m'}. Build them with "
            "`python scripts/build_orderflow_bars.py` first."
        )
    parts = [pd.read_parquet(f) for f in files]
    df = pd.concat(parts).sort_index()
    return df[~df.index.duplicated(keep="first")]


def _footprint_months(sym: str, root: Path) -> list[Path]:
    return sorted((root / "footprint_5m").glob(f"{sym}_*.parquet"))


def _profiles_all_months(sym: str, root: Path, group: str) -> pd.DataFrame:
    """Day (or session) profiles across the whole archive, month by month."""
    rows = []
    for f in _footprint_months(sym, root):
        fp = pd.read_parquet(f)
        if fp.empty:
            continue
        part = of.session_profiles(
            fp,
            group=group,
            smooth_buckets=PROFILE_SMOOTH_BUCKETS,
            hvn_mult=HVN_MULT,
            lvn_mult=LVN_MULT,
        )
        if len(part):
            rows.append(part)
    if not rows:
        return pd.DataFrame()
    out = pd.concat(rows)
    return out[~out.index.duplicated(keep="first")].sort_index()


# ── Frame assembly ──────────────────────────────────────────────────────────

def build_signal_frame(
    symbol: str,
    *,
    root: Path = ORDERFLOW_ROOT,
    timeframe: str = SIGNAL_TIMEFRAME,
) -> pd.DataFrame:
    """Assemble the causal 15-minute signal frame for one lab symbol."""
    sym = base_symbol(symbol)
    tick = TICK_SIZE[sym]
    width = tick * BUCKET_TICKS
    rule = pandas_rule(timeframe)

    b1 = _bars_1m(sym, root)
    bars = of.resample_bars(b1, rule)
    logger.info(
        f"[offrame] {sym}: {len(b1)} 1m bars -> {len(bars)} {timeframe} bars "
        f"({bars.index[0]} .. {bars.index[-1]})"
    )

    day_prof = _profiles_all_months(sym, root, "day")
    logger.info(f"[offrame] {sym}: {len(day_prof)} daily profiles")

    out = bars.copy()
    out = out.join(of.vwap_bands(bars, group="session", n_sigma=(1.0, 2.0)))
    out = out.join(of.swing_levels(bars, window=SWING_WINDOW))
    out = out.join(
        of.fair_value_gaps(bars, min_gap_ticks=FVG_MIN_GAP_TICKS, tick=tick)
    )
    out = out.join(
        of.order_blocks(
            bars, of.swing_levels(bars, window=SWING_WINDOW), lookback=OB_LOOKBACK
        )
    )
    out = out.join(of.prior_session_levels(bars, group="session"))
    out = out.join(of.prior_session_levels(bars, group="day"))

    prior = of.attach_prior_profile(
        bars, day_prof, group="day", bucket_width=width, tick=tick
    )
    out = out.join(prior)
    out = out.join(of.acceptance_outside_value(bars, prior, window=ACCEPTANCE_WINDOW))
    out = out.join(of.sweeps(bars, out[["prior_sess_high", "prior_sess_low"]]))
    out["atr"] = of.atr(bars, ATR_PERIOD)
    out["trend_f"] = of.trend_filter_200d(bars)
    out["tick_size"] = tick
    # Session id as a plain integer column: S5a/S5b close at the session
    # boundary, and a strategy that only sees the bar slice needs to be
    # able to notice the boundary without re-deriving it (re-deriving it
    # inside a strategy is how the session definition drifts away from
    # the one the profiles were built on).
    out["session_id_num"] = of.session_id(bars.index).to_numpy()

    # Bool columns must survive the parquet round trip as bools, not objects.
    for c in ("sweep_up", "sweep_dn", "sweep_up_raw", "sweep_dn_raw"):
        out[c] = out[c].fillna(False).astype(bool)
    return out


def cache_path(symbol: str, *, root: Path = ORDERFLOW_ROOT,
               timeframe: str = SIGNAL_TIMEFRAME) -> Path:
    """Cache path, keyed on the NORMALISED pandas rule.

    Keying on the normalised form is what makes a manifest-driven load
    ("15m") and a direct call ("15min") share one cache file instead of
    silently building two differently-named copies of the same frame.
    """
    return (
        root / "_features"
        / f"{base_symbol(symbol)}_{pandas_rule(timeframe)}_of.parquet"
    )


def load_orderflow_signal_frame(
    symbol: str,
    timeframe: str = SIGNAL_TIMEFRAME,
    *,
    root: Path = ORDERFLOW_ROOT,
    rebuild: bool = False,
) -> pd.DataFrame:
    """Return the cached signal frame, building it on first use.

    The cache is invalidated when any derived month file is newer than the
    cached frame, mirroring ``backtest.cache.load_binance_vision_signal_
    frame``'s staleness rule — a frame built from half an archive must not
    outlive the other half's arrival.
    """
    sym = base_symbol(symbol)
    path = cache_path(symbol, root=root, timeframe=timeframe)
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists() and not rebuild:
        newest = 0.0
        for d in ("bars_1m", "footprint_5m"):
            for f in (root / d).glob(f"{sym}_*.parquet"):
                newest = max(newest, f.stat().st_mtime)
        if path.stat().st_mtime >= newest:
            try:
                return pd.read_parquet(path)
            except Exception as e:  # pragma: no cover - corrupted cache
                logger.warning(f"[offrame] bad cache {path.name}: {e}; rebuilding")

    frame = build_signal_frame(symbol, root=root, timeframe=timeframe)
    try:
        frame.to_parquet(path, compression="zstd")
        logger.info(f"[offrame] cached {len(frame)} bars -> {path.name}")
    except Exception as e:  # pragma: no cover
        logger.warning(f"[offrame] failed to cache {path.name}: {e}")
    return frame
