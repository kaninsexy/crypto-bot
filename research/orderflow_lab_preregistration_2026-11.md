# Order-flow lab — pre-registration

**Locked 2026-11-28. Committed before any return was computed.**
Owner decision: Kanin, 2026-11-28.

Rules of record: `docs/orderflow_setups_spec.md` (the setups, the tools,
the exact thresholds). This file holds the windows, the costs, the pass
criteria, the attempt ledger and the pre-flight power computation.

Nothing in this lab is claimed to rest on an academic citation. These are
the owner's setups. What the no-p-hacking rule asks of such a design is
the written-hypothesis path: every rule written down before its trial
runs, and every attempt counted. That is what this file and the spec are
for.

---

## 1. Substrate and windows

| item | value |
|---|---|
| research venue | Binance USDⓈ-M perpetual futures |
| execution venue | OKX (cross-venue provenance disclosure applies) |
| symbols | BTCUSDT, ETHUSDT |
| raw data | monthly `aggTrades`, every file verified against its published SHA-256 `.CHECKSUM` |
| signal timeframe | 15 minutes, built from 1-minute bars and a 5-minute footprint |
| **dev** | 2020-01-01 → 2024-01-01 (exclusive) |
| **holdout** | 2024-01-01 → 2026-11-01 (exclusive) |
| holdout access | once per dev survivor, through `backtest/holdout.py::load_holdout` |

Manifest rows: 24, one per (setup, symbol), added additively by
`scripts/add_orderflow_manifest_entries.py`.

### 1.1 Holdout virginity — the honest statement

No prior trial in this repository has read the Binance USDⓈ-M
**aggTrades** substrate; this tick substrate is new. But the holdout
window 2024-01-01 → 2026-11-01 is **not** virgin in the stronger sense,
and the pre-registration says so up front rather than implying otherwise:

- Other substrates' trials have read 2024–2026 data extensively, and the
  repo's standing disclosure is that the agents **know** what happened in
  that period — the 2025-10-10 cascade among other things. That knowledge
  is not removable.
- What the single-access mechanism protects here is narrower and still
  worth having: these 24 designs were frozen against 2020–2023 only, and
  each reads its holdout exactly once, so no parameter in them was chosen
  with 2024+ performance in view.

Claiming more than that would be the drift this file exists to prevent.

---

## 2. Costs

Verified 2026-11-28 from the live Binance USDⓈ-M fee table, read in a
logged-out browser so the schedule served is the public one rather than
an account's own VIP tier: <https://www.binance.com/en/fee/futureFee>.
Secondary confirmation in the fee FAQ (updated 2026-05-01):
<https://www.binance.com/en/support/faq/360033544231>.

| component | base case | 2× stress |
|---|---|---|
| taker fee, each side | **0.0500 %** | 0.1000 % |
| maker fee (recorded; unused — no setup uses a limit entry) | 0.0200 % | — |
| slippage, each side | **1.5 ticks** | 3.0 ticks |
| funding | per settlement actually crossed | doubled |

- The **BNB 10 % discount** (0.0180 % / 0.0450 %) and the standing
  "0 maker fee" U-Margined **promotion** are recorded and deliberately
  **not used**. An edge that depends on a promotion with an undated end
  is not an edge in the setup.
- **Slippage is 1 tick + half the typical spread.** Both contracts
  typically show a one-tick spread, so half a spread is 0.5 ticks and the
  floor is 1.5 ticks per side. `cost_model` raises any smaller value to
  this floor.
- **Funding** is read from the archive's own `fundingRate` series per
  settlement stamp. `funding_interval_hours` is never assumed to be 8 —
  some UM symbols ran 2-hour and 4-hour intervals in this window
  (BK-0004) — and the published stamps are used rather than generated.
  A long pays when the rate is positive.
- **Limit fills are pessimistic**: a target fills only if price trades
  **through** it, implemented by placing the emitted target one tick
  beyond the level.

**Honest note on magnitudes.** At BTC $50 000 the 1.5-tick allowance is
$0.15 on notional — 3 × 10⁻⁶, against a taker fee of 5 × 10⁻⁴. Slippage
is about 0.6 % of the per-side cost; **the fee is the binding term.**
This is also why the engine's legacy 0.05 %-of-notional slippage default
was not used: on a one-tick-spread perp it is roughly 170× the real cost
and would have killed every setup for a reason unrelated to the setups.

---

## 3. Pass criteria

Applied to **dev** first, then — for dev survivors only — to the holdout.

A **setup variant** passes only if **both symbols** pass:

1. **Positive net profit after all costs** (fees + slippage + funding) on
   **both** BTCUSDT and ETHUSDT.
2. **Profit factor ≥ 1.2.**
3. **At least 200 trades.**
4. **Max drawdown of the paper pot ≤ 30 %.**
5. **Deflated Sharpe ≥ 0.95** over the full attempt count — see §4, which
   establishes in advance that this criterion is **not reachable** in this
   family and therefore carries no information either way.
6. **Stationary-bootstrap Reality-Check p-value** across all attempts.
7. **Results stable at 2× costs** — every criterion re-checked with fees,
   slippage and funding doubled. Failing at 2× is a retire.

Every attempt appends one `full_cpcv` row to `backtest/trials.log` in the
existing schema.

### 3.1 Verdict-tree baseline: `neutral: true`, declared in advance

The 24 rows are assigned `neutral: true` in
`backtest/strategy_families.json`, so the verdict tree's baseline gate is
**PSR(SR > 0) ≥ 0.95 against zero** rather than NW-OLS alpha plus
information ratio against the same instrument's buy-and-hold.

This is declared here, before any result exists, because it changes the
gate. The reason is structural, not convenient: these setups are flat
most of the time and trade **both directions** with a time stop measured
in hours. Their market beta is near zero by construction, so requiring
them to beat BTC's buy-and-hold alpha would be a category error — it
would ask a market-neutral intraday design to out-trend the asset it is
scalping. Phase 4.E's seven were long-only and were correctly judged
directionally; these are not.

The directional alpha/IR numbers will still be **reported** as a
secondary diagnostic, so the choice is not hiding anything.

### 3.2 Family assignment: `microstructure-orderflow`, deliberately

The 24 rows join the **existing** `microstructure-orderflow` family
rather than opening a new one. Family assignment is ex-ante by anomaly
mechanism, and by mechanism these ARE that family: sweep reversal, LVN
traversal, HVN reversion, VWAP band, breakout-with-acceptance. They are
the same ideas as the Phase 4.E batch, retested on a better substrate.

Opening a fresh family would have reset the multiple-testing null and
been the more flattering choice. Joining the existing one is the
conservative reading and it is what §4 then has to contend with.

### 3.3 CPCV configuration

| parameter | value |
|---|---|
| blocks | 10 |
| held out | 2 |
| **purge** | **48 bars (12 h)** |
| **embargo** | **48 bars (12 h)** |

48 bars is the longest time stop in the spec, so no block can be scored
on a trade that straddles its own boundary. Phase 4.E ran purge = embargo
= 0; on an intraday substrate with multi-hour holds that is a leak, not a
simplification.

### 3.4 Reality Check

White (2000) Reality Check over the Politis–Romano (1994) stationary
bootstrap (`backtest/reality_check.py`). Pre-registered parameters:

| parameter | value |
|---|---|
| candidates | all 24 attempts (every tested configuration) |
| statistic | per-bar strategy return, benchmark 0 |
| mean block length | **48 bars**, the longest time stop — the dependence scale of the series |
| replicates | 2000 |
| seed | 20261128, fixed |

All candidates are resampled on the **same index draw** per replicate, so
the cross-setup dependence is preserved. Twenty-four attempts across two
correlated symbols are nowhere near independent, and Phase 4.F's run 3
is the standing lesson on what treating dependent observations as
independent does to a t-statistic (7.78 → 1.71 once clustered).

---

## 4. Pre-flight power gate — **the DSR criterion cannot be met**

> **CORRECTION, 2026-11-29.** The 6.00 figure below is WRONG. It was
> projected by holding `V[{SR_n}]` fixed at 6.41 while letting N grow to
> 28, but `V` is re-estimated from every family row on each call, so the
> 24 tightly-clustered lab Sharpes pulled it DOWN as the batch ran. The
> bar each trial actually faced ran **3.84 → 3.30**, and the next design
> in this family faces **3.28**. Every observed Sharpe still missed by
> 5.1–6.8 and gross PnL was negative in all 24 cases, so no verdict
> changes — but the number was overstated. Full reconstruction and the
> remedy options: `docs/investigations/2026-11-29-dsr-variance-scaling.md`.


`.claude/rules/backtest.md` item 5 requires the minimum detectable effect
to be computed and recorded **before** a trial runs, and the run REFUSED
if the test cannot pass at the effect size it was designed to detect. For
a Sharpe gate the analogous quantity is the minimum dev Sharpe that can
reach DSR ≥ 0.95.

Computed 2026-11-28 by `scripts/orderflow_power_preflight.py` from the
live harness, output in `research/orderflow_lab_power_preflight.json`:

| quantity | value |
|---|---|
| family | `microstructure-orderflow` |
| existing family trials | 4 |
| their Sharpes | **−0.87, −4.73, −7.75, −2.87** |
| realized `V[{SR_n}]` | **6.41** (sd 2.53) |
| N at end of lab | 28 |
| `sr_zero_expected` (BLP eq. 7) | **5.18 annualised Sharpe** |
| dev bars (15 m, 4 y) | 140 256 |
| **required dev annualised Sharpe for DSR ≥ 0.95** | **6.00** |
| …if `V[SR]` were the conservative 1.0 fallback | 2.87 |
| …at the first attempt alone (N = 5) | 3.84 |

**A dev annualised Sharpe of 6.0 is not attainable by any plausible
intraday strategy at 15 minutes with these costs.** The DSR criterion is
therefore unreachable *before the first trial runs*, and this is recorded
now so that 24 "retire" verdicts cannot later be read as 24 findings.

**Where the bar comes from.** Not from N. BLP eq. 7 scales the expected
maximum under the null by `sqrt(V[{SR_n}])`, and this family's variance
comes entirely from four prior trials that failed **badly and widely**. A
family in which everything failed at −7.7 therefore imposes a harder bar
on every later trial than a family in which everything failed at −0.3.
That is a property of the earlier batch, not of the multiple-testing
problem this lab faces. It is the same "underpowered null" failure that
item 5 exists to catch, arriving through the variance term instead of
through the trial count. Recorded as **BK-0022** (severity critical,
owner call).

**What this lab does about it: nothing to the gate.** Changing `dsr.py`
or `families.py` so that this batch can pass would be the single worst
move available — adjusting the gate to fit the result. The DSR number is
computed and recorded exactly as the harness produces it, with the 6.00
bar stated beside it on every row.

**Which criteria therefore carry the information.** Criteria 1–4 and 7 —
net profit after all costs on both symbols, profit factor, trade count,
drawdown, and survival at 2× costs — plus criterion 6, the Reality Check,
whose null is built from this lab's own 24 return series and is not
contaminated by Phase 4.E's dispersion. A setup that clears those is a
real dev survivor and will be taken to the holdout. A setup that fails
them has genuinely failed.

### 4.1 MinTRL side-check (this one is favourable)

At 15 minutes, `bars_per_year` = 35 064, so the dev window holds 140 256
bars ≈ 4.0 years and the holdout 99 000 ≈ 2.8 years. BLP eq. 13 puts the
minimum track record for a true annualised SR = 1.0 at roughly 95 000
bars ≈ 2.7 years. So dev can distinguish a true SR of about **0.85** from
zero, and the holdout about **1.0**.

This is the statistical rationale Phase 4.E articulated and it still
holds: intraday is the only class in this project whose plausible true
Sharpe sits inside the window's resolving power. Phase 4.F's I2 finding —
that the confirmation stage could not validate below SR ≈ 1.1 dev /
1.4 holdout on **daily** data — is a frequency problem that 15-minute
bars largely remove. The obstacle in §4 is the DSR variance term, not
sample size.

---

## 5. Attempt ledger — 24 trials, the whole budget

12 pre-registered setup variants (6 setups × {no filter, filter F}) × 2
symbols.

| # | setup | filter | strategy_id (BTC / ETH) |
|---|---|---|---|
| 1–2 | S1 sweep + reclaim | none | `OFSweepReclaim_BTC` / `_ETH` |
| 3–4 | S1 | F | `OFSweepReclaimF_BTC` / `_ETH` |
| 5–6 | S2 FVG → LVN | none | `OFFvgLvn_BTC` / `_ETH` |
| 7–8 | S2 | F | `OFFvgLvnF_BTC` / `_ETH` |
| 9–10 | S3 OB on HVN | none | `OFOrderBlockHvn_BTC` / `_ETH` |
| 11–12 | S3 | F | `OFOrderBlockHvnF_BTC` / `_ETH` |
| 13–14 | S4 breakout + acceptance | none | `OFBreakoutAcceptance_BTC` / `_ETH` |
| 15–16 | S4 | F | `OFBreakoutAcceptanceF_BTC` / `_ETH` |
| 17–18 | S5a VWAP trend | none | `OFVwapTrend_BTC` / `_ETH` |
| 19–20 | S5a | F | `OFVwapTrendF_BTC` / `_ETH` |
| 21–22 | S5b VWAP 2σ reversion | none | `OFVwapReversion_BTC` / `_ETH` |
| 23–24 | S5b | F | `OFVwapReversionF_BTC` / `_ETH` |

**Why 24 rows and not 12.** The owner's budget is 12 setup variants, and
that is unchanged — no thirteenth rule was invented. But each variant is
tested on two instruments, which is two statistical tests, so the
multiple-testing count is 24, not 12. Writing 12 rows and testing 24
times would understate the correction. This is stricter than the owner's
"at most 12 attempts" phrasing and stricter is the right direction.

**Discipline that continues to bind, unchanged:** the 20-variation cap
per strategy, the 3-consecutive-failure stop, the no-p-hacking rule for
anything beyond this table, archive-by-default on retirement, the 4-hour
compute circuit breaker (download time excluded), and the human-only
boundary on live deploy and live capital.

Anything computed after these 24 and not listed here is labelled **post
hoc**, in the report and in the `trials.log` notes.

---

## 6. What would make this lab wrong

Stated in advance, so it is not reasoned away afterwards:

- **A look-ahead that prefix invariance does not catch.** The check is
  general over the feature builders, but a leak introduced in a *strategy*
  — reading `df.iloc[-1]` of a column that was itself built causally, yet
  acting on the same bar's close at that close — would not show. This is
  why fills are next-bar-open and why the shadow position mirrors the
  simulator rather than guessing.
- **The notional cap binding on most trades.** If the 1× pot cap binds
  frequently, realised risk is well below 0.5 % and the net-profit
  criterion is being applied to a smaller book than specified. The capped
  share is reported per attempt for exactly this reason.
- **Trade counts far below 200.** Then criterion 3 fails for a sample-size
  reason and the result says nothing about the setup — the Phase 4.F
  "untestable, not killed" distinction, which the report must preserve.
- **Funding anomalies.** If `FundingHook.assert_clean` fires, trade
  timestamps are not bar times and the whole cost model is void. The run
  aborts rather than reporting a plausible zero.
- **D1 volume shortfall mattering.** It cannot move a tick- or
  ATR-denominated threshold, but a future variant keyed on absolute
  volume would need to rebase.

---

## 7. Forward stage, if anything survives

Per `.claude/rules/backtest.md` §4: only designs whose dev Sharpe makes a
12-month forward test decisive (SR ≥ 2) proceed to paper deploy. Success
= PSR ≥ 0.9 after 12 months; fail-fast if realised SR < 0.5 after 6.
Paper mode only; live deploy and live capital remain human-only.
