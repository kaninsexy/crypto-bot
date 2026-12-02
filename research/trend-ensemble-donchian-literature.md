# TrendEnsembleDonchian (D1) — literature and pre-registration

**Strategy id:** `TrendEnsembleDonchian`
**Family:** `trend-tsmom`
**Substrate:** Binance USDT-M perpetuals, daily bars
**Locked:** 2026-11-29, before any data was run.

---

## 1. Hypothesis of record

A **breadth ensemble** of Donchian breakouts across many lookbacks and
many coins earns a positive risk-adjusted return after costs, because the
ensemble converts the single-lookback trend signal — which is noisy and
regime-dependent — into a position that scales with how many independent
horizons agree.

Two claims are being tested together, and the design cannot separate them:
that crypto trends persist at all, and that averaging across lookbacks and
coins is a better way to harvest them than picking one lookback. A
negative result does not distinguish "no trend" from "the ensemble is the
wrong estimator".

## 2. Sources

- Zarattini, C.; Pagani, A.; Barbon, A. (2025). *Catching Crypto Trends:
  A Tactical Approach for Bitcoin and Altcoins.*
  <https://concretumgroup.com/catching-crypto-trends-a-tactical-approach-for-bitcoin-and-altcoins/>
  The ensemble-of-lookbacks Donchian construction, the volatility-target
  sizing, and the mid-channel trailing stop are taken from this paper.
- CXO Advisory summary of crypto trend-following strategies.
  <https://www.cxoadvisory.com/technical-trading/crypto-asset-trend-following-strategies/>
  Independent restatement of the same family of results.

## 3. Exact rules (locked — changing any of these after this commit is p-hacking)

**Universe, re-selected monthly.** On the first bar of each calendar
month, rank all USDT perps by **median daily quote volume over the prior
90 days** and take the **top 20** subject to:
- at least **1 year** (365 daily bars) of history at the selection date;
- median daily quote volume **>= $2,000,000** over that 90-day window.

The universe is drawn from the **archive's own listing**, which retains
delisted symbols — see §6.

**Direction.** Long-only.

**Signal.** For each selected coin and each lookback
`L in {5, 10, 20, 30, 60, 90, 150, 250, 360}` days:
- **Enter** when the daily close **>** the highest close of the prior `L`
  days (the prior-`L` window excludes today).
- **Trailing stop** = `max(previous stop, (highest close of the L window +
  lowest close of the L window) / 2)`, i.e. the channel midpoint,
  ratcheting upward only. Exit when the close falls below it.

**Sizing.** Each coin-lookback position targets **25% annualised
volatility**, using the **90-day standard deviation of daily returns**:
`weight = 0.25 / (sigma_90 * sqrt(365))`.

**Portfolio.** The equal-weight average of all coin-lookback positions
(20 coins x 9 lookbacks = up to 180 slots). **Gross leverage capped at
2.0**; if the sum of absolute weights exceeds 2.0, scale all weights down
proportionally.

**Costs.** The repo's cost model at **1x and 2x**, plus **funding** per
settlement actually crossed. Survival at 2x is required.

## 4. Windows

Dev and holdout follow the repo's manifest convention for this substrate:
dev `2020-01-01 -> 2024-01-01`, holdout `2024-01-01 -> 2026-12-01`,
holdout read **once**, through `backtest/holdout.py`, and only if dev
passes every criterion.

## 5. Locked gates

- DSR v3 >= 0.95 (sampling-variance null, Newey-West HAC, per-family N
  allowance).
- Economic gate v2, every criterion decided and true: net profit > 0,
  profit factor >= 1.2, >= 200 trades, max drawdown <= 50%, net annualised
  Sharpe >= 0.5 at 1x and > 0 at 2x, and **beating BTC buy-and-hold on
  Sharpe or Calmar** over the same window.
- A White Reality Check across D1-D4.

### 5.1 Pre-flight: the bar is reachable, unlike the order-flow lab

Computed 2026-11-29 **before the run**, for a 4-year daily dev window
(T = 1,461 bars):

| family | N_family | N_used | lrv | required dev Sharpe |
|---|---|---|---|---|
| `trend-tsmom` | 3 | 11 | 1.0 | **1.64** |
| `trend-tsmom` | 3 | 11 | 1.3 | **1.87** |

Against the project's best-ever recorded dev Sharpe of **+2.899**, a bar
of 1.64-1.87 is demanding but **attainable**. This is the opposite of the
order-flow lab, where the bar was 3.3-3.8 and no verdict could carry
information. So a DSR failure here **will** be evidence about the design.

Two caveats recorded in advance:
- `trend-tsmom` is a **PROVISIONAL** family in
  `docs/bk0022_v2_v3_table.md`: 0 of 2 existing trials have a persisted
  per-bar series, so its LRV ratio is an assumed 1.0 (the floor). D1 is
  required to persist its series, so D1 is what makes the family
  measurable.
- **D1, D2 and D3 are all `trend-tsmom`.** Running them in sequence
  raises N for each later one, so D2 and D3 face a slightly higher bar
  than D1. That is honest multiple-testing accounting, and it is why the
  order is fixed here: D1, then D2, then D3.

## 6. Survivorship

The universe is enumerated from the Binance Vision archive's own S3
listing, which **retains the files of delisted symbols**. A coin that went
to zero and was removed from the exchange still appears, so the monthly
re-selection can pick it and then hold it into its delisting.

Measured 2026-11-29: **832** USDT perps in the archive universe.

**The `delisted` flag is NOT used as a filter.** Read on 2026-11-29 it
marked all 832 symbols delisted — an artefact of the delisting-slack rule
comparing against the cache's own stale notion of the latest month. A
build that had trusted it would have selected nothing. Coverage is
measured per symbol and written to
`backtest/cache/binance_um/_daily_universe_coverage.json`, so this claim
rests on counted bars rather than on an assertion.

**Residual bias that remains.** The archive begins 2020-01; perps delisted
*before* 2020 are absent entirely. And a coin's last archived bar is not
necessarily its delisting price — the archive stops when publication
stops, which can precede the final trade. Both push in the optimistic
direction and neither is removable from this data source.

## 7. What would make this wrong

- **Look-ahead in the monthly re-selection.** The 90-day volume window and
  the 1-year listing test must both end *before* the selection bar. If
  either includes the selection day, the universe is chosen partly on
  information from the month being traded.
- **The prior-`L` window including today.** `close > highest close of the
  prior L days` must exclude the current bar, or every bar that sets a new
  high trivially satisfies its own condition.
- **Leverage cap applied per-coin instead of per-portfolio.** The cap is
  on *gross* exposure across all 180 slots; applying it per slot would
  allow up to 180x gross.
- **Trade count below 200.** With up to 180 slots the count should be
  large, but if it is not, the result is a sample-size outcome and not
  evidence about trend-following — the Phase 4.F distinction.
- **Survivorship re-entering through the volume filter.** The $2M median
  volume test is applied *at the selection date* using only prior data. A
  coin that later collapsed still qualifies at the time, which is the
  point; filtering on its *final* volume would reintroduce the bias.
- **The ensemble masking a single dominant lookback.** If the result is
  driven by one `L`, the "ensemble" claim is unsupported even if the
  portfolio is profitable. The per-lookback contribution is reported.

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
