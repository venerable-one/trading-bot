"""Trading strategies. Each one turns candles into target positions (0 = flat, 1 = long)."""

from .base import Strategy
from .buy_hold import BuyHold
from .donchian_breakout import DonchianBreakout
from .rsi_meanrev import RsiMeanRev
from .sma_cross import SmaCross

STRATEGIES: dict[str, type[Strategy]] = {
    "buy_hold": BuyHold,
    "sma_cross": SmaCross,
    "rsi_meanrev": RsiMeanRev,
    "donchian_breakout": DonchianBreakout,
}


def build_strategy(name: str, config: dict | None = None, **overrides) -> Strategy:
    """Create a strategy with its settings from config.yaml.

    `overrides` replace individual settings, e.g. build_strategy("sma_cross", config, fast=10).
    That's how the parameter search in Milestone 4 will try different values.
    """
    settings = dict((config or {}).get("strategies", {}).get(name) or {})
    settings.update(overrides)
    return STRATEGIES[name](**settings)
