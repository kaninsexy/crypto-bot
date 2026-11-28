# Data defects — Binance USDⓈ-M aggTrades archive

Registry for the **aggTrades** substrate, as required by
`.claude/rules/backtest.md` item 7: *any screen or trial reading a
substrate must first consult that substrate's data-defects registry and
apply its guards; a defect list that exists but is not applied is the
same failure as no list.*

Companion to `docs/data_defects_binance_um_metrics.md` /
`docs/data_defects_binance_um.md`, which cover the kline, funding and
metrics prefixes of the same archive. Those defects still apply to
anything read through `data/binance_vision_um.py`; this file covers only
what `data/binance_vision_um_aggtrades.py` and
`scripts/build_orderflow_bars.py` read.

Opened 2026-11-28 for the order-flow lab.

---

## D1 — aggTrades volume is slightly below kline volume

**Measured.** BTCUSDT 2020-01, all 744 hourly bars, aggTrades-derived
bars vs the archive's own published 1-hour klines:

| quantity | agreement |
|---|---|
| open, high, low, close | **exact** — zero absolute difference |
| volume | 1.2 × 10⁻⁴ relative, max 0.728 BTC on an hourly bar |
| `buy_vol` vs `taker_buy_volume` | 2.7 × 10⁻⁴ relative |

**What it is.** A small number of trades that the kline aggregation
counts are absent from the aggTrades feed. Because OHLC matches exactly,
the missing trades priced inside the bar's existing range — so the defect
touches volume only, never the price path.

**Guard.** None required for this lab, and this is a statement with a
reason rather than a dismissal. Every threshold in
`docs/orderflow_setups_spec.md` is denominated in ticks, in ATR
multiples, or as a *share* of volume within a window. A uniform
1.2 × 10⁻⁴ shortfall cannot move a tick-denominated level at all, cannot
move an ATR (which is built from the exactly-matching OHLC), and cancels
in a ratio such as S4's acceptance share.

**Where a guard WOULD be required.** Any design whose signal is an
absolute volume threshold ("volume > X contracts"), or that compares this
substrate's volume against a *different* source's volume. No setup in
the current spec does either. A future design that does must either
rebase its threshold on this substrate's own distribution or read volume
from the klines instead.

---

## D2 — 2026-11 is not published

**Measured 2026-11-28.** The monthly prefix returns 404 for
`BTCUSDT-aggTrades-2026-11.zip` and `ETHUSDT-aggTrades-2026-11.zip`;
the newest published month is **2026-10** for both symbols.

**What it is.** Not a defect — the archive publishes a month only after
it closes. It is recorded because it is the kind of thing that silently
truncates a window: a run that assumed "through today" would have
produced a holdout one month shorter than its own manifest claimed.

**Guard.** `published_months()` LISTS the months from S3 rather than
inferring them from a date range, and the manifest's `data_end` is set
from what was actually fetched. Applied in
`scripts/prefetch_um_aggtrades.py`.

---

## D3 — month-file header rows are inconsistent

**What it is.** Some monthly CSVs ship a header row and some do not; the
same inconsistency `data/binance_vision_um.py` documents for the kline
prefix. 2020-01 is headerless.

**Guard.** The first line is sniffed for `transact_time` /
`agg_trade_id` and the column names are supplied only when it is absent.
Applied in `read_agg_table` and `_sniff_header`. A run that assumed one
shape would silently lose one trade per month, or mis-parse every row.

---

## D4 — epoch unit is not guaranteed to be milliseconds

**What it is.** `transact_time` is milliseconds for every month checked,
but microsecond files exist elsewhere in the Binance archive, and the
kline loader already carries the same caveat.

**Guard.** The unit is DETECTED by magnitude (`>= 1e14` ⇒ microseconds)
per file rather than assumed. Applied in `build_one` and
`detect_time_unit`. Getting this wrong would place every bar of an
affected month ~31 000 years from its true timestamp, which would be
loud — but it would be loud *after* a multi-hour build, so it is checked
at parse time.

---

## D5 — funding interval is not always 8 hours

Carried over from `docs/data_defects_binance_um.md` / BK-0004 because
this lab's cost model consumes it: five UM symbols ran a 2-hour funding
interval and four ran 4-hour at some point in 2020–2026.

**Guard.** Funding is charged per **settlement stamp actually present in
the published series**, with `funding_interval_hours` honoured as
published rather than assumed. Applied in
`scripts/orderflow_funding.py`. Settlement stamps also carry
millisecond jitter and are floored to the hour before alignment, as
`backtest/holdout.py::_load_binance_um_df` already does.

---

## Update history

- 2026-11-28: opened. D1–D5 recorded from the 2026-11-28 verification of
  the aggTrades substrate for the order-flow lab.
