"""Shared runner for the order-flow lab's 24 dev trials.

One attempt = one (setup, symbol) manifest entry.  Each is evaluated at
BOTH cost levels and writes exactly one `full_cpcv` row to trials.log.

What this module owns, and what it deliberately does NOT
--------------------------------------------------------
It reuses `backtest.cpcv.run_cpcv`, `backtest.dsr`, `backtest.verdict`
and `backtest.trials` UNCHANGED — the CPCV split, the DSR formulae, the
verdict tree and the trial schema are the project's, not this lab's.
Re-implementing any of them to get the cost model in would be exactly
the drift the repo's rules warn about.

What it injects instead, by set-and-restore around the evaluation (the
mechanism Phase 4.E established for fees):

1. **Fees** — `paper_trading.simulator.FEE_MARKET` / `FEE_LIMIT`, read as
   module globals at fill time, so they reach the engines `run_cpcv`
   builds internally.
2. **Funding** — `paper_trading.simulator.FUNDING_HOOK`, same mechanism,
   which is what puts funding inside the CPCV blocks rather than only in
   the headline run.
3. **Fills and slippage** — `backtest.cpcv.BacktestEngine` is rebound to
   `TickSlippageEngine` below.  `_run_engine_per_block` looks the class
   up in its own module namespace, so rebinding the name is enough and
   `backtest/cpcv.py` is not touched.

`TickSlippageEngine` exists for two reasons, one of which is a defect:

  * The engine's slippage is a FRACTION OF NOTIONAL (0.05 % by default).
    The owner's model is 1 tick + half a spread. On a BTCUSDT perp whose
    spread is a single $0.10 tick, 0.05 % at $50 000 is $25 — about 250
    ticks, roughly 170× the real cost — and it would kill every setup for
    a reason that has nothing to do with the setups.
  * `BacktestEngine._apply_slippage` is DIRECTION-BLIND: it keys off
    `signal.action` alone, so a short entry (`action="BUY"`,
    `is_short=True`) fills at `price * (1 + slip)` — a HIGHER price,
    which is FAVOURABLE to a short — and the closing SELL fills lower,
    also favourable. Shorts therefore receive favourable slippage on both
    legs. Recorded as BK-0021; overridden here rather than fixed in place
    so no other strategy's results move mid-lab.

Cost magnitudes, for honesty about what dominates: at BTC $50 000 the
owner's 1.5-tick allowance is $0.15 on notional, i.e. 3e-6, against a
taker fee of 5e-4. Slippage is about 0.6 % of the per-side cost here.
The fee is the binding term, which is why the 2× stress case doubles
both.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
from loguru import logger

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backtest.cpcv as _cpcv_mod  # noqa: E402
import paper_trading.simulator as _sim  # noqa: E402
from backtest import trials as _trials  # noqa: E402
from backtest.cpcv import CPCVConfig, run_cpcv  # noqa: E402
from backtest.cpcv_common import CPCVError  # noqa: E402
from backtest.dsr import (  # noqa: E402
    bars_per_year_for_timeframe,
    dsr_from_cpcv_result,
    dsr_notes_marker,
)
from backtest.engine import BacktestEngine  # noqa: E402
from backtest.gate_config import (  # noqa: E402
    GATE_VERSION,
    annualised_sharpe,
    assert_per_bar_series_persisted,
)
from backtest.holdout import load_dev, load_manifest  # noqa: E402
from backtest.trial_gates import (  # noqa: E402
    STAGE_DEV,
    apply_trial_gates,
    assert_series_persisted,
)
from backtest.verdict import compute_verdict  # noqa: E402
from data.orderflow_costs import (  # noqa: E402
    FEE_SOURCES,
    MAKER_FEE,
    MIN_SLIPPAGE_TICKS,
    TAKER_FEE,
    TICK_SIZE,
    VERIFIED_ON,
)
from data.orderflow_frame import base_symbol  # noqa: E402
from data.orderflow_funding import TradeCostHook, load_funding  # noqa: E402
from strategies.orderflow_setups import SETUP_PARAMS, SETUP_REGISTRY  # noqa: E402

# Pre-registered CPCV configuration (research/orderflow_lab_preregistration
# _2026-11.md). Purge and embargo are the longest time stop in the spec (48
# bars = 12 h), so no block can learn from a trade that straddles its own
# boundary. Phase 4.E ran purge=embargo=0; on an intraday substrate that is
# a leak, not a simplification.
CPCV_N_BLOCKS: int = 10
CPCV_K_HELD_OUT: int = 2
CPCV_PURGE_BARS: int = 48
CPCV_EMBARGO_BARS: int = 48

ENGINE_WARM_UP: int = 260
POT_USDT: float = 10_000.0
COST_MULTIPLIERS: tuple[float, ...] = (1.0, 2.0)


def quiet_logs(level: str = "ERROR") -> None:
    """Silence the simulator's per-fill logging for the batch.

    Not cosmetic. The simulator emits a formatted INFO line per fill and
    the engine one per block; across 24 attempts x 2 cost levels x
    (headline + 10 CPCV blocks) that is millions of formatted strings,
    and measured on the smoke run the logging dominated wall time. It
    also buries the one line per attempt that a human actually reads.
    ERROR rather than WARNING because the simulator logs every stop-loss
    fill at WARNING, and a losing setup produces hundreds of those per
    run — ordinary events here, not warnings.
    """
    logger.remove()
    logger.add(sys.stderr, level=level)


class TickSlippageEngine(BacktestEngine):
    """`BacktestEngine` with tick-denominated, DIRECTION-AWARE slippage.

    `slippage_ticks` and `tick_size` are set as attributes after
    construction by `_engine_factory`, because `run_cpcv` constructs the
    class with its own fixed keyword set.
    """

    slippage_ticks: float = MIN_SLIPPAGE_TICKS
    tick_size: float = 0.0

    def _apply_slippage(self, signal, price: float) -> float:
        if signal.action == "HOLD":
            return price
        slip = self.slippage_ticks * self.tick_size
        if signal.order_type != "market":
            slip = 0.0  # a resting limit does not slip; see the target rule
        short = bool(getattr(signal, "is_short", False))
        if signal.action == "BUY":
            # Opening. A long buys and pays UP; a short sells and
            # receives LESS. Both are adverse.
            return price + slip if not short else price - slip
        # Closing. A long sells and receives LESS; a short buys back and
        # pays UP. Both adverse.
        return price - slip if not short else price + slip


@dataclass
class CostContext:
    """Installed cost state, restored by :meth:`restore`."""
    symbol: str
    multiplier: float
    hook: FundingHook
    _orig_fee_market: float
    _orig_fee_limit: float
    _orig_hook: object
    _orig_engine: type

    def restore(self) -> None:
        _sim.FEE_MARKET = self._orig_fee_market
        _sim.FEE_LIMIT = self._orig_fee_limit
        _sim.FUNDING_HOOK = self._orig_hook
        _cpcv_mod.BacktestEngine = self._orig_engine


def install_costs(symbol: str, multiplier: float) -> CostContext:
    """Install fees, funding and the tick-slippage engine. Always restore."""
    base = base_symbol(symbol)
    tick = TICK_SIZE[base]
    funding = load_funding(base)
    # The hook charges funding AND the owner's tick slippage on both legs.
    # Slippage is an absolute tick cost per trade, not a fraction of
    # notional, so it is exact at every price in a window where BTC moves
    # ~25x and ETH ~50x. The engine's own fractional slippage is therefore
    # set to zero below.
    hook = TradeCostHook(
        funding,
        multiplier=multiplier,
        slippage_ticks=MIN_SLIPPAGE_TICKS,
        tick_size=tick,
    )

    ctx = CostContext(
        symbol=base,
        multiplier=multiplier,
        hook=hook,
        _orig_fee_market=_sim.FEE_MARKET,
        _orig_fee_limit=_sim.FEE_LIMIT,
        _orig_hook=_sim.FUNDING_HOOK,
        _orig_engine=_cpcv_mod.BacktestEngine,
    )

    _sim.FEE_MARKET = TAKER_FEE * multiplier
    _sim.FEE_LIMIT = MAKER_FEE * multiplier
    _sim.FUNDING_HOOK = hook

    # The CPCV engine: next-bar-open fills, and NO fractional slippage
    # (the hook charges it exactly, per trade, in ticks).
    class _Bound(TickSlippageEngine):
        def __init__(self, *a, **kw):
            kw["next_candle_fill"] = True
            kw["slippage_market"] = 0.0
            kw["slippage_limit"] = 0.0
            super().__init__(*a, **kw)

    _Bound.slippage_ticks = 0.0
    _Bound.tick_size = tick
    _cpcv_mod.BacktestEngine = _Bound
    return ctx


def _engine(symbol: str, multiplier: float) -> TickSlippageEngine:
    base = base_symbol(symbol)
    # next_candle_fill=True gives the proper next-bar-open fill. Its known
    # defect -- the branch bypasses `_apply_slippage` and hardcodes
    # `next_open * (1.0 + slippage_market)`, direction-blind, so a SHORT
    # entry would get a FAVOURABLE fill (BK-0021) -- is neutralised by
    # setting the fractional slippage to ZERO. The owner's tick slippage
    # is charged exactly, per trade, on both legs, by TradeCostHook.
    eng = TickSlippageEngine(
        initial_balance=POT_USDT,
        warm_up_candles=ENGINE_WARM_UP,
        next_candle_fill=True,
        slippage_market=0.0,
        slippage_limit=0.0,
        verbose=False,
    )
    eng.slippage_ticks = 0.0
    eng.tick_size = TICK_SIZE[base]
    return eng


# ── metrics from a funding-adjusted equity curve ────────────────────────────

def _metrics(
    equity: pd.Series, trades: list, *, slip_per_unit: float = 0.0
) -> dict:
    """The owner's pass-criteria metrics, from the realised curve.

    Profit factor is computed on per-trade PnL (which already carries
    fees and funding), max drawdown on the equity curve, and net profit
    as the curve's end-to-end change. Nothing here re-derives a cost.
    """
    if equity.empty:
        return {
            "net_profit_usdt": 0.0, "net_profit_pct_of_pot": 0.0,
            "profit_factor": 0.0, "max_drawdown_pct": 0.0,
            "n_trades": 0, "win_rate_pct": 0.0, "gross_profit": 0.0,
            "gross_loss": 0.0, "total_funding_usdt": 0.0,
            "total_slippage_usdt": 0.0,
            "total_fees_usdt": 0.0, "worst_losing_streak_usdt": 0.0,
        }
    eq = equity.to_numpy(dtype=float)
    peak = np.maximum.accumulate(eq)
    dd = (eq - peak) / np.where(peak > 0, peak, np.nan)
    pnls = np.array([float(t.pnl) for t in trades], dtype=float)
    wins = pnls[pnls > 0].sum() if pnls.size else 0.0
    losses = -pnls[pnls < 0].sum() if pnls.size else 0.0

    # Worst losing stretch: the deepest peak-to-trough in USDT, which is
    # the plain-English "worst losing stretch" the report has to state.
    worst = float(np.nanmin(eq - peak)) if eq.size else 0.0

    return {
        "net_profit_usdt": float(eq[-1] - eq[0]),
        "net_profit_pct_of_pot": float((eq[-1] - eq[0]) / POT_USDT * 100.0),
        "profit_factor": float(wins / losses) if losses > 0 else (
            float("inf") if wins > 0 else 0.0
        ),
        "max_drawdown_pct": float(-np.nanmin(dd) * 100.0) if eq.size else 0.0,
        "n_trades": int(len(trades)),
        "win_rate_pct": float((pnls > 0).mean() * 100.0) if pnls.size else 0.0,
        "gross_profit": float(wins),
        "gross_loss": float(losses),
        # TradeRecord.funding_paid carries the cost hook's whole return,
        # which is funding PLUS slippage. Splitting them here keeps the
        # report honest about which cost did the damage: slippage is
        # recomputed exactly from the same formula the hook used
        # (2 legs x ticks x tick_size x quantity), so the two always sum
        # back to what the equity curve actually paid.
        "total_slippage_usdt": -float(
            sum(slip_per_unit * float(t.quantity) for t in trades)
        ),
        "total_funding_usdt": float(
            sum(float(getattr(t, "funding_paid", 0.0)) for t in trades)
            + sum(slip_per_unit * float(t.quantity) for t in trades)
        ),
        "total_fees_usdt": float(sum(float(t.fees_paid) for t in trades)),
        "worst_losing_streak_usdt": worst,
    }


def _median_hold_bars(trades: list, timeframe: str) -> int:
    """Median trade holding time, in BARS of the signal timeframe.

    Returns 0 for an empty trade list, which leaves the 48-bar floor in
    charge rather than silently shrinking the lag.
    """
    if not trades:
        return 0
    hours = _TIMEFRAME_HOURS_LOCAL.get(timeframe)
    if not hours:
        return 0
    spans = []
    for t in trades:
        try:
            e = pd.Timestamp(t.entry_time)
            x = pd.Timestamp(t.exit_time)
        except Exception:  # noqa: BLE001
            continue
        if pd.isna(e) or pd.isna(x) or x < e:
            continue
        spans.append((x - e).total_seconds() / 3600.0 / hours)
    if not spans:
        return 0
    return int(max(1, round(float(np.median(spans)))))


_TIMEFRAME_HOURS_LOCAL: dict[str, float] = {
    "1m": 1 / 60, "5m": 5 / 60, "15m": 0.25, "30m": 0.5, "1h": 1.0,
    "2h": 2.0, "4h": 4.0, "8h": 8.0, "12h": 12.0, "1d": 24.0,
}


def _factory(strategy_id: str, symbol: str, timeframe: str):
    cls, use_f = SETUP_REGISTRY[_setup_key(strategy_id)]

    def make():
        return cls(
            symbol=symbol, timeframe=timeframe,
            use_filter_f=use_f, pot_usdt=POT_USDT,
        )

    return make


def _setup_key(strategy_id: str) -> str:
    """`OFSweepReclaimF_BTC` -> `OFSweepReclaimF`."""
    return strategy_id.rsplit("_", 1)[0]


def evaluate(
    strategy_id: str, entry: dict, dev_df: pd.DataFrame, multiplier: float
) -> dict:
    """Headline + CPCV + DSR + verdict at one cost level."""
    symbol = entry["symbol"]
    timeframe = entry["timeframe"]
    bpy = bars_per_year_for_timeframe(timeframe)
    factory = _factory(strategy_id, symbol, timeframe)
    params = dict(SETUP_PARAMS[_setup_key(strategy_id)])

    ctx = install_costs(symbol, multiplier)
    try:
        strat = factory()
        headline = _engine(symbol, multiplier).run(
            df=dev_df, strategy=strat,
            period_label=f"{strategy_id}-dev-x{multiplier:g}",
        )
        config = CPCVConfig(
            n_blocks=CPCV_N_BLOCKS,
            k_held_out=CPCV_K_HELD_OUT,
            purge_periods=CPCV_PURGE_BARS,
            embargo_periods=CPCV_EMBARGO_BARS,
        )
        cpcv_result = run_cpcv(
            strategy_id=strategy_id, params=params, config=config,
            strategy_factory=factory, warm_up_candles=ENGINE_WARM_UP,
        )
        funding_stats = ctx.hook.stats
        ctx.hook.assert_clean()
    finally:
        ctx.restore()

    slip_per_unit = (
        2.0 * MIN_SLIPPAGE_TICKS * TICK_SIZE[base_symbol(symbol)] * multiplier
    )
    met = _metrics(
        headline.equity_curve, headline.trade_history,
        slip_per_unit=slip_per_unit,
    )
    sr = float(headline.metrics.sharpe_ratio)

    # Rule 1's Bartlett lag is max(48 bars, MEDIAN HOLDING TIME in bars).
    # Measured from the headline run's own trade list rather than assumed,
    # and carried onto the trial row so a later LRV re-measurement can use
    # the same lag this trial was gated with.
    median_hold = _median_hold_bars(headline.trade_history, timeframe)
    n_trials_pre = _trials.count_trials_for_dsr(strategy_id)
    dsr_res = dsr_from_cpcv_result(
        result=cpcv_result, strategy_id=strategy_id,
        sr_candidate=sr, bars_per_year=bpy,
        median_hold_bars=median_hold,
    )
    valid = [r for r in cpcv_result.per_block_returns if r.size > 0]
    concat = np.concatenate(valid) if valid else np.array([])
    verdict = compute_verdict(
        strategy_id=strategy_id, sr_candidate=sr, returns=concat,
        total_trades=int(sum(cpcv_result.trades_per_path)),
        baseline_df=dev_df, n_trials=n_trials_pre + 1,
        min_trade_count=30, confidence=0.95, bars_per_year=bpy,
    )
    return {
        "multiplier": multiplier,
        "sharpe": sr,
        "net_sharpe": annualised_sharpe(headline.equity_curve, bpy),
        "equity": headline.equity_curve,
        "median_hold_bars": median_hold,
        "metrics": met,
        "funding": funding_stats,
        "cpcv": cpcv_result,
        "dsr": dsr_res,
        "verdict": verdict,
        "block_returns": concat,
        "n_trials_pre": n_trials_pre,
        "diagnostics": {
            "n_signals": strat.n_signals,
            "n_notional_capped": strat.n_notional_capped,
            "n_time_stops": strat.n_time_stops,
            "n_filter_f_blocked": strat.n_filter_f_blocked,
        },
    }


def _retire_row(strategy_id, entry, params, note) -> None:
    nanq = {q: float("nan") for q in ("p05", "p25", "p50", "p75", "p95")}
    _trials.record_trial({
        "strategy_id": strategy_id,
        "variation_id": f"orderflow-lab-v1-{_setup_key(strategy_id)}",
        "trial_type": "full_cpcv",
        "params": params,
        "hypothesis": (
            f"{strategy_id}: order-flow lab Variation #1, locked in "
            "docs/orderflow_setups_spec.md before any return was computed."
        ),
        "split_holdout_start": entry["holdout_start"],
        "symbols": [entry["symbol"]],
        "n_trades": 0,
        "sharpe": float("nan"),
        "cpcv": {
            "n_paths": 0, "n_blocks": 0, "k_held_out": CPCV_K_HELD_OUT,
            "purge_periods": CPCV_PURGE_BARS,
            "embargo_periods": CPCV_EMBARGO_BARS,
            "sharpe_distribution": {
                "mean": float("nan"), "std": float("nan"), "quantiles": nanq,
            },
        },
        "dsr_validation": float("nan"),
        "mintrl": None,
        "buy_and_hold_sharpe": float("nan"),
        "notes": note,
        "verdict": "retire",
    })


def run_attempt(strategy_id: str, out_dir: Optional[Path] = None) -> dict:
    """Run one (setup, symbol) dev attempt end to end."""
    manifest = load_manifest()
    if strategy_id not in manifest:
        raise KeyError(f"{strategy_id} not in holdout manifest")
    entry = manifest[strategy_id]
    params = dict(SETUP_PARAMS[_setup_key(strategy_id)])
    params.update({
        "symbol": entry["symbol"], "timeframe": entry["timeframe"],
        "pot_usdt": POT_USDT, "taker_fee": TAKER_FEE,
        "slippage_ticks": MIN_SLIPPAGE_TICKS,
        "cpcv_n_blocks": CPCV_N_BLOCKS, "cpcv_k_held_out": CPCV_K_HELD_OUT,
        "cpcv_purge_bars": CPCV_PURGE_BARS,
        "cpcv_embargo_bars": CPCV_EMBARGO_BARS,
        "next_candle_fill": True,
        "fees_verified_on": VERIFIED_ON,
        "gate_version": GATE_VERSION,
    })

    print("=" * 72)
    print(f"order-flow lab | {strategy_id} | {entry['symbol']} "
          f"{entry['timeframe']}")
    print("=" * 72)

    dev_raw = load_dev(strategy_id)
    dev_df = dev_raw.drop(columns=["symbol"], errors="ignore")
    print(f"dev rows={len(dev_df)} {dev_df.index[0]} .. {dev_df.index[-1]}")

    results: dict[float, dict] = {}
    for mult in COST_MULTIPLIERS:
        try:
            results[mult] = evaluate(strategy_id, entry, dev_df, mult)
        except CPCVError as err:
            note = (
                f"{strategy_id} CPCVError at cost x{mult:g}: {err}. Retire row "
                "written via the sentinel handler per .claude/rules/backtest.md."
            )
            print(f"CPCVError: {err}")
            _retire_row(strategy_id, entry, params, note)
            return {"strategy_id": strategy_id, "verdict": "retire",
                    "cpcv_error": str(err)}

    std, dbl = results[1.0], results[2.0]

    # STAGE 0c: the verdict comes from the ONE shared gate, not from an
    # ad-hoc all(...) over this script's own criteria dict. The benchmark is
    # BTC buy-and-hold at this lab's own 15m timeframe, taken from the
    # OFBTCUSDT signal frame over exactly the dev window.
    from data.orderflow_frame import load_orderflow_signal_frame

    btc = load_orderflow_signal_frame("OFBTCUSDT")
    bench = btc["close"].loc[
        (btc.index >= dev_df.index[0]) & (btc.index <= dev_df.index[-1])
    ]
    gate = apply_trial_gates(
        strategy_id=strategy_id,
        stage=STAGE_DEV,
        sr_candidate=std["sharpe"],
        per_bar_returns=std["block_returns"],
        bars_per_year=bars_per_year_for_timeframe(entry["timeframe"]),
        median_hold_bars=std["median_hold_bars"],
        benchmark_close=bench,
        strategy_equity=std["equity"],
        net_profit_usdt=std["metrics"]["net_profit_usdt"],
        profit_factor=std["metrics"]["profit_factor"],
        n_trades=std["metrics"]["n_trades"],
        max_dd_pct=std["metrics"]["max_drawdown_pct"],
        sharpe_1x=std["net_sharpe"],
        sharpe_2x=dbl["net_sharpe"],
        cpcv_result=std["cpcv"],
    )
    survives_both = (
        std["verdict"].verdict == "keep" and dbl["verdict"].verdict == "keep"
    )
    dev_verdict = (
        "keep" if (gate.all_pass_per_trial and survives_both) else "retire"
    )
    if gate.reasons:
        print("  gate: " + " | ".join(gate.reasons))

    for tag, r in (("x1", std), ("x2", dbl)):
        m = r["metrics"]
        print(f"  {tag}: sr={r['sharpe']:.3f} dsr={r['dsr'].dsr:.4f} "
              f"net={m['net_profit_usdt']:+.1f} pf={m['profit_factor']:.2f} "
              f"dd={m['max_drawdown_pct']:.1f}% n={m['n_trades']} "
              f"fund={m['total_funding_usdt']:+.1f} "
              f"verdict={r['verdict'].verdict}")
    print(f"  FINAL (survive both) = {dev_verdict}")

    cpcv_result = std["cpcv"]
    v = std["verdict"]
    notes = (
        f"{strategy_id}: order-flow lab (owner decision Kanin 2026-11-28), "
        f"Variation #1 of {_setup_key(strategy_id)}, pre-registered in "
        "docs/orderflow_setups_spec.md and "
        "research/orderflow_lab_preregistration_2026-11.md BEFORE any return "
        "was computed. Substrate: Binance USDT-M perpetual aggTrades "
        "(checksum-verified), 1m bars + 5m footprint -> 15m causal signal "
        f"frame; execution venue remains OKX. COSTS verified {VERIFIED_ON} at "
        f"{FEE_SOURCES['usdm_fee_table']}: taker {TAKER_FEE:.4%} per side, "
        f"slippage {MIN_SLIPPAGE_TICKS} ticks per side, funding charged per "
        "settlement actually crossed. DUAL-COST GATE: x1 verdict "
        f"{std['verdict'].verdict} (sr {std['sharpe']:.4f}, net "
        f"{std['metrics']['net_profit_usdt']:+.2f}, pf "
        f"{std['metrics']['profit_factor']:.2f}, dd "
        f"{std['metrics']['max_drawdown_pct']:.1f}%); x2 verdict "
        f"{dbl['verdict'].verdict} (sr {dbl['sharpe']:.4f}, net "
        f"{dbl['metrics']['net_profit_usdt']:+.2f}); survives both = "
        f"{survives_both}. Funding: {std['funding']['settlements_crossed']} "
        f"settlements, {std['funding']['total_funding_usdt']:+.2f} USDT, "
        f"intervals seen {std['funding']['intervals_seen_hours']}h. "
        f"CPCV purge/embargo {CPCV_PURGE_BARS}/{CPCV_EMBARGO_BARS} bars "
        "(Phase 4.E ran 0/0; on an intraday substrate that is a leak). "
        f"Notional cap bound on {std['diagnostics']['n_notional_capped']} of "
        f"{std['diagnostics']['n_signals']} signals. "
        # BK-0022 rule 3: which null produced this row's DSR, and what the
        # old rule would have said, so the two stay comparable without a
        # trials.log schema change.
        + gate.notes_marker + "."
    )

    event = {
        "strategy_id": strategy_id,
        "variation_id": f"orderflow-lab-v1-{_setup_key(strategy_id)}",
        "trial_type": "full_cpcv",
        "params": params,
        "hypothesis": (
            f"{strategy_id}: order-flow lab Variation #1, locked in "
            "docs/orderflow_setups_spec.md before any return was computed."
        ),
        "split_holdout_start": entry["holdout_start"],
        "symbols": [entry["symbol"]],
        "n_trades": int(sum(cpcv_result.trades_per_path)),
        "sharpe": std["sharpe"],
        "cpcv": {
            "n_paths": len(cpcv_result.per_block_returns),
            "n_blocks": CPCV_N_BLOCKS,
            "k_held_out": CPCV_K_HELD_OUT,
            "purge_periods": CPCV_PURGE_BARS,
            "embargo_periods": CPCV_EMBARGO_BARS,
            "sharpe_distribution": cpcv_result.sharpe_distribution,
        },
        "dsr_validation": float(std["dsr"].dsr),
        "mintrl": (
            float(v.mintrl_required_at_eval)
            if np.isfinite(v.mintrl_required_at_eval) else None
        ),
        "buy_and_hold_sharpe": float(v.baseline_sharpe_at_eval),
        "notes": notes,
        "verdict": dev_verdict,
    }
    _trials.record_trial(
        event,
        per_bar_returns=std["block_returns"],
        per_bar_benchmark=dev_df["close"].pct_change().dropna().values.astype(float),
    )
    # Item 1 (2026-11-29): the per-bar series must actually be on disk.
    # lrv_ratio=1.0 is the FLOOR, so a missing series would silently buy
    # this design the loosest available gate.
    assert_series_persisted(event["trial_id"])
    print(f"  trial row {event['trial_id']} params_hash={event['params_hash']}")

    summary = {
        "strategy_id": strategy_id,
        "setup": _setup_key(strategy_id),
        "symbol": entry["symbol"],
        "dev_verdict": dev_verdict,
        "survives_both_costs": survives_both,
        "gate": {
            "all_pass_per_trial": gate.all_pass_per_trial,
            "dsr_pass": gate.dsr_pass,
            "economic_pass": gate.economic_pass,
            "n_family": gate.n_family, "n_used": gate.n_used,
            "lrv_ratio": gate.dsr.lrv_ratio,
            "median_hold_bars": gate.median_hold_bars,
            "reasons": list(gate.reasons),
            "criteria": gate.economic["criteria"],
        },
        "trial_id": event["trial_id"],
        "x1": {
            "sharpe": std["sharpe"], "dsr": float(std["dsr"].dsr),
            "verdict": std["verdict"].verdict, **std["metrics"],
            "funding": std["funding"], "diagnostics": std["diagnostics"],
        },
        "x2": {
            "sharpe": dbl["sharpe"], "dsr": float(dbl["dsr"].dsr),
            "verdict": dbl["verdict"].verdict, **dbl["metrics"],
        },
    }
    if out_dir is not None:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{strategy_id}.json").write_text(
            json.dumps(summary, indent=2, default=str), encoding="utf-8"
        )
        np.save(out_dir / f"{strategy_id}_blocks.npy", std["block_returns"])
    return summary
