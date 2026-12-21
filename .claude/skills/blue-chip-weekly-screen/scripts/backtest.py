#!/usr/bin/env python3
"""Backtest the Blue Chip+ basket rules on Kraken daily history.

Uses screen.evaluate() for every decision, so the backtest applies exactly the
same rules as the Friday screen. Each Friday the signal comes from Thursday's
closed daily bar (what a Friday 23:20 SA run sees) and the trade is filled at
Friday's daily close. The 48-hour macro veto is NOT applied (no historical event
calendar), and ANTX is not traded. Fees are a per-side assumption.

Usage:
  python3 -I backtest.py                        # fetch Kraken daily history
  python3 -I backtest.py --input-json data.json # reuse a dataset saved by screen.py
"""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import screen  # noqa: E402


def weekday(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).weekday()


def run(dataset, fee=0.005):
    daily = {p: r for p, r in dataset["daily"].items() if p in screen.WEIGHTS}
    idx = screen.build_basket(daily, screen.WEIGHTS)
    close = {r[0]: r[4] for r in idx}
    times = [r[0] for r in idx]
    log, trips = [], []
    pos, entry, eq, peak, mdd, prev = False, None, 1.0, 1.0, 0.0, None
    for t in times[screen.MIN_BASKET_BARS:]:
        fri = t + screen.DAY
        if weekday(fri) != 4 or fri not in close:
            continue
        verdict = screen.evaluate({"daily": daily}, as_of=t)["basket"]["verdict"]
        if prev is not None and pos:
            eq *= close[fri] / close[prev]
        prev = fri
        if not pos and verdict == "BUY":
            pos, entry = True, fri
            eq *= 1 - fee
        elif pos and verdict == "SELL":
            pos = False
            eq *= 1 - fee
            trips.append({"buy": screen._utc(entry)[:10], "sell": screen._utc(fri)[:10],
                          "return_pct": round(100 * (close[fri] / close[entry] - 1), 2)})
        peak, mdd = max(peak, eq), min(mdd, eq / peak - 1)
        log.append({"executed": fri, "verdict": verdict, "invested": pos})
    if pos and prev is not None:
        eq *= idx[-1][4] / close[prev]
        peak, mdd = max(peak, eq), min(mdd, eq / peak - 1)
    if not log:
        return {"decisions": 0, "log": [], "round_trips": [], "strategy_pct": 0.0, "buy_and_hold_pct": 0.0}
    first = log[0]["executed"]
    bh = [c for t, c in close.items() if t >= first]
    bpeak, bmdd = bh[0], 0.0
    for c in bh:
        bpeak, bmdd = max(bpeak, c), min(bmdd, c / bpeak - 1)
    counts = {}
    for d in log:
        counts[d["verdict"]] = counts.get(d["verdict"], 0) + 1
    return {
        "period": [screen._utc(first)[:10], screen._utc(idx[-1][0])[:10]],
        "decisions": len(log),
        "signals": counts,
        "fee_per_side": fee,
        "strategy_pct": round(100 * (eq - 1), 2),
        "strategy_max_drawdown_pct": round(100 * mdd, 2),
        "buy_and_hold_pct": round(100 * (idx[-1][4] / close[first] - 1), 2),
        "buy_and_hold_max_drawdown_pct": round(100 * bmdd, 2),
        "weeks_invested_pct": round(100 * sum(d["invested"] for d in log) / len(log), 1),
        "round_trips": trips,
        "log": log,
        "not_tested": ["48-hour macro veto", "ANTX", "real Luno fees and spreads"],
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input-json", help="Dataset saved by screen.py --save-data")
    ap.add_argument("--fee", type=float, default=0.005, help="Assumed fee per side (default 0.005)")
    args = ap.parse_args(argv)
    try:
        if args.input_json:
            with open(args.input_json, encoding="utf-8") as fh:
                ds = json.load(fh)
        else:
            ds = {"daily": {}}
            for p in screen.WEIGHTS:
                ds["daily"][p] = screen.fetch_ohlc(p, 1440)
    except (screen.DataError, OSError, ValueError) as exc:
        print(f"ERROR: could not load data: {exc}", file=sys.stderr)
        return 1
    res = run(ds, args.fee)
    res.pop("log")
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
