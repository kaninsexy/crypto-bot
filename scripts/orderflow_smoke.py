#!/usr/bin/env python3
"""End-to-end smoke test of the order-flow lab pipeline.

Writes NOTHING to `trials.log` and never touches the holdout.  Its job is
the "detect runtime state first" step of
`.claude/rules/vertical_slice_loops.md`: prove the whole vertical runs —
derived archive -> signal frame -> strategy -> engine -> costs -> funding
-> metrics — before the real batch spends its trial budget on a plumbing
bug.

It also runs the prefix-invariance check on the REAL frame rather than on
synthetic bars.  The unit suite proves the builders are causal on
generated data; this proves it on the data the trials will actually use,
where the NaN pattern, the session boundaries and the profile gaps are
real.

Usage
-----
    python scripts/orderflow_smoke.py
    python scripts/orderflow_smoke.py --symbol OFETHUSDT --setup OFVwapReversion
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from data import orderflow as of  # noqa: E402
from data.orderflow_frame import (  # noqa: E402
    ORDERFLOW_ROOT,
    SWING_WINDOW,
    load_orderflow_signal_frame,
)
from scripts.orderflow_lab_common import (  # noqa: E402
    POT_USDT,
    _engine,
    install_costs,
)
from strategies.orderflow_setups import SETUP_PARAMS, SETUP_REGISTRY  # noqa: E402

REQUIRED_COLUMNS = [
    "open", "high", "low", "close", "volume", "buy_vol", "sell_vol", "delta",
    "vwap", "vwap_sigma", "vwap_up1", "vwap_dn1", "vwap_up2", "vwap_dn2",
    "cum_delta_session", "session_bar_n",
    "last_swing_high", "last_swing_low",
    "fvg_dir", "fvg_lo", "fvg_hi", "fvg_age",
    "ob_dir", "ob_lo", "ob_hi", "ob_age",
    "prior_sess_high", "prior_sess_low", "prior_day_high", "prior_day_low",
    "prior_poc", "prior_vah", "prior_val",
    "dist_hvn_ticks", "dist_lvn_ticks",
    "accept_above_frac", "accept_below_frac",
    "sweep_up", "sweep_dn", "atr", "trend_f", "tick_size", "session_id_num",
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="OFBTCUSDT")
    ap.add_argument("--setup", default="OFSweepReclaim")
    ap.add_argument("--root", default=str(ORDERFLOW_ROOT))
    ap.add_argument("--rebuild", action="store_true")
    ap.add_argument("--bars", type=int, default=0,
                    help="truncate to the last N bars (0 = all)")
    args = ap.parse_args()

    print("=" * 72)
    print(f"ORDER-FLOW SMOKE | {args.symbol} | {args.setup}")
    print("=" * 72)

    root = Path(args.root)
    frame = load_orderflow_signal_frame(
        args.symbol, root=root, rebuild=args.rebuild
    )
    if args.bars:
        frame = frame.iloc[-args.bars:]

    print(f"frame rows={len(frame)} cols={len(frame.columns)}")
    print(f"span {frame.index[0]} .. {frame.index[-1]}")

    missing = [c for c in REQUIRED_COLUMNS if c not in frame.columns]
    if missing:
        print(f"FAIL: missing columns {missing}")
        return 1
    print("columns OK")

    # Coverage: a column that is almost all NaN means the feature never
    # fires, which would make its setup untestable for a plumbing reason
    # rather than a market one. Report it rather than discover it later.
    print("\nnon-null coverage of the load-bearing columns:")
    for c in ("atr", "vwap", "prior_poc", "prior_vah", "dist_lvn_ticks",
              "dist_hvn_ticks", "accept_above_frac", "last_swing_high",
              "trend_f"):
        cov = float(frame[c].notna().mean()) * 100.0
        print(f"  {c:<20} {cov:6.2f}%")
    print("\nfeature activity (share of bars):")
    print(f"  fvg_dir != 0         {float((frame['fvg_dir'] != 0).mean()) * 100:6.2f}%")
    print(f"  ob_dir  != 0         {float((frame['ob_dir'] != 0).mean()) * 100:6.2f}%")
    print(f"  sweep_up | sweep_dn  "
          f"{float((frame['sweep_up'] | frame['sweep_dn']).mean()) * 100:6.2f}%")
    print(f"  trend_f == +1        {float((frame['trend_f'] == 1).mean()) * 100:6.2f}%")
    print(f"  trend_f == -1        {float((frame['trend_f'] == -1).mean()) * 100:6.2f}%")
    print(f"  trend_f == 0         {float((frame['trend_f'] == 0).mean()) * 100:6.2f}%")

    # Prefix invariance on REAL bars.
    print("\nprefix invariance on real bars:")
    ohlc = frame[[
        "open", "high", "low", "close", "volume", "buy_vol", "sell_vol",
        "delta", "n_trades", "pv", "p2v",
    ]].copy()
    cuts = [int(x) for x in np.linspace(400, len(ohlc) - 1, 12)]
    tick = float(frame["tick_size"].iloc[0])
    checks = [
        ("vwap_bands", lambda b: of.vwap_bands(b, group="session")),
        ("swing_levels", lambda b: of.swing_levels(b, window=SWING_WINDOW)),
        ("fair_value_gaps",
         lambda b: of.fair_value_gaps(b, min_gap_ticks=5.0, tick=tick)),
        ("order_blocks",
         lambda b: of.order_blocks(
             b, of.swing_levels(b, window=SWING_WINDOW), lookback=20)),
        ("prior_session_levels",
         lambda b: of.prior_session_levels(b, group="session")),
        ("atr", lambda b: of.atr(b, 14).to_frame("atr")),
    ]
    for name, fn in checks:
        of.assert_prefix_invariant(fn, ohlc, cuts, name=name)
        print(f"  {name:<22} OK")

    # One headline run with the real cost model installed.
    cls, use_f = SETUP_REGISTRY[args.setup]
    print(f"\nheadline run: {args.setup} (filter_f={use_f})")
    ctx = install_costs(args.symbol, 1.0)
    try:
        strat = cls(symbol=args.symbol, timeframe="15m",
                    use_filter_f=use_f, pot_usdt=POT_USDT)
        res = _engine(args.symbol, 1.0).run(
            df=frame, strategy=strat, period_label="smoke"
        )
        fstats = ctx.hook.stats
        ctx.hook.assert_clean()
    finally:
        ctx.restore()

    m = res.metrics
    trades = res.trade_history
    pnls = np.array([float(t.pnl) for t in trades]) if trades else np.array([])
    fund = sum(float(getattr(t, "funding_paid", 0.0)) for t in trades)
    fees = sum(float(t.fees_paid) for t in trades)
    print(f"  trades={m.total_trades} sharpe={m.sharpe_ratio:.3f} "
          f"ret={m.total_return_pct:+.2f}% dd={m.max_drawdown_pct:.2f}%")
    print(f"  net pnl={pnls.sum():+.2f} fees={fees:.2f} funding={fund:+.2f}")
    print(f"  signals={strat.n_signals} notional_capped="
          f"{strat.n_notional_capped} time_stops={strat.n_time_stops} "
          f"filter_f_blocked={strat.n_filter_f_blocked}")
    print(f"  funding stats: {fstats}")

    if trades:
        et = pd.Timestamp(trades[0].entry_time)
        xt = pd.Timestamp(trades[0].exit_time)
        print(f"  first trade {trades[0].side} {et} -> {xt} "
              f"({trades[0].exit_reason})")
        reasons = {}
        for t in trades:
            reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1
        print(f"  exit reasons: {reasons}")
        # Exit timestamps must be BAR times, not wall-clock (BK-0007).
        in_span = sum(
            1 for t in trades
            if frame.index[0] <= pd.Timestamp(t.exit_time) <= frame.index[-1]
        )
        print(f"  exit times inside the data span: {in_span}/{len(trades)}")
        if in_span != len(trades):
            print("  FAIL: some exit times are outside the data span "
                  "(BK-0007 regression)")
            return 1
    else:
        print("  no trades — check feature activity above")

    print("\nSMOKE OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
