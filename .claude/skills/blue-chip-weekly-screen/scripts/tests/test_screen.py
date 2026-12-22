"""Offline tests for the Blue Chip+ screen engine. No network is used."""

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import screen  # noqa: E402

DAY = 86400
T0 = 1_750_000_000 - (1_750_000_000 % DAY)


def bars(closes, start=T0, step=DAY, spread=0.01):
    """Synthetic OHLC rows [t, o, h, l, c] from a close path."""
    out = []
    prev = closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append([start + i * step, o, max(o, c) * (1 + spread), min(o, c) * (1 - spread), c])
        prev = c
    return out


# ---------- indicators ----------

def test_ema_matches_hand_calculation():
    # span 3 -> alpha 0.5, seeded with the first value
    assert screen.ema([2, 4, 6], 3) == [2, 3, 4.5]


def test_rsi_is_100_on_a_steady_rise_and_50_on_alternating_moves():
    assert screen.rsi(list(range(1, 40)), 14)[-1] == 100
    alt = [10 + (i % 2) for i in range(60)]
    assert screen.rsi(alt, 14)[-1] == pytest.approx(50, abs=2)


def test_rsi_has_no_value_before_enough_bars():
    assert screen.rsi(list(range(10)), 14)[-1] is None


def test_atr_of_constant_range_equals_that_range():
    rows = [[T0 + i * DAY, 100, 101, 99, 100] for i in range(30)]
    assert screen.atr(rows, 14)[-1] == pytest.approx(2)


# ---------- basket ----------

def test_basket_weights_and_renormalises_over_available_assets():
    a = bars([100, 110, 110])          # +10% then flat
    b = bars([50, 50, 25])             # flat then -50%
    data = {"A": a, "B": b}
    weights = {"A": 0.75, "B": 0.25}
    idx = screen.build_basket(data, weights)
    closes = [r[4] for r in idx]
    assert closes[0] == 100
    assert closes[1] == pytest.approx(107.5)            # 0.75*10%
    assert closes[2] == pytest.approx(107.5 * 0.875)    # 0.25*-50%


def test_short_history_asset_joins_later_with_renormalised_weight():
    long_ = bars([100] * 300)
    short = bars([10, 20], start=T0 + 298 * DAY)        # joins on the last two days
    idx = screen.build_basket({"L": long_, "S": short}, {"L": 0.5, "S": 0.5})
    assert len(idx) == 300
    assert idx[-1][4] == pytest.approx(150)             # L flat, S +100% at half weight


# ---------- decision rules ----------

def snap(**kw):
    base = dict(close=100, ema20=100, ema50=95, rsi=50, atr=2, breadth_up=7, breadth_n=9)
    base.update(kw)
    return base


def test_buy_needs_uptrend_pullback_rsi_band_and_breadth():
    v = screen.basket_verdict(snap())
    assert v["verdict"] == "BUY"
    assert v["macro_check_required"] is True


@pytest.mark.parametrize("kw", [
    dict(breadth_up=5),            # breadth below 6/9
    dict(rsi=60),                  # RSI outside 40-55
    dict(close=104),               # more than 1 ATR above EMA20
    dict(close=95.5, ema20=94.5),  # EMA20 below EMA50 (close still above EMA50)
])
def test_buy_fails_when_any_condition_is_missing(kw):
    assert screen.basket_verdict(snap(**kw))["verdict"] == "WAIT"


def test_sell_take_profit_on_rsi_or_extension():
    assert screen.basket_verdict(snap(rsi=76))["reason"] == "take-profit"
    assert screen.basket_verdict(snap(close=104.5))["reason"] == "take-profit"


def test_sell_trend_break_needs_both_close_below_ema50_and_low_breadth():
    assert screen.basket_verdict(snap(close=94, ema20=96, breadth_up=4))["reason"] == "trend-break"
    assert screen.basket_verdict(snap(close=94, ema20=96, breadth_up=5))["verdict"] == "WAIT"


def test_extended_uptrend_gives_wait_with_pullback_level():
    v = screen.basket_verdict(snap(close=101.5, rsi=68))
    assert v["verdict"] == "WAIT"
    assert v["pullback_level"] == 100


def test_antx_rules():
    f = screen.antx_verdict
    assert f(dict(close=148, prev_close=147, ema10=150, ema50=145, rsi=50, high60=160))["verdict"] == "BUY"
    assert f(dict(close=148, prev_close=149, ema10=150, ema50=145, rsi=50, high60=160))["verdict"] == "WAIT"
    assert f(dict(close=150, prev_close=149, ema10=149, ema50=140, rsi=78, high60=160))["verdict"] == "SELL"
    assert f(dict(close=157, prev_close=156, ema10=150, ema50=140, rsi=60, high60=159))["verdict"] == "SELL"
    assert f(dict(close=138, prev_close=139, ema10=142, ema50=140, rsi=45, high60=160))["verdict"] == "TREND_BROKEN"


# ---------- data fetch ----------

class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_uses_asset_class_for_stocks_only_and_drops_forming_bar(monkeypatch):
    seen = []

    def fake_urlopen(url, timeout):
        seen.append((url, timeout))
        rows = [[T0, "1", "2", "0.5", "1.5", "1.4", "10", 3], [T0 + DAY, "1.5", "2", "1", "1.8", "1.7", "5", 2]]
        return FakeResp(json.dumps({"error": [], "result": {"P": rows, "last": 0}}).encode())

    monkeypatch.setattr(screen.urllib.request, "urlopen", fake_urlopen)
    got = screen.fetch_ohlc("NVDAxUSD", 1440)
    assert "asset_class=tokenized_asset" in seen[0][0] and seen[0][1] == 20
    assert got == [[T0, 1.0, 2.0, 0.5, 1.5, 10.0]]
    screen.fetch_ohlc("XXBTZUSD", 240)
    assert "asset_class" not in seen[1][0] and "interval=240" in seen[1][0]


def test_fetch_raises_on_kraken_error(monkeypatch):
    monkeypatch.setattr(
        screen.urllib.request, "urlopen",
        lambda url, timeout: FakeResp(json.dumps({"error": ["EGeneral:Invalid arguments"], "result": {}}).encode()),
    )
    with pytest.raises(screen.DataError):
        screen.fetch_ohlc("NOPE", 1440)


# ---------- full evaluation ----------

def make_dataset(n=260):
    daily = {}
    for k, p in enumerate(screen.WEIGHTS):
        path = [100 * (1 + 0.002 * i) * (1 + 0.01 * ((i + k) % 5 - 2)) for i in range(n)]
        daily[p] = bars(path)
    four_h = {p: bars([100 + (i % 7) for i in range(120)], step=4 * 3600) for p in screen.TIMING_PAIRS}
    daily["ANTxUSD"] = bars([100 + i for i in range(40)], start=T0 + (n - 40) * DAY)
    return {"daily": daily, "4h": four_h}


def test_evaluate_returns_complete_report():
    rep = screen.evaluate(make_dataset())
    assert rep["basket"]["verdict"] in {"BUY", "WAIT", "SELL"}
    assert set(rep["assets"]) == set(screen.WEIGHTS) | {"ANTxUSD"}
    assert rep["breadth"]["n"] == 9
    assert {"BTC", "NVDA", "ANTX"} <= set(rep["timing_4h"])
    assert rep["antx"]["verdict"] in {"BUY", "WAIT", "SELL", "TREND_BROKEN"}


def test_as_of_cutoff_ignores_later_bars():
    ds = make_dataset()
    cutoff = T0 + 200 * DAY
    early = screen.evaluate(ds, as_of=cutoff)
    # changing bars after the cutoff must not change the result
    for rows in ds["daily"].values():
        for r in rows:
            if r[0] > cutoff:
                r[4] *= 3
    assert screen.evaluate(ds, as_of=cutoff)["basket"] == early["basket"]
    assert early["last_daily_bar"] <= cutoff
