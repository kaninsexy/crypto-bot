"""D5 — BreadthDonchian20: D2's 20-day breakout rule across a monthly top-10.

Pre-registration, committed BEFORE this file existed:
`research/breadth-donchian20-literature.md` (commit `a2a62c4`).

D2's rule verbatim, per coin; the ONLY change from D2 is universe breadth.
Everything D2-shaped is imported from `strategies.megaloop_2026_12` rather
than re-typed, so the two designs cannot drift apart by transcription:
`D2_ENTRY_LOOKBACK`, `D2_EXIT_LOOKBACK`, `TARGET_VOL_ANNUAL`, `MAX_GROSS`,
`vol_target_weight`, `_breached_donchian_high`, `_scale_to_gross` and the
causal stepper are the SAME objects D2 ran with.

Implements the `backtest.engine_cs` contract,
`target_weights(t, panel_upto_t) -> {symbol: weight}`, long/flat only.

Two readings recorded BEFORE the run, because §3 admits them:

1. **"USDT-M perpetual at the selection date" requires a bar on the day
   before selection.** §3 ranks every symbol in the coverage manifest by
   prior-90-day median quote volume. A coin delisted three weeks earlier
   still has a finite median over that window, but it is not a perp anyone
   can trade at `t`; selecting it would spend a slot on a name with no
   price. So a candidate must have a finite close at the last bar strictly
   before `t`, and a positive median (a zero-volume median is a dead
   market, not a liquid one). This can only remove dead names from the
   ranking.
2. **An open position whose price is missing at `t` is closed**, not
   carried. D2 kept such a name in its open set and resumed it later
   without a fresh breakout; across 900+ symbols with listings and
   delistings that would re-open positions no rule entered. Emitting no
   weight closes it in the engine; dropping it from the open set makes the
   strategy's state agree with that.
"""

from __future__ import annotations

import math
import re
from typing import Optional

import numpy as np
import pandas as pd

from strategies.megaloop_2026_12 import (
    D2_ENTRY_LOOKBACK,
    D2_EXIT_LOOKBACK,
    MAX_GROSS,
    TARGET_VOL_ANNUAL,
    _breached_donchian_high,
    _CausalStepper,
    _scale_to_gross,
    vol_target_weight,
)

#: Universe size, §3 (Universe).
# CITATION: breadth-donchian20-literature.md-s3-universe
D5_N_COINS: int = 10

#: Ranking window: median daily quote volume over the prior 90 days, §3.
# CITATION: breadth-donchian20-literature.md-s3-universe
D5_VOLUME_WINDOW: int = 90

#: Listing age >= 90 daily bars strictly before the selection date, §3.
#: Fits inside a 146-bar CPCV block (BK-0028), and is counted out of band
#: over the whole archive in any case.
# CITATION: breadth-donchian20-literature.md-s3-universe
D5_MIN_LISTING_BARS: int = 90

#: BK-0027: a quarterly delivery contract carries a YYMMDD suffix.
_DELIVERY_SUFFIX = re.compile(r"_\d{6}$")


class UniverseError(ValueError):
    """A non-USDT-perp symbol reached D5's universe (BK-0027)."""


def assert_usdt_perps(symbols) -> None:
    """Refuse delivery futures and non-USDT quotes, §3's second guard."""
    bad = [
        s for s in symbols
        if _DELIVERY_SUFFIX.search(str(s)) or not str(s).endswith("USDT")
    ]
    if bad:
        raise UniverseError(
            f"{len(bad)} non-USDT-perp symbol(s) reached the D5 universe: "
            f"{sorted(bad)}. The universe must come from the coverage "
            "manifest, never a directory glob (BK-0027)."
        )


class BreadthDonchian20(_CausalStepper):
    """D2's rule applied independently to a monthly top-10 USDT-perp universe.

    `research/breadth-donchian20-literature.md` §3.
    """

    name = "BreadthDonchian20"
    beta_hedge = False

    def __init__(
        self,
        quote_volume: pd.DataFrame,
        *,
        history_bars: Optional[pd.DataFrame] = None,
        n_coins: int = D5_N_COINS,
        volume_window: int = D5_VOLUME_WINDOW,
        min_listing_bars: int = D5_MIN_LISTING_BARS,
        entry_lookback: int = D2_ENTRY_LOOKBACK,
        exit_lookback: int = D2_EXIT_LOOKBACK,
        target_vol_annual: float = TARGET_VOL_ANNUAL,
        max_gross: float = MAX_GROSS,
    ) -> None:
        super().__init__()
        assert_usdt_perps(quote_volume.columns)
        self._qv = quote_volume.sort_index()
        #: Archived bars strictly before each date, per symbol, over the
        #: WHOLE archive (the D1 out-of-band treatment, BK-0028). When None
        #: the count falls back to the replay panel.
        self._hist = (
            history_bars.sort_index() if history_bars is not None else None)
        self.n_coins = int(n_coins)
        self.volume_window = int(volume_window)
        self.min_listing_bars = int(min_listing_bars)
        self.entry_lookback = int(entry_lookback)
        self.exit_lookback = int(exit_lookback)
        self.target_vol_annual = float(target_vol_annual)
        self.max_gross = float(max_gross)
        self._reset_state()

    def _reset_state(self) -> None:
        self._open: set[str] = set()
        self._universe: tuple[str, ...] = ()
        self._universe_month: Optional[tuple[int, int]] = None
        #: §7 diagnostics. Reset with the replay, so a CPCV block reports
        #: its own and the full-window run reports the whole window.
        self.n_entries: int = 0
        self.n_signal_exits: int = 0
        self.n_churn_exits: int = 0
        self.n_missing_price_exits: int = 0
        self.n_days: int = 0
        self.n_cap_bound_days: int = 0
        self.universe_history: dict = {}

    # -- universe --------------------------------------------------------
    def _select_universe(self, t, panel_upto: pd.DataFrame) -> tuple[str, ...]:
        """Top `n_coins` by prior-90-day median quote volume; reads < t only."""
        prior = panel_upto.iloc[:-1]
        if len(prior) == 0:
            return ()
        qv = self._qv.loc[self._qv.index < t]
        if len(qv) < self.volume_window:
            return ()
        med = qv.iloc[-self.volume_window:].median(skipna=True)
        if self._hist is not None:
            h = self._hist.loc[self._hist.index < t]
            hist = (h.iloc[-1] if len(h) else
                    pd.Series(0, index=self._hist.columns))
        else:
            hist = prior.notna().sum()
        last_prior = prior.iloc[-1]                 # reading 1: listed at t-1
        ok = [
            s for s in panel_upto.columns
            if s in med.index
            and np.isfinite(med.get(s, np.nan))
            and float(med[s]) > 0
            and int(hist.get(s, 0)) >= self.min_listing_bars
            and np.isfinite(last_prior.get(s, np.nan))
        ]
        ranked = sorted(ok, key=lambda s: (-float(med[s]), s))
        chosen = tuple(ranked[: self.n_coins])
        assert_usdt_perps(chosen)
        return chosen

    # -- one bar ---------------------------------------------------------
    def _step(self, t, panel_upto: pd.DataFrame) -> dict:
        ts = pd.Timestamp(t)
        month = (ts.year, ts.month)
        if month != self._universe_month:
            new = self._select_universe(t, panel_upto)
            left = self._open - set(new)
            self.n_churn_exits += len(left)
            self._open -= left
            self._universe = new
            self._universe_month = month
            self.universe_history[ts] = new
        self.n_days += 1

        raw: dict[str, float] = {}
        for sym in self._universe:
            if sym not in panel_upto.columns:
                continue
            col = panel_upto[sym].to_numpy(dtype=float)
            px = col[-1]
            if not math.isfinite(px) or px <= 0:
                if sym in self._open:                # reading 2
                    self._open.discard(sym)
                    self.n_missing_price_exits += 1
                continue

            if sym in self._open:
                if len(col) >= self.exit_lookback + 1:
                    win = col[-(self.exit_lookback + 1):-1]
                    fin = win[np.isfinite(win)]
                    if fin.size and px <= float(np.min(fin)):
                        self._open.discard(sym)
                        self.n_signal_exits += 1
                        continue
            else:
                if len(col) < self.entry_lookback + 1:
                    continue
                win = col[-(self.entry_lookback + 1):-1]
                if not _breached_donchian_high(win, px):
                    continue
                self._open.add(sym)
                self.n_entries += 1

            w = vol_target_weight(col, target_vol_annual=self.target_vol_annual)
            if w > 0:
                raw[sym] = w

        gross = sum(abs(v) for v in raw.values())
        # CITATION: float-comparison-epsilon
        if gross > self.max_gross + 1e-12:
            self.n_cap_bound_days += 1
        return _scale_to_gross(raw, self.max_gross)

    @property
    def open_positions(self) -> int:
        return len(self._open)
