"""Shared synthetic data and fakes for the offline tests."""

import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import kraken_data as kd  # noqa: E402

DAY = 86400
H4 = 4 * 3600
T0 = 1_750_000_000 - (1_750_000_000 % DAY)


def bars(closes, start=T0, step=DAY, spread=0.01, volume=10):
    """Synthetic OHLCV rows [t, o, h, l, c, v] from a close path."""
    out, prev = [], closes[0]
    for i, c in enumerate(closes):
        o = prev
        out.append([start + i * step, o, max(o, c) * (1 + spread), min(o, c) * (1 - spread), c, volume])
        prev = c
    return out


def four_hour_dataset(n=300):
    main = {}
    for k, p in enumerate(kd.PAIRS):
        main[p] = bars([100 * (1 + 0.001 * i) * (1 + 0.01 * ((i + k) % 5 - 2)) for i in range(n)], step=H4)
    return {"timeframe": "4h", "main": main}


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False
