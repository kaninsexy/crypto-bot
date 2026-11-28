"""Perpetual funding, charged per settlement actually crossed.

Funding is the cost term that distinguishes a perpetual from a dated
future, and it is the one part of the order-flow lab's cost model that a
fee multiplier cannot stand in for: it depends on how long a position is
held and on which settlements fall inside that window.

Design note — why this is a post-process rather than a simulator fee
--------------------------------------------------------------------
`paper_trading.simulator` charges a fee as a FRACTION OF NOTIONAL at
fill time.  Funding is neither: it is a cash flow at a timestamp, whose
sign depends on the position's direction and whose count depends on the
holding period.  Expressing it as an entry/exit fee would be a fudge
whose error grows with holding time — exactly the trades where funding
matters most.

So funding is applied to the realised trade list and to the equity
curve, after the engine has run, using the settlement stamps the archive
actually publishes.  This is exact, and it leaves every shared harness
module untouched.

It depends on `TradeRecord.exit_time` being the BAR timestamp rather
than wall-clock.  That was BK-0007, and on the backtest path it is now
fixed (`backtest/engine.py` threads `candle_time` into
`tick_ohlcv_candle`); `assert_trade_times_are_bar_times` below refuses
to charge funding against a trade list that still looks wall-clock, so
this module cannot silently produce plausible nonsense if that
regresses.

Sign convention
---------------
A POSITIVE funding rate means longs pay shorts.  So for one settlement:

    cash_flow = -direction * rate * notional

with ``direction = +1`` for a long and ``-1`` for a short.  A long with a
positive rate therefore loses money, which is the right way round.

Cadence
-------
`funding_interval_hours` is NOT assumed to be 8: five UM symbols ran a
2-hour interval and four ran 4-hour at some point in 2020-2026 (BK-0004,
`docs/data_defects_binance_um.md` D5).  Because this module reads the
PUBLISHED settlement stamps rather than generating them on a cadence,
the interval never enters the arithmetic — it is carried through only so
the report can state what the data said.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

import numpy as np
import pandas as pd

FUNDING_CACHE_DIR: Path = Path("backtest/cache/binance_um/funding")


@dataclass(frozen=True)
class FundingSeries:
    """Published funding settlements for one symbol."""
    symbol: str
    rates: pd.Series                 # index = settlement ts (UTC), value = rate
    interval_hours: pd.Series        # index = settlement ts, value = hours

    @property
    def intervals_seen(self) -> tuple[float, ...]:
        vals = pd.unique(self.interval_hours.dropna().to_numpy())
        return tuple(sorted(float(v) for v in vals))


def load_funding(
    symbol: str, *, cache_dir: Path = FUNDING_CACHE_DIR
) -> FundingSeries:
    """Load one symbol's published funding settlements.

    Reads the parquet written by `scripts/prefetch_binance_um.py`.
    Settlement stamps carry millisecond jitter, so they are floored to
    the hour before use — the same normalisation
    `backtest/holdout.py::_load_binance_um_df` applies.
    """
    sym = symbol.replace("/", "").upper()
    path = Path(cache_dir) / f"{sym}.parquet"
    if not path.exists():
        raise FileNotFoundError(
            f"No funding cache for {sym} at {path}. Populate it with "
            "`python scripts/prefetch_binance_um.py --symbols "
            f"{sym} --funding --no-metrics` first."
        )
    df = pd.read_parquet(path)
    idx = pd.DatetimeIndex(df.index).floor("h")
    df = df.set_axis(idx).sort_index()
    df = df[~df.index.duplicated(keep="last")]
    rates = df["last_funding_rate"].astype(float)
    if "funding_interval_hours" in df.columns:
        iv = df["funding_interval_hours"].astype(float)
    else:
        iv = pd.Series(np.nan, index=df.index)
    return FundingSeries(symbol=sym, rates=rates, interval_hours=iv)


def assert_trade_times_are_bar_times(
    trades: Sequence, index: pd.DatetimeIndex, *, tolerance: float = 0.02
) -> None:
    """Refuse to charge funding against wall-clock trade timestamps.

    Checks that exit timestamps fall inside the data's own time span. A
    wall-clock fallback (`datetime.now()`) lands in the present, far
    outside a 2020-2023 dev window, so this catches a BK-0007 regression
    loudly instead of charging funding at rates that do not exist and
    quietly returning zero.

    ``tolerance`` is the share of trades allowed to sit outside the span
    before this raises; it is not zero only because a trade can exit on
    the final bar.
    """
    if not trades:
        return
    lo, hi = index[0], index[-1]
    bad = 0
    for t in trades:
        for ts in (getattr(t, "entry_time", None), getattr(t, "exit_time", None)):
            if ts is None:
                continue
            ts = pd.Timestamp(ts)
            if ts.tz is None:
                ts = ts.tz_localize("UTC")
            if ts < lo or ts > hi + pd.Timedelta(days=1):
                bad += 1
                break
    frac = bad / len(trades)
    if frac > tolerance:
        raise AssertionError(
            f"{bad}/{len(trades)} trades have timestamps outside the data "
            f"span {lo}..{hi}. This is the BK-0007 wall-clock fallback: "
            "TradeRecord times are not bar times, so funding cannot be "
            "charged. Check that backtest/engine.py still passes "
            "candle_time into sim.tick_ohlcv_candle."
        )


def _direction(trade) -> int:
    side = str(getattr(trade, "side", "long")).lower()
    return -1 if side.startswith("short") else 1


def funding_per_trade(
    trades: Sequence, funding: FundingSeries, *, multiplier: float = 1.0
) -> np.ndarray:
    """Funding cash flow for each trade (negative = paid out).

    For each settlement in ``(entry_time, exit_time]`` the position pays
    ``direction * rate * notional``; the returned value is the signed
    CASH FLOW, so a long paying funding gets a negative number.
    """
    out = np.zeros(len(trades), dtype=float)
    if len(trades) == 0 or funding.rates.empty:
        return out
    stamps = funding.rates.index
    vals = funding.rates.to_numpy()
    for i, t in enumerate(trades):
        e = pd.Timestamp(t.entry_time)
        x = pd.Timestamp(t.exit_time)
        if e.tz is None:
            e = e.tz_localize("UTC")
        if x.tz is None:
            x = x.tz_localize("UTC")
        if x < e:
            continue
        lo = stamps.searchsorted(e, side="right")
        hi = stamps.searchsorted(x, side="right")
        if hi <= lo:
            continue
        notional = float(t.quantity) * float(t.entry_price)
        out[i] = -_direction(t) * float(vals[lo:hi].sum()) * notional * multiplier
    return out


def funding_cash_flows(
    trades: Sequence, funding: FundingSeries, *, multiplier: float = 1.0
) -> pd.Series:
    """Per-settlement funding cash flows, indexed by settlement time."""
    rows: dict[pd.Timestamp, float] = {}
    if funding.rates.empty:
        return pd.Series(dtype=float)
    stamps = funding.rates.index
    vals = funding.rates.to_numpy()
    for t in trades:
        e = pd.Timestamp(t.entry_time)
        x = pd.Timestamp(t.exit_time)
        if e.tz is None:
            e = e.tz_localize("UTC")
        if x.tz is None:
            x = x.tz_localize("UTC")
        if x < e:
            continue
        lo = stamps.searchsorted(e, side="right")
        hi = stamps.searchsorted(x, side="right")
        if hi <= lo:
            continue
        notional = float(t.quantity) * float(t.entry_price)
        d = _direction(t)
        for k in range(lo, hi):
            flow = -d * float(vals[k]) * notional * multiplier
            rows[stamps[k]] = rows.get(stamps[k], 0.0) + flow
    if not rows:
        return pd.Series(dtype=float)
    s = pd.Series(rows).sort_index()
    s.index = pd.DatetimeIndex(s.index)
    return s


class FundingHook:
    """A callable for ``paper_trading.simulator.FUNDING_HOOK``.

    Charges, at each closing fill, the funding cash flow for every
    settlement in ``(position.entry_time, exit_ts]``.  Installing this
    rather than post-processing the equity curve is what puts funding
    inside the CPCV blocks as well as the headline run: the simulator's
    module global is read at fill time, so it reaches the engines
    ``backtest.cpcv`` builds internally.

    It carries its own BK-0007 tripwire.  If a position's holding window
    exceeds ``max_hold_days`` the timestamps are not bar times — the
    wall-clock fallback would make every window span years — so the flow
    is refused, counted, and :meth:`assert_clean` raises afterwards.
    Returning a huge funding number instead would look like a result.
    """

    def __init__(
        self,
        funding: FundingSeries,
        *,
        multiplier: float = 1.0,
        max_hold_days: float = 30.0,
    ):
        self.funding = funding
        self.multiplier = float(multiplier)
        self.max_hold_days = float(max_hold_days)
        self._stamps = funding.rates.index
        self._vals = funding.rates.to_numpy()
        self.n_charged: int = 0
        self.n_settlements: int = 0
        self.total_funding: float = 0.0
        self.n_anomalous: int = 0

    def __call__(self, position, exit_ts, exit_price) -> float:
        if len(self._stamps) == 0:
            return 0.0
        e = pd.Timestamp(position.entry_time)
        x = pd.Timestamp(exit_ts)
        if e.tz is None:
            e = e.tz_localize("UTC")
        if x.tz is None:
            x = x.tz_localize("UTC")
        if x < e:
            return 0.0
        if (x - e) > pd.Timedelta(days=self.max_hold_days):
            self.n_anomalous += 1
            return 0.0

        lo = self._stamps.searchsorted(e, side="right")
        hi = self._stamps.searchsorted(x, side="right")
        if hi <= lo:
            return 0.0
        notional = float(position.quantity) * float(position.avg_entry_price)
        d = -1 if bool(getattr(position, "is_short", False)) else 1
        flow = -d * float(self._vals[lo:hi].sum()) * notional * self.multiplier
        self.n_charged += 1
        self.n_settlements += int(hi - lo)
        self.total_funding += flow
        return flow

    def assert_clean(self) -> None:
        if self.n_anomalous:
            raise AssertionError(
                f"{self.n_anomalous} position(s) had a holding window longer "
                f"than {self.max_hold_days} days, so their timestamps are not "
                "bar times. This is the BK-0007 wall-clock fallback; funding "
                "was NOT charged for them. Check that backtest/engine.py still "
                "passes candle_time into sim.tick_ohlcv_candle."
            )

    @property
    def stats(self) -> dict:
        return {
            "trades_charged": self.n_charged,
            "settlements_crossed": self.n_settlements,
            "total_funding_usdt": self.total_funding,
            "anomalous_windows": self.n_anomalous,
            "multiplier": self.multiplier,
            "intervals_seen_hours": list(self.funding.intervals_seen),
        }


def apply_funding_to_equity(
    equity: pd.Series,
    trades: Sequence,
    funding: FundingSeries,
    *,
    multiplier: float = 1.0,
) -> tuple[pd.Series, np.ndarray]:
    """Return ``(funding-adjusted equity curve, per-trade funding)``.

    The cash flows are accumulated onto the equity curve at the first bar
    at or after each settlement, so the adjusted curve's drawdown and
    Sharpe both reflect funding at the time it was actually charged
    rather than smeared over the run.
    """
    per_trade = funding_per_trade(trades, funding, multiplier=multiplier)
    flows = funding_cash_flows(trades, funding, multiplier=multiplier)
    if flows.empty or equity.empty:
        return equity.copy(), per_trade

    idx = equity.index
    pos = idx.searchsorted(flows.index, side="left")
    acc = np.zeros(len(idx), dtype=float)
    for p, v in zip(pos, flows.to_numpy()):
        if p < len(idx):
            acc[p] += v
    adjusted = equity.to_numpy(dtype=float) + np.cumsum(acc)
    return pd.Series(adjusted, index=idx, name=equity.name), per_trade
