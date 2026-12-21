"""Fail-closed data checks: invalid bars, stale data and missing basket weight."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import screen  # noqa: E402
from test_screen import DAY, T0, FakeResp, bars, make_dataset  # noqa: E402


@pytest.mark.parametrize("row", [
    [T0, 1, 0.5, 0.8, 0.9],          # high below low
    [T0, 1, 2, 0.5, 2.5],            # close above high
    [T0, 0, 2, 0.5, 1],              # zero price
    [T0, 1, 2, -1, 1],               # negative price
    [T0, 1, float("inf"), 0.5, 1],   # not finite
    [T0, 1, 2, 0.5],                 # too short
])
def test_invalid_bar_is_rejected(row):
    with pytest.raises(screen.DataError):
        screen.validate_rows("P", [row])


def test_timestamps_must_increase():
    with pytest.raises(screen.DataError):
        screen.validate_rows("P", [[T0 + DAY, 1, 2, 0.5, 1], [T0, 1, 2, 0.5, 1]])


def test_valid_rows_pass_through():
    rows = bars([1, 2, 3])
    assert screen.validate_rows("P", rows) == rows


def test_fetch_rejects_bad_kraken_rows(monkeypatch):
    bad = [[T0, "1", "0.5", "0.8", "0.9", "0", "1", 1], [T0 + DAY, "1", "2", "1", "1", "1", "1", 1]]
    monkeypatch.setattr(
        screen.urllib.request, "urlopen",
        lambda url, timeout: FakeResp(json.dumps({"error": [], "result": {"P": bad, "last": 0}}).encode()),
    )
    with pytest.raises(screen.DataError):
        screen.fetch_ohlc("NVDAxUSD", 1440)


def now_after(ds, days=1):
    last = max(r[-1][0] for r in ds["daily"].values())
    return last + days * DAY + 3600


def test_fresh_complete_data_is_ok():
    ds = make_dataset()
    rep = screen.evaluate(ds, now=now_after(ds))
    assert rep["data_quality"]["status"] == "OK"
    assert rep["data_quality"]["basket_weight_available"] == pytest.approx(1.0)


def test_stale_asset_is_excluded_and_reported():
    ds = make_dataset()
    ds["daily"]["XETHZUSD"] = ds["daily"]["XETHZUSD"][:-5]       # 5 days behind
    rep = screen.evaluate(ds, now=now_after(ds))
    dq = rep["data_quality"]
    assert dq["status"] == "PARTIAL" and "ETH" in dq["stale"]
    assert "XETHZUSD" not in rep["assets"]
    assert dq["basket_weight_available"] == pytest.approx(0.9)
    assert rep["basket"]["verdict"] != "NO_VERDICT"


def test_invalid_asset_data_is_excluded_and_reported():
    ds = make_dataset()
    ds["daily"]["AAPLxUSD"][-1][2] = 0.01                        # high below close
    rep = screen.evaluate(ds, now=now_after(ds))
    assert "AAPL" in rep["data_quality"]["invalid"]
    assert "AAPLxUSD" not in rep["assets"]


def test_too_much_missing_weight_gives_no_verdict():
    ds = make_dataset()
    del ds["daily"]["XXBTZUSD"]                                  # 20%
    del ds["daily"]["XETHZUSD"]                                  # 10%
    del ds["daily"]["NVDAxUSD"]                                  # 10% -> 40% missing
    rep = screen.evaluate(ds, now=now_after(ds))
    assert rep["data_quality"]["status"] == "FAILED"
    assert rep["basket"]["verdict"] == "NO_VERDICT"
    assert set(rep["data_quality"]["missing"]) >= {"BTC", "ETH", "NVDA"}


def test_stale_4h_timing_is_dropped():
    ds = make_dataset()
    rep = screen.evaluate(ds, now=now_after(ds))   # synthetic 4h bars end long before the daily bars
    assert "BTC" not in rep["timing_4h"]
    assert "BTC" in rep["data_quality"]["stale_4h"]
    assert rep["antx"]["verdict"] == "UNAVAILABLE"


def test_report_records_engine_fingerprint():
    rep = screen.evaluate(make_dataset())
    assert len(rep["engine_sha256"]) == 64
