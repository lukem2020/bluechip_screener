"""Per-stock backtest: weekly Friday decisions per asset on the ratings signal."""

import datetime as dt
import inspect
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backtest  # noqa: E402
import kraken_data as kd  # noqa: E402
from helpers import H4, bars  # noqa: E402


def dataset(n=6 * 120):
    rising = [100 * (1 + 0.001 * i) * (1 + 0.004 * ((i % 9) - 4)) for i in range(n)]
    falling = [100 * (1 - 0.0008 * i) * (1 + 0.004 * ((i % 9) - 4)) for i in range(n)]
    return {"timeframe": "4h", "main": {p: bars(rising if k % 2 == 0 else falling, step=H4)
                                        for k, p in enumerate(kd.PAIRS)}}


def test_each_asset_trades_on_its_own_signal_on_the_friday_2000_bar():
    res = backtest.run(dataset(), fee=0.01)
    assert res["rule"] == "per-stock ratings" and res["timeframe"] == "4h" and len(res["assets"]) == 10
    nv = res["assets"]["NVDA"]
    assert nv["decisions"] >= 15 and nv["signals"].get("BUY", 0) > 0
    for a in res["assets"].values():
        assert a["fee_trades"] == 2 * len(a["round_trips"]) + (1 if a["ends_invested"] else 0)
    assert "equal_weight_strategy_pct" in res and "equal_weight_buy_and_hold_pct" in res


def test_fees_reduce_returns_and_default_is_one_percent():
    ds = dataset()
    free, paid = backtest.run(ds, fee=0.0), backtest.run(ds, fee=0.01)
    assert paid["equal_weight_strategy_pct"] <= free["equal_weight_strategy_pct"]
    assert inspect.signature(backtest.run).parameters["fee"].default == 0.01


def test_start_date_limits_decisions():
    ds = dataset()
    full = backtest.run(ds)["assets"]["NVDA"]["decisions"]
    mid = ds["main"]["NVDAxUSD"][400][0]
    later = backtest.run(ds, start=mid)["assets"]["NVDA"]["decisions"]
    assert 0 < later < full


def test_decision_timing_is_friday_2000_utc_on_4h():
    when = [r[0] for r in dataset()["main"]["NVDAxUSD"]
            if backtest.weekday(r[0]) == 4 and dt.datetime.fromtimestamp(r[0], dt.timezone.utc).hour == 20]
    assert when and all(t <= t - t % kd.DAY + backtest.RUN_UTC_SECONDS < t + H4 for t in when)
