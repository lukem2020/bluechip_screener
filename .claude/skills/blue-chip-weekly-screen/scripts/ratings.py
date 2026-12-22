#!/usr/bin/env python3
"""TradingView-style technical ratings for one instrument (standard library only).

Reproduces the method behind TradingView's "Technicals" gauges: 11 oscillators and 15 moving averages
each vote Buy, Neutral or Sell by TradingView's published Technical Ratings rules; each group's rating is
the average vote (Buy +1, Neutral 0, Sell -1), the summary is the average of the two groups, and the
value maps to Strong sell / Sell / Neutral / Buy / Strong buy. Pivots are weekly (previous calendar week,
Monday to Sunday UTC), as TradingView shows them on the 4h timeframe; checked against a GOOGLX 4h
screenshot to within rounding.

Indicator values can differ slightly from TradingView's (seeding of averages, data revisions); the votes
and labels are what the screen uses. Indicators without enough bars are left out of the vote.

Rows are [t, open, high, low, close, volume]; volume is optional (VWMA is left out without it).
"""

import datetime as dt
import math
from types import SimpleNamespace

LABELS = ("Strong sell", "Sell", "Neutral", "Buy", "Strong buy")
VOTE_VALUE = {"Buy": 1, "Neutral": 0, "Sell": -1}


# ------------------------------------------------------------------ series helpers

def sma(v, n):
    out = [None] * len(v)
    for i in range(n - 1, len(v)):
        window = v[i - n + 1:i + 1]
        if all(x is not None for x in window):
            out[i] = sum(window) / n
    return out


def ema(v, n):
    """EMA seeded with the first available value (as Pine's ta.ema does)."""
    a, out, prev = 2 / (n + 1), [None] * len(v), None
    for i, x in enumerate(v):
        if x is None:
            continue
        prev = x if prev is None else a * x + (1 - a) * prev
        out[i] = prev
    return out


def rma(v, n):
    """Wilder's moving average, seeded with the SMA of the first n values (Pine's ta.rma)."""
    out, prev, buf = [None] * len(v), None, []
    for i, x in enumerate(v):
        if x is None:
            continue
        if prev is None:
            buf.append(x)
            if len(buf) == n:
                prev = sum(buf) / n
                out[i] = prev
            continue
        prev = (prev * (n - 1) + x) / n
        out[i] = prev
    return out


def wma(v, n):
    out, w = [None] * len(v), n * (n + 1) / 2
    for i in range(n - 1, len(v)):
        window = v[i - n + 1:i + 1]
        if all(x is not None for x in window):
            out[i] = sum(x * (k + 1) for k, x in enumerate(window)) / w
    return out


def hma(v, n):
    half, full = wma(v, n // 2), wma(v, n)
    diff = [None if a is None or b is None else 2 * a - b for a, b in zip(half, full)]
    return wma(diff, int(math.sqrt(n)))


def vwma(closes, volumes, n):
    out = [None] * len(closes)
    for i in range(n - 1, len(closes)):
        vol = volumes[i - n + 1:i + 1]
        if any(x is None for x in vol) or sum(vol) <= 0:
            continue
        out[i] = sum(c * x for c, x in zip(closes[i - n + 1:i + 1], vol)) / sum(vol)
    return out


def _window(v, n, fn):
    out = [None] * len(v)
    for i in range(n - 1, len(v)):
        w = v[i - n + 1:i + 1]
        if all(x is not None for x in w):
            out[i] = fn(w)
    return out


def highest(v, n):
    return _window(v, n, max)


def lowest(v, n):
    return _window(v, n, min)


def rsi_series(c, n=14):
    up = [None] + [max(c[i] - c[i - 1], 0.0) for i in range(1, len(c))]
    dn = [None] + [max(c[i - 1] - c[i], 0.0) for i in range(1, len(c))]
    au, ad = rma(up, n), rma(dn, n)
    return [None if a is None or b is None else (100.0 if b == 0 else 100 - 100 / (1 + a / b)) for a, b in zip(au, ad)]


def stoch_k(src_c, src_h, src_l, n):
    hh, ll = highest(src_h, n), lowest(src_l, n)
    return [None if hh[i] is None or src_c[i] is None or hh[i] == ll[i] else
            100 * (src_c[i] - ll[i]) / (hh[i] - ll[i]) for i in range(len(src_c))]


def _last(v, back=0):
    i = len(v) - 1 - back
    return v[i] if i >= 0 else None


# ------------------------------------------------------------------ votes (TradingView rules)

def _rsi(now, prev):
    if now is None or prev is None:
        return None
    if now < 30 and now > prev:
        return "Buy"
    if now > 70 and now < prev:
        return "Sell"
    return "Neutral"


def _stoch(k, d, k_prev, d_prev):
    if None in (k, d, k_prev, d_prev):
        return None
    if k < 20 and k_prev <= d_prev and k > d:
        return "Buy"
    if k > 80 and k_prev >= d_prev and k < d:
        return "Sell"
    return "Neutral"


def _cci(now, prev):
    if now is None or prev is None:
        return None
    if now < -100 and now > prev:
        return "Buy"
    if now > 100 and now < prev:
        return "Sell"
    return "Neutral"


def _adx(adx, pdi, mdi, pdi_prev, mdi_prev):
    if None in (adx, pdi, mdi, pdi_prev, mdi_prev):
        return None
    if adx > 20 and pdi_prev <= mdi_prev and pdi > mdi:
        return "Buy"
    if adx > 20 and pdi_prev >= mdi_prev and pdi < mdi:
        return "Sell"
    return "Neutral"


def _ao(last3):
    if len(last3) < 3 or any(x is None for x in last3):
        return None
    a2, a1, a0 = last3
    if (a1 < 0 <= a0) or (a0 > 0 and a1 > 0 and a2 > 0 and a2 > a1 < a0):
        return "Buy"
    if (a1 > 0 >= a0) or (a0 < 0 and a1 < 0 and a2 < 0 and a2 < a1 > a0):
        return "Sell"
    return "Neutral"


def _momentum(now, prev):
    if now is None or prev is None:
        return None
    return "Buy" if now > prev else "Sell" if now < prev else "Neutral"


def _macd(main, signal):
    if main is None or signal is None:
        return None
    return "Buy" if main > signal else "Sell" if main < signal else "Neutral"


def _stoch_rsi(uptrend, k, d, k_prev, d_prev):
    if None in (uptrend, k, d, k_prev, d_prev):
        return None
    if not uptrend and k < 20 and d < 20 and k_prev <= d_prev and k > d:
        return "Buy"
    if uptrend and k > 80 and d > 80 and k_prev >= d_prev and k < d:
        return "Sell"
    return "Neutral"


def _williams(now, prev):
    if now is None or prev is None:
        return None
    if now < -80 and now > prev:
        return "Buy"
    if now > -20 and now < prev:
        return "Sell"
    return "Neutral"


def _bull_bear(uptrend, bear, bear_prev, bull, bull_prev):
    if None in (uptrend, bear, bear_prev, bull, bull_prev):
        return None
    if uptrend and bear < 0 and bear > bear_prev:
        return "Buy"
    if not uptrend and bull > 0 and bull < bull_prev:
        return "Sell"
    return "Neutral"


def _ultimate(v):
    if v is None:
        return None
    return "Buy" if v > 70 else "Sell" if v < 30 else "Neutral"


def _ma(ma_value, price):
    if ma_value is None or price is None:
        return None
    return "Buy" if ma_value < price else "Sell" if ma_value > price else "Neutral"


def _ichimoku(price, base, conv_now, conv_prev, price_prev, lead1, lead2):
    if None in (price, base, conv_now, conv_prev, price_prev, lead1, lead2):
        return None
    if base < price and conv_prev <= price_prev and conv_now > price and lead1 > price and lead1 > lead2:
        return "Buy"
    if base > price and conv_prev >= price_prev and conv_now < price and lead1 < price and lead1 < lead2:
        return "Sell"
    return "Neutral"


votes = SimpleNamespace(rsi=_rsi, stoch=_stoch, cci=_cci, adx=_adx, ao=_ao, momentum=_momentum, macd=_macd,
                        stoch_rsi=_stoch_rsi, williams=_williams, bull_bear=_bull_bear, ultimate=_ultimate,
                        ma=_ma, ichimoku=_ichimoku)


# ------------------------------------------------------------------ ratings

def label(value):
    if value > 0.5:
        return "Strong buy"
    if value > 0.1:
        return "Buy"
    if value >= -0.1:
        return "Neutral"
    if value >= -0.5:
        return "Sell"
    return "Strong sell"


def group_rating(vote_list):
    counted = [v for v in vote_list if v is not None]
    counts = {"sell": counted.count("Sell"), "neutral": counted.count("Neutral"), "buy": counted.count("Buy")}
    value = sum(VOTE_VALUE[v] for v in counted) / len(counted) if counted else 0.0
    return {"value": round(value, 4), "label": label(value), "counts": counts}


def summary_rating(osc, ma):
    value = (osc["value"] + ma["value"]) / 2
    counts = {k: osc["counts"][k] + ma["counts"][k] for k in ("sell", "neutral", "buy")}
    return {"value": round(value, 4), "label": label(value), "counts": counts}


def signal(summary_label):
    """The per-stock rule chosen for the screen: BUY on Buy or Strong buy, SELL on Sell or Strong sell."""
    if summary_label in ("Buy", "Strong buy"):
        return "BUY"
    if summary_label in ("Sell", "Strong sell"):
        return "SELL"
    return "NEUTRAL"


# ------------------------------------------------------------------ pivots

def pivots_from(prev_high, prev_low, prev_close, prev_open, cur_open):
    h, l_, c = prev_high, prev_low, prev_close
    r = h - l_
    p = (h + l_ + c) / 3
    classic = {"S3": p - 2 * r, "S2": p - r, "S1": 2 * p - h, "P": p, "R1": 2 * p - l_, "R2": p + r, "R3": p + 2 * r}
    fib = {"S3": p - r, "S2": p - 0.618 * r, "S1": p - 0.382 * r, "P": p,
           "R1": p + 0.382 * r, "R2": p + 0.618 * r, "R3": p + r}
    cam = {"S3": c - r * 1.1 / 4, "S2": c - r * 1.1 / 6, "S1": c - r * 1.1 / 12, "P": p,
           "R1": c + r * 1.1 / 12, "R2": c + r * 1.1 / 6, "R3": c + r * 1.1 / 4}
    wp = (h + l_ + 2 * cur_open) / 4
    woodie = {"S3": l_ - 2 * (h - wp), "S2": wp - r, "S1": 2 * wp - h, "P": wp,
              "R1": 2 * wp - l_, "R2": wp + r, "R3": h + 2 * (wp - l_)}
    x = (2 * h + l_ + c) if c > prev_open else (h + 2 * l_ + c) if c < prev_open else (h + l_ + 2 * c)
    dm = {"S1": x / 2 - h, "P": x / 4, "R1": x / 2 - l_}
    rnd = lambda d: {k: round(val, 2) for k, val in d.items()}  # noqa: E731
    return {"classic": rnd(classic), "fibonacci": rnd(fib), "camarilla": rnd(cam), "woodie": rnd(woodie), "dm": rnd(dm)}


def _week_start(ts):
    d = dt.datetime.fromtimestamp(ts, dt.timezone.utc)
    monday = (d - dt.timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(monday.timestamp())


def weekly_pivots(rows):
    """Pivots from the previous calendar week (Monday to Sunday UTC) and this week's open."""
    if not rows:
        return None
    this_week = _week_start(rows[-1][0])
    prev = [r for r in rows if this_week - 7 * 86400 <= r[0] < this_week]
    cur = [r for r in rows if r[0] >= this_week]
    if not prev:
        return None
    cur_open = cur[0][1] if cur else prev[-1][4]
    pv = pivots_from(max(r[2] for r in prev), min(r[3] for r in prev), prev[-1][4], prev[0][1], cur_open)
    first = dt.datetime.fromtimestamp(this_week - 7 * 86400, dt.timezone.utc)
    pv["period"] = f"{first:%Y-%m-%d} to {first + dt.timedelta(days=6):%Y-%m-%d}"
    return pv


# ------------------------------------------------------------------ full rating

def rate(rows):
    """TradingView-style ratings for one instrument from its bars (oldest first)."""
    o = [r[1] for r in rows]
    h = [r[2] for r in rows]
    l_ = [r[3] for r in rows]
    c = [r[4] for r in rows]
    v = [r[5] if len(r) > 5 else None for r in rows]
    price, price_prev = _last(c), _last(c, 1)
    sma50 = _last(sma(c, 50))
    uptrend = None if sma50 is None else price > sma50

    osc = []
    rs = rsi_series(c, 14)
    osc.append(("RSI(14)", _last(rs), _rsi(_last(rs), _last(rs, 1))))

    k = sma(stoch_k(c, h, l_, 14), 3)
    d = sma(k, 3)
    osc.append(("Stochastic %K(14,3,3)", _last(k), _stoch(_last(k), _last(d), _last(k, 1), _last(d, 1))))

    tp = [(a + b + x) / 3 for a, b, x in zip(h, l_, c)]
    tp_sma = sma(tp, 20)
    cci = [None] * len(tp)
    for i in range(19, len(tp)):
        md = sum(abs(x - tp_sma[i]) for x in tp[i - 19:i + 1]) / 20
        cci[i] = 0.0 if md == 0 else (tp[i] - tp_sma[i]) / (0.015 * md)
    osc.append(("CCI(20)", _last(cci), _cci(_last(cci), _last(cci, 1))))

    tr = [h[0] - l_[0]] + [max(h[i] - l_[i], abs(h[i] - c[i - 1]), abs(l_[i] - c[i - 1])) for i in range(1, len(c))]
    pdm = [0.0] + [(h[i] - h[i - 1]) if (h[i] - h[i - 1]) > (l_[i - 1] - l_[i]) and (h[i] - h[i - 1]) > 0 else 0.0
                   for i in range(1, len(c))]
    mdm = [0.0] + [(l_[i - 1] - l_[i]) if (l_[i - 1] - l_[i]) > (h[i] - h[i - 1]) and (l_[i - 1] - l_[i]) > 0 else 0.0
                   for i in range(1, len(c))]
    atr14, p14, m14 = rma(tr, 14), rma(pdm, 14), rma(mdm, 14)
    pdi = [None if a is None or not a else 100 * b / a for a, b in zip(atr14, p14)]
    mdi = [None if a is None or not a else 100 * b / a for a, b in zip(atr14, m14)]
    dx = [None if a is None or b is None or a + b == 0 else 100 * abs(a - b) / (a + b) for a, b in zip(pdi, mdi)]
    adx = rma(dx, 14)
    osc.append(("ADX(14)", _last(adx), _adx(_last(adx), _last(pdi), _last(mdi), _last(pdi, 1), _last(mdi, 1))))

    med = [(a + b) / 2 for a, b in zip(h, l_)]
    ao = [None if a is None or b is None else a - b for a, b in zip(sma(med, 5), sma(med, 34))]
    osc.append(("Awesome Oscillator", _last(ao), _ao([_last(ao, 2), _last(ao, 1), _last(ao)])))

    mom = [None] * 10 + [c[i] - c[i - 10] for i in range(10, len(c))]
    osc.append(("Momentum(10)", _last(mom), _momentum(_last(mom), _last(mom, 1))))

    macd = [a - b for a, b in zip(ema(c, 12), ema(c, 26))]
    sig = ema(macd, 9)
    osc.append(("MACD(12,26)", _last(macd), _macd(_last(macd), _last(sig))))

    srsi_k = sma(stoch_k(rs, rs, rs, 14), 3)
    srsi_d = sma(srsi_k, 3)
    osc.append(("Stochastic RSI Fast(3,3,14,14)", _last(srsi_k),
                _stoch_rsi(uptrend, _last(srsi_k), _last(srsi_d), _last(srsi_k, 1), _last(srsi_d, 1))))

    hh14, ll14 = highest(h, 14), lowest(l_, 14)
    wr = [None if hh14[i] is None or hh14[i] == ll14[i] else -100 * (hh14[i] - c[i]) / (hh14[i] - ll14[i])
          for i in range(len(c))]
    osc.append(("Williams %R(14)", _last(wr), _williams(_last(wr), _last(wr, 1))))

    e13 = ema(c, 13)
    bull = [a - b for a, b in zip(h, e13)]
    bear = [a - b for a, b in zip(l_, e13)]
    osc.append(("Bull Bear Power", _last(bull) + _last(bear),
                _bull_bear(uptrend, _last(bear), _last(bear, 1), _last(bull), _last(bull, 1))))

    bp = [c[0] - l_[0]] + [c[i] - min(l_[i], c[i - 1]) for i in range(1, len(c))]
    trr = [h[0] - l_[0]] + [max(h[i], c[i - 1]) - min(l_[i], c[i - 1]) for i in range(1, len(c))]

    def avg(n):
        if len(c) < n or sum(trr[-n:]) == 0:
            return None
        return sum(bp[-n:]) / sum(trr[-n:])

    a7, a14, a28 = avg(7), avg(14), avg(28)
    uo = None if None in (a7, a14, a28) else 100 * (4 * a7 + 2 * a14 + a28) / 7
    osc.append(("Ultimate Oscillator(7,14,28)", uo, _ultimate(uo)))

    mas = []
    for n in (10, 20, 30, 50, 100, 200):
        e, s = _last(ema(c, n)) if len(c) >= n else None, _last(sma(c, n))
        mas.append((f"EMA{n}", e, _ma(e, price)))
        mas.append((f"SMA{n}", s, _ma(s, price)))
    conv = [None if a is None else (a + b) / 2 for a, b in zip(highest(h, 9), lowest(l_, 9))]
    base = [None if a is None else (a + b) / 2 for a, b in zip(highest(h, 26), lowest(l_, 26))]
    lead1_now = (conv[-27] + base[-27]) / 2 if len(c) >= 27 and conv[-27] is not None and base[-27] is not None else None
    hh52, ll52 = highest(h, 52), lowest(l_, 52)
    lead2_now = (hh52[-27] + ll52[-27]) / 2 if len(c) >= 78 and hh52[-27] is not None else None
    mas.append(("Ichimoku Base Line(9,26,52,26)", _last(base),
                _ichimoku(price, _last(base), _last(conv), _last(conv, 1), price_prev, lead1_now, lead2_now)))
    vw = _last(vwma(c, v, 20))
    mas.append(("VWMA(20)", vw, _ma(vw, price)))
    hull = _last(hma(c, 9))
    mas.append(("Hull MA(9)", hull, _ma(hull, price)))

    def pack(items):
        return [{"name": nme, "value": None if val is None else round(val, 4), "vote": vt} for nme, val, vt in items]

    osc_r = group_rating([x[2] for x in osc])
    ma_r = group_rating([x[2] for x in mas])
    summ = summary_rating(osc_r, ma_r)
    return {
        "price": price,
        "oscillators": dict(osc_r, indicators=pack(osc)),
        "moving_averages": dict(ma_r, indicators=pack(mas)),
        "summary": summ,
        "signal": signal(summ["label"]),
        "pivots": weekly_pivots(rows),
        "trend_reference": "uptrend = close above SMA50 (used by Stochastic RSI and Bull Bear Power votes)",
    }
