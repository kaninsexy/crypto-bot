"""The ONE entry point every new trial passes through.

Owner authorization 2026-11-29 (megaloop STAGE 0b). Before this module, a
trial's gates were assembled by each trial script: one called
`dsr_from_cpcv_result`, another `compute_verdict`, a third applied economic
thresholds from its own module constants, and whether the per-bar return
series got persisted depended on whether that script happened to pass
`per_bar_returns=`. Several scripts, several slightly different gates.

`apply_trial_gates` is the single place that applies, together:

1. **DSR v3** — the sampling-variance null with the Newey-West HAC
   correction (BK-0022), using the PER-FAMILY N allowance (BK-0001).
2. **Economic gate v2** — `backtest/gate_config.py`, including the BTC
   buy-and-hold benchmark over the same window. The benchmark is
   REQUIRED, not optional: the gate fails closed on an undecided
   criterion, so omitting it would simply fail the trial.
3. **The per-bar dev return series** — required as an input, and verified
   on disk after the row is written (`assert_series_persisted`).
4. **`median_hold_bars`** — required, because it sets the Bartlett lag
   `max(48, median_hold_bars)`, and defaulting it to 0 would silently hand
   the trial the shortest lag and therefore the loosest LRV ratio.

WHAT THIS MODULE DOES NOT DO
The White Reality Check is deliberately absent. It is a statistic ACROSS a
batch's candidates, so it cannot be computed from one trial's inputs; the
caller runs it over the batch and ANDs it with each trial's
`all_pass_per_trial`. That attribute is named that way so a caller cannot
mistake it for the whole gate.

FAIL CLOSED, AND LOUDLY
A missing series, a missing benchmark, or an unsupplied `median_hold_bars`
raises `PreflightError` BEFORE any statistic is computed. A gate that
quietly substitutes a default for a missing input is not a gate — it is a
gate-shaped object that reports passes it never tested.
"""

from __future__ import annotations

import math
import pathlib
import re
import warnings
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
import pandas as pd

from backtest import families as _families
from backtest import gate_config as _gate
from backtest.dsr import (
    DSRResult,
    deflated_sharpe,
    dsr_from_cpcv_result,
    dsr_notes_marker,
)

#: Stages a trial can be gated at.
STAGE_DEV: str = "dev"
STAGE_FINAL_GATE: str = "final_gate"
_VALID_STAGES = frozenset({STAGE_DEV, STAGE_FINAL_GATE})

#: DSR pass threshold. Matches verdict.py's default.
DSR_THRESHOLD: float = 0.95

#: Minimum usable per-bar return series length. Below this the DSR's own
#: sample floor would reject it anyway; refusing here names the real reason
#: instead of surfacing a DSRError about moments.
MIN_SERIES_LEN: int = 30


class PreflightError(RuntimeError):
    """A trial cannot be gated because a required input is missing."""


@dataclass(frozen=True)
class TrialGateResult:
    """Outcome of the per-trial gates.

    `all_pass_per_trial` is NOT the whole gate: the batch-level White
    Reality Check is the caller's to apply and AND in.
    """
    strategy_id: str
    stage: str
    dsr: DSRResult
    dsr_pass: bool
    economic: dict
    economic_pass: bool
    all_pass_per_trial: bool
    median_hold_bars: int
    notes_marker: str
    reasons: tuple[str, ...] = field(default_factory=tuple)
    #: BK-0025: this strategy's prior rows computed on a DIFFERENT dev
    #: window from the manifest's current one. Non-empty means this trial
    #: is NOT a replication of those rows on the same data; the count is
    #: also written into ``notes_marker`` so the row itself records it.
    window_drift: tuple[dict, ...] = field(default_factory=tuple)

    @property
    def n_family(self) -> int:
        return self.dsr.n_family

    @property
    def n_used(self) -> int:
        return self.dsr.n_used


def _require_series(name: str, arr) -> np.ndarray:
    if arr is None:
        raise PreflightError(
            f"{name} is required. Every new trial must supply and persist "
            "its per-bar return series: without it the family's Newey-West "
            "LRV ratio cannot be measured, and lrv_ratio=1.0 is the FLOOR "
            "(the least strict value available), so a missing series "
            "silently buys the loosest gate."
        )
    a = np.asarray(arr, dtype=float)
    if a.size < MIN_SERIES_LEN:
        raise PreflightError(
            f"{name} has {a.size} points; need >= {MIN_SERIES_LEN}."
        )
    if not np.all(np.isfinite(a)):
        raise PreflightError(f"{name} contains non-finite values.")
    return a


def apply_trial_gates(
    *,
    strategy_id: str,
    stage: str,
    sr_candidate: float,
    per_bar_returns,
    bars_per_year: float,
    median_hold_bars: Optional[int],
    benchmark_close: Optional[pd.Series],
    strategy_equity: Optional[pd.Series],
    net_profit_usdt: float,
    profit_factor: float,
    n_trades: int,
    max_dd_pct: float,
    sharpe_1x: float,
    sharpe_2x: float,
    cpcv_result=None,
    dsr_threshold: float = DSR_THRESHOLD,
) -> TrialGateResult:
    """Apply every per-trial gate. Raises `PreflightError` on a missing input.

    Args:
      stage:            ``"dev"`` (a full_cpcv row; ``cpcv_result``
                        required) or ``"final_gate"`` (one holdout window).
      per_bar_returns:  the series that will be persisted with the row.
      median_hold_bars: measured, not assumed. Sets the Bartlett lag.
      benchmark_close:  BTC buy-and-hold close series over the SAME window.
      strategy_equity:  the strategy's equity curve, for Sharpe / Calmar.
      sharpe_1x/2x:     net annualised Sharpe at both cost levels.
    """
    if stage not in _VALID_STAGES:
        raise PreflightError(
            f"unknown stage {stage!r}; expected one of {sorted(_VALID_STAGES)}"
        )
    series = _require_series("per_bar_returns", per_bar_returns)
    if median_hold_bars is None:
        raise PreflightError(
            "median_hold_bars is required. It sets the Bartlett lag "
            "max(48, median_hold_bars); defaulting it to 0 would hand the "
            "trial the shortest lag and so the loosest LRV ratio."
        )
    if benchmark_close is None or len(pd.Series(benchmark_close).dropna()) < 3:
        raise PreflightError(
            "benchmark_close is required: the economic gate's "
            "beat-BTC-buy-and-hold criterion fails closed without it, so a "
            "trial run without a benchmark cannot pass. Supply the BTC "
            "close series over the same window."
        )
    if stage == STAGE_DEV and cpcv_result is None:
        raise PreflightError("stage='dev' requires a cpcv_result.")
    if not math.isfinite(bars_per_year) or bars_per_year <= 0:
        raise PreflightError(f"bars_per_year must be > 0; got {bars_per_year}")

    reasons: list[str] = []

    # ── 1. DSR v3, per-family N allowance ──────────────────────────────
    if stage == STAGE_DEV:
        dsr_res = dsr_from_cpcv_result(
            result=cpcv_result,
            strategy_id=strategy_id,
            sr_candidate=sr_candidate,
            bars_per_year=bars_per_year,
            median_hold_bars=int(median_hold_bars),
        )
    else:
        fam = _families.family_sharpe_stats(strategy_id)
        n_family = max(fam.n_trials + 1, 1)
        n_used = _families.n_trials_allowance(fam.family, n_family)
        dsr_res = deflated_sharpe(
            sr_candidate=sr_candidate,
            returns=series,
            n_trials=n_used,
            bars_per_year=bars_per_year,
            sr_var_trials=fam.sr_var,
            median_hold_bars=int(median_hold_bars),
            n_family=n_family,
        )

    dsr_pass = bool(math.isfinite(dsr_res.dsr) and dsr_res.dsr >= dsr_threshold)
    if not dsr_pass:
        reasons.append(
            f"DSR {dsr_res.dsr:.4f} < {dsr_threshold} "
            f"(N used {dsr_res.n_used}, lrv {dsr_res.lrv_ratio:.3f})"
        )

    # ── 2. Economic gate v2, benchmark REQUIRED ────────────────────────
    econ = _gate.evaluate_economic_gate(
        net_profit_usdt=net_profit_usdt,
        profit_factor=profit_factor,
        n_trades=n_trades,
        max_dd_pct=max_dd_pct,
        sharpe_1x=sharpe_1x,
        sharpe_2x=sharpe_2x,
        strategy_equity=strategy_equity,
        benchmark_close=benchmark_close,
        bars_per_year=bars_per_year,
    )
    if econ["undecided"]:
        raise PreflightError(
            f"economic gate left {econ['undecided']} undecided; the gate "
            "fails closed, so the trial cannot be scored. Supply the "
            "missing inputs."
        )
    if not econ["all_pass"]:
        failed = [k for k, v in econ["criteria"].items() if v is not True]
        reasons.append("economic gate failed: " + ", ".join(failed))

    # ── 3. BK-0025 window comparability (a signal, never a gate) ──────
    # A trial always runs on the manifest's CURRENT window. If the same
    # strategy has rows on an earlier window, a side-by-side reading of the
    # two Sharpes compares different data, and the old window cannot be
    # re-measured (it now overlaps the holdout). Say so at write time.
    cur = _families.current_window(strategy_id)
    drift = tuple(_families.window_drift(strategy_id, cur)) if cur else ()
    drift_marker = ""
    if drift:
        olds = sorted({d["row_window"][:10] for d in drift})
        drift_marker = (
            f"; window_drift={len(drift)} prior row(s) on dev window(s) "
            f"ending {','.join(olds)} vs current {cur[:10]} (BK-0025: not "
            "comparable)"
        )
        warnings.warn(
            f"[trial_gates] {strategy_id}: {len(drift)} prior row(s) were "
            f"computed on dev window(s) ending {', '.join(olds)}; the "
            f"manifest window now ends {cur[:10]}. This trial is NOT a "
            "replication of those rows on the same data (BK-0025).",
            stacklevel=2,
        )

    return TrialGateResult(
        strategy_id=strategy_id,
        stage=stage,
        dsr=dsr_res,
        dsr_pass=dsr_pass,
        economic=econ,
        economic_pass=bool(econ["all_pass"]),
        all_pass_per_trial=bool(dsr_pass and econ["all_pass"]),
        median_hold_bars=int(median_hold_bars),
        notes_marker=(
            dsr_notes_marker(dsr_res) + f"; gate_version={_gate.GATE_VERSION}"
            + drift_marker
        ),
        reasons=tuple(reasons),
        window_drift=drift,
    )


# ── The benchmark the economic gate requires ─────────────────────────────────

#: Where BTC closes come from, by substrate tag.
_BTC_UM_KLINES = pathlib.Path("backtest/cache/binance_um/klines")
_BTC_OKX_OHLCV = pathlib.Path("backtest/cache/ohlcv")


def btc_benchmark_close(
    start,
    end,
    *,
    timeframe: str = "1d",
    substrate: str = "binance_um",
) -> pd.Series:
    """BTC closes over ``[start, end)`` for the buy-and-hold benchmark.

    Read straight from the parquet caches rather than through
    ``backtest.cache.load_or_download_ohlcv``, for two reasons. The cache
    loader can reach the NETWORK for a month it does not hold, which would
    make a gate's benchmark depend on when it ran; and it enforces the dev
    cutoff, which is correct for a strategy's own data but would refuse the
    benchmark during a legitimate ``final_gate``.

    This is NOT a holdout read of the strategy under test. It reads BTC's
    price, which no manifest entry gates and which every final_gate needs
    in order to answer "did this beat holding the asset over the same
    window". The strategy's own holdout read stays the single audited one
    through ``backtest/holdout.py``.

    Raises `PreflightError` rather than returning something empty, so a
    missing benchmark fails the trial instead of silently leaving the
    criterion undecided.
    """
    substrate = substrate.lower()
    if substrate == "binance_um":
        path = _BTC_UM_KLINES / f"BTCUSDT_{timeframe}.parquet"
        if not path.exists():
            raise PreflightError(
                f"no BTC benchmark klines at {path}. Populate with "
                "`python scripts/prefetch_binance_um.py --symbols BTCUSDT "
                f"--intervals {timeframe}`."
            )
        df = pd.read_parquet(path)
    elif substrate == "okx":
        cands = sorted(_BTC_OKX_OHLCV.glob(f"BTC-USDT_{timeframe}_*.parquet"))
        if not cands:
            raise PreflightError(
                f"no BTC benchmark cache for {timeframe} in {_BTC_OKX_OHLCV}"
            )
        def _months(q):
            m = re.search(r"_(\d+)mo\.parquet$", q.name)
            return int(m.group(1)) if m else 0
        df = pd.read_parquet(max(cands, key=_months))
    else:
        raise PreflightError(f"unknown benchmark substrate {substrate!r}")

    idx = pd.DatetimeIndex(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    close = pd.Series(df["close"].to_numpy(dtype=float), index=idx).sort_index()
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    if lo.tz is None:
        lo = lo.tz_localize("UTC")
    if hi.tz is None:
        hi = hi.tz_localize("UTC")
    out = close[(close.index >= lo) & (close.index < hi)].dropna()
    if len(out) < 3:
        raise PreflightError(
            f"BTC benchmark over [{lo}, {hi}) has {len(out)} points "
            f"(substrate {substrate}, timeframe {timeframe}); need >= 3."
        )
    return out


def assert_series_persisted(trial_id: str) -> None:
    """Verify the per-bar series landed on disk after `record_trial`.

    Separate from `apply_trial_gates` because a trial_id only exists once
    the row is written. Checks the ARTIFACT, not the caller's intent:
    `record_trial` warns rather than raises if the parquet write fails, so
    passing `per_bar_returns=` and having it land are different things.
    """
    _gate.assert_per_bar_series_persisted(trial_id)
