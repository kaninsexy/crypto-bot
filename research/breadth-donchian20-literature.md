# BreadthDonchian20 (D5) — literature and pre-registration

**Strategy id:** `BreadthDonchian20`
**Family:** `trend-tsmom`
**Substrate:** Binance USDT-M perpetuals, daily bars
**Locked:** 2026-12-03, before any D5 code ran a bar. Owner-authorized in
the crypto follow-up loop start prompt of 2026-12-02 (STAGE 3), which also
states: "Do not run any other new design."

---

## 0. Why this test exists — the fresh justification (no-p-hacking rule)

D5 is a **new strategy id**, not a variation of D2, and its justification is
written here before it runs, per `.claude/rules/backtest.md` "No p-hacking
rule".

D2 (`BTCETHDonchian20`, trials.log trial_id `17f23b0a…`) earned a
full-window net Sharpe of **+1.1039 at 1x and +1.0813 at 2x** costs on dev,
but on **58 trades**, and retired on `CPCVError: more than 50% of blocks
have fewer than 5 trades (valid 1/10)`. Its own pre-registration
(`research/btceth-donchian20-literature.md` §5.2, locked 2026-11-29) named
the trade count as the likely failure mode **before** it ran: two coins, one
lookback, a 20-day entry and a 10-day exit generate tens of round trips, not
200. The 2026-11 megaloop report (`docs/crypto_research_megaloop_2026-11_report.md`,
Part 1 §2 and "The one open research question") states the open question
narrowly: *does the 20-day Donchian breakout survive on a universe large
enough to clear the 200-trade floor?*

**D5 changes exactly one thing: universe breadth.** D2's entry rule, exit
rule, direction, sizing formula, sigma window, gross cap and cost model are
copied verbatim. The universe goes from {BTCUSDT, ETHUSDT} fixed to the
monthly top 10 USDT-M perps by volume. Nothing about the rule is tuned to
D2's result; the only number taken from D2's outcome is its trade count,
and it is used to choose breadth (§5.2), not a threshold.

**The 200-trade floor is not changed** (owner decision 2026-12-02), and D2
and D3 stay retired as recorded. D5 does not re-open them.

## 1. Hypothesis of record

A 20-day Donchian breakout, long/flat and volatility-targeted, applied
independently to each of the 10 most liquid USDT-M perpetuals (re-selected
monthly), earns a positive risk-adjusted return after costs and funding,
**with enough independent round trips (>= 200) for the economic gate and
CPCV to be able to tell skill from luck**.

Two claims are tested together and the design cannot separate them: that
crypto trends at the 20-day horizon persist beyond BTC and ETH, and that the
D2 rule's edge is not specific to the two coins it was measured on. A
negative result does not distinguish "no trend in the wider universe" from
"D2's number was BTC/ETH-specific".

## 2. Sources

- **As D2** (`research/btceth-donchian20-literature.md` §2):
  Quantpedia, *Revisiting Trend-Following and Mean-Reversion Strategies in
  Bitcoin* (20-day-high rule, held out of sample 2022-24); AUT ACFR, *Time
  Series and Cross Sectional Momentum in the Cryptocurrency Market* (the
  time-series form dominates the cross-sectional one).
- **The 2026-11 megaloop report**, `docs/crypto_research_megaloop_2026-11_report.md`:
  D2's result, its trade-count failure, and the narrowly stated open
  question this design answers.
- **Universe construction precedent:** D1's §3 (`research/trend-ensemble-donchian-literature.md`,
  after Zarattini, Pagani & Barbon 2025, *Catching Crypto Trends*): monthly
  re-selection of a top-N USDT-perp universe by median daily quote volume
  over the prior 90 days. D5 reuses that construction with N = 10 and with
  the history filter shortened per §3 below (BK-0028).

## 3. Exact rules (locked — changing any of these after this commit is p-hacking)

**Universe, re-selected monthly.** On the first bar of each calendar month,
rank every symbol in the **USDT-M perpetual universe of the coverage
manifest** (`backtest/cache/binance_um/_daily_universe_coverage.json`) by
**median daily quote volume over the prior 90 days**, and take the **top
10** subject to one filter:
- **listing age >= 90 days**: at least 90 daily bars of archived history
  strictly before the selection date.

Both the 90-day volume window and the listing-age count end at **t-1** (the
selection bar is excluded). Both are computed from the whole archive, not
from the replay window, so a CPCV block does not blind them (BK-0028; the
same out-of-band treatment D1 uses). The 90-day listing filter fits inside a
146-bar CPCV block in any case; D1's 1-year filter did not.

**Delivery futures and non-USDT quotes are excluded (BK-0027).** The universe
is the coverage manifest's symbol list, never a directory glob of the kline
cache: the cache also holds BUSD-quoted perps and quarterly delivery
contracts (`BTCUSDT_210326` …), which are not in the pre-registered universe.
As a second guard, any symbol matching `_\d{6}$` or not ending in `USDT` is
refused at construction.

**Per coin — D2's rule verbatim:**
- **Direction:** long/flat only. No shorts.
- **Entry:** close **>=** the highest close of the prior **20** days (prior
  window excludes today).
- **Exit:** close **<=** the lowest close of the prior **10** days.
- **Sizing (equal-risk):** each open position targets **25% annualised
  volatility** from the 90-day standard deviation of daily returns,
  `weight = 0.25 / (sigma_90 * sqrt(365))`.

**Universe churn.** A coin that **leaves** the top 10 at a monthly
re-selection is closed at that re-selection bar (D1's treatment: state for a
name that left the universe is dropped). A coin that **enters** carries no
state: it is entered only on its own fresh breakout. The share of trades
closed by churn rather than by the 10-day exit is reported (§7).

**Portfolio.** Positions are equal-risk per the sizing rule. **Gross leverage
capped at 2.0**: if `Σ|w| > 2.0`, every weight is scaled down
proportionally (portfolio-level, never per coin, never scaled up).

**Costs.** The repo cost model (`backtest/engine_cs.py`, taker fee +
slippage) at **1x and 2x** — 2x doubles the fee AND the slippage, as in the
2026-11 batch — plus **funding** per settlement actually crossed, with the
published `funding_interval_hours` honoured (BK-0004). Survival at 2x is
required. Engine leverage 1.0, so the engine's liquidation check never
pre-empts a pre-registered exit (as D1-D4).

**What did NOT change from D2, explicitly:** 20/10 windows, `>=`/`<=`
comparators, prior windows excluding today, 25% target, sigma_90,
`sqrt(365)`, gross cap 2.0, long/flat, cost model. The 50/50 reading of D2
§3 ("the formula IS the leg weight") carries over: each position's weight is
the vol-target formula, not divided by the number of coins.

## 4. Windows

As D1-D4: dev `2020-01-01 -> 2024-01-01`; holdout `2024-01-01 -> 2026-12-01`
declared, **realised `2024-01-01 -> 2026-10-31`** (BK-0026: the archive's
last published daily bar). Holdout read **once**, through
`backtest/holdout.py` `load_holdout` in a `final_gate`, and only if dev
passes **every** criterion in §5.

## 5. Locked gates

All of, through `backtest.trial_gates.apply_trial_gates`:
- **DSR v3 >= 0.95** (sampling-variance null, Newey-West HAC with lag
  `max(48, median_hold_bars)`, per-family N allowance);
- **economic gate v2**, every criterion decided and true: net profit > 0,
  profit factor >= 1.2, **>= 200 trades**, max drawdown <= 50%, net
  annualised Sharpe >= 0.5 at 1x and > 0 at 2x, beat BTC buy-and-hold on
  Sharpe or Calmar over the same window;
- **White Reality Check** on D5's CPCV block series (one candidate),
  `block_mean = 30`, `n_bootstrap = 2000`, `seed = 20261202` — the 2026-11
  batch's parameters — p <= 0.05.

CPCV shape as the 2026-11 batch: 10 blocks, k = 2, purge 0, embargo 0,
declared warmup 90, min 30 tradeable bars per block.

### 5.1 Pre-flight: the bar, computed before the run

`trend-tsmom` holds 5 finite-Sharpe rows today (N_family for D5 = 6;
`n_trials_allowance` -> **N_used 14**).

| T (bars) | basis | lrv 1.0 | lrv 1.3 |
|---|---|---|---|
| 1,161 | D1's measured CPCV-concat length on this window and CPCV shape | **1.90** | **2.17** |
| 1,461 | full 4-year dev window | 1.69 | 1.93 |

**Stated in advance:** D2's full-window SR of +1.10 is **well below** this
bar. D5 clears the trade-count floor by construction of its breadth (§5.2),
but it passes DSR only if diversification across ~10 coins raises the
portfolio Sharpe by roughly 70% over the two-coin figure. Crypto majors are
highly correlated, so that is not expected. **The most likely outcome is a
retire on DSR with >= 200 trades** — which would be the first *measured*
(rather than untestable) answer to the 20-day breakout question on this
substrate. That is the information D5 buys.

### 5.2 Trade count, estimated before the run

From D2's own count — 58 round trips from 2 coins over the dev window, ~29
per coin — 10 coins give on the order of **250-300** round trips before
churn exits, fewer in 2020 when the volume history needed for selection is
still filling (the 90-day ranking window empties the universe until April
2020, as for D1). Per CPCV block (146 bars, 90 of them warmup) that is on
the order of 10 trades, above the 5-trade block floor that killed D2. If
the realised count is still below 200, the result is again a sample-size
outcome and is reported as such, not as a verdict.

## 6. Survivorship

The universe is the coverage manifest's 923 USDT perps, which **retains
delisted symbols** (31 end before 2026-10, including LUNAUSDT ending
2022-05-13). A top-10-by-volume coin that later collapsed is selectable at
the time — that is the point — and a delisting mid-position is closed by
the engine's forced close. Residual optimistic bias as D1 §6: perps
delisted before 2020-01 are absent, and the last archived bar may precede
the final trade.

## 7. What would make this wrong

- **Look-ahead in the monthly re-selection.** The volume window or the
  listing-age count including the selection day.
- **The prior-20 / prior-10 window including today.** A new high would
  satisfy its own condition.
- **A directory-glob universe.** Delivery futures and BUSD perps in the
  ranking (BK-0027).
- **A filter longer than a CPCV block.** Listing age is 90 days and counted
  out of band, so it cannot blind a block (BK-0028); if every block still
  selects nothing, that is a harness defect, not a result.
- **Gross cap applied per coin** instead of per portfolio.
- **BTC/ETH doing all the work.** If D5's PnL comes almost entirely from
  BTCUSDT and ETHUSDT, breadth added trades but not evidence about the
  wider universe. The BTC+ETH share of total trade PnL is reported.
- **Churn manufacturing the trade count.** If a large share of round trips
  are churn exits at re-selection rather than the 10-day exit, the 200
  floor is being met by bookkeeping. The churn share is reported.
- **Concentration.** Top-5 trades' share of total trade PnL is reported (as
  D1/D4); a share near or above 1.0 means a handful of trades carry it.
- **The cap doing the sizing.** With up to 10 positions each targeting 25%
  vol, the 2.0 gross cap may bind often; the share of days it binds is
  reported, because a design that is always capped is equal-weight in
  disguise.

## 8. Pre-registration facts for the record

- Variation #1 of a new strategy id. `count_distinct_variations` = 1.
- Not a discovery/confirmation-split trial (the D1-D4 manifest entries
  declare no `discovery_end`); `N_disc` does not apply.
- Manifest entry appended 2026-12-03 in the same commit as this file, under
  owner pre-authorization ("APPEND one new entry … for D5. Never edit
  existing entries"). The `symbol` field is a boundary anchor only, as for
  D1 and D4.
- The holdout-access provenance annotation that the 2026-11 batch appended
  per new entry is **not** written: `backtest/holdout_access.log` is a
  Tier-1 file outside this session's authorization, and the annotation is
  provenance only — its absence consumes nothing (only a read event does).

---

## Outcome 2026-12-03 — RETIRE on dev (no holdout read)

Appended after the run. Nothing above this line was changed.

Run once by `scripts/run_d5_breadth_donchian20.py` at code commit `1473239`
(rules locked at `a2a62c4`). trials.log row
`ef28f00c126d4f57a604956cccac6694`, `full_cpcv`, verdict **retire**.
Summary: `research/followup_2026_12/d5_stage3_summary.json`.

| | 1x | 2x |
|---|---|---|
| net annualised Sharpe (full window) | **+0.9142** | **+0.8849** |
| net PnL ($10k start) | +41,139.55 | +36,207.45 |
| price PnL (gross of costs) | +82,587.53 | +79,652.81 |
| funding PnL | −37,755.00 | −36,445.29 |
| fees | 3,692.99 | 7,000.08 |
| profit factor | 1.202 | 1.174 |
| max drawdown | 78.3% | 79.4% |
| trades | **284** | 284 |

**Gate (each locked in §5):**

| criterion | value | pass |
|---|---|---|
| DSR v3 >= 0.95 | **0.5271** (N_family 6 -> N_used 14, lrv 1.014, T 1,451) | no |
| trades >= 200 | 284 | **yes** |
| profit factor >= 1.2 | 1.202 | yes |
| max drawdown <= 50% | 78.3% | no |
| net SR >= 0.5 at 1x, > 0 at 2x | +0.914 / +0.885 | yes |
| beat BTC buy-and-hold on Sharpe or Calmar | SR 0.914 vs 1.002; Calmar 0.644 vs 0.727 | no |
| White Reality Check p <= 0.05 | **p 0.486** (V observed −0.00086) | no |

**What it means, against the pre-registration.**

1. **The trade-count question is answered.** 284 trades clears the 200
   floor and CPCV ran 10 valid paths, so this is a **measured** result, not
   D2's "untestable" — the first measured answer to the 20-day breakout
   question on this substrate, as §5.1 said it would be.
2. **The edge does not survive measurement.** Full-window SR +0.91 is below
   BTC buy-and-hold's 1.00 over the same window, drawdown is 78%, and the
   CPCV block-local returns average about zero (path Sharpe mean −0.03, p50
   −0.62, p95 +2.34). The full-window number rests on positions held
   through long trends that a 146-bar block — 90 bars of it warmup —
   cannot see; block-locally there is nothing for DSR or the Reality Check
   to find.
3. **The price edge is real, and funding eats nearly half of it.** Gross
   price PnL +82.6k against funding −37.8k: a long-only trend book on perps
   pays the crowd's funding exactly when trends run hardest. Fees are small
   (3.7k) and doubling them barely moves the result (SR +0.885). Not a
   cost-killed design — a funding-taxed, drawdown-killed one.
4. **§7 diagnostics.** BTC+ETH share of trade PnL **59.8%** (ETH alone
   +22.2k, BTC about +1.3k): breadth added trades, but the profit is still
   mostly one coin. Churn exits **7.4%** of strategy exits (21 of 282), so
   the floor was not met by bookkeeping. Gross cap bound on **16.5%** of
   days. Top-5 trades **45.4%** of total trade PnL. 42 symbols traded, 45
   ever selected; universe non-empty from 2020-04-01, as §5.2 predicted.
5. **As stated in advance (§5.1), D2's +1.10 was below the bar, and breadth
   did not lift it:** the broader universe gave a LOWER Sharpe (+0.91), not
   the roughly 70% higher one a DSR pass needed.

**Holdout:** not read. The design failed dev, so there is no `final_gate`;
the 2024-01-01 -> 2026-10-31 window remains virgin for D5.
