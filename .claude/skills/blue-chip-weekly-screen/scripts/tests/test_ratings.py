"""TradingView-style technical ratings: indicator maths, per-indicator votes, group ratings and pivots."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import ratings  # noqa: E402

H4 = 4 * 3600
MON = 1_797_811_200            # 2026-12-21 00:00 UTC, a Monday


# ---------- moving averages ----------

def test_sma_wma_hma_vwma():
    v = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert ratings.sma(v, 3)[-1] == pytest.approx(9)
    assert ratings.wma(v, 3)[-1] == pytest.approx((8 * 1 + 9 * 2 + 10 * 3) / 6)
    assert ratings.sma(v, 20)[-1] is None
    assert ratings.vwma([10, 20], [1, 3], 2)[-1] == pytest.approx(17.5)
    assert ratings.vwma([10, 20], [0, 0], 2)[-1] is None            # no volume: no value
    hull = ratings.hma(list(range(1, 31)), 9)[-1]
    assert hull == pytest.approx(30, abs=1e-9)                       # Hull MA tracks a straight line exactly


# ---------- the rating scale ----------

@pytest.mark.parametrize("value, label", [
    (1.0, "Strong buy"), (0.51, "Strong buy"), (0.5, "Buy"), (0.11, "Buy"), (0.1, "Neutral"),
    (0.0, "Neutral"), (-0.1, "Neutral"), (-0.11, "Sell"), (-0.5, "Sell"), (-0.51, "Strong sell"),
])
def test_label_thresholds(value, label):
    assert ratings.label(value) == label


def test_screenshot_counts_give_the_screenshot_labels():
    # GOOGLX 4h: oscillators 2 sell / 9 neutral / 0 buy, MAs 0 / 1 / 14, summary Buy
    osc = ratings.group_rating(["Sell"] * 2 + ["Neutral"] * 9)
    ma = ratings.group_rating(["Neutral"] + ["Buy"] * 14)
    assert osc["label"] == "Sell" and osc["counts"] == {"sell": 2, "neutral": 9, "buy": 0}
    assert ma["label"] == "Strong buy"
    summary = ratings.summary_rating(osc, ma)
    assert summary["label"] == "Buy" and summary["counts"] == {"sell": 2, "neutral": 10, "buy": 14}


def test_missing_indicators_are_left_out_of_the_vote():
    assert ratings.group_rating(["Buy", None, "Buy"])["counts"] == {"sell": 0, "neutral": 0, "buy": 2}


# ---------- individual oscillator votes (TradingView rules) ----------

def test_oscillator_vote_rules():
    v = ratings.votes
    assert v.rsi(25, 22) == "Buy" and v.rsi(25, 28) == "Neutral" and v.rsi(75, 78) == "Sell" and v.rsi(64, 60) == "Neutral"
    assert v.stoch(15, 12, 13, 14) == "Buy" and v.stoch(85, 88, 87, 86) == "Sell" and v.stoch(50, 40, 45, 45) == "Neutral"
    assert v.cci(-120, -130) == "Buy" and v.cci(120, 130) == "Sell" and v.cci(81, 70) == "Neutral"
    assert v.adx(25, 20, 18, 17, 19) == "Buy" and v.adx(25, 18, 20, 19, 17) == "Sell" and v.adx(43, 30, 10, 29, 11) == "Neutral"
    assert v.ao([-1, -0.5, 0.2]) == "Buy" and v.ao([1, 0.5, -0.2]) == "Sell" and v.ao([2, 1, 3]) == "Buy"
    assert v.ao([9, 10, 9.53]) == "Neutral"
    assert v.momentum(6.67, 7.0) == "Sell" and v.momentum(7, 6) == "Buy"
    assert v.macd(4.0, 4.5) == "Sell" and v.macd(4.5, 4.0) == "Buy"
    assert v.stoch_rsi(False, 15, 12, 13, 14) == "Buy" and v.stoch_rsi(True, 15, 12, 13, 14) == "Neutral"
    assert v.stoch_rsi(True, 85, 88, 87, 86) == "Sell"
    assert v.williams(-85, -90) == "Buy" and v.williams(-15, -10) == "Sell" and v.williams(-34, -40) == "Neutral"
    assert v.bull_bear(True, -1.0, -2.0, 3.0, 4.0) == "Buy" and v.bull_bear(False, -1.0, -2.0, 3.0, 4.0) == "Sell"
    assert v.ultimate(75) == "Buy" and v.ultimate(25) == "Sell" and v.ultimate(60.18) == "Neutral"


def test_ma_vote_and_ichimoku_vote():
    assert ratings.votes.ma(290.57, 291.0) == "Buy" and ratings.votes.ma(292.0, 291.0) == "Sell"
    assert ratings.votes.ma(None, 291.0) is None
    # Ichimoku is usually Neutral: it needs every condition at once
    assert ratings.votes.ichimoku(price=291, base=285.77, conv_now=292, conv_prev=289, price_prev=290,
                                  lead1=280, lead2=279) == "Neutral"
    assert ratings.votes.ichimoku(price=291, base=285, conv_now=292, conv_prev=289, price_prev=290,
                                  lead1=295, lead2=290) == "Buy"


# ---------- pivots: reproduce the GOOGLX screenshot exactly ----------

def test_weekly_pivots_match_tradingview_screenshot():
    # previous week H/L/C from Kraken GOOGLx (Dec 14-20), previous week open 270.16, this week open 284.87
    pv = ratings.pivots_from(prev_high=286.41, prev_low=258.50, prev_close=285.52, prev_open=270.16, cur_open=284.87)
    assert pv["classic"] == pytest.approx({"S3": 221.00, "S2": 248.91, "S1": 267.22, "P": 276.81,
                                           "R1": 295.12, "R2": 304.72, "R3": 332.63}, abs=0.03)
    assert pv["fibonacci"]["R1"] == pytest.approx(287.47, abs=0.03) and pv["fibonacci"]["S2"] == pytest.approx(259.57, abs=0.03)
    assert pv["camarilla"]["R3"] == pytest.approx(293.20, abs=0.03) and pv["camarilla"]["S1"] == pytest.approx(282.97, abs=0.03)
    assert pv["woodie"] == pytest.approx({"S3": 243.02, "S2": 250.76, "S1": 270.92, "P": 278.67,
                                          "R1": 298.83, "R2": 306.58, "R3": 326.74}, abs=0.03)
    assert pv["dm"] == pytest.approx({"S1": 272.02, "P": 279.22, "R1": 299.92}, abs=0.03)


def test_pivots_use_the_previous_calendar_week():
    rows = []
    t = MON - 7 * 86400                                     # previous week, Monday 00:00
    for i in range(42):                                      # 7 days of 4h bars
        rows.append([t + i * H4, 100, 110 if i == 5 else 105, 90 if i == 9 else 95, 101, 1])
    rows.append([MON, 102, 103, 101, 102, 1])                # this week's first bar
    pv = ratings.weekly_pivots(rows)
    assert pv["period"] == "2026-12-14 to 2026-12-20"
    assert pv["classic"]["P"] == pytest.approx((110 + 90 + 101) / 3, abs=0.01)


# ---------- full rating on bars ----------

def bars(n, step=H4, drift=0.002):
    out, prev = [], 100.0
    for i in range(n):
        c = 100 * (1 + drift * i) * (1 + 0.01 * ((i % 7) - 3) / 3)
        out.append([MON - (n - 1 - i) * step, prev, max(prev, c) * 1.004, min(prev, c) * 0.996, c, 10 + i % 5])
        prev = c
    return out


def test_rate_gives_all_26_indicators_on_enough_bars():
    r = ratings.rate(bars(260))
    assert len(r["oscillators"]["indicators"]) == 11 and len(r["moving_averages"]["indicators"]) == 15
    assert r["summary"]["label"] in ratings.LABELS
    assert r["moving_averages"]["label"] in ("Buy", "Strong buy")      # steady uptrend: price above its MAs
    assert set(r["pivots"]) >= {"classic", "fibonacci", "camarilla", "woodie", "dm", "period"}


def test_rate_leaves_out_long_averages_without_enough_bars():
    r = ratings.rate(bars(120))
    ma = {i["name"]: i for i in r["moving_averages"]["indicators"]}
    assert ma["SMA200"]["vote"] is None and ma["EMA200"]["vote"] is None
    assert r["moving_averages"]["counts"]["buy"] + r["moving_averages"]["counts"]["sell"] + \
        r["moving_averages"]["counts"]["neutral"] <= 13


def test_signal_rule_buy_or_sell_from_summary():
    assert ratings.signal("Strong buy") == "BUY" and ratings.signal("Buy") == "BUY"
    assert ratings.signal("Neutral") == "NEUTRAL"
    assert ratings.signal("Sell") == "SELL" and ratings.signal("Strong sell") == "SELL"


# ---------- golden check against a real TradingView screenshot ----------

def test_reproduces_tradingview_googlx_4h_technicals():
    import json
    fx = json.loads((Path(__file__).parent / "fixtures" / "googlx_4h_tradingview_check.json").read_text())
    r = ratings.rate(fx["rows"])
    assert (r["oscillators"]["label"], r["oscillators"]["counts"]) == ("Sell", {"sell": 2, "neutral": 9, "buy": 0})
    assert (r["moving_averages"]["label"], r["moving_averages"]["counts"]) == ("Strong buy", {"sell": 0, "neutral": 1, "buy": 14})
    assert (r["summary"]["label"], r["summary"]["counts"]) == ("Buy", {"sell": 2, "neutral": 10, "buy": 14})
    vals = {i["name"]: i["value"] for i in r["oscillators"]["indicators"] + r["moving_averages"]["indicators"]}
    tv = {"EMA10": 290.57, "SMA10": 290.83, "EMA20": 287.66, "Hull MA(9)": 291.62, "MACD(12,26)": 4.00, "RSI(14)": 64.41,
          "ADX(14)": 43.01, "Williams %R(14)": -34.49, "Ultimate Oscillator(7,14,28)": 60.18}
    for name, value in tv.items():
        assert vals[name] == pytest.approx(value, abs=0.6), name
