"""STAGE 4 adapter: observation-only, retired design D2, not a deployment
candidate. The adapter must reproduce D2's weight exactly and must never
decide on an unclosed candle."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from strategies.d2_observation import (
    OBSERVATION_LABEL,
    D2ObservationStrategy,
    closed_candles,
)
from strategies.megaloop_2026_12 import BTCETHDonchian20


def _df(n=300, seed=3):
    idx = pd.date_range("2025-01-01", periods=n, freq="D", tz="UTC")
    rng = np.random.default_rng(seed)
    c = 100 * np.cumprod(1 + rng.normal(0.002, 0.03, n))
    return pd.DataFrame({"open": c, "high": c, "low": c, "close": c,
                         "volume": 1.0}, index=idx)


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_adapter_weight_equals_d2_on_the_same_closes(seed):
    df = _df(seed=seed)
    now = df.index[-1] + pd.Timedelta(days=2)          # every candle closed
    s = D2ObservationStrategy("BTC/USDT", "BTCUSDT")
    got = s.target_weight(df, now=now)
    d2 = BTCETHDonchian20(symbols=("BTCUSDT",))
    panel = df[["close"]].rename(columns={"close": "BTCUSDT"})
    w = {}
    for i in range(len(panel)):
        w = d2.target_weights(panel.index[i], panel.iloc[: i + 1])
    assert got == pytest.approx(w.get("BTCUSDT", 0.0), rel=1e-12)


def test_unclosed_candle_is_dropped_and_closed_one_kept():
    df = _df()
    last = df.index[-1]
    assert len(closed_candles(df, now=last + pd.Timedelta(hours=5))) == len(df) - 1
    assert len(closed_candles(df, now=last + pd.Timedelta(days=1))) == len(df)


def test_an_intraday_spike_on_the_open_candle_cannot_trigger_entry():
    """Companion: the same spike on a CLOSED candle does trigger entry, so
    the check above is not vacuous."""
    df = _df(seed=7)
    df.iloc[-1, df.columns.get_loc("close")] = df["close"].max() * 3
    s = D2ObservationStrategy("BTC/USDT", "BTCUSDT")
    open_w = s.target_weight(df, now=df.index[-1] + pd.Timedelta(hours=3))
    closed_w = s.target_weight(df, now=df.index[-1] + pd.Timedelta(days=1))
    assert closed_w > 0
    flat_before = s.target_weight(df.iloc[:-1],
                                  now=df.index[-1] + pd.Timedelta(days=1))
    assert open_w == pytest.approx(flat_before)


def test_every_signal_carries_the_label():
    df = _df()
    sig = D2ObservationStrategy("ETH/USDT", "ETHUSDT").generate_signal(df)
    assert OBSERVATION_LABEL in sig.reason
    assert sig.metadata["label"] == OBSERVATION_LABEL
    assert OBSERVATION_LABEL in sig.strategy
