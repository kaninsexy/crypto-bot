# Crypto follow-up loop 2026-12-02 — report

Run 2026-12-03 (ICT). Start prompt: "CRYPTO FOLLOW-UP LOOP 2026-12-02",
MODE MEGALOOP. Commits, in order: `2feaccd` (Stage 0), `069e6ee` (Stage 1),
`5a78a89` (Stage 2), `a2a62c4` (D5 pre-registration), `1473239` (D5 code),
`c4234f5` (D5 result), `8d39e2b` (Stage 4), plus this report's commit.

**No holdout was read at any stage.** `backtest/holdout_access.log` is
unchanged by this loop.

---

## Part 1 — In plain English

### What we set out to do

Last batch ended with one honest open question. A simple trend rule — buy
a coin when it closes at a 20-day high, sell when it closes at a 10-day
low — made good money on Bitcoin and Ethereum but traded only 58 times in
four years, too few to tell skill from luck. The question was: **run the
same rule on enough coins to get 200+ trades — does it hold up?**

Alongside that: tighten two weak spots in our own safety tooling, fix a
labelling mix-up in last batch's report, and start *watching* the old
two-coin rule on live prices without deploying it.

### What happened

**The question got a real answer, and the answer is no.**

We ran the identical rule on the 10 most-traded coins each month (D5,
"BreadthDonchian20"). It traded **284 times** — enough to measure, which
the two-coin version never was. On those 284 trades:

- It made money on paper: about +$41,000 on $10,000 over four years, and
  it barely noticed doubled trading costs.
- But it lost **78% at its worst point**, it did **worse than simply
  holding Bitcoin** over the same period, and our statistical tests could
  not distinguish its returns from luck (the luck-adjusted score was 0.53
  where 0.95 is needed; the second luck test came back p = 0.49).

Spreading the rule across more coins did not reproduce the two-coin
result — it made it *worse* (Sharpe 0.91 versus 1.10). The two-coin
number was a small-sample number.

**Funding nearly halved the profit.** The rule's price moves earned about
+$82,600. Holding perpetual futures long costs a periodic "funding" fee
when everyone else is long too — which is exactly when trends run — and
that took about −$37,800. Ordinary trading fees were only about $3,700.
So this is not a design killed by fees; it is one taxed by funding and
killed by drawdown.

Together with last batch's broad ensemble (D1, 949 trades, also too weak),
this closes the 20-day-breakout question on this data: measured twice, at
two breadths, failed both times.

**The old two-coin rule is now being watched, not deployed.** It runs on
live public prices for Bitcoin and Ethereum through our existing paper
trading code, labelled everywhere as "observation-only, retired design D2,
not a deployment candidate". On its first run (closing prices of
2026-12-01) the rule says **stay out of both coins**, so nothing happened.
It is not scheduled to run automatically, and the paper version leaves
out funding — which, given the point above, flatters it.

**Two safety fixes landed.** The files that check every commit and the
script that pushes our work can no longer be edited by an agent without
your explicit sign-off. That closes a back door where an agent could switch
off its own checks. And our statistics no longer mix results measured on
two different date ranges: after the test window moved in June, one
strategy's old +1.90 and its re-run sat side by side as if comparable.

**One thing we did not do, on purpose.** A duplicate record of a
re-run was written twice by accident. The only way to mark it as a
duplicate is to edit the protected trial log in place, and this session
was not authorised to do that. Leaving it makes the multiple-testing count
one higher than it should be for that strategy, which is the safe
direction. It needs your decision (below).

### What needs you

1. **The duplicate trial row** (HUMAN NEEDED `bk0025-duplicate-row-supersession`,
   BK-0032): authorise either one scoped in-place tag on `trials.log`, or
   building an append-only way to mark duplicates.
2. **Four spent scratch files** were moved to `scratch/_to_delete/` rather
   than deleted, because deleting records was not authorised. Delete them
   when you are happy.
3. **Whether to schedule the D2 observation** (a daily task). It was not
   scheduled, because that is deploy-shaped.

---

## Part 2 — Technical record

### Stage 0 — BK-0031: the commit layer, push script and bash hooks join the tier map (`2feaccd`)

`scratch/apply_bk0031.py` was run with the pinned interpreter, as the owner
directed, landing the six prepared Tier-1 patterns (`^\.githooks/.*`,
`pre-commit-queue-validate.sh`, `scripts/sacred_scope.py`,
`pre_commit_backlog_check.sh`, `post_commit_verify.sh`,
`install_git_hooks.sh`) and 15 fixtures. Extended under the same
pre-authorization, through the Edit tool under the guard:
`^scripts/post_commit_sync\.sh$` and `^\.claude/hooks/[^/]+\.sh$` (all ten
live bash hooks; `[^/]+` keeps `_archive_bash_2026-09/` at Tier 3), with 10
more fixtures. The spent scratch files went to `scratch/_to_delete/`.

| check | result |
|---|---|
| `eval/run_tier1.py` | **158/158** (133 + 25) |
| `--self-check` | RED, 53/158, as required |
| 25 new fixtures vs HEAD's map (copied hooks dir) | all 21 non-boundary cases RED; 4 boundary cases pass both ways; the 7 policy-engine failures are the known run-from-a-copy artefact |
| pytest | 692 passed, 6 skipped |

### Stage 1 — BK-0025: window-aware family statistics (`069e6ee`)

`backtest/families.py`: a row's dev window is its `split_holdout_start`
(legacy rows: replayed from `regenerated=true` access-log events at the
row's ts); the current window is the manifest's `holdout_start`. A row on
another window is **superseded** when the strategy has a row on the
current one; it leaves the V[SR] pool and is listed in the new defaulted
`FamilyStats.excluded_superseded_window` field with its reason.

**It still counts in N.** The prompt allowed "excluded from V and N
pooling, or kept per-window, whichever the existing design supports".
CLAUDE.md's "every experiment counts" decided it: on the live log,
excluding from N would have cut N_used for carry 12→6, cs-momentum-rotation
16→10 and sentiment-attention 12→6 — loosening the v3 gate, which reads N.

| family | N before → after | V before → after |
|---|---|---|
| carry | 5 → 5 | 1.6852 → 0.0000 |
| cs-momentum-rotation | 7 → 7 | 0.1906 → 0.0059 |
| sentiment-attention | 5 → 5 | 1.2174 → 0.0006 |
| every other family | unchanged | unchanged |

Under the default v3 null, V feeds only the v2 forensic echo, so no gate
decision moved. (The carry and sentiment V values near zero come from two
near-identical remaining Sharpes — honest for the data, and not
gate-binding.)

Fix (a): `apply_trial_gates` warns and writes `window_drift=k … (BK-0025:
not comparable)` into the row's notes marker. It lives there rather than in
`trials.py` because `trials.py` is Tier 1 and was not in this session's
`SACRED_OVERRIDE_FILES`. `verdict.py` needed no edit. 12 tests, all RED
against the pre-fix code. pytest 704 passed.

**Not done — HUMAN NEEDED.** The duplicate CryptoDualMomentum row
(`1ef86b26…`, 01:59) is identical to `7a99fbd8…` (01:58) except id and ts.
The "existing supersession mechanism" is an in-place `superseded_by` tag,
not append-only; applying it is a `trials.log` write not via
`record_trial` (tripwire 1). Effect while open: `count_trials_for_dsr` = 2
not 1 for that strategy (conservative); family N/V unaffected (NaN). BK-0032.

### Stage 2 — labels (`5a78a89`)

Every repo occurrence already had D1 = TrendEnsembleDonchian and D4 =
NewListingShort, matching trials.log. The swap came from the 2026-11
report's Part 1, whose findings are numbered 1–4: finding 3 is D4 and
finding 4 is D1. Each finding now names its design, and a label key with
strategy_id / variation_id / trial_id / trades heads the report.

### Stage 3 — D5 BreadthDonchian20

**Pre-registration** `a2a62c4`, before any code: literature file (§0 fresh
justification, §3 locked rules, §5.1 pre-flight bar 1.90 at T 1,161 / 2.17
at lrv 1.3, §5.2 expected 250–300 trades, §7 what would make it wrong);
manifest entry appended (82 existing entries byte-identical, 83 load);
family `trend-tsmom`. No holdout-access provenance annotation (Tier 1, not
authorised; its absence consumes nothing).

**Code** `1473239`, before the run: `strategies/breadth_donchian20.py`
imports every D2-shaped object rather than re-typing it; 16 tests including
**D5 on a {BTC, ETH} universe equals D2 bar for bar** (and a 19-day entry
breaks it), prefix invariance with out-of-band panels truncated, and a
planted t+1 volume peek that goes red.

**Run** once, row `ef28f00c126d4f57a604956cccac6694`, `full_cpcv`, retire:

| | 1x | 2x |
|---|---|---|
| SR (full window) | **+0.9142** | **+0.8849** |
| net | +41,139.55 | +36,207.45 |
| price PnL | +82,587.53 | +79,652.81 |
| funding PnL | −37,755.00 | −36,445.29 |
| fees | 3,692.99 | 7,000.08 |
| PF / max DD | 1.202 / 78.3% | 1.174 / 79.4% |
| trades | **284** | 284 |

| gate | value | pass |
|---|---|---|
| DSR v3 ≥ 0.95 | 0.5271 (N 6→14, lrv 1.014, T 1,451) | no |
| ≥ 200 trades | 284 | yes |
| PF ≥ 1.2 | 1.202 | yes |
| DD ≤ 50% | 78.3% | no |
| SR ≥ 0.5 @1x, > 0 @2x | +0.914 / +0.885 | yes |
| beat BTC B&H (Sharpe or Calmar) | 0.914 vs 1.002; 0.644 vs 0.727 | no |
| Reality Check p ≤ 0.05 | 0.486 | no |

CPCV: 10 valid paths, path Sharpe mean −0.03, p50 −0.62, p95 +2.34.
§7 diagnostics: BTC+ETH 59.8% of trade PnL; churn 7.4% of exits; cap bound
16.5% of days; top-5 trades 45.4% of trade PnL; 42 symbols traded;
universe non-empty from 2020-04-01.

**Final gate:** not run — D5 failed dev. Holdout virgin.

**Finding worth a look (BK-0033):** full-window SR +0.91 against CPCV
block-local mean −0.03. A design whose edge lives in multi-month holds may
be structurally invisible to 10 blocks of 146 daily bars with a 90-bar
warmup. Not a claimed defect — D5 also fails the full-window benchmark and
drawdown criteria — but unverified whether warmup bars enter the block
concatenation as zero returns.

### Stage 4 — D2 paper observation (`8d39e2b`)

Feasible entirely in Tier 3: `strategies/d2_observation.py` (a
`BaseStrategy` that replays the same `BTCETHDonchian20` object over CLOSED
daily candles) and `scripts/paper_observe_d2.py` (refuses unless
`TRADING_MODE == "paper"`; only exchange call `fetch_ohlcv`; JSON state).
`main.py`, `portfolio/manager.py`, `strategies/base.py`, `config.py`
untouched. 7 tests: adapter weight equals D2's on 4 seeds; an intraday
spike on the open candle cannot enter while the same spike closed does.

First run 2026-12-02 18:04 UTC (last closed bar 2026-12-01): BTC/USDT
weight 0 → FLAT, ETH/USDT weight 0 → FLAT, no fills. Seven fidelity gaps
are listed in `research/paper_observation_d2/README.md`; the material one
is **no funding**.

### Owner decisions honoured

- The `commit_gate_violation` observation for `fc1c9ff` and its retraction:
  both kept, nothing deleted.
- BK-0029: the multi-symbol paper path was NOT built.
- The 200-trade floor is unchanged; D2/D3 stay retired as recorded.

### Gates

Final: pytest `backtest/tests data/tests` **727 passed, 6 skipped**;
`eval/run_tier1.py` **158/158**; commit hooks clean on every commit
(two subject/magic-number refusals fixed, not bypassed).
