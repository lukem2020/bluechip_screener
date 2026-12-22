#!/usr/bin/env python3
"""Per-stock screen: a TradingView-style technical rating and signal for each asset (standard library only).

Each of the 10 assets (NVDA, GOOGL, AAPL, MSFT, AMZN, META, SPCX, BTC, ETH, ANTX) is judged on its own,
on 4h bars from Kraken's free public API (daily with --timeframe 1d). For each asset: the Oscillators,
Moving Averages and Summary ratings with their buy / neutral / sell counts, every indicator with its vote,
weekly pivots, and the signal:

  BUY on a Summary of Buy or Strong buy, SELL on Sell or Strong sell, otherwise NEUTRAL.

Closed bars only, so a run is repeatable (TradingView's live gauges also count the forming bar). Invalid or
stale data makes that asset UNAVAILABLE; the others are still rated. Advice only: never places trades.

Usage:
  python3 -I stocks.py                         # live Kraken 4h data
  python3 -I stocks.py --save-data data.json   # also save the raw bars
  python3 -I stocks.py --input-json data.json --as-of 2026-12-17
"""

import argparse
import datetime as dt
import hashlib
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ratings  # noqa: E402
import screen  # noqa: E402

ASSETS = list(screen.WEIGHTS) + [screen.ANTX]
MIN_BARS = 60
SIGNAL_RULE = "BUY on Buy or Strong buy, SELL on Sell or Strong sell, otherwise NEUTRAL (Summary rating)"


def _fingerprint():
    h = hashlib.sha256()
    for name in ("stocks.py", "ratings.py", "screen.py"):
        h.update((Path(__file__).resolve().parent / name).read_bytes())
    return h.hexdigest()


def build_report(dataset, as_of=None, now=None):
    timeframe = screen.dataset_timeframe(dataset)
    step = screen.TIMEFRAMES[timeframe]
    bars = screen.main_bars(dataset)
    assets, unavailable, last_bar = {}, [], None
    for pair in ASSETS:
        name = screen.NAMES[pair]
        rows = [r for r in bars.get(pair, []) if as_of is None or r[0] <= as_of]
        reason = None
        if not rows:
            reason = "missing: no data"
        else:
            try:
                screen.validate_rows(pair, rows)
            except screen.DataError as exc:
                reason = f"invalid data: {exc}"
        if reason is None and now is not None:
            newest_closed = (int(now) // step) * step - step
            if rows[-1][0] < newest_closed - screen.STALE_SLACK[timeframe]:
                reason = f"stale: last bar {screen._utc(rows[-1][0])}"
        if reason is None and len(rows) < MIN_BARS:
            reason = f"only {len(rows)} bars, need {MIN_BARS}"
        if reason:
            assets[name] = {"pair": pair, "signal": "UNAVAILABLE", "reason": reason}
            unavailable.append(name)
            continue
        r = ratings.rate(rows)
        last_bar = max(last_bar or 0, rows[-1][0])
        assets[name] = {
            "pair": pair, "signal": r["signal"], "price": r["price"], "last_bar_utc": screen._utc(rows[-1][0]),
            "summary": r["summary"],
            "oscillators": {k: r["oscillators"][k] for k in ("label", "value", "counts", "indicators")},
            "moving_averages": {k: r["moving_averages"][k] for k in ("label", "value", "counts", "indicators")},
            "pivots": r["pivots"],
        }
    status = "OK" if not unavailable else ("FAILED" if len(unavailable) == len(ASSETS) else "PARTIAL")
    return {
        "data_source": "Kraken public API (free, no key)",
        "timeframe": timeframe,
        "last_bar_utc": screen._utc(last_bar),
        "signal_rule": SIGNAL_RULE,
        "data_quality": {"status": status, "unavailable": unavailable},
        "assets": assets,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-json", help="Use a saved dataset instead of fetching from Kraken")
    ap.add_argument("--save-data", help="Write the fetched raw bars to this file")
    ap.add_argument("--as-of", help="Use only bars up to this date, YYYY-MM-DD (UTC)")
    ap.add_argument("--timeframe", choices=sorted(screen.TIMEFRAMES), default=screen.DEFAULT_TIMEFRAME)
    ap.add_argument("--output", help="Write the report here as well as to stdout")
    args = ap.parse_args(argv)
    fetch_errors = []
    try:
        if args.input_json:
            dataset = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        else:
            dataset, fetch_errors = screen.fetch_all(timeframe=args.timeframe)
            if args.save_data:
                Path(args.save_data).write_text(json.dumps(dataset), encoding="utf-8")
    except (OSError, ValueError) as exc:
        print(f"ERROR: could not load data: {exc}", file=sys.stderr)
        return 1
    if not screen.main_bars(dataset):
        print("ERROR: no bars. If api.kraken.com is blocked by the network policy, say so; do not try other "
              "hosts. Details: " + "; ".join(fetch_errors), file=sys.stderr)
        return 1
    as_of = None
    if args.as_of:
        as_of = int(dt.datetime.strptime(args.as_of, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp())
    live = not args.input_json and as_of is None
    report = build_report(dataset, as_of, now=time.time() if live else None)
    report["engine_sha256"] = _fingerprint()
    report["data_quality"]["fetch_errors"] = fetch_errors
    text = json.dumps(report, indent=2)
    print(text)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
