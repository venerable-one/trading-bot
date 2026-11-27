"""Fake candles shared by several test files."""

import numpy as np
import pandas as pd


def random_walk_candles(n: int = 800, seed: int = 42) -> pd.DataFrame:
    """Fake but realistic-looking hourly candles: a random walk with ~1% moves."""
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    open_ = np.concatenate([[100.0], close[:-1]])
    wiggle = np.abs(rng.normal(0, 0.004, n)) * close
    index = pd.date_range("2024-01-01", periods=n, freq="h", tz="UTC", name="time")
    return pd.DataFrame({
        "open": open_,
        "high": np.maximum(open_, close) + wiggle,
        "low": np.minimum(open_, close) - wiggle,
        "close": close,
        "volume": 1.0,
    }, index=index)
