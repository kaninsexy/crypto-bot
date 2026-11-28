"""Order-flow tool library for the order-flow lab (STEP 2).

Pure, causal feature construction over the 1-minute bars and 5-minute
footprint written by ``scripts/build_orderflow_bars.py``.

THE CAUSALITY CONTRACT
======================
Every column this module produces at bar ``t`` is a function of bars
``<= t`` only.  Three consequences, each of which is a classic
look-ahead trap and each of which is pinned by a test in
``data/tests/test_orderflow_causality.py``:

1. **A pivot is not known when it happens.**  A fractal swing high at
   bar ``i`` with right-window ``w`` cannot be recognised until bar
   ``i + w``.  ``swing_levels`` therefore reports, at bar ``t``, the
   most recent pivot whose CONFIRMATION index is ``<= t`` — never the
   most recent pivot whose own index is ``<= t``.

2. **Reference levels come from COMPLETED sessions.**  A prior-day POC
   / value area / high / low is attached to every bar of the following
   session, never to bars of the session it was measured on.  The
   developing-session statistics (VWAP, its volume-weighted sigma,
   cumulative delta) are separate columns and use bars from the session
   open to ``t`` inclusive.

3. **Nothing is centred or back-filled.**  No ``rolling(center=True)``,
   no ``bfill``, no ``shift(-n)``.

The general proof is prefix-invariance: for any bar ``k``, features
computed on ``bars[:k+1]`` must equal, at bar ``k``, the features
computed on the whole series.  ``assert_prefix_invariant`` implements
that check and the test module runs it against a deliberately-broken
feature to prove the check can fail.

MARKET NEUTRALITY
=================
Every threshold is in TICKS, in per-cent of a range, or in ATR units.
No dollar literal appears in a rule, so the same spec runs unchanged on
CME micro futures (owner requirement, 2026-11-28).

SESSIONS
========
Fixed UTC boundaries, deliberately NOT shifted with DST.  A boundary
that moves twice a year is a free parameter, and the lab has no budget
for free parameters.  The three sessions partition the UTC day exactly:

    ASIA     00:00 - 08:00 UTC
    LONDON   08:00 - 14:00 UTC
    NEWYORK  14:00 - 24:00 UTC
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

import numpy as np
import pandas as pd

# ── Session definition ───────────────────────────────────────────────────────

SESSION_BOUNDS: dict[str, tuple[int, int]] = {
    "ASIA": (0, 8),
    "LONDON": (8, 14),
    "NEWYORK": (14, 24),
}
SESSION_NAMES: tuple[str, ...] = ("ASIA", "LONDON", "NEWYORK")

VALUE_AREA_FRACTION: float = 0.70


def session_of(index: pd.DatetimeIndex) -> pd.Series:
    """Session label for each timestamp (fixed UTC bounds)."""
    h = index.hour
    out = np.full(len(index), "NEWYORK", dtype=object)
    for name, (lo, hi) in SESSION_BOUNDS.items():
        out[(h >= lo) & (h < hi)] = name
    return pd.Series(out, index=index, name="session")


def session_id(index: pd.DatetimeIndex) -> pd.Series:
    """A monotone id that changes at every session boundary.

    Used to group bars into sessions without relying on string equality
    across day boundaries (two different Monday/Tuesday ASIA sessions
    must not collapse into one group).
    """
    day = index.normalize().astype("int64")
    h = index.hour
    slot = np.zeros(len(index), dtype=np.int64)
    for i, name in enumerate(SESSION_NAMES):
        lo, hi = SESSION_BOUNDS[name]
        slot[(h >= lo) & (h < hi)] = i
    return pd.Series(day * 10 + slot, index=index, name="session_id")


def day_id(index: pd.DatetimeIndex) -> pd.Series:
    """UTC-day id."""
    return pd.Series(index.normalize().astype("int64"), index=index, name="day_id")


# ── Volume profile ───────────────────────────────────────────────────────────

@dataclass(frozen=True)
class ProfileStats:
    """Summary of one volume-at-price histogram.

    ``poc`` / ``vah`` / ``val`` are BUCKET indices (integers), not
    prices; the caller multiplies by the bucket width.  Keeping them in
    bucket space is what makes every downstream distance expressible in
    ticks.
    """
    poc: int
    vah: int
    val: int
    total_volume: float
    hvn: tuple[int, ...]
    lvn: tuple[int, ...]
    n_buckets: int


def value_area(
    buckets: np.ndarray, volumes: np.ndarray, fraction: float = VALUE_AREA_FRACTION
) -> tuple[int, int, int]:
    """Return ``(poc, val, vah)`` bucket indices for a profile.

    Standard expanding construction: start at the point of control, then
    repeatedly annex whichever immediate neighbour (above or below)
    carries more volume, until ``fraction`` of total volume is enclosed.
    Ties break upward, deterministically.

    ``buckets`` must be sorted ascending and contiguous-indexable;
    ``volumes`` is the matching volume per bucket.
    """
    if buckets.size == 0:
        raise ValueError("empty profile")
    order = np.argsort(buckets)
    b = buckets[order]
    v = volumes[order].astype(float)
    total = float(v.sum())
    if total <= 0:
        raise ValueError("profile has no volume")

    poc_i = int(np.argmax(v))
    lo = hi = poc_i
    covered = v[poc_i]
    target = fraction * total
    while covered < target and (lo > 0 or hi < len(v) - 1):
        up = v[hi + 1] if hi < len(v) - 1 else -np.inf
        dn = v[lo - 1] if lo > 0 else -np.inf
        if up >= dn:
            hi += 1
            covered += v[hi]
        else:
            lo -= 1
            covered += v[lo]
    return int(b[poc_i]), int(b[lo]), int(b[hi])


def volume_nodes(
    buckets: np.ndarray,
    volumes: np.ndarray,
    *,
    smooth_buckets: int = 5,
    hvn_mult: float = 1.5,
    lvn_mult: float = 0.5,
) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """Return ``(hvn, lvn)`` bucket indices.

    The profile is first re-expressed on a DENSE bucket grid (gaps get
    zero volume, so a price the market skipped reads as a genuine
    low-volume node rather than vanishing), smoothed with a centred
    moving average over ``smooth_buckets``, and then:

      * an HVN is a local maximum of the smoothed profile whose value is
        ``>= hvn_mult`` times the mean smoothed volume;
      * an LVN is a local minimum whose value is ``<= lvn_mult`` times
        the mean.

    The centred smoothing here is NOT a look-ahead: the axis being
    smoothed is PRICE, not time, and the whole profile belongs to a
    session that has already closed before any bar consumes it.
    """
    if buckets.size == 0:
        return (), ()
    lo, hi = int(buckets.min()), int(buckets.max())
    dense = np.zeros(hi - lo + 1, dtype=float)
    dense[buckets.astype(int) - lo] = volumes
    if smooth_buckets > 1:
        k = np.ones(smooth_buckets) / smooth_buckets
        sm = np.convolve(dense, k, mode="same")
    else:
        sm = dense
    mean = float(sm.mean()) if sm.size else 0.0
    if mean <= 0:
        return (), ()

    hvn: list[int] = []
    lvn: list[int] = []
    for i in range(1, len(sm) - 1):
        if sm[i] >= sm[i - 1] and sm[i] >= sm[i + 1] and sm[i] >= hvn_mult * mean:
            hvn.append(i + lo)
        if sm[i] <= sm[i - 1] and sm[i] <= sm[i + 1] and sm[i] <= lvn_mult * mean:
            lvn.append(i + lo)
    return tuple(hvn), tuple(lvn)


def profile_stats(
    buckets: np.ndarray,
    volumes: np.ndarray,
    *,
    fraction: float = VALUE_AREA_FRACTION,
    smooth_buckets: int = 5,
    hvn_mult: float = 1.5,
    lvn_mult: float = 0.5,
) -> ProfileStats:
    """Full :class:`ProfileStats` for one volume-at-price histogram."""
    poc, val, vah = value_area(buckets, volumes, fraction)
    hvn, lvn = volume_nodes(
        buckets, volumes,
        smooth_buckets=smooth_buckets, hvn_mult=hvn_mult, lvn_mult=lvn_mult,
    )
    return ProfileStats(
        poc=poc, vah=vah, val=val,
        total_volume=float(volumes.sum()),
        hvn=hvn, lvn=lvn, n_buckets=int(buckets.size),
    )


def session_profiles(
    footprint: pd.DataFrame,
    *,
    group: str = "day",
    fraction: float = VALUE_AREA_FRACTION,
    smooth_buckets: int = 5,
    hvn_mult: float = 1.5,
    lvn_mult: float = 0.5,
) -> pd.DataFrame:
    """Per-session volume profiles from the long-form 5m footprint.

    ``group`` is ``"day"`` (UTC day) or ``"session"`` (the three UTC
    sessions).  Returns one row per group, indexed by the group's id,
    with ``poc vah val total_volume hvn lvn n_buckets start end``.
    """
    fp = footprint
    idx = pd.DatetimeIndex(fp["ts"])
    gid = day_id(idx) if group == "day" else session_id(idx)
    work = pd.DataFrame(
        {
            "gid": gid.to_numpy(),
            "bucket": fp["bucket"].to_numpy(),
            "vol": fp["buy_vol"].to_numpy(dtype=float)
            + fp["sell_vol"].to_numpy(dtype=float),
            "ts": idx,
        }
    )
    agg = work.groupby(["gid", "bucket"], sort=True)["vol"].sum().reset_index()
    spans = work.groupby("gid")["ts"].agg(["min", "max"])

    rows = []
    for gid_val, part in agg.groupby("gid", sort=True):
        try:
            st = profile_stats(
                part["bucket"].to_numpy(), part["vol"].to_numpy(),
                fraction=fraction, smooth_buckets=smooth_buckets,
                hvn_mult=hvn_mult, lvn_mult=lvn_mult,
            )
        except ValueError:
            continue
        rows.append(
            {
                "gid": gid_val,
                "poc": st.poc, "vah": st.vah, "val": st.val,
                "total_volume": st.total_volume,
                "hvn": st.hvn, "lvn": st.lvn, "n_buckets": st.n_buckets,
                "start": spans.loc[gid_val, "min"],
                "end": spans.loc[gid_val, "max"],
            }
        )
    out = pd.DataFrame(rows)
    return out.set_index("gid") if len(out) else out


# ── Bar-level causal features ────────────────────────────────────────────────

def resample_bars(bars_1m: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Resample 1m bars to ``rule`` ("5min", "15min", "1h", ...).

    ``pv`` / ``p2v`` / ``volume`` / ``buy_vol`` / ``sell_vol`` are
    additive, so VWAP and its volume-weighted sigma stay exact at any
    aggregation. Left-closed, left-labelled: a bar stamped ``t`` covers
    ``[t, t+rule)``, which is the convention every causal shift below
    assumes.
    """
    agg = {
        "open": "first", "high": "max", "low": "min", "close": "last",
        "volume": "sum", "buy_vol": "sum", "sell_vol": "sum",
        "n_trades": "sum", "pv": "sum", "p2v": "sum",
    }
    use = {k: v for k, v in agg.items() if k in bars_1m.columns}
    out = bars_1m.resample(rule, label="left", closed="left").agg(use)
    out = out.dropna(subset=["close"])
    out["delta"] = out["buy_vol"] - out["sell_vol"]
    return out


def vwap_bands(
    bars: pd.DataFrame, *, group: str = "session", n_sigma: Sequence[float] = (1.0, 2.0)
) -> pd.DataFrame:
    """Developing session (or day) VWAP and volume-weighted sigma bands.

    At bar ``t`` these use bars from the group's first bar through ``t``
    INCLUSIVE — the developing value, which is what a trader sees on the
    bar's close.  A rule that acts on it must still act on the NEXT
    bar; that shift belongs to the strategy, not here.

    sigma is the volume-weighted standard deviation of price:
    ``sqrt(E[p^2] - E[p]^2)`` with ``E`` taken under the volume measure,
    which is why ``p2v`` is carried through from the tick pass.
    """
    gid = (session_id if group == "session" else day_id)(bars.index)
    g = bars.groupby(gid.to_numpy(), sort=False)
    cum_pv = g["pv"].cumsum()
    cum_v = g["volume"].cumsum()
    cum_p2v = g["p2v"].cumsum()

    out = pd.DataFrame(index=bars.index)
    with np.errstate(divide="ignore", invalid="ignore"):
        vwap = cum_pv / cum_v
        var = (cum_p2v / cum_v) - vwap ** 2
    out["vwap"] = vwap
    out["vwap_sigma"] = np.sqrt(np.clip(var, 0.0, None))
    for s in n_sigma:
        tag = f"{s:g}".replace(".", "p")
        out[f"vwap_up{tag}"] = out["vwap"] + s * out["vwap_sigma"]
        out[f"vwap_dn{tag}"] = out["vwap"] - s * out["vwap_sigma"]
    out["cum_delta_session"] = g["delta"].cumsum()
    out["session_bar_n"] = g.cumcount() + 1
    return out


def swing_levels(bars: pd.DataFrame, window: int = 3) -> pd.DataFrame:
    """Causally-confirmed fractal swing highs and lows.

    A bar ``i`` is a swing high when its high is the strict maximum of
    ``high[i-window : i+window+1]``.  That fact is not KNOWABLE until
    bar ``i + window``, so the returned ``last_swing_high`` at bar ``t``
    is the most recent pivot with ``i + window <= t``.

    Columns: ``last_swing_high``, ``last_swing_high_idx``,
    ``last_swing_low``, ``last_swing_low_idx`` (idx as positional int,
    ``-1`` when none yet).
    """
    hi = bars["high"].to_numpy(float)
    lo = bars["low"].to_numpy(float)
    n = len(bars)
    w = int(window)

    is_sh = np.zeros(n, dtype=bool)
    is_sl = np.zeros(n, dtype=bool)
    if n > 2 * w:
        # Rolling max/min over the full 2w+1 neighbourhood.
        s_hi = pd.Series(hi)
        s_lo = pd.Series(lo)
        roll_max = s_hi.rolling(2 * w + 1).max().to_numpy()
        roll_min = s_lo.rolling(2 * w + 1).min().to_numpy()
        # roll_max at position j covers [j-2w, j]; its centre is j-w.
        centre = np.arange(w, n - w)
        is_sh[centre] = hi[centre] == roll_max[centre + w]
        is_sl[centre] = lo[centre] == roll_min[centre + w]

    out = pd.DataFrame(index=bars.index)
    for name, mask, src in (
        ("last_swing_high", is_sh, hi),
        ("last_swing_low", is_sl, lo),
    ):
        level = np.full(n, np.nan)
        pos = np.full(n, -1, dtype=np.int64)
        cur_lvl, cur_pos = np.nan, -1
        for t in range(n):
            # A pivot at i is confirmed at i+w, so at bar t we may adopt
            # the pivot sitting at t-w and no later.
            i = t - w
            if i >= 0 and mask[i]:
                cur_lvl, cur_pos = src[i], i
            level[t] = cur_lvl
            pos[t] = cur_pos
        out[name] = level
        out[name + "_idx"] = pos
    return out


def fair_value_gaps(bars: pd.DataFrame, *, min_gap_ticks: float, tick: float) -> pd.DataFrame:
    """Three-candle fair value gaps, confirmed on the third candle.

    Bullish FVG at ``i``: ``low[i] > high[i-2]``; the unfilled zone is
    ``[high[i-2], low[i]]``.  Bearish: ``high[i] < low[i-2]``, zone
    ``[high[i], low[i-2]]``.  A gap narrower than ``min_gap_ticks`` is
    not recorded — a one-tick gap is noise, not an imbalance.

    Columns carry the MOST RECENT still-unfilled gap as of bar ``t``:
    ``fvg_dir`` (+1/-1/0), ``fvg_lo``, ``fvg_hi``, ``fvg_age``.
    A gap is "filled" once a later bar's range covers its midpoint.
    """
    hi = bars["high"].to_numpy(float)
    lo = bars["low"].to_numpy(float)
    n = len(bars)
    min_gap = float(min_gap_ticks) * float(tick)

    dirs = np.zeros(n, dtype=np.int8)
    g_lo = np.full(n, np.nan)
    g_hi = np.full(n, np.nan)
    age = np.full(n, -1, dtype=np.int64)

    cur_dir, cur_lo, cur_hi, cur_born = 0, np.nan, np.nan, -1
    for i in range(n):
        if i >= 2:
            if lo[i] - hi[i - 2] >= min_gap:
                cur_dir, cur_lo, cur_hi, cur_born = 1, hi[i - 2], lo[i], i
            elif lo[i - 2] - hi[i] >= min_gap:
                cur_dir, cur_lo, cur_hi, cur_born = -1, hi[i], lo[i - 2], i
        if cur_dir != 0 and i > cur_born:
            mid = 0.5 * (cur_lo + cur_hi)
            if lo[i] <= mid <= hi[i]:
                cur_dir, cur_lo, cur_hi, cur_born = 0, np.nan, np.nan, -1
        dirs[i] = cur_dir
        g_lo[i] = cur_lo
        g_hi[i] = cur_hi
        age[i] = (i - cur_born) if cur_dir != 0 else -1

    return pd.DataFrame(
        {"fvg_dir": dirs, "fvg_lo": g_lo, "fvg_hi": g_hi, "fvg_age": age},
        index=bars.index,
    )


def order_blocks(
    bars: pd.DataFrame, swings: pd.DataFrame, *, lookback: int = 20
) -> pd.DataFrame:
    """Order blocks: the last opposite candle before a swing-breaking move.

    A BULLISH order block is recorded at bar ``t`` when ``close[t]``
    exceeds the causally-confirmed ``last_swing_high``.  The block is the
    most recent DOWN candle (``close < open``) in ``(t-lookback, t]``;
    its zone is that candle's ``[low, high]``.  Bearish is the mirror.

    Columns carry the most recent block as of bar ``t``: ``ob_dir``
    (+1/-1/0), ``ob_lo``, ``ob_hi``, ``ob_age``.  A block is retired once
    price closes beyond its far side (the level failed).
    """
    o = bars["open"].to_numpy(float)
    c = bars["close"].to_numpy(float)
    hi = bars["high"].to_numpy(float)
    lo = bars["low"].to_numpy(float)
    sh = swings["last_swing_high"].to_numpy(float)
    sl = swings["last_swing_low"].to_numpy(float)
    n = len(bars)

    dirs = np.zeros(n, dtype=np.int8)
    b_lo = np.full(n, np.nan)
    b_hi = np.full(n, np.nan)
    age = np.full(n, -1, dtype=np.int64)

    cur_dir, cur_lo, cur_hi, cur_born = 0, np.nan, np.nan, -1
    for t in range(n):
        broke_up = np.isfinite(sh[t]) and c[t] > sh[t]
        broke_dn = np.isfinite(sl[t]) and c[t] < sl[t]
        if broke_up or broke_dn:
            want_down = broke_up
            start = max(0, t - lookback + 1)
            for j in range(t, start - 1, -1):
                if want_down and c[j] < o[j]:
                    cur_dir, cur_lo, cur_hi, cur_born = 1, lo[j], hi[j], t
                    break
                if (not want_down) and c[j] > o[j]:
                    cur_dir, cur_lo, cur_hi, cur_born = -1, lo[j], hi[j], t
                    break
        if cur_dir != 0 and t > cur_born:
            if cur_dir == 1 and c[t] < cur_lo:
                cur_dir, cur_lo, cur_hi, cur_born = 0, np.nan, np.nan, -1
            elif cur_dir == -1 and c[t] > cur_hi:
                cur_dir, cur_lo, cur_hi, cur_born = 0, np.nan, np.nan, -1
        dirs[t] = cur_dir
        b_lo[t] = cur_lo
        b_hi[t] = cur_hi
        age[t] = (t - cur_born) if cur_dir != 0 else -1

    return pd.DataFrame(
        {"ob_dir": dirs, "ob_lo": b_lo, "ob_hi": b_hi, "ob_age": age},
        index=bars.index,
    )


def prior_session_levels(bars: pd.DataFrame, *, group: str = "session") -> pd.DataFrame:
    """High / low / close / volume of the PREVIOUS completed group.

    Attached to every bar of the current group.  The shift is on the
    GROUP axis, so no bar ever sees a statistic from a session that had
    not closed before its own session opened.
    """
    gid = (session_id if group == "session" else day_id)(bars.index)
    g = bars.groupby(gid.to_numpy(), sort=True)
    stats = pd.DataFrame(
        {
            "high": g["high"].max(),
            "low": g["low"].min(),
            "close": g["close"].last(),
            "volume": g["volume"].sum(),
        }
    )
    prev = stats.shift(1)
    pref = "prior_day_" if group == "day" else "prior_sess_"
    prev.columns = [pref + c for c in prev.columns]
    return prev.reindex(gid.to_numpy()).set_index(bars.index)


def attach_prior_profile(
    bars: pd.DataFrame,
    profiles: pd.DataFrame,
    *,
    group: str = "day",
    bucket_width: float,
    tick: float,
) -> pd.DataFrame:
    """Attach the PREVIOUS completed group's profile to each bar.

    Produces, in PRICE units: ``prior_poc``, ``prior_vah``,
    ``prior_val``; and in TICKS: ``dist_hvn_ticks``, ``dist_lvn_ticks``
    — the signed distance from the bar's close to the nearest
    high-/low-volume node of that prior profile (positive = node above).

    The nearest-node distance is the only form in which the node LISTS
    are consumed downstream, which keeps the feature frame rectangular
    and keeps every threshold tick-denominated.
    """
    gid = (day_id if group == "day" else session_id)(bars.index)
    if profiles.empty:
        empty = pd.DataFrame(index=bars.index)
        for c in ("prior_poc", "prior_vah", "prior_val",
                  "dist_hvn_ticks", "dist_lvn_ticks"):
            empty[c] = np.nan
        return empty

    prof = profiles.sort_index()
    shifted = prof.shift(1)
    g = gid.to_numpy()
    rows = shifted.reindex(g)

    out = pd.DataFrame(index=bars.index)
    out["prior_poc"] = (rows["poc"].to_numpy(dtype=float) + 0.5) * bucket_width
    out["prior_vah"] = (rows["vah"].to_numpy(dtype=float) + 1.0) * bucket_width
    out["prior_val"] = rows["val"].to_numpy(dtype=float) * bucket_width

    close = bars["close"].to_numpy(float)
    for name, col in (("dist_hvn_ticks", "hvn"), ("dist_lvn_ticks", "lvn")):
        nodes_per_bar = rows[col].to_numpy(dtype=object)
        dist = np.full(len(bars), np.nan)
        cache_key = object()
        cache_arr: Optional[np.ndarray] = None
        for i in range(len(bars)):
            nd = nodes_per_bar[i]
            if not isinstance(nd, tuple) or len(nd) == 0:
                continue
            if nd is not cache_key:
                cache_key = nd
                cache_arr = (np.asarray(nd, dtype=float) + 0.5) * bucket_width
            assert cache_arr is not None
            d = cache_arr - close[i]
            dist[i] = d[np.argmin(np.abs(d))]
        out[name] = dist / tick
    return out


def acceptance_outside_value(
    bars: pd.DataFrame,
    prior: pd.DataFrame,
    *,
    window: int,
) -> pd.DataFrame:
    """Share of the last ``window`` bars' volume that traded outside value.

    "Acceptance" in the owner's S4 sense: after a breakout, a set share
    of the FOLLOWING bars' volume must print beyond the value-area edge
    rather than snapping back inside it.

    At bar ``t`` the window is ``(t-window, t]`` — closed, so the value
    is knowable on ``t``'s close.  The reference edges are the prior
    group's VAH/VAL, already lagged by :func:`attach_prior_profile`.
    """
    close = bars["close"].to_numpy(float)
    vol = bars["volume"].to_numpy(float)
    vah = prior["prior_vah"].to_numpy(float)
    val = prior["prior_val"].to_numpy(float)

    above = np.where(close > vah, vol, 0.0)
    below = np.where(close < val, vol, 0.0)
    s_above = pd.Series(above, index=bars.index).rolling(window, min_periods=window).sum()
    s_below = pd.Series(below, index=bars.index).rolling(window, min_periods=window).sum()
    s_tot = pd.Series(vol, index=bars.index).rolling(window, min_periods=window).sum()

    out = pd.DataFrame(index=bars.index)
    with np.errstate(divide="ignore", invalid="ignore"):
        out["accept_above_frac"] = s_above / s_tot
        out["accept_below_frac"] = s_below / s_tot
    return out


def sweeps(bars: pd.DataFrame, prior: pd.DataFrame) -> pd.DataFrame:
    """Sweep flags: the bar traded through the prior session's extreme.

    ``sweep_up``: ``high[t] > prior_sess_high`` while ``close[t]`` closes
    back below it — a wick through the level, which is the form the
    owner's S1 reclaim rule needs.  ``sweep_dn`` is the mirror.
    ``sweep_up_raw`` / ``sweep_dn_raw`` flag the penetration alone.
    """
    hi = bars["high"].to_numpy(float)
    lo = bars["low"].to_numpy(float)
    c = bars["close"].to_numpy(float)
    ph = prior["prior_sess_high"].to_numpy(float)
    pl = prior["prior_sess_low"].to_numpy(float)

    out = pd.DataFrame(index=bars.index)
    out["sweep_up_raw"] = hi > ph
    out["sweep_dn_raw"] = lo < pl
    out["sweep_up"] = (hi > ph) & (c <= ph)
    out["sweep_dn"] = (lo < pl) & (c >= pl)
    return out


def atr(bars: pd.DataFrame, window: int) -> pd.Series:
    """Wilder-style ATR over ``window`` bars, strictly trailing."""
    h = bars["high"]
    l = bars["low"]
    pc = bars["close"].shift(1)
    tr = pd.concat([(h - l), (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()


def trend_filter_200d(bars: pd.DataFrame) -> pd.Series:
    """Filter F: +1 above / -1 below the 200-DAY average of daily closes.

    Built from COMPLETED days only: the daily close series is shifted by
    one day before the average is taken, so a bar inside day ``D`` sees
    an average over days ``D-200 .. D-1``.
    """
    daily = bars["close"].resample("1D").last().dropna()
    ma = daily.shift(1).rolling(200, min_periods=200).mean()
    ma_on_bars = ma.reindex(bars.index.normalize()).to_numpy()
    close = bars["close"].to_numpy(float)
    out = np.zeros(len(bars), dtype=np.int8)
    out[close > ma_on_bars] = 1
    out[close < ma_on_bars] = -1
    out[~np.isfinite(ma_on_bars)] = 0
    return pd.Series(out, index=bars.index, name="trend_f")


# ── Causality harness ───────────────────────────────────────────────────────

def assert_prefix_invariant(
    builder,
    bars: pd.DataFrame,
    cut_points: Iterable[int],
    *,
    atol: float = 1e-9,
    name: str = "feature",
) -> None:
    """Prove ``builder`` uses no information from after the current bar.

    For each ``k`` in ``cut_points``, ``builder(bars.iloc[:k+1])`` must
    agree at row ``k`` with ``builder(bars)`` at row ``k``.  A feature
    that peeks forward by even one bar changes when the future is
    truncated away, so this single check covers every look-ahead shape
    at once — centred windows, negative shifts, unconfirmed pivots,
    back-filled levels.

    Raises ``AssertionError`` naming the first offending column.
    """
    full = builder(bars)
    for k in cut_points:
        if k < 0 or k >= len(bars):
            continue
        part = builder(bars.iloc[: k + 1])
        if len(part) == 0:
            continue
        a = full.iloc[k]
        b = part.iloc[-1]
        if full.index[k] != part.index[-1]:
            raise AssertionError(
                f"{name}: prefix at k={k} ends at {part.index[-1]} but full "
                f"series row k is {full.index[k]}"
            )
        for col in full.columns:
            x, y = a[col], b[col]
            if isinstance(x, float) and isinstance(y, float):
                if np.isnan(x) and np.isnan(y):
                    continue
                if not np.isclose(x, y, atol=atol, rtol=1e-9, equal_nan=True):
                    raise AssertionError(
                        f"{name}: LOOK-AHEAD in {col!r} at k={k} "
                        f"({bars.index[k]}): full={x!r} prefix={y!r}"
                    )
            elif x != y:
                raise AssertionError(
                    f"{name}: LOOK-AHEAD in {col!r} at k={k} "
                    f"({bars.index[k]}): full={x!r} prefix={y!r}"
                )
