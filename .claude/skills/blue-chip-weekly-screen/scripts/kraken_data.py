#!/usr/bin/env python3
"""Kraken data layer for the Blue Chip+ per-stock screen (standard library only).

Fetches OHLC bars from Kraken's free public API (no key), validates them and offers the small helpers the
screen, backtest, canary and shadow log share. It makes no trading decision.

Pairs (verified 2026-12-21): the tokenised stocks and ANTX need asset_class=tokenized_asset; crypto must not
have it. Rows are [t, open, high, low, close, volume]; the still-forming last bar is dropped.
"""

import datetime as dt
import json
import math
import time
import urllib.request

KRAKEN = "https://api.kraken.com/0/public/OHLC?pair={pair}&interval={interval}"
DAY = 86400
H4 = 4 * 3600

# The 10 rated assets: the 9 Luno Blue Chip+ constituents plus ANTX, each judged on its own.
PAIRS = ["NVDAxUSD", "GOOGLxUSD", "AAPLxUSD", "MSFTxUSD", "AMZNxUSD", "METAxUSD", "SPCXxUSD",
         "XXBTZUSD", "XETHZUSD", "ANTxUSD"]
NAMES = {
    "NVDAxUSD": "NVDA", "GOOGLxUSD": "GOOGL", "AAPLxUSD": "AAPL", "MSFTxUSD": "MSFT",
    "AMZNxUSD": "AMZN", "METAxUSD": "META", "SPCXxUSD": "SPCX",
    "XXBTZUSD": "BTC", "XETHZUSD": "ETH", "ANTxUSD": "ANTX",
}

# One timeframe for every asset. 4h is the default; daily stays available for comparison.
TIMEFRAMES = {"4h": H4, "1d": DAY}
INTERVAL_MINUTES = {"4h": 240, "1d": 1440}
DEFAULT_TIMEFRAME = "4h"
STALE_SLACK = {"4h": 3 * H4, "1d": DAY}   # tolerated delay beyond the newest closed bar


class DataError(Exception):
    """Kraken returned an error or no usable data."""


def dataset_timeframe(dataset):
    """Timeframe of a dataset; older datasets saved with a "daily" key are daily."""
    if dataset.get("timeframe") in TIMEFRAMES:
        return dataset["timeframe"]
    return "1d" if "daily" in dataset and "main" not in dataset else DEFAULT_TIMEFRAME


def main_bars(dataset):
    """The bars every asset uses ("main"; "daily" in older datasets)."""
    return dataset["main"] if "main" in dataset else dataset.get("daily", {})


def validate_rows(pair, rows):
    """Reject impossible bars instead of using them (fail closed).

    Each row must be [t, o, h, l, c, ...] with finite positive prices,
    low <= min(open, close) <= max(open, close) <= high, and strictly increasing timestamps.
    """
    prev_t = None
    for r in rows:
        if not isinstance(r, (list, tuple)) or len(r) < 5:
            raise DataError(f"{pair}: malformed bar {r!r}")
        t, o, h, l_, c = r[0], r[1], r[2], r[3], r[4]
        if not all(isinstance(x, (int, float)) and math.isfinite(x) and x > 0 for x in (o, h, l_, c)):
            raise DataError(f"{pair}: non-positive or non-finite price at {t}")
        if not l_ <= min(o, c) <= max(o, c) <= h:
            raise DataError(f"{pair}: inconsistent OHLC at {t}")
        if prev_t is not None and t <= prev_t:
            raise DataError(f"{pair}: timestamps not increasing at {t}")
        prev_t = t
    return rows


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
    return validate_rows(pair, rows)


def fetch_all(timeframe=DEFAULT_TIMEFRAME, pause=1.0):
    """Fetch every pair on one timeframe. Returns (dataset, fetch errors)."""
    data = {"timeframe": timeframe, "main": {}}
    errors = []
    for pair in PAIRS:
        try:
            data["main"][pair] = fetch_ohlc(pair, INTERVAL_MINUTES[timeframe])
        except (DataError, OSError, ValueError) as exc:
            errors.append(f"{pair}: {exc}")
        if pause:
            time.sleep(pause)
    return data, errors


def utc(ts):
    return None if ts is None else dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
