"""D1-D4 of the 2026-11-29 crypto research megaloop, as weight strategies.

Pre-registrations, committed BEFORE this file ran a single bar:

* D1 `research/trend-ensemble-donchian-literature.md`      (`ce65b2b`..`45cd094`)
* D2, D3 `research/btceth-donchian20-literature.md`
* D4 `research/new-listing-short-literature.md`
* substrate facts + two guards `docs/stage3_data_verification_2026-12-02.md`

All four implement the `backtest.engine_cs` contract:

    target_weights(t, panel_upto_t) -> {symbol: weight}

positive = long, negative = short, `Σ|w| <= max_gross_weight`. The engine
raises if that cap is breached, so the scale-down is the strategy's job.

Why a causal stepper rather than a precomputed signal panel
-----------------------------------------------------------
D1's trailing stop ratchets (`max(previous stop, channel midpoint)`) and
D4's exit depends on whether the +50% stop has fired yet. Both are
path-dependent, so they need state that advances with the replay.

Precomputing those series once over the whole dev window and then serving
`state[t]` would be *causally* fine — each element depends only on bars at
or before its own — but it would break CPCV, where the engine replays
disjoint BLOCKS and each block must start flat. A book that remembered a
position opened before the block began would import information across the
purge boundary.

So `_CausalStepper` advances exactly one bar per call and detects the start
of a new replay (`panel_upto` shorter than last time, or a different first
timestamp) by RESETTING. Out-of-order or skipped calls raise
`StepOrderError` rather than silently reusing stale state. That assertion
is the look-ahead guard, and `backtest/tests/test_megaloop_2026_12.py`
constructs the broken case to prove it goes red.

The shadow-position failure mode this avoids
--------------------------------------------
The 2026-11 order-flow lab lost a run to a strategy whose internal idea of
its position disagreed with the simulator's, because the strategy tested a
bar before the simulator had. Here the strategies hold NO position book at
all: they emit target weights and the engine owns the positions. D4's state
is one timestamp per symbol (has the stop fired?), which is a pure function
of the highs seen so far; D1's is one float per slot (the ratcheting stop).
Neither can disagree with the engine about what is open, because neither
claims to know.
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
import pandas as pd

# ── Shared constants, straight from the pre-registrations ────────────────────
#
# EVERY number below is copied from a literature file's §3 "Exact rules
# (locked)", committed before any of this ran. The CITATION keys name the
# file and section, and the citation notes are in
# `.memory/T2_semantic/citations/`. Changing one of these after seeing a
# statistic is p-hacking regardless of which window the data came from, so
# the comment is the audit trail, not decoration.

#: Annualised volatility target for a slot (D1) or a leg (D2).
# CITATION: trend-ensemble-donchian-literature.md-s3-sizing
TARGET_VOL_ANNUAL: float = 0.25

#: The overlay's raised target when 30-day mean funding < 0.
# CITATION: btceth-donchian20-literature.md-s3-d3-overlay
TARGET_VOL_ANNUAL_OVERLAY: float = 0.375

#: Gross leverage cap on the portfolio, D1/D2/D3.
# CITATION: trend-ensemble-donchian-literature.md-s3-portfolio
MAX_GROSS: float = 2.0

#: Days per year used to annualise a daily sigma. Crypto trades every day,
#: so 365 rather than an equity market's 252 — the figure is written into
#: D1 §3's formula, `0.25 / (sigma_90 * sqrt(365))`.
# CITATION: trend-ensemble-donchian-literature.md-s3-sizing
DAYS_PER_YEAR: float = 365.0

#: The sigma window, D1 §3 and D2 §3.
# CITATION: trend-ensemble-donchian-literature.md-s3-sizing
SIGMA_WINDOW: int = 90

#: The nine lookbacks of the ensemble, D1 §3.
# CITATION: trend-ensemble-donchian-literature.md-s3-signal
D1_LOOKBACKS: tuple[int, ...] = (5, 10, 20, 30, 60, 90, 150, 250, 360)

#: Universe size and its two filters, D1 §3.
# CITATION: trend-ensemble-donchian-literature.md-s3-universe
D1_N_COINS: int = 20
# CITATION: trend-ensemble-donchian-literature.md-s3-universe
D1_VOLUME_WINDOW: int = 90
# CITATION: trend-ensemble-donchian-literature.md-s3-universe
D1_MIN_MEDIAN_QUOTE_VOLUME: float = 2_000_000.0
# CITATION: trend-ensemble-donchian-literature.md-s3-universe
D1_MIN_HISTORY_BARS: int = 365

#: The fixed pair and its two Donchian windows, D2 §3.
D2_SYMBOLS: tuple[str, str] = ("BTCUSDT", "ETHUSDT")
# CITATION: btceth-donchian20-literature.md-s3-d2-entry
D2_ENTRY_LOOKBACK: int = 20
# CITATION: btceth-donchian20-literature.md-s3-d2-exit
D2_EXIT_LOOKBACK: int = 10

#: The overlay window, ending on the PRIOR day, D3 §3.
# CITATION: btceth-donchian20-literature.md-s3-d3-overlay
D3_FUNDING_WINDOW_DAYS: int = 30

#: The event rules, D4 §3. Days are CALENDAR days from the listing date:
#: day 2 is `listing + 1 day`, day 20 is `listing + 19 days`.
# CITATION: new-listing-short-literature.md-s3-entry
D4_ENTRY_DAY: int = 2
# CITATION: new-listing-short-literature.md-s3-exit
D4_EXIT_DAY: int = 20
#: +50% against a short, checked on the daily HIGH.
# CITATION: new-listing-short-literature.md-s3-exit
D4_STOP_MULTIPLE: float = 1.50
#: 5% of equity notional per position, at most 10 open.
# CITATION: new-listing-short-literature.md-s3-sizing
D4_WEIGHT_PER_POSITION: float = 0.05
# CITATION: new-listing-short-literature.md-s3-sizing
D4_MAX_OPEN: int = 10
#: Skip the entry below -0.10% per 8h (the short would be PAYING) or above
#: 300% annualised (the squeeze-trap signature).
# CITATION: new-listing-short-literature.md-s3-funding-screen
D4_FUNDING_FLOOR_8H: float = -0.0010
# CITATION: new-listing-short-literature.md-s3-funding-screen
D4_FUNDING_ANNUAL_CEIL: float = 3.00

#: `docs/stage3_data_verification_2026-12-02.md` §5. The archive begins
#: 2020-01 and Binance UM launched 2019-09, so a first bar at or before
#: this date is the archive's boundary, not a listing.
D4_LISTING_FLOOR = pd.Timestamp("2020-02-01")


def _as_utc(ts) -> pd.Timestamp:
    """Normalise a timestamp to tz-aware UTC midnight.

    The archive's frames are tz-aware UTC and the module's own constants
    are written naive, so every date comparison goes through here. Without
    it `D4_LISTING_FLOOR >= listing_date` raises
    "Cannot compare tz-naive and tz-aware timestamps" at construction —
    which is a crash rather than a wrong answer, but only because the
    comparison happens to be the first thing D4 does.
    """
    t = pd.Timestamp(ts)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return t.normalize()


class StepOrderError(RuntimeError):
    """`target_weights` was called out of order for a path-dependent rule.

    Raised rather than recovered from: a stepper that silently tolerated a
    skipped bar would carry one block's ratcheted stop into another, which
    is the CPCV purge boundary leaking.
    """


# ── Causal stepping base ─────────────────────────────────────────────────────

class _CausalStepper:
    """Advance exactly one bar per `target_weights` call, or raise.

    A new replay (a CPCV block, or a fresh engine run) is detected and
    RESET, so no state crosses a block boundary.
    """

    name: str = "CausalStepper"

    def __init__(self) -> None:
        self._n_seen: int = 0
        self._first_ts: Optional[pd.Timestamp] = None
        self._last_ts: Optional[pd.Timestamp] = None

    # -- subclass hook ----------------------------------------------------
    def _reset_state(self) -> None:                     # pragma: no cover
        raise NotImplementedError

    def _step(self, t, panel_upto: pd.DataFrame) -> dict:   # pragma: no cover
        raise NotImplementedError

    # -- contract ---------------------------------------------------------
    def target_weights(self, t, panel_upto: pd.DataFrame) -> dict:
        n = len(panel_upto)
        if n == 0:
            return {}
        first = panel_upto.index[0]
        new_replay = (
            self._first_ts is None
            or first != self._first_ts
            or n < self._n_seen
        )
        if new_replay:
            self._n_seen = 0
            self._first_ts = first
            self._last_ts = None
            self._reset_state()

        if self._n_seen and n != self._n_seen + 1:
            raise StepOrderError(
                f"{self.name}: expected the panel to grow by exactly one bar "
                f"(had {self._n_seen}, got {n}) at t={t}. A path-dependent "
                "rule cannot skip bars: the ratcheting stop / fired-stop "
                "state would be computed from a gap."
            )
        if self._last_ts is not None and not (t > self._last_ts):
            raise StepOrderError(
                f"{self.name}: t={t} is not after the previous bar "
                f"{self._last_ts}."
            )

        self._n_seen = n
        self._last_ts = t
        return self._step(t, panel_upto)


# ── Shared helpers ───────────────────────────────────────────────────────────

def vol_target_weight(
    closes: np.ndarray,
    *,
    target_vol_annual: float = TARGET_VOL_ANNUAL,
    window: int = SIGMA_WINDOW,
    days_per_year: float = DAYS_PER_YEAR,
) -> float:
    """`target / (sigma_window * sqrt(days_per_year))`, or 0 if unusable.

    `closes` ends at the decision bar. The daily returns used therefore end
    with the return INTO that bar's close, which is realised information at
    the moment the weight is set — not a peek at tomorrow.
    """
    c = np.asarray(closes, dtype=float)
    if c.size < window + 1:
        return 0.0
    tail = c[-(window + 1):]
    if not np.all(np.isfinite(tail)) or np.any(tail <= 0):
        return 0.0
    rets = np.diff(tail) / tail[:-1]
    sigma = float(np.std(rets, ddof=1))
    if not math.isfinite(sigma) or sigma <= 0:
        return 0.0
    w = float(target_vol_annual) / (sigma * math.sqrt(days_per_year))
    return w if math.isfinite(w) and w > 0 else 0.0


def _scale_to_gross(weights: dict, max_gross: float = MAX_GROSS) -> dict:
    """Scale every weight down proportionally if `Σ|w|` breaches the cap.

    Proportional, portfolio-level, and never scales UP — D1 §7 names a
    per-coin cap as a thing that would make the design wrong.
    """
    gross = sum(abs(float(w)) for w in weights.values())
    # CITATION: float-comparison-epsilon
    if gross <= max_gross + 1e-12 or gross <= 0:
        return weights
    k = max_gross / gross
    return {s: float(w) * k for s, w in weights.items()}


def _breached_donchian_high(window: np.ndarray, px: float) -> bool:
    """`px >= max(window)`, with the window EXCLUDING the decision bar."""
    if window.size == 0:
        return False
    w = window[np.isfinite(window)]
    if w.size == 0 or not math.isfinite(px):
        return False
    return bool(px >= float(np.max(w)))


# ── D1 — TrendEnsembleDonchian ───────────────────────────────────────────────

class TrendEnsembleDonchian(_CausalStepper):
    """Breadth ensemble of Donchian breakouts: 20 coins x 9 lookbacks.

    Rules are `research/trend-ensemble-donchian-literature.md` §3 verbatim.

    Two readings recorded, because §3 admits them and the choice changes
    the result:

    1. **The portfolio divides by the DESIGNED slot count (180), not by the
       number of active slots.** §3 says "the equal-weight average of all
       coin-lookback positions (20 coins x 9 lookbacks = up to 180 slots)",
       and §1 says the position should "scale with how many independent
       horizons agree". Averaging over active slots only would hold
       exposure constant as breadth collapsed, which is the opposite of the
       stated hypothesis.
    2. **Universe re-selection uses only bars strictly before the selection
       bar** — the 90-day volume window and the 365-bar history test both
       end at `t-1`. §7's first bullet names including the selection day as
       a thing that would make the design wrong.
    """

    name = "TrendEnsembleDonchian"
    beta_hedge = False

    def __init__(
        self,
        quote_volume: pd.DataFrame,
        *,
        history_bars: Optional[pd.DataFrame] = None,
        lookbacks: tuple[int, ...] = D1_LOOKBACKS,
        n_coins: int = D1_N_COINS,
        target_vol_annual: float = TARGET_VOL_ANNUAL,
        max_gross: float = MAX_GROSS,
    ) -> None:
        super().__init__()
        self._qv = quote_volume.sort_index()
        #: Bars of archived history strictly before each date, per symbol,
        #: counted over the WHOLE archive rather than the replay window.
        #:
        #: Why out of band. "At least 1 year of history at the selection
        #: date" is a fact about the symbol, not about the backtest window.
        #: Counting it from `panel_upto` makes it window-local, which has
        #: two consequences: in a full dev run nobody passes the 365-bar
        #: test for the first year (the archive itself starts 2020-01), and
        #: in a 146-bar CPCV block NOBODY EVER passes it, so D1 selects an
        #: empty universe in every block and the whole trial dies as a
        #: CPCVError that looks like "no edge" but means "my filter cannot
        #: see past the block boundary".
        #:
        #: This is the same treatment the repo gives a warmup window: a
        #: feature may be computed from data preceding the block, while the
        #: TRADED SIGNAL stays strictly block-local. D1's Donchian channels
        #: and ratcheting stops read `panel_upto` only and are unaffected.
        #: When None, the filter falls back to counting within the panel.
        self._hist = (
            history_bars.sort_index() if history_bars is not None else None)
        self.lookbacks = tuple(int(x) for x in lookbacks)
        self.n_coins = int(n_coins)
        self.target_vol_annual = float(target_vol_annual)
        self.max_gross = float(max_gross)
        #: fixed denominator — see the class docstring, reading 1
        self.n_slots = self.n_coins * len(self.lookbacks)
        self._reset_state()

    def _reset_state(self) -> None:
        #: (symbol, L) -> ratcheting stop level; presence == slot is open
        self._stops: dict[tuple[str, int], float] = {}
        self._universe: tuple[str, ...] = ()
        self._universe_month: Optional[tuple[int, int]] = None

    # -- universe --------------------------------------------------------
    def _select_universe(self, t, panel_upto: pd.DataFrame) -> tuple[str, ...]:
        """Top `n_coins` by median quote volume over the prior 90 days.

        Both filters read bars strictly before `t`.
        """
        prior = panel_upto.iloc[:-1]
        if len(prior) == 0:
            return ()
        qv = self._qv.loc[self._qv.index < t]
        if len(qv) == 0:
            return ()
        qv_win = qv.iloc[-D1_VOLUME_WINDOW:]
        if len(qv_win) < D1_VOLUME_WINDOW:
            return ()
        med = qv_win.median(skipna=True)
        if self._hist is not None:
            h = self._hist.loc[self._hist.index < t]
            hist = (h.iloc[-1] if len(h) else
                    pd.Series(0, index=self._hist.columns))
        else:
            hist = prior.notna().sum()
        ok = [
            s for s in panel_upto.columns
            if s in med.index
            and np.isfinite(med.get(s, np.nan))
            and float(med[s]) >= D1_MIN_MEDIAN_QUOTE_VOLUME
            and int(hist.get(s, 0)) >= D1_MIN_HISTORY_BARS
        ]
        if not ok:
            return ()
        ranked = sorted(ok, key=lambda s: (-float(med[s]), s))
        return tuple(ranked[: self.n_coins])

    def _step(self, t, panel_upto: pd.DataFrame) -> dict:
        ts = pd.Timestamp(t)
        month = (ts.year, ts.month)
        if month != self._universe_month:
            self._universe = self._select_universe(t, panel_upto)
            self._universe_month = month

        if not self._universe:
            self._stops.clear()
            return {}

        slot_weight: dict[str, float] = {}
        for sym in self._universe:
            if sym not in panel_upto.columns:
                continue
            col = panel_upto[sym].to_numpy(dtype=float)
            px = col[-1]
            if not math.isfinite(px) or px <= 0:
                continue
            w_unit = vol_target_weight(
                col, target_vol_annual=self.target_vol_annual)
            if w_unit <= 0:
                continue
            for L in self.lookbacks:
                key = (sym, L)
                if len(col) < L + 1:
                    continue
                window = col[-(L + 1):-1]          # prior L, excludes today
                finite = window[np.isfinite(window)]
                if finite.size == 0:
                    continue
                mid = (float(np.max(finite)) + float(np.min(finite))) / 2.0

                if key in self._stops:
                    # Ratchet upward only, then test the exit.
                    stop = max(self._stops[key], mid)
                    if px < stop:
                        self._stops.pop(key, None)
                        continue
                    self._stops[key] = stop
                else:
                    if not _breached_donchian_high(window, px):
                        continue
                    self._stops[key] = mid
                slot_weight[sym] = slot_weight.get(sym, 0.0) + w_unit

        # Drop stops for names that left the universe this month.
        live = set(self._universe)
        for key in [k for k in self._stops if k[0] not in live]:
            self._stops.pop(key, None)

        if not slot_weight:
            return {}
        weights = {s: w / self.n_slots for s, w in slot_weight.items()}
        return _scale_to_gross(weights, self.max_gross)

    # -- diagnostics -----------------------------------------------------
    @property
    def open_slots(self) -> int:
        return len(self._stops)


# ── D2 / D3 — BTCETHDonchian20 and its negative-funding overlay ──────────────

class BTCETHDonchian20(_CausalStepper):
    """20-day Donchian breakout on BTC + ETH, long/flat, vol-targeted.

    `research/btceth-donchian20-literature.md` §3. D3 is this class with
    `funding=` supplied; the overlay is the ONLY difference, which is what
    makes the D3-vs-D2 comparison attributable to the overlay alone.

    One reading recorded. §3 gives the sizing formula for "each leg" as
    `0.25 / (sigma_90 * sqrt(365))` and separately says "Allocation: 50/50
    between the two coins". Taken literally the formula IS the leg weight
    and "50/50" describes the symmetric treatment — neither coin is
    tilted — rather than a further halving. That is the reading used here.
    Under the alternative every weight is half as large and the gross cap
    binds even less often, so the choice cannot manufacture a pass.
    """

    name = "BTCETHDonchian20"
    beta_hedge = False

    def __init__(
        self,
        *,
        symbols: tuple[str, ...] = D2_SYMBOLS,
        entry_lookback: int = D2_ENTRY_LOOKBACK,
        exit_lookback: int = D2_EXIT_LOOKBACK,
        target_vol_annual: float = TARGET_VOL_ANNUAL,
        target_vol_overlay: float = TARGET_VOL_ANNUAL_OVERLAY,
        max_gross: float = MAX_GROSS,
        funding: Optional[dict] = None,
    ) -> None:
        super().__init__()
        self.symbols = tuple(symbols)
        self.entry_lookback = int(entry_lookback)
        self.exit_lookback = int(exit_lookback)
        self.target_vol_annual = float(target_vol_annual)
        self.target_vol_overlay = float(target_vol_overlay)
        self.max_gross = float(max_gross)
        #: {symbol: Series of settlement rates}. None => plain D2.
        self._funding = (
            {s: pd.Series(v).sort_index() for s, v in funding.items()}
            if funding else None
        )
        if self._funding is not None:
            self.name = "BTCETHDonchian20_NegFunding"
        self._reset_state()

    def _reset_state(self) -> None:
        self._open: set[str] = set()
        #: diagnostics for §7's two reported quantities
        self.overlay_active_days: int = 0
        self.overlay_cap_bound_days: int = 0
        self.overlay_episodes: list = []
        self._overlay_on_prev: set[str] = set()

    def _overlay_active(self, sym: str, t) -> bool:
        """30-day mean funding < 0, window ending on the PRIOR day.

        `t` itself is excluded, which is §7's second bullet. The published
        settlement series is read as-is, so a symbol whose
        `funding_interval_hours` was 2h or 4h contributes more settlements
        to the 30-day mean than an 8h one — the mean is over SETTLEMENTS in
        the window, which is what "average funding rate" means when the
        interval is not constant (BK-0004).
        """
        if self._funding is None:
            return False
        s = self._funding.get(sym)
        if s is None or len(s) == 0:
            return False
        end = _as_utc(t)
        start = end - pd.Timedelta(days=D3_FUNDING_WINDOW_DAYS)
        win = s.loc[(s.index >= start) & (s.index < end)]
        if len(win) == 0:
            return False
        m = float(np.nanmean(win.to_numpy(dtype=float)))
        return bool(math.isfinite(m) and m < 0.0)

    def _step(self, t, panel_upto: pd.DataFrame) -> dict:
        raw: dict[str, float] = {}
        overlay_now: set[str] = set()
        for sym in self.symbols:
            if sym not in panel_upto.columns:
                continue
            col = panel_upto[sym].to_numpy(dtype=float)
            px = col[-1]
            if not math.isfinite(px) or px <= 0:
                continue

            if sym in self._open:
                if len(col) >= self.exit_lookback + 1:
                    win = col[-(self.exit_lookback + 1):-1]
                    fin = win[np.isfinite(win)]
                    if fin.size and px <= float(np.min(fin)):
                        self._open.discard(sym)
                        continue
            else:
                if len(col) < self.entry_lookback + 1:
                    continue
                win = col[-(self.entry_lookback + 1):-1]
                if not _breached_donchian_high(win, px):
                    continue
                self._open.add(sym)

            on = self._overlay_active(sym, t)
            if on:
                overlay_now.add(sym)
            tgt = self.target_vol_overlay if on else self.target_vol_annual
            w = vol_target_weight(col, target_vol_annual=tgt)
            if w > 0:
                raw[sym] = w

        # §7 diagnostics: overlay activity and whether the cap did the work.
        if overlay_now:
            self.overlay_active_days += 1
            gross = sum(abs(v) for v in raw.values())
            # CITATION: float-comparison-epsilon
            if gross > self.max_gross + 1e-12:
                self.overlay_cap_bound_days += 1
        if overlay_now and not self._overlay_on_prev:
            self.overlay_episodes.append(pd.Timestamp(t))
        self._overlay_on_prev = overlay_now

        return _scale_to_gross(raw, self.max_gross)

    @property
    def n_overlay_episodes(self) -> int:
        return len(self.overlay_episodes)


# ── D4 — NewListingShort ─────────────────────────────────────────────────────

class NewListingShort(_CausalStepper):
    """Short the day-2 close of a new perp listing, exit day 20 or +50%.

    `research/new-listing-short-literature.md` §3, plus the left-censoring
    guard from `docs/stage3_data_verification_2026-12-02.md` §5.

    Three implementation points that §7 names as make-or-break:

    * **Days are CALENDAR days from the listing date**, not row positions.
      Day 2 is `listing + 1 day` and day 20 is `listing + 19 days`. If the
      archive has no bar on the entry date the event is SKIPPED and
      counted, rather than sliding to the next present row.
    * **The +50% stop is checked against the daily HIGH**, from the bar
      after entry onward. The entry bar's own high happened before the
      close we sold into, so testing it would be meaningless rather than
      conservative.
    * **The funding screen's sign.** A short RECEIVES positive funding, so
      the screen rejects funding that is deeply NEGATIVE (the short would
      be paying) and funding so high it is the squeeze-trap signature.
      Getting this backwards selects the traps the screen exists to avoid.
    """

    name = "NewListingShort"
    beta_hedge = False

    def __init__(
        self,
        listing_dates: dict,
        highs: pd.DataFrame,
        *,
        funding: Optional[dict] = None,
        funding_interval_hours: Optional[dict] = None,
        weight_per_position: float = D4_WEIGHT_PER_POSITION,
        max_open: int = D4_MAX_OPEN,
        stop_multiple: float = D4_STOP_MULTIPLE,
        listing_floor: pd.Timestamp = D4_LISTING_FLOOR,
    ) -> None:
        super().__init__()
        floor = _as_utc(listing_floor)
        #: §5 guard: a first bar at/before the archive boundary is not a
        #: listing, so those symbols are excluded from the event set.
        self.listing_dates = {
            s: _as_utc(d)
            for s, d in listing_dates.items()
            if _as_utc(d) >= floor
        }
        self.n_excluded_left_censored = len(listing_dates) - len(
            self.listing_dates)
        self._highs = highs.sort_index()
        self._funding = (
            {s: pd.Series(v).sort_index() for s, v in funding.items()}
            if funding else {}
        )
        self._interval = dict(funding_interval_hours or {})
        self.weight_per_position = float(weight_per_position)
        self.max_open = int(max_open)
        self.stop_multiple = float(stop_multiple)
        #: entry date -> symbols due that date, in listing-date order.
        #: Built from listing dates alone, which are static metadata, so
        #: this is a lookup table and not a peek at any price.
        self._due_on: dict = {}
        for sym, listed in self.listing_dates.items():
            key = listed + pd.Timedelta(days=D4_ENTRY_DAY - 1)
            self._due_on.setdefault(key, []).append(sym)
        for key in self._due_on:
            self._due_on[key].sort(key=lambda s: (self.listing_dates[s], s))
        self._reset_state()

    def _reset_state(self) -> None:
        #: symbol -> {"entry_px": float, "entry_ts": ts, "exit_ts": ts}
        self._open: dict[str, dict] = {}
        self._done: set[str] = set()
        # Reported diagnostics
        self.n_entered: int = 0
        self.n_skipped_funding: int = 0
        self.n_skipped_cap: int = 0
        self.n_skipped_no_entry_bar: int = 0
        self.n_stopped_out: int = 0
        self.n_truncated_by_delisting: int = 0
        self.entry_months: set = set()

    # -- the funding screen ----------------------------------------------
    def _funding_blocks_entry(self, sym: str, t) -> bool:
        s = self._funding.get(sym)
        if s is None or len(s) == 0:
            return False                      # no data => no screen fires
        upto = s.loc[s.index < _as_utc(t) + pd.Timedelta(days=1)]
        if len(upto) == 0:
            return False
        stamp = upto.index[-1]
        rate = float(upto.iloc[-1])
        if not math.isfinite(rate):
            return False
        if rate < D4_FUNDING_FLOOR_8H:
            return True
        hours = self._interval_hours(sym, stamp)
        # CITATION: hours-per-day-unit-conversion
        periods_per_year = (24.0 / hours) * DAYS_PER_YEAR
        if rate * periods_per_year > D4_FUNDING_ANNUAL_CEIL:
            return True
        return False

    def _interval_hours(self, sym: str, stamp) -> float:
        """The settlement interval IN EFFECT at `stamp` (BK-0004).

        The Binance UM archive publishes `funding_interval_hours` on every
        settlement row, and it is not always 8: symbols have run 1h, 2h and
        4h intervals, and a symbol can CHANGE interval mid-life. So the
        value is read from the same row as the rate rather than assumed,
        and a per-symbol scalar is accepted only as a fallback. Assuming 8h
        for a 4h symbol halves its annualised rate and would let a
        squeeze-trap listing through the 300% ceiling.
        """
        v = self._interval.get(sym)
        # CITATION: binance-um-default-funding-interval
        if v is None:
            return 8.0
        if isinstance(v, pd.Series):
            # CITATION: binance-um-default-funding-interval
            if len(v) == 0:
                return 8.0
            at = v.loc[v.index <= pd.Timestamp(stamp)]
            h = float(at.iloc[-1]) if len(at) else float(v.iloc[0])
        else:
            h = float(v)
        # CITATION: binance-um-default-funding-interval
        return h if math.isfinite(h) and h > 0 else 8.0

    def _high_at(self, sym: str, ts) -> float:
        """This bar's high for `sym`, or NaN. Reads exactly one bar."""
        if sym not in self._highs.columns:
            return float("nan")
        try:
            return float(self._highs.at[pd.Timestamp(ts), sym])
        except (KeyError, TypeError, ValueError):
            return float("nan")

    def _update_stop_watermark(self, sym: str, pos: dict, ts) -> bool:
        """Advance the running max high and report whether the stop fired.

        The watermark is updated one bar at a time from bars strictly AFTER
        the entry bar, so it can never read a future high. Keeping a
        running max rather than re-slicing the panel each bar is what makes
        this O(1) per open position; re-slicing would also be correct but
        would re-scan the whole index every bar.
        """
        if _as_utc(ts) <= _as_utc(pos["entry_ts"]):
            return False
        h = self._high_at(sym, ts)
        if math.isfinite(h) and h > pos["max_high"]:
            pos["max_high"] = h
        return bool(pos["max_high"] >= pos["entry_px"] * self.stop_multiple)

    def _step(self, t, panel_upto: pd.DataFrame) -> dict:
        ts = _as_utc(t)

        # ── 1. Exits, before any entry, so a freed slot can be reused ──
        for sym in list(self._open):
            pos = self._open[sym]
            if self._update_stop_watermark(sym, pos, ts):
                self._open.pop(sym)
                self._done.add(sym)
                self.n_stopped_out += 1
                continue
            if ts >= pos["exit_ts"]:
                self._open.pop(sym)
                self._done.add(sym)
                continue
            if sym in panel_upto.columns:
                col = panel_upto[sym]
                if not math.isfinite(float(col.iloc[-1])):
                    # The archive stopped publishing inside the window:
                    # close at the last available bar (D4 §6) and count it.
                    self._open.pop(sym)
                    self._done.add(sym)
                    self.n_truncated_by_delisting += 1

        # ── 2. Entries: every listing whose day-2 is exactly today ──
        due = [
            sym for sym in self._due_on.get(ts, ())
            if sym not in self._done and sym not in self._open
        ]
        for sym in due:
            if sym not in panel_upto.columns:
                self.n_skipped_no_entry_bar += 1
                self._done.add(sym)
                continue
            px = float(panel_upto[sym].iloc[-1])
            if not math.isfinite(px) or px <= 0:
                # §7: day 2 stays two calendar days after listing. No bar
                # on that date means no entry, not the next present row.
                self.n_skipped_no_entry_bar += 1
                self._done.add(sym)
                continue
            if self._funding_blocks_entry(sym, ts):
                self.n_skipped_funding += 1
                self._done.add(sym)
                continue
            if len(self._open) >= self.max_open:
                self.n_skipped_cap += 1
                self._done.add(sym)
                continue
            listed = self.listing_dates[sym]
            self._open[sym] = {
                "entry_px": px,
                "entry_ts": ts,
                "exit_ts": listed + pd.Timedelta(days=D4_EXIT_DAY - 1),
                "max_high": float("-inf"),
            }
            self.n_entered += 1
            self.entry_months.add((ts.year, ts.month))

        if not self._open:
            return {}
        return {s: -self.weight_per_position for s in self._open}

    @property
    def n_entry_months(self) -> int:
        return len(self.entry_months)


__all__ = [
    "StepOrderError",
    "TrendEnsembleDonchian",
    "BTCETHDonchian20",
    "NewListingShort",
    "vol_target_weight",
    "MAX_GROSS",
    "TARGET_VOL_ANNUAL",
    "TARGET_VOL_ANNUAL_OVERLAY",
    "D1_LOOKBACKS",
    "D4_LISTING_FLOOR",
]
