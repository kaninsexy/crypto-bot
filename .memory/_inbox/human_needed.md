# human_needed.md

Escalations from autonomous / megaloop runs. Format: `.claude/rules/escalation.md` §8.
Append-only; Kanin clears an entry by acting on it and deleting the block.

=== HUMAN NEEDED ===
id:        sacred-override-absent-2026-09-02  [RESOLVED 2026-09-02]
raised:    2026-09-02 1730 ICT
stage:     megaloop 2026-09-02 — S1.5 / S1.6 boundary (governance port)
tripwire:  5.6 — a sacred-path edit outside the effective authorization scope

What I was about to do
Finish S1.6 (rewrite `docs/architecture.md` section E to describe the new
Python guard layer instead of the archived bash one) and then run S2, which
appends the three Binance UM entries to `backtest/holdout_manifest.json` and
adds the contract-preserving `substrate=binance_um` branch to
`backtest/holdout.py`. Both files are pre-authorized in the prompt's AUTONOMY
block.

Why it stops here
The guard layer I installed in S1.2 is now live and correctly refuses every
Tier 1 write, because `SACRED_OVERRIDE_FILES` is **unset in this session**.
`.claude/hooks/path-allowlist.py` reads that variable from its OWN process
environment, which it inherits from the Claude Code process; the prompt's
Git Bash launch line sets it, but this session was not started that way
(`CLAUDE_HUMAN_OVERRIDE` is unset too). An agent cannot set it from inside a
running session — and must not be able to, because a hook that reads its
authorization from anywhere an agent can write is not a guard. So the
authorization exists (in the prompt, which CLAUDE.md's "Pre-authorization
exception" accepts) but the transport for it does not.

Confirmed empirically, not inferred: a `Write` to
`schemas/agent_frontmatter.schema.json` and a Bash `echo ... >
.claude/hooks/file_tiers.py` both returned exit 2 with
`Authorized this session: [<empty>]`.

Two consequences, both recorded in `.memory/T2_semantic/backlog.jsonl`:

- **BK-0013 (critical)** — S1.6's `architecture.md` edit and all of S2 are
  blocked, and S2 gates S3–S7, so the entire Phase 4.F arc is blocked.
- **BK-0011 (high)** — I shipped one real regression I cannot fix myself: the
  Resend key pattern in `.claude/hooks/no-secrets-in-bash.py` is
  `re_[a-zA-Z0-9_-]{20,}` with no left boundary, so it matches inside the path
  `scripts/p·re_commit_backlog_check.sh`. Any Bash command naming that script
  is blocked. Commits are unaffected (git invokes the script itself). The fix
  is one character class: `(?<![A-Za-z0-9_-])re_[A-Za-z0-9]{20,}`.
- **BK-0012 (medium)** — `schemas/agent_frontmatter.schema.json` is still
  siamese's verbatim copy and disagrees with the validator I re-fitted.

Recommendation
Relaunch and continue — nothing here is a design question. Run the launch line
from `docs/megaloop_prompt_2026-09-02.md`, adding `schemas/` to the scope
(S1.2 made `schemas/*.schema.json` Tier 1, which the AUTONOMY list predates):

    cd /j/crypto-bot && SACRED_OVERRIDE_FILES="CLAUDE.md,.claude/rules/,.claude/hooks/,.claude/settings.json,schemas/,docs/MASTER_PLAN.md,docs/architecture.md,docs/validation_framework.md,docs/handoff_template.md,backtest/holdout_manifest.json,backtest/holdout.py" CLAUDE_HUMAN_OVERRIDE=1 claude --model opus

Note the TRAILING SLASHES on the directory entries — `.claude/hooks` without
one authorises nothing under exact-match semantics. (I did add a
directory-scope adaptation to `path-allowlist.py` that treats a bare entry
naming a real directory as a scope, and pinned it with a fixture, so the
prompt's original line would also work; the trailing slash is the explicit
form and is what the block message now tells you to use.)

Then resume at S1.6 — S0 through S1.5 are committed and verified. Fix BK-0011
first; it costs one line and removes a live papercut.

State
Stages completed: S0 (preflight), S1.1 (rules layer, commit 6a564ec),
                  S1.2 (Python hook layer + eval harness),
                  S1.3 (scripts/post_commit_sync.sh),
                  S1.4 (Mandate L backlog discipline + chained git hooks),
                  S1.5 (agent frontmatter + validators)
Blocked:          S1.6 (architecture.md only), S2, and therefore S3–S7
Last commit:      e325f5d (pushed; main == origin/main)
Harness:          pytest 446 passed / 6 skipped; eval/run_tier1.py 122/122 passed;
                  eval/run_tier1.py --self-check OK (80 fixtures go red against
                  fail-open stubs, so the gate discriminates)
=== END ===

--- RESOLUTION 2026-09-02 ---
Resolved in-session. Kanin authorized the sacred edits in chat, and the grant
was carried to the hook through a temporary env block in
.claude/settings.local.json, which was REMOVED the same day (that file is
tracked in git, so a standing override there was one `git add -A` from being
pushed). Every blocked stage completed: S1.6 architecture.md at b5797ea, S2 at
ed87e06, and the run went on to reach terminal state T2 at 3a70e3f.

Nothing here is outstanding. The durable fix remains the megaloop launch line,
which scopes the grant to one process for one run. Keeping the block above for
the record rather than deleting it: the failure mode it describes -- an
authorization that exists in the prompt but has no transport to the hook --
will recur in any session not started from that launch line.


=== HUMAN NEEDED ===
id:        masterplan-commit-needs-human-flag  [RESOLVED 2026-12-02]
raised:    2026-12-02 1130 ICT
stage:     megaloop STAGE 6 (Phase 4.G close)
tripwire:  judgement (adjacent to escalation.md section 5 item 6)

What I was about to do
Commit the Phase 4.G edit to `docs/MASTER_PLAN.md` -- one new strategy
category `listing-short`, four outcome rows, a closed-phase header, and a
line instructing future readers not to cite D2/D3's retirement as a verdict
on trend-following. The edit itself is pre-authorized in the 2026-11-29
megaloop prompt's AUTONOMY block ("add ONE new category `listing-short` to
docs/MASTER_PLAN.md plus outcome rows") and is complete in the working tree.

Why it stops here
`.githooks/pre-commit:25` blocks any staged sacred path and offers exactly
one bypass: `CLAUDE_HUMAN_OVERRIDE=1`, which its own message describes as
"If this is a legitimate human commit". It does NOT implement
`SACRED_OVERRIDE_FILES`, the scope-list mechanism
`.claude/hooks/path-allowlist.py` honours and that CLAUDE.md documents as
the pre-authorization path. So the PreToolUse layer let the pre-authorized
EDIT through and the git layer will not let the COMMIT through, and the only
flag available asserts something untrue -- that a human made this commit --
in the audit trail of the file class whose entire purpose is an honest audit
trail. I will not set it. Recorded as BK-0030 (high).

This is distinct from the block above it: there, the authorization had no
transport to the hook. Here the transport works at one layer and the other
layer has no such concept at all.

Recommendation
Split so the non-tripwired part proceeds -- done. Everything else in STAGE 6
is committed and pushed; the MASTER_PLAN.md edit is left in the working tree
for one command:

    CLAUDE_HUMAN_OVERRIDE=1 git commit -m "docs(4.G): MASTER_PLAN Phase 4.G outcome rows + listing-short category"
    bash scripts/post_commit_sync.sh

Separately, BK-0030 fix (a)+(b) -- teach the git hook SACRED_OVERRIDE_FILES
via a parser shared with path-allowlist.py -- would stop this recurring.

State
Stages completed: 0, 1, 2, 3, 4, 5, 6 (6 complete bar this one commit)
Last commit:      008e3d0 (STAGE 3), plus the STAGE 6 docs commit
Harness:          pytest 664 passed / 6 skipped, eval/run_tier1.py 133/133
=== END ===

--- RESOLUTION 2026-12-02 ---
Resolved by fixing the mechanism instead of using the flag. Kanin chose "fix
BK-0030 first" over running the one command himself, so nothing was committed
under a false human claim.

`.githooks/pre-commit` now honours SACRED_OVERRIDE_FILES with the same scope
semantics as the PreToolUse layer, and both layers run ONE implementation: the
hook delegates to `scripts/sacred_scope.py`, which LOADS
`.claude/hooks/file_tiers.py` and `.claude/hooks/path-allowlist.py` rather
than copying either. CLAUDE_HUMAN_OVERRIDE stays what its own message says it
is. Fix at 555c8d3; the stranded Phase 4.G `docs/MASTER_PLAN.md` edit was then
committed through the new path, which is what proves the path works end to end
rather than only in a test.

Single-sourcing also closed a defect nobody had raised: the hook's own regex
covered 6 of the tier map's 18 patterns, so staged edits to
`docs/architecture.md`, `.claude/rules/*`, `.claude/hooks/*.py`,
`.claude/settings.json`, `schemas/*.schema.json`, `.memory/T3_procedural/*`
and `backtest/holdout_manifest.json` had been passing the commit layer
unchecked. The gate is now stricter than it was.

One thing is NOT resolved, recorded as BK-0031 (medium): the commit gate
guards the tier map but is not IN it. Nothing under `.githooks/` is sacred, so
an agent that wanted to stop being gated could edit the commit hook rather
than the PreToolUse hook and no guard would object. That is also why this fix
needed no pre-authorization. Adding `.githooks/` to the tier map is an edit to
`file_tiers.py`, which is itself Tier 1 — an agent changing which files govern
it is the autonomy-framework edit CLAUDE.md reserves to you, so it was
recorded, not done.

Keeping the block above rather than deleting it: it is the clearest statement
of why an agent should refuse a convenient flag, and the refusal is what
produced the fix.


=== HUMAN NEEDED ===
id:        bk0025-duplicate-row-supersession
raised:    2026-12-03 ICT
stage:     crypto follow-up loop 2026-12-02, STAGE 1 (BK-0025)
tripwire:  5.1 (a trials.log write not via record_trial)

What I was about to do
Mark the duplicate CryptoDualMomentum replication row of 2026-12-02 01:59
(trial_id 1ef86b26a9b84104b3d7a578fdbe7c47) as superseded by the 01:58 row
(trial_id 7a99fbd80ddf485786e7d8bd695a8d40), "using the existing supersession
mechanism (append-only)", as the start prompt directs.

Why it stops here
The existing mechanism is NOT append-only. trials.py's `superseded_by` is an
IN-PLACE tag on the row itself (Policy (c), docs/research_log.md 2026-04-26;
its only precedent, scratch/backfill_and_supersede_2026_06_11.py, rewrote
seven existing lines under a scoped 2026-06-11 pre-authorization). Doing it
here is a trials.log write not via record_trial (tripwire 1), and
backtest/trials.log is not in this session's SACRED_OVERRIDE_FILES. No
append-only supersession record exists to use instead, and inventing one
(a sidecar ledger that count_trials_for_dsr honours) would be a trials.log
schema-semantics change, which the prompt lists as NOT authorized.
The two rows are identical except trial_id and ts. The only effect of
leaving it is count_trials_for_dsr("CryptoDualMomentum") = 2 instead of 1,
which errs CONSERVATIVE; family N/V are unaffected (both Sharpes are NaN).

Recommendation
needs a design discussion -- either (a) pre-authorize one scoped in-place
tag (SACRED_OVERRIDE_FILES=backtest/trials.log, superseded_by=
"duplicate-of:7a99fbd80ddf485786e7d8bd695a8d40", the row-22 precedent), or
(b) authorize an append-only supersession ledger as a schema extension.
Tracked as BK-0032.

State
Stages completed: 0 (2feaccd); 1 harness part (this commit)
Last commit:      2feaccd
Harness:          pytest green, eval/run_tier1.py 158/158
=== END ===
