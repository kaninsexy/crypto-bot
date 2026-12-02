# Replication list — committed 2026-11-29, BEFORE any re-run

**This file is the pre-registration for STAGE 1 of the 2026-11-29 crypto
research megaloop.** It is committed before a single row is re-run, so the
candidate set cannot be adjusted after seeing an outcome.

## Selection rule, applied mechanically

Every `strategy_id` whose **latest non-superseded `full_cpcv` row** has a
dev Sharpe **>= 1.0** and which has **no `final_gate` row**.

Applied to `backtest/trials.log` at HEAD `2adc612` (72 rows, 70
`full_cpcv` + 2 `final_gate`). The two strategies that already hold a
`final_gate` row — `FundingRateHarvest_BTC` and `AttentionMomentum` — are
excluded by the rule, because their holdout has already been read once and
the single-access invariant permits no second read, ever.

**Result: exactly 2 candidates.**

| # | strategy_id | family | dev Sharpe | n_trades | row date | variation_id |
|---|---|---|---|---|---|---|
| R1 | `CryptoDualMomentum` | cs-momentum-rotation | **+1.9006** | **15** | 2026-05-08 | `tsmom-filter-cs-rotation` |
| R2 | `CrossSectionalFundingRateCarry` | carry | **+1.0964** | 846 | 2026-05-08 | `cs-funding-rate-carry-v1` |

---

## R1 — CryptoDualMomentum

**Substrate.** 10-symbol crypto basket at 1D (BTC, ETH, SOL, BNB, XRP,
ADA, AVAX, DOT, LINK, LTC). Trial-queue id `sq-032`.

**Hypothesis of record** (`research/crypto-dual-momentum-literature.md`).
Cross-sectional rotation conditioned on a market-wide time-series momentum
filter. The TSMOM filter is the absolute-momentum leg: BTC/USDT close >
200-day SMA must hold for any position to be taken; when it is off the
strategy liquidates and stays flat. When on, rank the 10 symbols by prior
180-day return and long the top 2 equal-weight, holding 30 days before
re-ranking. Long-only — Han et al. (2024) document that crypto losers tend
to rebound and punish shorts.

**Sources.**
- Han, C.; Kang, B.; Ryu, J. (2024). *Time-Series and Cross-Sectional
  Momentum in the Cryptocurrency Market: A Comprehensive Analysis under
  Realistic Assumptions.* SSRN. TSMOM remains strong after realistic
  costs; cross-sectional momentum alone is weak; long-only winners
  dominate long-short.
- Borgards, O. (2021). *Dynamic time series momentum of
  cryptocurrencies.* North American Journal of Economics and Finance.
  Dynamic TSMOM outperforms buy-and-hold on risk-adjusted terms.
- Huang, Z.-C.; Sangiorgi, I.; Urquhart, A. (2024). *Cryptocurrency
  Volume-Weighted Time Series Momentum.* SSRN.

**Stated in advance: this design is expected to fail the economic gate on
trade count.** Its recorded row has **15 trades** against the gate's
200-trade floor. A 30-day hold on a 2-of-10 rotation over a ~4-year dev
window cannot produce 200 closed trades; the arithmetic is fixed by the
design, not by the market. So R1's re-run is expected to retire for a
SAMPLE-SIZE reason, and that is a different finding from "the edge is not
there" — the Phase 4.F distinction between *untestable* and *killed*. It
is recorded here, before the run, so the outcome cannot later be presented
as evidence about momentum.

---

## R2 — CrossSectionalFundingRateCarry

**Substrate.** 7-symbol perp basket at 1D (BTC, ETH, SOL, BNB, XRP, ADA,
AVAX).

**Hypothesis of record**
(`research/cross-sectional-funding-rate-carry-literature.md`). Sort
perpetual futures cross-sectionally on their funding rates and hold the
carry-favourable side; the short leg is dropped per Han et al. (2024).

**Sources.**
- Bianchi, D.; Babiak, M.; Ciner, C. (2022). *Carry trades in
  cryptocurrency markets.* Journal of International Financial Markets,
  Institutions and Money. A dollar-neutral strategy sorting perpetual
  futures on funding rates yields monthly alphas of 2.19% and an
  annualised Sharpe of 1.34.
- Abedifar, P.; Fica, O.; Imbierowicz, B. (2023). *Taming the Basis: A
  Cross-Sectional Perspective on Cryptocurrency Carry.* SSRN. Long low-
  basis / short high-basis generates up to 2.5% per week, unexplained by
  common risk factors.
- ryanczm (2024). *Crypto Stat Arb.*
  <https://github.com/ryanczm/Crypto-Stat-Arb>. Practitioner
  cross-sectional stat-arb on perps with an explicit funding-derived carry
  factor.
- Han, C.; Kang, B.; Ryu, J. (2024), as above — justifies dropping the
  short leg.

**846 trades**, so R2 clears the trade floor comfortably and its result
will be a real measurement either way.

---

## What the re-run does, and what it costs

Each candidate is re-run **ONCE**, with the **same parameters**, through
`backtest.trial_gates.apply_trial_gates`, writing a **new `full_cpcv`
row** tagged `replication-2026-11-29` in its notes.

**This honestly increases N.** A replication is a new statistical test, so
it enters the multiple-testing count for its family and raises the bar for
everything that follows. `cs-momentum-rotation` goes from N_family 8 to 9
and `carry` from 5 to 6, with the per-family BK-0001 allowance applied on
top. Re-running was authorised knowing this; the alternative — treating a
2026-05 row as if it still stood under a gate that has since changed
twice — would be the dishonest option.

**The gate these rows face is not the gate they originally passed.** The
2026-05 rows were scored under:
- the pre-BK-0022 DSR null (realized family cross-trial variance), and
- no economic gate at all beyond the verdict tree.

They now face DSR v3 (sampling variance + Newey-West HAC, per-family N
allowance) **and** economic gate v2 (net profit, PF >= 1.2, >= 200 trades,
drawdown <= 50%, net Sharpe >= 0.5 at 1x and > 0 at 2x, and beating BTC
buy-and-hold on Sharpe or Calmar). A row that looked positive in May is
not thereby expected to survive, and this file does not predict that it
will.

## Promotion rule (locked)

A re-run row goes to `final_gate` — **one** holdout read, through
`backtest/holdout.py`, never a second — only if it passes **all** of:

1. DSR v3 >= 0.95;
2. economic gate v2, every criterion decided and true (including the
   benchmark; the gate fails closed on an undecided criterion);
3. a White Reality Check across this stage's candidates.

With only 2 candidates the Reality Check is weak by construction — the
maximum of 2 is close to the maximum of 1 — so it is reported with its
candidate count beside it and is not treated as strong evidence either
way. That limitation is stated here rather than discovered later.

## What would make this stage wrong

- **Reading a candidate's holdout without passing dev.** The holdout is
  single-access; spending it on a design that failed dev destroys the one
  read that mattered.
- **Re-running with changed parameters.** That would be a new variation,
  not a replication, and would need its own written hypothesis.
- **Treating R1's expected trade-count failure as evidence about
  momentum.** It is evidence about the design's trade cadence against a
  200-trade floor.
- **Reading the 2-candidate Reality Check as meaningful power.**

---

# OUTCOME — appended 2026-11-29 AFTER the run

The pre-registration above is unchanged. This section records what
happened.

| # | strategy_id | SR then (2026-05) | SR now | n_trades | DSR v3 | economic | verdict |
|---|---|---|---|---|---|---|---|
| R1 | `CryptoDualMomentum` | +1.9006 | **+0.4061** | 18 (headline) | — CPCVError | not reached | **retire** |
| R2 | `CrossSectionalFundingRateCarry` | +1.0964 | **+0.5141** | 579 | **0.1764** | fail (profit factor) | **retire** |

**Both retire. Neither reached `final_gate`, so NO holdout was read.**

## R1 — retired for a SAMPLE-SIZE reason, exactly as pre-registered

`CPCVError: more than 50% of blocks have insufficient trades; CPCV
unreliable (valid 0/6 blocks)`. The headline run produced **18 trades**
over 1,581 daily bars. A retire row was written through the sentinel
handler per `.claude/rules/backtest.md` (verdict retire, sr=nan,
n_trades=0, the error in the notes).

This is the Phase 4.F *untestable rather than killed* outcome, and the
pre-registration said so before the run. It is **not** evidence about
momentum.

## R2 — a real measurement, and it fails

579 trades, so this one is genuinely tested. Net profit was **positive**
(+$13,742 on a $10k notional base) but:

- **profit factor below 1.2** — the criterion it failed;
- **max drawdown 48.2%**, inside the new 50% cap but only just;
- **DSR v3 = 0.1764** against the 0.95 bar, at N_used 10 with an LRV
  ratio of 1.327 — i.e. its per-bar returns carry enough positive serial
  correlation that the HAC correction raised its own bar by ~15%.

## THE CONFOUND, and why it cannot be decomposed

**Neither Sharpe is comparable to its 2026-05 value, because the dev
window changed between them.** `backtest/holdout_access.log` records a
`regenerated=true` event on **2026-06-11** for both strategies moving
`holdout_start` **earlier**, from 2025-09-22 to 2025-05-01. The dev window
is therefore **~4.7 months shorter** than the window the original rows
were computed on.

So the drop from +1.90 to +0.41 and from +1.10 to +0.51 has at least two
candidate causes — a shorter dev window, and whatever the removed
2025-05 → 2025-09 period contributed — and **this stage cannot separate
them.** Measuring the designs on the old, longer window would mean
reading 2025-05 → 2025-09, which is now **holdout**, and that is a
tripwire. The decomposition is therefore not merely unperformed; it is
**unavailable** without destroying the holdout for both designs.

What can be said without reading anything: under the **current** manifest
window and the **current** gate, neither design passes. That is the
question STAGE 1 was asked, and it is answered.

## Methodological finding

A replication run after a manifest regeneration is **not** a replication
on the same data, and nothing in the harness flags that. The trial row
carries `split_holdout_start`, so the change is *recoverable* from the
log — but only if someone thinks to compare it, and neither the verdict
tree nor the trial writer does. Recorded as **BK-0025**.

## Reality Check

Not run: only one candidate produced a usable return series (R1 raised
CPCVError before any block returns existed), and the check needs at least
two. The pre-registration already recorded that a 2-candidate Reality
Check would be weak by construction; with one it is undefined.
