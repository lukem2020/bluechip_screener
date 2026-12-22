#!/usr/bin/env python3
"""Hard risk rules that override every agent (docs/agent-design.md, section 8).

  - screen.py data quality FAILED      -> WAIT (no new risk on bad data)
  - invested and basket down 15%+ from
    its peak since entry               -> SELL
  - major event within 48 hours        -> no BUY
"""

import datetime as dt
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import screen  # noqa: E402

MAX_DRAWDOWN_PCT = -15.0


def load_position(path):
    """{"invested": bool, "entry_date": "YYYY-MM-DD" or null}. A missing file means not invested."""
    p = Path(path)
    if not p.exists():
        return {"invested": False, "entry_date": None}
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data.get("invested"), bool):
        raise ValueError("position.json: invested must be true or false")
    entry = data.get("entry_date")
    if entry is not None:
        dt.date.fromisoformat(entry)
    if data["invested"] and entry is None:
        raise ValueError("position.json: entry_date is required when invested")
    return {"invested": data["invested"], "entry_date": entry}


def drawdown_since_entry(dataset, entry_date):
    """Basket % change from its highest close since entry_date to the latest close, or None."""
    daily = {p: r for p, r in screen.main_bars(dataset).items() if p in screen.WEIGHTS}
    idx = screen.build_basket(daily, screen.WEIGHTS, screen.TIMEFRAMES[screen.dataset_timeframe(dataset)])
    start = int(dt.datetime.fromisoformat(entry_date).replace(tzinfo=dt.timezone.utc).timestamp())
    if not idx or start < idx[0][0]:
        return None          # entry predates the data: the true peak since entry is unknown
    closes = [r[4] for r in idx if r[0] >= start]
    if not closes:
        return None
    return round(100 * (closes[-1] / max(closes) - 1), 2)


def hard_rules(data_status, invested, drawdown_pct, event_within_48h):
    out = {"force": None, "block_buy": False, "reasons": []}
    if data_status == "FAILED":
        out["force"] = "WAIT"
        out["reasons"].append("screen data quality FAILED: no new risk on bad data")
    if invested and drawdown_pct is None:
        out["reasons"].append("drawdown since entry unknown (entry date outside the data): 15% rule not checked")
    if invested and drawdown_pct is not None and drawdown_pct <= MAX_DRAWDOWN_PCT:
        out["force"] = "SELL"
        out["reasons"].append(f"basket {drawdown_pct}% from its peak since entry (limit {MAX_DRAWDOWN_PCT}%)")
    if event_within_48h:
        out["block_buy"] = True
        out["reasons"].append("major event within 48 hours: no BUY")
    return out
