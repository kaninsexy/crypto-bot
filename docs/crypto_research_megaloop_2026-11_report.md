# Crypto research megaloop 2026-11-29 — report

Run 2026-11-29 → 2026-12-02. Stages 0–6 complete. Commits `2adc612`,
`ce65b2b`, `ed7604d`, `45cd094`, `303e7ed`, `008e3d0`.

**No holdout was read at any stage.** `backtest/holdout_access.log` holds
four entries for these designs and all four are Stage 2 manifest-append
provenance records (`caller: megaloop2026_11.manifest_add`,
`regenerated: false`), not reads.

**Design labels — as in `backtest/trials.log`** (added 2026-12-03; the
numbered findings in Part 1 are NOT design numbers, and a handoff that read
finding 3 as "D3" and finding 4 as "D4" swapped two designs):

| label | strategy_id | variation_id | trial_id | trades |
|---|---|---|---|---|
| **D1** | TrendEnsembleDonchian | `megaloop-d1-trend-ensemble-donchian-v1` | `eb66b564…` | 949 |
| **D2** | BTCETHDonchian20 | `megaloop-d2-btceth-donchian20-v1` | `17f23b0a…` | 58 |
| **D3** | BTCETHDonchian20_NegFunding | `megaloop-d3-btceth-donchian20-negfunding-v1` | `959564db…` | 58 |
| **D4** | NewListingShort | `megaloop-d4-new-listing-short-v1` | `bcab25a3…` | 203 |

---

## Part 1 — In plain English

### What we set out to do

Test six things on Binance's public perpetual-futures archive: two old
results we had on the books, and four new trading ideas. Decide each one
against rules written down *before* looking at the answer.

### What happened

**Nothing passed.** Six designs tested, six retired. But the six failed in
four genuinely different ways, and the differences are the whole content of
this report.

**1. Two old results did not reproduce — and we found out why.**

We re-ran two strategies that had previously looked good. Both came back
roughly half as strong. The obvious conclusion would be that the original
results were noise.

That conclusion would be wrong, or at least unprovable. Digging into the
access log, the data window itself had been **changed underneath them** in
June 2026 — the boundary between "data we're allowed to look at" and "data
we're saving for the final exam" moved about four and a half months
earlier. So the re-run measured a shorter, different period than the
original did. The two numbers were never comparable.

Worse: we *cannot* fix this. Measuring the old window means looking at data
now reserved for the final exam, which would destroy the one honest test we
have left for those strategies. So the question is closed permanently. Not
answered — closed.

Nothing in our tooling noticed. Two numbers for the same strategy sat in
the records looking directly comparable, and the system that averages them
together to judge *new* strategies was quietly averaging apples and
oranges. That is now logged as a known defect.

**2. Two trend-following designs made good money and still failed** (D2
BTCETHDonchian20 and D3 BTCETHDonchian20_NegFunding).

A plain 20-day breakout rule on Bitcoin and Ethereum returned **+218%**
over four years, with a Sharpe ratio of about 1.10 that survived doubling
all trading costs. The version with a funding-rate tweak did slightly
better, **+230%**.

They failed anyway, because they only traded **58 times in four years**,
and our rules require at least 200 trades before we will believe a result.

This is the single most important finding in the batch, and the easiest one
to misread. **It is not evidence that trend-following doesn't work.** It is
evidence that *we cannot tell* — 58 trades is too few to distinguish skill
from luck, no matter how good the number looks. Two coins and one rule
simply do not generate enough independent events in four years.

We said this would probably happen before we ran it. The pre-registered
document for these two designs names "fewer than 200 trades" as the most
likely failure mode, in advance. That is the only reason we can report it
as a fact about sample size rather than argue about it after the fact.

**3. One design made money for a reason that wasn't the reason** (D4
NewListingShort — not D3).

The "short new listings" idea: new coins get listed amid hype, then fade,
so bet against them. It made a small profit — and when we broke the profit
down, **the price moves lost money** (−$498). The profit came entirely from
**funding payments** (+$817), a fee that shorts collect for holding the
position. Double the trading costs and the whole thing goes negative.

So the hypothesis was refuted even though the bottom line was positive. New
listings did not fade. We got paid to wait, and that is a different trade
with different risks than the one we set out to test.

It also turned out to be a lottery. The five best trades made $1,640 while
the strategy's *total* trade profit was $62 — meaning everything else lost
about $1,578. That edge rests on a handful of coins collapsing, which is
not a strategy, it is a bet on rug-pulls.

**4. One design was honest and just too small** (D1 TrendEnsembleDonchian —
not D4).

A broad ensemble — 20 coins, 9 different trend speeds, 949 trades across 64
symbols and 36 months — produced a genuine, well-diversified, positive
edge. Its five best trades were only 21% of profits, which is exactly what
a healthy diversified strategy looks like.

It was simply too small. Sharpe +0.46 where we needed +1.64.

### Two things we nearly got wrong

**The fake new listings.** The data folder held 986 price files where the
universe has 923 coins. The 63 extras included **quarterly expiring futures
contracts** — not perpetual contracts at all. Each one looks exactly like a
brand-new listing on the day it starts, and its price mechanically drifts
toward the spot price as expiry nears. Shorting those is close to free
money and has nothing to do with new-listing hype.

Had we built the universe by simply reading the folder, the new-listing
strategy would have "worked", and it would have been measuring the expiry
mechanics of futures contracts. We caught it only because 986 ≠ 923 and
somebody checked instead of rounding off.

**The filter that blinded itself.** One design (D1) requires a coin to have at
least a year of history. Our validation method chops the four years into
ten chunks of about five months each — inside which *no coin* can have a
year of history. So the design selected nothing, traded nothing, and would
have been recorded as "untestable, too few trades". The record would have
said something true-sounding and completely wrong: the problem was not the
market, it was that our own filter could not see past the chunk boundary.
There was no warning anywhere.

### What we would say to someone deciding what to do next

One question is worth asking, and it is narrow: **the 20-day breakout rule
made real money but on too few trades — does it hold up when run on enough
coins to generate 200+ trades?**

That is a new test and needs its own justification before it runs. It is
not a re-run of what we just did, and this batch does not authorize it.

Everything else in the batch is finished. The new-listing idea is refuted
on its own terms. The broad ensemble works but too weakly. And one
structural thing needs a decision: **a strategy of this type cannot
currently be deployed even to paper trading** — the live system can only
handle one coin at a time per strategy, while all four of these designs
hold a whole book of positions. Nothing was blocked by this today, because
nothing passed. It would block the next thing that does.

---

## Part 2 — Technical record

### Stage 0 — gate defects fixed

Commit `2adc612`. Four defects were named in the start prompt; the first
turned out worse than described.

**0a — `all_pass` was computed over DECIDED criteria only.** A trial run
without a benchmark reported a pass on a criterion it had never applied.
Now fails closed: an undecided criterion is a failure.

**0b — the gate was assembled per script.** One trial script called
`dsr_from_cpcv_result`, another `compute_verdict`, a third applied economic
thresholds from its own constants, and whether the per-bar return series
got persisted depended on whether that script happened to pass
`per_bar_returns=`. `backtest/trial_gates.py::apply_trial_gates` is now the
one entry point, applying DSR v3, economic gate v2, the BTC benchmark, the
series persistence check and `median_hold_bars` together, raising
`PreflightError` on a missing input *before* computing any statistic.

**0c — `runner.py` never measured a 2× Sharpe**, which the economic gate
requires. Added.

**0d — "trial script" is now defined as "writes a `trials.log` row"**, a
definition that cannot be dodged by naming. `GRANDFATHERED_TRIAL_SCRIPTS`
lists the 49 pre-existing ones.

**Unplanned finding:** `gate_config` held its own copy of the per-bar
returns directory while `per_bar_store` owned the real one — the same
two-sources-of-truth pattern as BK-0023. `per_bar_returns_dir()` now
resolves from the store at call time.

### Stage 1 — replication

Commits `ce65b2b` (pre-registration), `ed7604d` (results).

| | SR recorded | SR replicated | outcome |
|---|---|---|---|
| CryptoDualMomentum | +1.9006 | +0.4061 | CPCVError, 0/6 valid blocks, 18 trades |
| CrossSectionalFundingRateCarry | +1.0964 | +0.5141 | 579 trades, DSR 0.1764, PF < 1.2 |

**The windows moved.** `holdout_access.log` records a `regenerated=true`
event on 2026-06-11 moving both strategies' `holdout_start` from
2025-09-22 to 2025-05-01 — dev is ~4.7 months shorter than the window the
original rows used. The halved Sharpes are confounded by that, and the
decomposition is **unavailable**, because measuring the original window
means reading what is now holdout.

Recorded as **BK-0025**. The row carries `split_holdout_start`, so the
change is *recoverable* from the log — but nothing compares it. Neither
`verdict.py` nor `trials.py` notices that a new row for a strategy was
computed on a different window from the previous one, and
`families.family_sharpe_stats` pools their Sharpes into one V[SR] on
exactly that assumption.

### Stage 2 — pre-registration

Commit `45cd094`. Four literature files with locked §3 rules and a §7
"what would make this wrong"; four manifest entries **appended** (the 78
existing entries proven byte-identical afterwards, 82 total); the
`listing-short` category added to `families._VALID_FAMILIES` and, at
Stage 6, to `docs/MASTER_PLAN.md` as Phase 4.G.

Pre-flight bars, computed and committed before any run:

| family | N_family | N_used | required dev SR (lrv 1.0 / 1.3) |
|---|---|---|---|
| `trend-tsmom` (D1-D3) | 3 | 11 | **1.64** / **1.87** |
| `listing-short` (D4) | 1 | 2 | **1.08** / **1.24** |

Against the project's best-ever dev Sharpe of +2.899 these are reachable,
unlike the order-flow lab's 3.3–3.8. So a DSR failure here carries
information.

Four things stated in advance, all of which came true: D2/D3 would
probably fail on trade count; D4's new family gives it the easiest bar in
the batch and a D4 pass must be read with that caveat; D3's overlay rests
on six *clustered* episodes; D4's citations measure token-from-TGE, not
perp-from-listing.

**Unlock-calendar data check** (`docs/data_check_token_unlock_calendar_2026-11.md`):
no free source with usable historical depth. The blocker is not
awkwardness — the as-of-date event history does not exist free, and
rebuilding it from later-published schedules would be a look-ahead. No
HUMAN NEEDED raised, because D4 trades the free-data version of the same
economics, so the purchase decision could wait on D4's result. (It now
has one: D4's mechanism was refuted, so paying for unlock data is
unlikely to rescue the variant.)

### Stage 3 — substrate verification

Commit `303e7ed`. `docs/stage3_data_verification_2026-12-02.md`.

923 USDT perps, all 923 with data, 0 errors; bar counts 3 / 544 / 2,496.
Dev fully covered: 265 symbols with a bar before 2024-01-01, 256 with
≥365 bars. **31 symbols' data stops before 2026-10** — delisted, archive
retained — including LUNAUSDT and ANCUSDT, both ending 2022-05-13.

Two facts the pre-registrations did not have, both recorded before any
return was computed:

- **BK-0026:** the manifest declares holdout to 2026-12-01; the archive's
  last daily bar is **2026-10-31** (2026-11 monthly zip: HTTP 404;
  2026-10: 200). The entries were **not** edited — a tripwire, and the
  window was not chosen to fit a result. The realised window is restated
  wherever a holdout number appears.
- **Left-censoring guard:** the archive starts 2020-01 and Binance UM
  launched 2019-09, so 11 symbols show the archive boundary as their first
  bar. D4 now requires first bar ≥ 2020-02-01. This *enforces* D4 §7's
  first bullet rather than relaxing §3.

### Stage 3 — trials

Commit `008e3d0`. `trials.log` 75 → 79 rows, one per design, no
duplicates. Engine `backtest/engine_cs.py` via the new
`backtest/cpcv_cs.py`; `leverage=1.0` so the engine's liquidation check
cannot pre-empt a pre-registered exit.

| design | n | SR 1x | SR 2x | DSR | N→N_used | lrv | economic | verdict |
|---|---|---|---|---|---|---|---|---|
| D1 TrendEnsembleDonchian | 949 | +0.4563 | +0.4298 | 0.2116 | 3→11 | 1.000 | fail | retire |
| D2 BTCETHDonchian20 | 58 | +1.1039 | +1.0813 | CPCVError | — | — | n/a | retire |
| D3 ..._NegFunding | 58 | +1.1188 | +1.0959 | CPCVError | — | — | n/a | retire |
| D4 NewListingShort | 203 | +0.1188 | +0.0996 | 0.3886 | 1→2 | 1.000 | fail | retire |

Economic-gate failures: D1 `net_sharpe_1x_ok`, `beats_benchmark`;
D4 `profit_factor_ok`, `net_sharpe_1x_ok`, `beats_benchmark`.
D2/D3: `CPCVError: more than 50% of blocks have fewer than 5 trades
(valid 1/10)`.

**Gross-vs-net decomposition** (1× costs, $10,000 initial):

| design | net | price PnL | funding PnL | fees | max DD |
|---|---|---|---|---|---|
| D1 | +980.11 | +1,499.56 | −459.36 | 60.10 | 13.3% |
| D2 | +21,843.56 | +28,680.59 | −6,234.82 | 602.21 | 30.9% |
| D3 | +22,974.97 | +29,989.30 | −6,371.27 | 643.06 | 31.5% |
| D4 | +144.83 | **−498.49** | **+817.01** | 173.69 | 27.6% |

D4's sign pattern is the finding: the pre-registered mechanism is
price decay, and price PnL is negative. The profit is funding carry, and
at 2× costs net is **−11.92**.

**§7 diagnostics, as each literature file required:**

- D1: top-5 share **21.0%** of total trade PnL; 36 active months; 64
  symbols traded of 265 eligible; 2 forced closes (delisting); 0
  liquidations.
- D4: top-5 PnL **+1,639.69** against total trade PnL **+62.03** — a
  ratio of 26.4×, far past the "roughly half" §7 set as the
  concentration limit; 43 entry months; 11 symbols excluded by the
  left-censoring guard; **2 liquidations** despite `leverage=1.0`, i.e.
  two listings gapped from under +50% to past +98% in a single bar, so
  the pre-registered stop could not be honoured. That is a real property
  of shorting new listings, not an accounting artefact.
- D3 vs D2: +0.0149 Sharpe, +1,131 net. The overlay helped, marginally.

**Reality Check**, both bases reported:

| basis | candidates | V observed | p | null p90 / p95 / p99 |
|---|---|---|---|---|
| CPCV blocks (purged) | D1, D4 | 0.000706 | **0.7280** | 0.0118 / 0.0148 / 0.0200 |
| full window 1× | D1–D4 | 0.036216 | **0.0245** | 0.0231 / 0.0303 / 0.0427 |

The full-window basis exists because D2/D3 raised `CPCVError` and so have
no purged block series; without it the Reality Check covers two of four,
which the pre-registration did not ask for. Both are reported because
they answer different questions and the CPCV one is stricter.

**D3 is the best candidate on the full-window basis and clears the 5%
null.** It still retires. The gate is DSR **and** economic **and** Reality
Check, and D3 fails the first two — a Reality Check p-value is not a pass,
and nothing in this report should be read as one.

`scripts/megaloop_reality_check_2026_12.py` writes no `trials.log` row:
the four rows were already written and are immutable, and nothing in that
script tests a new hypothesis, chooses a parameter or changes a verdict.

### Stage 4 — final gate: nothing to gate

0 of 4 designs passed every dev criterion, so **0 holdout reads**. The
2024-01-01 → 2026-10-31 window remains virgin for all four designs, and
for the Binance UM substrate generally.

### Stage 5 — paper deploy: blocked structurally, recorded as BK-0029

No survivor, so nothing to deploy. But the prompt asks for an exact gap
list if the paper infrastructure could not run one, and it could not:

- `portfolio/manager.py:638` and `main.py:254` both reach a strategy
  through `slot.strategy.generate_signal(df)` — **one** symbol's frame in,
  **one** `Signal` with a BUY/SELL/HOLD action out.
- `target_weights`, the interface `engine_cs` defines and all four designs
  implement, appears **nowhere** outside `backtest/` and `strategies/`.
- Nor does a plural `generate_signals`, which `engine_multi`'s
  `TrendFollowingMultiStrategy` uses. **Both** multi-asset engines the
  project has built produce strategies that cannot be deployed.
- There is a partial route — `update_universe(symbol_df_map)` lets a
  cross-sectional strategy *see* other symbols while trading one — but it
  does not fit a book. D1 holds up to 180 concurrent legs across 64
  symbols; D4 holds 10 concurrent shorts; the portfolio model is one slot
  per symbol per strategy.

So the research vertical (prefetch → discovery → confirmation → holdout →
**paper deploy**) is broken at its last stage for every design built on
the perp substrate since Phase 4.F. Nothing was blocked today because
nothing passed. The next thing that passes would be stuck.

### Stage 6 — documents updated

- `docs/MASTER_PLAN.md` — Phase 4.G added and closed, with the one new
  category `listing-short`, outcome rows, and an explicit instruction that
  point 1 must not later be cited as a verdict on trend-following.
- `docs/bot_status.md` — batch rows.
- `docs/strategies.md` — per-design outcome subsections.
- `.memory/T2_semantic/backlog.jsonl` — BK-0025 … BK-0029.
- `.memory/T2_semantic/citations/` — 14 notes, one per parameter, each
  naming the literature file and section it was locked in. Three cover
  numbers that are **not** parameters (a float epsilon, hours per day, the
  8h funding-interval fallback), because the magic-number hook cannot tell
  a tolerance from a choice and silently exempting them would be worse
  than saying so.

### Harness built

| file | what it is |
|---|---|
| `backtest/trial_gates.py` | the one gate entry point (Stage 0) |
| `backtest/cpcv_cs.py` | **new.** The CPCV runner `engine_cs.py`'s docstring asked for in Phase 4.F. Until 2026-12-02 **no trial had ever run through `engine_cs`.** Blocks on a reference calendar, not the timestamp intersection — the intersection of 923 perps is empty, and even a 20-name basket's drifts with every delisting. |
| `strategies/megaloop_2026_12.py` | D1–D4, with a causal stepper that resets per CPCV block and raises `StepOrderError` on a skipped or out-of-order bar |
| `backtest/tests/test_megaloop_2026_12.py` | 31 tests |
| `scripts/run_megaloop_batch_2026_12.py` | the batch runner, with `--only` so a mid-batch failure cannot duplicate a landed row |
| `scripts/megaloop_reality_check_2026_12.py` | the all-four Reality Check |
| `scripts/prefetch_um_daily_universe.py` | the 923-symbol daily + funding prefetch, delisted included by design |

**The look-ahead proof.** Prefix invariance: replaying over `panel[:k]`
must reproduce the full replay's weights at bar `k-1` exactly. It is
general — it does not depend on guessing which rule might peek.

But D3 holds a full funding series and D4 a full high panel **out of
band**, which the engine never slices, so prefix invariance over the
closes alone cannot see a bad index there. The proof therefore truncates
those panels too. Two planted-bug companions prove both checks can go red:
a one-bar peek, and a D4 that reads tomorrow's high. A check that cannot
fail certifies the gap it was meant to catch.

### Gates

Every stage: `pytest backtest/tests data/tests` **664 passed, 6 skipped**;
`python eval/run_tier1.py` **133/133**. Commit hooks clean, including the
magic-number citation hook, which blocked the Stage 3 commit until all 32
flagged constants carried a `# CITATION:` key.

### Open items

| id | severity | what |
|---|---|---|
| BK-0025 | medium | a replication after a manifest regeneration is not a replication on the same data, and nothing flags it |
| BK-0026 | medium | a manifest can declare a holdout end later than the substrate's last published bar |
| BK-0027 | high | the kline cache holds quarterly delivery futures that a directory glob turns into fake new listings |
| BK-0028 | medium | a strategy filter longer than a CPCV block silently empties its universe; the row reads "untestable" |
| BK-0029 | high | no weight-based strategy can reach paper mode, so the research vertical is broken at its last stage |

**The one open research question**, stated narrowly: does the 20-day
Donchian breakout survive on a universe large enough to clear the
200-trade floor? New variation, fresh per-variation justification
required, not authorized by this batch.
