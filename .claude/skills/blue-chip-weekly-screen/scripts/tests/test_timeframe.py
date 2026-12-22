"""4h is the default timeframe for the basket, every asset and ANTX; daily stays available."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import screen  # noqa: E402
from test_screen import DAY, T0, FakeResp, bars  # noqa: E402

H4 = 4 * 3600


def four_hour_dataset(n=300, antx=True):
    main = {}
    for k, p in enumerate(screen.WEIGHTS):
        main[p] = bars([100 * (1 + 0.001 * i) * (1 + 0.01 * ((i + k) % 5 - 2)) for i in range(n)], step=H4)
    if antx:
        main[screen.ANTX] = bars([100 + (i % 9) for i in range(n)], step=H4)
    return {"timeframe": "4h", "main": main}


def test_default_timeframe_is_4h():
    assert screen.DEFAULT_TIMEFRAME == "4h"
    assert screen.TIMEFRAMES["4h"] == H4 and screen.TIMEFRAMES["1d"] == DAY


def test_old_daily_datasets_still_read_as_daily():
    ds = {"daily": {"P": bars([1, 2])}}
    assert screen.dataset_timeframe(ds) == "1d" and screen.main_bars(ds) is ds["daily"]


def test_basket_builds_on_a_4h_grid():
    a = bars([100, 110, 110], step=H4)
    idx = screen.build_basket({"A": a}, {"A": 1.0}, step=H4)
    assert [r[0] for r in idx] == [T0, T0 + H4, T0 + 2 * H4]
    assert idx[-1][4] == pytest.approx(110)


def test_evaluate_on_4h_uses_4h_for_basket_assets_and_antx():
    rep = screen.evaluate(four_hour_dataset())
    assert rep["timeframe"] == "4h"
    assert rep["basket"]["verdict"] in {"BUY", "WAIT", "SELL"}
    assert "4h" in rep["basket"]["atr_method"]
    assert rep["breadth"]["n"] == 9
    assert {"BTC", "NVDA", "ANTX"} <= set(rep["timing_4h"])         # timing comes from the same 4h bars
    assert rep["antx"]["verdict"] in {"BUY", "WAIT", "SELL", "TREND_BROKEN"}
    assert rep["last_bar"] == rep["last_daily_bar"]                   # alias kept for older readers


def test_change_windows_are_measured_in_days_not_bars():
    ds = four_hour_dataset()
    rep = screen.evaluate(ds)
    idx = screen.build_basket(ds["main"], screen.WEIGHTS, step=H4)
    c = [r[4] for r in idx]
    assert rep["basket"]["change_5d_pct"] == pytest.approx(round(100 * (c[-1] / c[-31] - 1), 2))


def test_4h_staleness_is_measured_in_4h_bars():
    ds = four_hour_dataset()
    last = max(r[-1][0] for r in ds["main"].values())
    fresh = screen.evaluate(ds, now=last + H4 + 600)
    assert fresh["data_quality"]["status"] == "OK"
    ds["main"]["XETHZUSD"] = ds["main"]["XETHZUSD"][:-6]             # one day behind on 4h bars
    rep = screen.evaluate(ds, now=last + H4 + 600)
    assert "ETH" in rep["data_quality"]["stale"]


def test_as_of_on_4h_ignores_later_bars():
    ds = four_hour_dataset()
    cutoff = T0 + 200 * H4
    early = screen.evaluate(ds, as_of=cutoff)
    for rows in ds["main"].values():
        for r in rows:
            if r[0] > cutoff:
                r[4] = r[2] = r[4] * 3
    later = screen.evaluate(ds, as_of=cutoff)
    assert later["basket"] == early["basket"] and later["antx"] == early["antx"]


def test_fetch_all_uses_4h_for_every_pair_including_antx(monkeypatch):
    seen = []

    def fake(url, timeout):
        seen.append(url)
        rows = [[T0 + i * H4, "1", "2", "0.5", "1.5", "1.4", "10", 3] for i in range(3)]
        return FakeResp(json.dumps({"error": [], "result": {"P": rows, "last": 0}}).encode())

    monkeypatch.setattr(screen.urllib.request, "urlopen", fake)
    data, missing = screen.fetch_all(timeframe="4h", pause=0)
    assert data["timeframe"] == "4h" and not missing
    assert set(data["main"]) == set(screen.WEIGHTS) | {screen.ANTX}
    assert len(seen) == 10 and all("interval=240" in u for u in seen)


def test_daily_timeframe_still_available(monkeypatch):
    seen = []
    monkeypatch.setattr(screen.urllib.request, "urlopen", lambda url, timeout: (seen.append(url), FakeResp(
        json.dumps({"error": [], "result": {"P": [[T0, "1", "2", "0.5", "1.5", "1", "1", 1]] * 1 +
                    [[T0 + DAY, "1", "2", "0.5", "1.5", "1", "1", 1]], "last": 0}}).encode()))[1])
    data, _ = screen.fetch_all(timeframe="1d", pause=0)
    assert data["timeframe"] == "1d"
    assert sum("interval=1440" in u for u in seen) == 10 and sum("interval=240" in u for u in seen) == 3


def test_drawdown_and_grading_work_on_4h_bars():
    import risk_rules
    import shadow_log
    path = [100] * 300 + [120] * 60 + [96] * 30
    ds = {"timeframe": "4h", "main": {p: bars(path, step=H4) for p in screen.WEIGHTS}}
    entry = screen._utc(T0 + 250 * H4)[:10]
    assert risk_rules.drawdown_since_entry(ds, entry) == pytest.approx(-20.0)
    rising = {"timeframe": "4h", "main": {p: bars([100 + i * 0.05 for i in range(400)], step=H4)
                                           for p in screen.WEIGHTS}}
    e = {"last_daily_bar": T0 + 100 * H4, "rule_verdict": "WAIT", "agent_verdict": "BUY", "bundle_score": 0,
         "group_scores": {}, "invested": False, "grade": None}
    g = shadow_log.grade([e], rising)[0]["grade"]
    later = 100 + (100 + 28 * 6) * 0.05
    assert g["return_4w_pct"] == pytest.approx(100 * (later / (100 + 100 * 0.05) - 1), abs=0.01)
