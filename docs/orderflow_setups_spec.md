# Order-flow setups — shared specification

**Status:** locked 2026-11-28, before any return was computed.
**Owner decision:** Kanin, 2026-11-28. These are the owner's own setups.
No academic citation is claimed for them; what the no-p-hacking rule
requires instead is that every rule is written down here BEFORE its trial
runs and that every attempt is counted. That is what this file is.

**Companion files**
- `research/orderflow_lab_preregistration_2026-11.md` — the pass criteria,
  cost model, windows and attempt ledger.
- `data/orderflow.py` — the implementation of every tool below.
- `data/orderflow_costs.py` — the verified cost numbers and their sources.
- `data/tests/test_orderflow_causality.py` — the look-ahead gate.

---

## 0. Why the rules are written in ticks, per-cent and ATR

Every threshold in this document is expressed as a count of **ticks**, a
**per-cent of a measured range**, or a **multiple of ATR**. No rule
contains a dollar amount. That is a hard constraint, not a style
preference: the owner intends to run the same rules unchanged on CME
micro futures (MES / MNQ / MBT), where the price level, the tick size and
the contract multiplier all differ from a Binance USDⓈ-M perp. A rule
written as "stop $50 away" does not survive that move; "stop 1.5 × ATR
away" does.

The two symbol-specific constants are therefore isolated in
`data/orderflow_costs.py` — the tick size and the fee schedule — and
nothing else in the spec knows what instrument it is running on.

---

## 1. Substrate

| item | value |
|---|---|
| venue (research) | Binance USDⓈ-M perpetual futures |
| venue (execution) | OKX — cross-venue provenance disclosure applies, as for the 2026-06-11 BNB backfill and Phase 4.E/4.F |
| symbols | BTCUSDT, ETHUSDT |
| raw source | `data/futures/um/monthly/aggTrades` on data.binance.vision |
| integrity | every monthly zip verified against its published `.CHECKSUM` (SHA-256) |
| period | 2020-01 … 2026-10 (82 months per symbol, all that the archive publishes) |
| raw size | 87.6 GB compressed, measured by HEAD, stored on `D:` |

### 1.1 Derived artifacts

Built once by `scripts/build_orderflow_bars.py`; the raw archive is never
read again.

- **1-minute bars** — `open high low close volume buy_vol sell_vol delta
  n_trades pv p2v`.
  `buy_vol` is buy-aggressor base volume, `delta = buy_vol − sell_vol`.
  `pv = Σ(price × qty)` and `p2v = Σ(price² × qty)` are carried so that a
  session VWAP and its volume-weighted standard deviation are exact
  running sums at any aggregation rather than a re-derivation from bar
  closes.
- **5-minute footprint** — long-form volume-at-price:
  `ts, bucket, buy_vol, sell_vol`, where
  `bucket = floor(price / (10 × tick_size))`.
  Ten ticks: $1.00 on BTCUSDT, $0.10 on ETHUSDT. A width in **ticks**
  rather than dollars is what keeps the profile's shape comparable across
  a 2020→2026 price range that moves roughly 25×, and what lets the same
  spec run on CME.

### 1.2 Aggressor convention — verified, not assumed

`is_buyer_maker == true` means the buyer was resting, so the **seller**
was the aggressor and the trade is sell-side volume.

This was checked against the archive rather than taken from the docs.
Aggregating this module's 1-minute `buy_vol` to one hour reproduces
Binance's own published `taker_buy_volume` on BTCUSDT 2020-01 to
2.7 × 10⁻⁴ relative over all 744 hourly bars. The opposite convention
would be wrong by roughly half of volume, so the check is decisive.

### 1.3 Independent correctness check of the tick→bar pipeline

Same comparison, same month: open, high, low and close from the
aggTrades pipeline match Binance's published 1-hour klines **exactly**
(zero absolute difference across 744 bars). Volume agrees to
1.2 × 10⁻⁴ relative.

The residual volume difference is a property of the archive, not of the
pipeline: a small number of trades present in the kline aggregation are
absent from the aggTrades feed. It is recorded in
`docs/data_defects_binance_um_aggtrades.md`. At 1.2 × 10⁻⁴ it cannot
move any threshold in this spec, all of which are in ticks or ATR
multiples.

---

## 2. Sessions

Fixed UTC boundaries, deliberately **not** shifted with daylight saving.
A boundary that moves twice a year is a free parameter, and this lab has
no budget for free parameters. The three sessions partition the UTC day
exactly:

| session | UTC |
|---|---|
| ASIA | 00:00 – 08:00 |
| LONDON | 08:00 – 14:00 |
| NEWYORK | 14:00 – 24:00 |

A **UTC day** profile is also built, and is what "prior day" means
everywhere below.

---

## 3. Tools

All implemented in `data/orderflow.py`. Each is causal: its value at bar
`t` is a function of bars `≤ t` only. §9 states how that is proved.

### 3.1 Delta and cumulative delta
`delta = buy_vol − sell_vol` per bar.
`cum_delta_session` resets at each session open and accumulates to `t`
inclusive.

### 3.2 Volume profile
From the 5-minute footprint, grouped by UTC day or by session.

- **POC** — the bucket holding the most volume.
- **Value area (70 %)** — start at the POC; repeatedly annex whichever
  immediate neighbour (above or below) carries more volume, until 70 % of
  the group's total volume is enclosed. Ties break upward.
  **VAH** / **VAL** are the top and bottom buckets of that set.
- **HVN / LVN** — the profile is re-expressed on a dense bucket grid, so a
  price the market skipped reads as a genuine low-volume node instead of
  vanishing; then smoothed with a 5-bucket moving average. An **HVN** is a
  local maximum of the smoothed profile at ≥ 1.5 × its mean; an **LVN** is
  a local minimum at ≤ 0.5 × its mean.
  The smoothing is centred on the **price** axis, not the time axis, and
  the whole profile belongs to a session that closed before any bar
  consumes it — so it is not a look-ahead.

Downstream, nodes are consumed only as `dist_hvn_ticks` /
`dist_lvn_ticks`: the signed distance in **ticks** from the bar's close to
the nearest node of the **prior** profile.

### 3.3 Session VWAP and sigma bands
`vwap = Σpv / Σv` over the developing session.
`sigma = sqrt(Σp²v/Σv − vwap²)` — the volume-weighted standard deviation
of price, which is why `p2v` is carried from the tick pass.
Bands at 1 σ and 2 σ.

### 3.4 Swing highs and lows
Bar `i` is a swing high when its high is the maximum of
`high[i−w … i+w]`, with **w = 5** bars.

**A pivot is not known when it happens.** It cannot be recognised until
bar `i + w`. So `last_swing_high` at bar `t` is the most recent pivot
whose *confirmation* index is `≤ t`, never the most recent pivot whose own
index is `≤ t`. This is the single most common look-ahead in
swing-based rules and it is pinned by its own test.

### 3.5 Fair value gaps (3 candles)
- **Bullish** at bar `i`: `low[i] − high[i−2] ≥ 5 ticks`. Zone
  `[high[i−2], low[i]]`.
- **Bearish**: `low[i−2] − high[i] ≥ 5 ticks`. Zone `[high[i], low[i−2]]`.

A gap narrower than 5 ticks is not recorded — a one-tick gap is noise,
not an imbalance. A gap is **filled**, and stops being tracked, once a
later bar's range covers its midpoint.

### 3.6 Order blocks
Recorded at bar `t` when `close[t]` breaks the causally-confirmed
`last_swing_high` (bullish) or `last_swing_low` (bearish). The block is
the most recent **opposite-colour** candle within the previous 20 bars;
its zone is that candle's `[low, high]`. The block is retired once price
closes beyond its far side — the level failed.

### 3.7 Sweeps
At bar `t`, against the **prior completed session's** extreme:

- `sweep_up` — `high[t] > prior_sess_high` **and** `close[t] ≤
  prior_sess_high`: a wick through the level that did not hold.
- `sweep_dn` — the mirror.

### 3.8 ATR
Wilder ATR, **14 bars**, strictly trailing.

### 3.9 Filter F — the 200-day average
`+1` when the close is above the 200-**day** average of daily closes,
`−1` below, `0` while fewer than 200 complete days exist.

Built from **completed days only**: the daily close series is shifted one
day before the average is taken, so a bar inside day `D` sees an average
over days `D−200 … D−1`.

---

## 4. Signal timeframe

**15 minutes for every setup**, built from the 1-minute bars; profiles
come from the 5-minute footprint.

This is a cost decision and it is pre-registered as such. At 15 minutes,
one ATR on BTCUSDT is roughly 0.25–0.5 % of price, so a 2-ATR target is
0.5–1.0 % against a round-trip cost of about 0.10 %. At 5 minutes one ATR
is roughly 0.15 %, a 2-ATR target is ~0.3 %, and cost is a third of the
target — at which point the test measures the fee schedule rather than
the setup. Choosing the timeframe where cost is not the dominant term is
the difference between a test of the idea and a test that was decided
before it ran.

One timeframe for all six setups is also one fewer free parameter.

---

## 5. Execution, sizing and exits — common to all setups

| item | rule |
|---|---|
| fill | **the next bar**, never the signal bar — see the 2026-11-28 amendment below |
| order type | market (taker) on entry and exit; no setup below uses a limit entry, so the maker fee is never claimed |
| positions | **one at a time**, per symbol per setup; a signal while in a position is ignored |
| direction | long and short both allowed, except where a setup states otherwise |
| risk | **0.5 % of the paper pot** per trade, as `risk / |entry − stop|` |
| notional cap | **1 × the pot**. When a stop is closer than 0.5 % of price, the unleveraged cap binds and realised risk is *below* 0.5 %. This only ever reduces risk, and the share of trades where it binds is reported. |
| time stop | enforced inside each strategy, counted in signal bars, and it exits **regardless of whether the trade is in profit** |
| stop / target | per setup below, always in ATR multiples |

### Amendment, 2026-11-28 — the fill is the next bar's CLOSE, not its open

Made **before any trial row was written**, and for a mechanical reason
found by reading `backtest/engine.py`, not by looking at a result.

The engine's `next_candle_fill=True` branch does not route through
`_apply_slippage`. It hardcodes
`next_open * (1.0 + self.slippage_market)`, which would have

* ignored this lab's tick-denominated slippage override and silently
  applied the engine's legacy 0.05 %-of-notional default, and
* applied `1.0 + slip` to a **short** entry — a *higher* fill price,
  which is favourable to a short, i.e. a slippage subsidy (BK-0021).

So the one-bar delay is implemented in the strategies instead: a setup
detected on bar `t` is **armed**, and the order is sent on bar `t+1`
using the stop and target computed from bar `t`'s information. The
decision therefore still uses only bars `≤ t`; the fill lands one bar
later, at that bar's close.

Next-bar-close is **strictly more conservative** than next-bar-open — a
further 15 minutes for the edge to decay before entry — and every fill
now passes through the lab's own direction-aware, tick-denominated
slippage. The alternative was to accept either a cost model that did not
apply or a subsidy on every short.

---

One further deliberate departure from the shared harness defaults,
recorded here because it changes results:

1. **Slippage is the owner's tick model, not the engine's 0.05 %.**
   The engine's legacy default is 0.05 % of notional, which on a BTCUSDT
   perp whose spread is a single $0.10 tick is roughly 150× the real
   cost at 2020 prices and far more at 2026 prices. Applying it would
   kill every setup for a reason that has nothing to do with the setups.
   §6 states what is used instead.

The simulator's own `max_hold_candles` time exit is **not** used: it only
fires when the trade is at break-even or better, which is not a time
stop. Its risk-based sizing is also not used, because it only recognises
a stop below the entry and would therefore size shorts by notional
instead of by risk. Both are routed around in strategy code rather than
changed, so no shared module behaves differently for any other strategy.

---

## 6. Costs

Full derivation and sources in `data/orderflow_costs.py`; the pass
criteria that consume them are in the pre-registration.

| component | base case | 2× stress case |
|---|---|---|
| taker fee, each side | 0.0500 % | 0.1000 % |
| slippage, each side | 1.5 ticks | 3.0 ticks |
| funding | paid or received per settlement actually crossed | doubled |

- The fee is the **standing** Binance USDⓈ-M Regular-User schedule read
  from the live table on 2026-11-28. The BNB 10 %-off row and the
  "0 maker fee" U-Margined promotion are recorded but **not used**: an
  edge that depends on a promotion with an undated end is not an edge in
  the setup.
- Slippage is **1 tick + half the typical spread**. The spread on both
  contracts is typically one tick, so half a spread is 0.5 ticks and the
  floor is 1.5 ticks per side. `cost_model` raises any smaller value to
  this floor, so the model cannot be made cheaper by passing a small
  number.
- Funding is read from the archive's own `fundingRate` series **per
  settlement stamp**, never from an assumed 8-hour cadence: some UM
  symbols ran 2-hour and 4-hour intervals at points in this window
  (BK-0004), so `funding_interval_hours` is honoured as published. A long
  pays when the rate is positive and receives when it is negative.
- Every setup is evaluated at **both** cost levels and must survive both.
  At 2× the taker lands on 0.10 %, which is the realistic OKX taker per
  BK-0002 — so the stress case doubles as an execution-venue realism
  check rather than being a separate test.

---

## 7. The setups

Six setups. **Exactly one fixed parameter set each**, stated here before
any trial ran. Each is then run twice — without filter F and with it —
for **12 attempts** in total, which is the whole budget.

Shared constants: `ATR = ATR(14)` on 15-minute bars; `w = 5` for swings;
`TICK` is the symbol's tick size.

---

### S1 — Sweep + reclaim with delta flip

**Idea.** The prior session's high and low are where resting stops sit.
A wick through the level that fails to hold, followed by price reclaiming
the level while aggressive flow turns the other way, is the signature of
stops being taken rather than of a trend continuing.

**Long.** All of the following, on bar `t`:
1. `sweep_dn` on bar `t` or either of the two bars before it — the low
   traded under `prior_sess_low` and the bar closed back above it.
2. `close[t] > prior_sess_low` — the level is reclaimed.
3. `delta[t] > 0` **and** the sum of `delta` over the 3 bars ending at
   the sweep bar was `< 0` — the flow flipped.

**Short.** Mirror: `sweep_up`, `close[t] < prior_sess_high`, `delta[t] < 0`
and a positive 3-bar delta sum into the sweep.

| parameter | value |
|---|---|
| sweep lookback | 3 bars |
| delta-flip window | 3 bars |
| stop | 0.5 × ATR beyond the sweep extreme |
| target | 2.0 × ATR from entry |
| time stop | 16 bars (4 h) |

---

### S2 — FVG retrace into an LVN

**Idea.** An imbalance that forms where the prior day's profile is thin
has two reasons to be revisited and then rejected: the gap is unfilled,
and the price band has no accepted volume to absorb a return.

**Long.** On bar `t`:
1. `fvg_dir == +1` and `fvg_age` between 1 and 24 bars.
2. `low[t] ≤ fvg_hi` — price has retraced into the gap.
3. `|dist_lvn_ticks| ≤ 20` — the close sits within 20 ticks of an LVN of
   the **prior day's** profile.
4. `close[t] > fvg_lo` — the gap has not been given up.

**Short.** Mirror with `fvg_dir == −1`, `high[t] ≥ fvg_lo`,
`close[t] < fvg_hi`.

| parameter | value |
|---|---|
| min gap | 5 ticks |
| max gap age | 24 bars |
| LVN tolerance | 20 ticks |
| stop | 0.75 × ATR beyond the far edge of the gap |
| target | 1.5 × ATR from entry |
| time stop | 24 bars (6 h) |

---

### S3 — Order block on an HVN

**Idea.** The last opposite candle before a swing-breaking move marks
where the move was initiated. When that zone also sits on a high-volume
node, there is accepted volume there to defend it.

**Long.** On bar `t`:
1. `ob_dir == +1` and `ob_age` between 1 and 48 bars.
2. `low[t] ≤ ob_hi` — price has returned to the block.
3. `|dist_hvn_ticks| ≤ 20` — within 20 ticks of a prior-day HVN.
4. `cum_delta_session[t] > 0` — session flow is not against the trade.

**Short.** Mirror.

| parameter | value |
|---|---|
| OB swing window | 5 |
| OB candle lookback | 20 bars |
| max OB age | 48 bars |
| HVN tolerance | 20 ticks |
| stop | 0.5 × ATR beyond the far edge of the block |
| target | 2.0 × ATR from entry |
| time stop | 32 bars (8 h) |

---

### S4 — Breakout plus acceptance, entered on the first pullback

**Idea.** Leaving the prior day's value area is common; *staying* out is
not. Requiring a set share of the following bars' volume to print outside
value is what separates acceptance from a probe. Entering on the first
pullback rather than on the break is what stops the setup from paying for
the probe.

**Long.** On bar `t`:
1. `close` has been above `prior_vah` on at least one of the last 8 bars.
2. `accept_above_frac[t] ≥ 0.60` — at least 60 % of the last 8 bars'
   volume printed with the close above `prior_vah`.
3. A **pullback**: `low[t] ≤ prior_vah + 0 ticks`, i.e. price has come
   back to the value-area edge it broke.
4. `close[t] > prior_vah` — the edge still holds on the close.

**Short.** Mirror against `prior_val` and `accept_below_frac`.

| parameter | value |
|---|---|
| acceptance window | 8 bars |
| acceptance share | 0.60 |
| breakout lookback | 8 bars |
| stop | 1.0 × ATR beyond the value-area edge |
| target | 2.5 × ATR from entry |
| time stop | 48 bars (12 h) |

---

### S5a — VWAP trend

**Idea.** In a session that is trending, the developing VWAP is where
passive flow leans. A pullback to it in the direction the session has
already established is a continuation entry with a defined invalidation.

**Long.** On bar `t`:
1. `close[t] > vwap[t]` and `close` was above `vwap` on each of the
   previous 4 bars — the session is established above VWAP.
2. `low[t] ≤ vwap[t] + 0.25 × ATR` — price has pulled back to the band.
3. `cum_delta_session[t] > 0`.
4. `session_bar_n[t] ≥ 8` — at least 2 h into the session, so the VWAP is
   not two bars old. The first bars of a session have a VWAP built from
   almost no volume; acting on it is acting on noise.

**Short.** Mirror.

| parameter | value |
|---|---|
| trend confirmation | 4 bars |
| pullback band | 0.25 × ATR |
| min session age | 8 bars |
| stop | 1.0 × ATR beyond VWAP |
| target | 2.0 × ATR from entry |
| time stop | 24 bars, and in all cases **the session close** |

---

### S5b — VWAP 2-sigma reversion

**Idea.** The opposite tail of the same object. A price two
volume-weighted standard deviations from the session's VWAP is far from
where the session's volume actually traded, and the move that put it
there is usually not supported by continuing aggression.

**Long.** On bar `t`:
1. `low[t] ≤ vwap_dn2[t]` — price has touched the lower 2 σ band.
2. `close[t] > low[t] + 0.25 × (high[t] − low[t])` — the bar closed off
   its low, i.e. the probe was rejected.
3. `delta[t] > 0` — aggression has turned up.
4. `session_bar_n[t] ≥ 8`.

**Short.** Mirror against `vwap_up2`.

| parameter | value |
|---|---|
| band | 2.0 σ |
| rejection | close in the upper 75 % of the bar's range |
| min session age | 8 bars |
| stop | 0.75 × ATR beyond the band |
| target | the session VWAP, or 1.5 × ATR, whichever is nearer |
| time stop | 16 bars, and in all cases **the session close** |

---

## 8. Filter F and the attempt ledger

**Filter F.** Take only trades in the direction of the 200-day average:
longs when `trend_f == +1`, shorts when `trend_f == −1`. Trades while
`trend_f == 0` — the first 200 days, where the average does not exist yet
— are skipped under F and allowed without it.

Each setup is run **once without F and once with F**:

| # | setup | filter | strategy_id |
|---|---|---|---|
| 1 | S1 | none | `OFSweepReclaim` |
| 2 | S1 | F | `OFSweepReclaimF` |
| 3 | S2 | none | `OFFvgLvn` |
| 4 | S2 | F | `OFFvgLvnF` |
| 5 | S3 | none | `OFOrderBlockHvn` |
| 6 | S3 | F | `OFOrderBlockHvnF` |
| 7 | S4 | none | `OFBreakoutAcceptance` |
| 8 | S4 | F | `OFBreakoutAcceptanceF` |
| 9 | S5a | none | `OFVwapTrend` |
| 10 | S5a | F | `OFVwapTrendF` |
| 11 | S5b | none | `OFVwapReversion` |
| 12 | S5b | F | `OFVwapReversionF` |

**12 attempts is the whole budget.** Each runs on both symbols, at both
cost levels, and writes exactly one `full_cpcv` row. No variation beyond
this table may be run without a fresh written hypothesis, and the
20-variation cap and the 3-consecutive-failure stop both continue to
bind. Anything computed after these 12 and not listed here is labelled
**post hoc** in the report and in `trials.log` notes.

---

## 9. How "no look-ahead" is proved

Not by inspection. By **prefix invariance**: for any bar `k`, a feature
computed on `bars[:k+1]` must equal, at row `k`, the same feature
computed on the whole series. A feature that peeks forward — a centred
window, a negative shift, an unconfirmed pivot, a back-filled level —
changes when the future is truncated away, so one check covers every
shape at once. `data.orderflow.assert_prefix_invariant` implements it and
`data/tests/test_orderflow_causality.py` runs it against every tool in
§3.

**The check is proved able to fail.** Three tests plant a known
look-ahead — a one-bar forward shift, a centred moving average, and the
naive swing detector that reports a pivot on the bar it occurred — and
assert that the harness goes red on each. A check that cannot fail is
worse than no check, because it certifies the gap it was meant to catch.

**Cut-point density is part of the check's power.** Measured while
building this suite: with only six cut points the planted
centred-rolling pivot bug slipped through, because that bug only shows at
a cut `k` when a pivot centre falls in `(k−w, k]` — about 45 % of cuts for
an 11-bar window, so six cuts miss it roughly 3 % of the time, and they
did. The suite now uses 48 evenly-spread cuts, which drops the per-suite
miss probability for that class of bug below 10⁻¹².

---

## 10. Portability to CME micro futures

Nothing in §3 or §7 reads a dollar amount, a crypto-specific session, or
a perpetual-specific feature, with one exception: **funding**, which does
not exist on a dated future. Porting therefore means:

1. Replace `TICK_SIZE` and the fee schedule in `data/orderflow_costs.py`
   with the CME contract's tick and the venue's commission.
2. Set the funding series to empty — the cost term drops out.
3. Replace the session bounds in §2 with the contract's own
   RTH / ETH boundaries, and accept that the UTC-day profile becomes the
   **trading-day** profile (CME's day starts 22:00 UTC, not 00:00).
4. Everything else — the profile construction, the value-area algorithm,
   the node definitions, the swing confirmation lag, the FVG and
   order-block rules, the acceptance share, the VWAP sigma bands, the
   ATR-denominated stops and targets, filter F — runs unchanged.

Point 3 is the only part of this spec that is genuinely crypto-shaped.
It is called out here so that a later port does not silently keep a
00:00-UTC day on an instrument whose day begins at 22:00.
