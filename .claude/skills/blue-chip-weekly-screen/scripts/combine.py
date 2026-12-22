#!/usr/bin/env python3
"""Combine the agent team's reports into one Blue Chip+ bundle score and decision.

The arithmetic and the decision are code, not AI, so they are the same every
week and can be tested. See docs/agent-design.md, sections 5 to 8.

  asset score  = direction x confidence x judge score / 100   (bullish +1, neutral 0, bearish -1)
  group score  = mean over the group's agents (the two company beliefs share one group)
  asset total  = group-weighted mean over the groups that reported
  bundle score = bundle-weighted sum of asset totals, from -100 to +100

Usage:
  python3 -I combine.py --reports DIR --judge judge.json --screen screen.json \
      --data data.json --position state/position.json --manager manager.json
"""

import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import risk_rules  # noqa: E402

BUNDLE_WEIGHTS = {"NVDA": 0.10, "GOOGL": 0.10, "AAPL": 0.10, "MSFT": 0.10, "AMZN": 0.10,
                  "META": 0.10, "SPCX": 0.10, "BTC": 0.20, "ETH": 0.10}
GROUPS = {"technical": ["technical"], "macro": ["macro"],
          "company": ["company_cautious", "company_opportunistic"], "risk": ["risk"]}
AGENTS = [a for members in GROUPS.values() for a in members]
# Groups switched on for the Friday run. Macro and company are switched off (their agent files are kept in
# .claude/agents-disabled/); add them back here to re-enable them.
ACTIVE_GROUPS = ["technical", "risk"]


def group_weights(groups):
    """Equal weight for each active group."""
    return {g: 1 / len(groups) for g in groups}


GROUP_WEIGHTS = group_weights(ACTIVE_GROUPS)

# Frozen before shadow mode starts (design section 7). Do not tune on results.
BUY_THRESHOLD = 35
SELL_THRESHOLD = -35
REQUIRED_SHARE = 0.75           # 3 of 4 groups; with 2 active groups this means both
MIN_EXPECTED_MOVE_PCT = 4.0      # 2x the 2% Luno round trip
# Pullback gate: the same condition the rule-based screen needs for a BUY, so the agents cannot buy into a
# stretched, late-stage basket.
PULLBACK_MAX_ATR = 1.0           # basket close within 1 ATR of its EMA20
PULLBACK_RSI = (40, 55)          # basket RSI14 band


def pullback_blocks(basket):
    """Reasons the basket is not in a pullback zone (empty list = gate passed)."""
    need = ("close", "ema20", "atr", "rsi")
    if not basket or any(not isinstance(basket.get(k), (int, float)) for k in need):
        return ["pullback not checked: basket close, EMA20, ATR or RSI missing"]
    out = []
    dist = (basket["close"] - basket["ema20"]) / basket["atr"] if basket["atr"] else float("inf")
    if abs(dist) > PULLBACK_MAX_ATR:
        out.append(f"basket {dist:+.2f} ATR from EMA20, outside the {PULLBACK_MAX_ATR} ATR pullback zone")
    lo, hi = PULLBACK_RSI
    if not lo <= basket["rsi"] <= hi:
        out.append(f"basket RSI {basket['rsi']:.1f} outside the {lo}-{hi} pullback band")
    return out


def required(n_groups):
    return math.ceil(REQUIRED_SHARE * n_groups)

SIGNS = {"bullish": 1, "neutral": 0, "bearish": -1}


class ReportError(ValueError):
    """An agent report does not follow the output contract."""


def _check_view(v, where):
    if v.get("has_opportunity") not in ("yes", "no"):
        raise ReportError(f"{where}: has_opportunity must be yes or no")
    if v.get("signal") not in SIGNS:
        raise ReportError(f"{where}: signal must be bullish, neutral or bearish")
    c = v.get("confidence")
    if isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 <= c <= 100:
        raise ReportError(f"{where}: confidence must be a number from 0 to 100")


def validate_report(r):
    """Raise ReportError unless the report follows the contract in design section 5."""
    if not isinstance(r, dict) or r.get("agent") not in AGENTS:
        raise ReportError(f"unknown agent {r.get('agent') if isinstance(r, dict) else r!r}")
    _check_view(r.get("bundle_view") or {}, "bundle_view")
    assets = r.get("assets")
    if not isinstance(assets, list) or sorted(a.get("asset") for a in assets) != sorted(BUNDLE_WEIGHTS):
        raise ReportError("assets must list each of the 9 bundle assets exactly once")
    for a in assets:
        _check_view(a, a["asset"])
        for kind in ("facts", "opinions"):
            for item in a.get(kind, []):
                if not (isinstance(item, dict) and item.get("text") and item.get("source") and item.get("date")):
                    raise ReportError(f"{a['asset']} {kind}: every item needs text, source and date")
        if not isinstance(a.get("inferences", []), list):
            raise ReportError(f"{a['asset']}: inferences must be a list")
    veto = r.get("veto")
    if veto is not None:
        if r["agent"] != "risk":
            raise ReportError("only the risk agent may veto")
        if not (isinstance(veto, dict) and veto.get("reason")):
            raise ReportError("a veto needs a reason")


def asset_score(signal, confidence, judge_score):
    return SIGNS[signal] * confidence * judge_score / 100


def combine(reports, judge_scores, weights=None, groups=None):
    """Combine validated, judged reports from the active groups. Invalid or unjudged reports are dropped
    and listed; reports from switched-off groups are ignored."""
    groups = list(groups or ACTIVE_GROUPS)
    weights = weights or group_weights(groups)
    active_agents = [a for g in groups for a in GROUPS[g]]
    used, dropped = {}, {}
    for agent in active_agents:
        rep = reports.get(agent)
        if rep is None:
            dropped[agent] = "missing"
            continue
        try:
            validate_report(rep)
        except ReportError as exc:
            dropped[agent] = f"invalid: {exc}"
            continue
        js = judge_scores.get(agent)
        if js is None or not 0 <= js <= 100:
            dropped[agent] = "no valid judge score"
            continue
        used[agent] = (rep, js)

    groups_used = [g for g in groups if any(m in used for m in GROUPS[g])]
    group_asset = {}
    for g in groups_used:
        members = [m for m in GROUPS[g] if m in used]
        group_asset[g] = {}
        for asset in BUNDLE_WEIGHTS:
            vals = []
            for m in members:
                rep, js = used[m]
                v = next(x for x in rep["assets"] if x["asset"] == asset)
                vals.append(asset_score(v["signal"], v["confidence"], js))
            group_asset[g][asset] = sum(vals) / len(vals)

    assets, bundle = {}, 0.0
    total_w = sum(weights[g] for g in groups_used)
    for asset, bw in BUNDLE_WEIGHTS.items():
        val = (sum(weights[g] * group_asset[g][asset] for g in groups_used) / total_w) if total_w else 0.0
        assets[asset] = val
        bundle += bw * val
    group_bundle = {g: sum(BUNDLE_WEIGHTS[a] * group_asset[g][a] for a in BUNDLE_WEIGHTS) for g in groups_used}

    opp = 0
    for g in groups_used:
        members = [m for m in GROUPS[g] if m in used]
        if all(used[m][0]["bundle_view"]["has_opportunity"] == "yes" for m in members) and len(members) == len(GROUPS[g]):
            opp += 1
    veto = used["risk"][0].get("veto") if "risk" in used else None
    need = required(len(groups))
    status = "OK" if len(groups_used) >= need else "NO_VERDICT"
    return {"status": status, "bundle_score": round(bundle, 2),
            "assets": {a: round(v, 2) for a, v in assets.items()},
            "group_scores": {g: round(v, 2) for g, v in group_bundle.items()},
            "groups_used": groups_used, "dropped": dropped,
            "opportunity_groups": opp, "veto": veto,
            "groups_active": groups, "groups_required": need, "opportunity_required": need,
            "judge_scores": {a: used[a][1] for a in used}}


def decide(combined, hard, invested, expected_move_pct, basket=None):
    """Turn the combined score into BUY / WAIT / SELL / NO_VERDICT with reasons (design sections 7-8)."""
    reasons = list(hard.get("reasons", []))
    if combined["status"] != "OK":
        return {"verdict": "NO_VERDICT", "reasons": reasons + ["too few agent groups reported validly"]}
    if hard.get("force"):
        return {"verdict": hard["force"], "reasons": reasons}
    score, veto = combined["bundle_score"], combined.get("veto")
    if invested:
        if veto:
            return {"verdict": "SELL", "reasons": reasons + [f"risk veto: {veto['reason']}"]}
        if score <= SELL_THRESHOLD:
            return {"verdict": "SELL", "reasons": reasons + [f"bundle score {score} <= {SELL_THRESHOLD}"]}
        return {"verdict": "WAIT", "reasons": reasons + ["hold: no sell condition met"]}
    blocks = []
    if score < BUY_THRESHOLD:
        blocks.append(f"bundle score {score} below {BUY_THRESHOLD}")
    need = combined.get("opportunity_required", required(4))
    if combined["opportunity_groups"] < need:
        blocks.append(f"only {combined['opportunity_groups']} agent groups see an opportunity, {need} needed")
    if veto:
        blocks.append(f"risk veto: {veto['reason']}")
    if hard.get("block_buy"):
        blocks.append("major event within 48 hours")
    blocks += pullback_blocks(basket)
    if expected_move_pct is None or expected_move_pct < MIN_EXPECTED_MOVE_PCT:
        blocks.append(f"expected 4-week move {expected_move_pct}% below {MIN_EXPECTED_MOVE_PCT}%")
    if blocks:
        return {"verdict": "WAIT", "reasons": reasons + blocks}
    return {"verdict": "BUY", "reasons": reasons + ["all buy conditions met"]}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reports", required=True, help="Directory of <agent>.json reports")
    ap.add_argument("--judge", required=True, help='JSON {"agent": score 0-100}')
    ap.add_argument("--screen", required=True, help="screen.py JSON report")
    ap.add_argument("--data", required=True, help="Dataset saved by screen.py --save-data")
    ap.add_argument("--position", required=True, help="state/position.json")
    ap.add_argument("--manager", required=True,
                    help='JSON {"event_within_48h": bool, "expected_move_pct": number, "notes": "..."}')
    args = ap.parse_args(argv)
    try:
        reports = {}
        for agent in AGENTS:
            p = Path(args.reports) / f"{agent}.json"
            if p.exists():
                reports[agent] = json.loads(p.read_text(encoding="utf-8"))
        judge = json.loads(Path(args.judge).read_text(encoding="utf-8"))
        judge = judge.get("scores", judge)          # bluechip-judge returns {"scores": ..., "reasons": ...}
        scr = json.loads(Path(args.screen).read_text(encoding="utf-8"))
        data = json.loads(Path(args.data).read_text(encoding="utf-8"))
        position = risk_rules.load_position(args.position)
        manager = json.loads(Path(args.manager).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    combined = combine(reports, judge)
    dd = risk_rules.drawdown_since_entry(data, position["entry_date"]) if position["invested"] else None
    hard = risk_rules.hard_rules(scr["data_quality"]["status"], position["invested"], dd,
                                 bool(manager.get("event_within_48h")))
    decision = decide(combined, hard, position["invested"], manager.get("expected_move_pct"), scr.get("basket"))
    out = {"mode": "SHADOW", "decision": decision, "combined": combined, "hard_rules": hard,
           "position": position, "drawdown_since_entry_pct": dd, "manager": manager,
           "thresholds": {"buy": BUY_THRESHOLD, "sell": SELL_THRESHOLD,
                          "required_share_of_groups": REQUIRED_SHARE, "active_groups": ACTIVE_GROUPS,
                          "min_expected_move_pct": MIN_EXPECTED_MOVE_PCT,
                          "pullback_max_atr": PULLBACK_MAX_ATR, "pullback_rsi": list(PULLBACK_RSI)}}
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
