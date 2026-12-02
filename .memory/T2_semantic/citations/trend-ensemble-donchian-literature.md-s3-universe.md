# D1 monthly universe selection

**Citation key:** `trend-ensemble-donchian-literature.md-s3-universe`
**Recorded:** 2026-12-02 (megaloop STAGE 3)

On the first bar of each calendar month, rank all USDT perps by median daily
quote volume over the prior 90 days and take the top 20, subject to at least
365 daily bars of history at the selection date and median daily quote
volume >= $2,000,000 over that window. Both filters read bars strictly
BEFORE the selection bar. Locked in
`research/trend-ensemble-donchian-literature.md` §3 (Universe); §7 names
including the selection day as a thing that would make the design wrong.

The 365-bar filter is measured over the whole archive rather than the replay
window — see BK-0028 and `TrendEnsembleDonchian.__init__`.
