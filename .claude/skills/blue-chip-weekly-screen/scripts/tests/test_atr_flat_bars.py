"""ATR ignores flat bars (no trading: open = high = low = close), common for thin 4h tokenised-stock bars."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import screen  # noqa: E402

T0 = 1_750_000_000


def active(i, price=100):
    return [T0 + i, price, price + 1, price - 1, price]        # range 2


def flat(i, price=100):
    return [T0 + i, price, price, price, price]                # no trading


def test_flat_bars_do_not_shrink_atr():
    rows = []
    for i in range(60):
        rows.append(active(2 * i))
        rows.append(flat(2 * i + 1))
    assert screen.atr(rows)[-1] == pytest.approx(2.0)
    # the old behaviour counted flat bars as zero range and roughly halved the ATR
    assert screen.atr(rows, skip_flat=False)[-1] < 1.2


def test_atr_carries_forward_over_flat_bars_and_needs_enough_trading_bars():
    rows = [active(i) for i in range(14)] + [flat(14 + i) for i in range(5)]
    out = screen.atr(rows)
    assert out[13] == pytest.approx(2.0) and out[-1] == pytest.approx(2.0)
    assert screen.atr([active(i) for i in range(10)] + [flat(10 + i) for i in range(20)])[-1] is None


def test_gap_after_flat_bars_still_counts():
    rows = [active(i) for i in range(14)] + [flat(14), [T0 + 15, 110, 111, 109, 110]]   # reopens 10 higher
    assert screen.atr(rows)[-1] > 2.0                         # the gap from the flat close (100) is in the range


def test_crypto_like_series_without_flat_bars_is_unchanged():
    rows = [[T0 + i, 100 + i % 3, 102 + i % 3, 98 + i % 3, 101 + i % 3] for i in range(40)]
    assert screen.atr(rows)[-1] == pytest.approx(screen.atr(rows, skip_flat=False)[-1])
