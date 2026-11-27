"""Milestone 2 tests: no lookahead, correct output shape, and each strategy's logic."""

import numpy as np
import pandas as pd
import pytest

from bot.strategies import STRATEGIES, Strategy, build_strategy
from bot.strategies.base import hold_between
from bot.strategies.rsi_meanrev import rsi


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


def candles_from_closes(closes: list[float]) -> pd.DataFrame:
    """Tiny hand-made candles where open = previous close and high/low are +/- 0.5."""
    close = pd.Series(closes, dtype=float)
    open_ = close.shift(1).fillna(close.iloc[0])
    index = pd.date_range("2024-01-01", periods=len(close), freq="h", tz="UTC", name="time")
    return pd.DataFrame({
        "open": open_.values,
        "high": np.maximum(open_, close).values + 0.5,
        "low": np.minimum(open_, close).values - 0.5,
        "close": close.values,
        "volume": 1.0,
    }, index=index)


def first_lookahead_leak(strategy: Strategy, candles: pd.DataFrame) -> int | None:
    """Delete the future at many cut points and check the past signals stay identical.

    Returns the first cut point where they changed, or None if they never did.
    """
    full = strategy.generate_signals(candles)
    for cut in range(10, len(candles), 23):
        truncated = strategy.generate_signals(candles.iloc[:cut])
        if not truncated.equals(full.iloc[:cut]):
            return cut
    return None


CANDLES = random_walk_candles()
DEFAULT_CONFIG = {"strategies": {}}  # each strategy's own defaults


# --- No lookahead (hard rule 4) ----------------------------------------------

@pytest.mark.parametrize("name", STRATEGIES)
def test_signals_do_not_change_when_future_is_deleted(name):
    strategy = build_strategy(name, DEFAULT_CONFIG)
    assert first_lookahead_leak(strategy, CANDLES) is None


class Cheater(Strategy):
    """Buys if the NEXT candle closes higher. Impossible in real life."""
    name = "cheater"

    def generate_signals(self, candles):
        return (candles["close"].shift(-1) > candles["close"]).astype(int)


def test_lookahead_check_catches_a_cheater():
    # If this fails, the test above is useless: it would pass for anything.
    assert first_lookahead_leak(Cheater(), CANDLES) is not None


# --- Output shape -------------------------------------------------------------

@pytest.mark.parametrize("name", STRATEGIES)
def test_signals_are_zero_or_one_on_every_candle(name):
    signals = build_strategy(name, DEFAULT_CONFIG).generate_signals(CANDLES)
    assert signals.index.equals(CANDLES.index)
    assert not signals.isna().any()
    assert set(signals.unique()) <= {0, 1}


@pytest.mark.parametrize("name", ["sma_cross", "rsi_meanrev", "donchian_breakout"])
def test_strategy_actually_trades(name):
    # Guards against a strategy that's stuck at 0, which would pass the lookahead test trivially.
    signals = build_strategy(name, DEFAULT_CONFIG).generate_signals(CANDLES)
    assert (signals.diff() == 1).sum() >= 3


# --- Each strategy's logic on hand-made prices -------------------------------

def test_buy_hold_is_always_in():
    assert (build_strategy("buy_hold").generate_signals(CANDLES) == 1).all()


def test_sma_cross_holds_only_after_uptrend_starts():
    # 10 flat candles, then a steady rise.
    candles = candles_from_closes([100] * 10 + [100 + i for i in range(1, 11)])
    signals = build_strategy("sma_cross", fast=2, slow=5).generate_signals(candles)
    assert signals.iloc[:10].sum() == 0   # flat: averages equal, so not "above"
    assert signals.iloc[10] == 1          # first rising candle lifts the fast average
    assert signals.iloc[-1] == 1


def test_rsi_buys_after_a_drop_and_sells_after_recovery():
    closes = [100 + i for i in range(20)]           # rising: RSI high
    closes += [closes[-1] - 2 * i for i in range(1, 11)]  # sharp fall: RSI low
    closes += [closes[-1] + 2 * i for i in range(1, 21)]  # recovery: RSI high again
    signals = build_strategy("rsi_meanrev", period=5, buy_below=30, sell_above=55).generate_signals(
        candles_from_closes(closes))
    assert signals.iloc[:20].sum() == 0   # never buys while rising
    assert signals.iloc[20:30].max() == 1  # buys during the fall
    assert signals.iloc[-1] == 0          # sold again after the recovery


def test_rsi_is_100_when_price_only_rises():
    close = pd.Series([float(i) for i in range(1, 30)])
    assert rsi(close, 14).iloc[-1] == pytest.approx(100)


def test_donchian_buys_on_breakout_above_previous_highs():
    closes = [100] * 10 + [103, 103, 103] + [95]
    signals = build_strategy("donchian_breakout", entry_period=5, exit_period=3).generate_signals(
        candles_from_closes(closes))
    # Previous 5 highs are 100.5; candle 10 closes at 103 -> breakout, even though its own high is 103.5.
    assert signals.iloc[:10].sum() == 0
    assert signals.iloc[10] == 1
    assert signals.iloc[12] == 1   # still holding
    assert signals.iloc[13] == 0   # 95 is below the lowest low of the previous 3 candles


# --- Helpers and config ------------------------------------------------------

def test_hold_between_keeps_position_until_exit():
    enter = pd.Series([False, True, False, False, False, False])
    exit_ = pd.Series([False, False, False, False, True, False])
    assert hold_between(enter, exit_).tolist() == [0, 1, 1, 1, 0, 0]


def test_build_strategy_reads_config_and_overrides():
    config = {"strategies": {"sma_cross": {"fast": 10, "slow": 30}}}
    assert build_strategy("sma_cross", config).params() == {"fast": 10, "slow": 30}
    assert build_strategy("sma_cross", config, fast=5).params() == {"fast": 5, "slow": 30}


def test_bad_sma_settings_are_rejected():
    with pytest.raises(ValueError):
        build_strategy("sma_cross", fast=50, slow=20)
