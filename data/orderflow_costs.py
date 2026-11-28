"""Verified cost model for the order-flow lab (single source of truth).

Every number here was read from an official page on the date recorded, and
the URL is kept beside it so the report can cite the source rather than a
remembered figure.  Trial code imports from this module; it never writes a
fee literal of its own.

Verification record (2026-11-28)
-------------------------------
Binance USDⓈ-M Futures fee rate table, read in a logged-out browser (so
the table served is the PUBLIC schedule, not an account's own VIP tier):

    https://www.binance.com/en/fee/futureFee

  Level          USDT Maker/Taker   USDT +BNB 10% off   USDC/USD1 Maker/Taker
  Regular User   0.0200% / 0.0500%  0.0180% / 0.0450%   0.0000% / 0.0400%
  (< 5,000,000 USD 30-day volume or >= 0 BNB)

The same page carries a promotional banner: "All Binance regular and VIP 1
to 9 users will be able to enjoy 0 maker fee and up to 50% discounts on
taker fees when trading any U (United Stable)-Margined Perps during the
Promotion Period."

**The pre-registration deliberately ignores both discounts.**  The BNB
rebate requires holding and spending BNB, and the promotion has an
undated end.  A backtest whose edge depends on a promotion that expires is
not a backtest of the setup, so the registered base case is the standing
USDT-margined Regular-User schedule: maker 0.0200%, taker 0.0500%.  The
discounts are recorded as upside only.

Secondary confirmation: the Binance futures-fee FAQ (published 2019-09-09,
updated 2026-05-01) uses the same figures in its worked example —
"a Regular User's maker fee is 0.02% and a Regular User's taker fee is
0.05%" — and points to the table above as authoritative.

    https://www.binance.com/en/support/faq/360033544231

Cross-venue note.  This project's EXECUTION venue is OKX, not Binance; the
research substrate is the Binance USDⓈ-M archive (same disclosure
discipline as the 2026-06-11 BNB backfill and the Phase 4.E/4.F perp
work).  BK-0002 records that a realistic OKX taker is 0.10%.  That is
exactly the 2x-cost case this lab is required to pass, so the mandatory
2x run doubles as an OKX-realism check rather than being a separate test.

Funding
-------
Funding is PAID or RECEIVED, never modelled as a spread.  It is taken from
the archive's own ``fundingRate`` prefix per settlement stamp, not from an
assumed 8-hour cadence: five UM symbols ran a 2-hour interval and four ran
4-hour at some point (BK-0004 / ``binance_vision_um`` docstring), so
``funding_interval_hours`` is read per settlement.

Slippage
--------
Owner constraint: at least one tick plus half the typical spread.  Both
legs are expressed in TICKS, never dollars, so the same spec runs
unchanged on CME micro futures.  Tick sizes are the UM contract
``tickSize`` values (BTCUSDT 0.10, ETHUSDT 0.01), confirmed against the
price granularity actually present in the aggTrades archive by
``tests/test_orderflow_costs.py``.
"""

from __future__ import annotations

from dataclasses import dataclass

VERIFIED_ON = "2026-11-28"

FEE_SOURCES: dict[str, str] = {
    "usdm_fee_table": "https://www.binance.com/en/fee/futureFee",
    "usdm_fee_faq": "https://www.binance.com/en/support/faq/360033544231",
    "funding_archive": (
        "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision/"
        "data/futures/um/monthly/fundingRate"
    ),
    "aggtrades_archive": (
        "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision/"
        "data/futures/um/monthly/aggTrades"
    ),
    "archive_repo": "https://github.com/binance/binance-public-data",
}

# Fractions of notional, NOT percent.
MAKER_FEE: float = 0.000200   # 0.0200 %
TAKER_FEE: float = 0.000500   # 0.0500 %

# Recorded but NOT used by the registered base case (see module docstring).
MAKER_FEE_BNB: float = 0.000180
TAKER_FEE_BNB: float = 0.000450
MAKER_FEE_USDC_PROMO: float = 0.000000
TAKER_FEE_USDC_PROMO: float = 0.000400

# UM contract tick sizes (price granularity).
TICK_SIZE: dict[str, float] = {
    "BTCUSDT": 0.10,
    "ETHUSDT": 0.01,
}

# Owner floor: >= 1 tick + half the typical spread. The typical spread on
# these two contracts is ~1 tick, so half a spread is 0.5 ticks and the
# floor is 1.5 ticks per side. Measured per-symbol spread proxies override
# this upward, never downward (see `slippage_ticks`).
MIN_SLIPPAGE_TICKS: float = 1.5


@dataclass(frozen=True)
class CostModel:
    """Per-trade cost inputs for one symbol at one cost multiplier.

    ``multiplier`` is 1.0 for the registered base case and 2.0 for the
    mandatory stress case (Phase 4.E batch gate, carried forward: "every
    trial runs at standard taker fees + slippage AND at 2x fees; edge must
    survive both or the verdict is retire").  The multiplier scales fees
    AND slippage, because a cost-stress that leaves slippage untouched is
    not a stress of the thing that kills intraday strategies.
    """

    symbol: str
    tick_size: float
    maker_fee: float
    taker_fee: float
    slippage_ticks: float
    multiplier: float

    def entry_cost_frac(self, price: float, *, maker: bool) -> float:
        """Cost of one side as a fraction of notional at ``price``."""
        fee = self.maker_fee if maker else self.taker_fee
        slip = (self.slippage_ticks * self.tick_size) / price
        return fee + slip

    def round_trip_frac(self, price: float, *, maker: bool = False) -> float:
        """Cost of entry + exit as a fraction of notional at ``price``."""
        return 2.0 * self.entry_cost_frac(price, maker=maker)


def cost_model(
    symbol: str,
    *,
    multiplier: float = 1.0,
    slippage_ticks: float | None = None,
) -> CostModel:
    """Build the cost model for ``symbol``.

    ``slippage_ticks`` overrides the floor; a value BELOW
    ``MIN_SLIPPAGE_TICKS`` is raised to it, so a caller cannot make the
    cost model cheaper than the owner's constraint by passing a small
    number.
    """
    sym = symbol.replace("/", "").upper()
    if sym not in TICK_SIZE:
        raise KeyError(
            f"no verified tick size for {sym!r}; known: {sorted(TICK_SIZE)}"
        )
    ticks = MIN_SLIPPAGE_TICKS if slippage_ticks is None else float(slippage_ticks)
    ticks = max(ticks, MIN_SLIPPAGE_TICKS)
    return CostModel(
        symbol=sym,
        tick_size=TICK_SIZE[sym],
        maker_fee=MAKER_FEE * multiplier,
        taker_fee=TAKER_FEE * multiplier,
        slippage_ticks=ticks * multiplier,
        multiplier=float(multiplier),
    )
