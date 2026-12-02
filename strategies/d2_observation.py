"""OBSERVATION-ONLY adapter: retired design D2 on the single-symbol paper path.

    observation-only, retired design D2, not a deployment candidate

Crypto follow-up loop 2026-12-02, STAGE 4 (owner-authorized paper-mode
observation). D2 (`BTCETHDonchian20`) RETIRED on dev on 2026-12-02
(trials.log `17f23b0a…`, CPCVError on 58 trades). This adapter exists so
its rule can be WATCHED on live public data, one symbol per instance, on the
existing `BaseStrategy -> PaperTrading` path. It is not a deployment, it
has not passed any gate, and nothing here may be wired into
`portfolio/manager.py` or `main.py`'s strategy factory.

How it maps D2 onto a one-symbol BUY/SELL/HOLD interface
-------------------------------------------------------
The rule is NOT re-implemented. Each call replays the SAME object D2 ran
with — `strategies.megaloop_2026_12.BTCETHDonchian20(symbols=(sym,))` —
over the closed daily candles, from flat, and reads the weight at the last
closed bar. D2's state (long or flat) is a pure function of the close
history once the series has been flat at least once, so a replay over the
~300 fetched days reproduces it without persisting strategy state.

- weight > 0  -> BUY, with `metadata["target_weight"]` (the vol-target
  weight; the runner converts it to `amount_usdt`);
- weight == 0 -> SELL (close);
- the runner reconciles against the simulator: BUY only when flat, SELL
  only when long. A second BUY would DCA-accumulate, which D2 never does.

Only CLOSED candles are used: OKX returns the in-progress day as the last
row, and D2 decides on daily closes. A partial candle would let an intraday
print trigger a breakout D2 would not have taken.
"""

from __future__ import annotations

import pandas as pd

from strategies.base import BaseStrategy, Signal
from strategies.megaloop_2026_12 import BTCETHDonchian20

OBSERVATION_LABEL = (
    "observation-only, retired design D2, not a deployment candidate"
)


def closed_candles(df: pd.DataFrame, now: pd.Timestamp | None = None) -> pd.DataFrame:
    """Drop the last row if its daily candle has not closed yet."""
    if df.empty:
        return df
    now = pd.Timestamp.now(tz="UTC") if now is None else pd.Timestamp(now)
    last = pd.Timestamp(df.index[-1])
    if last.tzinfo is None:
        last = last.tz_localize("UTC")
    if last + pd.Timedelta(days=1) > now:
        return df.iloc[:-1]
    return df


class D2ObservationStrategy(BaseStrategy):
    """D2's rule for one symbol, for paper OBSERVATION only."""

    def __init__(self, symbol: str, archive_symbol: str):
        super().__init__(
            name=f"D2-observation[{archive_symbol}] ({OBSERVATION_LABEL})",
            symbol=symbol,
            timeframe="1d",
        )
        self.archive_symbol = archive_symbol
        self.last_weight: float = 0.0
        self.last_closed_bar: pd.Timestamp | None = None

    def target_weight(self, df: pd.DataFrame, now=None) -> float:
        closed = closed_candles(df, now)
        if closed.empty:
            return 0.0
        panel = pd.DataFrame({self.archive_symbol: closed["close"].astype(float)})
        rule = BTCETHDonchian20(symbols=(self.archive_symbol,))
        w: dict = {}
        for i in range(len(panel)):
            w = rule.target_weights(panel.index[i], panel.iloc[: i + 1])
        self.last_closed_bar = pd.Timestamp(panel.index[-1])
        return float(w.get(self.archive_symbol, 0.0))

    def generate_signal(self, df: pd.DataFrame) -> Signal:
        price = float(df["close"].iloc[-1])
        w = self.target_weight(df)
        self.last_weight = w
        bar = self.last_closed_bar
        if w > 0:
            return self.buy(
                price,
                f"D2 rule long (weight {w:.4f} at close {bar}) | "
                f"{OBSERVATION_LABEL}",
                order_type="market",
                metadata={"target_weight": w, "label": OBSERVATION_LABEL},
            )
        return Signal(
            action="SELL", strategy=self.name, price=price,
            reason=f"D2 rule flat at close {bar} | {OBSERVATION_LABEL}",
            order_type="market",
            metadata={"target_weight": 0.0, "label": OBSERVATION_LABEL},
        )
