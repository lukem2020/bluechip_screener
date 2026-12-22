#!/usr/bin/env python3
"""Backtest the Blue Chip+ basket rules on Kraken daily history.

Uses screen.evaluate() for every decision, on the dataset's timeframe (4h by default), so the backtest applies exactly the
same rules as the Friday screen. Each Friday the signal comes from Thursday's
closed bar before 21:20 UTC (what a Friday 23:20 SA run sees) and the trade is filled at
the close of the bar that contains 21:20 UTC. The 48-hour macro veto is NOT applied (no historical event
calendar), and ANTX is not traded. Fees default to Luno's 1% per side.

Usage:
  python3 -I backtest.py                        # fetch Kraken 4h history (about 120 days)
  python3 -I backtest.py --timeframe 1d         # daily history instead
  python3 -I backtest.py --input-json data.json # reuse a dataset saved by screen.py
"""

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ratings  # noqa: E402
import screen  # noqa: E402


def weekday(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).weekday()


RUN_UTC_SECONDS = 21 * 3600 + 20 * 60      # the Friday screen runs at 23:20 South Africa time = 21:20 UTC


RULES = ("stocks", "basket", "vote")


def run(dataset, fee=0.01, start=None, rule="basket"):
    """Replay the basket rules weekly. Each Friday the signal uses the last bar closed before 21:20 UTC and the
    trade fills at the close of the bar that contains 21:20 UTC (daily: Thursday signal, Friday close; 4h:
    the 16:00 bar's signal, the 20:00 bar's close). fee is per side (Luno: 1%)."""
    timeframe = screen.dataset_timeframe(dataset)
    step = screen.TIMEFRAMES[timeframe]
    bars = {p: r for p, r in screen.main_bars(dataset).items() if p in screen.WEIGHTS}
    idx = screen.build_basket(bars, screen.WEIGHTS, step)
    close = {r[0]: r[4] for r in idx}
    times = [r[0] for r in idx]
    log, trips = [], []
    pos, entry, eq, peak, mdd, prev = False, None, 1.0, 1.0, 0.0, None
    for t in times[screen.MIN_BASKET_BARS:]:
        run_ts = t - t % screen.DAY + RUN_UTC_SECONDS
        if weekday(t) != 4 or not (t <= run_ts < t + step) or (t - step) not in close:
            continue
        if start is not None and t < start:
            continue
        fri = t
        report = screen.evaluate({"timeframe": timeframe, "main": bars}, as_of=t - step)
        verdict = (report["bundle_vote"] if rule == "vote" else report["basket"])["verdict"]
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
        "timeframe": timeframe,
        "rule": rule,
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
        "fee_trades": 2 * len(trips) + (1 if pos else 0),
        "not_tested": ["48-hour macro veto", "ANTX", "spreads and slippage beyond the Luno fee"],
    }


def run_per_stock(dataset, fee=0.01, start=None):
    """Replay the per-stock rule (TradingView-style Summary: BUY on Buy/Strong buy, SELL on Sell/Strong sell) for
    each asset on its own, on the same Friday timing as run(). Each asset starts in cash; BUY when flat buys,
    SELL when held sells, NEUTRAL keeps the position. fee is per side (Luno: 1%)."""
    timeframe = screen.dataset_timeframe(dataset)
    step = screen.TIMEFRAMES[timeframe]
    out = {}
    for pair in list(screen.WEIGHTS) + [screen.ANTX]:
        rows = screen.main_bars(dataset).get(pair) or []
        close = {r[0]: r[4] for r in rows}
        idx = {r[0]: i for i, r in enumerate(rows)}
        pos, entry, eq, prev = False, None, 1.0, None
        trips, counts, first = [], {}, None
        for r in rows[60:]:
            t = r[0]
            run_ts = t - t % screen.DAY + RUN_UTC_SECONDS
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
                trips.append({"buy": screen._utc(entry)[:10], "sell": screen._utc(t)[:10],
                              "return_pct": round(100 * (close[t] / close[entry] - 1), 2)})
        if pos and prev is not None:
            eq *= rows[-1][4] / close[prev]
        name = screen.NAMES[pair]
        out[name] = {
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
    ap.add_argument("--input-json", help="Dataset saved by screen.py --save-data")
    ap.add_argument("--fee", type=float, default=0.01, help="Fee per side (default 0.01, Luno's 1%%)")
    ap.add_argument("--timeframe", choices=sorted(screen.TIMEFRAMES), default=screen.DEFAULT_TIMEFRAME,
                    help="Bar size when fetching (default 4h); a saved dataset keeps its own")
    ap.add_argument("--start", help="Only count decisions from this date, YYYY-MM-DD (UTC)")
    ap.add_argument("--rule", choices=RULES, default="stocks",
                    help="stocks: per-stock TradingView-style ratings (default); basket and vote: the old bundle rules")
    args = ap.parse_args(argv)
    try:
        if args.input_json:
            with open(args.input_json, encoding="utf-8") as fh:
                ds = json.load(fh)
        else:
            ds = {"timeframe": args.timeframe, "main": {}}
            for p in list(screen.WEIGHTS) + [screen.ANTX]:
                ds["main"][p] = screen.fetch_ohlc(p, screen.INTERVAL_MINUTES[args.timeframe])
    except (screen.DataError, OSError, ValueError) as exc:
        print(f"ERROR: could not load data: {exc}", file=sys.stderr)
        return 1
    start = None
    if args.start:
        start = int(dt.datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp())
    if args.rule == "stocks":
        res = run_per_stock(ds, args.fee, start)
    else:
        res = run(ds, args.fee, start, args.rule)
        res.pop("log")
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
