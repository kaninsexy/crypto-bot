# STAGE 3 data verification — Binance UM daily universe

Run 2026-12-02, **before any D1-D4 return was computed.** Everything here
is a measured property of the substrate, recorded so the pre-registrations
can point at counted bars instead of assertions.

Source: `backtest/cache/binance_um/_daily_universe_coverage.json`, built by
`scripts/prefetch_um_daily_universe.py --refresh-universe --funding`.

## 1. Coverage

| | |
|---|---|
| USDT perps in the archive universe | **923** |
| fetched with >= 1 bar | **923** |
| empty | 0 |
| errors | 0 |
| bar counts | min 3, median 544, max 2,496 |
| earliest bar in the universe | 2020-01-01 |
| **latest bar in the universe** | **2026-10-31** |
| funding series written | 882 |

**The count moved: 923, not 832.** The 832 figure in the three literature
files was measured 2026-11-29 from the *cached* universe table. The
`--refresh-universe` re-listing on 2026-12-02 returned 923. The difference
is three days of new listings plus entries the stale table had missed. The
earlier number is left in place where it was written and this is recorded
as the second, dated measurement; a pre-registered file does not quietly
acquire different numbers.

Direction of the effect on D4: **more candidate events**, which is the one
design whose §5.2 names the 200-trade floor as its most likely failure mode.

## 2. Dev window is fully covered

Dev is `2020-01-01 -> 2024-01-01` for all four designs.

- **265** symbols have at least one bar before 2024-01-01.
- **256** of those have >= 365 bars, which is D1's listing-history filter.

D1 selects the top 20 by volume monthly, so 256 eligible symbols is ample.

## 3. Survivorship is REAL in this universe, not asserted

**31 symbols' data stops before 2026-10**, i.e. they were delisted and the
archive kept their files. Among them:

| symbol | first | last | bars |
|---|---|---|---|
| LUNAUSDT | 2021-01-28 | 2022-05-13 | 466 |
| ANCUSDT | 2022-03-08 | 2022-05-13 | 67 |
| SRMUSDT | 2020-09-05 | 2024-05-28 | 1,362 |
| BZRXUSDT | 2020-09-05 | 2021-12-19 | 471 |
| MATICUSDT | 2020-10-22 | 2024-09-11 | 1,421 |
| LENDUSDT | 2020-07-23 | 2020-11-10 | 111 |

LUNA and ANC both stop at 2022-05-13 — the Terra collapse, present in the
substrate with its price path intact. This is the concrete content of the
survivorship claim in each literature file's §6: a live-symbols endpoint
would have returned neither.

## 4. DEFECT: the holdout window declares more data than exists

The four manifest entries appended at `45cd094` declare holdout
`2024-01-01 -> 2026-12-01`. **The archive's last daily bar is 2026-10-31.**

Verified directly against the archive on 2026-12-02:

    .../monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2026-10.zip  ->  HTTP 200
    .../monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2026-11.zip  ->  HTTP 404

Binance publishes a month's archive after the month closes, and the
2026-11 file is not up yet. So the realised holdout is
`2024-01-01 -> 2026-10-31` — about **one month short** of the declared
window.

**What is NOT done about it.** The manifest entries are not edited. Editing
an existing manifest entry is a STAGE tripwire, and more importantly the
window was not chosen to fit a result — nothing has been run. The declared
window stands; the realised window is recorded here and must be restated
in the Stage 4 report next to any holdout number, so a reader never
mistakes the declared end date for the data's end date.

Dev is unaffected: it ends 2024-01-01, which is fully published.

## 5. GUARD: D4's listing date is left-censored at the archive boundary

D4 defines **listing date = the date of the symbol's first kline**
(`research/new-listing-short-literature.md` §3). The archive begins
2020-01, and Binance UM launched in September 2019, so a symbol already
trading on 2020-01-01 shows a first kline that is **the archive's start,
not its listing**.

Measured:

| first bar on or before | symbols |
|---|---|
| 2020-01-01 | 3 (BCHUSDT, BTCUSDT, ETHUSDT) |
| 2020-01-08 | 5 |
| 2020-01-15 | 7 |
| 2020-02-01 | 11 |

**Guard applied, recorded before the run:** D4 requires a symbol's first
archived bar to be **>= 2020-02-01**. Any earlier first bar is treated as
left-censored and the symbol is excluded from D4's event set.

This is not a change to the §3 rule — the rule still reads "listing date =
first kline". It is the condition under which that rule is *valid*, and
§7 already lists "listing date taken from anything other than the first
kline" as a thing that would make D4 wrong. Taking the archive boundary as
a listing date is precisely that error, so excluding those symbols
enforces §7 rather than relaxing it.

Cost: 11 of 265 dev-window first-bars, leaving **254** candidate listings
before the funding screen and the 10-position cap.

## 6. D4 event supply, measured

Listings (first kline) inside the dev window:

| year | listings |
|---|---|
| 2020 | 81 |
| 2021 | 59 |
| 2022 | 26 |
| 2023 | 99 |
| **dev total (raw)** | **265** |
| dev total after the left-censoring guard | **254** |
| distinct listing months in dev | **44** |

Listings after 2024-01-01 (holdout): **658**. The asymmetry D4 §4
predicted is confirmed and is large: the holdout has ~2.6x the dev events.

44 distinct listing months is relevant to the clustering caveat in D4 §7:
254 trades spread over 44 months is not the 5-month pile-up that would make
the trade count meaningless, though the within-wave correlation is still
real and the Reality Check's block bootstrap is what addresses it.
