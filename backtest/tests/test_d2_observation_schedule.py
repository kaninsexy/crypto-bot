"""D2 paper observation, STAGE 2 (2026-12-03): the funding line and the
monthly bot_status summary. observation-only, retired design D2, not a
deployment candidate."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from scripts import paper_observe_d2 as obs

UTC = timezone.utc


def _t(d, h=0):
    return datetime(2026, 12, d, h, tzinfo=UTC)


def test_funding_interval_is_half_open_and_long_pays_positive_rate():
    settle = [(_t(2, 16), 0.0001), (_t(3, 0), 0.0002), (_t(3, 8), -0.00005),
              (_t(3, 16), 0.0003)]
    f = obs.funding_for_interval(settle, start=_t(2, 16), end=_t(3, 8),
                                 qty=0.5, price=60_000.0)
    # (start, end]: the 16:00 settlement AT start is excluded, 08:00 at end included.
    assert f["funding_settlements"] == 2
    assert f["funding_rate_sum"] == pytest.approx(0.00015)
    assert f["funding_cost_usdt"] == pytest.approx(0.5 * 60_000 * 0.00015)


def test_flat_costs_nothing_but_reports_the_rate():
    f = obs.funding_for_interval([(_t(3, 0), 0.0004)], start=_t(2, 18),
                                 end=_t(3, 18), qty=0.0, price=60_000.0)
    assert f["funding_cost_usdt"] == 0.0
    assert f["funding_rate_sum"] == pytest.approx(0.0004)


def _row(day, pair, *, n=0, action="HOLD", open_=False, eq=10_000.0, fc=0.0):
    return {"label": obs.OBSERVATION_LABEL,
            "run_utc": (_t(day, 0) + timedelta(minutes=30)).isoformat(),
            "pair": pair, "action": action, "position_open": open_,
            "equity": eq, "n_closed_trades": n, "funding_cost_usdt": fc,
            "equity_net_of_funding": eq - fc}


def test_monthly_line_counts_trades_days_and_funding():
    rows = [_row(1, "BTC/USDT"), _row(2, "BTC/USDT", action="BUY", open_=True, fc=0.0),
            _row(3, "BTC/USDT", open_=True, fc=1.5),
            _row(4, "BTC/USDT", n=1, action="SELL", eq=10_200.0, fc=2.0),
            _row(4, "ETH/USDT")]
    line = obs.monthly_summary_line(rows, "2026-12")
    assert line.startswith(f"- `{obs.MONTHLY_MARKER} 2026-12`")
    assert obs.OBSERVATION_LABEL in line
    assert "BTC/USDT equity 10,200.00" in line
    assert "2/4 runs long, 1 closed trade(s), funding +3.50 USDT" in line
    assert "ETH/USDT equity 10,000.00" in line and "0 closed trade(s)" in line
    assert obs.monthly_summary_line(rows, "2026-11") is None


def test_append_monthly_summary_is_first_run_of_month_and_idempotent(tmp_path):
    log = tmp_path / "observation_log.jsonl"
    status = tmp_path / "bot_status.md"
    status.write_text("# Bot status\n\n## Something\n\ntext\n", encoding="utf-8")
    log.write_text("\n".join(json.dumps(r) for r in
                             [_row(2, "BTC/USDT"), _row(2, "ETH/USDT")]) + "\n",
                   encoding="utf-8")
    # Mid-December: the previous month (November) has no rows -> nothing.
    assert obs.append_monthly_summary(_t(15), log_path=log, status_path=status) is None
    jan2 = datetime(2027, 1, 2, 0, 30, tzinfo=UTC)
    line = obs.append_monthly_summary(jan2, log_path=log, status_path=status)
    assert line is not None and "2026-12" in line
    text = status.read_text(encoding="utf-8")
    assert text.count(obs.MONTHLY_HEADER) == 1 and text.endswith(line + "\n")
    # Second January run: already summarised.
    assert obs.append_monthly_summary(jan2 + timedelta(days=1), log_path=log,
                                      status_path=status) is None
    assert status.read_text(encoding="utf-8") == text
