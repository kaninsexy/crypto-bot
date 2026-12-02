# D5 monthly universe selection

**Citation key:** `breadth-donchian20-literature.md-s3-universe`
**Recorded:** 2026-12-03 (crypto follow-up loop STAGE 3)

On the first bar of each calendar month, rank every USDT-M perpetual in the
coverage manifest (`backtest/cache/binance_um/_daily_universe_coverage.json`)
by median daily quote volume over the prior 90 days and take the top 10,
subject to listing age >= 90 daily bars strictly before the selection date.
Locked in `research/breadth-donchian20-literature.md` §3 (Universe),
committed at `a2a62c4` before any D5 code existed.

The 90-bar listing filter was chosen to fit inside a 146-bar CPCV block
(BK-0028; owner direction in the 2026-12-02 start prompt: "listing age >= 90
days, not 1 year") and is counted out of band over the whole archive, the
same treatment D1 uses. The 90-day volume window is D1's
(`trend-ensemble-donchian-literature.md-s3-universe`). The top-10 breadth is
the one change from D2, justified in §0 and §5.2 of the literature file.
