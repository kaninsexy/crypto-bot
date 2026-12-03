"""backtest/cpcv_cs.py — Block-Sharpe CPCV for the cross-sectional perp book.

Fourth sibling of `backtest.cpcv.run_cpcv` (single-symbol),
`backtest.cpcv_multi.run_cpcv_multi` (long-only basket) and
`backtest.cpcv_perp.run_cpcv_perp` (two-leg). This one routes through
`backtest.engine_cs.run_engine_cs`.

`engine_cs.py` has existed since Phase 4.F and, as of 2026-12-02, **no
trial had ever gone through it** — only its own unit tests. Its module
docstring says: "A future `cpcv_cs.py` is therefore a copy of
`cpcv_multi.py` with the engine import swapped — no edit to any existing
runner." This is that file, and nothing in `cpcv.py`, `cpcv_common.py`,
`cpcv_multi.py`, `cpcv_perp.py`, `dsr.py`, `verdict.py` or any engine is
edited by it.

The one real departure from cpcv_multi: the timeline
--------------------------------------------------------
`cpcv_multi` blocks on the timestamp INTERSECTION of the basket, which is
correct for a fixed basket and wrong here. A perp universe has listings
and delistings by construction — on the Binance UM archive the
intersection of 923 symbols is empty, and even the intersection of a
20-name basket drifts with every delisting. So `run_cpcv_cs` blocks on a
**reference calendar**: by default the union of all symbols' timestamps,
optionally a single reference symbol's index (BTCUSDT is the natural
trading calendar for this substrate).

That change forces a second one. `cpcv_multi` validates
`len(df) >= _MIN_BLOCK_CANDLES` **per symbol per block**; here most
symbols legitimately have no bars in most blocks, so the same check would
reject every dynamic universe. The block-length floor is therefore applied
to the CALENDAR, which is the thing whose length actually determines
whether a block can produce a Sharpe. Per-symbol sparsity is handled by
the engine: a missing bar is an ineligible symbol, and `engine_cs`
force-closes a leg whose symbol leaves the universe.

Per-bar return contract
-----------------------
Unchanged. Each block's `result.equity_curve.pct_change().dropna()` feeds
`cpcv_common._sharpe_from_returns` after `_apply_purge_embargo`, exactly as
in the three existing runners, and the returned `CPCVResult` is the shape
`backtest.dsr.dsr_from_cpcv_result` already consumes.

BK-0033 (2026-12-03): with `CPCVConfig.exclude_warmup` (default True) the
block's leading returns inside the declared `strategy_warmup_candles` are
removed before Sharpe/DSR — at most `warmup - 1` of them and only while
they are exactly zero, so no real observation is dropped — and
purge/embargo trim instead of zeroing. `exclude_warmup=False` reproduces
every row written before 2026-12-03 (the D1-D5 megaloop rows).
"""

from __future__ import annotations

import copy
import math
from typing import Any, Optional

import numpy as np
import pandas as pd
from loguru import logger

from backtest.cpcv_common import (
    _MIN_BLOCK_CANDLES,
    _MIN_EVENTS_PER_BLOCK,
    CPCVConfig,
    CPCVError,
    CPCVResult,
    _apply_purge_embargo,
    _infer_candle_hours,
    _sharpe_from_returns,
    compute_effective_n_blocks,
    summarize,
    trim_declared_warmup,
)
from backtest.engine_cs import (
    DEFAULT_INITIAL_BALANCE,
    DEFAULT_MAX_GROSS_WEIGHT,
    FEE_TAKER_PERP,
    SLIPPAGE,
    run_engine_cs,
)


def build_reference_calendar(
    data: dict,
    *,
    reference_symbol: Optional[str] = None,
) -> pd.DatetimeIndex:
    """The replay calendar: one reference symbol's index, or the union.

    Raises:
      CPCVError: `reference_symbol` is absent from `data`, or the
                 resulting calendar is empty.
    """
    if reference_symbol is not None:
        if reference_symbol not in data:
            raise CPCVError(
                f"reference_symbol={reference_symbol!r} is not in the data "
                f"({len(data)} symbols). The reference calendar must come "
                "from a symbol that is actually present, or the blocks "
                "would be built on an index no bar lands on."
            )
        idx = pd.DatetimeIndex(data[reference_symbol].sort_index().index)
    else:
        idx = None
        for df in data.values():
            cur = pd.DatetimeIndex(df.index)
            idx = cur if idx is None else idx.union(cur)
        idx = pd.DatetimeIndex([]) if idx is None else idx
    idx = pd.DatetimeIndex(idx).drop_duplicates().sort_values()
    if len(idx) == 0:
        raise CPCVError("reference calendar is empty")
    return idx


def run_cpcv_cs(
    data: dict,
    strategy: Any,
    config: CPCVConfig,
    *,
    initial_balance: float = DEFAULT_INITIAL_BALANCE,
    funding: Optional[dict] = None,
    fee_taker: float = FEE_TAKER_PERP,
    fee_multiplier: float = 1.0,
    slippage: float = SLIPPAGE,
    leverage: float = 1.0,
    max_gross_weight: float = DEFAULT_MAX_GROSS_WEIGHT,
    rebalance_every: int = 1,
    reference_symbol: Optional[str] = None,
    period_prefix: str = "cpcv-cs",
) -> CPCVResult:
    """Block-Sharpe CPCV for a weight-based cross-sectional perp book.

    Args:
      data:             `{symbol: DataFrame}` with a UTC index and at
                        least `close`; `high`/`low`/`funding_rate` used
                        when present. Frames may have wildly different
                        spans — that is the point.
      strategy:         Any object exposing
                        `target_weights(t, panel_upto_t) -> {sym: w}`.
                        Deep-copied per block so no state crosses a
                        purge boundary.
      config:           CPCVConfig; `purge_periods` / `embargo_periods`
                        are applied to each block's return array exactly
                        as in the three existing runners.
      leverage:         Per-leg leverage, which in `engine_cs` sets ONLY
                        the liquidation price. Defaults to **1.0** here,
                        unlike the engine's own 3.0: at 3.0 a short is
                        liquidated by a ~+32% move, which would silently
                        pre-empt a pre-registered stop set at +50% and
                        charge a liquidation penalty for it. A gate must
                        not quietly replace a design's own exit rule, so
                        the default disables liquidation and leaves every
                        exit to the strategy.
      fee_multiplier:   Stress multiplier on the fee. For a "2x costs"
                        run, pass `fee_multiplier=2.0` AND double
                        `slippage`: multiplying the fee alone is a
                        weaker stress than "2x costs" claims.
      reference_symbol: Symbol whose index is the replay calendar. None
                        uses the union of all symbols' timestamps.

    Returns:
      CPCVResult, shape-compatible with `dsr.dsr_from_cpcv_result`.

    Raises:
      ValueError: CPCVConfig.validate() rejected the config.
      CPCVError:  empty data, empty calendar, a calendar block below
                  `_MIN_BLOCK_CANDLES`, effective block count < 2, or
                  more than 50% of blocks below
                  `_MIN_EVENTS_PER_BLOCK` trades.
    """
    config.validate()
    if not data:
        raise CPCVError("run_cpcv_cs received no symbols")

    calendar = build_reference_calendar(
        data, reference_symbol=reference_symbol)

    effective_n_blocks = compute_effective_n_blocks(len(calendar), config)
    if effective_n_blocks < 2:
        raise CPCVError(
            f"effective_n_blocks={effective_n_blocks} < 2; the calendar "
            f"({len(calendar)} bars) is too short for "
            f"strategy_warmup_candles={config.strategy_warmup_candles} + "
            f"min_tradeable_candles_per_block="
            f"{config.min_tradeable_candles_per_block}."
        )

    block_size = len(calendar) // effective_n_blocks
    ranges: list[pd.DatetimeIndex] = []
    for i in range(effective_n_blocks):
        lo = i * block_size
        hi = (i + 1) * block_size if i < effective_n_blocks - 1 else len(calendar)
        ranges.append(calendar[lo:hi])

    # Calendar-level floor. Per-symbol sparsity is the engine's business.
    for i, rng in enumerate(ranges):
        if len(rng) < _MIN_BLOCK_CANDLES:
            raise CPCVError(
                f"calendar block {i} has {len(rng)} bars, minimum "
                f"{_MIN_BLOCK_CANDLES}"
            )

    logger.info(
        f"[CPCVcs] calendar={len(calendar)} bars "
        f"({calendar[0].date()} -> {calendar[-1].date()}) | "
        f"symbols={len(data)} | requested_n_blocks={config.n_blocks} | "
        f"effective_n_blocks={effective_n_blocks} | "
        f"block_size={block_size}"
    )

    candle_duration_h = _infer_candle_hours(
        pd.DataFrame(index=calendar, data={"close": np.zeros(len(calendar))})
    )

    sorted_data = {s: df.sort_index() for s, df in data.items()}
    block_sharpes: list[float] = []
    trade_counts: list[int] = []
    block_returns: list[np.ndarray] = []

    for i, rng in enumerate(ranges):
        lo, hi = rng[0], rng[-1]
        blk = {}
        for sym, df in sorted_data.items():
            sl = df.loc[lo:hi]
            if len(sl) == 0:
                continue        # symbol not listed yet / already gone
            blk[sym] = sl
        if not blk:
            block_sharpes.append(float("nan"))
            trade_counts.append(0)
            block_returns.append(np.array([], dtype=float))
            continue

        blk_funding = None
        if funding:
            blk_funding = {}
            for sym in blk:
                s = funding.get(sym)
                if s is None:
                    continue
                s = s.sort_index()
                blk_funding[sym] = s.loc[lo:hi]

        result = run_engine_cs(
            blk,
            copy.deepcopy(strategy),
            period_label=f"{period_prefix}-block-{i}",
            initial_balance=initial_balance,
            funding=blk_funding,
            fee_taker=fee_taker,
            fee_multiplier=fee_multiplier,
            slippage=slippage,
            leverage=leverage,
            max_gross_weight=max_gross_weight,
            rebalance_every=rebalance_every,
        )

        n_trades = int(getattr(result, "n_trades", 0) or
                       result.metrics.total_trades)
        trade_counts.append(n_trades)

        if n_trades < _MIN_EVENTS_PER_BLOCK:
            block_sharpes.append(float("nan"))
            block_returns.append(np.array([], dtype=float))
            continue

        eq = result.equity_curve
        if eq is None or len(eq) < 2:
            block_sharpes.append(float("nan"))
            block_returns.append(np.array([], dtype=float))
            continue
        rets = eq.pct_change().dropna().to_numpy(dtype=float)
        if config.exclude_warmup:
            # BK-0033: engine_cs has no engine-level warm-up (the strategy
            # just returns no weights), so the DECLARED warm-up is the
            # marker; only its leading exactly-flat returns are removed.
            rets = trim_declared_warmup(rets, config.strategy_warmup_candles)
        rets = _apply_purge_embargo(
            rets, config.purge_periods, config.embargo_periods,
            trim=config.exclude_warmup)
        if rets.size < 2:
            block_sharpes.append(float("nan"))
            block_returns.append(np.array([], dtype=float))
            continue
        block_sharpes.append(_sharpe_from_returns(rets, candle_duration_h))
        block_returns.append(rets)

    valid = sum(1 for s in block_sharpes if not math.isnan(s))
    total = len(block_sharpes)
    if valid * 2 < total:
        raise CPCVError(
            f"more than 50% of blocks have fewer than "
            f"{_MIN_EVENTS_PER_BLOCK} trades; CPCV unreliable "
            f"(valid {valid}/{total} blocks)"
        )

    distribution = summarize([s for s in block_sharpes if not math.isnan(s)])
    return CPCVResult(
        n_paths=effective_n_blocks,
        sharpe_distribution=distribution,
        per_path_sharpes=block_sharpes,
        trades_per_path=trade_counts,
        per_block_returns=block_returns,
        signal_events_per_block=None,
        candle_duration_h=candle_duration_h,
    )


__all__ = ["run_cpcv_cs", "build_reference_calendar"]
