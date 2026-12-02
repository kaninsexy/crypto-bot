# BTCETHDonchian20 (D2) and BTCETHDonchian20_NegFunding (D3) — literature and pre-registration

**Strategy ids:** `BTCETHDonchian20`, `BTCETHDonchian20_NegFunding`
**Family:** `trend-tsmom` (both)
**Substrate:** Binance USDT-M perpetuals (BTCUSDT, ETHUSDT), daily bars
**Locked:** 2026-11-29, before any data was run.

D2 and D3 share one file because **D3 is D2 plus a single overlay**. Keeping
them together is what makes the comparison honest: if D3 beats D2 the
difference is attributable to the overlay and nothing else, because every
other rule is literally the same text.

---

## 1. Hypothesis of record

**D2.** A 20-day Donchian breakout on the two most liquid crypto perps,
volatility-targeted and long/flat only, earns a positive risk-adjusted
return after costs. This is the narrowest, most-replicated version of the
crypto trend claim: two coins, one lookback, no cross-sectional selection.
It is included precisely because it has the fewest degrees of freedom of
anything in this batch — if trend-following works in crypto at all, this
is the form least likely to be an artefact of design choices.

**D3.** The same, with exposure raised when funding is persistently
negative. The mechanism claimed: sustained negative funding means shorts
are paying longs to hold, which marks positioning that is crowded short;
historically such regimes have been followed by positive forward returns.
So the overlay is a **positioning** signal, not a trend signal, and it is
being tested as a volatility-target modifier rather than as an entry rule.

## 2. Sources

**D2**
- Quantpedia. *Revisiting Trend-Following and Mean-Reversion Strategies in
  Bitcoin.*
  <https://quantpedia.com/revisiting-trend-following-and-mean-reversion-strategies-in-bitcoin/>
  Buying at 20-day highs, with the 20-day rule held out of sample over
  2022-24.
- Auckland University of Technology, Centre for Financial Research.
  *Time Series and Cross Sectional Momentum in the Cryptocurrency Market.*
  <https://acfr.aut.ac.nz/__data/assets/pdf_file/0009/918729/Time_Series_and_Cross_Sectional_Momentum_in_the_Cryptocurrency_Market_with_IA.pdf>
  Time-series momentum in crypto, with the usual finding that the
  time-series form dominates the cross-sectional one.

**D3, the overlay only**
- K33 Research on negative-funding regimes, reported via Brave New Coin.
  <https://bravenewcoin.com/insights/same-trade-different-liquidations-how-exchange-mechanics-decided-bitcoins-67-day-funding-squeeze>
  Six sustained negative-funding episodes since 2018, each followed by
  positive 90-day returns.

**On the overlay's evidence base — stated plainly.** Six episodes is a
very small sample, and they are not independent: they cluster in
drawdowns, so they share macro conditions. This is the same dependence
problem that collapsed Phase 4.F's deleveraging result when clustered
standard errors were applied (|t| 7.78 -> 1.71, design effect 4.55x).
**The overlay is therefore pre-registered as weakly evidenced**, and D3 is
expected to be judged mostly on whether it beats D2, not on whether the
K33 episode count is impressive.

## 3. Exact rules (locked)

### D2 — BTCETHDonchian20

- **Universe:** BTCUSDT and ETHUSDT, fixed. No selection, no rotation.
- **Allocation:** 50/50 between the two coins.
- **Direction:** long/flat only. No shorts.
- **Entry:** close **>=** the highest close of the prior **20** days
  (prior window excludes today).
- **Exit:** close **<=** the lowest close of the prior **10** days.
- **Sizing:** each leg targets **25% annualised volatility** from the
  90-day standard deviation of daily returns:
  `weight = 0.25 / (sigma_90 * sqrt(365))`, gross leverage capped at 2.0.
- **Costs:** repo cost model at 1x and 2x, plus funding per settlement
  crossed.

### D3 — BTCETHDonchian20_NegFunding

**Identical to D2 in every respect**, plus exactly one change:

- When the **30-day average funding rate of that coin is < 0**, that
  coin's target volatility becomes **37.5%** instead of 25%. Leverage cap
  stays **2.0**.

The funding average uses the published settlement series for that symbol,
read per settlement stamp with `funding_interval_hours` honoured as
published (BK-0004: the interval is not always 8 hours). The 30-day window
ends on the **prior** day, so the overlay never uses the funding of the
day it sizes.

## 4. Windows

Dev `2020-01-01 -> 2024-01-01`; holdout `2024-01-01 -> 2026-12-01`, read
**once**, through `backtest/holdout.py`, and only if dev passes
everything.

## 5. Locked gates

As D1: DSR v3 >= 0.95; economic gate v2 fully decided and true (net profit,
PF >= 1.2, >= 200 trades, DD <= 50%, net Sharpe >= 0.5 at 1x and > 0 at
2x, beat BTC buy-and-hold on Sharpe or Calmar); White Reality Check across
D1-D4.

### 5.1 Pre-flight

Both are `trend-tsmom`, and **D1 runs first**, so D2 and D3 face a higher
N than D1 does. For a 4-year daily dev window the bar starts at **1.64**
(N_used 11, lrv 1.0) and rises as each of D1-D3 appends a row. Against
the project's best-ever dev Sharpe of +2.899 the bar is attainable, so a
DSR failure here is informative — unlike the order-flow lab.

### 5.2 The trade-count problem, stated in advance

**D2 and D3 are the designs in this batch most likely to fail on trade
count.** Two coins, one lookback, a 20-day entry and a 10-day exit over a
4-year dev window will produce on the order of **tens** of round trips,
not 200. The 200-trade floor is a portfolio-level criterion and D2 has the
narrowest possible portfolio.

If D2 or D3 retires on trade count, that is a **sample-size** outcome —
Phase 4.F's *untestable rather than killed* — and it says nothing about
whether 20-day breakouts work. It is recorded here so the report cannot
present it as a verdict on trend-following. The honest consequence is that
D1 (up to 180 slots) is the design in this batch that can actually clear
the floor.

## 6. Survivorship

Not applicable in the usual sense: the universe is two fixed coins chosen
for being the two most liquid perps across the whole window, and neither
was delisted. There is a **selection** question instead — BTC and ETH are
chosen *because* they survived and stayed liquid — and that is a real
bias, but it is the bias the cited sources also carry, and it cannot be
removed without abandoning the "two most liquid coins" specification.
Recorded rather than resolved.

## 7. What would make this wrong

- **Prior window including today**, for either the 20-day entry or the
  10-day exit. A new high would then satisfy its own condition.
- **The funding average including the sizing day** (D3). The 30-day window
  must end on the prior day.
- **Assuming an 8-hour funding interval** (D3). Some UM symbols ran 2h and
  4h intervals in this window; the published `funding_interval_hours` is
  authoritative (BK-0004).
- **Trade count below 200** — expected, and a sample-size outcome, not a
  verdict. See §5.2.
- **D3 beating D2 on fewer than a handful of negative-funding episodes.**
  If the overlay only ever fires in two or three distinct regimes, any
  improvement is one or two episodes wide and the clustered-standard-error
  lesson from Phase 4.F applies directly. The number of distinct
  negative-funding episodes the overlay actually fires in is reported
  alongside the result, and if it is under ~6 the D3-vs-D2 difference is
  to be treated as anecdote.
- **The leverage cap doing the work.** If the 37.5% target is almost
  always clipped back to 2.0x gross, D3 is D2 with extra steps. The share
  of overlay-active days where the cap binds is reported.

---

## Amendment 2026-12-02 — measured substrate facts (before any run)

Recorded from `docs/stage3_data_verification_2026-12-02.md`, built from
`backtest/cache/binance_um/_daily_universe_coverage.json` **before any
return in this batch was computed.** No rule in this file changes; these
are measurements and a data-availability fact.

1. **Universe is 923 USDT perps, not the 832 measured 2026-11-29.** The
   earlier figure came from the cached universe table; the 2026-12-02
   `--refresh-universe` re-listing returned 923, all 923 with data and 0
   errors. The original number is left where it was written and this is
   the second, dated measurement.
2. **Dev is fully covered.** 265 symbols have a bar before 2024-01-01;
   256 of those carry >= 365 bars.
3. **Survivorship is confirmed by count, not asserted.** 31 symbols'
   data stops before 2026-10, including LUNAUSDT and ANCUSDT, both ending
   2022-05-13 (the Terra collapse). A live-symbols endpoint returns
   neither.
4. **The holdout window declares more data than exists.** The archive's
   last daily bar is **2026-10-31**; the 2026-11 monthly file is not yet
   published (verified: HTTP 404 for 2026-11, 200 for 2026-10). The
   manifest's declared holdout end of 2026-12-01 is **not** edited — that
   would be a tripwire, and nothing has been run — so the realised holdout
   is `2024-01-01 -> 2026-10-31` and must be reported as such next to any
   holdout number. Dev is unaffected.
