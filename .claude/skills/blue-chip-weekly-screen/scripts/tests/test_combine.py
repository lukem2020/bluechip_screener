"""Per-stock agent verdicts: Technical agent report x Judge score, beside the rule signal from the ratings."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import combine  # noqa: E402

NAMES = combine.ASSETS


def report(per=None, opp="no", signal="neutral", conf=30):
    per = per or {}
    return {"agent": "technical", "as_of": "2026-12-25T21:20:00Z",
            "assets": [{"asset": a, "has_opportunity": per.get(a, (signal, conf, opp))[2],
                        "signal": per.get(a, (signal, conf, opp))[0], "confidence": per.get(a, (signal, conf, opp))[1],
                        "facts": [{"text": "x", "source": "stocks.json", "date": "2026-12-25"}],
                        "opinions": [], "inferences": []} for a in NAMES]}


STOCKS = {"assets": {a: {"signal": "NEUTRAL"} for a in NAMES}}


def test_assets_are_the_ten_rated_instruments():
    assert NAMES == ["NVDA", "GOOGL", "AAPL", "MSFT", "AMZN", "META", "SPCX", "BTC", "ETH", "ANTX"]


def test_valid_report_passes():
    combine.validate_report(report())


@pytest.mark.parametrize("mutate, msg", [
    (lambda r: r.update(agent="risk"), "agent"),
    (lambda r: r["assets"].pop(), "assets"),
    (lambda r: r["assets"][0].update(signal="moon"), "signal"),
    (lambda r: r["assets"][0].update(confidence=101), "confidence"),
    (lambda r: r["assets"][0].update(has_opportunity="maybe"), "has_opportunity"),
    (lambda r: r["assets"][0]["facts"].append({"text": "no source"}), "source"),
])
def test_invalid_reports_are_rejected(mutate, msg):
    r = report()
    mutate(r)
    with pytest.raises(combine.ReportError, match=msg):
        combine.validate_report(r)


def test_score_and_verdict_per_asset():
    rep = report({"NVDA": ("bullish", 80, "yes"), "BTC": ("bearish", 90, "no"), "AAPL": ("bullish", 80, "no")})
    out = combine.combine(rep, {"scores": {"technical": 50}}, STOCKS)
    nv, btc, aapl = out["assets"]["NVDA"], out["assets"]["BTC"], out["assets"]["AAPL"]
    assert nv["agent_score"] == pytest.approx(40) and nv["agent_verdict"] == "BUY"
    assert btc["agent_score"] == pytest.approx(-45) and btc["agent_verdict"] == "SELL"
    assert aapl["agent_verdict"] == "NEUTRAL"                  # bullish enough but no opportunity flagged
    assert out["assets"]["GOOGL"]["agent_verdict"] == "NEUTRAL"
    assert out["mode"] == "SHADOW" and out["judge_score"] == 50


def test_threshold_edges():
    rep = report({"NVDA": ("bullish", 35, "yes"), "MSFT": ("bearish", 34, "no")})
    out = combine.combine(rep, {"technical": 100}, STOCKS)
    assert out["assets"]["NVDA"]["agent_verdict"] == "BUY" and out["assets"]["MSFT"]["agent_verdict"] == "NEUTRAL"


def test_rule_signal_and_agreement_reported():
    stocks = {"assets": dict(STOCKS["assets"], NVDA={"signal": "BUY"}, ETH={"signal": "UNAVAILABLE"})}
    rep = report({"NVDA": ("bullish", 90, "yes")})
    out = combine.combine(rep, {"technical": 100}, stocks)
    assert out["assets"]["NVDA"]["rule_signal"] == "BUY" and out["assets"]["NVDA"]["agree"] is True
    assert out["assets"]["ETH"]["agent_verdict"] == "NO_VERDICT"    # no rating, no agent verdict


def test_invalid_report_or_missing_judge_gives_no_verdict():
    bad = report()
    bad["assets"][0]["signal"] = "moon"
    out = combine.combine(bad, {"technical": 80}, STOCKS)
    assert out["status"] == "NO_VERDICT" and all(a["agent_verdict"] == "NO_VERDICT" for a in out["assets"].values())
    assert combine.combine(report(), {}, STOCKS)["status"] == "NO_VERDICT"
