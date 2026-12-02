"""BK-0025 — Sharpes from different dev windows are not pooled or compared.

A manifest regeneration moves a strategy's holdout_start, so rows written
before and after it measured different dev windows. Found 2026-11-29
(megaloop STAGE 1): CryptoDualMomentum +1.9006 on a window ending 2025-09-22
and a replication on one ending 2025-05-01, pooled into one V[SR] by
`families.family_sharpe_stats` as if comparable.

Rule under test (owner 2026-12-02, applied per families.py's BK-0025 block):
a superseded-window row leaves the V pool and is recorded with a reason; it
STILL counts in N. Every exclusion assertion has a companion where the
condition is absent and nothing is excluded, so no check here can only pass.
"""

from __future__ import annotations

import json
import math
import warnings

import pytest

import backtest.families as families
import backtest.holdout as holdout
import backtest.trials as trials

OLD = "2025-09-22T00:00:00+00:00"
NEW = "2025-05-01T00:00:00+00:00"


@pytest.fixture
def iso(tmp_path, monkeypatch):
    """Taxonomy, trials.log and access log redirected to tmp_path; the
    manifest's current window is supplied per test via `windows`."""
    fam_path = tmp_path / "strategy_families.json"
    log_path = tmp_path / "trials.log"
    acc_path = tmp_path / "holdout_access.log"
    log_path.touch()
    acc_path.touch()
    fam_path.write_text(json.dumps({
        "A": {"family": "reversal"},
        "B": {"family": "reversal"},
        "C": {"family": "reversal"},
    }), encoding="utf-8")
    monkeypatch.setattr(families, "_FAMILIES_PATH", fam_path)
    monkeypatch.setattr(trials, "_TRIALS_LOG_PATH", log_path)
    monkeypatch.setattr(holdout, "_ACCESS_LOG_PATH", acc_path)
    windows: dict[str, str | None] = {}
    monkeypatch.setattr(families, "current_window", lambda sid: windows.get(sid))
    return {"log": log_path, "acc": acc_path, "windows": windows}


def _row(path, sid, sharpe, window=None, ts=None, tid=None,
         trial_type="full_cpcv"):
    row = {"strategy_id": sid, "trial_type": trial_type, "sharpe": sharpe,
           "trial_id": tid or f"{sid}-{sharpe}"}
    if window is not None:
        row["split_holdout_start"] = window
    if ts is not None:
        row["ts"] = ts
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


def _stats(sid="A"):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return families.family_sharpe_stats(sid)


# ── the defect, and its companion ───────────────────────────────────────────

def test_superseded_window_row_leaves_v_but_stays_in_n(iso):
    iso["windows"].update({"A": NEW, "B": NEW})
    _row(iso["log"], "A", 5.0, OLD)   # A's pre-regeneration row
    _row(iso["log"], "A", 1.0, NEW)   # A re-run on the current window
    _row(iso["log"], "B", 2.0, NEW)
    s = _stats()
    assert sorted(s.sharpes) == [1.0, 2.0]
    assert s.n_trials == 3, "a regeneration does not untry a trial"
    assert s.sr_var == pytest.approx(0.25)
    assert len(s.excluded_superseded_window) == 1
    ex = s.excluded_superseded_window[0]
    assert ex["strategy_id"] == "A" and ex["sharpe"] == 5.0
    assert ex["row_window"] == OLD and ex["current_window"] == NEW
    assert "BK-0025" in ex["reason"]


def test_companion_same_window_excludes_nothing(iso):
    """Same three Sharpes, all on one window: the pre-fix pooling, intact."""
    iso["windows"].update({"A": NEW, "B": NEW})
    _row(iso["log"], "A", 5.0, NEW)
    _row(iso["log"], "A", 1.0, NEW)
    _row(iso["log"], "B", 2.0, NEW)
    s = _stats()
    assert sorted(s.sharpes) == [1.0, 2.0, 5.0]
    assert s.n_trials == 3
    assert s.excluded_superseded_window == ()


def test_strategy_never_rerun_on_new_window_keeps_its_only_draw(iso):
    """Not superseded: nothing measured the current window, so the old row
    is the strategy's only Sharpe and stays in V as well as N."""
    iso["windows"].update({"A": NEW, "B": NEW})
    _row(iso["log"], "A", 5.0, OLD)
    _row(iso["log"], "B", 2.0, NEW)
    s = _stats()
    assert sorted(s.sharpes) == [2.0, 5.0]
    assert s.excluded_superseded_window == ()


def test_cpcverror_row_on_current_window_still_supersedes(iso):
    """CryptoDualMomentum's shape: the re-run raised CPCVError (NaN Sharpe),
    which still proves the current window was measured."""
    iso["windows"].update({"A": NEW, "B": NEW, "C": NEW})
    _row(iso["log"], "A", 5.0, OLD)
    _row(iso["log"], "A", float("nan"), NEW)
    _row(iso["log"], "B", 2.0, NEW)
    _row(iso["log"], "C", 1.0, NEW)
    s = _stats()
    assert sorted(s.sharpes) == [1.0, 2.0]
    assert s.n_trials == 3  # 5.0 counted; NaN never was
    assert [e["sharpe"] for e in s.excluded_superseded_window] == [5.0]


def test_unknown_window_is_never_a_mismatch(iso):
    iso["windows"].update({"A": NEW, "B": NEW})
    _row(iso["log"], "A", 5.0)          # no split_holdout_start, no ts
    _row(iso["log"], "A", 1.0, NEW)
    _row(iso["log"], "B", 2.0, NEW)
    s = _stats()
    assert sorted(s.sharpes) == [1.0, 2.0, 5.0]


def test_row_without_window_is_placed_by_access_log_replay(iso):
    """A legacy row with only a ts gets the window of the last regeneration
    of its strategy at or before that ts."""
    with iso["acc"].open("a", encoding="utf-8") as f:
        f.write(json.dumps({"ts": "2026-05-01T00:00:00+00:00",
                            "strategy_id": "A", "regenerated": True,
                            "old_holdout_start": "x",
                            "new_holdout_start": OLD}) + "\n")
        f.write(json.dumps({"ts": "2026-06-11T00:00:00+00:00",
                            "strategy_id": "A", "regenerated": True,
                            "old_holdout_start": OLD,
                            "new_holdout_start": NEW}) + "\n")
    iso["windows"].update({"A": NEW, "B": NEW})
    _row(iso["log"], "A", 5.0, ts="2026-05-08T00:00:00+00:00")  # -> OLD
    _row(iso["log"], "A", 1.0, ts="2026-07-01T00:00:00+00:00")  # -> NEW
    _row(iso["log"], "B", 2.0, NEW)
    assert families.row_window({"strategy_id": "A",
                                "ts": "2026-05-08T00:00:00Z"}) == OLD
    s = _stats()
    assert sorted(s.sharpes) == [1.0, 2.0]
    assert s.excluded_superseded_window[0]["row_window"] == OLD


def test_window_strings_are_normalised_before_comparison(iso):
    """'2025-05-01' and '2025-05-01T00:00:00Z' are the same window."""
    iso["windows"].update({"A": NEW, "B": NEW})
    _row(iso["log"], "A", 5.0, "2025-05-01")
    _row(iso["log"], "A", 1.0, "2025-05-01T00:00:00Z")
    _row(iso["log"], "B", 2.0, NEW)
    assert _stats().excluded_superseded_window == ()


def test_window_drift_lists_only_other_window_rows(iso):
    _row(iso["log"], "A", 5.0, OLD, tid="old")
    _row(iso["log"], "A", 1.0, NEW, tid="new")
    drift = families.window_drift("A", NEW)
    assert [d["trial_id"] for d in drift] == ["old"]
    assert families.window_drift("A", OLD)[0]["trial_id"] == "new"
    assert families.window_drift("B", NEW) == []
    assert families.window_drift("A", None) == []


# ── the real medium: the live manifest, trials.log and access log ───────────

def test_live_manifest_window_for_the_bk0025_case():
    assert families.current_window("CryptoDualMomentum") == NEW


def test_live_log_cryptodualmomentum_old_row_is_out_of_v_in_n():
    """The exact case BK-0025 was raised on, on the real files."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        s = families.family_sharpe_stats("CryptoDualMomentum")
    excl = {e["strategy_id"]: e for e in s.excluded_superseded_window}
    assert "CryptoDualMomentum" in excl
    assert excl["CryptoDualMomentum"]["sharpe"] == pytest.approx(1.9006)
    assert excl["CryptoDualMomentum"]["row_window"] == OLD
    assert all(not math.isclose(x, 1.9006) for x in s.sharpes)
    # N still counts it: N = V pool + excluded finite rows.
    finite_excl = sum(
        1 for e in s.excluded_superseded_window
        if isinstance(e["sharpe"], (int, float)) and math.isfinite(e["sharpe"])
    )
    assert s.n_trials == len(s.sharpes) + finite_excl


def test_live_trial_gates_records_drift_in_the_notes_marker():
    """apply_trial_gates is the one entry point every new trial passes
    through; its notes_marker is what lands in the row."""
    from backtest import trial_gates as T
    from backtest.tests.test_trial_gates import _ok_kwargs

    with pytest.warns(UserWarning, match="NOT a replication"):
        r = T.apply_trial_gates(**_ok_kwargs(strategy_id="CryptoDualMomentum"))
    assert r.window_drift, "row 24 (window ending 2025-09-22) must be listed"
    assert "window_drift=" in r.notes_marker
    assert "BK-0025" in r.notes_marker


def test_live_trial_gates_no_drift_for_a_strategy_on_one_window():
    """Companion: a strategy whose rows all share the current window gets
    no marker, so the check above cannot be a constant."""
    from backtest import trial_gates as T
    from backtest.tests.test_trial_gates import _ok_kwargs

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        r = T.apply_trial_gates(**_ok_kwargs(strategy_id="TrendEnsembleDonchian"))
    assert r.window_drift == ()
    assert "window_drift=" not in r.notes_marker
