"""The owner's six order-flow setups, S1-S5b (order-flow lab).

Hypothesis of record: `docs/orderflow_setups_spec.md`.
Pre-registration:    `research/orderflow_lab_preregistration_2026-11.md`.

Every parameter below is cited to a section of the spec, which was
committed before any return was computed.  These are the owner's own
setups; the no-p-hacking rule's WRITTEN-HYPOTHESIS path is what licenses
them, and the spec is that written hypothesis.  Exactly one fixed
parameter set per setup, each run once without filter F and once with it
= 12 attempts, which is the whole budget.

Signals are read off the pre-built causal columns of the order-flow
signal frame (`data/orderflow_frame.py`); nothing here recomputes a
feature, so nothing here can reintroduce a look-ahead that
`data/tests/test_orderflow_causality.py` already excluded.

Three deliberate implementation choices, each because a shared harness
default would otherwise misrepresent the owner's spec:

1. **Sizing is explicit.**  The simulator's risk-based sizing branch
   only recognises a stop BELOW the entry, so a short would be sized by
   notional instead of by risk.  These setups therefore pass
   `metadata["amount_usdt"]`, computed here as
   `0.005 * pot / (|entry - stop| / entry)`, which is direction-agnostic.

   `pot` is the FIXED initial pot, not the running balance.  Fixed-pot
   sizing is deliberate: it keeps risk per trade constant, which is what
   "risk 0.5 % of a paper pot per trade" says, and it keeps the twelve
   attempts comparable by removing compounding — a compounding run's
   Sharpe depends on the order its wins arrive in, which is not a
   property of the setup.
   The simulator additionally caps notional at the available balance, so
   when a stop is nearer than 0.5 % of price the realised risk is BELOW
   0.5 %.  That only ever reduces risk, and the share of capped trades
   is reported on the trial row.
2. **The time stop is enforced here.**  The simulator's
   `max_hold_candles` exit only fires when the trade is at break-even or
   better, which is not a time stop.
3. **Position state is shadowed here.**  The engine hands a strategy
   only the bar slice, never the simulator's position.  Each setup
   therefore mirrors the simulator's own exit rules — stop checked
   against the bar's low/high before target, next-bar-open entry fill —
   so it knows when it is flat.  Mirroring rather than guessing is what
   keeps the time stop and the one-position-at-a-time rule honest.
"""

from __future__ import annotations

from typing import Optional

import numpy as np
import pandas as pd

from data.orderflow_costs import MIN_SLIPPAGE_TICKS as SLIPPAGE_TICKS
from strategies.base import BaseStrategy, Signal

# ── Shared constants (docs/orderflow_setups_spec.md section 5) ──────────────

# Risk per trade as a fraction of the paper pot.
# CITATION: orderflow_setups_spec.md-s5-sizing
RISK_PER_TRADE: float = 0.005
# Minimum bars of history before any setup may fire (ATR 14 + swing 5 +
# acceptance 8 + a margin, so every column is non-NaN).
# CITATION: orderflow_setups_spec.md-s3-tools
MIN_HISTORY_BARS: int = 60
# The paper pot, fixed. Matches the engine's initial_balance so the
# notional cap in the simulator means what this module says it means.
# CITATION: orderflow_setups_spec.md-s5-sizing
DEFAULT_POT_USDT: float = 10_000.0

# ── Per-setup locked parameters (spec section 7) ────────────────────────────

# S1 sweep + reclaim with delta flip.
# CITATION: orderflow_setups_spec.md-s1
S1_SWEEP_LOOKBACK: int = 3
# CITATION: orderflow_setups_spec.md-s1
S1_DELTA_WINDOW: int = 3
# CITATION: orderflow_setups_spec.md-s1
S1_STOP_ATR: float = 0.5
# CITATION: orderflow_setups_spec.md-s1
S1_TARGET_ATR: float = 2.0
# CITATION: orderflow_setups_spec.md-s1
S1_TIME_STOP_BARS: int = 16

# S2 FVG retrace into an LVN.
# CITATION: orderflow_setups_spec.md-s2
S2_MAX_FVG_AGE: int = 24
# CITATION: orderflow_setups_spec.md-s2
S2_LVN_TOL_TICKS: float = 20.0
# CITATION: orderflow_setups_spec.md-s2
S2_STOP_ATR: float = 0.75
# CITATION: orderflow_setups_spec.md-s2
S2_TARGET_ATR: float = 1.5
# CITATION: orderflow_setups_spec.md-s2
S2_TIME_STOP_BARS: int = 24

# S3 order block on an HVN.
# CITATION: orderflow_setups_spec.md-s3
S3_MAX_OB_AGE: int = 48
# CITATION: orderflow_setups_spec.md-s3
S3_HVN_TOL_TICKS: float = 20.0
# CITATION: orderflow_setups_spec.md-s3
S3_STOP_ATR: float = 0.5
# CITATION: orderflow_setups_spec.md-s3
S3_TARGET_ATR: float = 2.0
# CITATION: orderflow_setups_spec.md-s3
S3_TIME_STOP_BARS: int = 32

# S4 breakout plus acceptance, entered on the first pullback.
# CITATION: orderflow_setups_spec.md-s4
S4_ACCEPT_WINDOW: int = 8
# CITATION: orderflow_setups_spec.md-s4
S4_ACCEPT_SHARE: float = 0.60
# CITATION: orderflow_setups_spec.md-s4
S4_STOP_ATR: float = 1.0
# CITATION: orderflow_setups_spec.md-s4
S4_TARGET_ATR: float = 2.5
# CITATION: orderflow_setups_spec.md-s4
S4_TIME_STOP_BARS: int = 48

# S5a VWAP trend.
# CITATION: orderflow_setups_spec.md-s5a
S5A_TREND_BARS: int = 4
# CITATION: orderflow_setups_spec.md-s5a
S5A_PULLBACK_ATR: float = 0.25
# CITATION: orderflow_setups_spec.md-s5a
S5A_MIN_SESSION_BAR: int = 8
# CITATION: orderflow_setups_spec.md-s5a
S5A_STOP_ATR: float = 1.0
# CITATION: orderflow_setups_spec.md-s5a
S5A_TARGET_ATR: float = 2.0
# CITATION: orderflow_setups_spec.md-s5a
S5A_TIME_STOP_BARS: int = 24

# S5b VWAP 2-sigma reversion.
# CITATION: orderflow_setups_spec.md-s5b
S5B_REJECT_FRAC: float = 0.25
# CITATION: orderflow_setups_spec.md-s5b
S5B_MIN_SESSION_BAR: int = 8
# CITATION: orderflow_setups_spec.md-s5b
S5B_STOP_ATR: float = 0.75
# CITATION: orderflow_setups_spec.md-s5b
S5B_TARGET_ATR: float = 1.5
# CITATION: orderflow_setups_spec.md-s5b
S5B_TIME_STOP_BARS: int = 16


class _OrderFlowSetup(BaseStrategy):
    """Shared machinery: one position at a time, explicit risk sizing,
    a real time stop, filter F, and a shadow of the simulator's exits.

    Subclasses implement :meth:`_entry`, returning
    ``(direction, stop_price, target_price)`` or ``None``.
    """

    #: Set by subclasses.
    time_stop_bars: int = 0
    #: When True the setup also closes at the session boundary (S5a/S5b).
    exit_on_session_change: bool = False

    def __init__(
        self,
        symbol: str,
        timeframe: str,
        *,
        use_filter_f: bool = False,
        pot_usdt: float = DEFAULT_POT_USDT,
        name: Optional[str] = None,
    ):
        super().__init__(
            name=name or type(self).__name__, symbol=symbol, timeframe=timeframe
        )
        self.use_filter_f = bool(use_filter_f)
        self.pot_usdt = float(pot_usdt)

        # Armed-but-not-yet-sent setup: detected on bar t, ORDER SENT on
        # bar t+1. See the class docstring's "one-bar delay" note.
        self._armed: Optional[tuple[str, float, float]] = None
        # Shadow position state.
        self._pending_dir: Optional[str] = None
        self._pending_stop: float = float("nan")
        self._pending_target: float = float("nan")
        self._in_position: bool = False
        self._dir: Optional[str] = None
        self._entry_price: float = float("nan")
        self._stop: float = float("nan")
        self._target: float = float("nan")
        self._bars_held: int = 0
        self._entry_session: Optional[int] = None

        # Diagnostics surfaced on the trial row.
        self.n_signals: int = 0
        self.n_notional_capped: int = 0
        self.n_time_stops: int = 0
        self.n_filter_f_blocked: int = 0

    # ── shadow bookkeeping ──────────────────────────────────────────────

    def _settle_pending(self, row: pd.Series) -> None:
        """A BUY emitted last bar has filled; adopt the shadow position.

        The fill price is the simulator's business and is never used here —
        the shadow's exits are absolute stop/target LEVELS, and its only
        other job is counting bars held. `_entry_price` is recorded for
        diagnostics only.
        """
        if self._pending_dir is None:
            return
        self._in_position = True
        self._dir = self._pending_dir
        self._entry_price = float(row["close"])
        self._stop = self._pending_stop
        self._target = self._pending_target
        self._bars_held = 0
        self._entry_session = int(row.get("session_id_num", -1))
        self._pending_dir = None

    def _shadow_exits(self, row: pd.Series) -> None:
        """Mirror the simulator: stop against low/high FIRST, then target."""
        if not self._in_position:
            return
        hi, lo = float(row["high"]), float(row["low"])
        if self._dir == "long":
            if np.isfinite(self._stop) and lo <= self._stop:
                self._flatten()
                return
            if np.isfinite(self._target) and hi >= self._target:
                self._flatten()
                return
        else:
            if np.isfinite(self._stop) and hi >= self._stop:
                self._flatten()
                return
            if np.isfinite(self._target) and lo <= self._target:
                self._flatten()
                return
        self._bars_held += 1

    def _flatten(self) -> None:
        self._in_position = False
        self._dir = None
        self._bars_held = 0
        self._entry_session = None

    # ── sizing ──────────────────────────────────────────────────────────

    def _notional_usdt(self, entry: float, stop: float) -> float:
        """Notional to deploy so the stop costs RISK_PER_TRADE of the pot.

        Capped at the pot itself — the paper pot is unleveraged.
        """
        stop_frac = abs(entry - stop) / entry
        if not np.isfinite(stop_frac) or stop_frac <= 0:
            return 0.0
        raw = self.pot_usdt * RISK_PER_TRADE / stop_frac
        if raw > self.pot_usdt:
            self.n_notional_capped += 1
            return self.pot_usdt
        return raw

    # ── filter F ────────────────────────────────────────────────────────

    def _filter_f_allows(self, direction: str, row: pd.Series) -> bool:
        if not self.use_filter_f:
            return True
        t = int(row.get("trend_f", 0))
        ok = (t == 1) if direction == "long" else (t == -1)
        if not ok:
            self.n_filter_f_blocked += 1
        return ok

    # ── subclass hook ───────────────────────────────────────────────────

    def _entry(self, df: pd.DataFrame) -> Optional[tuple[str, float, float]]:
        raise NotImplementedError

    # ── main ────────────────────────────────────────────────────────────

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        self._tick_cooldown()
        row = df.iloc[-1]
        price = float(row["close"])

        self._settle_pending(row)
        self._shadow_exits(row)

        if len(df) < MIN_HISTORY_BARS:
            return self.hold(price, "warm-up")

        # Exit branch: time stop and session close. Both must fire whether
        # or not the trade is in profit, which is why they live here and
        # not in the simulator's max_hold_candles.
        if self._in_position:
            if self.exit_on_session_change and self._entry_session is not None:
                if int(row.get("session_id_num", -1)) != self._entry_session:
                    self._flatten()
                    return self.sell(
                        price, "session close", order_type="market",
                        is_short=(self._dir == "short"),
                    )
            if self.time_stop_bars and self._bars_held >= self.time_stop_bars:
                was_short = self._dir == "short"
                self._flatten()
                self.n_time_stops += 1
                return self.sell(
                    price, f"time stop {self.time_stop_bars} bars",
                    order_type="market", is_short=was_short,
                )
            return self.hold(price, "in position")

        if self._pending_dir is not None:
            return self.hold(price, "entry pending fill")

        # THE ONE-BAR DELAY. A setup detected on bar t is ARMED, and the
        # order is sent on bar t+1 using the stop/target computed from
        # bar t's information. The decision therefore uses only bars <= t
        # while the fill happens a bar later, which is the whole point of
        # a next-bar fill.
        #
        # Why not the engine's own `next_candle_fill=True`: that branch
        # (backtest/engine.py) bypasses `_apply_slippage` entirely and
        # hardcodes `next_open * (1.0 + self.slippage_market)`. It would
        # therefore ignore this lab's tick-denominated, direction-aware
        # slippage override AND apply `1.0 + slip` to a short entry, which
        # is a FAVOURABLE fill for a short (BK-0021). Arming here routes
        # every fill through code this lab controls.
        #
        # The cost is that the fill is the next bar's CLOSE rather than its
        # OPEN. That is strictly MORE conservative — a further 15 minutes
        # for the edge to decay before entry — and it is recorded as a
        # dated amendment in docs/orderflow_setups_spec.md section 5.
        if self._armed is not None:
            direction, stop, target = self._armed
            self._armed = None
        else:
            found = self._entry(df)
            if found is None:
                return self.hold(price, "no setup")
            self._armed = found
            return self.hold(price, "setup armed; order sent next bar")
        if not (np.isfinite(stop) and np.isfinite(target)):
            return self.hold(price, "stop/target not finite")
        if not self._filter_f_allows(direction, row):
            return self.hold(price, "filter F blocks")

        notional = self._notional_usdt(price, stop)
        if notional <= 0:
            return self.hold(price, "degenerate stop distance")

        # Exit-side cost realism, baked into the emitted levels because the
        # simulator fills a stop at EXACTLY the stop price and a target at
        # exactly the target price, with no slippage of its own.
        #
        #   stop  — a market order on trigger, so it fills ADVERSELY. The
        #           emitted level is pushed out by the slippage allowance, so
        #           the fill the simulator produces already carries it.
        #   target — a resting limit, so it does not slip; what it needs is
        #           the owner's "a limit fills only if price trades THROUGH
        #           it". Pushing the emitted level out by one tick is that
        #           requirement: price must trade a tick beyond the target
        #           before the fill is granted.
        tick = float(row.get("tick_size", 0.0) or 0.0)
        slip = SLIPPAGE_TICKS * tick
        if direction == "long":
            stop_emit, target_emit = stop - slip, target + tick
        else:
            stop_emit, target_emit = stop + slip, target - tick

        self._pending_dir = direction
        self._pending_stop = stop_emit
        self._pending_target = target_emit
        self.n_signals += 1

        return self.buy(
            price=price,
            reason=f"{self.name} {direction}",
            stop_loss=stop_emit,
            take_profit=target_emit,
            order_type="market",
            is_short=(direction == "short"),
            metadata={"amount_usdt": notional, "direction": direction},
        )


# ── S1 ──────────────────────────────────────────────────────────────────────

class OFSweepReclaimStrategy(_OrderFlowSetup):
    """S1 — sweep of the prior session's extreme, reclaimed, with a delta flip."""

    time_stop_bars = S1_TIME_STOP_BARS

    def _entry(self, df):
        row = df.iloc[-1]
        atr = float(row["atr"])
        if not np.isfinite(atr) or atr <= 0:
            return None
        look = df.iloc[-S1_SWEEP_LOOKBACK:]
        delta = df["delta"]

        if bool(look["sweep_dn"].any()):
            swept = look.index[look["sweep_dn"]][-1]
            pos = df.index.get_loc(swept)
            pre = float(delta.iloc[max(0, pos - S1_DELTA_WINDOW + 1): pos + 1].sum())
            lvl = float(row["prior_sess_low"])
            if (
                np.isfinite(lvl)
                and float(row["close"]) > lvl
                and float(row["delta"]) > 0
                and pre < 0
            ):
                extreme = float(look["low"].min())
                stop = extreme - S1_STOP_ATR * atr
                return "long", stop, float(row["close"]) + S1_TARGET_ATR * atr

        if bool(look["sweep_up"].any()):
            swept = look.index[look["sweep_up"]][-1]
            pos = df.index.get_loc(swept)
            pre = float(delta.iloc[max(0, pos - S1_DELTA_WINDOW + 1): pos + 1].sum())
            lvl = float(row["prior_sess_high"])
            if (
                np.isfinite(lvl)
                and float(row["close"]) < lvl
                and float(row["delta"]) < 0
                and pre > 0
            ):
                extreme = float(look["high"].max())
                stop = extreme + S1_STOP_ATR * atr
                return "short", stop, float(row["close"]) - S1_TARGET_ATR * atr
        return None


# ── S2 ──────────────────────────────────────────────────────────────────────

class OFFvgLvnStrategy(_OrderFlowSetup):
    """S2 — retrace into an unfilled fair value gap sitting on an LVN."""

    time_stop_bars = S2_TIME_STOP_BARS

    def _entry(self, df):
        row = df.iloc[-1]
        atr = float(row["atr"])
        if not np.isfinite(atr) or atr <= 0:
            return None
        age = int(row["fvg_age"])
        if age < 1 or age > S2_MAX_FVG_AGE:
            return None
        d_lvn = float(row["dist_lvn_ticks"])
        if not np.isfinite(d_lvn) or abs(d_lvn) > S2_LVN_TOL_TICKS:
            return None

        g_lo, g_hi = float(row["fvg_lo"]), float(row["fvg_hi"])
        close = float(row["close"])
        if int(row["fvg_dir"]) == 1:
            if float(row["low"]) <= g_hi and close > g_lo:
                return "long", g_lo - S2_STOP_ATR * atr, close + S2_TARGET_ATR * atr
        elif int(row["fvg_dir"]) == -1:
            if float(row["high"]) >= g_lo and close < g_hi:
                return "short", g_hi + S2_STOP_ATR * atr, close - S2_TARGET_ATR * atr
        return None


# ── S3 ──────────────────────────────────────────────────────────────────────

class OFOrderBlockHvnStrategy(_OrderFlowSetup):
    """S3 — return to an order block that coincides with an HVN."""

    time_stop_bars = S3_TIME_STOP_BARS

    def _entry(self, df):
        row = df.iloc[-1]
        atr = float(row["atr"])
        if not np.isfinite(atr) or atr <= 0:
            return None
        age = int(row["ob_age"])
        if age < 1 or age > S3_MAX_OB_AGE:
            return None
        d_hvn = float(row["dist_hvn_ticks"])
        if not np.isfinite(d_hvn) or abs(d_hvn) > S3_HVN_TOL_TICKS:
            return None

        b_lo, b_hi = float(row["ob_lo"]), float(row["ob_hi"])
        close = float(row["close"])
        cds = float(row["cum_delta_session"])
        if int(row["ob_dir"]) == 1 and cds > 0:
            if float(row["low"]) <= b_hi:
                return "long", b_lo - S3_STOP_ATR * atr, close + S3_TARGET_ATR * atr
        elif int(row["ob_dir"]) == -1 and cds < 0:
            if float(row["high"]) >= b_lo:
                return "short", b_hi + S3_STOP_ATR * atr, close - S3_TARGET_ATR * atr
        return None


# ── S4 ──────────────────────────────────────────────────────────────────────

class OFBreakoutAcceptanceStrategy(_OrderFlowSetup):
    """S4 — value-area breakout with acceptance, entered on the first pullback."""

    time_stop_bars = S4_TIME_STOP_BARS

    def _entry(self, df):
        row = df.iloc[-1]
        atr = float(row["atr"])
        if not np.isfinite(atr) or atr <= 0:
            return None
        win = df.iloc[-S4_ACCEPT_WINDOW:]
        vah, val = float(row["prior_vah"]), float(row["prior_val"])
        close = float(row["close"])

        acc_up = float(row["accept_above_frac"])
        if (
            np.isfinite(vah) and np.isfinite(acc_up)
            and acc_up >= S4_ACCEPT_SHARE
            and bool((win["close"] > vah).any())
            and float(row["low"]) <= vah
            and close > vah
        ):
            return "long", vah - S4_STOP_ATR * atr, close + S4_TARGET_ATR * atr

        acc_dn = float(row["accept_below_frac"])
        if (
            np.isfinite(val) and np.isfinite(acc_dn)
            and acc_dn >= S4_ACCEPT_SHARE
            and bool((win["close"] < val).any())
            and float(row["high"]) >= val
            and close < val
        ):
            return "short", val + S4_STOP_ATR * atr, close - S4_TARGET_ATR * atr
        return None


# ── S5a ─────────────────────────────────────────────────────────────────────

class OFVwapTrendStrategy(_OrderFlowSetup):
    """S5a — pullback to the developing session VWAP in the session's direction."""

    time_stop_bars = S5A_TIME_STOP_BARS
    exit_on_session_change = True

    def _entry(self, df):
        row = df.iloc[-1]
        atr = float(row["atr"])
        if not np.isfinite(atr) or atr <= 0:
            return None
        if int(row["session_bar_n"]) < S5A_MIN_SESSION_BAR:
            return None
        vwap = float(row["vwap"])
        if not np.isfinite(vwap):
            return None
        prev = df.iloc[-(S5A_TREND_BARS + 1):-1]
        close = float(row["close"])
        cds = float(row["cum_delta_session"])

        if (
            close > vwap
            and bool((prev["close"] > prev["vwap"]).all())
            and float(row["low"]) <= vwap + S5A_PULLBACK_ATR * atr
            and cds > 0
        ):
            return "long", vwap - S5A_STOP_ATR * atr, close + S5A_TARGET_ATR * atr

        if (
            close < vwap
            and bool((prev["close"] < prev["vwap"]).all())
            and float(row["high"]) >= vwap - S5A_PULLBACK_ATR * atr
            and cds < 0
        ):
            return "short", vwap + S5A_STOP_ATR * atr, close - S5A_TARGET_ATR * atr
        return None


# ── S5b ─────────────────────────────────────────────────────────────────────

class OFVwapReversionStrategy(_OrderFlowSetup):
    """S5b — rejected probe of the session VWAP's 2-sigma band."""

    time_stop_bars = S5B_TIME_STOP_BARS
    exit_on_session_change = True

    def _entry(self, df):
        row = df.iloc[-1]
        atr = float(row["atr"])
        if not np.isfinite(atr) or atr <= 0:
            return None
        if int(row["session_bar_n"]) < S5B_MIN_SESSION_BAR:
            return None
        vwap = float(row["vwap"])
        up2, dn2 = float(row["vwap_up2"]), float(row["vwap_dn2"])
        hi, lo, close = float(row["high"]), float(row["low"]), float(row["close"])
        rng = hi - lo
        if not (np.isfinite(vwap) and np.isfinite(up2) and rng > 0):
            return None

        if lo <= dn2 and close > lo + S5B_REJECT_FRAC * rng and float(row["delta"]) > 0:
            target = min(vwap, close + S5B_TARGET_ATR * atr)
            return "long", dn2 - S5B_STOP_ATR * atr, target

        if hi >= up2 and close < hi - S5B_REJECT_FRAC * rng and float(row["delta"]) < 0:
            target = max(vwap, close - S5B_TARGET_ATR * atr)
            return "short", up2 + S5B_STOP_ATR * atr, target
        return None


# strategy_id -> (class, use_filter_f)
SETUP_REGISTRY: dict[str, tuple] = {
    "OFSweepReclaim": (OFSweepReclaimStrategy, False),
    "OFSweepReclaimF": (OFSweepReclaimStrategy, True),
    "OFFvgLvn": (OFFvgLvnStrategy, False),
    "OFFvgLvnF": (OFFvgLvnStrategy, True),
    "OFOrderBlockHvn": (OFOrderBlockHvnStrategy, False),
    "OFOrderBlockHvnF": (OFOrderBlockHvnStrategy, True),
    "OFBreakoutAcceptance": (OFBreakoutAcceptanceStrategy, False),
    "OFBreakoutAcceptanceF": (OFBreakoutAcceptanceStrategy, True),
    "OFVwapTrend": (OFVwapTrendStrategy, False),
    "OFVwapTrendF": (OFVwapTrendStrategy, True),
    "OFVwapReversion": (OFVwapReversionStrategy, False),
    "OFVwapReversionF": (OFVwapReversionStrategy, True),
}

SETUP_PARAMS: dict[str, dict] = {
    "OFSweepReclaim": {
        "sweep_lookback": S1_SWEEP_LOOKBACK, "delta_window": S1_DELTA_WINDOW,
        "stop_atr": S1_STOP_ATR, "target_atr": S1_TARGET_ATR,
        "time_stop_bars": S1_TIME_STOP_BARS,
    },
    "OFFvgLvn": {
        "max_fvg_age": S2_MAX_FVG_AGE, "lvn_tol_ticks": S2_LVN_TOL_TICKS,
        "stop_atr": S2_STOP_ATR, "target_atr": S2_TARGET_ATR,
        "time_stop_bars": S2_TIME_STOP_BARS,
    },
    "OFOrderBlockHvn": {
        "max_ob_age": S3_MAX_OB_AGE, "hvn_tol_ticks": S3_HVN_TOL_TICKS,
        "stop_atr": S3_STOP_ATR, "target_atr": S3_TARGET_ATR,
        "time_stop_bars": S3_TIME_STOP_BARS,
    },
    "OFBreakoutAcceptance": {
        "accept_window": S4_ACCEPT_WINDOW, "accept_share": S4_ACCEPT_SHARE,
        "stop_atr": S4_STOP_ATR, "target_atr": S4_TARGET_ATR,
        "time_stop_bars": S4_TIME_STOP_BARS,
    },
    "OFVwapTrend": {
        "trend_bars": S5A_TREND_BARS, "pullback_atr": S5A_PULLBACK_ATR,
        "min_session_bar": S5A_MIN_SESSION_BAR, "stop_atr": S5A_STOP_ATR,
        "target_atr": S5A_TARGET_ATR, "time_stop_bars": S5A_TIME_STOP_BARS,
    },
    "OFVwapReversion": {
        "reject_frac": S5B_REJECT_FRAC, "min_session_bar": S5B_MIN_SESSION_BAR,
        "stop_atr": S5B_STOP_ATR, "target_atr": S5B_TARGET_ATR,
        "time_stop_bars": S5B_TIME_STOP_BARS,
    },
}
SETUP_PARAMS.update({f"{k}F": dict(v) for k, v in SETUP_PARAMS.items()})
for _k in SETUP_PARAMS:
    SETUP_PARAMS[_k]["risk_per_trade"] = RISK_PER_TRADE
    SETUP_PARAMS[_k]["use_filter_f"] = _k.endswith("F")
