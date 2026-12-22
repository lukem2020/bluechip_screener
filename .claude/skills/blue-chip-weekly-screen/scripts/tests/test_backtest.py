"""Offline tests for the backtest built on the screen engine."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backtest  # noqa: E402
import screen  # noqa: E402
from test_screen import DAY, T0, bars  # noqa: E402


def dataset(path_fn, n=300):
    return {"daily": {p: bars([path_fn(i, k) for i in range(n)]) for k, p in enumerate(screen.WEIGHTS)}}


def test_runs_weekly_on_fridays_and_reports_benchmark():
    ds = dataset(lambda i, k: 100 * (1 + 0.003 * i) * (1 + 0.02 * ((i + k) % 7 - 3) / 3))
    res = backtest.run(ds, fee=0.0)
    assert res["decisions"] > 20
    assert all(backtest.weekday(d["executed"]) == 4 for d in res["log"])
    assert "buy_and_hold_pct" in res and "strategy_pct" in res


def test_never_invested_means_zero_return_and_fees_reduce_returns():
    ds = dataset(lambda i, k: 100 - 0.05 * i)          # steady decline: never a BUY
    res = backtest.run(ds, fee=0.005)
    assert res["round_trips"] == []
    assert res["strategy_pct"] == 0.0
    up = dataset(lambda i, k: 100 * (1 + 0.003 * i) * (1 + 0.02 * ((i + k) % 7 - 3) / 3))
    assert backtest.run(up, fee=0.01)["strategy_pct"] <= backtest.run(up, fee=0.0)["strategy_pct"]


def test_4h_backtest_decides_once_a_week_on_the_friday_2000_bar():
    H4 = 4 * 3600
    n = 6 * 120
    ds = {"timeframe": "4h", "main": {p: bars([100 * (1 + 0.0005 * i) * (1 + 0.01 * ((i + k) % 7 - 3) / 3)
                                                for i in range(n)], step=H4)
                                         for k, p in enumerate(screen.WEIGHTS)}}
    res = backtest.run(ds, fee=0.01)
    assert res["timeframe"] == "4h" and res["decisions"] >= 15
    for d in res["log"]:
        when = backtest.dt.datetime.fromtimestamp(d["executed"], backtest.dt.timezone.utc)
        assert when.weekday() == 4 and when.hour == 20
    assert res["fee_per_side"] == 0.01


def test_default_fee_is_lunos_one_percent():
    import inspect
    assert inspect.signature(backtest.run).parameters["fee"].default == 0.01


def test_vote_rule_can_be_backtested_with_the_same_timing():
    ds = dataset(lambda i, k: 100 * (1 + 0.003 * i) * (1 + 0.02 * ((i + k) % 7 - 3) / 3))
    basket = backtest.run(ds, fee=0.0)
    vote = backtest.run(ds, fee=0.0, rule="vote")
    assert vote["rule"] == "vote" and basket["rule"] == "basket"
    assert [d["executed"] for d in vote["log"]] == [d["executed"] for d in basket["log"]]


def test_per_stock_backtest_trades_each_asset_on_its_own_signal():
    H4 = 4 * 3600
    n = 6 * 120
    rising = [100 * (1 + 0.001 * i) * (1 + 0.004 * ((i % 9) - 4)) for i in range(n)]
    falling = [100 * (1 - 0.0008 * i) * (1 + 0.004 * ((i % 9) - 4)) for i in range(n)]
    main = {p: bars(rising if k % 2 == 0 else falling, step=H4) for k, p in enumerate(screen.WEIGHTS)}
    main[screen.ANTX] = bars(rising, step=H4)
    res = backtest.run_per_stock({"timeframe": "4h", "main": main}, fee=0.01)
    assert res["rule"] == "per-stock ratings" and len(res["assets"]) == 10
    nv = res["assets"]["NVDA"]                      # rising series
    assert nv["decisions"] >= 15 and nv["signals"].get("BUY", 0) > 0
    for a in res["assets"].values():
        assert a["fee_trades"] == 2 * len(a["round_trips"]) + (1 if a["ends_invested"] else 0)
    assert "equal_weight_strategy_pct" in res and "equal_weight_buy_and_hold_pct" in res
