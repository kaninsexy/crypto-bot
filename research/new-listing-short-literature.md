# NewListingShort (D4) — literature and pre-registration

**Strategy id:** `NewListingShort`
**Family:** `listing-short` — **a new strategy category**, added to
`docs/MASTER_PLAN.md` under the 2026-11-29 owner pre-authorization.
**Substrate:** Binance USDT-M perpetuals, daily bars
**Locked:** 2026-11-29, before any data was run.

---

## 1. Hypothesis of record

Newly listed perpetual futures are **systematically overpriced at listing
relative to their price three weeks later**, because listing coincides
with peak attention, peak retail inflow and the start of unlock-driven
supply, while the float available to absorb it is at its smallest. A short
opened after the first day's price discovery and held to day 20 captures
that decay.

The counterparty being claimed: late retail and momentum buyers who enter
on the listing itself, plus airdrop recipients who receive tokens at zero
cost basis and sell into the listing bid. The strategy is on the other
side of both.

**Why this is a short and not a long.** The same evidence that says new
listings decay also says the decay is slow and the squeeze risk is
violent. The design therefore caps the loss (+50% stop) and skips entries
where funding already signals a crowded short.

## 2. Sources

- Keyrock airdrop study, via DL News. *Most token airdrops crash after
  launch.*
  <https://dlnews.com/articles/snapshot/keyrock-study-says-most-token-airdrops-crash-after-launch/>
  The post-launch decay pattern and the zero-cost-basis seller mechanism.
- CryptoRank / Memento / Delphi TGE data, via Digital Today. *New coins
  since 2024: most fail to hold TGE price.*
  <https://www.digitaltoday.co.kr/en/view/84494/new-coins-since-2024-most-fail-to-hold-tge-price>
  Base rate of new listings trading below their launch price.
- BitMEX. *2025 Q1 Derivatives Report.*
  <https://www.bitmex.com/blog/2025q1-derivatives-report>
  New-perp listing behaviour and the derivatives-side flow.
- *That 300% Funding APR Is Not Free Money: Screening for Squeeze Traps on
  Binance Perpetuals.*
  <https://hackernoon.com/that-300percent-funding-apr-is-not-free-money-screening-for-squeeze-traps-on-binance-perpetuals>
  The source of the funding-based entry screen in §3.

**On the evidence base — stated plainly.** These are industry studies and
practitioner reports, not peer-reviewed work, and the first two measure
*token* performance from TGE rather than *perp* performance from listing.
Those are different populations: a perp is listed when the exchange judges
there is demand, which is not the same moment as a token's launch. The
design is pre-registered on the perp population because that is what the
data covers, and the citation gap is recorded rather than glossed.

## 3. Exact rules (locked)

- **Universe:** every USDT-M perp in the archive. **Listing date = the
  date of its first kline.**
- **Entry:** short at the **day-2 close** (the close of the second daily
  bar, i.e. one full day after the listing bar). Day 1 is skipped
  deliberately — the listing bar is where price discovery happens and its
  close is the least reliable print in the series.
- **Exit:** the **day-20 close**, or **immediately if price reaches +50%
  versus entry** (a stop, checked against the daily high).
- **Sizing:** each position is **5% of equity notional**. **At most 10
  open positions**; if more than 10 listings qualify at once, take them in
  listing-date order and skip the rest.
- **Entry screen — skip the entry if, at entry:**
  - the funding rate is **below -0.10% per 8h**, or
  - the funding rate **annualises above 300%**.

  Both conditions mark an already-crowded short: deeply negative funding
  means shorts are paying heavily, and a 300%+ annualised rate is the
  squeeze-trap signature the HackerNoon screen describes. Shorting into
  either is paying for the privilege of being the last one in.
- **Costs:** repo cost model at 1x and 2x, plus **funding paid or
  received** per settlement crossed. A short **receives** funding when the
  rate is positive, which on a new listing it usually is — so funding is
  expected to be a *tailwind* here, and the 2x-cost run doubles it in the
  adverse direction along with fees.

## 4. Windows

Dev `2020-01-01 -> 2024-01-01`; holdout `2024-01-01 -> 2026-12-01`, read
**once** and only if dev passes everything.

**Note on where the listings are.** Listing activity is heavily skewed to
2023-2025, so the dev window contains far fewer listings than the holdout
does. That is a real asymmetry: dev may be thin on events while holdout is
rich. The dev event count is reported, and if it is small the result is a
sample-size outcome rather than a verdict.

## 5. Locked gates

DSR v3 >= 0.95; economic gate v2 fully decided and true (net profit > 0,
PF >= 1.2, >= 200 trades, DD <= 50%, net Sharpe >= 0.5 at 1x and > 0 at
2x, beat BTC buy-and-hold on Sharpe or Calmar); White Reality Check across
D1-D4.

### 5.1 Pre-flight

`listing-short` is a **new family**, so `family_sharpe_stats` falls back to
`V[SR] = 1.0` with `N_family = 1` and the allowance gives `N_used = 2`.
For a 4-year daily dev window the required dev Sharpe is **1.08** at
lrv 1.0 and **1.24** at lrv 1.3 — the lowest bar in this batch, because a
new family carries no multiple-testing history.

**That is a real advantage and it should be viewed with suspicion.**
Opening a new family resets the null, which is exactly the flattering
move I declined for the order-flow lab (where the designs were the same
mechanisms as Phase 4.E and so joined its family). Here the assignment is
defensible on mechanism — nothing in the existing taxonomy is a
listing-event short — but the consequence is that D4 faces the easiest
bar in the batch, and a D4 pass should be read with that in mind rather
than as the strongest result.

### 5.2 The 200-trade floor is the binding constraint

Each listing produces **one** trade. Clearing 200 trades therefore
requires **200 qualifying listings inside the dev window**, after the
funding screen and the 10-position cap. Whether the archive contains that
many 2020-2024 listings is an empirical question answered by the data, not
by the design, and it is the single most likely failure mode.

## 6. Survivorship — the bias runs the *other* way here

For most strategies survivorship flatters results. For a short-only
listing strategy it **penalises** them: the coins that went to zero are
the most profitable shorts, and excluding them would understate the edge.
Including delisted symbols is therefore both the honest choice and the
conservative one in the opposite direction from usual.

The universe is enumerated from the archive's S3 listing, which retains
delisted symbols' files (832 USDT perps measured 2026-11-29). The
`delisted` flag is **not** used as a filter — see
`research/trend-ensemble-donchian-literature.md` §6 for why it cannot be
trusted.

**One asymmetry that cannot be fixed.** A delisted coin's last archived
bar is where *publication* stops, not necessarily where trading stopped.
For a short held to day 20 that matters only if the delisting happens
inside the 20-day window; such cases are counted and reported, and the
position is closed at the last available bar, which is the conservative
treatment (it forgoes the remaining decay rather than assuming it).

## 7. What would make this wrong

- **Listing date taken from anything other than the first kline.** An
  exchange announcement date or a token's TGE date is a different event
  and would shift every entry.
- **Day-2 close computed as the second *available* bar when a bar is
  missing.** If the archive skips a day, "day 2" must remain two calendar
  days after listing, not the second present row.
- **The +50% stop checked on the close rather than the high.** A short
  stopped on the close understates the loss of a day that spiked
  intraday.
- **Funding screen applied with the wrong sign.** A short *receives*
  positive funding; the screen rejects *negative* funding below -0.10%/8h,
  which is the case where the short would be *paying*. Getting the sign
  backwards would invert the screen into selecting exactly the traps it
  exists to avoid.
- **Fewer than 200 dev listings** — see §5.2, a sample-size outcome.
- **The result resting on a handful of catastrophic coins.** If most of
  the profit comes from a few tokens that went to near-zero, the strategy
  is a lottery on rug-pulls rather than a decay harvest. The contribution
  of the top 5 trades to total PnL is reported, and if it exceeds roughly
  half the total the edge is to be described as concentrated.
- **Clustered listings.** Listings arrive in waves during bull markets, so
  the 10 open positions are often the same macro bet. The Reality Check's
  block bootstrap partly accounts for this, but the number of distinct
  listing *months* contributing to the result is reported, because 200
  trades spread over 5 months is not 200 independent observations — the
  Phase 4.F clustering lesson.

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

5. **Left-censoring guard on the listing date (D4 only).** The §3 rule
   "listing date = the date of its first kline" is only valid where the
   first kline is a listing. The archive begins 2020-01 and Binance UM
   launched in September 2019, so a symbol already trading on 2020-01-01
   shows the archive's boundary as its first bar. **D4 therefore requires
   a symbol's first archived bar to be >= 2020-02-01**; 11 symbols
   (BCHUSDT, BTCUSDT, ETHUSDT and 8 others listed before 2020-02) are
   excluded from the event set. This enforces §7's first bullet rather
   than relaxing §3: taking the archive boundary as a listing date is
   exactly the error that bullet names.
6. **Event supply, measured.** 265 dev-window first-bars, **254 after the
   guard**, across **44 distinct listing months** (2020: 81, 2021: 59,
   2022: 26, 2023: 99). Holdout has 658 — ~2.6x dev, confirming the
   asymmetry §4 predicted. 254 is above the 200-trade floor *before* the
   funding screen and the 10-position cap, so the floor is now a live
   question rather than a near-certain failure.
