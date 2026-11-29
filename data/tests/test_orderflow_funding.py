"""Tests for per-settlement perpetual funding.

The sign convention and the settlement-window arithmetic are the two
things that can be silently wrong here, so both are pinned against
hand-computed numbers rather than against the implementation's own
output.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from data.orderflow_funding import (
    FundingSeries,
    apply_funding_to_equity,
    assert_trade_times_are_bar_times,
    funding_cash_flows,
    funding_per_trade,
)


@dataclass
class FakeTrade:
    side: str
    quantity: float
    entry_price: float
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp


def _funding(rates: dict[str, float], interval: float = 8.0) -> FundingSeries:
    idx = pd.DatetimeIndex([pd.Timestamp(k, tz="UTC") for k in rates])
    return FundingSeries(
        symbol="BTCUSDT",
        rates=pd.Series(list(rates.values()), index=idx, dtype=float),
        interval_hours=pd.Series(interval, index=idx, dtype=float),
    )


RATES = _funding(
    {
        "2021-01-01 00:00": 0.0001,
        "2021-01-01 08:00": 0.0001,
        "2021-01-01 16:00": 0.0001,
        "2021-01-02 00:00": -0.0002,
    }
)


def test_long_pays_when_the_rate_is_positive():
    # Held 01:00 -> 17:00, so it crosses the 08:00 and 16:00 settlements
    # (two of them, not three: the 00:00 one is before entry).
    t = FakeTrade(
        "long", 1.0, 10_000.0,
        pd.Timestamp("2021-01-01 01:00", tz="UTC"),
        pd.Timestamp("2021-01-01 17:00", tz="UTC"),
    )
    got = funding_per_trade([t], RATES)[0]
    assert got == pytest.approx(-(2 * 0.0001 * 10_000.0))  # -2.0, a cost


def test_short_receives_when_the_rate_is_positive():
    t = FakeTrade(
        "short", 1.0, 10_000.0,
        pd.Timestamp("2021-01-01 01:00", tz="UTC"),
        pd.Timestamp("2021-01-01 17:00", tz="UTC"),
    )
    got = funding_per_trade([t], RATES)[0]
    assert got == pytest.approx(+(2 * 0.0001 * 10_000.0))  # +2.0, a receipt


def test_long_receives_when_the_rate_is_negative():
    t = FakeTrade(
        "long", 2.0, 10_000.0,
        pd.Timestamp("2021-01-01 20:00", tz="UTC"),
        pd.Timestamp("2021-01-02 04:00", tz="UTC"),
    )
    got = funding_per_trade([t], RATES)[0]
    assert got == pytest.approx(+(0.0002 * 20_000.0))  # +4.0


def test_a_trade_crossing_no_settlement_pays_nothing():
    t = FakeTrade(
        "long", 1.0, 10_000.0,
        pd.Timestamp("2021-01-01 09:00", tz="UTC"),
        pd.Timestamp("2021-01-01 15:00", tz="UTC"),
    )
    assert funding_per_trade([t], RATES)[0] == 0.0


def test_settlement_exactly_at_entry_is_not_charged_and_at_exit_is():
    """Window is (entry, exit] — half-open at the entry end.

    A position opened AT a settlement has not held through it; a position
    closed at one has. Getting this backwards would mis-charge every
    trade that happens to align with the 8-hour grid, which on a
    15-minute bar series is a systematic bias rather than a rounding one.
    """
    at_entry = FakeTrade(
        "long", 1.0, 10_000.0,
        pd.Timestamp("2021-01-01 08:00", tz="UTC"),
        pd.Timestamp("2021-01-01 12:00", tz="UTC"),
    )
    assert funding_per_trade([at_entry], RATES)[0] == 0.0

    at_exit = FakeTrade(
        "long", 1.0, 10_000.0,
        pd.Timestamp("2021-01-01 04:00", tz="UTC"),
        pd.Timestamp("2021-01-01 08:00", tz="UTC"),
    )
    assert funding_per_trade([at_exit], RATES)[0] == pytest.approx(-1.0)


def test_multiplier_scales_funding():
    t = FakeTrade(
        "long", 1.0, 10_000.0,
        pd.Timestamp("2021-01-01 01:00", tz="UTC"),
        pd.Timestamp("2021-01-01 17:00", tz="UTC"),
    )
    a = funding_per_trade([t], RATES, multiplier=1.0)[0]
    b = funding_per_trade([t], RATES, multiplier=2.0)[0]
    assert b == pytest.approx(2 * a)


def test_cash_flows_land_on_their_settlement_stamps():
    t = FakeTrade(
        "long", 1.0, 10_000.0,
        pd.Timestamp("2021-01-01 01:00", tz="UTC"),
        pd.Timestamp("2021-01-01 17:00", tz="UTC"),
    )
    flows = funding_cash_flows([t], RATES)
    assert list(flows.index) == [
        pd.Timestamp("2021-01-01 08:00", tz="UTC"),
        pd.Timestamp("2021-01-01 16:00", tz="UTC"),
    ]
    assert flows.sum() == pytest.approx(-2.0)


def test_equity_adjustment_is_cumulative_and_timed():
    idx = pd.date_range("2021-01-01", periods=96, freq="15min", tz="UTC")
    eq = pd.Series(10_000.0, index=idx)
    t = FakeTrade(
        "long", 1.0, 10_000.0,
        pd.Timestamp("2021-01-01 01:00", tz="UTC"),
        pd.Timestamp("2021-01-01 17:00", tz="UTC"),
    )
    adj, per_trade = apply_funding_to_equity(eq, [t], RATES)
    assert per_trade[0] == pytest.approx(-2.0)
    # Before the first settlement: untouched.
    assert adj.loc[pd.Timestamp("2021-01-01 07:45", tz="UTC")] == pytest.approx(10_000.0)
    # After the first: down 1.0. After the second: down 2.0.
    assert adj.loc[pd.Timestamp("2021-01-01 08:00", tz="UTC")] == pytest.approx(9_999.0)
    assert adj.iloc[-1] == pytest.approx(9_998.0)


def test_no_funding_series_leaves_equity_untouched():
    idx = pd.date_range("2021-01-01", periods=10, freq="15min", tz="UTC")
    eq = pd.Series(10_000.0, index=idx)
    empty = FundingSeries("BTCUSDT", pd.Series(dtype=float), pd.Series(dtype=float))
    adj, per_trade = apply_funding_to_equity(eq, [], empty)
    assert adj.equals(eq)
    assert per_trade.size == 0


# ── the BK-0007 guard must be able to fire ──────────────────────────────────

def test_wall_clock_trade_times_are_refused():
    """A trade list still carrying datetime.now() timestamps must raise.

    This is the guard that stops this module from charging funding at
    rates that do not exist for the window and quietly returning zero —
    which would look exactly like "funding was immaterial".
    """
    idx = pd.date_range("2021-01-01", periods=100, freq="15min", tz="UTC")
    now = pd.Timestamp(datetime.now(timezone.utc))
    trades = [
        FakeTrade("long", 1.0, 10_000.0, idx[0], now) for _ in range(10)
    ]
    with pytest.raises(AssertionError, match="BK-0007"):
        assert_trade_times_are_bar_times(trades, idx)


def test_bar_time_trade_list_passes_the_guard():
    idx = pd.date_range("2021-01-01", periods=100, freq="15min", tz="UTC")
    trades = [FakeTrade("long", 1.0, 10_000.0, idx[3], idx[30])]
    assert_trade_times_are_bar_times(trades, idx)  # must not raise


def test_intervals_seen_reports_non_eight_hour_cadence():
    """BK-0004 / defect D5: the interval is not always 8 hours, and the
    series must be able to say so rather than the code assuming 8."""
    f = _funding({"2021-01-01 00:00": 0.0001, "2021-01-01 04:00": 0.0001},
                 interval=4.0)
    assert f.intervals_seen == (4.0,)


# ── TradeCostHook: slippage in ticks, both legs, always adverse ─────────────

class FakePosition:
    def __init__(self, qty, entry_price, entry_time, is_short=False):
        self.quantity = qty
        self.avg_entry_price = entry_price
        self.entry_time = entry_time
        self.is_short = is_short


def test_hook_charges_tick_slippage_on_both_legs():
    from data.orderflow_funding import TradeCostHook

    hook = TradeCostHook(_funding({}), slippage_ticks=1.5, tick_size=0.1)
    pos = FakePosition(2.0, 50_000.0, pd.Timestamp("2021-06-01 09:00", tz="UTC"))
    got = hook(pos, pd.Timestamp("2021-06-01 10:00", tz="UTC"), 50_100.0)
    # 2 legs x 1.5 ticks x $0.10 x 2.0 units = $0.60, as a COST.
    assert got == pytest.approx(-0.60)
    assert hook.stats["total_slippage_usdt"] == pytest.approx(-0.60)


def test_hook_slippage_is_adverse_for_shorts_too():
    """The engine's fractional slippage is direction-blind and hands a short
    a FAVOURABLE fill (BK-0021). An absolute tick charge cannot: it is a
    cost whichever way the trade points."""
    from data.orderflow_funding import TradeCostHook

    hook = TradeCostHook(_funding({}), slippage_ticks=1.5, tick_size=0.1)
    t = pd.Timestamp("2021-06-01 01:00", tz="UTC")
    long_pos = FakePosition(1.0, 50_000.0, pd.Timestamp("2021-06-01", tz="UTC"))
    short_pos = FakePosition(
        1.0, 50_000.0, pd.Timestamp("2021-06-01", tz="UTC"), is_short=True
    )
    a = hook(long_pos, t, 50_100.0)
    b = hook(short_pos, t, 49_900.0)
    assert a < 0 and b < 0
    assert a == pytest.approx(b)


def test_hook_combines_funding_and_slippage():
    from data.orderflow_funding import TradeCostHook

    hook = TradeCostHook(RATES, slippage_ticks=1.5, tick_size=0.1)
    pos = FakePosition(1.0, 10_000.0, pd.Timestamp("2021-01-01 01:00", tz="UTC"))
    got = hook(pos, pd.Timestamp("2021-01-01 17:00", tz="UTC"), 10_000.0)
    # funding -2.00 (two settlements crossed) + slippage -0.30
    assert got == pytest.approx(-2.30)


def test_hook_slippage_scales_with_the_cost_multiplier():
    """The 2x stress case must make slippage strictly worse, not just fees."""
    from data.orderflow_funding import TradeCostHook

    pos = FakePosition(1.0, 50_000.0, pd.Timestamp("2021-06-01", tz="UTC"))
    t = pd.Timestamp("2021-06-01 01:00", tz="UTC")
    a = TradeCostHook(_funding({}), slippage_ticks=1.5, tick_size=0.1,
                      multiplier=1.0)(pos, t, 50_000.0)
    b = TradeCostHook(_funding({}), slippage_ticks=1.5, tick_size=0.1,
                      multiplier=2.0)(pos, t, 50_000.0)
    assert b == pytest.approx(2.0 * a)
    assert b < a < 0
