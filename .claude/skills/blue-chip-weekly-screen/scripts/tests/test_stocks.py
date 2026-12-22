"""Per-stock screen: TradingView-style ratings and a BUY / SELL / NEUTRAL signal for each of the 10 assets."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import screen  # noqa: E402
import stocks  # noqa: E402
from test_timeframe import H4, four_hour_dataset  # noqa: E402


def test_every_asset_gets_its_own_rating_and_signal():
    rep = stocks.build_report(four_hour_dataset())
    assert rep["timeframe"] == "4h" and len(rep["assets"]) == 10
    for name, a in rep["assets"].items():
        assert a["signal"] in {"BUY", "SELL", "NEUTRAL"}, name
        assert a["summary"]["label"] in ("Strong sell", "Sell", "Neutral", "Buy", "Strong buy")
        assert set(a["oscillators"]["counts"]) == {"sell", "neutral", "buy"}
        assert "classic" in a["pivots"]
    assert set(rep["assets"]) == {"NVDA", "GOOGL", "AAPL", "MSFT", "AMZN", "META", "SPCX", "BTC", "ETH", "ANTX"}
    assert rep["data_quality"]["status"] == "OK"


def test_signal_follows_the_summary_rule():
    rep = stocks.build_report(four_hour_dataset())
    for a in rep["assets"].values():
        lab = a["summary"]["label"]
        expected = "BUY" if lab in ("Buy", "Strong buy") else "SELL" if lab in ("Sell", "Strong sell") else "NEUTRAL"
        assert a["signal"] == expected


def test_stale_or_invalid_asset_is_unavailable_but_others_still_rated():
    ds = four_hour_dataset()
    last = max(r[-1][0] for r in ds["main"].values())
    ds["main"]["XETHZUSD"] = ds["main"]["XETHZUSD"][:-6]              # a day behind
    ds["main"]["AAPLxUSD"][-1][2] = 0.01                               # impossible bar
    rep = stocks.build_report(ds, now=last + H4 + 600)
    assert rep["assets"]["ETH"]["signal"] == "UNAVAILABLE" and "stale" in rep["assets"]["ETH"]["reason"]
    assert rep["assets"]["AAPL"]["signal"] == "UNAVAILABLE" and "invalid" in rep["assets"]["AAPL"]["reason"]
    assert rep["assets"]["NVDA"]["signal"] in {"BUY", "SELL", "NEUTRAL"}
    assert rep["data_quality"]["status"] == "PARTIAL"
    assert set(rep["data_quality"]["unavailable"]) == {"ETH", "AAPL"}


def test_too_few_bars_is_unavailable():
    ds = four_hour_dataset()
    ds["main"]["ANTxUSD"] = ds["main"]["ANTxUSD"][-30:]
    rep = stocks.build_report(ds)
    assert rep["assets"]["ANTX"]["signal"] == "UNAVAILABLE" and "bars" in rep["assets"]["ANTX"]["reason"]


def test_as_of_ignores_later_bars():
    ds = four_hour_dataset()
    cutoff = ds["main"]["NVDAxUSD"][200][0]
    early = stocks.build_report(ds, as_of=cutoff)
    for rows in ds["main"].values():
        for r in rows:
            if r[0] > cutoff:
                r[4] = r[2] = r[4] * 2
    assert stocks.build_report(ds, as_of=cutoff)["assets"] == early["assets"]


def test_cli_reads_a_saved_dataset(tmp_path, capsys):
    p = tmp_path / "data.json"
    p.write_text(json.dumps(four_hour_dataset()))
    assert stocks.main(["--input-json", str(p)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["assets"]["BTC"]["signal"] in {"BUY", "SELL", "NEUTRAL"}
    assert len(out["engine_sha256"]) == 64 and out["signal_rule"].startswith("BUY on Buy or Strong buy")
