# Bot Status

Last updated: 2026-12-03 (crypto follow-up loop: D5 BreadthDonchian20
RETIRED on a measured 284 trades; D2 paper OBSERVATION started; BK-0031 and
BK-0025 closed)
Previously 2026-12-02 (Phase 4.G trend-ensemble + listing-short batch
CLOSED, 0 of 4 passers, no holdout read)
Previously 2026-09-02 (governance port from siamese-reconcile; Phase 4.F
perp-structural batch pending)
Supersedes the 2026-04-17 snapshot (preserved in git history).

## Crypto follow-up loop (2026-12-03)

Report: `docs/crypto_followup_2026-12_report.md`. **No holdout read.**

| design | family | n | SR 1x | SR 2x | DSR | bar | economic | RC p | verdict |
|---|---|---|---|---|---|---|---|---|---|
| D5 BreadthDonchian20 | `trend-tsmom` | 284 | +0.9142 | +0.8849 | 0.5271 | 1.90 | fail (DD 78.3%, BTC B&H) | 0.486 | retire |

D5 decomposition, 1x / 2x: net +41,139.55 / +36,207.45; price PnL
+82,587.53 / +79,652.81; funding −37,755.00 / −36,445.29; fees 3,692.99 /
7,000.08. trials.log `ef28f00c…`. Pre-registration `a2a62c4`; code
`1473239`. Measured, not untestable: the trade floor is cleared and CPCV
ran 10 valid paths.

**Paper OBSERVATION (observation-only, retired design D2, not a deployment
candidate):** D2's rule on BTC/USDT and ETH/USDT as two single-symbol paper
strategies (`scripts/paper_observe_d2.py`, state in
`research/paper_observation_d2/`). First run 2026-12-02 18:04 UTC: both
FLAT, no fills. Not scheduled; seven fidelity gaps in that folder's README
(no funding, no daily rebalance, weight capped at 1.0, ...).

Harness: BK-0031 closed (commit layer, push script and live bash hooks are
Tier 1); BK-0025 closed (superseded-window Sharpes leave the V pool, still
count in N; `apply_trial_gates` marks window drift). BK-0032 opened (no
append-only supersession; the duplicate CryptoDualMomentum row is NOT
tagged — HUMAN NEEDED).

## Phase 4.G — Trend-ensemble + listing-short batch (dev CPCV, 2026-12-02)

**CLOSED 2026-12-02, 0 of 4 passers. NO HOLDOUT READ.** Full report:
`docs/crypto_research_megaloop_2026-11_report.md`. Plan section: Phase 4.G
in `docs/MASTER_PLAN.md`.

Substrate: Binance USDT-M perpetuals, DAILY bars, 923-symbol universe
(delisted INCLUDED - 31 symbols' data stops before 2026-10, LUNAUSDT and
ANCUSDT both at 2022-05-13). Dev `2020-01-01 -> 2024-01-01`. Engine
`backtest/engine_cs.py` via the NEW `backtest/cpcv_cs.py`; `leverage=1.0`
so no pre-registered exit is pre-empted by a margin call.

| design | family | n | SR 1x | SR 2x | DSR | bar | economic | verdict |
|---|---|---|---|---|---|---|---|---|
| D1 TrendEnsembleDonchian | `trend-tsmom` | 949 | +0.4563 | +0.4298 | 0.2116 | 1.64 | fail | retire |
| D2 BTCETHDonchian20 | `trend-tsmom` | 58 | +1.1039 | +1.0813 | CPCVError | 1.64 | n/a | retire |
| D3 BTCETHDonchian20_NegFunding | `trend-tsmom` | 58 | +1.1188 | +1.0959 | CPCVError | 1.64 | n/a | retire |
| D4 NewListingShort | `listing-short` (NEW) | 203 | +0.1188 | +0.0996 | 0.3886 | 1.08 | fail | retire |

Gross-vs-net decomposition, 1x costs, $10,000 initial:

| design | net | price PnL | funding PnL | fees | max DD |
|---|---|---|---|---|---|
| D1 | +980.11 | +1,499.56 | -459.36 | 60.10 | 13.3% |
| D2 | +21,843.56 | +28,680.59 | -6,234.82 | 602.21 | 30.9% |
| D3 | +22,974.97 | +29,989.30 | -6,371.27 | 643.06 | 31.5% |
| D4 | +144.83 | **-498.49** | **+817.01** | 173.69 | 27.6% |

Reality Check: p = **0.7280** on the purged CPCV-block basis (D1 and D4,
the only two with block series); p = **0.0245** on a full-window basis
across all four, best candidate D3. Neither is a pass - the gate is DSR
AND economic AND Reality Check, and D3 fails the first two.

**Read these three facts together or not at all.**

1. **D2/D3 are UNTESTABLE at this universe size, not killed.** The only
   profitable designs in the batch (+218% / +230% over four years, PF
   ~1.95, Sharpe ~1.10 surviving 2x costs) retire on **58 trades** against
   a 200-trade floor and 1 valid CPCV block of 10. Their own section 5.2
   pre-registered this as the most likely failure mode before any data
   ran. **This is not a verdict on trend-following.**
2. **D4's mechanism was REFUTED while its bottom line was positive.**
   Price PnL is negative; the entire profit is funding a short receives,
   and 2x costs take net to -11.92. Top 5 trades +1,639.69 against a
   total trade PnL of +62.03 (26.4x), so the edge is a lottery on a few
   collapses. 2 liquidations survived `leverage=1.0`: two listings gapped
   from under +50% to past +98% in one bar, so the pre-registered stop
   could not be honoured.
3. **D1's edge is real, diversified and too small.** 949 trades, 64
   symbols, 36 active months, top-5 share 21% - healthy shape, SR +0.46
   against a 1.64 bar.

Stage 1 replications, same batch: CryptoDualMomentum +1.9006 -> +0.4061
(CPCVError, 18 trades) and CrossSectionalFundingRateCarry +1.0964 ->
+0.5141 (579 trades, DSR 0.1764). **Both confounded by the 2026-06-11
holdout regeneration**, which moved `holdout_start` 2025-09-22 ->
2025-05-01; the decomposition is permanently unavailable because measuring
the original window means reading what is now holdout (BK-0025).

Defects: BK-0026, BK-0027 (delivery futures in the kline cache would have
manufactured a D4 edge), BK-0028, BK-0029 (no weight-based strategy can
reach paper mode).

## Current state (2026-09-02)

**Phase 4.E Microstructure / Order-Flow: CLOSED, 0 of 4 passers** (detail
below).

**Phase 4.F Perp-structural: CLOSED same day, 0 of 3 families TESTABLE.**
Not three kills — three families whose minimum detectable effect exceeded
their own pre-registered threshold, so a "killed" verdict would have recorded
the sample size rather than the substrate. `backtest/trials.log` gained ZERO
rows (discovery screens write ledger rows, not trials) and the holdout was
never read. Full table in `docs/MASTER_PLAN.md` § Phase 4.F; per-family
detail and the power arithmetic in `research/discovery/*.md`.

**The standing deliverable is the §A.6 fallback**, `docs/passive_overlay_2026-09.md`:
passive 50/50 BTC/ETH with a 200-day trend filter and 20 % vol target.
Drawdown −15.97 % vs −76.26 % buy-and-hold (79 % relative reduction), Calmar
0.33 vs 0.16, at the cost of 57 % of the return. **It is risk management, not
alpha** — no trials.log row, scored outside the verdict tree, and it would
fail gate v2's IR test by construction. A paper-mode config and a monthly
monitoring list are in that report. Awaiting a human decision on direction
(BK-0015).

**Governance layer replaced (2026-09-02).** The guard layer was ported from
`siamese-reconcile` (HEAD `2f13045`) because crypto-bot's own layer was not
running. Two defects, both measured that day:

1. **Every bash hook failed open.** All fifteen parsed stdin with `jq`, which
   is not installed on this machine. They exited 127, which Claude Code treats
   as non-blocking — so `sacred-block.sh`, `no-secrets-in-bash.sh`,
   `no-deploy.sh` and `path-allowlist.sh` blocked nothing, for months.
2. **`.githooks/` was never activated.** `.githooks/pre-commit` (sacred diff
   block + magic-number gate + `pytest -m fast`) and `.githooks/commit-msg`
   (`[mandate-H]` gate) both say "Activated via: git config core.hooksPath
   .githooks" — but `core.hooksPath` was never set, so git ran `.git/hooks/`,
   which held only the trial-queue validator.

Now: Python hooks that fail CLOSED, one tier map (`.claude/hooks/file_tiers.py`),
a fixture-pinned gate (`python eval/run_tier1.py`, 122 fixtures, plus a
`--self-check` that proves the fixtures can go red), and
`scripts/install_git_hooks.sh` chaining `.git/hooks/` → `.githooks/` +
the Mandate L backlog gate without dropping the queue validator. The push
boundary moved from the push to the GATE (CLAUDE.md mandate G): CC pushes its
own finished, gated work via `bash scripts/post_commit_sync.sh`.

**Deployment:** paper mode, unchanged. No live capital, no live venue.

## Phase 4.E — Microstructure / Order-Flow batch (dev CPCV, 2026-07-03)

New family cluster `microstructure-orderflow` on the Binance Vision spot 1m
substrate (research substrate; execution venue OKX — cross-venue provenance
per the 2026-06-11 BNB precedent). Single-pair BTCUSDT, long-only, dev window
2021-01-01 → 2025-05-01 (holdout untouched, no holdout access this batch).
Fee-realism gate (Gate 1): each trial evaluated at OKX spot taker 0.10% +
slippage 0.05% AND at 2x fee 0.20% — retire unless the edge survives BOTH.
Gross-of-fee extrapolation = 2*sr_1x − sr_2x.

Batch **stopped on the 3-consecutive-failure escalation** (VolumeProfileAcceptance,
LiquiditySweepReversal, LVNTraversal all retired). Human decision 2026-07-03:
run VWAPInstitutionalBand only (the one distinct mean-reversion signal), close
the batch for HVNMeanReversion / DeltaDivergence / BreakoutDeltaConfirmed. Skips
write **NO trials.log row** (a skip is not a statistical draw and must not
inflate the family multiple-testing count — 2026-06-11 precedent).

| Strategy | TF | Verdict | net sr (1x / 2x) | gross (2sr1x−sr2x) | DSR (1x) | n_trades | Status |
|---|---|---|---|---|---|---|---|
| VolumeProfileAcceptance | 1h | **retire** | −0.87 / −1.74 | ~0.00 | 0.036 | 607 | run |
| LiquiditySweepReversal | 15m | **retire** | −4.73 / −7.73 | −1.73 | ~0 | 1576 | run |
| LVNTraversal | 15m | **retire** | −7.75 / −11.43 | −4.07 | ~0 | 1384 | run |
| VWAPInstitutionalBand | 15m | **retire** | −2.87 / −4.39 | −1.35 | ~0 | 338 | run |
| HVNMeanReversion | 1h | — | — | — | — | — | PRE-REGISTERED, NOT RUN (batch closed) |
| DeltaDivergence | 15m | — | — | — | — | — | PRE-REGISTERED, NOT RUN (batch closed) |
| BreakoutDeltaConfirmed | 1h | — | — | — | — | — | PRE-REGISTERED, NOT RUN (batch closed) |

Diagnosis — **not merely cost-buried**: the gross-of-fee extrapolation shows
two of three run displacement strategies wrong-signed BEFORE fees (VPA ~0.00,
LSR −1.73, LVN −4.07), and the distinct VWAP mean-reversion signal is also
wrong-signed gross (−1.35). Buy-and-hold dev Sharpe is +0.49 (dev spans the
2022 bear — not a bull-window artifact), so every strategy massively
underperforms a passive long. The long-only microstructure/ICT entry
vocabulary has no positive gross expectancy on BTC spot at 15m–1h; realistic
0.10% taker cost then buries the high-turnover churn (607–1576 trades / 4y).
None borderline (DSR ≪ 0.95, outside ±0.05) — no borderline-consult triggered.

4 full_cpcv rows appended to trials.log (VPA, LSR, LVN, VWAP); per-bar series
persisted. 3 hypotheses pre-registered but not run. Follow-up: add the
`microstructure-orderflow` cluster to `backtest/strategy_families.json` — the
4 trials ran with the conservative V[SR]=1.0 per-strategy fallback (warning
surfaced; verdicts unaffected since all are deeply sub-threshold).

## Holdout regeneration 2026-06-11 (extended window) — DISCLOSURE

The holdout split was regenerated on 2026-06-11 (human pre-authorized,
gate-spec-v2 re-run work order; audit events in
`backtest/holdout_access.log`, caller
`phase4.gate_v2_rerun_batch.manifest_regen`):

- `data_start` = max(2021-01-01, first available candle per substrate).
  Backfilled bounds: BTC/ETH/SOL/XRP/ADA/AVAX/DOT/LINK/LTC/UNI spot 1d
  + BTC spot/perp 1h from 2020-11-10/11 (OKX archive depth);
  **BNB/USDT from 2022-12-21** (OKX listing — this caps every
  BNB-containing basket's intersection); BTC funding from
  **2021-08-31** (OKX archive starts 2021-09); Google Trends
  2021-05-02 → 2026-05-03 (pytrends 5-y window).
- Single global boundary: `dev_end = holdout_start =`
  **2025-05-01T00:00Z**; `data_end` = latest complete day (2026-06-11
  bound, earlier where a substrate ends earlier). Dev ≈ 52 months for
  BTC-only substrates, 44 months for FundingRateHarvest_BTC
  (funding-bound), **28.3 months for BNB baskets**.
- Holdout single-access enforcement stays ON; unattributed
  regeneration events no longer reset it (2026-06-11 harness fix).

**Contamination disclosure (required reading before any new-holdout
verdict):**

1. **AttentionMomentum** and **FundingRateHarvest_BTC** evaluated the
   OLD holdout window (2025-09-22 → 2026-04/05) on 2026-05-08;
   verdicts were observed (params NOT retuned since). Their
   new-holdout verdicts carry a contamination asterisk.
2. **Global overlap (applies to every strategy, not just the two
   above):** the new holdout_start (2025-05-01) is EARLIER than the
   old one (2025-09-12/22), so the new holdout's first ~4.5 months
   were inside the OLD dev window, which every pre-2026-06-11 trial
   read freely. No strategy's new-holdout verdict is on fully unseen
   data; the only fully virgin segment is (old data_end ≈ 2026-04/05,
   new data_end]. The work-order text described non-rerun strategies'
   new holdout as "clean" — that holds only for the post-2026-04
   tail; recorded here so the asterisk is applied evidence-side, not
   prompt-side.

## Gate-spec-v2 re-run batch 2026-06-11b — post-BNB-backfill results

BNB cross-venue backfill (Binance 2021-01-01->2022-12-21, seam max
divergence 0.13%, provenance in manifest notes + cache sidecar)
unblocked the four MinTRL-skipped candidates. Dev only; same
variation_ids; gate spec v2.

| Strategy | MinTRL pre-check | Dev verdict | Gate numbers | orig vs re-test sharpe |
|---|---|---|---|---|
| CrossSectionalMomentum | TESTABLE (1,581 >= 985) | **retire** (DSR floor) | alpha +0.89/yr p=0.0153 PASS; IR 0.525 PASS; DSR 0.787 < 0.95 FAIL (family sr_zero 0.61) | +1.6423 -> +0.9443 |
| AltcoinSeasonRotation | TESTABLE | **retire** (DSR floor) | alpha +0.88/yr p=0.0155 PASS; IR 0.512 PASS; DSR 0.690 FAIL | +1.6767 -> +0.8359 |
| NewsSentimentMomentum | TESTABLE | **under_tested** | MinTRL 1,876 > 1,571 bars; DSR(forensic) 0.051. VOLUME PROVENANCE CAVEAT: sentiment proxy consumes market volume; BNB segment is Binance volume | +1.4838 -> +0.7185 |
| AttentionMomentum | TESTABLE (1,460 >= 994) | **under_tested** | MinTRL 1,666 > 1,450 bars; DSR(forensic) 0.081 | +2.1057 -> +0.7691 |

Notable: CSMom + AltcoinSeason are the first trials to PASS the v2
directional baseline gate (significant NW alpha AND IR >= 0.5 vs BTC
B&H) — genuine alpha on 2021-2025, retired purely on the
multiple-testing floor. Every re-test sharpe is roughly half its
bull-window original; the audit's bull-window-inflation thesis holds
across the board.

FundingRateHarvest_BTC RETIRED 2026-06-11 and archived
(strategies/archive/funding_rate_harvest/KILL_REPORT.md); Phase 4.B
closed with 0 passers.

## Gate-spec-v2 re-run batch 2026-06-11 — running results

Pre-justified batch (work order 2026-06-11); same variation_ids as the
original trials, extended window, gate spec v2. DEV ONLY — no holdout
access. MinTRL pre-check at target true annualised Sharpe 1.0
(units-correct eq.13, actual dev B&H moments).

| Strategy | MinTRL pre-check | Dev verdict | Numbers | vs original trial |
|---|---|---|---|---|
| CrossSectionalMomentum | 862 bars < 963 needed — INSUFFICIENT DATA (BNB cap 2022-12-21) | not run | n/a | orig retire (sr 1.64 vs B&H 1.94, no significance test) |
| AltcoinSeasonRotation | 862 < 963 — INSUFFICIENT DATA (BNB cap) | not run | n/a | orig retire (sr 1.68) |
| NewsSentimentMomentum | 862 < 963 — INSUFFICIENT DATA (BNB cap; sentiment proxy is OHLCV-derived, no extra cap) | not run | n/a | orig retire (sr 1.48) |
| AttentionMomentum | 862 < 963 — INSUFFICIENT DATA (BNB cap; trends span 2021-05-02..2026-05-03 not binding) | not run | n/a | orig keep -> retire_holdout (sr 2.11) |
| FundingRateHarvest_BTC V2b | TESTABLE (32,112 >= 23,746) | **under_tested** | sr +0.5007; CPCV p50 +0.056; PSR ~0.76 (< 0.95, forensic); DSR 0.044 vs sr_zero 1.74 (carry N=4); MinTRL@realized-SR 179k bars | orig dev sr +2.8992 KEEP -> holdout -1.14 retire. Extended window (incl. 2021-09 -> 2022 carry collapse) removes the edge; bull-window artifact confirmed |

Skipped strategies recorded in their literature files; NO trials.log
rows for skipped runs (a pre-check skip is not a statistical draw and
must not inflate family N). Unblocking the four 1d baskets requires a
basket change (BNB substitution = pair substitution = human decision)
or ~3.5 more months of BNB history.

FRH re-test trial row: trial_id 2567dbd3eb9a442986a5f83a1ceddd7e
(notes carry the "extended-window re-test under gate spec v2" marker;
per-bar series persisted; vol threshold recalibrated 0.4284 -> 0.5220
by the pre-specified dev-median rule).

## Current state (2026-09-02)

- **Current commit:** `e5975b3` — fix(data): universe_table delisted
  slack + perp-only filter (delivery/SETTLED/BUSD excluded). Local
  `main`, not pushed (push is human-only per CLAUDE.md). This commit
  is immediately followed by a docs/bookkeeping commit (recon report,
  trial-queue reconciliation, this refresh) — see git log for the
  current HEAD if it has moved past `e5975b3`.
- **Working tree:** clean at commit time (no uncommitted changes
  outside the two commits described above).
- **Server deployment:** droplet `kanin@104.248.145.189` paused since
  2026-04-29; `.cron-pause` present; no paper-trading process running.
  Paper capital was reset to $100k on 2026-04-26. The server's checked-
  out commit has not been advanced since the pause.
- **Bot state:** OKX paper mode is the configured default (`paper_mode
  = True`); nothing is currently deployed, paper or live. Phase 4.E
  (microstructure/order-flow, 2026-07-03) closed at **0/4** — all four
  run hypotheses (VolumeProfileAcceptance, LiquiditySweepReversal,
  LVNTraversal, VWAPInstitutionalBand) retired wrong-signed gross of
  fees; 3 pre-registered hypotheses were never run (batch closed on
  the 3-consecutive-failure rule). Zero holdout passers across ~44
  designs tested to date (see `docs/research_revival_2026-09.md` §0).
- **Pending human decision:** a Phase 4.F proposal ("Perp-structural,
  mechanism-first" on the Binance USDT-M perp archive substrate) is
  awaiting approval — see `docs/research_revival_2026-09.md` §C/§E
  (ranking, first batch, exit-ramp decision list) and
  `docs/revival_handoff_2026-09-02.md` (verified state this proposal
  was built on). No trial has run against this substrate yet.

## Per-strategy status — Phase 3c verdicts (2026-04-26)

Source: `backtest/trials.log` rows from 2026-04-25 19:48 onward + the
BearShort post-fix re-run on commit `25bd843`. All strategies tested at
N=20 against `sr_zero_expected = +1.9007`.

| Strategy | Symbol | Phase 3c verdict | observed_sharpe | dist mean | n_trades | Notes |
|---|---|---|---|---|---|---|
| DCA | BTC/USDT | RETIRE | +1.3527 | +2.0295 | 194 | Failed multiple-testing null at N=20 |
| Supertrend | ETH/USDT | RETIRE | -1.6388 | -1.6235 | 302 | Net-losing in dev |
| GridTrading | SOL/USDT | RETIRE | +1.5004 | +2.3377 | 1035 | Failed multiple-testing null |
| Breakout | AVAX/USDT | RETIRE | -1.3337 | -1.3870 | 134 | Net-losing |
| TrendFollowing | BTC/USDT | RETIRE | -1.7708 | -1.7672 | 374 | Net-losing |
| BearShort | BTC/USDT | RETIRE | -2.9643 | -3.4565 | 198 | Post-fix re-run on commit `25bd843`; pre-fix +1.3129 was sign-inverted by simulator bug |
| VWAP | ETH/USDT | RETIRE | +1.1389 | +1.9539 | 319 | Beat baseline (+0.68 ETH B&H); failed multiple-testing null |
| VolatilityBreakout | BTC/USDT | RETIRE | -3.6221 | -3.9081 | 1687 | Net-losing |
| DualMomentum | BTC/USDT (rotates) | RETIRE | -2.3906 | -2.2850 | 1095 | Net-losing on dev_cpcv; supersedes the incomplete-3-year-run open question |
| MeanReversion | ETH/USDT | UNDER_TESTED | (CPCVError) | — | — | 4-filter stack self-suppressed below `_MIN_TRADES_PER_BLOCK` in 7/10 blocks; no row written (atomicity) |

Phase 3c bucket summary: 9/10 RETIRE + 1/10 UNDER_TESTED (MeanReversion).
Zero strategies cleared the deploy gate. Phase 4 branch decision pending
per `docs/open_questions.md`.

See `docs/strategies.md` for per-strategy diagnosis and next actions
(includes both the Phase 3c verdict and the historical 3-year-backtest
diagnosis), `docs/strategy_evidence_audit_2026-04-26.md` for the
mechanism-level audit, and `docs/strategy_failure_analysis_2026-04-19.md`
for the original failure write-up.

## Phase 4.A resurrection batch — running results

| Strategy | Variation | Trial date | Result | Status |
|---|---|---|---|---|
| Supertrend | `phase4a-daily-resurrection-v1` | 2026-04-29 | CPCVError (per-block trades < 5 floor); headline Sharpe +1.12 vs B&H +0.68 on 13 trades, but `under_tested` per `min_trade_count=30` | Retired — no variation #2 (literature pre-condition) |
| DualMomentum | `phase4a-weekly-5basket-v1` | 2026-04-29 | CPCVError (4/10 valid blocks; warmup amortization on block-isolated CPCV); headline Sharpe −1.20 / 44 trades single-pass; valid-block Sharpe mean −1.11 | Retired — no variation #2 (academic foundation exhausted) |
| GridTrading | `phase4a-regime-conditional-v1` | 2026-04-29 | RETIRE (full_cpcv, all 10 blocks valid). observed_sharpe +0.8805 vs sr_zero_expected +1.9007 (margin −1.02) and SOL B&H +1.8133 (margin −0.93); n_trades 601 (down from Phase 3c 1035, gate −42%); dist mean +2.40 / std 1.37; mt_mean_pass=False, baseline_pass=False | Retired — no variation #2 (no citation supports gate / param / basket perturbation under no-p-hacking) |

`count_distinct_variations("Supertrend")` = 2 / 20 (slot consumed by
the retired variation; cap effectively closed per the
indicator-provenance pre-condition).
`count_trials_for_dsr("Supertrend")` = 1 (smoke row excluded — DSR
multiple-testing inflation unaffected by this trial).

`count_distinct_variations("DualMomentum")` = 2 / 20 (slot consumed
by the retired variation; cap effectively closed per the
academic-foundation-exhausted precondition — Liu/Tsyvinski/Wu 2022
parameters are at the academic standard, further variation requires
a citation that does not exist).
`count_trials_for_dsr("DualMomentum")` = 1 (smoke row excluded — DSR
multiple-testing inflation unaffected by this trial; Phase 3c
`rescue-default` row remains the sole full_cpcv contributor).

`count_distinct_variations("GridTrading")` = 2 / 20 (slot consumed
by the retired variation; cap effectively closed — none of the
candidate variation #2 paths (gate widening, parameter perturbation,
multi-pair basket) clears the no-p-hacking bar, see
`research/gridtrading-literature.md` § "Why no variation #2").
`count_trials_for_dsr("GridTrading")` = 2 (full_cpcv row, NOT smoke
— the gate produced 601 trades distributed across all 10 blocks, so
the harness produced a clean verdict; both this row and the Phase
3c `rescue-default` row count toward DSR multiple-testing).

Source: `research/supertrend-literature.md` § "Trial #1 outcome
(2026-04-29)", `research/dualmomentum-literature.md` § "Trial #1
outcome (2026-04-29)", and `research/gridtrading-literature.md` §
"Trial #1 outcome (2026-04-29)" for the full forensics;
`backtest/trials.log` last three rows for the harness records.

Cross-strategy harness finding: Supertrend and DualMomentum hit
`CPCVError` for the same structural reason (block-isolated CPCV
pays the warmup window in every block, eating a significant
fraction of each ~2078-candle block on the current dev-window
length). GridTrading did NOT hit this — its 24-candle warmup is
small relative to block size, the gate produced 601 trades, and
all 10 blocks were valid. Tracked as an open harness-design
question in `docs/open_questions.md` § "Block-isolated CPCV
warmup amortization (structural)".

## Phase 4.B kickoff — data layer running results

Tracks A-D delivered 2026-04-29; Track C drift caught and
corrected 2026-04-30.

| Track | Deliverable | Status |
|---|---|---|
| A | data/okx_perp.py — OKX USDT-M perp OHLCV ingestion (CCXT swap-mode, separate cache namespace) + 13 unit tests | Landed |
| B | data/okx_funding.py — funding-rate history with 1h mark-OHLCV snap-merge + 12 unit tests | Landed |
| C | research/funding-rate-literature.md — hypothesis-of-record with Variation #1 single-pair + Variation #2 stub, pre-trial gates persisted | Landed (drift corrected 2026-04-30) |
| D | research/funding-rate-risk-model.md — per-leg margin, liquidation, funding payment math, exit triggers (variation-agnostic per Task 2 scope statement) | Landed |

Live OKX halt-consult verification (scripts/phase_4b_halt_consult_check.py):
BTC-USDT-SWAP and ETH-USDT-SWAP both PASS history-depth (>= dev_end
2025-09-12) and 8h funding cadence (90 settlements, exact 8h).

Tests: 263 passed (238 pre-existing backtest + 25 new data layer).
No changes to trials.log, holdout_manifest.json, holdout_access.log.

Tracks E-I (perp simulator, engine_perp, run_cpcv_perp, manifest
schema for first pair, position management) are gated on G1/G2/G3
chat decisions (G1 = StrategySlot unchanged + new BaseSimulator
Protocol; G2 = parallel run_cpcv_perp with shared cpcv_common.py;
G3 = `legs` field + `funding_cadence_hours` for single-pair
Variation #1 entry, multi-pair manifest schema deferred to
Variation #2). Sign-offs not yet committed.

## Phase 4.B Variation results

| Strategy | Variation | Trial date | Result | Status |
|---|---|---|---|---|
| FundingRateHarvest | `phase4b-delta-neutral-singlepair-btc-v1` | 2026-05-02 | FINAL_GATE RETIRE. Holdout sharpe +0.3527 vs sr_zero_expected +0.5198 (margin -0.1671), dsr_holdout 0.005407, n_trades 11 (10 funding_flip + 1 backtest_end), signal_event_count 663. Mechanism worked (656 settlements processed at 0.989 ratio), economics did not clear MT null. Dev_cpcv historical context (passed 2026-05-02): observed_sharpe +4.3395, cpcv mean +5.1669, dsr_validation 0.999995, n_trades 36. Dev↔holdout sharpe gap (5.17 → 0.35) = structural-failure-mode signal. trial_id 199abc0a (final_gate) inheriting cpcv block + dsr_validation from f2c343c3 (full_cpcv). | RETIRE — V2 structural redesign required |

`count_distinct_variations("FundingRateHarvest")` = 1 / 20
(slot consumed by Variation #1, retired post-holdout; 19
remain for V2+ structural-redesign hypotheses).
`count_trials_for_dsr("FundingRateHarvest")` = 2 (full_cpcv
f2c343c3 + final_gate 199abc0a; smoke 014bc0d9 superseded
by 6c395ab and excluded).

Source: `research/funding-rate-literature.md` § "Variation #1 —
phase4b-delta-neutral-singlepair-btc-v1" for the hypothesis-of-
record + parameter row + source citations; `backtest/trials.log`
trial_id `f2c343c3fb2c4c029b66063d38a96605` for the harness
record. Three superseded prior trial_ids document the
diagnostic chain (`8acd27ae` stale-cache → `2b9bd83b` script-
level months-math → `e7eba18a` harness-level months-math); see
git log for fix-SHA chain (`6c395ab` → `1e71be4` → `2817c3f`).

Cross-strategy harness finding: the substrate-coverage assertion
+ ANOMALY D (per-block zero-coverage abort) added in the fix-
SHA chain are reusable for any future Phase 4.B variation
using funding-rate substrate. Defence-in-depth against the
months-math class of bugs.

## Phase 4 scope: Branch C (selected 2026-04-26)

Phase 3c dev_cpcv at N=20 against sr_zero_expected = +1.9007 produced
9/10 RETIRE + 1/10 UNDER_TESTED, and the BearShort post-fix re-run
(observed_sharpe -2.9643, all block-Sharpe quantiles negative,
dsr_validation 0.0) forecloses Branch B. The dominant input from
`docs/strategy_evidence_audit_2026-04-26.md` is that Hypothesis B
(retail templates lack edge regardless of timeframe) dominates
Hypothesis A (1H/single-pair is the structural issue): the audit's own
best case for Branch A is "rescues 1-2 borderline cases; does not
unlock the cohort," and Cakici et al. (2024) — sophisticated ML on
weekly barely surviving transaction costs — caps the upside of a
daily/multi-pair retail-template redesign well below what 3-4 months
of work justifies.

Branch C preserves the Phase 3b validation harness (block-Sharpe CPCV,
DSR, MinTRL, verdict tree, B&H baseline, threshold calibration) as
substrate-agnostic infrastructure for whichever follow-on direction
comes next, rather than spending it on continued retail-crypto
iteration. The 9/10 RETIRE result is itself a real finding — the
harness correctly identifying that this substrate doesn't carry edge
is what it was built to do. Specific Phase 5 direction (prediction
market bot or alternative) deliberated separately.

## Pre-Phase-3c reference (2026-04-19 3-year backtest)

Preserved for context. Superseded as a deploy signal by the Phase 3c
verdicts above; retained because the OOS bucket diagnosis is still useful
for any future redesign.

| Strategy | Symbol | Status | OOS Ret% | OOS Sharpe | Trades | Notes |
|---|---|---|---|---|---|---|
| VWAP | ETH/USDT | Working | +17.43% | +2.30 | 123 | Only strong OOS Sharpe in 3-year |
| BearShort | BTC/USDT | Working | +0.35% | +1.11 | 69 | Shorts verified working (side="short") |
| GridTrading | SOL/USDT | Working | +0.20% | +0.73 | 359 | Grinding positive |
| DCA | BTC/USDT | Concerning | -7.15% | -0.83 | 52 | 92% win rate but losing — risk/reward imbalance |
| MeanReversion | ETH/USDT | Failing | -4.19% | -2.27 | 13 | Barely fires; EMA filter too tight |
| Supertrend | ETH/USDT | Broken | -46.07% | -2.78 | 95 | 29.5% win rate, avg loss > avg win |
| TrendFollowing | BTC/USDT | Broken | -38.17% | -2.64 | 119 | 28.6% win rate too low for EMA9/21 |
| Breakout | AVAX/USDT | Broken | -36.16% | -2.78 | 47 | 91.5% stop_loss exits — breakouts fail on AVAX |
| VolatilityBreakout | BTC/USDT | Broken | -21.87% | -2.98 | 415 | 1-candle exit design flaw, net-negative EV |
| DualMomentum | BTC/USDT (rotates BTC/ETH/BNB) | Incomplete | — | — | — | 3-year run killed at 150-min timeout; 3-month smoke showed 55 rotations working |

## Phase 3b infrastructure (COMPLETE)

The full validation harness is live: holdout split, trials.log writer,
block-Sharpe CPCV, DSR, MinTRL, buy-and-hold baseline, verdict tree, and
threshold calibration all shipped. Future backtest data access goes
through `backtest/holdout.py`, not directly through the L1 cache.

| File | Role |
|------|------|
| `backtest/holdout_manifest.json` | Per-strategy `data_start`, `dev_end`, `holdout_start`, `data_end`, `timeframe`. Source of truth for the split. |
| `backtest/holdout.py` | Public accessors `load_dev(strategy_id)` and `load_holdout(strategy_id, caller=..., reason=...)`. Strict single-access enforced on holdout. |
| `backtest/holdout_access.log` | Append-only audit log. Every `load_holdout` call appends one event; every regenerate appends one `regenerated=true` event. |
| `backtest/generate_holdout_manifest.py` | `generate_initial()` for first setup; `regenerate_manifest()` for redrawing the split. |
| `backtest/cache.py` | Enforces `HoldoutBypass` on any read overlapping holdout. Pass `until_ts=get_symbol_dev_cutoff(symbol)` to restrict to dev. |
| `backtest/logs.py` | JSONL read/write plumbing, schema-agnostic. |
| `backtest/trials.py` | Schema-validating JSONL writer for `backtest/trials.log`. Schema v1, sacred-harness-adjacent. Per-trial-type required-field enforcement; canonical sha256 `params_hash`; final-gate guard cross-referenced against `holdout_access.log`. |
| `backtest/cpcv.py` | Block Sharpe distribution. Equal-row block split of the dev window, fresh `strategy_factory()` per block, per-block Sharpe via the engine's formula, purge/embargo at boundaries. Replaces López de Prado path-CPCV (see `docs/validation_framework.md` § "Block Sharpe distribution"). |
| `backtest/dsr.py` | Deflated Sharpe Ratio per Bailey & López de Prado 2014. Inputs: observed Sharpe, σ of Sharpe, skew, kurtosis, sample size, multiple-testing N. |
| `backtest/baseline.py` | Buy-and-hold baseline Sharpe per strategy. Comparison surface, NOT sacred (per file docstring). |
| `backtest/verdict.py` | Verdict tree orchestration. Combines DSR + MinTRL + trade-count + baseline tests into a final keep / retire / under_tested decision. |
| `backtest/calibration.py` | Empirical threshold calibration via synthetic signal-vs-noise test bench. NOT sacred (per file docstring). |

Caller convention for `load_holdout`: 
`<phase>.<strategy_id>.<purpose>` — phase ∈ {phase3c, phase3d, 
phase4, phase5, manual}, strategy_id matches manifest key 
case-sensitively, purpose ∈ {final_dsr, regression_check, 
manual_inspection}. Validated by regex; invalid callers raise 
without writing to the audit log.

Modifying `backtest/holdout.py`, `backtest/holdout_manifest.json` 
schema, or `docs/validation_framework.md` requires human approval 
per `CLAUDE.md` (sacred harness).

## Kelly sizing state

Phase 2c regime-aware wiring is in place (`KellyCalculator` checks
`REGIME_PRIORS[regime][strategy]` first). However, `REGIME_PRIORS` at
`portfolio/kelly.py:223` is currently an empty dict. Every Kelly calculation
falls back to `ALL_REGIME_FALLBACK` at line 141. Result: the bot is
functionally using pre-Phase 2c Kelly logic until Phase 3d produces
per-regime Sharpe data to populate `REGIME_PRIORS`.

Additionally, `portfolio/kelly.py:353` sets `recommended_kelly = half_kelly
if n_trades >= 20 else quarter_kelly`, and line 336 returns
`recommended_kelly=0.0` in an early-return case. Low-trade strategies
therefore have Kelly sizing at zero or quarter fractions. Phase 3c/3d will
resolve this as validated strategies accumulate enough trades.

## Validation performance

- Single-strategy dev_cpcv (10 blocks, BTC/USDT 1H, ~29 months dev):
  ~15-30 minutes wall-clock on the dev machine.
- All-strategy dev_cpcv: ~13 hours wall-clock (the 2026-04-25 run from
  19:48 ICT to ~next-day-morning UTC).
- 3-year full backtest: deprecated as a deploy gate. CPCV on dev + DSR
  on holdout is the gate per `docs/validation_framework.md`.

## Infrastructure

- **L1 OHLCV parquet cache** with a 24-hour TTL — persistent across runs, keyed
  by `(exchange, symbol, timeframe, since)`.
- **Per-strategy symbols** sourced from `config.STRATEGY_SYMBOLS`, replacing
  the earlier "everything trades BTC" assumption.
- **Multi-symbol rotation** support in the engine for DualMomentum
  (BTC/ETH/BNB basket, best-momentum wins each evaluation window).

### Development infrastructure

- **Mac (`kanin@MacBook-Pro-khxngKanin`):** primary development. Code edits,
  chat with Claude, git operations.
- **Threadripper PC (specs pending from Kanin):** planned compute node for
  heavy backtest runs. Integration via Claude Code SSH tunnel (Option B).
  Setup pending Phase 3b start.
- **DigitalOcean Singapore (`kanin@104.248.145.189`):** paper-trading
  production. Currently on commit `4a51f0b` (pre-Phase 3a).

### Deploy gates

- **Iteration:** 3-month smoke test (fast, local, exploratory).
- **Deploy gate:** 3-year full backtest + CPCV + DSR on holdout (slow,
  complete validation).

Iterative work uses the former; nothing ships to paper without passing the
latter.

## Key files

- Checkpoint (server): `/home/botuser/crypto_bot/dashboard/data/portfolio_checkpoint.json`
- Paper state (server): `/home/botuser/crypto_bot/dashboard/data/paper_state.json`
- Bot logs (server): `sudo journalctl -u cryptobot --no-pager`

## Server commands

- SSH: `ssh kanin@104.248.145.189`
- Git pull: `sudo bash -c "cd /home/botuser/crypto_bot && git pull"`
- Restart: `sudo systemctl restart cryptobot cryptodashboard`
- Logs: `sudo journalctl -u cryptobot -n 50 --no-pager`

## What changed since the 2026-04-17 snapshot

- Phase 2c (regime-aware Kelly) was completed at commit `4a51f0b`.
- Phase 3a shipped (commit `f2d29cf`): backtest redesign with per-strategy
  symbols, L1 OHLCV cache, DualMomentum multi-symbol rotation, and the
  `base.py` kwarg fix.
- 3-year backtest was run across 9/10 strategies; DualMomentum hit the
  150-min process cap.
- Supertrend and BearShort were vectorized in the working tree for the
  ~10× speedup noted above.
- Strategy reality check: only 3 of 10 show positive OOS Sharpe on 3-year data,
  which forces the Phase 3b validation framework before any further
  iteration or deploy.
- Phase 3b chunk 5 shipped: `trials.py` writer for `backtest/trials.log`,
  CPCV skeleton, schema-validating JSONL append, final-gate guard.
- Phase 3b chunk 6 shipped: block Sharpe distribution implementation in
  `backtest/cpcv.py` replacing path-CPCV (rule-based strategies have no
  fit/predict split, so path reassembly degenerates; block Sharpe preserves
  the multi-sample basis DSR requires). `docs/validation_framework.md` §
  "Block Sharpe distribution" updated to match.
- Phase 3b infrastructure completed: DSR, MinTRL, buy-and-hold baseline,
  verdict tree, and empirical threshold calibration all live alongside
  CPCV. Phase 3b is now a closed item.
- Phase 3c all-strategies dev_cpcv ran 2026-04-25: 9/10 RETIRE +
  1/10 UNDER_TESTED (MeanReversion CPCVError). Zero strategies cleared
  the deploy gate. Per-strategy verdicts in the table above; structural
  diagnosis in `docs/strategy_evidence_audit_2026-04-26.md`.
- Simulator short-pnl sign bug fixed (commit `25bd843`,
  `paper_trading/simulator.py`). BearShort dev_cpcv re-run on the post-fix
  simulator: observed_sharpe −2.9643 (was +1.3129 pre-fix, sign-inverted),
  RETIRE. Branch B of the Phase 4 fork is effectively foreclosed; see
  `docs/open_questions.md`.

## 2026-04-26 — Paper state reset

Paper state reset to fresh $100k baseline (both `portfolio_checkpoint.json`
and `paper_state.json` moved to `.corrupted-pre-shortpnl-fix-*` backups).

Reason: short-position realized PnL was sign-inverted by simulator bug;
fixed in commit `25bd843`. All accumulated paper-state numbers prior to
this reset reflected the inverted accounting and are not a valid baseline.

Trials.log invalidation policy is a separate followup — historical trial
rows touching shorts are sign-flipped but remain in the file pending
policy decision.

## Order-flow lab — CLOSED 2026-11-29, 0 of 12 setups passed (24 trials)

Owner decision Kanin 2026-11-28. Full report:
`docs/orderflow_lab_report_2026-11.md`. Rules: `docs/orderflow_setups_spec.md`.
Pre-registration: `research/orderflow_lab_preregistration_2026-11.md`.

**Outcome: all 24 attempts retire. Gross PnL is NEGATIVE in every one of
the 24 — total -107,282 USDT before any cost, against 51,652 of fees.**
So the setups are not cost-killed; there was no edge for costs to eat.
Reality Check p = 1.0000 (the best of 24 has a negative mean, so V
observed is below the whole re-centred null). Trade counts 298-4,349, all
above the 200 floor, so this is a measured failure and NOT the Phase 4.F
"untestable rather than killed" situation.

**Holdout: 0 reads.** 2024-01-01 onward stays sealed for all 24 designs.
No dev survivor, so spending a single-access read would have burnt the
one honest test worth having later.

Substrate (new, and the durable output): Binance USDT-M aggTrades,
164 monthly files / 82 GB / 4.56 billion trades, every file checksum-
verified, aggregated to 1m bars + 5m footprint and a causal 15m signal
frame. Pipeline verified against Binance's own klines — OHLC exact over
744 hourly bars, taker-buy volume to 2.7e-4. Execution venue remains OKX;
cross-venue provenance disclosure per the 2026-06-11 BNB precedent.

Fees verified 2026-11-28 from the live USDS-M table, logged out:
Regular User 0.0200% maker / 0.0500% taker. BNB discount and the
U-Margined promotion recorded but NOT used.

**Known limitation, established BEFORE the run:** the DSR >= 0.95
criterion is unreachable in family `microstructure-orderflow` — the bar
ran 3.84 -> 3.30 across the batch and the next design faces 3.28, above
the best dev Sharpe this project has ever recorded (+2.90). (A 6.00
figure published on 2026-11-28 was a projection error, corrected
2026-11-29.) BLP eq.7 scales the null by
sqrt(V[SR]) and this family's V[SR] = 6.41 comes entirely from four
Phase 4.E trials that failed badly and widely. The gate was NOT changed.
See BK-0022 (critical, owner call) and
`research/orderflow_lab_power_preflight.json`.

Harness defects found by building this lab: BK-0007 (fixed, two sites),
BK-0019, BK-0020, BK-0021, BK-0022, BK-0023.

MASTER_PLAN.md is NOT updated — a new batch is a new strategy CATEGORY,
which is human-only.

## Gate configuration — v2-economic-2026-11-29 (+ BK-0022 v3 null)

Owner decision Kanin 2026-11, authorized 2026-11-29. **Forward-only: no
existing verdict is revisited.** Config: `backtest/gate_config.py`.

**Economic gate (now load-bearing).** BK-0022's v3 null removed the
accidental economic bar the old inflated DSR null used to supply, so these
criteria are the only thing between a statistically-clean-but-pointless
design and a paper deploy:

- max drawdown cap **30% -> 50%** (owner tolerance: any loss under 50% is
  acceptable if the expected profit is data-backed);
- NEW net annualised Sharpe **>= 0.5 at 1x costs AND > 0 at 2x**;
- NEW must **beat BTC buy-and-hold on Sharpe OR on Calmar** (net CAGR /
  max drawdown) over the same dev window;
- unchanged: profit factor >= 1.2, the 200-trade floor, the Reality Check,
  holdout single-access.

**PROVISIONAL family bars — read before trusting a DSR number.** The v3
null scales eq.7 by a Newey-West LRV ratio measured on the trial's own
per-bar return series. Four of eight families have **no persisted series
at all**, so their ratio is an ASSUMED 1.0 — and **1.0 is the FLOOR, the
least strict value available, not a conservative default.** A family with
no series therefore gets the loosest possible gate. Those bars are marked
**PROVISIONAL** in `docs/bk0022_v2_v3_table.md`:

| family | lrv coverage | bar v3 | status |
|---|---|---|---|
| `microstructure-orderflow` | 28/28 | 2.08 | measured |
| `cs-momentum-rotation` | 2/7 | 1.66 | measured |
| `sentiment-attention` | 2/5 | 1.66 | measured (lrv 1.80) |
| `carry` | 1/4 | 1.68 | measured |
| `reversal` | 0/8 | 1.68 | **PROVISIONAL** |
| `trend-tsmom` | 0/2 | 2.23 | **PROVISIONAL** |
| `microstructure-flow` | 0/1 | 1.30 | **PROVISIONAL** |
| `seasonality` | 0/1 | 1.30 | **PROVISIONAL** |

**From 2026-11-29 every new trial MUST persist its per-bar dev return
series.** A trial whose series is missing fails pre-flight
(`gate_config.assert_per_bar_series_persisted`).

**BK-0001 N allowance, now PERMANENT and PER FAMILY.** No Mac trials.log
exists at `imports/` (checked 2026-11-29) and the merge is human-only, so
the allowance replaces it rather than bridging to it:
`allowance = ceil(max(2*N_family, N_family + 1.5*estimated_missing))`.
`estimated_missing` counts the ten Phase 3c dev_cpcv verdicts of
2026-04-26 the docs name explicitly — trend-tsmom 5, reversal 2, other 2,
cs-momentum-rotation 1 — excluding BearShort's superseded pre-fix row and
all smoke rows, neither of which the gate counts. It is a FLOOR: a trial
run but never written up is invisible to it. Reproduce with
`python scripts/bk0001_missing_trials_estimate.py`. BK-0001 stays open as
"partially resolved by allowance"; BK-0022 closes with this change.
