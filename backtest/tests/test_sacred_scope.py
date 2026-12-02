#!/usr/bin/env python3
"""Tests for the shared sacred-scope decision (BK-0030).

Why these live under ``backtest/tests``
---------------------------------------
The deterministic pytest gate named in ``.claude/rules/escalation.md`` §0 is
``python -m pytest backtest/tests data/tests -q``. A test in a directory that
gate does not name is not part of the gate, and the point of this file is to
be part of it. ``backtest/tests`` already holds the harness-governance tests
(``test_gate_config.py``, ``test_trial_gates.py``, ``test_cache_enforcement.py``).

Why the git-hook layer is not tested through ``eval/run_tier1.py`` instead:
that harness runs ``hooks_dir / fx["hook"]`` with a JSON payload on stdin and
no argv, and its ``--self-check`` copies only ``.claude/hooks``. The commit
layer takes argv and lives in ``.githooks``, so it does not fit that fixture
shape. Recorded here rather than bent into it.

Every assertion about a BLOCK has a companion that makes the same check go
GREEN, and every assertion about an ALLOW has a companion that makes it go
RED — the discriminating-check rule in
``.claude/rules/vertical_slice_loops.md``: a check that cannot fail is worse
than no check, because it certifies the gap it was meant to catch.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "sacred_scope.py"
HOOK = ROOT / ".githooks" / "pre-commit"

sys.path.insert(0, str(ROOT))

from scripts.sacred_scope import GuardLoadError, classify, load_guard  # noqa: E402


# --------------------------------------------------------------------------
# The single-source claim: the tier map and the override parser are LOADED,
# not re-implemented.
# --------------------------------------------------------------------------


def test_the_tier_map_is_the_one_in_claude_hooks():
    """The patterns this layer enforces ARE file_tiers.SACRED_PATTERNS.

    This is the whole of fix (b). If the commit layer ever grows its own copy
    of the list, the two drift — which is exactly how ``sacred-block.sh`` came
    to guard ``^MASTER_PLAN\\.md$``, a path that does not exist.
    """
    sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
    import file_tiers

    patterns, _allow = load_guard()
    assert patterns == tuple(file_tiers.SACRED_PATTERNS)
    assert len(patterns) > 10, "a near-empty tier map means the loader is lying"


def test_the_override_parser_is_the_one_in_path_allowlist():
    """The scope semantics come from the PreToolUse layer's own functions."""
    _patterns, allow = load_guard()
    assert allow.__file__ is not None
    assert Path(allow.__file__).name == "path-allowlist.py"
    assert allow._parse_override("docs/MASTER_PLAN.md", str(ROOT)) == (
        "docs/MASTER_PLAN.md",
    )


def test_the_git_hook_delegates_rather_than_carrying_its_own_regex():
    """The hook must call the shared checker and must not re-inline a list."""
    text = HOOK.read_text(encoding="utf-8")
    assert "scripts/sacred_scope.py" in text
    assert "--staged" in text
    assert "SACRED_REGEX=" not in text, (
        "the hook grew its own sacred list again; that is the BK-0023 pattern"
    )


# --------------------------------------------------------------------------
# Tier-1 paths the OLD inline regex missed. These are the second defect that
# single-sourcing closes: they used to pass the commit gate unchecked.
# --------------------------------------------------------------------------

_MISSED_BY_THE_OLD_REGEX = [
    "docs/architecture.md",
    "docs/handoff_template.md",
    ".claude/rules/backtest.md",
    ".claude/hooks/path-allowlist.py",
    ".claude/settings.json",
    "schemas/trial.schema.json",
    ".memory/T3_procedural/borderline_protocol.md",
    "backtest/holdout_manifest.json",
    "backtest/trials.log",
    "backtest/holdout_access.log",
]


@pytest.mark.parametrize("rel", _MISSED_BY_THE_OLD_REGEX)
def test_paths_the_old_commit_gate_missed_are_now_blocked(rel):
    result = classify([rel], override="")
    assert [r["path"] for r in result["blocked"]] == [rel]


def test_the_old_inline_regex_really_did_miss_them():
    """Companion: prove the previous behaviour was the gap claimed above.

    Without this, the parametrized test above only says "these are sacred",
    which was never in doubt. The claim being tested is that the COMMIT layer
    did not know it, and that claim needs the old regex in front of it.
    """
    import re

    old = re.compile(
        r"^(backtest/trials\.py$|backtest/holdout\.py$|validation_framework/"
        r"|docs/validation_framework\.md$|^CLAUDE\.md$|docs/MASTER_PLAN\.md$)"
    )
    for rel in _MISSED_BY_THE_OLD_REGEX:
        assert old.search(rel) is None, f"{rel} was already covered; drop it"
    # ...and the old regex did cover these, so the replacement must too.
    for rel in ("CLAUDE.md", "docs/MASTER_PLAN.md", "backtest/trials.py",
                "backtest/holdout.py", "docs/validation_framework.md"):
        assert old.search(rel) is not None
        assert classify([rel], override="")["blocked"], f"regression on {rel}"


def test_a_tier3_path_is_not_sacred():
    """The allow side needs a discriminating case too: an ordinary file."""
    result = classify(
        ["strategies/megaloop_2026_12.py", "docs/bot_status.md", "scripts/x.py"],
        override="",
    )
    assert result["blocked"] == []
    assert result["authorized"] == []


# --------------------------------------------------------------------------
# The pre-authorization path — BK-0030 proper.
# --------------------------------------------------------------------------


def test_pre_authorization_authorizes_the_named_path():
    result = classify(["docs/MASTER_PLAN.md"], override="docs/MASTER_PLAN.md")
    assert result["blocked"] == []
    assert [r["path"] for r in result["authorized"]] == ["docs/MASTER_PLAN.md"]


def test_pre_authorization_does_not_authorize_a_path_it_does_not_name():
    """Scope is a scope, not a master key."""
    result = classify(
        ["docs/MASTER_PLAN.md", "CLAUDE.md"], override="docs/MASTER_PLAN.md"
    )
    assert [r["path"] for r in result["blocked"]] == ["CLAUDE.md"]
    assert [r["path"] for r in result["authorized"]] == ["docs/MASTER_PLAN.md"]


def test_a_bystander_entry_containing_a_sacred_path_authorizes_nothing():
    """BK-0304's substring bug must not come back through this layer.

    ``docs/.environment_notes.md`` CONTAINS ``.env``. Under a substring test
    an override naming an ordinary documentation file silently authorised
    writes to the secrets file.
    """
    result = classify([".env"], override="docs/.environment_notes.md")
    assert [r["path"] for r in result["blocked"]] == [".env"]


def test_a_directory_scope_covers_files_beneath_it():
    result = classify(
        [".claude/rules/backtest.md"], override=".claude/rules/"
    )
    assert result["blocked"] == []


def test_a_whole_repo_scope_is_dropped():
    """``/`` is never what an owner means to type; honouring it disarms the guard."""
    result = classify(["CLAUDE.md"], override="/")
    assert [r["path"] for r in result["blocked"]] == ["CLAUDE.md"]
    assert result["scope"] == []


def test_a_space_separated_override_authorizes_nothing_and_says_so():
    """The wrong delimiter must not look authorized. It is COMMA-separated.

    A space-separated list parses to ONE entry containing a space, which
    matches no path — so the guard still blocks, which is the safe direction.
    """
    result = classify(
        ["CLAUDE.md"], override="CLAUDE.md docs/MASTER_PLAN.md"
    )
    assert [r["path"] for r in result["blocked"]] == ["CLAUDE.md"]


# --------------------------------------------------------------------------
# Fail-closed. The archived bash guards exited 127 on a jq-less machine and
# were treated as non-blocking — fail-open, silently, for months.
# --------------------------------------------------------------------------


def test_an_empty_tier_map_fails_closed(monkeypatch):
    import scripts.sacred_scope as mod

    monkeypatch.setattr(
        mod, "_load_module_by_path", lambda *_a, **_k: _EmptyTiers()
    )
    with pytest.raises(GuardLoadError):
        mod.load_guard()


class _EmptyTiers:
    SACRED_PATTERNS: tuple[str, ...] = ()


def test_a_missing_hooks_dir_fails_closed(monkeypatch):
    import scripts.sacred_scope as mod

    monkeypatch.setattr(mod, "HOOKS_DIR", ROOT / ".claude" / "does-not-exist")
    with pytest.raises(GuardLoadError):
        mod.load_guard()


def test_the_cli_exits_2_when_the_guard_cannot_load(tmp_path):
    """End-to-end on the medium the hook actually uses: the subprocess.

    A broken tier map must produce exit 2, which the hook treats as a block —
    not exit 0, and not a crash to exit 1.
    """
    broken = tmp_path / "scripts"
    broken.mkdir()
    (tmp_path / ".claude" / "hooks").mkdir(parents=True)
    (tmp_path / ".claude" / "hooks" / "file_tiers.py").write_text(
        "SACRED_PATTERNS = ()\n", encoding="utf-8"
    )
    (broken / "sacred_scope.py").write_text(
        SCRIPT.read_text(encoding="utf-8"), encoding="utf-8"
    )
    proc = subprocess.run(
        [sys.executable, str(broken / "sacred_scope.py"), "CLAUDE.md"],
        capture_output=True, text=True, cwd=str(tmp_path),
    )
    assert proc.returncode == 2, proc.stderr
    assert "FAIL-CLOSED" in proc.stderr


# --------------------------------------------------------------------------
# The CLI contract the hook depends on.
# --------------------------------------------------------------------------


def _cli(*args: str, override: str | None = None) -> subprocess.CompletedProcess:
    argv = [sys.executable, str(SCRIPT), *args]
    if override is not None:
        argv += ["--override", override]
    return subprocess.run(argv, capture_output=True, text=True, cwd=str(ROOT))


def test_cli_exit_1_on_an_unauthorized_sacred_path():
    p = _cli("CLAUDE.md", override="")
    assert p.returncode == 1
    assert "BLOCKED" in p.stderr
    # The message must not invite an agent to claim it is human.
    assert "An agent must NOT set" in p.stderr


def test_cli_exit_0_on_an_authorized_sacred_path():
    p = _cli("CLAUDE.md", override="CLAUDE.md")
    assert p.returncode == 0, p.stderr
    assert "PRE-AUTHORIZED" in p.stderr


def test_cli_exit_0_on_nothing_sacred():
    p = _cli("docs/bot_status.md", override="")
    assert p.returncode == 0, p.stderr


def test_cli_staged_mode_runs_against_the_index():
    """``--staged`` must actually read the index, not the argv."""
    p = _cli("--staged", "--json", override="")
    assert p.returncode in (0, 1), p.stderr
    assert '"blocked"' in p.stdout
