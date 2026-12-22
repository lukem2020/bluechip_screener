"""Kraken data layer: fetching, validation and timeframe helpers (offline, faked responses)."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kraken_data as kd  # noqa: E402
from helpers import DAY, H4, T0, FakeResp, bars  # noqa: E402


def test_ten_pairs_in_order():
    assert [kd.NAMES[p] for p in kd.PAIRS] == ["NVDA", "GOOGL", "AAPL", "MSFT", "AMZN", "META", "SPCX", "BTC", "ETH", "ANTX"]
    assert [p for p in kd.PAIRS if not kd.is_tokenized(p)] == ["XXBTZUSD", "XETHZUSD"]


def test_fetch_uses_asset_class_for_stocks_only_and_drops_forming_bar(monkeypatch):
    seen = []

    def fake(url, timeout):
        seen.append((url, timeout))
        rows = [[T0, "1", "2", "0.5", "1.5", "1.4", "10", 3], [T0 + DAY, "1.5", "2", "1", "1.8", "1.7", "5", 2]]
        return FakeResp(json.dumps({"error": [], "result": {"P": rows, "last": 0}}).encode())

    monkeypatch.setattr(kd.urllib.request, "urlopen", fake)
    assert kd.fetch_ohlc("NVDAxUSD", 1440) == [[T0, 1.0, 2.0, 0.5, 1.5, 10.0]]
    assert "asset_class=tokenized_asset" in seen[0][0] and seen[0][1] == 20
    kd.fetch_ohlc("XXBTZUSD", 240)
    assert "asset_class" not in seen[1][0] and "interval=240" in seen[1][0]


@pytest.mark.parametrize("payload", [
    {"error": ["EGeneral:Invalid arguments"], "result": {}},
    {"error": [], "result": {"last": 0}},
    {"error": [], "result": {"P": [[T0, "1", "0.5", "0.8", "0.9", "0", "1", 1], [T0 + DAY, "1", "2", "1", "1", "1", "1", 1]],
                             "last": 0}},
    {"error": [], "result": {"P": [[T0, "1", "2"], [T0 + DAY, "1", "2", "1", "1", "1", "1", 1]], "last": 0}},
])
def test_fetch_raises_on_errors_and_bad_rows(monkeypatch, payload):
    monkeypatch.setattr(kd.urllib.request, "urlopen", lambda url, timeout: FakeResp(json.dumps(payload).encode()))
    with pytest.raises(kd.DataError):
        kd.fetch_ohlc("NVDAxUSD", 240)


@pytest.mark.parametrize("row", [
    [T0, 1, 0.5, 0.8, 0.9], [T0, 1, 2, 0.5, 2.5], [T0, 0, 2, 0.5, 1], [T0, 1, 2, -1, 1],
    [T0, 1, float("inf"), 0.5, 1], [T0, 1, 2, 0.5],
])
def test_invalid_bar_is_rejected(row):
    with pytest.raises(kd.DataError):
        kd.validate_rows("P", [row])


def test_timestamps_must_increase_and_valid_rows_pass():
    with pytest.raises(kd.DataError):
        kd.validate_rows("P", [[T0 + DAY, 1, 2, 0.5, 1], [T0, 1, 2, 0.5, 1]])
    rows = bars([1, 2, 3])
    assert kd.validate_rows("P", rows) == rows


def test_fetch_all_uses_one_timeframe_for_all_ten_pairs(monkeypatch):
    seen = []

    def fake(url, timeout):
        seen.append(url)
        rows = [[T0 + i * H4, "1", "2", "0.5", "1.5", "1.4", "10", 3] for i in range(3)]
        return FakeResp(json.dumps({"error": [], "result": {"P": rows, "last": 0}}).encode())

    monkeypatch.setattr(kd.urllib.request, "urlopen", fake)
    data, errors = kd.fetch_all(pause=0)
    assert data["timeframe"] == "4h" and not errors and set(data["main"]) == set(kd.PAIRS)
    assert len(seen) == 10 and all("interval=240" in u for u in seen)
    seen.clear()
    data, _ = kd.fetch_all(timeframe="1d", pause=0)
    assert data["timeframe"] == "1d" and len(seen) == 10 and all("interval=1440" in u for u in seen)


def test_fetch_all_reports_a_failing_pair_and_keeps_the_rest(monkeypatch):
    def fake(url, timeout):
        if "NVDAxUSD" in url:
            return FakeResp(json.dumps({"error": ["EQuery:Unknown asset pair"], "result": {}}).encode())
        rows = [[T0 + i * H4, "1", "2", "0.5", "1.5", "1.4", "10", 3] for i in range(3)]
        return FakeResp(json.dumps({"error": [], "result": {"P": rows, "last": 0}}).encode())

    monkeypatch.setattr(kd.urllib.request, "urlopen", fake)
    data, errors = kd.fetch_all(pause=0)
    assert "NVDAxUSD" not in data["main"] and len(data["main"]) == 9 and "Unknown asset pair" in errors[0]


def test_timeframe_helpers_read_old_and_new_datasets():
    old = {"daily": {"P": bars([1, 2])}}
    assert kd.dataset_timeframe(old) == "1d" and kd.main_bars(old) is old["daily"]
    new = {"timeframe": "4h", "main": {"P": []}}
    assert kd.dataset_timeframe(new) == "4h" and kd.main_bars(new) is new["main"]
    assert kd.DEFAULT_TIMEFRAME == "4h" and kd.TIMEFRAMES == {"4h": H4, "1d": DAY}
    assert kd.utc(T0).endswith("UTC") and kd.utc(None) is None
