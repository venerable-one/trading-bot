"""Milestone 3 tests: fill timing, fees and slippage worked out by hand, plus metrics.

All the expected numbers below were calculated on paper first.
"""

import math

import pandas as pd
import pytest

from bot.backtest import BacktestResult, Trade, run_backtest
from bot.crosscheck import compare
from bot.metrics import compute_metrics, max_drawdown, periods_per_year, sharpe_ratio
from tests.helpers import random_walk_candles


def tiny_candles(opens: list[float], closes: list[float]) -> pd.DataFrame:
    index = pd.date_range("2024-01-01", periods=len(opens), freq="h", tz="UTC", name="time")
    return pd.DataFrame({
        "open": opens,
        "high": [max(o, c) for o, c in zip(opens, closes)],
        "low": [min(o, c) for o, c in zip(opens, closes)],
        "close": closes,
        "volume": 1.0,
    }, index=index)


def signals_for(candles: pd.DataFrame, values: list[int]) -> pd.Series:
    return pd.Series(values, index=candles.index)


# --- Fill timing --------------------------------------------------------------

def test_signal_fills_at_next_candles_open():
    candles = tiny_candles(opens=[100, 110, 120, 130], closes=[105, 115, 125, 135])
    result = run_backtest(candles, signals_for(candles, [1, 1, 0, 0]),
                          starting_cash=1000, fee_rate=0, slippage_rate=0)

    # Signal at candle 0 -> buy at candle 1's OPEN (110), not candle 0's (100).
    units = 1000 / 110
    assert result.trades[0].entry_time == candles.index[1]
    assert result.trades[0].entry_price == pytest.approx(110)
    # Signal 0 at candle 2 -> sell at candle 3's open (130).
    assert result.trades[0].exit_time == candles.index[3]
    assert result.equity.tolist() == pytest.approx([
        1000,          # candle 0: still in cash
        units * 115,   # candle 1: holding, valued at close
        units * 125,   # candle 2: holding
        units * 130,   # candle 3: sold at the open
    ])


def test_signal_on_last_candle_never_fills():
    candles = tiny_candles(opens=[100, 100, 100, 100], closes=[100, 100, 100, 100])
    result = run_backtest(candles, signals_for(candles, [0, 0, 0, 1]), starting_cash=1000)
    assert result.trades == []
    assert result.equity.iloc[-1] == 1000


# --- Costs, worked out by hand -------------------------------------------------

def test_fees_on_both_sides():
    # Fee 1%, no slippage. Cash 1010 buys exactly 10 coins at 100: 10 x 100 x 1.01 = 1010.
    candles = tiny_candles(opens=[100, 100, 120, 120], closes=[100, 100, 120, 120])
    result = run_backtest(candles, signals_for(candles, [1, 0, 0, 0]),
                          starting_cash=1010, fee_rate=0.01, slippage_rate=0)
    trade = result.trades[0]
    assert trade.units == pytest.approx(10)
    # Sell 10 at 120 = 1200, minus 1% fee (12) = 1188.
    assert result.equity.iloc[-1] == pytest.approx(1188)
    assert result.fees_paid == pytest.approx(10 + 12)
    assert trade.pnl == pytest.approx(178)
    assert trade.return_pct == pytest.approx(1188 / 1010 - 1)


def test_slippage_on_both_sides():
    # Slippage 1%, no fee. Buy fills at 101 (worse than 100), sell at 118.8 (worse than 120).
    candles = tiny_candles(opens=[100, 100, 120, 120], closes=[100, 100, 120, 120])
    result = run_backtest(candles, signals_for(candles, [1, 0, 0, 0]),
                          starting_cash=1010, fee_rate=0, slippage_rate=0.01)
    trade = result.trades[0]
    assert trade.entry_price == pytest.approx(101)
    assert trade.units == pytest.approx(10)          # 1010 / 101
    assert trade.exit_price == pytest.approx(118.8)
    assert result.equity.iloc[-1] == pytest.approx(1188)   # 10 x 118.8
    assert result.slippage_paid == pytest.approx(10 * 1 + 10 * 1.2)


def test_open_position_is_sold_at_end_with_costs():
    candles = tiny_candles(opens=[100, 100, 110, 115], closes=[100, 105, 112, 120])
    result = run_backtest(candles, signals_for(candles, [1, 1, 1, 1]),
                          starting_cash=1010, fee_rate=0.01, slippage_rate=0)
    # Bought 10 at 100. Never told to sell, so sold at the last close: 10 x 120 - 1% = 1188.
    assert len(result.trades) == 1
    assert result.trades[0].exit_time == candles.index[-1]
    assert result.equity.iloc[-1] == pytest.approx(1188)


def test_holding_signal_does_not_buy_again():
    candles = tiny_candles(opens=[100] * 6, closes=[100] * 6)
    result = run_backtest(candles, signals_for(candles, [1] * 6),
                          starting_cash=1010, fee_rate=0.01, slippage_rate=0)
    assert len(result.trades) == 1
    assert result.fees_paid == pytest.approx(10 + 10)  # one buy fee, one sell fee


def test_costs_only_ever_reduce_returns():
    candles = random_walk_candles()
    signals = pd.Series([1, 0] * 400, index=candles.index)  # trades a lot
    free = run_backtest(candles, signals, fee_rate=0, slippage_rate=0)
    costly = run_backtest(candles, signals, fee_rate=0.001, slippage_rate=0.0005)
    assert costly.equity.iloc[-1] < free.equity.iloc[-1]


# --- Metrics -------------------------------------------------------------------

def make_result(equity: list[float], trades: list[Trade] | None = None, start: float = 100) -> BacktestResult:
    index = pd.date_range("2024-01-01", periods=len(equity), freq="h", tz="UTC")
    return BacktestResult(
        equity=pd.Series(equity, index=index, dtype=float),
        units_held=pd.Series([1.0] * len(equity), index=index),
        trades=trades or [],
        starting_cash=start,
    )


def test_periods_per_year():
    assert periods_per_year("1h") == 8760
    assert periods_per_year("1d") == 365


def test_max_drawdown():
    # Peak 120, then falls to 90: 90 / 120 - 1 = -25%. The later rise to 130 doesn't undo it.
    assert max_drawdown(pd.Series([100, 120, 90, 130])) == pytest.approx(-0.25)


def test_cagr_of_doubling_in_one_year_is_100_percent():
    equity = [100 * 2 ** ((i + 1) / 8760) for i in range(8760)]
    metrics = compute_metrics(make_result(equity), per_year=8760)
    assert metrics["total_return"] == pytest.approx(1.0)
    assert metrics["cagr"] == pytest.approx(1.0)


def test_sharpe_is_zero_when_nothing_moves():
    assert sharpe_ratio(pd.Series([100.0] * 10), 100, 8760) == 0


def test_win_rate_and_average_trade():
    t = pd.Timestamp("2024-01-01", tz="UTC")
    winner = Trade(t, 100, t, 110, 1, cash_in=100, cash_out=110, fees=0)  # +10%
    loser = Trade(t, 100, t, 95, 1, cash_in=100, cash_out=95, fees=0)     # -5%
    metrics = compute_metrics(make_result([100, 105], [winner, loser]), per_year=8760)
    assert metrics["trades"] == 2
    assert metrics["win_rate"] == 0.5
    assert metrics["avg_trade"] == pytest.approx(0.025)


def test_no_trades_gives_blank_win_rate():
    metrics = compute_metrics(make_result([100, 100]), per_year=8760)
    assert math.isnan(metrics["win_rate"])


# --- Cross-check against backtesting.py ----------------------------------------

def test_matches_backtesting_py_on_sma_cross():
    config = {"starting_cash": 10_000, "fee_rate": 0.001, "slippage_rate": 0.0005,
              "strategies": {"sma_cross": {"fast": 10, "slow": 30}}}
    result = compare(random_walk_candles(2000), "sma_cross", config)
    assert result["ours_trades"] == result["theirs_trades"]
    assert result["same_entry_times"]
    assert result["ours_final"] == pytest.approx(result["theirs_final"], rel=0.001)  # within 0.1%
