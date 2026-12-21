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
