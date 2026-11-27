"""Milestone 4 tests: resampling, splitting, and proof that tuning never sees the holdout."""

import numpy as np
import pandas as pd
import pytest

from bot.backtest import run_backtest
from bot.data import resample_candles
from bot.walkforward import (
    Setting,
    evaluate,
    fold_windows,
    overfit_flags,
    settings_for,
    split_point,
    study,
    summarize,
)
from tests.helpers import random_walk_candles

CONFIG = {"starting_cash": 10_000, "fee_rate": 0.001, "slippage_rate": 0.0005}
SMALL_GRID = {"sma_cross": {"fast": [5, 10], "slow": [20, 40]}}


# --- Resampling -----------------------------------------------------------------

def test_resample_hourly_to_4h():
    hourly = random_walk_candles(10)  # 00:00 .. 09:00
    four_hour = resample_candles(hourly, "4h")
    # 00-03 and 04-07 are complete; 08-09 is only half a candle, so it's dropped.
    assert len(four_hour) == 2
    first = four_hour.iloc[0]
    assert first["open"] == hourly["open"].iloc[0]
    assert first["high"] == hourly["high"].iloc[0:4].max()
    assert first["low"] == hourly["low"].iloc[0:4].min()
    assert first["close"] == hourly["close"].iloc[3]
    assert first["volume"] == hourly["volume"].iloc[0:4].sum()


def test_resample_same_timeframe_is_unchanged():
    hourly = random_walk_candles(10)
    assert resample_candles(hourly, "1h") is hourly


# --- Splitting time -------------------------------------------------------------

def test_split_point_is_midnight_about_70_percent_in():
    candles = random_walk_candles(24 * 100)
    cut = split_point(candles)
    assert cut == cut.floor("D")
    share_before = (candles.index < cut).mean()
    assert 0.68 < share_before <= 0.70


def test_fold_windows_dont_overlap_and_stay_inside():
    start, end = pd.Timestamp("2024-01-01", tz="UTC"), pd.Timestamp("2025-12-01", tz="UTC")
    windows = fold_windows(start, end, train_days=365, test_days=91)
    assert len(windows) >= 2
    for train_start, test_start, test_end in windows:
        assert train_start < test_start < test_end <= end
        assert test_start - train_start == pd.Timedelta(days=365)
    for (_, _, previous_end), (_, next_start, _) in zip(windows, windows[1:]):
        assert next_start == previous_end  # test windows follow each other exactly


def test_settings_skip_invalid_combinations():
    grid = {"sma_cross": {"fast": [10, 50], "slow": [50, 100]}}
    described = [s.describe() for s in settings_for("sma_cross", grid, ["1h"])]
    assert described == ["1h 10/50", "1h 10/100", "1h 50/100"]  # 50/50 skipped


# --- No peeking ---------------------------------------------------------------------

def scramble_after(candles: pd.DataFrame, moment: pd.Timestamp) -> pd.DataFrame:
    """Replace every price from `moment` on with nonsense (but valid-looking) numbers."""
    poisoned = candles.copy()
    later = poisoned.index >= moment
    rng = np.random.default_rng(7)
    noise = rng.uniform(0.2, 5.0, later.sum())
    for column in ["open", "high", "low", "close"]:
        poisoned.loc[later, column] = poisoned.loc[later, column] * noise
    return poisoned


def test_evaluate_ignores_candles_after_window():
    candles = random_walk_candles(24 * 60)
    start, end = candles.index[24 * 20], candles.index[24 * 40]
    setting = Setting("4h", (("fast", 5), ("slow", 20)))
    clean = evaluate("sma_cross", setting, candles, start, end, CONFIG)
    poisoned = evaluate("sma_cross", setting, scramble_after(candles, end), start, end, CONFIG)
    assert clean.equity.equals(poisoned.equity)


def test_tuning_and_walk_forward_never_see_the_holdout():
    candles = random_walk_candles(24 * 700)
    holdout_start = split_point(candles)
    kwargs = dict(grids=SMALL_GRID, timeframes=["1h", "1d"], train_days=180, test_days=60)

    clean = study(candles, CONFIG, **kwargs)["strategies"]["sma_cross"]
    poisoned = study(scramble_after(candles, holdout_start), CONFIG, **kwargs)["strategies"]["sma_cross"]

    # Everything decided before the holdout is identical...
    assert clean["chosen"] == poisoned["chosen"]
    assert clean["in_sample"] == poisoned["in_sample"]
    assert clean["walk_forward"] == poisoned["walk_forward"]
    assert clean["fold_settings"] == poisoned["fold_settings"]
    # ...and only the holdout result changes (proving the scramble did something).
    assert clean["holdout"] != poisoned["holdout"]


# --- Summaries and flags -----------------------------------------------------------

def test_summarize_chains_windows():
    candles = random_walk_candles(48)
    flat = pd.Series(0, index=candles.index)
    one = run_backtest(candles.iloc[:24], flat.iloc[:24], starting_cash=100)
    one.equity.iloc[-1] = 110   # pretend window 1 made +10%
    two = run_backtest(candles.iloc[24:], flat.iloc[24:], starting_cash=100)
    two.equity.iloc[-1] = 110   # and window 2 made +10%
    assert summarize([one, two])["return"] == pytest.approx(0.21)


def test_overfit_flags():
    assert overfit_flags({"sharpe": 2.0}, {"sharpe": 0.5, "trades": 40}) == ["big drop"]
    assert overfit_flags({"sharpe": 1.0}, {"sharpe": 0.8, "trades": 3}) == ["few trades"]
    assert overfit_flags({"sharpe": 1.0}, {"sharpe": 0.8, "trades": 40}) == []
