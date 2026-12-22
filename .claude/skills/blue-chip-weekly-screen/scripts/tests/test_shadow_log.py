"""Tests for the shadow log: append, 4-week grading and the scorecard."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import screen  # noqa: E402
import shadow_log  # noqa: E402
from test_screen import DAY, T0, bars  # noqa: E402


def entry(ts, rule="WAIT", agent="WAIT", groups=None, invested=False):
    return {"run_at": "x", "last_daily_bar": ts, "rule_verdict": rule, "agent_verdict": agent,
            "bundle_score": 0, "group_scores": groups or {}, "judge_scores": {}, "invested": invested,
            "engine_sha256": "0" * 64, "grade": None}


@pytest.mark.parametrize("verdict, ret, invested, expected", [
    ("BUY", 2.5, False, "correct"), ("BUY", 1.0, False, "false_alarm"),
    ("SELL", -3.0, True, "correct"), ("SELL", 0.5, True, "false_alarm"),
    ("WAIT", 5.0, False, "missed_move"), ("WAIT", -5.0, True, "missed_exit"),
    ("WAIT", 1.0, False, "correct"), ("NO_VERDICT", 9.0, False, "no_call"),
])
def test_classify(verdict, ret, invested, expected):
    assert shadow_log.classify(verdict, ret, invested) == expected


def test_append_and_read(tmp_path):
    log = tmp_path / "log" / "shadow.jsonl"
    shadow_log.append(log, entry(1))
    shadow_log.append(log, entry(2))
    assert [e["last_daily_bar"] for e in shadow_log.read(log)] == [1, 2]


def test_append_rejects_missing_fields(tmp_path):
    with pytest.raises(ValueError):
        shadow_log.append(tmp_path / "s.jsonl", {"rule_verdict": "WAIT"})


def test_grade_after_four_weeks_only():
    path = [100 + i * 0.5 for i in range(120)]          # steady rise
    data = {"daily": {p: bars(path) for p in screen.WEIGHTS}}
    old = entry(T0 + 60 * DAY, rule="WAIT", agent="BUY", groups={"technical": 40, "risk": -30, "macro": 5})
    recent = entry(T0 + 110 * DAY)
    graded = shadow_log.grade([old, recent], data)
    g = graded[0]["grade"]
    expected = 100 * ((100 + 88 * 0.5) / (100 + 60 * 0.5) - 1)
    assert g["return_4w_pct"] == pytest.approx(expected, abs=0.01)
    assert g["agent"] == "correct" and g["rule"] == "missed_move"
    assert g["groups"] == {"technical": "hit", "risk": "miss", "macro": "abstain"}
    assert graded[1]["grade"] is None                   # not yet 4 weeks old


def test_weights_unchanged_until_enough_evidence():
    entries = [{"grade": {"groups": {"technical": "hit"}}} for _ in range(19)]
    w = shadow_log.suggest_weights(entries)
    assert w["weights"] == pytest.approx({"technical": 0.5, "risk": 0.5})


def test_weights_move_within_caps_after_evidence():
    entries = []
    for i in range(30):
        entries.append({"grade": {"groups": {
            "technical": "hit",                                  # always right
            "macro": "miss",                                     # always wrong
            "company": "hit" if i % 2 else "miss",               # coin flip
            "risk": "hit" if i % 3 else "miss"}}})
    w = shadow_log.suggest_weights(entries, base=shadow_log.combine.group_weights(list(shadow_log.combine.GROUPS)))["weights"]
    assert sum(w.values()) == pytest.approx(1.0)
    assert w["technical"] > w["risk"] > w["macro"]
    assert w["technical"] / w["macro"] == pytest.approx(2.0 / 0.25)   # cap / floor
