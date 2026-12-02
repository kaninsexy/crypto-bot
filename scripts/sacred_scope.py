#!/usr/bin/env python3
"""Sacred-scope decision for the COMMIT layer — one implementation, two layers.

Why this exists (BK-0030, found 2026-12-02 at megaloop STAGE 6)
---------------------------------------------------------------
crypto-bot had two sacred-file control layers that honoured DIFFERENT
override variables:

- ``.claude/hooks/path-allowlist.py`` (PreToolUse) honours
  ``SACRED_OVERRIDE_FILES`` — a comma-separated scope list, which is exactly
  the mechanism CLAUDE.md's "Pre-authorization exception" documents for a
  human pre-authorizing a specific sacred edit in a prompt's AUTONOMY block.
- ``.githooks/pre-commit`` honoured ONLY ``CLAUDE_HUMAN_OVERRIDE=1``, whose
  own message reads "If this is a legitimate human commit".

So a pre-authorized agent could EDIT ``docs/MASTER_PLAN.md`` and then not
COMMIT it, except by setting a flag that asserts a human made the commit —
writing a false claim into the audit trail of the one file class whose whole
purpose is an honest audit trail. The pre-authorization was therefore
unusable end-to-end, and the correct agent behaviour (refuse) stranded
verified work in the working tree.

This module is the fix, parts (a)+(b) of the backlog entry together: the git
hook gets a pre-authorization path, and both layers run ONE implementation of
the rule. It does not re-implement anything. It LOADS
``.claude/hooks/file_tiers.py`` for the tier map and
``.claude/hooks/path-allowlist.py`` for the override parser and matcher, so
there is exactly one definition site for each. Copying either would be the
BK-0023 pattern — two copies of one list, out of agreement, which is how
``sacred-block.sh`` came to guard a path that does not exist.

A second defect falls out of single-sourcing. The git hook's own inline regex
covered six paths; the tier map covers eighteen. A staged edit to
``docs/architecture.md``, ``.claude/rules/*``, ``.claude/hooks/*.py``,
``.claude/settings.json``, ``schemas/*.schema.json``,
``.memory/T3_procedural/*`` or ``backtest/holdout_manifest.json`` passed the
commit layer with NO gate at all. Reading the tier map closes that, which
makes the commit gate STRICTER than it was, deliberately, and in agreement
with the documented tier map rather than with a stale copy of part of it.

Fail-closed posture
-------------------
If the tier map or the override parser cannot be loaded, this exits 2 and the
caller must BLOCK. A guard that cannot identify a sacred file must deny — the
same rule ``path-allowlist.py`` applies when its own tier import fails, and
the opposite of what the archived bash hooks did (exit 127, treated as
non-blocking, fail-open for months).

Usage
-----
    python scripts/sacred_scope.py --staged          # the git-hook call
    python scripts/sacred_scope.py PATH [PATH...]    # explicit paths
    python scripts/sacred_scope.py --staged --json   # machine-readable

Exit codes
----------
    0  nothing sacred staged, or every sacred path is pre-authorized
    1  at least one sacred path is NOT authorized (caller blocks)
    2  fail-closed: the tier map / parser could not be loaded, or git failed
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
HOOKS_DIR = ROOT / ".claude" / "hooks"

OVERRIDE_ENV = "SACRED_OVERRIDE_FILES"


class GuardLoadError(RuntimeError):
    """The single-source tier map or override parser could not be loaded."""


def _load_module_by_path(name: str, path: Path) -> ModuleType:
    """Import a module from an explicit file path.

    ``path-allowlist.py`` is not importable by name — the hyphen is not a
    valid Python identifier — and it is a Tier 1 sacred file, so it cannot be
    renamed by an agent to make an ordinary import work. Loading it by path is
    what lets the commit layer run the PreToolUse layer's own code instead of
    a second copy of it.
    """
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise GuardLoadError(f"no import spec for {path}")
    module = importlib.util.module_from_spec(spec)
    # The hooks dir must be importable for the module's same-directory
    # imports (``from file_tiers import ...``) to resolve: when a module is
    # loaded by path, its directory is NOT added to sys.path.
    hooks = str(HOOKS_DIR)
    if hooks not in sys.path:
        sys.path.insert(0, hooks)
    spec.loader.exec_module(module)
    return module


def load_guard() -> tuple[tuple[str, ...], ModuleType]:
    """Return ``(SACRED_PATTERNS, path_allowlist_module)``.

    Raises ``GuardLoadError`` on any failure. The caller converts that to
    exit 2 — never to "nothing matched, allow".
    """
    try:
        tiers = _load_module_by_path("file_tiers", HOOKS_DIR / "file_tiers.py")
        patterns = tuple(tiers.SACRED_PATTERNS)
    except GuardLoadError:
        raise
    except Exception as e:  # noqa: BLE001 - any failure is fail-closed
        raise GuardLoadError(f"tier map unavailable: {type(e).__name__}: {e}") from e
    if not patterns:
        raise GuardLoadError("tier map loaded but SACRED_PATTERNS is empty")

    try:
        allow = _load_module_by_path("path_allowlist", HOOKS_DIR / "path-allowlist.py")
    except GuardLoadError:
        raise
    except Exception as e:  # noqa: BLE001
        raise GuardLoadError(
            f"override parser unavailable: {type(e).__name__}: {e}"
        ) from e
    for attr in ("_parse_override", "_override_authorises", "to_relative"):
        if not hasattr(allow, attr):
            raise GuardLoadError(f"override parser is missing {attr}()")
    return patterns, allow


def classify(
    paths: list[str], override: str, project_dir: str = ""
) -> dict[str, object]:
    """Split ``paths`` into sacred-authorized, sacred-blocked, and the rest.

    ``override`` is the raw ``SACRED_OVERRIDE_FILES`` string; it is parsed and
    matched by ``path-allowlist.py``'s own functions, so the scope semantics
    here are identical to the PreToolUse layer's by construction rather than
    by agreement: comma-separated, matched exactly, with a trailing ``/`` (or
    an entry naming an existing directory) scoping a whole directory.
    """
    base = project_dir or str(ROOT)
    patterns, allow = load_guard()
    entries = allow._parse_override(override, base)
    authorized: list[dict[str, str]] = []
    blocked: list[dict[str, str]] = []
    for raw in paths:
        if not raw.strip():
            continue
        rel = allow.to_relative(raw.strip(), base)
        matched = next((p for p in patterns if re.match(p, rel)), None)
        if matched is None:
            continue
        row = {"path": rel, "pattern": matched}
        if allow._override_authorises(rel, entries, base):
            authorized.append(row)
        else:
            blocked.append(row)
    return {
        "scope": list(entries),
        "authorized": authorized,
        "blocked": blocked,
    }


def staged_paths() -> list[str]:
    """Staged path names, NUL-separated so a quoted path cannot be misread."""
    proc = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "-z"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise GuardLoadError(
            f"git diff --cached failed (exit {proc.returncode}): "
            f"{proc.stderr.strip()[:200]}"
        )
    return [p for p in proc.stdout.split("\0") if p]


def _report(result: dict[str, object], override_raw: str) -> None:
    scope = result["scope"]
    assert isinstance(scope, list)
    authorized = result["authorized"]
    blocked = result["blocked"]
    assert isinstance(authorized, list) and isinstance(blocked, list)

    for row in authorized:
        print(
            f"NOTE: sacred path PRE-AUTHORIZED by {OVERRIDE_ENV}: {row['path']}",
            file=sys.stderr,
        )
    if not blocked:
        return
    print("BLOCKED: sacred-harness paths in staged diff:", file=sys.stderr)
    for row in blocked:
        print(f"  {row['path']}", file=sys.stderr)
    print("", file=sys.stderr)
    print(
        "Per CLAUDE.md 'Core principles' + .claude/hooks/file_tiers.py "
        "(the one tier map):",
        file=sys.stderr,
    )
    print(
        "  - runtime audit artifacts and the holdout split are audit-critical",
        file=sys.stderr,
    )
    print(
        "  - the constitution documents and the guard layer govern the agent",
        file=sys.stderr,
    )
    print("", file=sys.stderr)
    shown = ", ".join(scope) if scope else "<empty>"
    print(f"Authorized this session ({OVERRIDE_ENV}): [{shown}]", file=sys.stderr)
    if override_raw.strip() and not scope:
        print(
            f"  (!) {OVERRIDE_ENV} is set but parsed to nothing — it is a "
            "COMMA-separated list of repo-relative paths.",
            file=sys.stderr,
        )
    print("", file=sys.stderr)
    print("Two legitimate ways forward, and they are not the same claim:", file=sys.stderr)
    print(
        f"  1. AGENT, pre-authorized in the prompt's AUTONOMY block — name the "
        f"path in {OVERRIDE_ENV}:",
        file=sys.stderr,
    )
    print(
        f"       {OVERRIDE_ENV}=\"docs/MASTER_PLAN.md\" git commit -F - <<'EOF' ... EOF",
        file=sys.stderr,
    )
    print(
        "  2. HUMAN committing this themselves — CLAUDE_HUMAN_OVERRIDE=1:",
        file=sys.stderr,
    )
    print(
        "       CLAUDE_HUMAN_OVERRIDE=1 git commit -F - <<'EOF' ... EOF",
        file=sys.stderr,
    )
    print(
        "     An agent must NOT set (2). It asserts a human made the commit, "
        "and a false claim in a sacred file's audit trail is the exact harm "
        "the sacred-file rule exists to prevent.",
        file=sys.stderr,
    )


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(add_help=True, description=__doc__)
    ap.add_argument("paths", nargs="*", help="repo-relative paths to classify")
    ap.add_argument("--staged", action="store_true", help="classify the staged diff")
    ap.add_argument("--json", action="store_true", help="machine-readable result")
    ap.add_argument(
        "--override",
        default=None,
        help=f"override string to use instead of ${OVERRIDE_ENV} (testing)",
    )
    args = ap.parse_args(argv[1:])

    override_raw = (
        args.override if args.override is not None else os.environ.get(OVERRIDE_ENV, "")
    )

    try:
        paths = staged_paths() if args.staged else list(args.paths)
        result = classify(paths, override_raw)
    except GuardLoadError as e:
        print(
            f"FAIL-CLOSED: sacred-scope check could not run ({e}); blocking. "
            "A guard that cannot identify a sacred file must deny.",
            file=sys.stderr,
        )
        return 2

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        _report(result, override_raw)
    blocked = result["blocked"]
    assert isinstance(blocked, list)
    return 1 if blocked else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001 - deliberate catch-all, fail closed
        print(
            f"FAIL-CLOSED: sacred-scope check crashed "
            f"({type(e).__name__}: {e}); blocking (exit 2).",
            file=sys.stderr,
        )
        sys.exit(2)
