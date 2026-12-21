#!/usr/bin/env python3
"""Weekly Kraken response-contract canary for the Blue Chip+ screen.

Calls Kraken's public API live and checks the contract screen.py depends on, so a
silent provider change (renamed or delisted pair, changed row layout, bad prices,
stale data) fails loudly before the Friday screen runs:

  - every pair returns OHLC bars with no API error (stocks and ANTX with
    asset_class=tokenized_asset, crypto without it)
  - each row has 8 fields: [int time, "open", "high", "low", "close", "vwap",
    "volume", int count] with numeric strings
  - closed bars pass screen.validate_rows (finite, positive, consistent OHLC,
    increasing time)
  - the latest closed bar is current, and there is enough history
  - every pair is still listed with status "online"

Exits 1 and lists every failure if anything is wrong; exits 0 otherwise.
Standard library only. Usage: python3 -I canary.py
"""

import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import screen  # noqa: E402

DAY, H4 = screen.DAY, screen.H4
PAIRS_URL = "https://api.kraken.com/0/public/AssetPairs"
MIN_DAILY_BARS = 60          # basket pairs (EMA50 needs at least this)
MIN_ANTX_DAILY_BARS = 20
MIN_4H_BARS = 51
STALE_4H_SECONDS = 12 * 3600


def _get(url):
    with urllib.request.urlopen(url, timeout=20) as resp:
        return json.load(resp)


def _is_num_str(x):
    if not isinstance(x, str):
        return False
    try:
        float(x)
    except ValueError:
        return False
    return True


def check_ohlc(pair, interval, now, min_bars):
    """Return a list of contract failures for one pair and interval."""
    url = screen.KRAKEN.format(pair=pair, interval=interval)
    if screen.is_tokenized(pair):
        url += "&asset_class=tokenized_asset"
    label = f"{pair} {'daily' if interval == 1440 else '4h'}"
    try:
        payload = _get(url)
    except (OSError, ValueError) as exc:
        return [f"{label}: request failed ({exc})"]
    if payload.get("error"):
        return [f"{label}: Kraken error {payload['error']}"]
    keys = [k for k in payload.get("result", {}) if k != "last"]
    if len(keys) != 1:
        return [f"{label}: expected one result key, got {keys}"]
    rows = payload["result"][keys[0]]
    if not isinstance(rows, list) or len(rows) < 2:
        return [f"{label}: no bars returned"]
    for r in rows:
        if not isinstance(r, list) or len(r) != 8:
            return [f"{label}: row no longer has 8 fields: {r!r}"]
        if not (isinstance(r[0], int) and isinstance(r[7], int) and all(_is_num_str(x) for x in r[1:7])):
            return [f"{label}: unexpected field types in row {r!r}"]
    closed = [[r[0]] + [float(x) for x in r[1:5]] for r in rows[:-1]]
    try:
        screen.validate_rows(pair, closed)
    except screen.DataError as exc:
        return [f"{label}: invalid bars ({exc})"]
    fails = []
    if len(closed) < min_bars:
        fails.append(f"{label}: only {len(closed)} closed bars, need {min_bars}")
    last_open = closed[-1][0]
    if interval == 1440:
        newest_closed = (int(now) // DAY) * DAY - DAY
        if last_open < newest_closed - DAY:
            fails.append(f"{label}: stale, last closed bar opened {screen._utc(last_open)}")
    elif last_open + H4 < now - STALE_4H_SECONDS:
        fails.append(f"{label}: stale, last closed bar opened {screen._utc(last_open)}")
    return fails


def check_listings():
    """Every pair must still be listed and online."""
    tokenized = [p for p in list(screen.WEIGHTS) + [screen.ANTX] if screen.is_tokenized(p)]
    crypto = [p for p in screen.WEIGHTS if not screen.is_tokenized(p)]
    fails = []
    for query, pairs in (("?aclass_base=tokenized_asset", tokenized), ("", crypto)):
        try:
            payload = _get(PAIRS_URL + query)
        except (OSError, ValueError) as exc:
            fails.append(f"AssetPairs{query}: request failed ({exc})")
            continue
        if payload.get("error"):
            fails.append(f"AssetPairs{query}: Kraken error {payload['error']}")
            continue
        listed = payload.get("result", {})
        for p in pairs:
            if p not in listed:
                fails.append(f"{p}: not listed in AssetPairs{query}")
            elif listed[p].get("status") != "online":
                fails.append(f"{p}: status is {listed[p].get('status')!r}, not 'online'")
    return fails


def run(now=None, pause=1.0):
    now = time.time() if now is None else now
    fails = check_listings()
    jobs = [(p, 1440, MIN_DAILY_BARS) for p in screen.WEIGHTS]
    jobs.append((screen.ANTX, 1440, MIN_ANTX_DAILY_BARS))
    jobs += [(p, 240, MIN_4H_BARS) for p in screen.TIMING_PAIRS]
    for pair, interval, min_bars in jobs:
        fails += check_ohlc(pair, interval, now, min_bars)
        if pause:
            time.sleep(pause)
    return fails


def main(argv=None):
    fails = run()
    if fails:
        print(f"KRAKEN CONTRACT CHECK FAILED ({len(fails)} problem(s)):", file=sys.stderr)
        for f in fails:
            print(f"  - {f}", file=sys.stderr)
        print("The Friday screen may give wrong or no results until this is fixed.", file=sys.stderr)
        return 1
    print(f"Kraken contract OK: {len(screen.WEIGHTS) + 1} daily and {len(screen.TIMING_PAIRS)} 4h pairs checked "
          f"at {screen._utc(time.time())}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
