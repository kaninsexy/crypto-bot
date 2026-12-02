# D3 negative-funding overlay

**Citation key:** `btceth-donchian20-literature.md-s3-d3-overlay`
**Recorded:** 2026-12-02 (megaloop STAGE 3)

When a coin's 30-day average funding rate is < 0, that coin's target
volatility becomes 37.5% instead of 25%, leverage cap unchanged at 2.0. The
30-day window ends on the PRIOR day, so the overlay never uses the funding
of the day it sizes. Locked in `research/btceth-donchian20-literature.md`
§3 (D3); §7 names including the sizing day as a thing that would make it
wrong.

Source: K33 Research on negative-funding regimes, via Brave New Coin.
<https://bravenewcoin.com/insights/same-trade-different-liquidations-how-exchange-mechanics-decided-bitcoins-67-day-funding-squeeze>
Six sustained negative-funding episodes since 2018, each followed by
positive 90-day returns.

**Pre-registered as WEAKLY EVIDENCED.** Six episodes is a very small sample
and they are not independent: they cluster in drawdowns, so they share macro
conditions. This is the dependence problem that collapsed Phase 4.F's
deleveraging result under clustered standard errors (|t| 7.78 -> 1.71,
design effect 4.55x). D3 is judged on whether it beats D2, not on the
episode count.
