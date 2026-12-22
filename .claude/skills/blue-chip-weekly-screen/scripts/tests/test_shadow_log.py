"""Shadow log for the per-stock screen: append, 4-week grading per asset, and the summary."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import screen  # noqa: E402
import shadow_log  # noqa: E402
from test_screen import bars  # noqa: E402

H4 = 4 * 3600
T0 = 1_750_000_000 - (1_750_000_000 % H4)


def entry(ts, nvda=("BUY", "NEUTRAL"), btc=("SELL", "SELL")):
    return {"run_at": "x", "last_bar": ts, "timeframe": "4h", "engine_sha256": "0" * 64,
            "assets": {"NVDA": {"rule": nvda[0], "agent": nvda[1]}, "BTC": {"rule": btc[0], "agent": btc[1]}}}


@pytest.mark.parametrize("verdict, ret, expected", [
    ("BUY", 2.5, "correct"), ("BUY", 1.0, "false_alarm"),
    ("SELL", -3.0, "correct"), ("SELL", 0.5, "false_alarm"),
    ("NEUTRAL", 9.0, "no_call"), ("UNAVAILABLE", 1.0, "no_call"), ("NO_VERDICT", 1.0, "no_call"),
])
def test_classify(verdict, ret, expected):
    assert shadow_log.classify(verdict, ret) == expected


def test_append_and_read(tmp_path):
    log = tmp_path / "log" / "shadow.jsonl"
    shadow_log.append(log, entry(1))
    shadow_log.append(log, entry(2))
    assert [e["last_bar"] for e in shadow_log.read(log)] == [1, 2]


def test_append_rejects_missing_fields(tmp_path):
    with pytest.raises(ValueError):
        shadow_log.append(tmp_path / "s.jsonl", {"assets": {}})


def test_grade_each_asset_after_four_weeks_only():
    n = 6 * 60
    up = [100 + i * 0.1 for i in range(n)]
    down = [100 - i * 0.05 for i in range(n)]
    data = {"timeframe": "4h", "main": {"NVDAxUSD": bars(up, start=T0, step=H4), "XXBTZUSD": bars(down, start=T0, step=H4)}}
    old, recent = entry(T0 + 50 * H4), entry(T0 + 300 * H4)
    graded = shadow_log.grade([old, recent], data)
    g = graded[0]["grade"]
    ret_nvda = 100 * ((100 + 218 * 0.1) / (100 + 50 * 0.1) - 1)          # 28 days = 168 4h bars later
    assert g["NVDA"]["return_4w_pct"] == pytest.approx(ret_nvda, abs=0.01)
    assert g["NVDA"]["rule"] == "correct" and g["NVDA"]["agent"] == "no_call"
    assert g["BTC"]["rule"] == "correct" and g["BTC"]["agent"] == "correct"
    assert graded[1]["grade"] is None


def test_old_bundle_entries_are_left_alone():
    old_format = {"last_daily_bar": 1, "rule_verdict": "SELL", "agent_verdict": "WAIT", "grade": None}
    assert shadow_log.grade([old_format], {"timeframe": "4h", "main": {}}) == [old_format]


def test_summary_counts_per_source():
    entries = [{"assets": {}, "grade": {"NVDA": {"rule": "correct", "agent": "no_call"},
                                        "BTC": {"rule": "false_alarm", "agent": "correct"}}}]
    s = shadow_log.summary(entries)
    assert s["graded_entries"] == 1
    assert s["rule"]["correct"] == 1 and s["rule"]["false_alarm"] == 1
    assert s["agent"]["correct"] == 1 and s["agent"]["no_call"] == 1
