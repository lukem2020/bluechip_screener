#!/usr/bin/env python3
"""Backtest the per-stock rule on Kraken history (standard library only).

Replays the Friday screen for each of the 10 assets on its own: each Friday the signal comes from the
TradingView-style Summary rating (ratings.py) on the last bar closed before 21:20 UTC (what the Friday
23:20 SA run sees), and the trade fills at the close of the bar that contains 21:20 UTC. BUY when flat buys,
SELL when held sells, NEUTRAL keeps the position. Each asset starts in cash. Fees default to 1% per side
(assumed for single xStocks until confirmed).

Kraken serves about 720 bars per pair: about 120 days on 4h, about 2 years on daily.

Usage:
  python3 -I backtest.py                          # fetch Kraken 4h history
  python3 -I backtest.py --timeframe 1d           # daily history instead
  python3 -I backtest.py --input-json data.json   # reuse a dataset saved by stocks.py --save-data
"""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kraken_data as kd  # noqa: E402
import ratings  # noqa: E402

RUN_UTC_SECONDS = 21 * 3600 + 20 * 60      # the Friday screen runs at 23:20 South Africa time = 21:20 UTC
MIN_BARS = 60


def weekday(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).weekday()


def run(dataset, fee=0.01, start=None):
    timeframe = kd.dataset_timeframe(dataset)
    step = kd.TIMEFRAMES[timeframe]
    out = {}
    for pair in kd.PAIRS:
        rows = kd.main_bars(dataset).get(pair) or []
        close = {r[0]: r[4] for r in rows}
        idx = {r[0]: i for i, r in enumerate(rows)}
        pos, entry, eq, prev = False, None, 1.0, None
        trips, counts, first = [], {}, None
        for r in rows[MIN_BARS:]:
            t = r[0]
            run_ts = t - t % kd.DAY + RUN_UTC_SECONDS
            if weekday(t) != 4 or not (t <= run_ts < t + step) or (t - step) not in idx:
                continue
            if start is not None and t < start:
                continue
            sig = ratings.rate(rows[:idx[t - step] + 1])["signal"]
            counts[sig] = counts.get(sig, 0) + 1
            first = first or t
            if pos and prev is not None:
                eq *= close[t] / close[prev]
            prev = t
            if not pos and sig == "BUY":
                pos, entry = True, t
                eq *= 1 - fee
            elif pos and sig == "SELL":
                pos = False
                eq *= 1 - fee
                trips.append({"buy": kd.utc(entry)[:10], "sell": kd.utc(t)[:10],
                              "return_pct": round(100 * (close[t] / close[entry] - 1), 2)})
        if pos and prev is not None:
            eq *= rows[-1][4] / close[prev]
        out[kd.NAMES[pair]] = {
            "decisions": sum(counts.values()), "signals": counts,
            "strategy_pct": round(100 * (eq - 1), 2),
            "buy_and_hold_pct": round(100 * (rows[-1][4] / close[first] - 1), 2) if first else None,
            "round_trips": trips, "ends_invested": pos,
            "fee_trades": 2 * len(trips) + (1 if pos else 0),
        }
    rated = [a for a in out.values() if a["decisions"]]
    avg = lambda key: round(sum(a[key] for a in rated) / len(rated), 2) if rated else None  # noqa: E731
    return {"timeframe": timeframe, "rule": "per-stock ratings", "fee_per_side": fee, "assets": out,
            "equal_weight_strategy_pct": avg("strategy_pct"), "equal_weight_buy_and_hold_pct": avg("buy_and_hold_pct"),
            "not_tested": ["spreads and slippage beyond the fee", "the agent team (shadow only)"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-json", help="Dataset saved by stocks.py --save-data")
    ap.add_argument("--fee", type=float, default=0.01, help="Fee per side (default 0.01, 1%%)")
    ap.add_argument("--timeframe", choices=sorted(kd.TIMEFRAMES), default=kd.DEFAULT_TIMEFRAME,
                    help="Bar size when fetching (default 4h); a saved dataset keeps its own")
    ap.add_argument("--start", help="Only count decisions from this date, YYYY-MM-DD (UTC)")
    args = ap.parse_args(argv)
    try:
        if args.input_json:
            ds = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        else:
            ds, errors = kd.fetch_all(timeframe=args.timeframe)
            if errors:
                print("WARNING: " + "; ".join(errors), file=sys.stderr)
    except (kd.DataError, OSError, ValueError) as exc:
        print(f"ERROR: could not load data: {exc}", file=sys.stderr)
        return 1
    start = None
    if args.start:
        start = int(dt.datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp())
    print(json.dumps(run(ds, args.fee, start), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
