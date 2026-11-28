"""White's Reality Check over a stationary bootstrap.

Answers the question DSR does not: *given that twelve setups were tried,
is the BEST of them better than nothing?*

DSR (``backtest/dsr.py``) deflates ONE candidate's Sharpe for the number
of trials and for the return distribution's higher moments.  The Reality
Check tests the family jointly: it builds the null distribution of the
MAXIMUM performance across all candidates and asks where the observed
maximum sits in it.  The two are complementary, which is why the
order-flow lab's pre-registration requires both.

Method
------
White (2000), "A Reality Check for Data Snooping", with the resampling
done by the STATIONARY BOOTSTRAP of Politis & Romano (1994) rather than a
fixed-length block bootstrap.

Let ``f[k, t]`` be setup ``k``'s performance at period ``t`` relative to
the benchmark (here: its per-bar return, benchmark = flat / zero).  With
``T`` periods and ``N`` setups:

    V      = max_k  sqrt(T) * mean_t f[k, t]
    V*_b   = max_k  sqrt(T) * ( mean_t f*_b[k, t] - mean_t f[k, t] )
    p      = (1/B) * #{ b : V*_b > V }

The re-centring in ``V*`` is what imposes the null; without it the
bootstrap would reproduce the observed means and the p-value would be
meaningless.  **Every setup is resampled on the SAME index draw** per
replicate, which preserves the cross-sectional dependence between
setups — twelve setups on two correlated symbols are nowhere near
independent, and treating them as if they were is the error that
Phase 4.F's run 3 found at the episode level (clustered SEs collapsed a
t of 7.78 to 1.71).

The stationary bootstrap draws blocks whose length is geometric with
mean ``block_mean``, wrapping circularly.  Geometric lengths are what
make the resampled series stationary, which a fixed block length does
not; the practical consequence is that the p-value does not depend on an
arbitrary alignment of block boundaries.

``block_mean`` should be on the order of the dependence length of the
return series.  For an intraday strategy whose trades last tens of bars,
the holding period is the natural scale, and the lab pre-registers it
rather than choosing it after seeing the answer.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np


@dataclass(frozen=True)
class RealityCheckResult:
    """Outcome of one Reality Check.

    Attributes:
      p_value:        P(V* > V) under the re-centred null.  Small = the
                      best setup's performance is unlikely to be a
                      data-snooping artefact.
      v_observed:     sqrt(T) * max_k mean_t f[k, t].
      best_index:     Which setup attained the observed maximum.
      n_candidates:   N.
      n_periods:      T.
      n_bootstrap:    B.
      block_mean:     Mean geometric block length used.
      v_null_quantiles: 90/95/99th percentiles of the null V*.
    """
    p_value: float
    v_observed: float
    best_index: int
    n_candidates: int
    n_periods: int
    n_bootstrap: int
    block_mean: float
    v_null_quantiles: dict[str, float]


class RealityCheckError(ValueError):
    """Inputs cannot support a Reality Check."""


def stationary_bootstrap_indices(
    n: int, block_mean: float, rng: np.random.Generator
) -> np.ndarray:
    """One stationary-bootstrap index draw of length ``n``.

    Politis & Romano (1994): start at a uniformly random position; with
    probability ``1/block_mean`` jump to a new uniformly random position,
    otherwise advance by one, wrapping circularly.  Block lengths are
    therefore geometric with mean ``block_mean``.
    """
    if n <= 0:
        raise RealityCheckError("n must be positive")
    if block_mean < 1.0:
        raise RealityCheckError(f"block_mean must be >= 1; got {block_mean}")
    p = 1.0 / block_mean
    idx = np.empty(n, dtype=np.int64)
    cur = int(rng.integers(0, n))
    idx[0] = cur
    jumps = rng.random(n) < p
    starts = rng.integers(0, n, size=n)
    for t in range(1, n):
        cur = int(starts[t]) if jumps[t] else (cur + 1) % n
        idx[t] = cur
    return idx


def reality_check(
    performance: np.ndarray,
    *,
    block_mean: float,
    n_bootstrap: int = 2000,
    seed: int = 20261128,
) -> RealityCheckResult:
    """Run White's Reality Check on an ``(N, T)`` performance matrix.

    Args:
      performance: ``(N, T)`` array; row ``k`` is setup ``k``'s per-period
                   performance relative to the benchmark.  Rows must be
                   aligned on the same time axis — that alignment is what
                   preserves the cross-setup dependence.
      block_mean:  Mean geometric block length.  Pre-register it.
      n_bootstrap: B.
      seed:        Fixed so the p-value is reproducible.  A Reality Check
                   whose answer moves between runs is not a gate.

    Raises:
      RealityCheckError on an empty matrix, a non-finite entry, or T < 30
      (below which the bootstrap's own sampling error swamps the
      statistic it is meant to measure).
    """
    f = np.asarray(performance, dtype=float)
    if f.ndim != 2:
        raise RealityCheckError(f"performance must be 2-D (N, T); got {f.shape}")
    n_k, t = f.shape
    if n_k < 1 or t < 1:
        raise RealityCheckError(f"empty performance matrix {f.shape}")
    if not np.all(np.isfinite(f)):
        raise RealityCheckError("performance contains non-finite values")
    if t < 30:
        raise RealityCheckError(
            f"T = {t} is too short for a bootstrap null; need >= 30"
        )

    means = f.mean(axis=1)
    root_t = np.sqrt(t)
    v_obs = float(root_t * means.max())
    best = int(np.argmax(means))

    rng = np.random.default_rng(seed)
    v_null = np.empty(n_bootstrap, dtype=float)
    for b in range(n_bootstrap):
        idx = stationary_bootstrap_indices(t, block_mean, rng)
        boot_means = f[:, idx].mean(axis=1)
        v_null[b] = float(root_t * (boot_means - means).max())

    p = float(np.mean(v_null > v_obs))
    return RealityCheckResult(
        p_value=p,
        v_observed=v_obs,
        best_index=best,
        n_candidates=n_k,
        n_periods=t,
        n_bootstrap=int(n_bootstrap),
        block_mean=float(block_mean),
        v_null_quantiles={
            "p90": float(np.quantile(v_null, 0.90)),
            "p95": float(np.quantile(v_null, 0.95)),
            "p99": float(np.quantile(v_null, 0.99)),
        },
    )


def align_performance(
    series: Sequence[np.ndarray], *, how: str = "truncate"
) -> np.ndarray:
    """Stack per-setup return series into an ``(N, T)`` matrix.

    ``how="truncate"`` keeps the last ``T = min(len)`` periods of each
    series. Truncation rather than zero-padding is deliberate: padding a
    short series with zeros would understate its variance and flatter it
    in the maximum, which is the one statistic this test is about.
    """
    if not series:
        raise RealityCheckError("no series supplied")
    lens = [len(s) for s in series]
    if min(lens) == 0:
        raise RealityCheckError(f"a series is empty; lengths {lens}")
    if how != "truncate":
        raise RealityCheckError(f"unknown alignment {how!r}")
    t = min(lens)
    return np.vstack([np.asarray(s, dtype=float)[-t:] for s in series])
