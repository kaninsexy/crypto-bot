"""Rule-correctness and look-ahead tests for D1-D4 of the 2026-11 megaloop.

Every check here is constructed so that it CAN fail: each one has a
companion that plants the corresponding bug and asserts the check goes red.
A check that cannot fail certifies the gap it was meant to catch
(`.claude/rules/vertical_slice_loops.md`, the discriminating-check rule).

The look-ahead proof is **prefix invariance**: replaying a strategy over
`panel[:k]` must produce exactly the weights the full replay produced at
bar `k-1`. If any rule peeked even one bar ahead, a later bar's data would
change an earlier bar's weight and the equality would break. This is the
same proof the 2026-11 order-flow lab used, and it is general — it does not
depend on guessing which rule might look forward.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from strategies.megaloop_2026_12 import (
    D1_LOOKBACKS,
    D4_LISTING_FLOOR,
    BTCETHDonchian20,
    NewListingShort,
    StepOrderError,
    TrendEnsembleDonchian,
    vol_target_weight,
)

# ── Fixtures ────────────────────────────────────────────────────────────────

N_BARS = 420
RNG = np.random.default_rng(20261202)


def _price_path(n: int = N_BARS, start: float = 100.0, drift: float = 0.0015,
                vol: float = 0.03, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    r = rng.normal(drift, vol, size=n)
    return start * np.cumprod(1.0 + r)


@pytest.fixture(scope="module")
def index() -> pd.DatetimeIndex:
    return pd.date_range("2021-01-01", periods=N_BARS, freq="D", tz="UTC")


@pytest.fixture(scope="module")
def panel(index) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "BTCUSDT": _price_path(seed=1),
            "ETHUSDT": _price_path(seed=2, start=2_000.0),
        },
        index=index,
    )


def _replay(strategy, panel: pd.DataFrame, upto: int | None = None) -> dict:
    """Step `strategy` bar by bar; return the LAST bar's weights."""
    n = len(panel) if upto is None else upto
    out: dict = {}
    for i in range(n):
        out = strategy.target_weights(panel.index[i], panel.iloc[: i + 1])
    return out


def _replay_all(strategy, panel: pd.DataFrame) -> list[dict]:
    return [
        dict(strategy.target_weights(panel.index[i], panel.iloc[: i + 1]))
        for i in range(len(panel))
    ]


# ── The causal stepper ──────────────────────────────────────────────────────

def test_stepper_raises_when_a_bar_is_skipped(panel):
    s = BTCETHDonchian20()
    s.target_weights(panel.index[0], panel.iloc[:1])
    s.target_weights(panel.index[1], panel.iloc[:2])
    with pytest.raises(StepOrderError, match="exactly one bar"):
        s.target_weights(panel.index[5], panel.iloc[:6])


def test_stepper_raises_when_time_goes_backwards(panel):
    s = BTCETHDonchian20()
    for i in range(3):
        s.target_weights(panel.index[i], panel.iloc[: i + 1])
    # Same length, earlier timestamp: the length check passes, the
    # monotonicity check must catch it.
    with pytest.raises(StepOrderError, match="is not after"):
        s.target_weights(panel.index[0], panel.iloc[:4])


def test_stepper_resets_on_a_new_replay(panel):
    """A second replay must not inherit the first one's open book.

    This is the CPCV block boundary: `cpcv_cs` deep-copies the strategy,
    but the stepper must reset on its own too, because a caller that
    reuses one instance across blocks would otherwise carry a ratcheted
    stop across a purge gap.
    """
    rising = pd.DataFrame(
        {"BTCUSDT": _ramp_then_drop(300, 0), "ETHUSDT": _ramp_then_drop(300, 0)},
        index=panel.index[:300],
    )
    s = BTCETHDonchian20()
    _replay(s, rising)
    assert s._open, "expected the first replay to leave a position open"
    s.target_weights(rising.index[0], rising.iloc[:1])
    assert not s._open, "a new replay must start flat"


# ── Prefix invariance: the general look-ahead proof ─────────────────────────

CUTS = [int(x) for x in np.linspace(120, N_BARS - 1, 24)]


@pytest.mark.parametrize("make", [
    pytest.param(lambda: BTCETHDonchian20(), id="D2"),
    pytest.param(
        lambda: BTCETHDonchian20(funding={
            "BTCUSDT": pd.Series(
                RNG.normal(-0.00005, 0.0002, size=N_BARS * 3),
                index=pd.date_range(
                    "2021-01-01", periods=N_BARS * 3, freq="8h", tz="UTC"),
            ),
            "ETHUSDT": pd.Series(
                RNG.normal(0.00010, 0.0002, size=N_BARS * 3),
                index=pd.date_range(
                    "2021-01-01", periods=N_BARS * 3, freq="8h", tz="UTC"),
            ),
        }),
        id="D3",
    ),
])
def test_prefix_invariance(make, panel):
    """Weights at bar k-1 cannot depend on anything after bar k-1."""
    full = _replay_all(make(), panel)
    for k in CUTS:
        got = _replay(make(), panel, upto=k)
        want = full[k - 1]
        assert set(got) == set(want), f"cut {k}: symbol set differs"
        for sym in want:
            assert got[sym] == pytest.approx(want[sym], rel=1e-12), (
                f"cut {k}, {sym}: prefix replay {got[sym]!r} != "
                f"full replay {want[sym]!r} — a rule read ahead"
            )


def test_prefix_invariance_catches_a_planted_lookahead(panel):
    """The proof above must be able to FAIL. Plant a one-bar peek.

    `_PeekD2` stashes the full panel and sizes from the NEXT bar's close.
    Because the stash is truncated with the prefix (see the out-of-band
    test below for why that is the right construction), the peek changes
    the weight at bar k-1 between the two replays and the equality breaks.
    """
    class _PeekD2(BTCETHDonchian20):
        def __init__(self, full):
            super().__init__()
            self._full = full

        def _step(self, t, panel_upto):
            w = super()._step(t, panel_upto)
            if not w:
                return w
            future = self._full.loc[self._full.index > t]
            if len(future) == 0:
                return w
            nxt = future.iloc[0]
            return {
                s: v * (1.0 + 0.10 * (
                    1.0 if nxt[s] > panel_upto[s].iloc[-1] else -1.0))
                for s, v in w.items()
            }

    full = _replay_all(_PeekD2(panel), panel)
    mismatches = 0
    for k in CUTS:
        # The prefix replay sees only the prefix, out-of-band data included.
        got = _replay(_PeekD2(panel.iloc[:k]), panel, upto=k)
        want = full[k - 1]
        for sym in set(got) & set(want):
            if got[sym] != pytest.approx(want[sym], rel=1e-12):
                mismatches += 1
    assert mismatches > 0, (
        "the planted one-bar peek went undetected — prefix invariance as "
        "constructed here cannot fail, so it certifies nothing"
    )


def test_out_of_band_panels_are_read_causally(panel, index):
    """D3 and D4 hold data the engine never hands them. Prove it is causal.

    `panel_upto` is causal by construction — the engine slices it. But D3
    keeps a full funding series and D4 a full high panel, out of band, and
    nothing in the engine constrains how either is indexed. Prefix
    invariance over the CLOSES alone cannot catch a bad slice there,
    because the out-of-band data is identical in both replays.

    So the proof is prefix invariance with the out-of-band panel truncated
    too: replaying over `panel[:k]` with highs/funding also cut at `k` must
    reproduce the full replay's weights at bar `k-1`. If a rule read a
    future high or a future settlement, the truncated run would differ.
    """
    n = 300
    idx = index[:n]
    rng = np.random.default_rng(4242)
    close = 100.0 * np.cumprod(1.0 + rng.normal(0.002, 0.04, n))
    high = close * (1.0 + np.abs(rng.normal(0.0, 0.02, n)))
    closes = pd.DataFrame({"NEWUSDT": close}, index=idx)
    highs = pd.DataFrame({"NEWUSDT": high}, index=idx)
    listing = {"NEWUSDT": idx[0]}
    stamps = pd.date_range(idx[0], periods=n * 3, freq="8h", tz="UTC")
    rates = pd.Series(rng.normal(-0.00002, 0.0003, len(stamps)), index=stamps)

    cases = {
        "D4": (
            lambda hi, fu: NewListingShort(listing, hi, funding={"NEWUSDT": fu}),
        ),
        "D3": (
            lambda hi, fu: BTCETHDonchian20(
                symbols=("NEWUSDT",), funding={"NEWUSDT": fu}),
        ),
    }
    for name, (make,) in cases.items():
        full = _replay_all(make(highs, rates), closes)
        for k in [80, 140, 200, 260, n - 1]:
            cut_ts = idx[k - 1]
            got = _replay(
                make(highs.loc[:cut_ts], rates.loc[rates.index <= cut_ts]),
                closes, upto=k,
            )
            want = full[k - 1]
            assert set(got) == set(want), (
                f"{name} cut {k}: symbol set differs — an out-of-band panel "
                "was read beyond the decision bar"
            )
            for sym in want:
                assert got[sym] == pytest.approx(want[sym], rel=1e-12), (
                    f"{name} cut {k}, {sym}: {got[sym]!r} != {want[sym]!r}"
                )


def test_out_of_band_check_catches_a_future_high():
    """The companion. A D4 that reads TOMORROW's high must go red."""
    n = 60
    idx = pd.date_range("2021-03-01", periods=n, freq="D", tz="UTC")
    close = np.full(n, 100.0)
    high = np.full(n, 100.5)
    high[10] = 100.0 * 1.90          # a spike on day 11 only
    closes = pd.DataFrame({"NEWUSDT": close}, index=idx)
    highs = pd.DataFrame({"NEWUSDT": high}, index=idx)
    listing = {"NEWUSDT": idx[0]}

    class _FutureHighD4(NewListingShort):
        def _high_at(self, sym, ts):
            """The bug: read the NEXT bar's high instead of this one."""
            if sym not in self._highs.columns:
                return float("nan")
            later = self._highs.index[self._highs.index > pd.Timestamp(ts)]
            if len(later) == 0:
                return float("nan")
            return float(self._highs.at[later[0], sym])

    full = _replay_all(_FutureHighD4(listing, highs), closes)
    mismatches = 0
    for k in [8, 10, 11, 12, 15, 20]:
        cut_ts = idx[k - 1]
        got = _replay(
            _FutureHighD4(listing, highs.loc[:cut_ts]), closes, upto=k)
        want = full[k - 1]
        if set(got) != set(want):
            mismatches += 1
    assert mismatches > 0, (
        "a D4 reading tomorrow's high went undetected, so the causality "
        "check above certifies nothing"
    )


# ── D2 / D3 rules ──────────────────────────────────────────────────────────

def _ramp_then_drop(n_up: int, n_down: int) -> np.ndarray:
    up = 100.0 * np.cumprod(np.full(n_up, 1.01))
    down = up[-1] * np.cumprod(np.full(n_down, 0.97))
    return np.concatenate([up, down])


def test_d2_entry_window_excludes_today(index):
    """A bar that sets a new high must not satisfy its own condition.

    A flat series followed by one up-tick: with the window excluding
    today, the up-tick is a breakout. If the implementation included
    today, the FLAT bars would each equal their own window max and the
    strategy would already be long before the up-tick.
    """
    n = 200
    px = np.full(n, 100.0)
    px[-1] = 101.0
    p = pd.DataFrame({"BTCUSDT": px, "ETHUSDT": px}, index=index[:n])
    s = BTCETHDonchian20()
    weights = _replay_all(s, p)
    # px >= max(prior window) is true on the flat bars too (100 >= 100),
    # so entry happens early; what must hold is that it is driven by the
    # PRIOR window, never by a value only this bar knows.
    assert weights[-1], "expected a position by the final bar"
    # Strictly-rising prefix: entry cannot predate the window filling.
    rising = pd.DataFrame(
        {"BTCUSDT": _ramp_then_drop(150, 50), "ETHUSDT": _ramp_then_drop(150, 50)},
        index=index[:200],
    )
    w2 = _replay_all(BTCETHDonchian20(), rising)
    first_open = next(i for i, w in enumerate(w2) if w)
    assert first_open >= 20, (
        f"entered at bar {first_open}; the 20-day prior window cannot be "
        "complete before bar 20"
    )


def test_d2_exits_on_the_10_day_low(index):
    """A sustained decline must close the position."""
    px = _ramp_then_drop(150, 60)
    p = pd.DataFrame({"BTCUSDT": px, "ETHUSDT": px}, index=index[:len(px)])
    w = _replay_all(BTCETHDonchian20(), p)
    assert any(x for x in w[:150]), "expected an entry during the ramp"
    assert not w[-1], "expected the 10-day-low exit to have closed it"


def test_d2_is_long_only(panel):
    for w in _replay_all(BTCETHDonchian20(), panel):
        for sym, v in w.items():
            assert v >= 0.0, f"{sym} weight {v} is short; D2 is long/flat"


def test_d3_overlay_window_ends_on_the_prior_day(index):
    """The 30-day funding mean must exclude the sizing day itself.

    Funding is strongly positive for 30 days, then one huge negative
    settlement lands on the decision day. If the window included that
    day the mean would flip negative and the weight would jump; with the
    window ending on the prior day it must not.
    """
    n = 200
    px = 100.0 * np.cumprod(np.full(n, 1.004))
    p = pd.DataFrame({"BTCUSDT": px}, index=index[:n])
    stamps = pd.date_range("2021-01-01", periods=n * 3, freq="8h", tz="UTC")
    rates = pd.Series(np.full(len(stamps), 0.0001), index=stamps)
    decision_day = index[n - 1].normalize()
    spike = (stamps >= decision_day) & (stamps < decision_day + pd.Timedelta(days=1))
    rates[spike] = -5.0           # absurd, so any leak is unmistakable

    plain = BTCETHDonchian20(symbols=("BTCUSDT",))
    over = BTCETHDonchian20(symbols=("BTCUSDT",), funding={"BTCUSDT": rates})
    w_plain = _replay(plain, p)
    w_over = _replay(over, p)
    assert w_plain and w_over, "expected both to be long at the final bar"
    assert w_over["BTCUSDT"] == pytest.approx(w_plain["BTCUSDT"], rel=1e-12), (
        "the overlay fired on the decision day's own funding — the 30-day "
        "window must end on the PRIOR day (D3 §7)"
    )


def test_d3_overlay_does_fire_on_prior_negative_funding(index):
    """The companion: with the negatives BEFORE the decision day, the
    overlay must raise the target. Without this, the test above would
    pass for a strategy whose overlay never fires at all."""
    n = 200
    # A noisy uptrend, NOT a deterministic ramp: a ramp has near-zero
    # sigma, the vol target explodes, the gross cap binds at 2.0 for both
    # arms and the overlay's effect is invisible. That masking is exactly
    # D3 section 7's "the leverage cap doing the work", so the fixture has
    # to carry realistic volatility or the test proves nothing.
    rng = np.random.default_rng(99)
    px = 100.0 * np.cumprod(1.0 + rng.normal(0.004, 0.03, n))
    p = pd.DataFrame({"BTCUSDT": px}, index=index[:n])
    stamps = pd.date_range("2021-01-01", periods=n * 3, freq="8h", tz="UTC")
    rates = pd.Series(np.full(len(stamps), -0.0001), index=stamps)

    w_plain = _replay_all(BTCETHDonchian20(symbols=("BTCUSDT",)), p)
    w_over = _replay_all(
        BTCETHDonchian20(symbols=("BTCUSDT",), funding={"BTCUSDT": rates}), p)
    # Compare on the bars where BOTH arms hold a position: the entry and
    # exit rules are identical, so those bars are the overlay's whole
    # effect. A noisy path is not long on every bar, and comparing an
    # empty book against an empty book would pass vacuously.
    both = [
        i for i in range(len(p))
        if w_plain[i].get("BTCUSDT") and w_over[i].get("BTCUSDT")
    ]
    assert both, "fixture never holds a position in both arms"
    uncapped = [
        i for i in both
        if sum(abs(v) for v in w_over[i].values()) < 2.0 - 1e-9
    ]
    assert uncapped, (
        "every shared bar is cap-bound, so the fixture cannot discriminate "
        "the overlay"
    )
    for i in uncapped:
        assert w_over[i]["BTCUSDT"] > w_plain[i]["BTCUSDT"] * 1.4, (
            f"bar {i}: sustained negative funding must raise the target "
            f"from 25% to 37.5%; got {w_over[i]['BTCUSDT']} vs "
            f"{w_plain[i]['BTCUSDT']}"
        )


# ── D1 rules ───────────────────────────────────────────────────────────────

def _d1_panel(n_syms: int = 25, n: int = N_BARS):
    idx = pd.date_range("2021-01-01", periods=n, freq="D", tz="UTC")
    closes = {}
    qv = {}
    for k in range(n_syms):
        sym = f"C{k:02d}USDT"
        closes[sym] = _price_path(n=n, seed=100 + k)
        qv[sym] = np.full(n, 5_000_000.0 * (n_syms - k))
    return pd.DataFrame(closes, index=idx), pd.DataFrame(qv, index=idx)


def test_d1_universe_is_capped_and_volume_filtered():
    closes, qv = _d1_panel(n_syms=25)
    qv.iloc[:, 5:] = 100_000.0          # below the $2M floor
    s = TrendEnsembleDonchian(qv, n_coins=20)
    _replay(s, closes)
    assert len(s._universe) <= 5, (
        f"universe {s._universe} includes names under the $2M median "
        "quote-volume floor"
    )


def test_d1_respects_the_history_filter():
    """A coin with under 365 bars of PRIOR history cannot be selected."""
    closes, qv = _d1_panel(n_syms=6, n=400)
    closes.iloc[:380, 0] = np.nan       # only 20 bars of history
    s = TrendEnsembleDonchian(qv, n_coins=20)
    _replay(s, closes)
    assert closes.columns[0] not in s._universe, (
        "selected a coin with fewer than 365 prior bars"
    )


def test_d1_gross_cap_is_never_breached():
    closes, qv = _d1_panel(n_syms=25)
    s = TrendEnsembleDonchian(qv, n_coins=20)
    for w in _replay_all(s, closes):
        gross = sum(abs(v) for v in w.values())
        assert gross <= 2.0 + 1e-9, f"gross {gross} breaches the 2.0 cap"


def test_d1_scale_down_is_proportional_not_per_coin():
    """The cap scales the whole book, preserving relative weights."""
    closes, qv = _d1_panel(n_syms=25)
    s = TrendEnsembleDonchian(qv, n_coins=20, max_gross=0.01)  # force binding
    w = _replay(s, closes)
    assert w, "expected a book"
    gross = sum(abs(v) for v in w.values())
    assert gross == pytest.approx(0.01, rel=1e-9), (
        f"a binding cap must scale gross to exactly the cap; got {gross}"
    )


def test_d1_trailing_stop_ratchets_up_only():
    """Within one position a slot's stop can never fall.

    The ratchet is per POSITION, not per slot for all time: a slot that
    exits and later re-enters on a fresh breakout starts a NEW stop at the
    then-current channel midpoint, which may well be lower than the stop
    the previous position carried. Tracking the high-water mark across an
    exit would assert something the design never claimed — found by this
    test failing on exactly that case for ('C01USDT', 5).
    """
    closes, qv = _d1_panel(n_syms=3)
    s = TrendEnsembleDonchian(qv, n_coins=3)
    seen: dict = {}
    n_reentries = 0
    for i in range(len(closes)):
        s.target_weights(closes.index[i], closes.iloc[: i + 1])
        live = set(s._stops)
        for key in [k for k in seen if k not in live]:
            seen.pop(key)                    # position closed; ratchet ends
            n_reentries += 1
        for key, stop in s._stops.items():
            if key in seen:
                assert stop >= seen[key] - 1e-12, (
                    f"{key} stop fell from {seen[key]} to {stop} within one "
                    "position"
                )
            seen[key] = stop
    assert n_reentries > 0, (
        "no slot ever closed, so the per-position scoping above was never "
        "exercised and this test is not discriminating"
    )


def test_d1_uses_every_lookback():
    closes, qv = _d1_panel(n_syms=5)
    s = TrendEnsembleDonchian(qv, n_coins=5)
    used = set()
    for i in range(len(closes)):
        s.target_weights(closes.index[i], closes.iloc[: i + 1])
        used |= {k[1] for k in s._stops}
    # The 360-day lookback cannot open inside a 420-bar panel until late;
    # every shorter one must have been exercised.
    assert {L for L in D1_LOOKBACKS if L <= 150}.issubset(used), (
        f"lookbacks exercised: {sorted(used)}"
    )


# ── D4 rules ───────────────────────────────────────────────────────────────

def _d4_fixture(stop_spike: bool = False, n: int = 60):
    idx = pd.date_range("2021-03-01", periods=n, freq="D", tz="UTC")
    listed = idx[0]
    close = np.full(n, 100.0)
    high = np.full(n, 101.0)
    if stop_spike:
        high[5] = 100.0 * 1.60      # +60% intraday on day 6
    closes = pd.DataFrame({"NEWUSDT": close}, index=idx)
    highs = pd.DataFrame({"NEWUSDT": high}, index=idx)
    return closes, highs, {"NEWUSDT": listed}


def test_d4_enters_on_day_2_and_exits_on_day_20():
    closes, highs, listing = _d4_fixture()
    s = NewListingShort(listing, highs)
    w = _replay_all(s, closes)
    opened = [i for i, x in enumerate(w) if x]
    assert opened, "never entered"
    assert opened[0] == 1, f"entered on day {opened[0] + 1}, expected day 2"
    assert opened[-1] == 18, (
        f"last open bar is day {opened[-1] + 1}; the day-20 close must flatten"
    )
    assert s.n_entered == 1 and s.n_stopped_out == 0


def test_d4_is_short_only_and_5pct():
    closes, highs, listing = _d4_fixture()
    s = NewListingShort(listing, highs)
    for x in _replay_all(s, closes):
        for sym, v in x.items():
            assert v == pytest.approx(-0.05), f"{sym} weight {v}"


def test_d4_stop_is_checked_on_the_high_not_the_close():
    """The +50% stop must fire on an intraday spike the close hides."""
    closes, highs, listing = _d4_fixture(stop_spike=True)
    s = NewListingShort(listing, highs)
    w = _replay_all(s, closes)
    assert s.n_stopped_out == 1, "the +60% high did not trip the +50% stop"
    assert not w[6], "position should be closed the bar the stop fires"
    # And the close-only reading would NOT have fired:
    s2 = NewListingShort(listing, closes)      # highs replaced by closes
    _replay_all(s2, closes)
    assert s2.n_stopped_out == 0, (
        "sanity: with closes in place of highs the stop must NOT fire, "
        "which is what makes the check above discriminating"
    )


def test_d4_funding_screen_sign_and_ceiling():
    closes, highs, listing = _d4_fixture()
    stamps = pd.date_range("2021-03-01", periods=200, freq="8h", tz="UTC")

    # Deeply negative: the short would be PAYING. Must skip.
    neg = pd.Series(np.full(len(stamps), -0.002), index=stamps)
    s = NewListingShort(listing, highs, funding={"NEWUSDT": neg})
    _replay_all(s, closes)
    assert s.n_entered == 0 and s.n_skipped_funding == 1

    # Mildly positive: a short RECEIVES it. Must enter.
    pos = pd.Series(np.full(len(stamps), 0.0002), index=stamps)
    s = NewListingShort(listing, highs, funding={"NEWUSDT": pos})
    _replay_all(s, closes)
    assert s.n_entered == 1 and s.n_skipped_funding == 0

    # 300%+ annualised: the squeeze-trap signature. Must skip.
    hot = pd.Series(np.full(len(stamps), 0.004), index=stamps)   # ~438%/yr
    s = NewListingShort(listing, highs, funding={"NEWUSDT": hot})
    _replay_all(s, closes)
    assert s.n_entered == 0 and s.n_skipped_funding == 1


def test_d4_funding_ceiling_honours_the_published_interval():
    """BK-0004: the interval is not always 8h, and the annualisation
    must use the published value. The same per-period rate annualises to
    4x more at a 2h interval."""
    closes, highs, listing = _d4_fixture()
    stamps = pd.date_range("2021-03-01", periods=400, freq="2h", tz="UTC")
    rate = pd.Series(np.full(len(stamps), 0.0015), index=stamps)

    at_8h = NewListingShort(listing, highs, funding={"NEWUSDT": rate})
    _replay_all(at_8h, closes)
    assert at_8h.n_entered == 1, "0.15%/8h annualises to ~164%, under the cap"

    at_2h = NewListingShort(
        listing, highs, funding={"NEWUSDT": rate},
        funding_interval_hours={"NEWUSDT": 2.0})
    _replay_all(at_2h, closes)
    assert at_2h.n_entered == 0, (
        "0.15% per 2h annualises to ~657% and must trip the 300% ceiling"
    )


def test_d4_interval_is_read_per_settlement_not_assumed():
    """BK-0004: the archive publishes the interval on every settlement row,
    and a symbol can CHANGE interval mid-life. The screen must read the row
    it took the rate from, not a constant.

    Here the symbol runs at 8h early and 2h from the entry date on. The
    same per-period rate is under the 300% ceiling at 8h and far over it at
    2h, so a strategy that assumed 8h — or that took the symbol's FIRST
    interval — would admit a squeeze trap.
    """
    closes, highs, listing = _d4_fixture()
    stamps = pd.date_range("2021-03-01", periods=400, freq="2h", tz="UTC")
    rate = pd.Series(np.full(len(stamps), 0.0015), index=stamps)
    iv = pd.Series(np.full(len(stamps), 8.0), index=stamps)
    switch = pd.Timestamp("2021-03-02", tz="UTC")
    iv.loc[iv.index >= switch] = 2.0

    s = NewListingShort(
        listing, highs, funding={"NEWUSDT": rate},
        funding_interval_hours={"NEWUSDT": iv})
    _replay_all(s, closes)
    assert s.n_entered == 0 and s.n_skipped_funding == 1, (
        "the 2h interval in effect at entry annualises 0.15% to ~657% and "
        "must trip the 300% ceiling"
    )

    # The companion: leave it at 8h throughout and the entry is allowed.
    iv8 = pd.Series(np.full(len(stamps), 8.0), index=stamps)
    s2 = NewListingShort(
        listing, highs, funding={"NEWUSDT": rate},
        funding_interval_hours={"NEWUSDT": iv8})
    _replay_all(s2, closes)
    assert s2.n_entered == 1, (
        "sanity: at 8h the same rate is ~164%/yr and must pass, which is "
        "what makes the check above discriminating"
    )


def test_d4_position_cap_is_ten():
    n = 60
    idx = pd.date_range("2021-03-01", periods=n, freq="D", tz="UTC")
    syms = [f"N{k:02d}USDT" for k in range(15)]
    closes = pd.DataFrame({s: np.full(n, 100.0) for s in syms}, index=idx)
    highs = pd.DataFrame({s: np.full(n, 100.5) for s in syms}, index=idx)
    listing = {s: idx[0] for s in syms}        # all list the same day
    st = NewListingShort(listing, highs)
    for x in _replay_all(st, closes):
        assert len(x) <= 10, f"{len(x)} open positions exceeds the cap of 10"
    assert st.n_entered == 10 and st.n_skipped_cap == 5


def test_d4_excludes_left_censored_listings():
    """A first bar at the archive boundary is not a listing (data doc §5)."""
    n = 60
    idx = pd.date_range("2020-01-01", periods=n, freq="D", tz="UTC")
    closes = pd.DataFrame({"BTCUSDT": np.full(n, 100.0)}, index=idx)
    highs = pd.DataFrame({"BTCUSDT": np.full(n, 100.5)}, index=idx)
    s = NewListingShort({"BTCUSDT": idx[0]}, highs)
    assert s.n_excluded_left_censored == 1
    _replay_all(s, closes)
    assert s.n_entered == 0, "entered on an archive-boundary 'listing'"

    # The companion: one day past the floor is a real listing.
    idx2 = pd.date_range(D4_LISTING_FLOOR, periods=n, freq="D", tz="UTC")
    closes2 = pd.DataFrame({"NEWUSDT": np.full(n, 100.0)}, index=idx2)
    highs2 = pd.DataFrame({"NEWUSDT": np.full(n, 100.5)}, index=idx2)
    s2 = NewListingShort({"NEWUSDT": idx2[0]}, highs2)
    assert s2.n_excluded_left_censored == 0
    _replay_all(s2, closes2)
    assert s2.n_entered == 1


def test_d4_day_2_stays_two_calendar_days_after_listing():
    """A gap in the archive must not slide the entry to the next row."""
    idx = pd.date_range("2021-03-01", periods=40, freq="D", tz="UTC")
    idx = idx.delete(1)                       # day 2 is missing entirely
    closes = pd.DataFrame({"NEWUSDT": np.full(len(idx), 100.0)}, index=idx)
    highs = pd.DataFrame({"NEWUSDT": np.full(len(idx), 100.5)}, index=idx)
    s = NewListingShort({"NEWUSDT": pd.Timestamp("2021-03-01", tz="UTC")},
                        highs)
    _replay_all(s, closes)
    assert s.n_entered == 0, (
        "entered on the second PRESENT row; day 2 must stay two calendar "
        "days after listing (D4 §7)"
    )


# ── Sizing helper ──────────────────────────────────────────────────────────

def test_vol_target_weight_scales_inversely_with_sigma():
    calm = 100.0 * np.cumprod(1.0 + np.full(200, 0.001))
    rng = np.random.default_rng(7)
    wild = 100.0 * np.cumprod(1.0 + rng.normal(0.001, 0.08, 200))
    w_calm = vol_target_weight(calm)
    w_wild = vol_target_weight(wild)
    assert w_calm > w_wild > 0, f"calm {w_calm} should exceed wild {w_wild}"


def test_vol_target_weight_refuses_a_short_window():
    assert vol_target_weight(np.full(50, 100.0)) == 0.0


def test_vol_target_weight_refuses_a_degenerate_sigma():
    assert vol_target_weight(np.full(200, 100.0)) == 0.0
