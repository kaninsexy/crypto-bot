"""STAGE 0 — the shared trial gate, and the rule that nothing bypasses it.

Owner authorization 2026-11-29 (megaloop STAGE 0). Covers 0a (the economic
gate fails closed), 0b/0c (the shared entry point and its wiring) and 0d
(no new trial script may skip it).
"""

from __future__ import annotations

import math
import pathlib
import re

import numpy as np
import pandas as pd
import pytest

from backtest import gate_config as G
from backtest import trial_gates as T

REPO = pathlib.Path(__file__).resolve().parents[2]
BPY_1D = 365.25


# ── 0a: the economic gate fails closed on an undecided criterion ────────────

def test_all_other_criteria_passing_plus_no_benchmark_is_not_a_pass():
    """THE 0a defect. Every decided criterion passes; the benchmark is
    undecided because no series was supplied. all_pass must be False.

    Before 2026-11-29 all_pass was computed over the DECIDED criteria only,
    so this returned True — the gate reported a pass on a criterion it had
    never applied."""
    r = G.evaluate_economic_gate(
        net_profit_usdt=5_000.0, profit_factor=2.0, n_trades=800,
        max_dd_pct=10.0, sharpe_1x=1.5, sharpe_2x=1.0,
        strategy_equity=None, benchmark_close=None, bars_per_year=0.0,
    )
    assert r["criteria"]["beats_benchmark"] is None
    assert r["undecided"] == ["beats_benchmark"]
    assert r["all_pass"] is False, "undecided criterion must block the pass"


def test_all_criteria_decided_and_true_is_a_pass():
    """The counterpart: with the benchmark supplied and beaten, it passes.
    Without this, the test above would also hold for a gate that never
    passes anything."""
    rng = np.random.default_rng(1)
    idx = pd.date_range("2021-01-01", periods=1200, freq="1D", tz="UTC")
    strat = pd.Series(
        10_000 * np.cumprod(1 + rng.normal(4e-4, 2e-3, 1200)), index=idx
    )
    bench = pd.Series(
        100 * np.cumprod(1 + rng.normal(-2e-4, 2e-2, 1200)), index=idx
    )
    r = G.evaluate_economic_gate(
        net_profit_usdt=5_000.0, profit_factor=2.0, n_trades=800,
        max_dd_pct=10.0, sharpe_1x=1.5, sharpe_2x=1.0,
        strategy_equity=strat, benchmark_close=bench, bars_per_year=BPY_1D,
    )
    assert r["undecided"] == []
    assert r["all_pass"] is True


def test_docstring_states_the_fail_closed_rule():
    doc = G.evaluate_economic_gate.__doc__ or ""
    assert "FAILS CLOSED" in doc
    assert "undecided" in doc


# ── 0b: the shared entry point refuses missing inputs ───────────────────────

def _ok_kwargs(**over):
    rng = np.random.default_rng(2)
    idx = pd.date_range("2021-01-01", periods=900, freq="1D", tz="UTC")
    base = dict(
        strategy_id="VWAP",
        stage=T.STAGE_FINAL_GATE,
        sr_candidate=1.2,
        per_bar_returns=rng.normal(3e-4, 2e-3, 900),
        bars_per_year=BPY_1D,
        median_hold_bars=7,
        benchmark_close=pd.Series(
            100 * np.cumprod(1 + rng.normal(0, 2e-2, 900)), index=idx
        ),
        strategy_equity=pd.Series(
            10_000 * np.cumprod(1 + rng.normal(3e-4, 2e-3, 900)), index=idx
        ),
        net_profit_usdt=3_000.0,
        profit_factor=1.6,
        n_trades=400,
        max_dd_pct=18.0,
        sharpe_1x=1.2,
        sharpe_2x=0.6,
    )
    base.update(over)
    return base


def test_missing_benchmark_is_a_preflight_failure():
    with pytest.raises(T.PreflightError, match="benchmark_close is required"):
        T.apply_trial_gates(**_ok_kwargs(benchmark_close=None))


def test_missing_series_is_a_preflight_failure():
    with pytest.raises(T.PreflightError, match="per_bar_returns is required"):
        T.apply_trial_gates(**_ok_kwargs(per_bar_returns=None))


def test_unsupplied_median_hold_is_a_preflight_failure():
    """Not defaulted to 0: that would hand the trial the shortest Bartlett
    lag and so the loosest LRV ratio."""
    with pytest.raises(T.PreflightError, match="median_hold_bars is required"):
        T.apply_trial_gates(**_ok_kwargs(median_hold_bars=None))


def test_dev_stage_requires_a_cpcv_result():
    with pytest.raises(T.PreflightError, match="requires a cpcv_result"):
        T.apply_trial_gates(**_ok_kwargs(stage=T.STAGE_DEV, cpcv_result=None))


def test_unknown_stage_is_refused():
    with pytest.raises(T.PreflightError, match="unknown stage"):
        T.apply_trial_gates(**_ok_kwargs(stage="probably_fine"))


def test_short_series_is_refused_by_name():
    with pytest.raises(T.PreflightError, match="need >="):
        T.apply_trial_gates(**_ok_kwargs(per_bar_returns=np.zeros(5)))


def test_non_finite_series_is_refused():
    r = np.random.default_rng(3).normal(0, 1e-3, 500)
    r[10] = np.nan
    with pytest.raises(T.PreflightError, match="non-finite"):
        T.apply_trial_gates(**_ok_kwargs(per_bar_returns=r))


def test_gate_result_reports_both_halves_and_a_marker():
    res = T.apply_trial_gates(**_ok_kwargs())
    assert isinstance(res.dsr_pass, bool)
    assert isinstance(res.economic_pass, bool)
    assert res.all_pass_per_trial == (res.dsr_pass and res.economic_pass)
    assert "dsr_null=" in res.notes_marker
    assert "gate_version=" in res.notes_marker
    assert "median_hold_bars=7" in res.notes_marker
    assert res.n_used >= res.n_family


def test_a_failing_gate_says_why():
    res = T.apply_trial_gates(**_ok_kwargs(n_trades=3, profit_factor=0.4))
    assert res.economic_pass is False
    assert res.reasons, "a failed gate must give reasons"
    assert any("economic gate failed" in r for r in res.reasons)


def test_all_pass_per_trial_excludes_the_reality_check_by_name():
    """The Reality Check is a BATCH statistic and cannot live here. The
    attribute name has to say so, or a caller will treat one trial's result
    as the whole gate."""
    assert hasattr(T.TrialGateResult, "__annotations__")
    assert "all_pass_per_trial" in T.TrialGateResult.__annotations__
    assert "Reality Check" in (T.__doc__ or "")


# ── the benchmark loader ────────────────────────────────────────────────────

def test_btc_benchmark_loads_and_is_sliced():
    c = T.btc_benchmark_close("2021-01-01", "2022-01-01", timeframe="1d")
    assert len(c) > 300
    assert str(c.index[0].date()).startswith("2021-01")
    assert c.index[-1] < pd.Timestamp("2022-01-01", tz="UTC")


def test_btc_benchmark_refuses_an_empty_window():
    with pytest.raises(T.PreflightError, match="need >= 3"):
        T.btc_benchmark_close("2035-01-01", "2035-02-01", timeframe="1d")


def test_btc_benchmark_refuses_an_unknown_substrate():
    with pytest.raises(T.PreflightError, match="unknown benchmark substrate"):
        T.btc_benchmark_close("2021-01-01", "2022-01-01", substrate="vibes")


# ── 0d: no new trial script may bypass the shared gate ──────────────────────

#: Scripts that wrote trials.log rows BEFORE 2026-11-29. They are
#: grandfathered: their rows exist and are never re-verdicted, and rewiring
#: a closed phase's script would change nothing on disk while risking its
#: reproducibility.
#:
#: ANY script added after that date is, by construction, absent from this
#: set — which is what makes the check below bite on new work rather than
#: on history. Do not add to this list to silence the test; wire the script
#: to `apply_trial_gates` instead.
GRANDFATHERED_TRIAL_SCRIPTS: frozenset[str] = frozenset({
    "discovery_deleveraging_reversal.py",
    "discovery_funding_dispersion.py",
    "discovery_listing_flow.py",
    "phase4e_trial_common.py",
    "phase_4b_full_cpcv_v1.py",
    "phase_4b_gate2_audit.py",
    "phase_4b_holdout_v1.py",
    "phase_4b_smoke_v1.py",
    "phase_4b_v2_full_cpcv.py",
    "phase_4b_v2b_full_cpcv.py",
    "phase_4b_v2b_holdout.py",
    "run_altcoin_season_rotation_trial.py",
    "run_attention_momentum_trial.py",
    "run_contrarian_search_volume_spike_trial.py",
    "run_cross_sectional_funding_rate_carry_trial.py",
    "run_cross_sectional_momentum_trial.py",
    "run_cross_sectional_residual_reversal_trial.py",
    "run_cross_sectional_reversal_trial.py",
    "run_cross_sectional_skewness_trial.py",
    "run_crypto_dual_momentum_trial.py",
    "run_crypto_sector_rotation_trial.py",
    "run_daily_cross_sectional_reversal_trial.py",
    "run_day_of_week_seasonality_trial.py",
    "run_dex_flow_spillover_trial.py",
    "run_exchange_listing_drift_trial.py",
    "run_exchange_netflow_reversal_trial.py",
    "run_grid_phase4a_trial.py",
    "run_hurst_exponent_regime_switch_trial.py",
    "run_idiosyncratic_residual_tsmom_trial.py",
    "run_illiquidity_premium_trial.py",
    "run_intraday_jump_reversal_trial.py",
    "run_intraday_momentum_reversal_trial.py",
    "run_intraday_seasonality_effects_trial.py",
    "run_liquidity_conditioned_reversal_trial.py",
    "run_market_state_conditioned_momentum_trial.py",
    "run_meanreversion_btc_residual_phase4a_trial.py",
    "run_news_sentiment_momentum_trial.py",
    "run_on_chain_metric_models_trial.py",
    "run_overnight_session_reversal_trial.py",
    "run_pairs_trading_cointegration_trial.py",
    "run_passive_overlay.py",
    "run_put_call_ratio_contrarian_trial.py",
    "run_short_term_cross_sectional_momentum_trial.py",
    "run_social_sentiment_momentum_trial.py",
    "run_supertrend_phase4a_trial.py",
    "run_trendfollowing_multi_phase4a_trial.py",
    "run_trial_queue.py",
    "run_volatility_scaled_tsmom_trial.py",
    "run_volume_weighted_tsmom_trial.py",
})

_RECORD_TRIAL = re.compile(r"\brecord_trial\s*\(")
_APPLY_GATES = re.compile(r"\bapply_trial_gates\b")


def _trial_scripts(directory: pathlib.Path | None = None) -> list[pathlib.Path]:
    """Every script under scripts/ that WRITES a trials.log row.

    "Writes a row" is the right definition of a trial script — narrower
    than "looks like a trial" and impossible to dodge by naming, because a
    row can only be written through `record_trial`.
    """
    d = (REPO / "scripts") if directory is None else pathlib.Path(directory)
    out = []
    for p in sorted(d.glob("*.py")):
        try:
            txt = p.read_text(encoding="utf-8")
        except Exception:  # noqa: BLE001
            continue
        if _RECORD_TRIAL.search(txt):
            out.append(p)
    return out


def test_every_new_trial_script_calls_apply_trial_gates():
    offenders = []
    for p in _trial_scripts():
        if p.name in GRANDFATHERED_TRIAL_SCRIPTS:
            continue
        if not _APPLY_GATES.search(p.read_text(encoding="utf-8")):
            offenders.append(p.name)
    assert not offenders, (
        "these trial scripts write a trials.log row without passing through "
        f"backtest.trial_gates.apply_trial_gates: {offenders}. Wire them to "
        "the shared gate; do NOT add them to GRANDFATHERED_TRIAL_SCRIPTS, "
        "which exists only for scripts that predate 2026-11-29."
    )


def test_the_0d_check_can_fail(tmp_path):
    """Prove the scan bites, and that it DISCRIMINATES.

    A planted script that writes a row without the gate must be caught --
    otherwise the test above could pass simply because the scan finds
    nothing. A planted script that DOES call the gate must not be caught,
    and a script that writes no row must not even be scanned.
    """
    def _write(name: str, *lines: str) -> None:
        (tmp_path / name).write_text("\n".join(lines) + "\n", encoding="utf-8")

    _write(
        "run_sneaky_trial.py",
        "from backtest.trials import record_trial",
        "record_trial({})",
    )
    _write(
        "run_proper_trial.py",
        "from backtest.trials import record_trial",
        "from backtest.trial_gates import apply_trial_gates",
        "apply_trial_gates()",
        "record_trial({})",
    )
    _write("not_a_trial.py", "print('hi')")

    found = {q.name for q in _trial_scripts(tmp_path)}
    assert found == {"run_sneaky_trial.py", "run_proper_trial.py"}

    offenders = [
        q.name for q in _trial_scripts(tmp_path)
        if not _APPLY_GATES.search(q.read_text(encoding="utf-8"))
    ]
    assert offenders == ["run_sneaky_trial.py"]



def test_the_two_wired_scripts_are_not_grandfathered():
    """The scripts STAGE 0c rewired must be subject to the check, not
    exempted by it."""
    for name in ("orderflow_lab_common.py", "run_orderflow_holdout.py"):
        assert name not in GRANDFATHERED_TRIAL_SCRIPTS
        txt = (REPO / "scripts" / name).read_text(encoding="utf-8")
        assert _APPLY_GATES.search(txt), f"{name} must call apply_trial_gates"


def test_runner_final_gate_calls_the_shared_gate():
    txt = (REPO / "backtest" / "runner.py").read_text(encoding="utf-8")
    assert "apply_trial_gates" in txt
    assert "assert_series_persisted" in txt
