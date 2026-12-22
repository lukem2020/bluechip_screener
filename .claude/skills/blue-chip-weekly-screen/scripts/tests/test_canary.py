"""Offline tests for the Kraken response-contract canary (faked responses)."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import canary  # noqa: E402
import screen  # noqa: E402
from test_screen import FakeResp  # noqa: E402

NOW = 1_800_000_000
DAY, H4 = 86400, 4 * 3600


def raw_rows(n, step, end):
    """Kraken-shaped rows: [time, "o", "h", "l", "c", "vwap", "volume", count]; last one is forming."""
    start = end - (n - 1) * step
    return [[start + i * step, "100.0", "101.0", "99.0", "100.5", "100.2", "12.5", 7] for i in range(n)]


def fresh_daily(n=200):
    return raw_rows(n, DAY, (NOW // DAY) * DAY)          # last (forming) bar opens today


def fresh_4h(n=200):
    return raw_rows(n, H4, (NOW // H4) * H4)


def listing(status="online"):
    tok = {p: {"wsname": p, "status": status} for p in screen.WEIGHTS if screen.is_tokenized(p)}
    tok[screen.ANTX] = {"wsname": screen.ANTX, "status": status}
    crypto = {p: {"wsname": p, "status": status} for p in screen.WEIGHTS if not screen.is_tokenized(p)}
    return tok, crypto


def install(monkeypatch, ohlc=None, tok_listing=None, crypto_listing=None):
    tok, crypto = listing()
    tok = tok_listing if tok_listing is not None else tok
    crypto = crypto_listing if crypto_listing is not None else crypto

    def fake(url, timeout):
        if "AssetPairs" in url:
            res = tok if "aclass_base=tokenized_asset" in url else crypto
            return FakeResp(json.dumps({"error": [], "result": res}).encode())
        pair = url.split("pair=")[1].split("&")[0]
        interval = int(url.split("interval=")[1].split("&")[0])
        if ohlc and (pair, interval) in ohlc:
            body = ohlc[(pair, interval)]
        else:
            body = {"error": [], "result": {pair: fresh_daily() if interval == 1440 else fresh_4h(), "last": 0}}
        return FakeResp(json.dumps(body).encode())

    monkeypatch.setattr(canary.urllib.request, "urlopen", fake)


def test_healthy_responses_pass(monkeypatch):
    install(monkeypatch)
    assert canary.run(now=NOW, pause=0) == []


def test_renamed_pair_error_fails(monkeypatch):
    install(monkeypatch, ohlc={("NVDAxUSD", 240): {"error": ["EQuery:Unknown asset pair"], "result": {}}})
    fails = canary.run(now=NOW, pause=0)
    assert any("NVDAxUSD" in f and "Unknown asset pair" in f for f in fails)


def test_changed_row_shape_fails(monkeypatch):
    rows = [r[:7] for r in fresh_4h()]                 # a field was dropped
    install(monkeypatch, ohlc={("XXBTZUSD", 240): {"error": [], "result": {"XXBTZUSD": rows, "last": 0}}})
    assert any("XXBTZUSD" in f and "8 fields" in f for f in canary.run(now=NOW, pause=0))


def test_non_numeric_price_fails(monkeypatch):
    rows = fresh_4h()
    rows[-3][4] = "n/a"
    install(monkeypatch, ohlc={("AAPLxUSD", 240): {"error": [], "result": {"AAPLxUSD": rows, "last": 0}}})
    assert any("AAPLxUSD" in f for f in canary.run(now=NOW, pause=0))


def test_impossible_bar_fails(monkeypatch):
    rows = fresh_4h()
    rows[-3][2] = "50.0"                                   # high below low
    install(monkeypatch, ohlc={("METAxUSD", 240): {"error": [], "result": {"METAxUSD": rows, "last": 0}}})
    assert any("METAxUSD" in f for f in canary.run(now=NOW, pause=0))


def test_stale_data_fails(monkeypatch):
    old = raw_rows(200, H4, (NOW // H4) * H4 - 2 * DAY)
    install(monkeypatch, ohlc={("XETHZUSD", 240): {"error": [], "result": {"XETHZUSD": old, "last": 0}}})
    assert any("XETHZUSD" in f and "stale" in f for f in canary.run(now=NOW, pause=0))


def test_too_little_history_fails(monkeypatch):
    install(monkeypatch, ohlc={("SPCXxUSD", 240): {"error": [], "result": {"SPCXxUSD": fresh_4h(20), "last": 0}}})
    assert any("SPCXxUSD" in f and "bars" in f for f in canary.run(now=NOW, pause=0))


def test_offline_or_unlisted_pair_fails(monkeypatch):
    tok, crypto = listing()
    tok["ANTxUSD"]["status"] = "cancel_only"
    del crypto["XETHZUSD"]
    install(monkeypatch, tok_listing=tok, crypto_listing=crypto)
    fails = canary.run(now=NOW, pause=0)
    assert any("ANTxUSD" in f and "cancel_only" in f for f in fails)
    assert any("XETHZUSD" in f and "not listed" in f for f in fails)


def test_main_exit_code(monkeypatch):
    install(monkeypatch, ohlc={("NVDAxUSD", 240): {"error": ["EQuery:Unknown asset pair"], "result": {}}})
    monkeypatch.setattr(canary.time, "time", lambda: NOW)
    monkeypatch.setattr(canary.time, "sleep", lambda s: None)
    assert canary.main([]) == 1


def test_canary_checks_every_pair_on_4h_only(monkeypatch):
    seen = []
    tok, crypto = listing()

    def fake(url, timeout):
        seen.append(url)
        if "AssetPairs" in url:
            res = tok if "aclass_base=tokenized_asset" in url else crypto
            return FakeResp(json.dumps({"error": [], "result": res}).encode())
        pair = url.split("pair=")[1].split("&")[0]
        return FakeResp(json.dumps({"error": [], "result": {pair: fresh_4h(), "last": 0}}).encode())

    monkeypatch.setattr(canary.urllib.request, "urlopen", fake)
    assert canary.run(now=NOW, pause=0) == []
    ohlc = [u for u in seen if "OHLC" in u]
    assert len(ohlc) == 10 and all("interval=240" in u for u in ohlc)
