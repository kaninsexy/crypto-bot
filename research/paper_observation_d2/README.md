[observation-only, retired design D2, not a deployment candidate] # D2 paper observation

[observation-only, retired design D2, not a deployment candidate] Crypto follow-up loop 2026-12-02, STAGE 4. Owner-authorized paper-mode OBSERVATION, not a deployment.

[observation-only, retired design D2, not a deployment candidate] **What runs.** D2's rule (`BTCETHDonchian20`, retired on dev 2026-12-02, trials.log `17f23b0a…`: CPCVError on 58 trades) as two single-symbol paper strategies, BTC/USDT and ETH/USDT, on the existing single-symbol paper path: `create_exchange` (paper mode, no API keys) -> `fetch_ohlcv` (OKX swap, public daily candles) -> `strategies/d2_observation.py::D2ObservationStrategy` (a `BaseStrategy`) -> `paper_trading/simulator.py::PaperTrading`. Each symbol has its own $10,000 paper balance.

[observation-only, retired design D2, not a deployment candidate] **Run it** once a day after 00:00 UTC (state persists in `state_*.json`): `TRADING_MODE=paper python scripts/paper_observe_d2.py`. The script refuses unless `TRADING_MODE == "paper"`; its only exchange call is `fetch_ohlcv`.

[observation-only, retired design D2, not a deployment candidate] **Not wired anywhere else.** `main.py`'s strategy factory, `portfolio/manager.py` and the server's paper deploy are untouched. No code outside Tier 3 was needed or changed.

[observation-only, retired design D2, not a deployment candidate] **First run** 2026-12-02 18:04 UTC: last closed daily bar 2026-12-01; BTC/USDT weight 0.0000 (FLAT), ETH/USDT weight 0.0000 (FLAT); no fills; equity 10,000.00 each.

## [observation-only, retired design D2, not a deployment candidate] Fidelity gaps — how this differs from what D2 was tested as

[observation-only, retired design D2, not a deployment candidate] 1. **No daily rebalancing.** D2 in `engine_cs` re-sizes every day as sigma_90 moves. The single-symbol path can only open and close (a second BUY would DCA-accumulate), so the position is sized ONCE at entry from the entry-day weight.

[observation-only, retired design D2, not a deployment candidate] 2. **No funding in the fills; a funding LINE beside them (2026-12-03).** D2's dev result paid funding per settlement (D5's run shows funding can take nearly half of a long trend book's gross). `PaperTrading.FUNDING_HOOK` is still not installed, so the paper equity is price-only and flatters a long book. Since 2026-12-03 every daily record also carries `funding_cost_usdt`, `funding_cost_cum_usdt` and `equity_net_of_funding`: OKX public settlement rates over (previous run, this run], charged to the quantity held over that interval at the current price. Read `equity_net_of_funding`, not `equity`.

[observation-only, retired design D2, not a deployment candidate] 3. **Weight capped at 1.0.** D2's vol-target weight can exceed 1.0 (gross cap 2.0). The paper fill uses `amount_usdt = min(weight, 1.0) x balance` with no leverage.

[observation-only, retired design D2, not a deployment candidate] 4. **Venue and fees.** Prices are OKX swaps, not the Binance UM archive D2 was tested on; fees are the simulator's 0.04% market rate, not engine_cs's taker + slippage model.

[observation-only, retired design D2, not a deployment candidate] 5. **Two separate books, not one.** D2 held BTC and ETH in one portfolio under one gross cap. Here they are two independent $10,000 paper strategies, so the shared 2.0 cap never binds.

[observation-only, retired design D2, not a deployment candidate] 6. **State is reconstructed, not carried.** The adapter replays D2's rule over the ~300 fetched daily closes from flat each run. That equals D2's live state whenever the series has been flat at least once in the window, which a 10-day-low exit makes near-certain over 300 days.

[observation-only, retired design D2, not a deployment candidate] 7. **Scheduled daily since 2026-12-03 (owner pre-authorization).** Task Scheduler `\crypto-bot\D2 paper observation`, every day 07:30 ICT (00:30 UTC), runs `scripts/run_paper_observe_d2.ps1` (forces `TRADING_MODE=paper`, logs to `logs/paper_observe_d2.log`, never pulls/commits/pushes); created, listed, paused or removed by `scripts/setup_scheduled_tasks.ps1` (`-List`, `-Disable`, `-Enable`, `-Remove`). Runs only while the user is logged on; a missed run starts when the PC is next available. The first run of each month appends one summary line for the previous month to `docs/bot_status.md`. Records accumulate in the working tree; nothing commits them automatically.

[observation-only, retired design D2, not a deployment candidate] None of this observation can change D2's verdict. D2 stays retired as recorded (owner, 2026-12-02); the 200-trade floor is unchanged.
