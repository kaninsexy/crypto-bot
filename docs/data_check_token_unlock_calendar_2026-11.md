# Data check — free historical token-unlock calendar

**STAGE 2 DATA CHECK ONLY. No trial was run, nothing was bought, no API
key was created.** Checked 2026-11-29.

## The question

Is there a **free** source of **historical** token-unlock / vesting
schedule data with enough depth to backtest an unlock-driven design?

## Short answer

**No fully free source with usable historical depth was found.** Every
option is one of: free but shallow, free but incomplete, or complete but
paid. An unlock-based design is therefore **not fundable from free data
today**, and that is the finding.

## What exists

| source | access | historical depth | what it gives | gap |
|---|---|---|---|---|
| **DefiLlama emissions** | free, public | schedules as published | forward emission schedules per token | no investor/allocation breakdown, no remaining-locked balance, and no historical price response. It is the *schedule*, not the event history. |
| **oanor.com Token Unlocks API** | free tier: **760 calls/month, 2 req/s** | **not stated** | supply, allocation progress, remaining locked, upcoming events; covers every token DefiLlama tracks | depth undocumented — the binding unknown. 760 calls/month cannot sweep a multi-year universe regardless. |
| **Messari Token Unlocks / vesting-schedule timeseries** | API key required; **no free tier confirmed** | timeseries endpoint exists | per-asset vesting schedule timeseries — closest to what a backtest needs | paid, and the free-tier question is unanswered by the public docs |
| **Tokenomist** | free tier "limited data and features" | paid API lists **1-year** unlock history | unlock events | one year is too shallow for a 2020-2024 dev window; full history is paid |
| **Apify actors** (several) | pay-per-use; one gives first 10 results free | varies, mostly scrapes DefiLlama | unlock calendars | per-record pricing, and at least one actor is marked **deprecated** — check status before relying on any |

## Why this blocks an unlock design rather than merely inconveniencing it

A tradable unlock strategy needs, for each unlock event: the **date**, the
**size** as a share of circulating supply, and the **token**, over a
window long enough to clear the 200-trade floor. Of the free options:

- DefiLlama gives schedules but not the historical event record with
  sizes resolved as-of each date — and a schedule published today is not
  what was knowable before the event, which is a look-ahead problem, not
  just a coverage one.
- oanor's free tier is 760 calls/month. A universe sweep over hundreds of
  tokens × years of events is orders of magnitude past that, so even if
  its depth were adequate the quota is not.
- Tokenomist's one-year paid depth does not reach a 2020-2024 dev window
  at all.

So the gap is not "the data is awkward to get"; it is that **the
as-of-date event history does not exist free**, and reconstructing it from
forward-looking schedules published later would build a backtest on
information that was not available at the time.

## Recommendation

**Do not open an unlock-driven design on free data.** If the owner wants
one later, the decision to make is a purchase decision (Messari or
Tokenomist with sufficient depth), and the thing to verify *before*
paying is the **as-of-date integrity** of the history — i.e. whether the
vendor records what was knowable on each date or only the current
schedule restated backwards. A vendor that cannot answer that question
sells a look-ahead.

Two cheaper intermediate options, neither tested here:

1. **Proxy the event with price/volume**, not the calendar — e.g. the
   supply-shock pattern around known cliff dates for a handful of large
   tokens, hand-collected from project docs. Small N, so unlikely to clear
   the trade floor, but it would at least be honest data.
2. **Trade the mechanism D4 already trades.** The new-listing short
   (D4 in this batch) captures part of the same economics — early-float
   supply pressure meeting peak attention — using data that *is* free and
   complete. If D4 works, the unlock variant is a refinement worth paying
   for; if D4 fails, paying for unlock data is unlikely to rescue it.

Option 2 is why no HUMAN NEEDED block is raised for this: the batch
already contains the free-data version of the question.

## Sources consulted

- <https://docs.messari.io/api-reference/endpoints/token-unlocks/token-unlocks-api>
- <https://docs.messari.io/api-reference/endpoints/token-unlocks/get-v1-assets-assetId-vesting-schedule>
- <https://docs.messari.io/reference/vesting-schedules>
- <https://tokenomist.ai/pricing?plan=api-plan>
- <https://oanor.com/api/tokenunlocks-api/llms.txt>
- <https://apify.com/primevision/token-unlock-calendar>
- <https://apify.com/gochujang/token-unlock-calendar>
- <https://apify.com/foxlabs/token-unlocks-calendar>
- <https://apify.com/s5ifty4/token-unlock-risk-calendar.md>
