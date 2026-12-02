# Binance UM default funding interval

**Citation key:** `binance-um-default-funding-interval`
**Recorded:** 2026-12-02 (megaloop STAGE 3)

`8.0` hours is the DEFAULT funding settlement interval on Binance USDT-M
perpetuals, used only as a fallback when the archive publishes no
`funding_interval_hours` for a symbol.

**It is explicitly not assumed otherwise.** BK-0004 records that the
interval is not always 8 hours — symbols have run 1h, 2h and 4h intervals,
and a single symbol can change interval mid-life. The archive publishes the
value on every settlement row, and `NewListingShort._interval_hours` reads
it from the same row as the rate. Assuming 8h for a 4h symbol halves its
annualised rate and would let a squeeze-trap listing through the 300%
ceiling; `test_d4_interval_is_read_per_settlement_not_assumed` constructs
that case and proves the check catches it.
