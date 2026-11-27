"""Buy-and-hold: the baseline. Buy at the start, never sell.

Every other strategy has to beat this after costs, or it isn't worth running.
"""

import pandas as pd

from .base import Strategy


class BuyHold(Strategy):
    name = "buy_hold"

    def generate_signals(self, candles: pd.DataFrame) -> pd.Series:
        return pd.Series(1, index=candles.index, dtype=int)
