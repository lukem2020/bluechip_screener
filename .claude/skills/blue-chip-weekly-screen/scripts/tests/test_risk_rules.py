"""Tests for the hard risk rules that override every agent."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import risk_rules  # noqa: E402
import screen  # noqa: E402
from test_screen import DAY, T0, bars  # noqa: E402


def dataset(path):
    return {"daily": {p: bars(path) for p in screen.WEIGHTS}}


def test_drawdown_since_entry_uses_peak_after_entry():
    path = [100] * 70 + [120] * 10 + [96] * 5               # rise to 120 then fall to 96
    ds = dataset(path)
    entry = screen._utc(T0 + 65 * DAY)[:10]
    assert risk_rules.drawdown_since_entry(ds, entry) == pytest.approx(-20.0)


def test_drawdown_none_when_not_found():
    assert risk_rules.drawdown_since_entry(dataset([100] * 70), "2001-01-01") is None


def test_hard_rules():
    r = risk_rules.hard_rules("FAILED", invested=False, drawdown_pct=None, event_within_48h=False)
    assert r["force"] == "WAIT"
    r = risk_rules.hard_rules("OK", invested=True, drawdown_pct=-15.0, event_within_48h=False)
    assert r["force"] == "SELL"
    r = risk_rules.hard_rules("OK", invested=True, drawdown_pct=-14.9, event_within_48h=False)
    assert r["force"] is None
    r = risk_rules.hard_rules("PARTIAL", invested=False, drawdown_pct=None, event_within_48h=True)
    assert r["force"] is None and r["block_buy"] is True and r["reasons"]


def test_position_file(tmp_path):
    assert risk_rules.load_position(tmp_path / "missing.json") == {"invested": False, "entry_date": None}
    p = tmp_path / "position.json"
    p.write_text('{"invested": true, "entry_date": "2026-11-06"}')
    assert risk_rules.load_position(p) == {"invested": True, "entry_date": "2026-11-06"}
    p.write_text('{"invested": "yes"}')
    with pytest.raises(ValueError):
        risk_rules.load_position(p)
