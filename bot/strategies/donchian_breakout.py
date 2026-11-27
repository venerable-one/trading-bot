"""Donchian breakout: buy when price breaks out to a new high.

A Donchian channel is the highest high and lowest low over the last N candles.
    close above the highest high of the previous `entry_period` candles -> buy
    close below the lowest low of the previous `exit_period` candles    -> sell

"Previous" matters: we compare candle t's close with candles BEFORE t.
If we included candle t's own high, its close could never be above it
(a candle's close is never higher than its own high), so we'd never buy.
"""

import pandas as pd

from .base import Strategy, hold_between


class DonchianBreakout(Strategy):
    name = "donchian_breakout"

    def __init__(self, entry_period: int = 20, exit_period: int = 10):
        if entry_period < 1 or exit_period < 1:
            raise ValueError("periods must be at least 1")
        self.entry_period = entry_period
        self.exit_period = exit_period

    def generate_signals(self, candles: pd.DataFrame) -> pd.Series:
        # .shift(1) moves each value one candle later, so the channel at t covers t-N .. t-1.
        upper = candles["high"].rolling(self.entry_period).max().shift(1)
        lower = candles["low"].rolling(self.exit_period).min().shift(1)
        close = candles["close"]
        return hold_between(enter=close > upper, exit=close < lower)

    def explain(self, candles: pd.DataFrame) -> str:
        upper = candles["high"].iloc[-self.entry_period - 1:-1].max()
        lower = candles["low"].iloc[-self.exit_period - 1:-1].min()
        return (f"close {candles['close'].iloc[-1]:,.2f}, previous {self.entry_period}-candle high {upper:,.2f}, "
                f"previous {self.exit_period}-candle low {lower:,.2f}")
