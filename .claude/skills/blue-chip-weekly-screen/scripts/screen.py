#!/usr/bin/env python3
"""Blue Chip+ weekly screen engine (standard library only).

Fetches 4h bars (the default timeframe; daily is an option) from Kraken's free public API, builds the weighted
basket, computes EMA20/EMA50/RSI14/ATR14 and breadth, and applies the skill's
BUY / WAIT / SELL rules for the basket and the separate ANTX rules. It prints a
JSON report. It never places trades and it does not check macro events: a BUY
is always returned with macro_check_required=true, and the caller must veto it
if a major event (CPI, FOMC, jobs data) falls within 48 hours.

Usage:
  python3 -I screen.py                       # live Kraken data
  python3 -I screen.py --save-data data.json # also save the raw bars
  python3 -I screen.py --input-json data.json --as-of 2026-12-17
"""

import argparse
import datetime as dt
import hashlib
import json
import math
import sys
import time
import urllib.request

KRAKEN = "https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval}"
DAY = 86400
H4 = 4 * 3600

# Bundle weights (Luno Blue Chip+). ANTX is tactical and outside the basket.
WEIGHTS = {
    "NVDAxUSD": 0.10, "GOOGLxUSD": 0.10, "AAPLxUSD": 0.10, "MSFTxUSD": 0.10,
    "AMZNxUSD": 0.10, "METAxUSD": 0.10, "SPCXxUSD": 0.10,
    "XXBTZUSD": 0.20, "XETHZUSD": 0.10,
}
ANTX = "ANTxUSD"
TIMING_PAIRS = {"XXBTZUSD": "BTC", "NVDAxUSD": "NVDA", "ANTxUSD": "ANTX"}
NAMES = {
    "NVDAxUSD": "NVDA", "GOOGLxUSD": "GOOGL", "AAPLxUSD": "AAPL", "MSFTxUSD": "MSFT",
    "AMZNxUSD": "AMZN", "METAxUSD": "META", "SPCXxUSD": "SPCX",
    "XXBTZUSD": "BTC", "XETHZUSD": "ETH", "ANTxUSD": "ANTX",
}
MIN_BASKET_BARS = 60
MIN_BASKET_WEIGHT = 0.70      # below this share of the bundle: NO_VERDICT
STALE_4H_SECONDS = 12 * 3600  # 4h timing older than this is dropped

# One timeframe for the basket, every asset and ANTX. 4h is the default; daily stays available.
TIMEFRAMES = {"4h": H4, "1d": DAY}
INTERVAL_MINUTES = {"4h": 240, "1d": 1440}
DEFAULT_TIMEFRAME = "4h"
STALE_SLACK = {"4h": 3 * H4, "1d": DAY}   # tolerated delay beyond the newest closed bar


def dataset_timeframe(dataset):
    """Timeframe of a dataset; older datasets saved with a "daily" key are daily."""
    if dataset.get("timeframe") in TIMEFRAMES:
        return dataset["timeframe"]
    return "1d" if "daily" in dataset and "main" not in dataset else DEFAULT_TIMEFRAME


def main_bars(dataset):
    """The bars the basket and every asset use ("main"; "daily" in older datasets)."""
    return dataset["main"] if "main" in dataset else dataset.get("daily", {})


class DataError(Exception):
    """Kraken returned an error or no usable data."""


def validate_rows(pair, rows):
    """Reject impossible bars instead of using them (fail closed).

    Each row must be [t, o, h, l, c] with finite positive prices,
    low <= min(open, close) <= max(open, close) <= high, and strictly
    increasing timestamps.
    """
    prev_t = None
    for r in rows:
        if not isinstance(r, (list, tuple)) or len(r) < 5:
            raise DataError(f"{pair}: malformed bar {r!r}")
        t, o, h, l_, c = r[0], r[1], r[2], r[3], r[4]
        prices = (o, h, l_, c)
        if not all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in prices):
            raise DataError(f"{pair}: non-positive or non-finite price at {t}")
        if not l_ <= min(o, c) <= max(o, c) <= h:
            raise DataError(f"{pair}: inconsistent OHLC at {t}")
        if prev_t is not None and t <= prev_t:
            raise DataError(f"{pair}: timestamps not increasing at {t}")
        prev_t = t
    return rows


# ---------------------------------------------------------------- data

def is_tokenized(pair):
    """Crypto pairs start with X (XXBTZUSD, XETHZUSD); stocks and ANTX are tokenized."""
    return not pair.startswith("X")


def fetch_ohlc(pair, interval):
    """Closed bars [t, o, h, l, c, volume] for one pair; the still-forming last bar is dropped."""
    url = KRAKEN.format(pair=pair, interval=interval)
    if is_tokenized(pair):
        url += "&asset_class=tokenized_asset"
    with urllib.request.urlopen(url, timeout=20) as resp:
        payload = json.load(resp)
    if payload.get("error"):
        raise DataError(f"{pair}: {payload['error']}")
    keys = [k for k in payload.get("result", {}) if k != "last"]
    if not keys:
        raise DataError(f"{pair}: no bars returned")
    try:
        rows = [[int(r[0])] + [float(x) for x in r[1:5]] + [float(r[6])] for r in payload["result"][keys[0]][:-1]]
    except (IndexError, TypeError, ValueError) as exc:
        raise DataError(f"{pair}: unreadable bars ({exc})") from exc
    for r in rows:
        if len(r) < 5:
            raise DataError(f"{pair}: malformed bar {r!r}")
    return validate_rows(pair, rows)


def fetch_all(timeframe=DEFAULT_TIMEFRAME, pause=1.0):
    """Fetch every pair on one timeframe (plus 4h timing bars when that is not 4h). Returns (dataset, missing)."""
    data = {"timeframe": timeframe, "main": {}}
    missing = []
    jobs = [("main", p, INTERVAL_MINUTES[timeframe]) for p in list(WEIGHTS) + [ANTX]]
    if timeframe != "4h":
        data["4h"] = {}
        jobs += [("4h", p, 240) for p in TIMING_PAIRS]
    for kind, pair, interval in jobs:
        try:
            data[kind][pair] = fetch_ohlc(pair, interval)
        except (DataError, OSError, ValueError) as exc:
            missing.append(f"{kind} {pair}: {exc}")
        if pause:
            time.sleep(pause)
    return data, missing


# ---------------------------------------------------------- indicators

def ema(values, n):
    """Exponential moving average, alpha 2/(n+1), seeded with the first value."""
    a = 2 / (n + 1)
    out = [values[0]]
    for v in values[1:]:
        out.append(a * v + (1 - a) * out[-1])
    return out


def rsi(values, n=14):
    """Wilder RSI; None until n changes are available."""
    out = [None] * len(values)
    gain = loss = 0.0
    for i in range(1, len(values)):
        d = values[i] - values[i - 1]
        g, l_ = max(d, 0.0), max(-d, 0.0)
        if i <= n:
            gain += g / n
            loss += l_ / n
        else:
            gain = (gain * (n - 1) + g) / n
            loss = (loss * (n - 1) + l_) / n
        if i >= n:
            out[i] = 100.0 if loss == 0 else 100 - 100 / (1 + gain / loss)
    return out


def _is_flat(r):
    """A bar with no trading at all: open = high = low = close."""
    return r[1] == r[2] == r[3] == r[4]


def atr(rows, n=14, skip_flat=True):
    """Wilder ATR over [t, o, h, l, c] rows; None until n true ranges exist.

    With skip_flat (the default), bars with no trading at all (open = high = low = close) are left out, so
    thin 4h tokenised-stock bars overnight and at weekends do not shrink the ATR; the value is carried
    forward over them. A move across a flat stretch still counts, because each true range uses the
    previous bar's close.
    """
    out = [None] * len(rows)
    count, total, a = 0, 0.0, None
    for i, r in enumerate(rows):
        if skip_flat and _is_flat(r):
            out[i] = a
            continue
        h, l_ = r[2], r[3]
        tr = h - l_ if i == 0 else max(h - l_, abs(h - rows[i - 1][4]), abs(l_ - rows[i - 1][4]))
        count += 1
        if count < n:
            total += tr
        elif count == n:
            a = (total + tr) / n
        else:
            a = (a * (n - 1) + tr) / n
        out[i] = a
    return out


# --------------------------------------------------------------- basket

def build_basket(data, weights, step=DAY):
    """Weighted basket index [t, o, h, l, c] starting at 100, on bars of `step` seconds.

    The basket starts when every long-history asset (at least half the longest
    history) has data. Each day uses the assets that have bars on both the
    previous and the current day, with weights renormalised over them, so a
    short-history asset joins on its second bar.
    """
    have = {p: rows for p, rows in data.items() if p in weights and rows}
    if not have:
        return []
    longest = max(len(r) for r in have.values())
    core = [p for p, r in have.items() if len(r) >= longest / 2]
    start = max(have[p][0][0] for p in core)
    end = min(have[p][-1][0] for p in core)
    by_t = {p: {r[0]: r for r in rows} for p, rows in have.items()}
    idx = [[start, 100.0, 100.0, 100.0, 100.0]]
    t = start + step
    while t <= end:
        prev = t - step
        avail = [p for p in have if prev in by_t[p] and t in by_t[p]]
        if avail:
            total = sum(weights[p] for p in avail)
            pc = idx[-1][4]
            o = h = l_ = c = 0.0
            for p in avail:
                w = weights[p] / total
                base = by_t[p][prev][4]
                bar = by_t[p][t]
                o += w * bar[1] / base
                h += w * bar[2] / base
                l_ += w * bar[3] / base
                c += w * bar[4] / base
            idx.append([t, pc * o, pc * h, pc * l_, pc * c])
        t += step
    return idx


# ------------------------------------------------------------- decisions

def basket_verdict(s):
    """Apply the skill's basket rules to a snapshot dict.

    Keys: close, ema20, ema50, rsi, atr, breadth_up, breadth_n.
    """
    frac = s["breadth_up"] / s["breadth_n"] if s["breadth_n"] else 0.0
    out = {"verdict": "WAIT", "reason": "no rule met", "macro_check_required": False}
    uptrend = s["close"] > s["ema50"] and s["ema20"] > s["ema50"]
    if s["rsi"] > 75 or s["close"] > s["ema20"] + 2 * s["atr"]:
        out.update(verdict="SELL", reason="take-profit")
    elif s["close"] < s["ema50"] and frac < 5 / 9:
        out.update(verdict="SELL", reason="trend-break")
    elif (uptrend and abs(s["close"] - s["ema20"]) <= s["atr"]
          and 40 <= s["rsi"] <= 55 and frac >= 6 / 9):
        out.update(verdict="BUY", reason="pullback in uptrend", macro_check_required=True)
    elif uptrend and (s["rsi"] > 65 or s["close"] > s["ema20"] + s["atr"]):
        out.update(reason="uptrend but extended", pullback_level=round(s["ema20"], 2))
    return out


def asset_verdict(s):
    """One asset's own verdict, on the same rules as the basket. Keys: close, ema20, ema50, rsi, atr.

    BUY   pullback in an uptrend: close and EMA20 above EMA50, within 1 ATR of EMA20, RSI 40-55
    HOLD  uptrend, not in a pullback (for example extended)
    SELL  take-profit (RSI above 75 or more than 2 ATR above EMA20) or trend-break (close and EMA20 below EMA50)
    WAIT  mixed trend (close and EMA20 on different sides of EMA50)
    """
    if any(s.get(k) is None for k in ("close", "ema20", "ema50", "rsi", "atr")):
        return {"verdict": "INSUFFICIENT_DATA", "reason": "not enough bars"}
    if s["rsi"] > 75 or s["close"] > s["ema20"] + 2 * s["atr"]:
        return {"verdict": "SELL", "reason": "take-profit"}
    if s["close"] < s["ema50"] and s["ema20"] < s["ema50"]:
        return {"verdict": "SELL", "reason": "trend-break"}
    uptrend = s["close"] > s["ema50"] and s["ema20"] > s["ema50"]
    if uptrend and abs(s["close"] - s["ema20"]) <= s["atr"] and 40 <= s["rsi"] <= 55:
        return {"verdict": "BUY", "reason": "pullback in uptrend"}
    if uptrend:
        return {"verdict": "HOLD", "reason": "uptrend, not in a pullback"}
    return {"verdict": "WAIT", "reason": "mixed trend"}


# Bundle vote: a second bundle verdict built from the per-asset verdicts, for comparison with the basket rule.
# These thresholds are provisional and must be tested before the vote could replace the basket verdict.
VOTE_UPTREND_MIN = 0.60       # share of the bundle in an uptrend (BUY or HOLD)
VOTE_SETUP_MIN = 0.30         # share of the bundle in a BUY setup
VOTE_SELL_MIN = 0.50          # share of the bundle with a SELL signal


def bundle_vote(asset_verdicts):
    """Weighted vote of per-asset verdicts ({pair: {"verdict": ...}}) using the bundle weights."""
    counted = {p: v["verdict"] for p, v in asset_verdicts.items()
               if p in WEIGHTS and v["verdict"] in ("BUY", "HOLD", "SELL", "WAIT")}
    total = sum(WEIGHTS[p] for p in counted)
    out = {"role": "comparison only; the basket verdict is the bundle verdict", "weight_counted": round(total, 4),
           "macro_check_required": False}
    if total < MIN_BASKET_WEIGHT:
        out.update(verdict="NO_VERDICT", reason=f"only {total:.0%} of the bundle has a verdict")
        return out
    share = lambda kinds: sum(WEIGHTS[p] for p, v in counted.items() if v in kinds) / total  # noqa: E731
    up, setup, sell = share(("BUY", "HOLD")), share(("BUY",)), share(("SELL",))
    out.update(uptrend_share=round(up, 4), setup_share=round(setup, 4), sell_share=round(sell, 4))
    if sell >= VOTE_SELL_MIN:
        out.update(verdict="SELL", reason=f"{sell:.0%} of the bundle signals SELL")
    elif up >= VOTE_UPTREND_MIN and setup >= VOTE_SETUP_MIN:
        out.update(verdict="BUY", reason=f"{up:.0%} in uptrend, {setup:.0%} in a BUY setup",
                   macro_check_required=True)
    else:
        out.update(verdict="WAIT", reason=f"{up:.0%} in uptrend, {setup:.0%} in a BUY setup, {sell:.0%} SELL")
    return out


def antx_verdict(s):
    """ANTX 4h rules. Keys: close, prev_close, ema10, ema50, rsi, high60.

    "Near the recent high" is taken as within 2% of the 60-bar 4h high.
    """
    lo, hi = sorted((s["ema10"], s["ema50"]))
    if s["close"] < s["ema50"]:
        v, why = "TREND_BROKEN", "4h close below 4h EMA50"
    elif s["rsi"] > 75 or s["close"] >= 0.98 * s["high60"]:
        v, why = "SELL", "4h RSI above 75 or price near the recent high"
    elif lo <= s["close"] <= hi and 40 <= s["rsi"] <= 55 and s["close"] > s["prev_close"]:
        v, why = "BUY", "pullback to the EMA10-EMA50 zone with a 4h close back up"
    else:
        v, why = "WAIT", "not in the buy zone"
    return {"verdict": v, "reason": why, "entry_zone": [round(lo, 2), round(hi, 2)],
            "stop_below": round(s["ema50"], 2), "take_profit_near": round(s["high60"], 2)}


# ------------------------------------------------------------ evaluation

def _cut(rows, limit):
    return [r for r in rows if r[0] <= limit]


def _r(x, n=2):
    return None if x is None else round(x, n)


def _engine_sha256():
    with open(__file__, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def evaluate(dataset, as_of=None, now=None):
    """Full screen report from a dataset {"daily": {pair: rows}, "4h": {pair: rows}}.

    as_of is the open time (unix seconds, UTC) of the last daily bar to use. 4h
    bars are used only if they closed by the end of that day, so a past-dated
    run cannot see later data. now (unix seconds) turns on the staleness checks
    for a live run. Invalid or stale data is excluded and reported, never used;
    if less than MIN_BASKET_WEIGHT of the bundle remains, the basket verdict is
    NO_VERDICT.
    """
    timeframe = dataset_timeframe(dataset)
    step = TIMEFRAMES[timeframe]
    daily = main_bars(dataset)          # the main bars (4h by default); name kept from the daily version
    four = dataset.get("4h") or ({p: daily[p] for p in TIMING_PAIRS if p in daily} if timeframe == "4h" else {})
    if as_of is not None:
        daily = {p: _cut(r, as_of) for p, r in daily.items()}
        four = {p: [b for b in r if b[0] + H4 <= as_of + step] for p, r in four.items()}
    daily = {p: r for p, r in daily.items() if r}

    invalid, stale, stale_4h = [], [], []
    for p in list(daily):
        try:
            validate_rows(p, daily[p])
        except DataError:
            invalid.append(NAMES.get(p, p))
            del daily[p]
    if now is not None:
        newest_closed = (int(now) // step) * step - step
        for p in list(daily):
            if daily[p][-1][0] < newest_closed - STALE_SLACK[timeframe]:
                stale.append(NAMES.get(p, p))
                del daily[p]
        for p in list(four):
            if four[p] and four[p][-1][0] + H4 < now - STALE_4H_SECONDS:
                stale_4h.append(TIMING_PAIRS.get(p, p))
                four[p] = []
    for p in list(four):
        try:
            validate_rows(p, four[p])
        except DataError:
            invalid.append(f"{TIMING_PAIRS.get(p, p)} 4h")
            four[p] = []
    missing = [NAMES[p] for p in WEIGHTS if p not in daily and NAMES[p] not in invalid + stale]
    available = sum(w for p, w in WEIGHTS.items() if p in daily)
    if available < MIN_BASKET_WEIGHT:
        status = "FAILED"
    elif missing or invalid or stale:
        status = "PARTIAL"
    else:
        status = "OK"
    data_quality = {"status": status, "basket_weight_available": round(available, 4),
                    "missing": missing, "stale": stale, "invalid": invalid, "stale_4h": stale_4h}

    assets = {}
    for p, rows in daily.items():
        closes = [r[4] for r in rows]
        e20, e50, rs, at = ema(closes, 20)[-1], ema(closes, 50)[-1], rsi(closes)[-1], atr(rows)[-1]
        enough = len(rows) >= MIN_BASKET_BARS
        assets[p] = {
            "name": NAMES.get(p, p), "bars": len(rows), "close": _r(closes[-1]),
            "ema20": _r(e20), "ema50": _r(e50),
            "dist_ema20_pct": _r(100 * (closes[-1] / e20 - 1)),
            "above_ema50": closes[-1] > e50 if len(rows) >= 50 else None,
            "rsi": _r(rs, 1), "atr": _r(at),
            "verdict": asset_verdict({"close": closes[-1], "ema20": e20, "ema50": e50,
                                      "rsi": rs if enough else None, "atr": at if enough else None}),
        }

    counted = [p for p in WEIGHTS if p in assets and assets[p]["bars"] >= 50]
    above = [p for p in counted if assets[p]["above_ema50"]]
    breadth = {"up": len(above), "n": len(counted), "above_ema50": [NAMES[p] for p in above]}

    idx = build_basket(daily, WEIGHTS, step)
    if status == "FAILED":
        basket = {"verdict": "NO_VERDICT", "macro_check_required": False,
                  "reason": f"only {available:.0%} of the bundle has valid, current data"}
    elif len(idx) < MIN_BASKET_BARS:
        basket = {"verdict": "INSUFFICIENT_DATA", "reason": f"{len(idx)} basket bars",
                  "macro_check_required": False}
    else:
        c = [r[4] for r in idx]
        snap = {"close": c[-1], "ema20": ema(c, 20)[-1], "ema50": ema(c, 50)[-1],
                "rsi": rsi(c)[-1], "atr": atr(idx)[-1],
                "breadth_up": breadth["up"], "breadth_n": breadth["n"]}
        basket = basket_verdict(snap)
        basket.update({k: _r(v) for k, v in snap.items() if k not in ("breadth_up", "breadth_n")})
        basket["close_vs_ema20_atr"] = _r((snap["close"] - snap["ema20"]) / snap["atr"])
        per_day = DAY // step
        back = lambda days: c[-(days * per_day + 1)] if len(c) > days * per_day else c[0]  # noqa: E731
        basket["change_5d_pct"] = _r(100 * (c[-1] / back(5) - 1))
        basket["change_20d_pct"] = _r(100 * (c[-1] / back(20) - 1))
        basket["atr_method"] = f"Wilder ATR14 on weighted {timeframe} OHLC, flat no-trade bars excluded"

    timing = {}
    for p, label in TIMING_PAIRS.items():
        rows = four.get(p) or []
        if len(rows) < 51:
            continue
        cl = [r[4] for r in rows]
        timing[label] = {"close": _r(cl[-1]), "prev_close": _r(cl[-2]),
                         "ema10": _r(ema(cl, 10)[-1]), "ema50": _r(ema(cl, 50)[-1]),
                         "rsi": _r(rsi(cl)[-1], 1),
                         "high60": _r(max(r[2] for r in rows[-60:])),
                         "low60": _r(min(r[3] for r in rows[-60:])),
                         "last_bar": rows[-1][0]}
    antx = (antx_verdict(timing["ANTX"]) if "ANTX" in timing
            else {"verdict": "UNAVAILABLE", "reason": "no 4h ANTX data"})

    in_basket = [p for p in counted]
    ranked = sorted(in_basket, key=lambda p: assets[p]["dist_ema20_pct"])
    last_daily = max((r[-1][0] for r in daily.values()), default=None)
    last_4h = max((r[-1][0] for r in four.values() if r), default=None)
    return {
        "data_source": "Kraken public API (free, no key)",
        "engine_sha256": _engine_sha256(),
        "timeframe": timeframe,
        "data_quality": data_quality,
        "last_bar": last_daily,
        "last_bar_utc": _utc(last_daily),
        "last_daily_bar": last_daily,          # older name for last_bar, kept for existing readers
        "last_daily_bar_utc": _utc(last_daily),
        "last_4h_bar_utc": _utc(last_4h),
        "basket": basket,
        "breadth": breadth,
        "bundle_vote": bundle_vote({p: assets[p]["verdict"] for p in WEIGHTS if p in assets}),
        "most_extended": NAMES[ranked[-1]] if ranked else None,
        "most_pulled_back": NAMES[ranked[0]] if ranked else None,
        "assets": assets,
        "timing_4h": timing,
        "antx": antx,
    }


def _utc(ts):
    return None if ts is None else dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


# ------------------------------------------------------------------ CLI

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-json", help="Use a saved dataset instead of fetching from Kraken")
    ap.add_argument("--save-data", help="Write the fetched raw bars to this file")
    ap.add_argument("--as-of", help="Use only bars up to this date, YYYY-MM-DD (UTC)")
    ap.add_argument("--timeframe", choices=sorted(TIMEFRAMES), default=DEFAULT_TIMEFRAME,
                    help="Bar size for the basket, every asset and ANTX (default 4h)")
    ap.add_argument("--output", help="Write the report here as well as to stdout")
    args = ap.parse_args(argv)

    missing = []
    try:
        if args.input_json:
            with open(args.input_json, encoding="utf-8") as fh:
                dataset = json.load(fh)
        else:
            dataset, missing = fetch_all(timeframe=args.timeframe)
            if args.save_data:
                with open(args.save_data, "w", encoding="utf-8") as fh:
                    json.dump(dataset, fh)
    except (OSError, ValueError) as exc:
        print(f"ERROR: could not load data: {exc}", file=sys.stderr)
        return 1
    if not main_bars(dataset):
        print("ERROR: no bars. If api.kraken.com is blocked by the network policy, say so; "
              "do not try other hosts. Details: " + "; ".join(missing), file=sys.stderr)
        return 1

    as_of = None
    if args.as_of:
        as_of = int(dt.datetime.strptime(args.as_of, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp())
    live = not args.input_json and as_of is None
    report = evaluate(dataset, as_of, now=time.time() if live else None)
    report["data_quality"]["fetch_errors"] = missing
    text = json.dumps(report, indent=2)
    print(text)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
