"""Per-asset verdicts for each bundle asset, and the comparison bundle vote built from them."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import screen  # noqa: E402
from test_timeframe import four_hour_dataset  # noqa: E402


def snap(**kw):
    base = dict(close=100, ema20=100, ema50=95, rsi=50, atr=2)
    base.update(kw)
    return base


@pytest.mark.parametrize("kw, verdict, reason", [
    ({}, "BUY", "pullback in uptrend"),
    (dict(rsi=62), "HOLD", "uptrend, not in a pullback"),
    (dict(close=101.5, rsi=58), "HOLD", "uptrend, not in a pullback"),
    (dict(rsi=76), "SELL", "take-profit"),
    (dict(close=104.5), "SELL", "take-profit"),
    (dict(close=93, ema20=94), "SELL", "trend-break"),
    (dict(close=96, ema20=94), "WAIT", "mixed trend"),          # price back above EMA50, EMA20 still below
    (dict(close=94, ema20=96), "WAIT", "mixed trend"),          # dipped under EMA50, EMA20 still above
])
def test_asset_verdict_rules(kw, verdict, reason):
    v = screen.asset_verdict(snap(**kw))
    assert (v["verdict"], v["reason"]) == (verdict, reason)


def test_asset_verdict_needs_enough_data():
    assert screen.asset_verdict(snap(atr=None))["verdict"] == "INSUFFICIENT_DATA"


def vote(verdicts):
    return screen.bundle_vote({a: {"verdict": v} for a, v in verdicts.items()})


ALL = list(screen.WEIGHTS)


def test_vote_buy_needs_broad_uptrend_and_enough_setups():
    v = {p: "HOLD" for p in ALL}
    v["XXBTZUSD"] = "BUY"            # 20%
    v["XETHZUSD"] = "BUY"            # 10%  -> setups 30%, uptrend 100%
    out = vote(v)
    assert out["verdict"] == "BUY" and out["setup_share"] == pytest.approx(0.30)
    assert out["uptrend_share"] == pytest.approx(1.0) and out["macro_check_required"] is True


def test_vote_waits_when_setups_are_too_few():
    v = {p: "HOLD" for p in ALL}
    v["NVDAxUSD"] = "BUY"
    v["GOOGLxUSD"] = "BUY"           # 20% setups only
    assert vote(v)["verdict"] == "WAIT"


def test_vote_waits_when_uptrend_is_too_narrow():
    v = {p: "WAIT" for p in ALL}
    for p in ("XXBTZUSD", "XETHZUSD", "NVDAxUSD"):    # 40% uptrend, all setups
        v[p] = "BUY"
    assert vote(v)["verdict"] == "WAIT"


def test_vote_sells_when_half_the_bundle_signals_sell():
    v = {p: "HOLD" for p in ALL}
    for p in ("XXBTZUSD", "XETHZUSD", "NVDAxUSD", "GOOGLxUSD"):   # 50%
        v[p] = "SELL"
    out = vote(v)
    assert out["verdict"] == "SELL" and out["sell_share"] == pytest.approx(0.5)


def test_vote_renormalises_over_assets_with_verdicts():
    v = {p: "HOLD" for p in ALL}
    v["XXBTZUSD"] = "INSUFFICIENT_DATA"
    out = vote(v)
    assert out["weight_counted"] == pytest.approx(0.8) and out["uptrend_share"] == pytest.approx(1.0)


def test_report_has_per_asset_verdicts_and_bundle_vote_but_basket_verdict_unchanged():
    ds = four_hour_dataset()
    rep = screen.evaluate(ds)
    for p in screen.WEIGHTS:
        assert rep["assets"][p]["verdict"]["verdict"] in {"BUY", "HOLD", "SELL", "WAIT", "INSUFFICIENT_DATA"}
    assert rep["bundle_vote"]["verdict"] in {"BUY", "SELL", "WAIT", "NO_VERDICT"}
    assert rep["bundle_vote"]["role"] == "comparison only; the basket verdict is the bundle verdict"
    assert rep["basket"]["verdict"] in {"BUY", "WAIT", "SELL"}
