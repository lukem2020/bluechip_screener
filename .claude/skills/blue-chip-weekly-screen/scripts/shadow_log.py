#!/usr/bin/env python3
"""Shadow log for the agent team (docs/agent-design.md, section 9).

Each Friday both verdicts are recorded: the rule-based screen's and the agent
team's (SHADOW, not acted on). Four weeks later each entry is graded against
what the basket actually did, and after 20 graded Fridays per agent group the
scorecard suggests capped weight changes.

Usage:
  python3 -I shadow_log.py append  --log log/shadow_log.jsonl --entry entry.json
  python3 -I shadow_log.py grade   --log log/shadow_log.jsonl --data data.json
  python3 -I shadow_log.py summary --log log/shadow_log.jsonl
  python3 -I shadow_log.py recent  --log log/shadow_log.jsonl --n 4
"""

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import combine  # noqa: E402
import screen  # noqa: E402

HORIZON_DAYS = 28
ROUND_TRIP_PCT = 2.0          # Luno 1% each way
MISSED_MOVE_PCT = 4.0
GROUP_ABSTAIN_BELOW = 10      # |group score| under this is no call
MIN_EVIDENCE = 20
SLOPE, FLOOR, CAP = 0.25, 0.25, 2.0
REQUIRED = ("last_daily_bar", "rule_verdict", "agent_verdict", "bundle_score", "group_scores", "invested")


def classify(verdict, ret_pct, invested):
    """Grade one verdict against the basket's 4-week return (net of the 2% round trip for trades)."""
    if verdict == "BUY":
        return "correct" if ret_pct > ROUND_TRIP_PCT else "false_alarm"
    if verdict == "SELL":
        return "correct" if ret_pct < -ROUND_TRIP_PCT else "false_alarm"
    if verdict == "WAIT":
        if invested and ret_pct < -MISSED_MOVE_PCT:
            return "missed_exit"
        if not invested and ret_pct > MISSED_MOVE_PCT:
            return "missed_move"
        return "correct"
    return "no_call"


def append(log_path, entry):
    missing = [k for k in REQUIRED if k not in entry]
    if missing:
        raise ValueError(f"shadow log entry is missing {missing}")
    entry = dict(entry, grade=entry.get("grade"))
    p = Path(log_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


def read(log_path):
    p = Path(log_path)
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]


def write(log_path, entries):
    Path(log_path).write_text("".join(json.dumps(e, sort_keys=True) + "\n" for e in entries), encoding="utf-8")


def grade(entries, dataset):
    """Grade every ungraded entry that is at least 4 weeks old in the data."""
    daily = {p: r for p, r in screen.main_bars(dataset).items() if p in screen.WEIGHTS}
    close = {r[0]: r[4] for r in screen.build_basket(daily, screen.WEIGHTS, screen.TIMEFRAMES[screen.dataset_timeframe(dataset)])}
    out = []
    for e in entries:
        e = dict(e)
        base, later = e["last_daily_bar"], e["last_daily_bar"] + HORIZON_DAYS * screen.DAY
        if e.get("grade") is None and base in close and later in close:
            ret = 100 * (close[later] / close[base] - 1)
            groups = {}
            for g, s in e.get("group_scores", {}).items():
                if abs(s) < GROUP_ABSTAIN_BELOW or ret == 0:
                    groups[g] = "abstain"
                else:
                    groups[g] = "hit" if (s > 0) == (ret > 0) else "miss"
            e["grade"] = {"return_4w_pct": round(ret, 2),
                          "rule": classify(e["rule_verdict"], ret, e["invested"]),
                          "agent": classify(e["agent_verdict"], ret, e["invested"]),
                          "groups": groups}
        out.append(e)
    return out


def suggest_weights(entries, base=None):
    """Capped scorecard: weight x clip(1 + 0.25 x t, 0.25, 2.0), only after 20 graded calls per group."""
    base = dict(base or combine.GROUP_WEIGHTS)
    factors, evidence = {}, {}
    for g in base:
        xs = [1.0 if e["grade"]["groups"].get(g) == "hit" else -1.0
              for e in entries if e.get("grade") and e["grade"]["groups"].get(g) in ("hit", "miss")]
        evidence[g] = len(xs)
        if len(xs) < MIN_EVIDENCE:
            factors[g] = 1.0
            continue
        mean = sum(xs) / len(xs)
        var = sum((x - mean) ** 2 for x in xs) / (len(xs) - 1)
        t = math.copysign(math.inf, mean) if var == 0 and mean else (mean / math.sqrt(var / len(xs)) if var else 0.0)
        factors[g] = min(CAP, max(FLOOR, 1 + SLOPE * t))
    raw = {g: base[g] * factors[g] for g in base}
    total = sum(raw.values())
    return {"weights": {g: raw[g] / total for g in raw}, "evidence": evidence,
            "changed": any(f != 1.0 for f in factors.values())}


def summary(entries):
    graded = [e for e in entries if e.get("grade")]
    count = lambda key: {k: sum(1 for e in graded if e["grade"][key] == k)  # noqa: E731
                         for k in ("correct", "false_alarm", "missed_move", "missed_exit", "no_call")}
    return {"entries": len(entries), "graded": len(graded), "rule": count("rule"), "agent": count("agent"),
            "scorecard": suggest_weights(entries)}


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
            print(json.dumps(read(args.log)[-args.n:], indent=2))
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
