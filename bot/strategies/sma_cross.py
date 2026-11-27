"""SMA crossover: a trend-following strategy.

SMA = Simple Moving Average = the average close of the last N candles.
A short ("fast") average reacts quickly; a long ("slow") one reacts slowly.

    fast average above slow average -> price has been rising lately -> hold (1)
    otherwise                       -> stay in cash (0)

During the first `slow` candles there isn't enough history for the slow
average, so the strategy stays in cash.
"""

import pandas as pd

from .base import Strategy


class SmaCross(Strategy):
    name = "sma_cross"

    def __init__(self, fast: int = 20, slow: int = 50):
        if not 0 < fast < slow:
            raise ValueError(f"need 0 < fast < slow, got fast={fast}, slow={slow}")
        self.fast = fast
        self.slow = slow

    def generate_signals(self, candles: pd.DataFrame) -> pd.Series:
        close = candles["close"]
        # rolling(N).mean() at candle t averages candles t-N+1 .. t: only the past.
        fast_avg = close.rolling(self.fast).mean()
        slow_avg = close.rolling(self.slow).mean()
        # Comparing with a missing (NaN) average gives False, so warm-up candles are 0.
        return (fast_avg > slow_avg).astype(int)

    def explain(self, candles: pd.DataFrame) -> str:
        close = candles["close"]
        fast = close.rolling(self.fast).mean().iloc[-1]
        slow = close.rolling(self.slow).mean().iloc[-1]
        relation = "above" if fast > slow else "not above"
        return f"SMA{self.fast} {fast:,.2f} is {relation} SMA{self.slow} {slow:,.2f}"
