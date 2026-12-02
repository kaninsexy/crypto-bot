"""Versioned ECONOMIC gate configuration.

The statistical gate lives in `backtest/verdict.py` (the verdict tree) and
`backtest/dsr.py` (DSR / MinTRL). This module holds the ECONOMIC gate: the
criteria a design must clear on money terms rather than on significance.

Why it is a separate, versioned module
--------------------------------------
Until 2026-11-29 these thresholds were module constants inside one trial
script (`scripts/run_orderflow_lab.py`), which made them invisible to any
other runner and impossible to version. They also used to be partly
redundant: under the pre-BK-0022 DSR null the inflated variance term made
DSR double as an economic bar by accident, so a weak-but-significant
design was caught twice.

BK-0022 removed that accident. The v3 null is a pure statistical-
significance gate, so a trivially small Sharpe can clear it given a long
enough sample. **The economic criteria below are therefore now
load-bearing in a way they were not before** — they are the only thing
standing between a statistically-clean-but-pointless design and a paper
deploy. That is why they are versioned and dated rather than inlined.

Version history
---------------
``v1-orderflow-2026-11-28`` — the order-flow lab's original criteria, as
  pre-registered: net profit > 0 on both symbols, profit factor >= 1.2,
  >= 200 trades, max drawdown <= 30 %, stable at 2x costs.

``v2-economic-2026-11-29`` — owner decision (Kanin, 2026-11), authorized
  in the BK-0022 follow-up. Forward-only; no existing verdict is revisited.
  - **Max drawdown cap 30 % -> 50 %.** The owner's stated tolerance: any
    loss under 50 % is acceptable if the expected profit is data-backed.
    This LOOSENS one criterion, and the two additions below are what keep
    the gate from getting weaker overall.
  - **New: net annualised Sharpe >= 0.5 at 1x costs AND > 0 at 2x.** The
    floor the old DSR null used to supply by accident, now explicit and
    stated in economic rather than statistical terms.
  - **New: beat BTC buy-and-hold on Sharpe OR on Calmar** (net CAGR / max
    drawdown) over the same dev window. A design that cannot beat holding
    the asset is not worth running, however significant it is. OR rather
    than AND because the two measure different things: Sharpe rewards
    smooth returns, Calmar rewards surviving the drawdown, and a design
    may legitimately win on one.
  - Unchanged: profit factor >= 1.2, the trade-count floor, the Reality
    Check, and holdout single-access.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

GATE_VERSION: str = "v2-economic-2026-11-29"
GATE_VERSION_NOTE: str = (
    "Owner decision Kanin 2026-11, authorized in the BK-0022 follow-up "
    "2026-11-29. Drawdown cap 30%->50% (owner tolerance: any loss under "
    "50% is acceptable if the expected profit is data-backed); NEW net "
    "annualised Sharpe >= 0.5 at 1x and > 0 at 2x; NEW must beat BTC "
    "buy-and-hold on Sharpe OR Calmar over the same dev window. Forward-"
    "only. PF >= 1.2, the trade floor, the Reality Check and holdout "
    "single-access are unchanged."
)

# ── Thresholds ───────────────────────────────────────────────────────────────

MIN_TRADES: int = 200
MIN_PROFIT_FACTOR: float = 1.2
MAX_DRAWDOWN_PCT: float = 50.0          # was 30.0 in v1
MIN_NET_SHARPE_1X: float = 0.5          # new in v2
MIN_NET_SHARPE_2X: float = 0.0          # new in v2, strict > 0

#: Every new trial must persist its per-bar dev return series (BK-0001
#: item 1, 2026-11-29). An absent series is what made `reversal`'s and
#: `trend-tsmom`'s LRV ratios unmeasurable, and `lrv_ratio = 1.0` is the
#: FLOOR — the least strict value possible — so a missing series silently
#: buys the design the loosest available gate. A trial whose series is
#: missing fails pre-flight.
PER_BAR_SERIES_REQUIRED: bool = True


def per_bar_returns_dir() -> Path:
    """Where the per-bar series live, resolved from `per_bar_store`.

    Deliberately NOT a constant duplicated here. `per_bar_store` owns the
    path, and a second copy in this module would be a second source of
    truth for one directory — the drift pattern that produced the two
    disagreeing sacred lists in BK-0023. It is also read at CALL time, so
    a test that redirects the store (`conftest._redirect_per_bar_store`)
    redirects this check with it instead of having the gate look in the
    real directory while the writer uses a temporary one.
    """
    from backtest import per_bar_store as _store

    return Path(_store._PER_BAR_DIR)


class GateError(RuntimeError):
    """An economic-gate pre-flight or evaluation failed structurally."""


# ── Per-bar series requirement (item 1) ──────────────────────────────────────

def assert_per_bar_series_persisted(
    trial_id: str, *, directory: Optional[Path] = None
) -> Path:
    """Raise unless the trial's per-bar return series is on disk.

    Called immediately after `trials.record_trial`. The check is on the
    ARTIFACT rather than on the caller's intent: passing
    `per_bar_returns=` and having the parquet actually land are different
    things, and `record_trial` deliberately warns rather than raises if
    the write fails (the row is its primary record).

    Returns the path on success so the caller can log it.
    """
    d = per_bar_returns_dir() if directory is None else Path(directory)
    path = d / f"{trial_id}.parquet"
    if not PER_BAR_SERIES_REQUIRED:
        return path
    if not path.exists():
        raise GateError(
            f"per-bar return series missing for trial {trial_id} at {path}. "
            "Every new trial must persist one (BK-0001 item 1, 2026-11-29): "
            "without it the family's Newey-West LRV ratio cannot be "
            "measured, and lrv_ratio=1.0 is the FLOOR — the least strict "
            "value available — so a missing series silently buys the "
            "loosest gate. Pass per_bar_returns= to record_trial."
        )
    return path


# ── Metric helpers ───────────────────────────────────────────────────────────

def annualised_sharpe(equity: pd.Series, bars_per_year: float) -> float:
    """Annualised Sharpe of an equity curve (rf = 0)."""
    if equity is None or len(equity) < 3:
        return float("nan")
    r = equity.pct_change().dropna().to_numpy(dtype=float)
    if r.size < 2:
        return float("nan")
    sd = float(np.std(r, ddof=1))
    if sd <= 0 or not math.isfinite(sd):
        return float("nan")
    return float(np.mean(r) / sd * math.sqrt(bars_per_year))


def max_drawdown_pct(equity: pd.Series) -> float:
    if equity is None or len(equity) < 2:
        return float("nan")
    eq = equity.to_numpy(dtype=float)
    peak = np.maximum.accumulate(eq)
    with np.errstate(divide="ignore", invalid="ignore"):
        dd = (eq - peak) / np.where(peak > 0, peak, np.nan)
    return float(-np.nanmin(dd) * 100.0)


def cagr_pct(equity: pd.Series, bars_per_year: float) -> float:
    """Compound annual growth rate of an equity curve, in per cent.

    Returns NaN when the curve ends at or below zero — a wiped-out pot has
    no meaningful growth rate, and reporting one would be fiction.
    """
    if equity is None or len(equity) < 2:
        return float("nan")
    eq = equity.to_numpy(dtype=float)
    if eq[0] <= 0 or eq[-1] <= 0:
        return float("nan")
    years = len(eq) / bars_per_year
    if years <= 0:
        return float("nan")
    return float(((eq[-1] / eq[0]) ** (1.0 / years) - 1.0) * 100.0)


def calmar(equity: pd.Series, bars_per_year: float) -> float:
    """Net CAGR / max drawdown. NaN when the drawdown is zero or the CAGR
    is undefined."""
    c = cagr_pct(equity, bars_per_year)
    dd = max_drawdown_pct(equity)
    if not math.isfinite(c) or not math.isfinite(dd) or dd <= 0:
        return float("nan")
    return float(c / dd)


def buy_and_hold_equity(close: pd.Series, pot: float = 10_000.0) -> pd.Series:
    """Buy-and-hold equity curve from a close series."""
    c = pd.Series(close).dropna().astype(float)
    if c.empty:
        return pd.Series(dtype=float)
    return pot * (c / float(c.iloc[0]))


@dataclass(frozen=True)
class BenchmarkStats:
    sharpe: float
    cagr_pct: float
    max_drawdown_pct: float
    calmar: float


def benchmark_stats(close: pd.Series, bars_per_year: float) -> BenchmarkStats:
    """Buy-and-hold statistics for the benchmark over the same window."""
    eq = buy_and_hold_equity(close)
    return BenchmarkStats(
        sharpe=annualised_sharpe(eq, bars_per_year),
        cagr_pct=cagr_pct(eq, bars_per_year),
        max_drawdown_pct=max_drawdown_pct(eq),
        calmar=calmar(eq, bars_per_year),
    )


# ── The gate ─────────────────────────────────────────────────────────────────

def evaluate_economic_gate(
    *,
    net_profit_usdt: float,
    profit_factor: float,
    n_trades: int,
    max_dd_pct: float,
    sharpe_1x: float,
    sharpe_2x: float,
    strategy_equity: Optional[pd.Series] = None,
    benchmark_close: Optional[pd.Series] = None,
    bars_per_year: float = 0.0,
) -> dict:
    """Apply the v2 economic gate. Returns one bool per criterion plus the
    values behind them, so a report can state WHY a design failed rather
    than only that it did.

    FAILS CLOSED. ``all_pass`` is False whenever ANY criterion is
    undecided (``None``), not merely when a decided one is False.

    The benchmark criterion is recorded as ``None`` when no benchmark
    series is supplied. Until 2026-11-29 ``all_pass`` ignored such
    criteria and was computed over the decided ones only, so a trial run
    without a benchmark reported ``all_pass=True`` on an incomplete gate —
    the gate reported a pass it had not actually applied. An undecided
    criterion now blocks the pass, and the caller must either supply the
    input or accept the failure. ``undecided`` names which ones, so the
    failure is actionable rather than opaque.
    """
    crit: dict[str, Optional[bool]] = {
        "net_profit_positive": bool(net_profit_usdt > 0),
        "profit_factor_ok": bool(profit_factor >= MIN_PROFIT_FACTOR),
        "trade_count_ok": bool(n_trades >= MIN_TRADES),
        "drawdown_ok": bool(
            math.isfinite(max_dd_pct) and max_dd_pct <= MAX_DRAWDOWN_PCT
        ),
        "net_sharpe_1x_ok": bool(
            math.isfinite(sharpe_1x) and sharpe_1x >= MIN_NET_SHARPE_1X
        ),
        "net_sharpe_2x_ok": bool(
            math.isfinite(sharpe_2x) and sharpe_2x > MIN_NET_SHARPE_2X
        ),
    }

    values: dict[str, object] = {
        "net_profit_usdt": float(net_profit_usdt),
        "profit_factor": float(profit_factor),
        "n_trades": int(n_trades),
        "max_drawdown_pct": float(max_dd_pct),
        "sharpe_1x": float(sharpe_1x),
        "sharpe_2x": float(sharpe_2x),
        "gate_version": GATE_VERSION,
        "thresholds": {
            "min_trades": MIN_TRADES,
            "min_profit_factor": MIN_PROFIT_FACTOR,
            "max_drawdown_pct": MAX_DRAWDOWN_PCT,
            "min_net_sharpe_1x": MIN_NET_SHARPE_1X,
            "min_net_sharpe_2x": MIN_NET_SHARPE_2X,
        },
    }

    if (
        strategy_equity is not None
        and benchmark_close is not None
        and bars_per_year > 0
        and len(strategy_equity) >= 3
        and len(benchmark_close) >= 3
    ):
        bm = benchmark_stats(benchmark_close, bars_per_year)
        s_sharpe = annualised_sharpe(strategy_equity, bars_per_year)
        s_calmar = calmar(strategy_equity, bars_per_year)
        beats_sharpe = (
            math.isfinite(s_sharpe) and math.isfinite(bm.sharpe)
            and s_sharpe > bm.sharpe
        )
        beats_calmar = (
            math.isfinite(s_calmar) and math.isfinite(bm.calmar)
            and s_calmar > bm.calmar
        )
        crit["beats_benchmark"] = bool(beats_sharpe or beats_calmar)
        values["benchmark"] = {
            "bm_sharpe": bm.sharpe, "bm_cagr_pct": bm.cagr_pct,
            "bm_max_dd_pct": bm.max_drawdown_pct, "bm_calmar": bm.calmar,
            "strategy_sharpe": s_sharpe, "strategy_calmar": s_calmar,
            "beats_on_sharpe": beats_sharpe, "beats_on_calmar": beats_calmar,
        }
    else:
        crit["beats_benchmark"] = None
        values["benchmark"] = None

    undecided = [k for k, v in crit.items() if v is None]
    # FAIL CLOSED: every criterion must be decided AND True.
    all_pass = bool(crit) and not undecided and all(
        v is True for v in crit.values()
    )
    return {
        "criteria": crit,
        "values": values,
        "all_pass": bool(all_pass),
        "undecided": undecided,
    }
