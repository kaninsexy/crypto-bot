#!/usr/bin/env python3
"""observation-only, retired design D2, not a deployment candidate.

Paper OBSERVATION of retired design D2's rule on BTCUSDT and ETHUSDT, as two
single-symbol paper strategies on the existing single-symbol paper path:
`core.exchange.create_exchange` (anonymous in paper mode) ->
`core.data_fetcher.fetch_ohlcv` (OKX swap, public candles) ->
`strategies.d2_observation.D2ObservationStrategy` (a `BaseStrategy`) ->
`paper_trading.simulator.PaperTrading`.

Crypto follow-up loop 2026-12-02, STAGE 4. Not a deployment: D2 retired on
dev and passed no gate. Nothing here touches portfolio/manager.py, main.py,
an order endpoint, or any credential.

Run once per day after the UTC daily close (state persists between runs):

    TRADING_MODE=paper python scripts/paper_observe_d2.py

Safety, enforced rather than assumed:
  * refuses unless config.TRADING_MODE == "paper";
  * the exchange is created in paper mode, i.e. WITHOUT API keys;
  * the only exchange call is fetch_ohlcv (public candles);
  * fills happen in PaperTrading, which has no exchange handle at all.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, fields
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from loguru import logger  # noqa: E402

import config  # noqa: E402
from strategies.d2_observation import (  # noqa: E402
    OBSERVATION_LABEL,
    D2ObservationStrategy,
    closed_candles,
)

OUT = ROOT / "research" / "paper_observation_d2"
LOG_JSONL = OUT / "observation_log.jsonl"
STATUS_MD = OUT / "status.md"
CONFIG_JSON = OUT / "config.json"

#: (OKX pair for fetch_ohlcv, archive symbol D2 was tested on)
PAIRS = (("BTC/USDT", "BTCUSDT"), ("ETH/USDT", "ETHUSDT"))

#: Each instance gets its own paper balance, as two single-symbol paper
#: strategies would. The figure is the paper path's own default.
START_BALANCE = float(config.PAPER_BALANCE)


def _setup_logging() -> None:
    logger.remove()
    fmt = ("{time:YYYY-MM-DD HH:mm:ss} | {level: <7} | "
           f"[{OBSERVATION_LABEL}] " + "{message}")
    logger.add(sys.stderr, level="INFO", format=fmt)
    OUT.mkdir(parents=True, exist_ok=True)
    logger.add(OUT / "observation.log", level="DEBUG", format=fmt)


def _jsonable(v):
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _save(sim, path: Path) -> None:
    from paper_trading.simulator import TradeRecord  # noqa: F401

    state = {
        "label": OBSERVATION_LABEL,
        "balance": sim.balance,
        "initial_balance": sim.initial_balance,
        "total_fees_paid": sim.total_fees_paid,
        "compounded_profit": sim.compounded_profit,
        "candle_count": sim._candle_count,
        "position": ({k: _jsonable(v) for k, v in asdict(sim.position).items()}
                     if sim.position else None),
        "trade_history": [{k: _jsonable(v) for k, v in asdict(t).items()}
                          for t in sim.trade_history],
    }
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def _load(path: Path, symbol: str):
    from paper_trading.simulator import PaperTrading, Position, TradeRecord

    sim = PaperTrading(initial_balance=START_BALANCE, symbol=symbol)
    if not path.exists():
        return sim
    s = json.loads(path.read_text(encoding="utf-8"))
    sim.balance = float(s["balance"])
    sim.total_fees_paid = float(s["total_fees_paid"])
    sim.compounded_profit = float(s["compounded_profit"])
    sim._candle_count = int(s["candle_count"])

    def _dt(x):
        return datetime.fromisoformat(x) if isinstance(x, str) else x

    if s["position"]:
        p = dict(s["position"])
        p["entry_time"] = _dt(p["entry_time"])
        sim.position = Position(**{f.name: p[f.name] for f in fields(Position)
                                   if f.name in p})
    for t in s["trade_history"]:
        t = dict(t)
        t["entry_time"], t["exit_time"] = _dt(t["entry_time"]), _dt(t["exit_time"])
        sim.trade_history.append(
            TradeRecord(**{f.name: t[f.name] for f in fields(TradeRecord)
                           if f.name in t}))
    return sim


def main() -> int:
    _setup_logging()
    if config.TRADING_MODE != "paper":
        logger.error(f"REFUSING: TRADING_MODE={config.TRADING_MODE!r}; this "
                     "observation runs in paper mode only.")
        return 2
    config.TIMEFRAME = "1d"     # D2 is a daily-close rule; process-local only

    from core.data_fetcher import fetch_ohlcv
    from core.exchange import create_exchange

    CONFIG_JSON.write_text(json.dumps({
        "label": OBSERVATION_LABEL,
        "design": "D2 BTCETHDonchian20 (retired 2026-12-02, trials.log 17f23b0a...)",
        "rule": "enter long close >= prior-20 high; exit close <= prior-10 low; "
                "25% vol target from sigma_90; long/flat",
        "pairs": [p for p, _ in PAIRS],
        "timeframe": "1d", "trading_mode": config.TRADING_MODE,
        "start_balance_each": START_BALANCE,
        "fidelity_gaps": "see research/paper_observation_d2/README.md",
    }, indent=2), encoding="utf-8")

    exchange = create_exchange()
    now = datetime.now(timezone.utc)
    rows = []
    for pair, arch in PAIRS:
        strat = D2ObservationStrategy(symbol=pair, archive_symbol=arch)
        state_path = OUT / f"state_{arch}.json"
        sim = _load(state_path, pair)
        df = fetch_ohlcv(exchange, symbol=pair, timeframe="1d")
        price = float(df["close"].iloc[-1])
        sig = strat.generate_signal(df)
        w = strat.last_weight
        action = "HOLD"
        if sig.action == "BUY" and sim.position is None:
            # Spot-style paper fill cannot lever: a weight above 1.0 is capped
            # here and the cap is recorded (README gap 3).
            sig.metadata["amount_usdt"] = min(w, 1.0) * sim.balance
            sim.execute_signal(sig, price)
            action = "BUY"
        elif sig.action == "SELL" and sim.position is not None:
            sim.execute_signal(sig, price)
            action = "SELL"
        equity = sim.balance + (
            sim.position.quantity * price if sim.position else 0.0)
        _save(sim, state_path)
        row = {
            "label": OBSERVATION_LABEL, "run_utc": now.isoformat(),
            "pair": pair, "last_closed_bar": str(strat.last_closed_bar),
            "price": price, "d2_target_weight": w, "action": action,
            "position_open": sim.position is not None,
            "equity": equity, "n_closed_trades": len(sim.trade_history),
            "n_daily_closes_used": int(len(closed_candles(df))),
        }
        rows.append(row)
        logger.info(f"{pair}: weight {w:.4f} -> {action}; equity "
                    f"{equity:,.2f}; closed bar {strat.last_closed_bar}")
        with LOG_JSONL.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")

    lines = [f"[{OBSERVATION_LABEL}] # D2 paper observation status",
             f"[{OBSERVATION_LABEL}] last run (UTC): {now.isoformat()}"]
    for r in rows:
        lines.append(
            f"[{OBSERVATION_LABEL}] {r['pair']}: closed bar "
            f"{r['last_closed_bar']} | target weight {r['d2_target_weight']:.4f}"
            f" | action {r['action']} | position "
            f"{'LONG' if r['position_open'] else 'FLAT'} | equity "
            f"{r['equity']:,.2f} | closed trades {r['n_closed_trades']}")
    STATUS_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
