#!/usr/bin/env python3
"""Per-stock agent verdicts for the Blue Chip+ screen (SHADOW mode).

The Technical agent rates each of the 10 assets (signal, confidence, has_opportunity, sourced facts); the
Judge scores the report from 100, deductions only. For each asset:

  agent score   = direction x confidence x judge score / 100      (bullish +1, neutral 0, bearish -1)
  agent verdict = BUY if score >= +35 and has_opportunity is "yes"; SELL if score <= -35; else NEUTRAL

It is reported beside the rule signal from the TradingView-style ratings (stocks.py), which is the signal
the user acts on. Code, not AI, so the arithmetic is the same every week.

Usage:
  python3 -I combine.py --report .run/reports/technical.json --judge .run/judge.json --stocks .run/stocks.json
"""

import argparse
import json
import sys
from pathlib import Path

ASSETS = ["NVDA", "GOOGL", "AAPL", "MSFT", "AMZN", "META", "SPCX", "BTC", "ETH", "ANTX"]
AGENT = "technical"
BUY_THRESHOLD = 35
SELL_THRESHOLD = -35
SIGNS = {"bullish": 1, "neutral": 0, "bearish": -1}
TO_RULE = {"BUY": "BUY", "SELL": "SELL", "NEUTRAL": "NEUTRAL"}


class ReportError(ValueError):
    """The agent report does not follow the output contract."""


def validate_report(r):
    if not isinstance(r, dict) or r.get("agent") != AGENT:
        raise ReportError(f"unknown agent {r.get('agent') if isinstance(r, dict) else r!r}")
    assets = r.get("assets")
    if not isinstance(assets, list) or sorted(a.get("asset") for a in assets) != sorted(ASSETS):
        raise ReportError("assets must list each of the 10 rated assets exactly once")
    for a in assets:
        where = a["asset"]
        if a.get("has_opportunity") not in ("yes", "no"):
            raise ReportError(f"{where}: has_opportunity must be yes or no")
        if a.get("signal") not in SIGNS:
            raise ReportError(f"{where}: signal must be bullish, neutral or bearish")
        c = a.get("confidence")
        if isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 <= c <= 100:
            raise ReportError(f"{where}: confidence must be a number from 0 to 100")
        for kind in ("facts", "opinions"):
            for item in a.get(kind, []):
                if not (isinstance(item, dict) and item.get("text") and item.get("source") and item.get("date")):
                    raise ReportError(f"{where} {kind}: every item needs text, source and date")
        if not isinstance(a.get("inferences", []), list):
            raise ReportError(f"{where}: inferences must be a list")


def combine(report, judge, stocks):
    judge_score = judge.get("scores", judge).get(AGENT) if isinstance(judge, dict) else None
    rule = {name: a.get("signal") for name, a in stocks.get("assets", {}).items()}
    problem = None
    try:
        validate_report(report)
    except ReportError as exc:
        problem = f"technical report invalid: {exc}"
    if problem is None and (not isinstance(judge_score, (int, float)) or not 0 <= judge_score <= 100):
        problem = "no valid judge score for the technical report"
    out = {"mode": "SHADOW", "status": "NO_VERDICT" if problem else "OK", "problem": problem,
           "judge_score": judge_score if not problem else None,
           "thresholds": {"buy": BUY_THRESHOLD, "sell": SELL_THRESHOLD}, "assets": {}}
    views = {} if problem else {a["asset"]: a for a in report["assets"]}
    for name in ASSETS:
        rs = rule.get(name, "UNAVAILABLE")
        v = views.get(name)
        if v is None or rs not in TO_RULE:
            out["assets"][name] = {"rule_signal": rs, "agent_verdict": "NO_VERDICT", "agent_score": None, "agree": None}
            continue
        score = SIGNS[v["signal"]] * v["confidence"] * judge_score / 100
        if score >= BUY_THRESHOLD and v["has_opportunity"] == "yes":
            verdict = "BUY"
        elif score <= SELL_THRESHOLD:
            verdict = "SELL"
        else:
            verdict = "NEUTRAL"
        out["assets"][name] = {"rule_signal": rs, "agent_verdict": verdict, "agent_score": round(score, 2),
                               "agree": verdict == TO_RULE[rs]}
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--report", required=True, help="The Technical agent's JSON report")
    ap.add_argument("--judge", required=True, help='Judge JSON {"scores": {"technical": 0-100}, ...}')
    ap.add_argument("--stocks", required=True, help="stocks.py JSON report")
    args = ap.parse_args(argv)
    try:
        report = json.loads(Path(args.report).read_text(encoding="utf-8")) if Path(args.report).exists() else {}
        judge = json.loads(Path(args.judge).read_text(encoding="utf-8")) if Path(args.judge).exists() else {}
        stocks = json.loads(Path(args.stocks).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(combine(report, judge, stocks), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
