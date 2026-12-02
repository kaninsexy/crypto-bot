# Strategies — Per-Strategy Status and Diagnostic Reference

Last updated: 2026-09-02

Authoritative state per strategy. For strategies, two pieces of evidence
matter: (a) the Phase 3c dev_cpcv verdict (the validation gate); (b) the
3-year backtest diagnosis (preserved for any future redesign).

## Status legend (verdict-tree states)

- **keep** — cleared deploy gate (DSR-validated). None currently.
- **retire** — failed deploy gate. 9 strategies as of 2026-04-26.
- **under_tested** — insufficient data to render a verdict (CPCVError or
  below MinTRL). 1 strategy (MeanReversion).
- **incomplete** — backtest never finished. 0 currently.

## Phase 3c verdicts (2026-04-26)

Source: `backtest/trials.log` rows from 2026-04-25 19:48 onward;
`docs/strategy_evidence_audit_2026-04-26.md`. All strategies tested at
N=20 against `sr_zero_expected = +1.9007`.

---

### VWAP — ETH/USDT

- **Phase 3c verdict (2026-04-26):** RETIRE. observed_sharpe +1.1389,
  dist mean +1.9539, n_trades 319. Beat baseline (+0.68 ETH B&H) but
  failed the multiple-testing null at N=20.
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  +17.43% return, +2.30 OOS Sharpe, 123 trades, ~48% win rate. Only
  strategy with strong OOS Sharpe on the 3-year run; OOS improved over
  IS (+1.00 → +2.30), the opposite of overfitting. Consistent with
  genuine mean-reversion edge around the daily VWAP on ETH.
- **Mechanism evidence (audit):** VWAP-as-execution-benchmark literature
  is rock-solid; **VWAP-deviation-as-return-predictor has no top-tier
  peer-reviewed support**. 1H sits in a gap with no academic validation.
- **Next action:** No Phase 3c rescue per structural diagnosis. Branch A
  redesigns drop VWAP; Branch B keeps only BearShort (also dropped); Branch
  C drops the strategy. Effectively retired across all branches.

---

### BearShort — BTC/USDT

- **Phase 3c verdict (2026-04-26 post-fix):** RETIRE. observed_sharpe
  −2.9643, dist mean −3.4565 / std 1.2563, all quantiles negative
  (p05 −4.66 / p25 −4.16 / p50 −3.59 / p75 −3.34 / p95 −1.43),
  n_trades 198, dsr_validation 0.0, baseline_sharpe +1.6945.
  trade_count_pass=True, mintrl_pass=True, mt_mean_pass=False,
  baseline_pass=False. Trial committed to `backtest/trials.log` at
  ts 2026-04-26T14:56:07Z, trial_id `4f89d224107c4a61a958f051791c7a51`,
  git_commit `25bd843`.
- **Phase 3c original (2026-04-26 pre-fix, simulator bug):** RETIRE
  with sign-inverted observed_sharpe +1.3129 / dist mean +1.5833.
  Superseded by the post-fix re-run on commit `25bd843`. Sign flipped
  cleanly; magnitude amplified ~2.2× by balance-scaled compounding
  asymmetry (see `docs/research_log.md` 2026-04-26 entry).
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  +0.35% OOS return, +1.11 Sharpe, 69 trades. Shorts verified
  (`side="short"`). Hedge-style contributor, not a return driver.
- **Mechanism evidence (audit):** most defensible academic grounding of
  any in the cohort — 1H crypto TSM has rare peer-reviewed support
  (Wen/Bouri/Xu/Zhao 2022, Li/Sakkas/Urquhart 2022). The specific 4-filter
  signal stack (Supertrend + EMA cross + RSI threshold + MACD sign) has
  no peer-reviewed validation as a unit and has high multiple-testing
  risk.
- **Next action:** No Phase 3c rescue per structural diagnosis. Fate
  determined by Phase 4 branch decision: Branch A would redesign from
  scratch (vol-scaling per Daniel/Moskowitz, funding-rate cost model,
  rebound-state filter, bear-regime-conditional holdout); Branch B
  effectively foreclosed by the post-fix verdict; Branch C drops the
  strategy.

---

### GridTrading — SOL/USDT

- **Phase 3c verdict (2026-04-26):** RETIRE. observed_sharpe +1.5004,
  dist mean +2.3377, n_trades 1035. Failed the multiple-testing null at
  N=20.
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  +0.20% OOS return, +0.73 Sharpe, 359 trades, ~79% win rate. Grinding
  positive — high trade count and high win rate with small edge per
  trade — classic grid behaviour on a range-bound pair.
- **Mechanism evidence (audit):** Chen/Chen/Jang (2025) prove the
  expected return of traditional grid trading is essentially zero
  pre-fees under symmetric random walk. Mathematically zero EV without
  a regime-detection edge.
- **Next action:** Drop unless deployed with explicit short-vol
  regime-conditional edge. Branch A and B drop GridTrading; Branch C
  drops the strategy.

#### Phase 4.A outcome (2026-04-29) — regime-conditional RETIRED

- **Variation tested:** `phase4a-regime-conditional-v1`. RANGE-only
  regime gate added to GridTrading; Phase 3c grid params held
  constant (BB(20, 2σ) + ATR(14)×0.75; 10 levels; $200/trade;
  recalibrate_every=24); detector reads strategy pair df (SOL/USDT),
  not BTC. Hypothesis-of-record at
  `research/gridtrading-literature.md`, committed `bf4b9ca`.
- **Harness result:** `full_cpcv` clean — all 10 blocks valid (the
  gate did NOT hit the warmup-amortization wall the Supertrend and
  DualMomentum trials did). Per-block trades
  `[63, 64, 43, 63, 44, 57, 62, 55, 73, 44]`; per-block Sharpes
  averaging +2.40 (std 1.37). `count_trials_for_dsr("GridTrading")`
  advances from 1 to 2 (full_cpcv contributes to DSR).
- **Verdict tree:** RETIRE. trade_count_pass=True (601 trades),
  mintrl_pass=True. Quality gates fail decisively:
  mt_mean_pass=False (observed_sharpe +0.8805 vs sr_zero_expected
  +1.9007 at N=20, margin −1.02); baseline_pass=False (vs SOL B&H
  +1.8133, margin −0.93). DSR p-value 3.7e-15. Not borderline.
- **Headline run:** +0.61% return over 868-day dev window, max DD
  0.24%, win rate 75.5%, profit factor 1.46. The gate is highly
  restrictive — strategy is mostly dormant — so the conditional-
  regime edge gets too few candles to compound a meaningful
  headline return. Removing the trending-regime drag exposed that
  the conditional firing's upside is also bounded.
- **Why no variation #2:** No source-cited justification clears
  the no-p-hacking bar. Gate widening (VOLATILE/BULL/etc.) lacks a
  citation; parameter perturbation (BB/ATR/recalibrate constants)
  is bot-convention not academic; multi-pair basket grids have no
  literature; gate-confidence threshold tuning is dev-data
  parameter dredging. `count_distinct_variations("GridTrading")`
  is now 2/20 with the cap effectively closed.
- **Branch implication:** Branch C of `MASTER_PLAN.md` strengthens
  for this strategy.
- **Forensic:** `research/gridtrading-literature.md` § "Trial #1
  outcome (2026-04-29)".

---

### DCA — BTC/USDT

- **Phase 3c verdict (2026-04-26):** RETIRE. observed_sharpe +1.3527,
  dist mean +2.0295, n_trades 194. Failed the multiple-testing null at
  N=20. Underperformed buy-and-hold baseline +1.6945 (BTC).
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  −7.15% OOS return, −0.83 Sharpe, 52 trades, 92.3% win rate. A 92% win
  rate with negative return is a tell: wins are small and a handful of
  large losses drag the total negative. Martingale safety orders
  encounter drawdowns in OOS that exceed recovery capacity.
  Risk/reward imbalance, not a signal problem.
- **Mechanism evidence (audit):** No peer-reviewed validation of
  drawdown-triggered geometric-scaling DCA. Constantinides (1979) shows
  averaging-down is dominated by sequentially-optimal strategies under
  standard expected utility. Strategy is structurally a short-puts
  payoff that depends on regime classification.
- **Next action:** No Phase 3c rescue per structural diagnosis. Drop
  across all branches, or contain as long-bias accumulation only with
  no claim to alpha.

---

### MeanReversion — ETH/USDT

- **Phase 3c verdict (2026-04-26):** UNDER_TESTED. CPCVError: more than
  50% of blocks have insufficient trades — 4-filter AND stack
  (BB %B + StochRSI K cross + volume + EMA) self-suppressed below
  `_MIN_TRADES_PER_BLOCK` in 7 of 10 blocks. No row written to
  `trials.log` (atomicity guarantee). Semantically `under_tested`.
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  −4.19% OOS return, −2.27 Sharpe, 13 trades, 15.4% win rate. Barely
  fires (13 OOS trades in 3 years) and loses when it does. Current EMA
  filter appears too tight.
- **Mechanism evidence (audit):** Bollinger Bands have weak peer-reviewed
  support; Stochastic RSI from a 1994 practitioner book has zero
  top-tier academic validation. Caporale/Plastun/Oliinyk (2019) tested
  hourly counter-movement strategies on BTC/LTC/Ripple/Dash and found
  them not profitable after costs. Crypto evidence specifically points
  the other direction (BTC/ETH show momentum at daily, not reversal).
- **Next action:** Drop. Self-suppression result confirms over-filtering;
  underlying mechanism is structurally weak for the substrate. Branch A
  drops MeanReversion; same for B and C.

---

### Supertrend — ETH/USDT

- **Phase 3c verdict (2026-04-26):** RETIRE. observed_sharpe −1.6388,
  dist mean −1.6235, n_trades 302. Net-losing in dev.
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  −46.07% OOS return, −2.78 Sharpe, 95 trades, 29.5% win rate. OOS avg
  win ($95) smaller than OOS avg loss ($107) at 29.5% win rate —
  expected value per trade ≈ −$47. Wins from trailing stop running
  profits; losses from waiting for Supertrend to flip, which gives
  back too much.
- **Mechanism evidence (audit):** Supertrend has essentially zero
  peer-reviewed academic support (originates from Olivier Seban's 2009
  French self-help book). MTF Supertrend is the canonical
  TradingView lookahead-bias trap (most public Multi-TF Supertrend
  scripts silently future-leak via `lookahead=barmerge.lookahead_on`
  without `[1]` offset).
- **Next action:** Drop, or keep ONLY if the 4H HTF feed is rigorously
  verified to have no lookahead. Indicator has no academic foundation.
  Branch A drops Supertrend; same for B and C.

#### Phase 4.A outcome (2026-04-29) — daily-resurrection RETIRED

- **Variation tested:** `phase4a-daily-resurrection-v1`. Daily TF
  (resampled internally from the manifest's 1h frame) +
  Barroso & Santa-Clara (2015) vol-scaling +
  6-regime gate restricting longs to STRONG_BULL ∪ BULL.
  Hypothesis-of-record at `research/supertrend-literature.md`,
  committed `bf4b9ca`.
- **Harness result:** CPCV-10 raised `CPCVError`. Every block produced
  fewer than `_MIN_TRADES_PER_BLOCK = 5` trades because daily-TF
  density on a single asset over 880 days yields ~1.3 trades per
  88-day block (per-block trades
  `[1, 1, 0, 1, 1, 1, 1, 0, 1, 2]`). The validation harness cannot
  certify this variation as configured; trial appended as
  `trial_type="smoke"` (excluded from DSR multiple-testing per
  `count_trials_for_dsr`).
- **Headline run (full dev window, single backtest):** Sharpe +1.1182
  on 13 trades, +26.39% return, 11.59% max DD, win rate 46.1%,
  profit factor 2.78. Beats ETH/USDT B&H baseline +0.6836 by +0.43
  Sharpe — but verdict tree's `min_trade_count = 30` precondition
  fires (n=13), so the forensic verdict is `under_tested`.
- **Why no variation #2:** the literature note's pre-condition triggered
  — Supertrend's lack of peer-reviewed foundation makes a single
  failed structural-change variation enough to make the
  "indicator-without-edge-theory" prior dominant. Variation budget
  capped at 1 attempt post-Phase-3c; further parameter sweeps would
  burn iteration-cap slots in service of an indicator without a
  proper edge theory. `count_distinct_variations("Supertrend")` is
  now 2/20 with the cap effectively closed.
- **Branch implication:** Branch C of `MASTER_PLAN.md` strengthens for
  this strategy — Supertrend stays out of the deployed portfolio
  regardless of which Phase 4 branch is selected.

---

### TrendFollowing — BTC/USDT

- **Phase 3c verdict (2026-04-26):** RETIRE. observed_sharpe −1.7708,
  dist mean −1.7672, n_trades 374. Net-losing in dev.
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  −38.17% OOS return, −2.64 Sharpe, 119 trades, 28.6% win rate. Avg
  win/loss ratio actually fine (+1.31% vs −1.15%); 28.6% win rate too
  low for a trend strategy at this ratio (needs 40%+ to be profitable).
  EMA9/21 on 1h BTC generates too many false signals in choppy regimes.
- **Mechanism evidence (audit):** Time-series momentum has serious
  peer-reviewed support — Moskowitz/Ooi/Pedersen 2012, Hurst/Ooi/Pedersen
  2017 — but **all at monthly frequency** with 1–12 month signals.
  EMA crossover specifically: Brock/Lakonishok/LeBaron 1992 was killed
  out-of-sample by Sullivan/Timmermann/White 1999 and Bajgrowicz/Scaillet
  2012 under FDR correction with realistic costs. Hurst/Ooi/Pedersen 2017:
  diversified TSMOM Sharpe ~1.3 across 67 markets vs 0.3–0.5 individual
  — ~80% of Sharpe comes from cross-market diversification.
- **Next action:** Branch A redesigns at daily multi-asset (HOP-style,
  vol-targeted, ≥10 instruments). Branch B drops TrendFollowing.
  Branch C drops the strategy.

#### Phase 4.A outcome (2026-05-04) — daily TSMOM basket RETIRED

- **Variation tested:** `phase4a-hop-daily-multi-v1`. 11-symbol
  daily basket [BTC, ETH, SOL, BNB, XRP, ADA, AVAX, DOT, LINK,
  LTC, UNI]. 126-day TSMOM signal (Hurst/Ooi/Pedersen 2017).
  Vol-targeting per instrument (Barroso & Santa-Clara 2015).
  Basket read from manifest at runtime; MATIC/USDT excluded
  (renamed POL, insufficient history).
- **Harness result:** full_cpcv clean -- all 5 effective blocks
  valid (warmup-aware downshift: floor(931/156)=5). Per-block
  trades [20, 18, 19, 19, 12]; per-block Sharpes mean +0.392
  (std 1.989). Harness produced a valid block-Sharpe distribution.
- **Verdict tree:** RETIRE. baseline_pass=False (sr_observed +0.889
  vs BTC B&H +1.922, margin -1.033). mt_mean_pass=True but
  trivially so at N=1 (sr_zero_expected=0.0). DSR 1.0.
  trial_id 746544526ea54348b949b2b0f71b1584.
- **Headline run:** +53.61% return over 931-day dev window,
  +0.889 Sharpe, 18.38% max DD, 163 trades. Real return is
  strong; the strategy simply cannot clear the BTC buy-and-hold
  bar on a risk-adjusted basis.
- **Failure mode:** intra-class correlation. All 11 crypto assets
  are highly correlated to BTC; cross-asset TSMOM diversification
  benefit (the mechanism in Hurst+ 2017) does not materialise in
  a single-class basket. BTC B&H captures the same crypto beta
  more efficiently.
- **Why no variation #2:** academic-foundation-exhausted.
  No peer-reviewed citation addresses TSMOM on a same-class
  correlated basket outperforming the dominant asset's B&H
  on Sharpe without shorts or leverage.
  count_distinct_variations("TrendFollowing_multi") is 1/20,
  cap effectively closed.
- **Branch implication:** Branch C strengthens for this strategy.
- **Forensic:** `research/trendfollowing-literature.md`
  § "Trial #1 outcome (2026-05-04)".

---

### Breakout — AVAX/USDT

- **Phase 3c verdict (2026-04-26):** RETIRE. observed_sharpe −1.3337,
  dist mean −1.3870, n_trades 134. Net-losing.
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  −36.16% OOS return, −2.78 Sharpe, 47 trades, 25.5% win rate. 91.5% of
  OOS exits are stop_loss. IS avg win was +$248, OOS collapsed to +$138
  — barely exceeds avg loss. Breakouts on AVAX mostly resolve as
  fakeouts; IS looks like overfitting to a specific AVAX regime.
- **Mechanism evidence (audit):** Lukac/Brorsen/Irwin 1988 found channel
  breakouts profitable on 12 commodity futures 1978–1984; Park/Irwin
  2007 meta-survey shows explicit post-1990 weakening; Marshall/Cahan/Cahan
  2008 and Park/Irwin 2010 using Reality Check / Hansen SPA: post-1990
  futures channel breakouts have no consistent profitability after
  data-snooping correction. Crypto-specific: Zarattini/Pagani/Barbon 2025
  — ensemble Donchian on top-20 rotational basket with vol-sized
  positions — Sharpe >1.5, alpha 10.8% vs BTC. Single-pair 1H 20-period
  config matches none of these.
- **Next action:** Branch A redesigns as Zarattini-style daily ensemble
  (lookbacks 5/10/20/30/60/90/150/250/360) on top-20 rotational basket.
  Branch B drops Breakout. Branch C drops the strategy.

---

### VolatilityBreakout — BTC/USDT

- **Phase 3c verdict (2026-04-26):** RETIRE. observed_sharpe −3.6221,
  dist mean −3.9081, n_trades 1687. Catastrophic underperformance —
  worst in cohort. Strategy actively destroyed substantial value.
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  −21.87% OOS return, −2.98 Sharpe, 415 trades, ~40% win rate. Trades
  ~90×/month and exits every trade at next candle's open regardless of
  P&L. At ~40% win rate with near-symmetric win/loss size, expected
  value is negative by design.
- **Mechanism evidence (audit):** Williams' formulation is
  practitioner-only (1999 book). Peer-reviewed cousin (opening-range
  breakout) is daily or 5-30 min. No peer-reviewed work on Williams VB
  in crypto. Modern academic edge (Zarattini/Barbon/Aziz 2024) is in
  the selection layer, not single-name. 1H is unmotivated middle frame
  with no statistical validation; "today's open" anchor presupposes a
  session boundary that 24/7 crypto lacks.
- **Next action:** Drop or, in Branch A, redesign at daily on multi-coin
  with relative-volume selection (Zarattini-style). Branch B and C drop.

---

### DualMomentum — BTC/USDT (rotates BTC/ETH/BNB)

- **Phase 3c verdict (2026-04-26):** RETIRE. observed_sharpe −2.3906,
  dist mean −2.2850, n_trades 1095. Severely net-losing. **Supersedes
  the prior "incomplete 3-year run" open question** — the dev_cpcv
  verdict is conclusive regardless of 3-year-run completion status.
- **3-year backtest diagnosis (2026-04-19, historical reference):**
  Not available. The 3-year run was killed at the 150-min process cap
  mid-IS. A 3-month smoke showed 55 rotations firing correctly. Engine
  behaviour looked right on the smoke; the full-run result was missing.
- **Mechanism evidence (audit):** Antonacci's framework (2012; 2014
  book) and the foundational literature — Jegadeesh/Titman 1993,
  Asness/Moskowitz/Pedersen 2013, Geczy/Samonov 2017 — operate at
  monthly frequency with 12-month formation. Crypto-specific:
  Liu/Tsyvinski/Wu 2022 at weekly with 3-week formation. Current
  strategy contracts the framework by ~720× (12 months ≈ 8,640 hours
  → 21 hours). No peer-reviewed paper supports this contraction.
  3-asset breadth is below academic standard.
- **Next action:** Branch A redesigns at weekly with ≥5 majors per
  Liu/Tsyvinski/Wu 2022. Branch B drops DualMomentum. Branch C drops
  the strategy.

#### Phase 4.A outcome (2026-04-29) — weekly 5-basket RETIRED

- **Variation tested:** `phase4a-weekly-5basket-v1`. Five-major
  basket [BTC, ETH, BNB, SOL, XRP] with `lookback=504` (3 weeks ×
  7 days × 24 hours, candle-count approximation of weekly 3-week
  formation per Liu/Tsyvinski/Wu 2022) and `rebalance_every=168`
  (weekly cadence). Hypothesis-of-record at
  `research/dualmomentum-literature.md`, committed `bf4b9ca`.
- **Harness result:** CPCV-10 raised `CPCVError` — 4/10 blocks
  valid (≥5 trades), 6 below the floor due to warmup amortization
  (504-candle formation × 10 blocks = 24% of each 2078-candle
  block lost to warmup). Per-block trades:
  `[5, 3, 2, 9, 4, 5, 2, 4, 5, 3]`. Trial appended as
  `trial_type="smoke"` (excluded from DSR multiple-testing); same
  precedent as Supertrend trial #1 (`d29e604`).
- **Headline run (full dev window, single backtest):** Sharpe
  −1.1973 on 44 trades, −16.09% return, 20.17% max DD, 29.6% win
  rate. Active-symbol distribution rotated cleanly across all 5
  majors (BTC 11.4%, ETH 13.6%, BNB 22.7%, SOL 31.8%, XRP 20.5%) —
  the strategy is firing as designed; the economic verdict is
  negative on its own merits.
- **Why no variation #2:** academic-foundation-exhausted
  precondition. Liu/Tsyvinski/Wu 2022 is the strongest peer-
  reviewed crypto-momentum source; current parameters are at the
  academic standard. Further variation lacks a citation —
  parameter sweeps without per-variation justification are exactly
  what CLAUDE.md's no-p-hacking rule forecloses.
  `count_distinct_variations("DualMomentum")` is now 2/20 with the
  cap effectively closed.
- **Branch implication:** Branch C of `MASTER_PLAN.md` strengthens
  for this strategy.
- **Forensic:** `research/dualmomentum-literature.md` § "Trial #1
  outcome (2026-04-29)".

---

## Phase 4.B verdicts (2026-05-02)

Source: `backtest/trials.log` trial_id
`f2c343c3fb2c4c029b66063d38a96605`. Test against
`sr_zero_expected = 0.0000` (single-trial budget); BTC B&H
baseline +1.6337.

---

### FundingRateHarvest — BTC/USDT (delta-neutral spot+perp)

- **RETIRED 2026-06-11 (archived).** Extended-window re-test under
  gate spec v2 (trial 2567dbd3, dev 2021-08-31 -> 2025-05-01, 44.0
  months): dev sharpe +0.5007 (vs +2.90 on the old bull-heavy
  window), family-scaled DSR 0.044 vs >=0.95 gate, forensic neutral
  PSR ~0.76, MinTRL at realized SR ~20.5y. Carry edge is a
  2023-2024 regime artifact; the V2b vol-regime gate does not
  rescue it over the 2021-2022 carry-pool collapse. Files moved to
  `strategies/archive/funding_rate_harvest/` with KILL_REPORT.md
  (covers V1, V2b, and the re-test). Shared perp/funding harness
  modules remain in place for future two-leg strategies.

- **Phase 4.B verdict (2026-05-02):** FINAL_GATE RETIRE.
  Holdout sharpe +0.3527 vs sr_zero_expected +0.5198,
  dsr_holdout 0.005407 (vs dsr_validation 0.99999 on dev),
  n_trades 11 (10 funding_flip + 1 backtest_end),
  signal_event_count 663. Mechanism worked (656 funding
  settlements processed at 0.989 ratio, 10 funding_flip
  exits — strategy rotated through its edge as designed);
  economics did not clear the multiple-testing null on the
  holdout window. Dev_cpcv pass historical context:
  observed_sharpe +4.3395, cpcv mean +5.1669, dsr_validation
  0.99999548, all four verdict-tree bools True. Dev↔holdout
  sharpe gap (5.17 → 0.35) is the structural-failure-mode
  signal per the literature's pre-commit, now extended to
  cover the V1-passes-dev-fails-holdout case (see
  `research/funding-rate-literature.md` provenance section).
  trial_id 199abc0a (final_gate, clean, single row).
- **Substrate:** OKX USDT-M perp BTC-USDT-SWAP + USDT spot
  BTC/USDT. Funding cadence 8h. Dev window 2023-05-03 →
  2025-09-22 (~29 months). Path-5 hybrid funding ingestion
  (commit `67bc92d`) covers data_start with 1-month margin.
- **Mechanism evidence (literature):** Schmeling, Schrimpf &
  Todorov "Crypto Carry" (BIS WP 1087 / forthcoming
  Management Science). Sample April 2019 – July 2024, BTC +
  ETH on six venues. Full-sample mean funding ~8% APY with
  annualized Sharpe 6.45; 4.06 from 2024 onward; turning
  negative in 2025. The strategy collected 93.22% of its
  realised PnL from funding cash (per gate-2 audit on the
  smoke window), confirming the literature's funding-as-
  dominant-driver claim on this dev sample.
- **Per-block forensics:** block 1 (mid-2023) sharpe −2.17
  in a multi-month negative-funding regime — strategy
  repeatedly opened, hit funding-flip exit at N=4 consecutive
  negative settlements, exited and reopened. Bleeds fees in
  that regime; structural failure mode named in the
  literature. Block 3 (2024 bull run) sharpe +14.72 — funding
  paid richly and the strategy held continuously.
- **Diagnostic chain:** three superseded prior trials before
  the clean f2c343c3 row. (a) `8acd27ae...` stale-cache bug
  (10 blocks at funding_settlements=0); (b) `2b9bd83b...`
  script-level months-math bug (blocks 0-1 partial coverage);
  (c) `e7eba18a...` harness-level months-math bug (same
  symptom). Each fix-SHA is referenced in the row's
  superseded_by field; the substrate-coverage assertion + per-
  block ANOMALY D were added across the chain. See `git log
  --oneline 6c395ab..2817c3f` for the four fix commits.
- **V2 status:** RETIRE on V1 triggers the literature's
  structural-redesign gate (extended ternary per
  `research/funding-rate-literature.md` provenance section).
  V2 must be a structural redesign sourced from a specific
  paper — different leg construction, different instrument
  family, or different rebalancing rule — not a parameter
  perturbation of V1. The dev↔holdout gap on V1 is the
  failure-mode signal V2's redesign must address. Deferred
  to a future chat for hypothesis-of-record + source citation
  fill before queue.

---

## Gate-spec-v2 re-run outcomes (2026-06-11)

Source: `docs/bot_status.md` "Gate-spec-v2 re-run batch 2026-06-11b —
post-BNB-backfill results" (BNB cross-venue backfill unblocked the four
MinTRL-skipped candidates; dev only, same variation_ids, gate spec v2).

| Strategy | MinTRL pre-check | Dev verdict | Gate numbers | orig vs re-test sharpe |
|---|---|---|---|---|
| CrossSectionalMomentum | TESTABLE (1,581 >= 985) | **retire** (DSR floor) | alpha +0.89/yr p=0.0153 PASS; IR 0.525 PASS; DSR 0.787 < 0.95 FAIL (family sr_zero 0.61) | +1.6423 -> +0.9443 |
| AltcoinSeasonRotation | TESTABLE | **retire** (DSR floor) | alpha +0.88/yr p=0.0155 PASS; IR 0.512 PASS; DSR 0.690 FAIL | +1.6767 -> +0.8359 |
| NewsSentimentMomentum | TESTABLE | **under_tested** | MinTRL 1,876 > 1,571 bars; DSR(forensic) 0.051. VOLUME PROVENANCE CAVEAT: sentiment proxy consumes market volume; BNB segment is Binance volume | +1.4838 -> +0.7185 |
| AttentionMomentum | TESTABLE (1,460 >= 994) | **under_tested** | MinTRL 1,666 > 1,450 bars; DSR(forensic) 0.081 | +2.1057 -> +0.7691 |

CSMom + AltcoinSeason were the first trials to PASS the v2 directional
baseline gate (significant NW alpha AND IR >= 0.5 vs BTC B&H), retired
purely on the multiple-testing floor. Every re-test sharpe is roughly
half its bull-window original.

## Phase 4.E outcomes (2026-07-03)

Source: `docs/bot_status.md` "Phase 4.E — Microstructure / Order-Flow
batch". New family cluster `microstructure-orderflow` on Binance Vision
spot 1m (research substrate; execution venue OKX), single-pair BTCUSDT,
long-only, dev window 2021-01-01 -> 2025-05-01. Batch stopped on the
3-consecutive-failure escalation; closed 0/4.

| Strategy | TF | Verdict | net sr (1x / 2x) | gross (2sr1x−sr2x) | DSR (1x) | n_trades | Status |
|---|---|---|---|---|---|---|---|
| VolumeProfileAcceptance | 1h | **retire** | −0.87 / −1.74 | ~0.00 | 0.036 | 607 | run |
| LiquiditySweepReversal | 15m | **retire** | −4.73 / −7.73 | −1.73 | ~0 | 1576 | run |
| LVNTraversal | 15m | **retire** | −7.75 / −11.43 | −4.07 | ~0 | 1384 | run |
| VWAPInstitutionalBand | 15m | **retire** | −2.87 / −4.39 | −1.35 | ~0 | 338 | run |
| HVNMeanReversion | 1h | — | — | — | — | — | PRE-REGISTERED, NOT RUN (batch closed) |
| DeltaDivergence | 15m | — | — | — | — | — | PRE-REGISTERED, NOT RUN (batch closed) |
| BreakoutDeltaConfirmed | 1h | — | — | — | — | — | PRE-REGISTERED, NOT RUN (batch closed) |

Two of three run displacement strategies are wrong-signed BEFORE fees
(gross-of-fee extrapolation), and the distinct VWAP mean-reversion
signal is also wrong-signed gross — not merely cost-buried. Buy-and-
hold dev Sharpe is +0.49 over the same window.

## Phase 4.G outcomes (2026-12-02)

Source: `docs/crypto_research_megaloop_2026-11_report.md` and Phase 4.G in
`docs/MASTER_PLAN.md`. Substrate: Binance USDT-M perpetuals, DAILY bars,
923-symbol universe with delisted symbols included; dev
`2020-01-01 -> 2024-01-01`; holdout untouched. All four **retire**.

### TrendEnsembleDonchian (D1) - RETIRE, edge real but too small

`trend-tsmom`. 20 coins x 9 Donchian lookbacks, monthly top-20-by-volume
re-selection, long-only, 25% vol target, gross cap 2.0.

SR 1x **+0.4563**, 2x +0.4298, against a required **1.64**. DSR 0.2116
(N 3 -> 11, lrv 1.000). Economic gate failed `net_sharpe_1x_ok` and
`beats_benchmark`. 949 trades across 64 of 265 eligible symbols.

Diagnosis: **not a broken design, a small one.** The shape is healthy -
top-5 trades are 21% of total PnL, 36 active months, price PnL +1,499
against -459 funding and only 60 in fees. The ensemble did what it
claimed; the claim was just worth about a third of what the bar needs.

### BTCETHDonchian20 (D2) - RETIRE on sample size, NOT on mechanism

`trend-tsmom`. BTCUSDT + ETHUSDT, enter >= prior-20-day high, exit <=
prior-10-day low, 25% vol target.

SR 1x **+1.1039**, 2x +1.0813. Net **+21,843.56** on 10,000 - +218% over
four years. Profit factor 1.95. Max DD 30.9%. Price PnL +28,680.59,
funding -6,234.82, fees 602.21.

**Retires on 58 trades** against the 200-trade floor, with
`CPCVError: more than 50% of blocks have fewer than 5 trades (valid 1/10)`
so no DSR could be computed at all.

This is Phase 4.F's *untestable rather than killed* outcome. Section 5.2 of
`research/btceth-donchian20-literature.md` named "fewer than 200 trades"
as the most likely failure mode **before the run**, reasoning that two
coins and one lookback over four years produce tens of round trips, not
hundreds. That is exactly what happened. **Nothing in this row is evidence
about whether 20-day breakouts work**, and the Summary below must not be
read that way.

### BTCETHDonchian20_NegFunding (D3) - RETIRE, same sample-size wall

D2 plus one overlay: when a coin's 30-day mean funding (window ending the
prior day) is negative, its vol target rises 25% -> 37.5%.

SR 1x **+1.1188**, 2x +1.0959, net **+22,974.97** (+230%). Same 58 trades,
same CPCVError.

**The overlay helped, marginally and inconclusively:** +0.0149 Sharpe and
+1,131 net over D2. Section 7 required reporting the number of distinct
negative-funding episodes the overlay fires in, because the K33 evidence
base is six *clustered* episodes and an improvement one or two episodes
wide is anecdote. At this trade count the D3-vs-D2 difference cannot be
distinguished from noise, and the overlay was pre-registered as weakly
evidenced for precisely that reason.

D3 is the **best candidate on the full-window Reality Check basis**
(p = 0.0245, V = 0.0362, across all four). It still retires: a Reality
Check p-value is not a pass, and D3 fails both DSR and the economic gate.

### NewListingShort (D4) - RETIRE, mechanism REFUTED

`listing-short` - the one new category this batch opened, which therefore
now contains exactly one retired design.

Short the day-2 close of a new USDT-M perp listing, exit the day-20 close
or on a +50% stop checked against the daily high, 5% of equity per
position, at most 10 open, skipping entries where funding is below
-0.10%/8h or annualises above 300%.

SR 1x **+0.1188**, 2x +0.0996, against a required **1.08** - the lowest
bar in the batch, because a new family carries no multiple-testing
history. DSR 0.3886 (N 1 -> 2). Economic gate failed `profit_factor_ok`,
`net_sharpe_1x_ok`, `beats_benchmark`. 203 trades across 203 symbols.

**The bottom line was positive and the hypothesis is still refuted.**
Price PnL **-498.49**, funding PnL **+817.01**, fees 173.69. The claimed
mechanism is price decay after listing; price lost money. What earned was
the funding a short receives, which is a different trade. At 2x costs net
is **-11.92**.

Three further section-7 disqualifications:

- **Concentration.** Top 5 trades +1,639.69 against a total trade PnL of
  +62.03 - a 26.4x ratio, where section 7 set "roughly half" as the limit
  past which the edge is a lottery on rug-pulls rather than a decay
  harvest.
- **The stop could not always be honoured.** 2 liquidations despite
  `leverage=1.0` (a +98% move), i.e. two listings gapped from under +50%
  to past +98% in a single bar. A real property of shorting new listings.
- **Event supply was adequate**, so this is NOT a sample-size outcome: 254
  qualifying dev listings after the left-censoring guard, across 44
  distinct listing months, 203 of them actually entered.

Near-miss worth recording: the kline cache holds quarterly **delivery**
futures (`BTCUSDT_210326` and kin) whose first kline looks exactly like a
new listing and whose price converges to spot by expiry. A universe built
by globbing the cache directory would have given D4 a structurally
profitable short and called it listing decay (BK-0027).

## Crypto follow-up outcomes (2026-12-03)

Report: `docs/crypto_followup_2026-12_report.md`.

### BreadthDonchian20 (D5) - RETIRE, measured on 284 trades

`trend-tsmom`. D2's rule verbatim per coin - enter long when the close is
>= the highest close of the prior 20 days, exit when it is <= the lowest
close of the prior 10, long/flat, each position sized to 25% annualised
vol from sigma_90, gross cap 2.0 - applied to the monthly top 10 USDT-M
perps by 90-day median quote volume with listing age >= 90 days (a filter
that fits inside a CPCV block, BK-0028). Universe from the coverage
manifest, so delivery futures and BUSD perps are excluded (BK-0027).
Pre-registered at `a2a62c4` (`research/breadth-donchian20-literature.md`)
before any code; the only change from D2 is breadth.

SR 1x **+0.9142**, 2x +0.8849, against a required **1.90**. DSR 0.5271
(N 6 -> 14, lrv 1.014). Economic gate failed `drawdown_ok` (78.3%) and
`beats_benchmark` (BTC buy-and-hold SR 1.002, Calmar 0.727 vs D5's 0.914
and 0.644). Single-candidate Reality Check p 0.486. **284 trades** across
42 symbols - the floor that made D2 untestable is cleared, so this retire
is a measurement.

Decomposition at 1x: price PnL **+82,587.53**, funding **−37,755.00**,
fees 3,692.99, net +41,139.55. A long-only trend book on perps pays the
crowd's funding hardest when it trends hardest; fees are negligible by
comparison (2x costs: SR +0.885).

Section-7 diagnostics: BTC+ETH 59.8% of trade PnL (ETH alone +22.2k);
churn exits 7.4% of exits, so the trade count is not bookkeeping; gross cap
bound 16.5% of days; top-5 trades 45.4% of trade PnL. CPCV path Sharpe mean
−0.03 (p50 −0.62, p95 +2.34): block-local, there is nothing to find.

**What it settles.** With D1 (949 trades, SR +0.46) and now D5 (284 trades,
SR +0.91), the Donchian-breakout family on Binance UM daily has been
measured at two breadths and fails both times on DSR, drawdown and the BTC
benchmark. D2's +1.10 was a small-sample number that breadth did not
reproduce. No holdout read.

## Summary

~44 designs tested end-to-end since Phase 3c (`docs/research_revival_2026-09.md`
§0); zero strategies have cleared the holdout gate. `backtest/trial_queue.json`
tally (reconciled against `trial_queue_state.json` 2026-09-02): 25 retired,
2 under_tested (DailyCrossSectionalReversal sq-026, CryptoDualMomentum
sq-032), 2 dropped (VRPHarvesting sq-015, PapersSsrnCom/weekend-effect
sq-007), 2 done-status (MeanReversion_BTC_Residual sq-000 — retire verdict;
AttentionMomentum sq-018 — dev-keep, did not clear holdout, see
Gate-spec-v2 table above), and **7 parked** pending the Phase 4.F decision
(`docs/research_revival_2026-09.md` §E): OnChainMetricModels (sq-001),
TheSystematicChangeInCryptocur / us-hours-close-momentum (sq-006),
InterExchangeVolumeFlowAnalysi / exchange-netflow-reversal (sq-008),
XGBoostPCA (sq-017), MarketStateConditionedMomentum (sq-031),
ExchangeNetflowReversal (sq-034), ExchangeListingDrift (sq-037).
FundingRateHarvest_BTC (Phase 4.B, retired and archived 2026-06-11) and
the Phase 4.E microstructure cluster above (4 run, all retire; 3 never
run) are both included in the ~44. The Phase 4 branch decision in
`docs/open_questions.md` is superseded by the 2026-09-02 Phase 4.F
proposal — see `docs/research_revival_2026-09.md` and
`docs/revival_handoff_2026-09-02.md`.

## Historical reference: 2026-04-19 3-year backtest

Preserved as historical context. Superseded as a deploy signal by the
Phase 3c verdicts above.

Status legend (historical):

- **Working** — positive OOS Sharpe on the 3-year backtest, kept pending
  formal DSR validation.
- **Borderline** — mixed OOS signal, marked for rescue or retire decision.
- **Failing** — net-negative OOS with a plausible rescue path.
- **Broken** — net-negative OOS with a diagnosed design or parameter
  failure.
- **Incomplete** — backtest did not finish; status unknown.

| Strategy | Symbol | Status | OOS Ret% | OOS Sharpe | Trades | Notes |
|---|---|---|---|---|---|---|
| VWAP | ETH/USDT | Working | +17.43% | +2.30 | 123 | Only strong OOS Sharpe in 3-year |
| BearShort | BTC/USDT | Working | +0.35% | +1.11 | 69 | Shorts verified (side="short"); hedge contributor |
| GridTrading | SOL/USDT | Working | +0.20% | +0.73 | 359 | Grinding positive; ~79% win rate |
| DCA | BTC/USDT | Borderline | −7.15% | −0.83 | 52 | 92% win rate but losing — risk/reward imbalance |
| MeanReversion | ETH/USDT | Failing | −4.19% | −2.27 | 13 | Barely fires; EMA filter too tight |
| Supertrend | ETH/USDT | Broken | −46.07% | −2.78 | 95 | 29.5% win rate, avg loss > avg win |
| TrendFollowing | BTC/USDT | Broken | −38.17% | −2.64 | 119 | 28.6% win rate too low for EMA9/21 |
| Breakout | AVAX/USDT | Broken | −36.16% | −2.78 | 47 | 91.5% stop_loss exits — fakeouts dominate |
| VolatilityBreakout | BTC/USDT | Broken | −21.87% | −2.98 | 415 | 1-candle exit design flaw, net-negative EV |
| DualMomentum | BTC/USDT (rotates) | Incomplete | — | — | — | 3-year run timed out at 150 min; 3-month smoke OK |

Detailed per-strategy failure write-up for the four broken strategies:
`docs/strategy_failure_analysis_2026-04-19.md`.

### IntradaySeasonalityEffects

**Phase 4.C sq-003 — RETIRE**

Variation: intraday-hourly-long-21-23utc
Trial: d6d0e252a9494982bed3fad470dc5dba

Pure time-of-day filter: long BTC/USDT at 21:00 UTC, exit at 23:00 UTC.
No indicators. Result: sr=-1.17, baseline=1.69, DSR=5.2e-72.
7/10 CPCV blocks negative. Consistent with Baur et al. (2019) negative
prior. No edge in this window.

---

### MeanReversion_BTC_Residual

#### Phase 4.A outcomes

- **phase4a-btc-residual-mr-v1 (2026-05-05):** verdict=dry-run. sr=nan, baseline_sr=nan, dsr=nan, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### OnChainMetricModels

#### Phase 4 outcomes

- **onchain-macro-cycle-filter (2026-05-05):** verdict=dry-run. sr=nan, baseline_sr=nan, dsr=nan, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### SocialSentimentMomentum

#### Phase 4 outcomes

- **sentiment-momentum-filter (2026-05-05):** verdict=dry-run. sr=nan, baseline_sr=nan, dsr=nan, n_trades=0, mt_mean_pass=?, baseline_pass=?.
- **sentiment-momentum-filter (2026-05-06):** verdict=retire. sr=None, baseline_sr=nan, dsr=None, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### IdiosyncraticResidualTSMOM

#### Phase 4 outcomes

- **idio-residual-tsmom-v1 (2026-05-06):** verdict=retire. sr=0.3859, baseline_sr=0.8867, dsr=1.0000, n_trades=228, mt_mean_pass=True, baseline_pass=False.

---

### IlliquidityPremium

#### Phase 4 outcomes

- **cs-illiquidity-premium-v1 (2026-05-06):** verdict=retire. sr=None, baseline_sr=nan, dsr=None, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### ContrarianSearchVolume

#### Phase 4 outcomes

- **contrarian-search-volume-spike (2026-05-06):** verdict=retire. sr=None, baseline_sr=nan, dsr=None, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### VolumeWeightedTSMOM

#### Phase 4 outcomes

- **volume-weighted-tsmom-v1 (2026-05-07):** verdict=retire. sr=None, baseline_sr=nan, dsr=None, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### CrossSectionalReversal

#### Phase 4 outcomes

- **cs-short-term-reversal-loser-portfolio (2026-05-07):** verdict=retire. sr=-0.1077, baseline_sr=1.9391, dsr=0.0006, n_trades=1432, mt_mean_pass=False, baseline_pass=False.

---

### CrossSectionalMomentum

#### Phase 4 outcomes

- **cs-momentum-long-winners (2026-05-07):** verdict=retire. sr=1.6423, baseline_sr=1.9391, dsr=1.0000, n_trades=73, mt_mean_pass=True, baseline_pass=False.

---

### CrossSectionalSkewness

#### Phase 4 outcomes

- **cs-expected-idio-skewness (2026-05-07):** verdict=retire. sr=None, baseline_sr=nan, dsr=None, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### IntradayMomentumReversal

#### Phase 4 outcomes

- **intraday-conditional-momentum-reversal (2026-05-07):** verdict=retire. sr=-3.0496, baseline_sr=1.9373, dsr=0.0000, n_trades=315, mt_mean_pass=False, baseline_pass=False.

---

### VolatilityScaledTSMOM

#### Phase 4 outcomes

- **volatility-scaled-tsmom (2026-05-07):** verdict=retire. sr=None, baseline_sr=nan, dsr=None, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### IntradayJumpReversal

#### Phase 4 outcomes

- **intraday-jump-reversal-zscore (2026-05-07):** verdict=retire. sr=-1.0974, baseline_sr=1.9373, dsr=0.0000, n_trades=241, mt_mean_pass=False, baseline_pass=False.

---

### AttentionMomentum

#### Phase 4 outcomes

- **search-volume-momentum (sq-018, 2026-05-07):** dev verdict=KEEP.
  sr_observed=2.1057 vs BTC B&H baseline=1.9391 (+0.167 margin),
  DSR=1.0, n_trades=57. All four verdict booleans True
  (trade_count_pass, mintrl_pass, mt_mean_pass, baseline_pass).
  trial_id=8c1278b5d259411b969260a61d5cea28. Block distribution
  bimodal (blocks 2+3 Sharpes 9.86/21.10; p50=0.24): expected for
  the strategy class -- backtest runs without a regime gate
  (conservative); deployment adds the regime filter. First KEEP
  verdict in Phase 4.

#### Holdout evaluation

- **search-volume-momentum holdout (2026-05-08):** verdict=retire_holdout.
  sr=-1.1771, baseline_sr=-1.0105 (BTC B&H over the 209-bar holdout
  window 2025-09-22 -> 2026-04-19, an objectively bear regime),
  n_trades=14 (< min 30). Two independent verdict-tree failures
  pre-DSR: sr below baseline (margin -0.167) AND trade count below
  floor. CPCVError on the formal block run (holdout window 226 bars
  / effective n_blocks=5 = 45 bars per block, below the 60-bar floor
  in `_MIN_BLOCK_CANDLES`); verdict accepted from the completed
  headline run per the two-condition shortcut rule. Dev KEEP did not
  generalise: bull-regime distribution dominance reverses cleanly in
  a bear window without the regime-gate overlay the dev write-up
  flagged. Two `load_holdout` accesses consumed (first aborted by
  Trends 429, second by CPCVError); access flag will not be reset
  again for this entry.
  trial_id=8c1278b5d259411b969260a61d5cea28.

---

### ShortTermCrossSectionalMomentum

#### Phase 4 outcomes

- **cs-short-term-mom-7d (2026-05-08):** verdict=retire. sr=0.9605, baseline_sr=1.9391, dsr=1.0000, n_trades=189, mt_mean_pass=True, baseline_pass=False.

---

### OvernightSessionReversal

#### Phase 4 outcomes

- **us-session-overnight-reversal (2026-05-08):** verdict=retire. sr=-1.8769, baseline_sr=1.9373, dsr=0.0000, n_trades=413, mt_mean_pass=False, baseline_pass=False.

---

### DayOfWeekSeasonality

#### Phase 4 outcomes

- **cross-sectional-weekday-effect (2026-05-08):** verdict=retire. sr=0.7567, baseline_sr=1.9391, dsr=1.0000, n_trades=550, mt_mean_pass=True, baseline_pass=False.

---

### DailyCrossSectionalReversal

#### Phase 4 outcomes

- **cs-daily-reversal (2026-05-08):** verdict=under_tested. sr=-0.0166, baseline_sr=0.8010, dsr=0.3074, n_trades=1393, mt_mean_pass=None, baseline_pass=None.

---

### HurstExponentRegimeSwitch

#### Phase 4 outcomes

- **hurst-regime-trend-mr-switch (2026-05-08):** verdict=retire. sr=-0.6100, baseline_sr=1.9676, dsr=0.0000, n_trades=88, mt_mean_pass=False, baseline_pass=False.

---

### CrossSectionalResidualReversal

#### Phase 4 outcomes

- **cs-residual-reversal-daily (2026-05-08):** verdict=retire. sr=-0.3544, baseline_sr=0.8010, dsr=0.0000, n_trades=935, mt_mean_pass=False, baseline_pass=False.

---

### CryptoSectorRotation

#### Phase 4 outcomes

- **crypto-sector-rotation-long-only (2026-05-08):** verdict=retire. sr=0.7741, baseline_sr=1.9391, dsr=1.0000, n_trades=123, mt_mean_pass=True, baseline_pass=False.

---

### AltcoinSeasonRotation

#### Phase 4 outcomes

- **altcoin-season-benchmark-rotation (2026-05-08):** verdict=retire. sr=1.6767, baseline_sr=1.9391, dsr=1.0000, n_trades=77, mt_mean_pass=True, baseline_pass=False.

---

### CryptoDualMomentum

#### Phase 4 outcomes

- **tsmom-filter-cs-rotation (2026-05-08):** verdict=under_tested. sr=1.9006, baseline_sr=1.9391, dsr=1.0000, n_trades=15, mt_mean_pass=None, baseline_pass=None.

---

### LiquidityConditionedReversal

#### Phase 4 outcomes

- **liquidity-conditioned-reversal-daily (2026-05-08):** verdict=retire. sr=0.1288, baseline_sr=1.9391, dsr=1.0000, n_trades=325, mt_mean_pass=True, baseline_pass=False.

---

### NewsSentimentMomentum

#### Phase 4 outcomes

- **news-sentiment-momentum (2026-05-08):** verdict=retire. sr=1.4838, baseline_sr=1.9391, dsr=1.0000, n_trades=1189, mt_mean_pass=True, baseline_pass=False.

---

### PutCallRatioContrarian

#### Phase 4 outcomes

- **pcr-contrarian-zscore-reversal (2026-05-08):** verdict=retire. sr=None, baseline_sr=nan, dsr=None, n_trades=0, mt_mean_pass=?, baseline_pass=?.

---

### CrossSectionalFundingRateCarry

#### Phase 4 outcomes

- **cs-funding-rate-carry-v1 (2026-05-08):** verdict=retire. sr=1.0964, baseline_sr=1.9391, dsr=1.0000, n_trades=846, mt_mean_pass=True, baseline_pass=False.

---

### DEXFlowSpillover

#### Phase 4 outcomes

- **dex-cex-flow-imbalance-spillover (2026-05-08):** verdict=retire. sr=-0.7421, baseline_sr=1.9373, dsr=0.0000, n_trades=355, mt_mean_pass=False, baseline_pass=False.

---
