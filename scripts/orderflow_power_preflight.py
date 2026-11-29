#!/usr/bin/env python3
"""Pre-flight power gate for the order-flow lab. RUN BEFORE ANY TRIAL.

`.claude/rules/backtest.md` item 5: *no screen or confirmation trial may
run until its minimum detectable effect at the pre-registered
significance bar is computed and recorded beside the pre-registration.
If MDE exceeds the pre-registered effect threshold, the test CANNOT pass
at the effect size it was designed to detect.*

For a Sharpe-based gate the analogous quantity is the **minimum dev
Sharpe that can reach DSR >= 0.95**, given the family's multiple-testing
count N and its realized cross-trial Sharpe variance V[{SR_n}].  This
script computes it from the live harness — `backtest.families` and
`backtest.dsr` — rather than from an assumption, and writes the result
beside the pre-registration.

Why this matters here specifically
----------------------------------
The lab's 24 attempts join the existing `microstructure-orderflow`
family, which is the correct ex-ante assignment: these are the same
anomaly mechanisms as the Phase 4.E batch, retested on a better
substrate, and assignments are by mechanism rather than by observed
result.  But that family's four prior trials all failed badly and
variably, so V[{SR_n}] is large, and BLP eq.7 scales the null Sharpe by
its square root.  A family in which everything failed *widely* therefore
imposes a HARDER bar than one in which everything failed mildly — which
is a property of the previous batch, not of the market this lab is
asking about.

An underpowered null is the most expensive wrong answer this project can
produce: it looks exactly like evidence, it is cheap to generate, and it
closes a question that was never actually asked.  Computing the bar
first is what stops 24 pre-ordained "retire" rows from being read as 24
findings.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np
from scipy import stats

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backtest import families as _families  # noqa: E402
from backtest.dsr import _EULER_MASCHERONI, bars_per_year_for_timeframe  # noqa: E402

DSR_TARGET = 0.95
TIMEFRAME = "15m"
# Dev window 2020-01-01 .. 2024-01-01 at 15m.
DEV_YEARS = 4.0
# The lab's own attempt count, added to the family's existing trials.
LAB_ATTEMPTS = 24


def gumbel_expected_max(n: int) -> float:
    """BLP eq.7's E[max | null, N] (the Gumbel approximation)."""
    if n <= 1:
        return 0.0
    fn = float(n)
    return (
        (1.0 - _EULER_MASCHERONI) * stats.norm.ppf(1.0 - 1.0 / fn)
        + _EULER_MASCHERONI * stats.norm.ppf(1.0 - 1.0 / (fn * math.e))
    )


def required_annual_sharpe(
    *, n_trials: int, sr_var: float, t_bars: int, bars_per_year: float,
    dsr_target: float = DSR_TARGET, skew: float = 0.0, kurt: float = 3.0,
) -> dict:
    """Minimum ANNUALISED dev Sharpe that reaches ``dsr_target``.

    Inverts `backtest.dsr.deflated_sharpe`:
        z        = (sr_pb - sr_zero_pb) / sr_std_pb  >=  Phi^-1(target)
        sr_std_pb ~ sqrt((1 - skew*sr_pb + (kurt-1)/4*sr_pb^2)/(T-1))

    The sr_std term depends weakly on sr_pb itself, so it is solved by a
    few fixed-point iterations.  `skew=0, kurt=3` is the Gaussian case;
    real intraday returns are fatter-tailed, which makes the true bar
    HIGHER than this, so the number below is a floor rather than an
    estimate.
    """
    sqrt_bpy = math.sqrt(bars_per_year)
    z_req = float(stats.norm.ppf(dsr_target))
    sr_zero_ann = math.sqrt(max(sr_var, 0.0)) * gumbel_expected_max(n_trials)
    sr_zero_pb = sr_zero_ann / sqrt_bpy

    sr_pb = sr_zero_pb
    for _ in range(50):
        var_term = 1.0 - skew * sr_pb + (kurt - 1.0) / 4.0 * sr_pb ** 2
        sr_std_pb = math.sqrt(max(var_term, 1e-12) / max(t_bars - 1, 1))
        sr_pb = sr_zero_pb + z_req * sr_std_pb

    return {
        "n_trials": n_trials,
        "sr_var_trials": sr_var,
        "sr_var_sd": math.sqrt(max(sr_var, 0.0)),
        "gumbel_expected_max": gumbel_expected_max(n_trials),
        "sr_zero_expected_annualised": sr_zero_ann,
        "t_bars": t_bars,
        "sr_std_annualised": sr_std_pb * sqrt_bpy,
        "required_annual_sharpe": sr_pb * sqrt_bpy,
        "dsr_target": dsr_target,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchor", default="OFSweepReclaim_BTC",
                    help="a lab strategy_id, used only for the family lookup")
    ap.add_argument("--out", default="research/orderflow_lab_power_preflight.json")
    args = ap.parse_args()

    bpy = bars_per_year_for_timeframe(TIMEFRAME)
    t_dev = int(DEV_YEARS * bpy)

    st = _families.family_sharpe_stats(args.anchor)
    fam = st.family
    n_existing = st.n_trials
    sr_var = st.sr_var

    # Every prior finite-Sharpe trial in the family, so the report can say
    # WHERE the dispersion comes from rather than just quoting it.
    prior = []
    with (ROOT / "backtest" / "trials.log").open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            e = json.loads(line)
            if (
                _families.family_of(e.get("strategy_id", "")) == fam
                and e.get("trial_type") in ("full_cpcv", "final_gate")
                and not e.get("superseded_by")
            ):
                s = e.get("sharpe")
                if s is not None and np.isfinite(s):
                    prior.append({
                        "strategy_id": e["strategy_id"],
                        "variation_id": e.get("variation_id"),
                        "sharpe": float(s),
                        "n_trades": e.get("n_trades"),
                        "dsr_validation": e.get("dsr_validation"),
                    })

    # THE BAR FOR THE *NEXT* TRIAL, not a projection to the end of a batch.
    #
    # An earlier version of this script projected to N = n_existing +
    # LAB_ATTEMPTS while holding sr_var FIXED. That is invalid:
    # `families.family_sharpe_stats` re-estimates V[{SR_n}] from every
    # family row on EVERY call, so V moves as a batch appends rows. In the
    # 2026-11-28 order-flow run the 24 new Sharpes were tightly clustered
    # and pulled V from 6.41 down to 1.43, so the bar FELL (3.84 -> 3.30)
    # while the projection said it would rise to 6.00. The projection
    # overstated the bar by ~2x and that figure reached a committed
    # document. See docs/investigations/2026-11-29-dsr-variance-scaling.md.
    #
    # Only the next trial's bar is knowable, because every later one
    # depends on results that do not exist yet.
    n_next = n_existing + 1
    as_is = required_annual_sharpe(
        n_trials=n_next, sr_var=sr_var, t_bars=t_dev, bars_per_year=bpy
    )
    fallback = required_annual_sharpe(
        n_trials=n_next, sr_var=1.0, t_bars=t_dev, bars_per_year=bpy
    )
    # The theory-based alternative: V = sampling variance of an annualised
    # Sharpe over this window, which is the SAME SE the 2026-06
    # recalibration audit uses for its own S2 computation. BK-0022 option (a).
    theory_v = bpy / (t_dev - 1)
    theory = required_annual_sharpe(
        n_trials=n_next, sr_var=theory_v, t_bars=t_dev, bars_per_year=bpy
    )

    report = {
        "computed_on": "2026-11-28",
        "timeframe": TIMEFRAME,
        "bars_per_year": bpy,
        "dev_years": DEV_YEARS,
        "dev_bars_assumed": t_dev,
        "family": fam,
        "family_trials_existing": n_existing,
        "lab_attempts": LAB_ATTEMPTS,
        "n_trials_for_next_trial": n_next,
        "family_sr_var": sr_var,
        "prior_family_trials": prior,
        "required_annual_sharpe_for_dsr_095": {
            "as_configured": as_is,
            "if_sr_var_were_the_conservative_fallback_1p0": fallback,
            "if_sr_var_were_the_theory_sampling_variance": theory,
            "theory_sr_var": theory_v,
        },
        "verdict": (
            f"DSR >= 0.95 requires a dev annualised Sharpe of "
            f"{as_is['required_annual_sharpe']:.2f} for the next trial in "
            f"family {fam!r} (N={n_next}, V[SR]={sr_var:.2f}, "
            f"sd {math.sqrt(sr_var):.2f}). For scale, the highest dev Sharpe "
            "recorded anywhere in this repo's trials.log is +2.90. A bar "
            "above that is not informative about a design: a DSR failure "
            "under it is a statement about the gate's calibration, not about "
            "the strategy. BK-0022 and "
            "docs/investigations/2026-11-29-dsr-variance-scaling.md hold the "
            "analysis and the remedy options; the theory-based alternative "
            f"would put the bar at {theory['required_annual_sharpe']:.2f}."
            if as_is["required_annual_sharpe"] > 2.9 else
            f"DSR >= 0.95 requires a dev annualised Sharpe of "
            f"{as_is['required_annual_sharpe']:.2f}, which is within the "
            "range this project has produced; the gate is informative here."
        ),
    }

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print("=" * 72)
    print("ORDER-FLOW LAB -- PRE-FLIGHT POWER GATE")
    print("=" * 72)
    print(f"family                  : {fam}")
    print(f"existing family trials  : {n_existing}")
    for p in prior:
        print(f"   {p['strategy_id']:<28} sr={p['sharpe']:+.4f} "
              f"n={p['n_trades']}")
    print(f"family V[SR]            : {sr_var:.4f}  (sd {math.sqrt(sr_var):.4f})")
    print(f"N for the NEXT trial    : {n_next}")
    print(f"dev bars (15m, 4y)      : {t_dev}")
    print("")
    print(f"required dev annual SR for DSR>={DSR_TARGET}:")
    print(f"   as configured                       : "
          f"{as_is['required_annual_sharpe']:.3f}")
    print(f"   if V[SR] were the 1.0 fallback      : "
          f"{fallback['required_annual_sharpe']:.3f}")
    print(f"   if V[SR] were the theory value {theory_v:.3f}      : "
          f"{theory['required_annual_sharpe']:.3f}")
    print("")
    print(report["verdict"])
    print(f"\nwritten -> {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
