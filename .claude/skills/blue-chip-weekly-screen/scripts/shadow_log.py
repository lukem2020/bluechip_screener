#!/usr/bin/env python3
"""Shadow log for the per-stock screen.

Each Friday, for every asset, the rule signal (TradingView-style ratings, the one acted on) and the agent
verdict (Technical agent x Judge, SHADOW) are recorded with the run's last bar. Four weeks later each asset is
graded against its own 4-week return, net of the 2% Luno round trip: a BUY is correct above +2%, a SELL is
correct below -2%, NEUTRAL makes no call. Entries from the old bundle screen are kept but not graded.

Usage:
  python3 -I shadow_log.py append  --log log/shadow_log.jsonl --entry entry.json
  python3 -I shadow_log.py grade   --log log/shadow_log.jsonl --data data.json
  python3 -I shadow_log.py summary --log log/shadow_log.jsonl
  python3 -I shadow_log.py recent  --log log/shadow_log.jsonl --n 4
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import screen  # noqa: E402

HORIZON_DAYS = 28
ROUND_TRIP_PCT = 2.0          # Luno 1% each way (assumed for single xStocks too)
REQUIRED = ("last_bar", "assets")
PAIR_OF = {v: k for k, v in screen.NAMES.items()}


def classify(verdict, ret_pct):
    if verdict == "BUY":
        return "correct" if ret_pct > ROUND_TRIP_PCT else "false_alarm"
    if verdict == "SELL":
        return "correct" if ret_pct < -ROUND_TRIP_PCT else "false_alarm"
    return "no_call"


def append(log_path, entry):
    missing = [k for k in REQUIRED if k not in entry]
    if missing:
        raise ValueError(f"shadow log entry is missing {missing}")
    p = Path(log_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(dict(entry, grade=entry.get("grade")), sort_keys=True) + "\n")


def read(log_path):
    p = Path(log_path)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def write(log_path, entries):
    Path(log_path).write_text("".join(json.dumps(e, sort_keys=True) + "\n" for e in entries), encoding="utf-8")


def grade(entries, dataset):
    """Grade per-stock entries that are at least 4 weeks old in the data; leave everything else as it is."""
    bars = screen.main_bars(dataset)
    close = {pair: {r[0]: r[4] for r in rows} for pair, rows in bars.items()}
    out = []
    for e in entries:
        if "assets" not in e or e.get("grade") is not None:
            out.append(e)
            continue
        base, later = e["last_bar"], e["last_bar"] + HORIZON_DAYS * screen.DAY
        g = {}
        for name, v in e["assets"].items():
            c = close.get(PAIR_OF.get(name), {})
            if base in c and later in c:
                ret = 100 * (c[later] / c[base] - 1)
                g[name] = {"return_4w_pct": round(ret, 2), "rule": classify(v.get("rule"), ret),
                           "agent": classify(v.get("agent"), ret)}
        out.append(dict(e, grade=g if g and len(g) == len(e["assets"]) else None))
    return out


def summary(entries):
    graded = [e for e in entries if "assets" in e and e.get("grade")]
    kinds = ("correct", "false_alarm", "no_call")
    count = {src: dict.fromkeys(kinds, 0) for src in ("rule", "agent")}
    for e in graded:
        for g in e["grade"].values():
            for src in count:
                count[src][g[src]] += 1
    return {"entries": len([e for e in entries if "assets" in e]), "graded_entries": len(graded), **count}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("append", "grade", "summary", "recent"))
    ap.add_argument("--log", default="log/shadow_log.jsonl")
    ap.add_argument("--entry")
    ap.add_argument("--data")
    ap.add_argument("--n", type=int, default=4)
    args = ap.parse_args(argv)
    try:
        if args.command == "append":
            append(args.log, json.loads(Path(args.entry).read_text(encoding="utf-8")))
            print("appended")
        elif args.command == "grade":
            entries = grade(read(args.log), json.loads(Path(args.data).read_text(encoding="utf-8")))
            write(args.log, entries)
            print(json.dumps(summary(entries), indent=2))
        elif args.command == "summary":
            print(json.dumps(summary(read(args.log)), indent=2))
        else:
            print(json.dumps([e for e in read(args.log) if "assets" in e][-args.n:], indent=2))
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
