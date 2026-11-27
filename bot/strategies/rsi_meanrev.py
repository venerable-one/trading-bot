"""RSI mean-reversion: buy after a sharp fall, sell after it bounces back.

RSI (Relative Strength Index) scores recent moves from 0 to 100:
    near 0   -> almost every recent candle closed lower (heavy selling)
    near 100 -> almost every recent candle closed higher (heavy buying)

The bet: sharp falls tend to partly reverse ("revert to the mean").
    RSI drops below `buy_below`  -> buy and hold
    RSI rises above `sell_above` -> sell
"""

import pandas as pd

from .base import Strategy, hold_between


def rsi(close: pd.Series, period: int) -> pd.Series:
    """Wilder's RSI, the standard version.

    1. Split each candle's change into a gain (if up) or a loss (if down).
    2. Smooth both with an exponential average (recent candles count more).
       ewm(adjust=False) is computed step by step from the past, so it's causal.
    3. RSI = 100 - 100 / (1 + average gain / average loss).
    """
    change = close.diff()
    gain = change.clip(lower=0)
    loss = -change.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    return 100 - 100 / (1 + avg_gain / avg_loss)


class RsiMeanRev(Strategy):
    name = "rsi_meanrev"

    def __init__(self, period: int = 14, buy_below: float = 30, sell_above: float = 55):
        if not 0 < buy_below < sell_above < 100:
            raise ValueError(f"need 0 < buy_below < sell_above < 100, got {buy_below}, {sell_above}")
        self.period = period
        self.buy_below = buy_below
        self.sell_above = sell_above

    def generate_signals(self, candles: pd.DataFrame) -> pd.Series:
        score = rsi(candles["close"], self.period)
        return hold_between(enter=score < self.buy_below, exit=score > self.sell_above)

    def explain(self, candles: pd.DataFrame) -> str:
        score = rsi(candles["close"], self.period).iloc[-1]
        return f"RSI{self.period} {score:.1f} (buy below {self.buy_below}, sell above {self.sell_above})"
