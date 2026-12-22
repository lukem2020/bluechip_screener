"""Tests for combining agent reports into one bundle score and decision."""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import combine  # noqa: E402

ASSETS = list(combine.BUNDLE_WEIGHTS)


def report(agent, signal="neutral", conf=50, opp="no", per_asset=None, veto=None):
    per_asset = per_asset or {}
    return {
        "agent": agent,
        "as_of": "2026-12-25T21:20:00Z",
        "bundle_view": {"has_opportunity": opp, "signal": signal, "confidence": conf},
        "assets": [
            {"asset": a, "has_opportunity": opp,
             "signal": per_asset.get(a, (signal, conf))[0],
             "confidence": per_asset.get(a, (signal, conf))[1],
             "facts": [{"text": "x", "source": "https://example.com", "date": "2026-12-23"}],
             "opinions": [], "inferences": []}
            for a in ASSETS
        ],
        "veto": veto,
    }


def all_reports(signal="bullish", conf=80, opp="yes"):
    return {a: report(a, signal, conf, opp) for a in combine.AGENTS}


FULL_JUDGE = {a: 100 for a in combine.AGENTS}
ALL = list(combine.GROUPS)


# ---------- validation ----------

def test_valid_report_passes():
    combine.validate_report(report("macro"))


@pytest.mark.parametrize("mutate, msg", [
    (lambda r: r.update(agent="astrologer"), "agent"),
    (lambda r: r["assets"].pop(), "assets"),
    (lambda r: r["assets"][0].update(signal="very bullish"), "signal"),
    (lambda r: r["assets"][0].update(confidence=150), "confidence"),
    (lambda r: r["assets"][0].update(has_opportunity="maybe"), "has_opportunity"),
    (lambda r: r["assets"][0]["facts"].append({"text": "no source"}), "source"),
    (lambda r: r.update(veto={"reason": "x"}), "veto"),          # only risk may veto
])
def test_invalid_reports_are_rejected(mutate, msg):
    r = report("macro")
    mutate(r)
    with pytest.raises(combine.ReportError, match=msg):
        combine.validate_report(r)


def test_risk_may_veto_with_reason():
    combine.validate_report(report("risk", veto={"reason": "event risk", "evidence": []}))


# ---------- scoring ----------

def test_asset_score_formula():
    assert combine.asset_score("bullish", 70, 90) == pytest.approx(63)
    assert combine.asset_score("bearish", 60, 50) == pytest.approx(-30)
    assert combine.asset_score("neutral", 99, 100) == 0


def test_worked_example_from_design():
    # NVDA: technical +63, macro 0, company +40 (both beliefs), risk -30 -> +18.25 average
    reps = {
        "technical": report("technical", per_asset={"NVDA": ("bullish", 70)}),
        "macro": report("macro"),
        "company_cautious": report("company_cautious", per_asset={"NVDA": ("bullish", 40)}),
        "company_opportunistic": report("company_opportunistic", per_asset={"NVDA": ("bullish", 40)}),
        "risk": report("risk", per_asset={"NVDA": ("bearish", 60)}),
    }
    judge = dict(FULL_JUDGE, technical=90, risk=50)
    res = combine.combine(reps, judge, groups=ALL)
    assert res["assets"]["NVDA"] == pytest.approx((63 + 0 + 40 - 30) / 4)


def test_bundle_score_uses_bundle_weights():
    reps = {a: report(a, per_asset={"BTC": ("bearish", 100)}) for a in combine.AGENTS}
    res = combine.combine(reps, FULL_JUDGE, groups=ALL)
    assert res["assets"]["BTC"] == pytest.approx(-100)
    assert res["bundle_score"] == pytest.approx(-20)           # BTC is 20% of the bundle


def test_two_company_beliefs_share_one_weight():
    reps = all_reports("neutral", 0, "no")
    reps["company_cautious"] = report("company_cautious", "bullish", 100)
    reps["company_opportunistic"] = report("company_opportunistic", "bearish", 100)
    assert combine.combine(reps, FULL_JUDGE, groups=ALL)["bundle_score"] == pytest.approx(0)


def test_invalid_or_unjudged_report_is_dropped_and_listed():
    reps = all_reports()
    reps["macro"]["assets"][0]["signal"] = "moon"
    judge = dict(FULL_JUDGE)
    del judge["risk"]
    res = combine.combine(reps, judge, groups=ALL)
    assert "macro" in res["dropped"] and "risk" in res["dropped"]
    assert res["groups_used"] == ["technical", "company"]
    assert res["status"] == "NO_VERDICT"                        # fewer than 3 of 4 groups


def test_opportunity_count_needs_both_company_beliefs():
    reps = all_reports(opp="yes")
    reps["company_opportunistic"]["bundle_view"]["has_opportunity"] = "no"
    assert combine.combine(reps, FULL_JUDGE, groups=ALL)["opportunity_groups"] == 3


# ---------- decision ----------

PULLBACK = {"close": 100.5, "ema20": 100.0, "atr": 2.0, "rsi": 50.0}      # inside the pullback zone


def decide(score=50, opp=4, veto=None, invested=False, expected=5.0, hard=None, status="OK", opp_required=3,
           basket=PULLBACK):
    combined = {"status": status, "bundle_score": score, "opportunity_groups": opp, "veto": veto,
                "opportunity_required": opp_required}
    return combine.decide(combined, hard or {"force": None, "block_buy": False, "reasons": []},
                          invested=invested, expected_move_pct=expected, basket=basket)


def test_buy_when_every_condition_holds():
    assert decide()["verdict"] == "BUY"


@pytest.mark.parametrize("kw", [
    dict(score=34), dict(opp=2), dict(veto={"reason": "x"}), dict(expected=3.9),
    dict(hard={"force": None, "block_buy": True, "reasons": ["CPI in 24h"]}),
])
def test_buy_blocked(kw):
    out = decide(**kw)
    assert out["verdict"] == "WAIT" and out["reasons"]


def test_sell_when_invested_and_score_low_or_veto():
    assert decide(score=-35, invested=True)["verdict"] == "SELL"
    assert decide(score=10, invested=True, veto={"reason": "x"})["verdict"] == "SELL"
    assert decide(score=-34, invested=True)["verdict"] == "WAIT"


def test_buffer_means_no_sell_when_not_invested():
    assert decide(score=-90, invested=False)["verdict"] == "WAIT"


def test_hard_rule_overrides_everything():
    hard = {"force": "SELL", "block_buy": False, "reasons": ["down 16% from peak"]}
    assert decide(score=90, invested=True, hard=hard)["verdict"] == "SELL"


def test_no_verdict_passes_through():
    assert decide(status="NO_VERDICT")["verdict"] == "NO_VERDICT"


# ---------- active two-agent team (technical + risk) ----------

def test_active_team_is_technical_and_risk_at_half_weight_each():
    assert combine.ACTIVE_GROUPS == ["technical", "risk"]
    assert combine.group_weights(combine.ACTIVE_GROUPS) == {"technical": 0.5, "risk": 0.5}


def test_two_agent_team_needs_both_groups_and_ignores_switched_off_reports():
    reps = {"technical": report("technical", "bullish", 80, "yes"), "risk": report("risk", "bearish", 40, "yes"),
            "macro": report("macro", "bearish", 100, "yes")}                  # switched off: must be ignored
    res = combine.combine(reps, {"technical": 100, "risk": 50, "macro": 100})
    assert res["groups_used"] == ["technical", "risk"]
    assert res["bundle_score"] == pytest.approx((80 - 20) / 2)
    assert res["groups_required"] == 2 and res["opportunity_required"] == 2
    assert res["opportunity_groups"] == 2 and res["status"] == "OK"
    assert "macro" not in res["dropped"]


def test_two_agent_team_without_risk_report_gives_no_verdict():
    res = combine.combine({"technical": report("technical", "bullish", 80, "yes")}, {"technical": 100})
    assert res["status"] == "NO_VERDICT" and res["dropped"]["risk"] == "missing"


def test_buy_with_two_groups_requires_both_to_see_opportunity():
    assert decide(score=50, opp=2, opp_required=2)["verdict"] == "BUY"
    assert decide(score=50, opp=1, opp_required=2)["verdict"] == "WAIT"


# ---------- pullback gate (no agent BUY into a stretched basket) ----------

@pytest.mark.parametrize("basket, why", [
    ({"close": 102.5, "ema20": 100.0, "atr": 2.0, "rsi": 50.0}, "ATR"),     # 1.25 ATR above EMA20
    ({"close": 100.5, "ema20": 100.0, "atr": 2.0, "rsi": 62.0}, "RSI"),     # RSI above 55
    ({"close": 100.5, "ema20": 100.0, "atr": 2.0, "rsi": 38.0}, "RSI"),     # RSI below 40
    (None, "pullback"),                                                      # numbers missing
    ({"close": 100.5, "ema20": 100.0, "atr": None, "rsi": 50.0}, "pullback"),
])
def test_buy_blocked_when_basket_is_not_in_a_pullback(basket, why):
    out = decide(score=90, opp=4, expected=8.0, basket=basket)
    assert out["verdict"] == "WAIT"
    assert any(why in r for r in out["reasons"])


def test_pullback_gate_edges_match_the_rule_based_screen():
    assert decide(basket={"close": 102.0, "ema20": 100.0, "atr": 2.0, "rsi": 40.0})["verdict"] == "BUY"
    assert decide(basket={"close": 98.0, "ema20": 100.0, "atr": 2.0, "rsi": 55.0})["verdict"] == "BUY"


def test_pullback_gate_does_not_affect_sell_or_hold():
    stretched = {"close": 110.0, "ema20": 100.0, "atr": 2.0, "rsi": 80.0}
    assert decide(score=-50, invested=True, basket=stretched)["verdict"] == "SELL"
    assert decide(score=20, invested=True, basket=stretched)["verdict"] == "WAIT"
