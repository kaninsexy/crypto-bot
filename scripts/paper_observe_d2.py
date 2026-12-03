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

Scheduled 2026-12-03 (owner pre-authorization, crypto housekeeping STAGE 2):
Task Scheduler `crypto-bot/D2 paper observation` (folder \\crypto-bot\\), daily 07:30 ICT (00:30 UTC),
via `scripts/run_paper_observe_d2.ps1`; created by
`scripts/setup_scheduled_tasks.ps1`.

Funding (README gap 2). The paper fill path has no funding, so each daily
record carries a FUNDING LINE computed beside it, not inside it: the OKX
public funding settlements in (previous check, now], charged to the position
that was held over that interval (positions only change at runs), at
`quantity x current price x rate` (long pays a positive rate). The paper
balance is NOT debited; `equity_net_of_funding` shows what it would be.
A failed funding fetch records `funding_error` and does not advance the
check time, so the next run covers the gap.

Monthly. The first run of a new month appends ONE summary line for the
previous month to docs/bot_status.md (idempotent: keyed by a marker).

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
from datetime import datetime, timedelta, timezone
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
BOT_STATUS_MD = ROOT / "docs" / "bot_status.md"
MONTHLY_HEADER = ("## D2 paper observation — monthly summaries "
                  "(observation-only, retired design D2, not a deployment "
                  "candidate)")
MONTHLY_MARKER = "D2-observation-month"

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


def _save(sim, path: Path, funding: dict | None = None) -> None:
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
        "funding": funding or {},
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


# ── Funding line ────────────────────────────────────────────────────────────

def _load_funding_state(path: Path, pair: str) -> dict:
    """Funding bookkeeping kept beside the paper state. A state file written
    before 2026-12-03 has none: the check then starts at this pair's last
    logged run, so no interval is skipped or double-counted."""
    st = {}
    if path.exists():
        st = dict(json.loads(path.read_text(encoding="utf-8")).get("funding") or {})
    if not st.get("last_check_utc") and LOG_JSONL.exists():
        for line in LOG_JSONL.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("pair") == pair:
                st["last_check_utc"] = r["run_utc"]
    st.setdefault("cum_usdt", 0.0)
    st.setdefault("n_settlements", 0)
    return st


def funding_for_interval(settlements, *, start: datetime, end: datetime,
                         qty: float, price: float) -> dict:
    """Funding over (start, end] for a long of `qty` held throughout.

    `settlements`: iterable of (utc datetime, rate). Positive = cost (a long
    pays a positive rate). `qty == 0` (flat) costs 0 but still reports the
    interval's rate sum, so a reader can see what holding would have cost.
    """
    inside = [(t, float(r)) for t, r in settlements if start < t <= end]
    rate_sum = sum(r for _, r in inside)
    return {
        "funding_settlements": len(inside),
        "funding_rate_sum": rate_sum,
        "funding_cost_usdt": float(qty) * float(price) * rate_sum,
    }


def _fetch_settlements(exchange, pair: str, since: datetime) -> list:
    """OKX public funding history for the swap (no credentials)."""
    swap = pair if ":" in pair else f"{pair}:USDT"
    since_ms = int(since.timestamp() * 1000)
    out, cursor = [], since_ms
    for _ in range(10):                       # 100 per page; days need 1
        batch = exchange.fetch_funding_rate_history(swap, since=cursor, limit=100)
        if not batch:
            break
        out.extend((datetime.fromtimestamp(b["timestamp"] / 1000, timezone.utc),
                    float(b["fundingRate"])) for b in batch)
        nxt = batch[-1]["timestamp"] + 1
        if nxt <= cursor or len(batch) < 100:
            break
        cursor = nxt
    return sorted(set(out))


# ── Monthly summary ─────────────────────────────────────────────────────────

def monthly_summary_line(rows: list, ym: str) -> str | None:
    """One line for month `ym` ("YYYY-MM") from that month's log rows, or None
    if the month has none."""
    month = [r for r in rows if str(r.get("run_utc", "")).startswith(ym)]
    if not month:
        return None
    parts = []
    for pair in sorted({r["pair"] for r in month}):
        pr = [r for r in month if r["pair"] == pair]
        first, last = pr[0], pr[-1]
        trades = last["n_closed_trades"] - (
            first["n_closed_trades"] - (1 if first["action"] == "SELL" else 0))
        days_long = sum(1 for r in pr if r["position_open"])
        fund = sum(float(r.get("funding_cost_usdt") or 0.0) for r in pr)
        nf = last.get("equity_net_of_funding")
        parts.append(
            f"{pair} equity {last['equity']:,.2f}"
            + (f" (net of funding {nf:,.2f})" if nf is not None else "")
            + f", {'LONG' if last['position_open'] else 'FLAT'} at month end, "
            f"{days_long}/{len(pr)} runs long, {trades} closed trade(s), "
            f"funding {fund:+.2f} USDT")
    return (f"- `{MONTHLY_MARKER} {ym}` [{OBSERVATION_LABEL}] "
            f"{len({r['run_utc'][:10] for r in month})} run day(s): "
            + "; ".join(parts) + ".")


def append_monthly_summary(now: datetime, *, log_path: Path = LOG_JSONL,
                           status_path: Path = BOT_STATUS_MD) -> str | None:
    """On the first run of a month, append last month's line to bot_status.md.
    Idempotent: a month whose marker is already in the file is skipped."""
    first_of_month = now.replace(day=1)
    prev = (first_of_month - timedelta(days=1)).strftime("%Y-%m")
    text = status_path.read_text(encoding="utf-8") if status_path.exists() else ""
    if f"`{MONTHLY_MARKER} {prev}`" in text or not log_path.exists():
        return None
    rows = []
    for line in log_path.read_text(encoding="utf-8").splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    line = monthly_summary_line(rows, prev)
    if line is None:
        return None
    add = ""
    if MONTHLY_HEADER not in text:
        add += ("\n" if text.endswith("\n") else "\n\n") + MONTHLY_HEADER + "\n\n"
        add += ("Appended automatically by `scripts/paper_observe_d2.py` on the "
                "first run of each month. Paper only; funding is computed beside "
                "the paper fills, not inside them.\n\n")
    with status_path.open("a", encoding="utf-8") as f:
        f.write(add + line + "\n")
    return line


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
        fstate = _load_funding_state(state_path, pair)
        df = fetch_ohlcv(exchange, symbol=pair, timeframe="1d")
        price = float(df["close"].iloc[-1])

        # Funding over (last check, now] on the position held BEFORE this
        # run acts: positions only change at runs.
        held_qty = sim.position.quantity if sim.position else 0.0
        frow: dict = {}
        start = (datetime.fromisoformat(fstate["last_check_utc"])
                 if fstate.get("last_check_utc") else now - timedelta(days=1))
        try:
            settle = _fetch_settlements(exchange, pair, start)
            frow = funding_for_interval(settle, start=start, end=now,
                                        qty=held_qty, price=price)
            fstate["cum_usdt"] = float(fstate["cum_usdt"]) + frow["funding_cost_usdt"]
            fstate["n_settlements"] = int(fstate["n_settlements"]) + frow["funding_settlements"]
            fstate["last_check_utc"] = now.isoformat()
        except Exception as exc:  # noqa: BLE001 - a funding outage must not stop the observation
            frow = {"funding_error": f"{type(exc).__name__}: {exc}"[:300]}
            logger.warning(f"{pair}: funding fetch failed, interval carried to "
                           f"the next run: {exc}")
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
        _save(sim, state_path, fstate)
        row = {
            "label": OBSERVATION_LABEL, "run_utc": now.isoformat(),
            "pair": pair, "last_closed_bar": str(strat.last_closed_bar),
            "price": price, "d2_target_weight": w, "action": action,
            "position_open": sim.position is not None,
            "equity": equity, "n_closed_trades": len(sim.trade_history),
            "n_daily_closes_used": int(len(closed_candles(df))),
            "funding_interval_start_utc": start.isoformat(),
            "funding_qty_held": held_qty,
            **frow,
            "funding_cost_cum_usdt": float(fstate["cum_usdt"]),
            "equity_net_of_funding": equity - float(fstate["cum_usdt"]),
            "funding_note": ("computed beside the paper fill, not debited; "
                             "qty x current price x OKX settlement rates"),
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
            f"{r['equity']:,.2f} | closed trades {r['n_closed_trades']} | "
            f"funding {r.get('funding_cost_usdt', float('nan')):+.2f} "
            f"(cum {r['funding_cost_cum_usdt']:+.2f}) | net of funding "
            f"{r['equity_net_of_funding']:,.2f}")
    STATUS_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")

    summary = append_monthly_summary(now)
    if summary:
        logger.info(f"monthly summary appended to docs/bot_status.md: {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
