# BK-0022 — the DSR eq.7 variance scaling

Investigation, 2026-11-29. Read-only: **no gate was changed.**
Owner call, per `.claude/rules/backtest.md` ("Modifying the validation
harness" → consult the human).

---

## 0. A correction I owe first

The order-flow lab's pre-registration and report state that DSR ≥ 0.95
required a dev annualised Sharpe of **6.00**. **That number is wrong.**

`scripts/orderflow_power_preflight.py` projected the bar to the end of
the batch by holding `V[{SR_n}]` fixed at 6.41 while letting `N` grow
from 4 to 28. But `V` is **recomputed from every family row on every
call**, so adding 24 tightly-clustered Sharpes (−1.76 to −3.39) pulled
the family variance *down* as the batch ran. The bar fell instead of
rising.

What each trial actually faced, reconstructed from `trials.log` in
append order:

| trial | N faced | V faced | bar | observed SR | margin |
|---|---|---|---|---|---|
| 1 `OFSweepReclaim_BTC` | 5 | 6.41 | **3.84** | −2.79 | −6.63 |
| 6 `OFFvgLvn_ETH` | 10 | 3.72 | 3.86 | −2.11 | −5.97 |
| 12 `OFOrderBlockHvnF_ETH` | 16 | 2.43 | 3.63 | −2.00 | −5.63 |
| 18 `OFVwapTrend_ETH` | 22 | 1.78 | 3.41 | −1.88 | −5.29 |
| 24 `OFVwapReversionF_ETH` | 28 | 1.47 | **3.30** | −3.18 | −6.48 |

So the bar ran **3.84 → 3.30**, never 6.00.

**The lab's conclusion is unaffected** — every observed Sharpe missed by
5.1 to 6.8, and gross PnL was negative in all 24 cases, so no
calibration of this term could have changed a single verdict. But the
published figure was wrong and the corrected one is less dramatic. The
*next* design in this family faces **3.28**.

---

## 1. What the code does

`backtest/families.py::family_sharpe_stats`:

```python
mean = sum(sharpes) / n
var  = sum((s - mean) ** 2 for s in sharpes) / n   # population variance
```

over every non-superseded `full_cpcv` / `final_gate` row with a finite
Sharpe in the strategy's **family**. `backtest/dsr.py` then scales BLP
eq. 7 by `sqrt(var)`:

```python
sr_zero_ann = math.sqrt(sr_var_trials) * gumbel(n_trials)
```

`V < 2 finite rows` falls back to `_FALLBACK_SR_VAR = 1.0`.

---

## 2. The defect, stated precisely

BLP eq. 7 estimates **E[max of N Sharpe estimates under the null of no
skill]**. Its variance term is the variance of the Sharpe **estimator**
— i.e. sampling noise — because the null is that every trial has a true
Sharpe of zero and differs only by estimation error.

The realized variance of observed trial Sharpes estimates something
else:

```
Var(observed SR) = Var(true SR across strategies) + Var(sampling error)
                   \_________ heterogeneity ______/   \__ what eq.7 wants __/
```

BLP's prescription (use the observed trial dispersion) is sound **in
their setting**, where the N trials are variations of *one* strategy
over a parameter grid, so the heterogeneity term is near zero and the
dispersion really is selection noise.

A crypto-bot **family** is not that. `microstructure-orderflow` groups
seven Phase 4.E designs and twelve order-flow-lab designs — different
mechanisms, different timeframes, different cost exposure, genuinely
different expected Sharpes. So the first term dominates and the gate
inherits it.

Measured: theoretical sampling variance of an annualised Sharpe over the
4-year 15-minute dev window is `bars_per_year / (T−1)` = **0.250**. The
family's realized `V` is **1.427** — about 5.7× too large, so the
Sharpe-scale bar is about 2.4× too strict. (At the batch's start, V was
6.41, i.e. 26× too large.)

The `sqrt(bpy/(T−1))` formula is not imported from outside: it is the
**same SE the 2026-06 recalibration audit uses**, which quotes
"SE = sqrt(bpy/(T−1)) ≈ 0.63–0.65" for its own S2 computation. The gate
therefore already uses one variance notion in its audit and a different,
much larger one in its runtime path.

---

## 3. Two perverse consequences

**3.1 The bar is harshest when the evidence is thinnest.** A family's V
is estimated from few rows early on, so a couple of extreme results set
a bar that then *relaxes* as more trials accumulate and V regresses
toward the within-family dispersion. Trial 1 of the lab faced 3.84;
trial 24 faced 3.30; trial 25 would face 3.28. The gate is strictest
exactly when least is known, which is backwards.

**3.2 Failing badly raises the bar for everyone after you.** Four Phase
4.E trials at −0.87, −4.73, −7.75, −2.87 produced V = 6.41 purely
through the *spread* of their failures. A family where everything failed
mildly (say −0.3 each) would have had V ≈ 0 and therefore **no haircut
at all**. The 2026-06 audit already flagged that mirror case in its own
words — "Single-member clusters (seasonality, micro/flow, other) have
V = 0 ⇒ sr_zero = 0 — the corrected gate is degenerate there by
construction" — and patched it with the V = 1.0 fallback. This
investigation is the same defect at the other end of the range, and the
fallback does not reach it.

---

## 4. Scope — this is repo-wide, not microstructure-only

Required dev annualised Sharpe for DSR ≥ 0.95, per family, on a 4-year
15-minute window:

| family | N | V[SR] | bar as-configured | bar at theory V = 0.25 |
|---|---|---|---|---|
| `microstructure-orderflow` | 28 | 1.427 | **3.28** | 1.85 |
| `reversal` | 8 | 1.386 | 2.61 | 1.78 |
| `carry` | 4 | 2.085 | 2.54 | 1.58 |
| `sentiment-attention` | 5 | 1.217 | 2.26 | 1.64 |
| `cs-momentum-rotation` | 7 | 0.191 | 1.46 | 1.75 |
| `trend-tsmom` | 2 | 0.248 | 1.25 | 1.36 |
| `microstructure-flow` | 1 | 1.0 (fallback) | 1.34 | 1.15 |
| `seasonality` | 1 | 1.0 (fallback) | 1.34 | 1.15 |

Note `cs-momentum-rotation` and `trend-tsmom`: their realized V is
*below* the theoretical sampling variance, so for them the current
scaling is **more lenient** than theory. The bias is not one-directional
— it is simply noisy, because V is estimated from 2–8 numbers.

**The decisive comparison.** The highest dev Sharpe this project has
ever recorded in `trials.log` is **+2.899** (`FundingRateHarvest_BTC`),
followed by +2.106 (`AttentionMomentum`). The as-configured bar for the
next `microstructure-orderflow` design is **3.28** — above anything the
project has ever produced in any family. Nothing in this repository's
history would pass that gate.

---

## 5. Options, with numbers

Bar for the next `microstructure-orderflow` design (N = 29, 4-year
15-minute dev window):

| option | V | bar | assessment |
|---|---|---|---|
| **(b) keep as-is** | 1.427 | **3.28** | No code change. Keeps both perverse properties in §3, and sets a bar above the project's best-ever result. |
| **(c) cap V at the existing 1.0 fallback** | 1.000 | **2.88** | One-line change, reuses a constant already in the file. But 1.0 is arbitrary — it was chosen as a *conservative floor*, and reusing it as a ceiling is numerology, not theory. |
| **(d) V about zero instead of the mean** | 7.49 | ~6.6 | Strictly worse. Rejected. |
| **(e) V over variations of ONE strategy_id** | 1.000 (falls back) | **2.88** | Closest to BLP's actual setting. But this repo runs ~1 variation per strategy, so it degenerates to the fallback and does no work. |
| **(a) theory: V = bars_per_year/(T−1)** | 0.250 | **1.85** | Per-trial, not per-family: immune to family composition, not degenerate at N = 1, no perverse ordering, and already the SE the 2026-06 audit uses. **Loosens the gate**, which is why it is the owner's call. |

### Recommendation

**Option (a)**, going forward only, with three conditions:

1. **Not retroactive.** `trials.log` is append-only and the 2026-06
   audit already did a v2 reconciliation; re-verdicting old rows would
   invalidate that record. Any change applies to new trials.
2. **Keep N per-family.** The multiple-testing *count* is genuinely
   family-wide and should stay as it is. Only the variance term changes.
3. **Re-check the loosening deliberately.** Option (a) takes the bar
   from 3.28 to 1.85, which would have let `FundingRateHarvest_BTC`
   (+2.899) and `AttentionMomentum` (+2.106) clear this term. Both were
   retired on *other* grounds (holdout and S3 respectively), so this is
   not a hidden revival — but it should be confirmed rather than
   assumed, because a gate that admits more candidates is the direction
   that risks real money.

### What I am not recommending

Changing the gate to make the order-flow lab passable. It is not
passable on any of these options: its Sharpes are ≈ −2 and its gross PnL
is negative in all 24 cases. This investigation exists because the term
will bind on the *next* design, not to revisit the last one.

---

## 6. Why this is the owner's call and not mine

`backtest/dsr.py` and `backtest/families.py` are Tier 2 schema-stable:
contract-preserving bug fixes are agent-autonomous, contract changes are
not. The variance term is not a bug in the implementation — it computes
exactly what the 2026-06 work order specified — so changing it is a
change to the validation contract, which `.claude/rules/backtest.md`
reserves to the human. CLAUDE.md's "empirically calibrate thresholds"
carve-out covers tuning a cutoff, not re-specifying the null.

Mandate F says design choices are agent calls when the evidence answers
them. The evidence here answers *what the defect is* and *what the
options cost*. It does not answer how much false-positive risk the owner
wants to carry, and that is the actual decision.

---

## 7. Reproduce

```powershell
python scripts/orderflow_power_preflight.py
```

Per-family table and the bar trajectory: the two analysis snippets are
recorded in this document's §4 and §0 and were run against
`backtest/trials.log` at commit `b783130`.

`scripts/orderflow_power_preflight.py` is corrected in the same commit
as this document: it now reports the bar for the **next** trial
(N + 1 at the current V), and states explicitly that projecting to
N + k at fixed V is invalid because V is re-estimated on every call.
That projection error is what produced the 6.00 figure in §0.
