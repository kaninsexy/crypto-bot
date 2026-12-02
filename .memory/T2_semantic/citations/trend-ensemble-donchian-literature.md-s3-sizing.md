# D1 / D2 volatility-target sizing

**Citation key:** `trend-ensemble-donchian-literature.md-s3-sizing`
**Recorded:** 2026-12-02 (megaloop STAGE 3)

`weight = 0.25 / (sigma_90 * sqrt(365))`, with sigma_90 the 90-day standard
deviation of daily returns. 365 rather than 252 because crypto trades every
day. Locked in `research/trend-ensemble-donchian-literature.md` §3 (Sizing)
and restated for each leg in `research/btceth-donchian20-literature.md` §3.

Source: Zarattini, C.; Pagani, A.; Barbon, A. (2025). *Catching Crypto
Trends: A Tactical Approach for Bitcoin and Altcoins.*
<https://concretumgroup.com/catching-crypto-trends-a-tactical-approach-for-bitcoin-and-altcoins/>
The volatility-target construction is taken from that paper.
