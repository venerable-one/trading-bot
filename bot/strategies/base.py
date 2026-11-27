"""The interface every strategy follows.

A strategy reads candles and returns a *target position* for each candle:
    1 = "I want to be holding the coin"
    0 = "I want to be in cash"

The rule that keeps everything honest (hard rule 4):
    The value at candle t may only use candles up to and including t.
    Candle t has already closed when we decide, and the backtester
    fills the order at the OPEN of candle t+1, never at t.

Long-only for now: no shorting (-1) and no leverage (>1).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

import pandas as pd


class Strategy(ABC):
    name = "base"

    @abstractmethod
    def generate_signals(self, candles: pd.DataFrame) -> pd.Series:
        """Return a Series of 0/1 with the same index as `candles`."""

    def explain(self, candles: pd.DataFrame) -> str:
        """Plain-words reason for the signal on the LAST candle, for the paper trader's log."""
        return ""

    def params(self) -> dict:
        """The strategy's settings, e.g. {'fast': 20, 'slow': 50}."""
        return dict(vars(self))

    def __repr__(self) -> str:
        settings = ", ".join(f"{key}={value}" for key, value in self.params().items())
        return f"{self.name}({settings})"


def hold_between(enter: pd.Series, exit: pd.Series) -> pd.Series:
    """Turn 'enter here' / 'exit here' flags into a position that stays on in between.

    Example:
        enter: F T F F F F
        exit:  F F F F T F
        ->     0 1 1 1 0 0

    How: mark 1 where we enter, 0 where we exit, leave the rest blank, then fill
    each blank with the last value seen *before* it (forward-fill). Forward-fill
    only ever looks backwards, so this can't leak future information.
    If enter and exit happen on the same candle, exit wins (the cautious choice).
    """
    position = pd.Series(float("nan"), index=enter.index)
    position[enter] = 1
    position[exit] = 0
    return position.ffill().fillna(0).astype(int)
