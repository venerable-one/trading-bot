"""Honest testing: tune on the past, judge on data the tuning never saw.

For each symbol and strategy:

  1. SPLIT    First 70% of candles = tuning period. Last 30% = holdout.
              The tuning code is only ever handed tuning-period candles.
  2. TUNE     Try every setting in a small grid on the tuning period.
              Keep the one with the best Sharpe ratio after costs.
  3. WALK-FORWARD (inside the tuning period)
              Tune on 12 months, test on the next 3, slide forward 3 months, repeat.
              Each test window is unseen when its settings are picked. Gluing the
              test windows together gives a longer stretch of honest results.
  4. HOLDOUT  Run the settings from step 2 ONCE on the last 30%.

Everything below (grids, candle sizes, split, scoring rule, flags) was fixed and
committed before any results on real data were looked at.

    python -m bot.walkforward
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from itertools import product
from pathlib import Path

import pandas as pd

from bot.backtest import BacktestResult, run_backtest
from bot.data import load_candles, load_config, resample_candles
from bot.metrics import max_drawdown, sharpe_ratio
from bot.strategies import build_strategy

# ---------------------------------------------------------------------------
# The rules of the game (decided before seeing results)
# ---------------------------------------------------------------------------

GRIDS = {
    "sma_cross": {"fast": [10, 20, 50], "slow": [50, 100, 200]},
    "rsi_meanrev": {"period": [7, 14], "buy_below": [20, 30], "sell_above": [50, 70]},
    "donchian_breakout": {"entry_period": [20, 55, 100], "exit_period": [10, 20]},
}
TIMEFRAMES = ["1h", "4h", "1d"]   # bigger candles -> fewer trades -> lower costs
HOLDOUT_FRACTION = 0.30
TRAIN_DAYS = 365
TEST_DAYS = 91
FEW_TRADES = 10                    # fewer holdout trades than this = too little evidence
REPORT_PATH = Path(__file__).resolve().parent.parent / "reports" / "m4_results.json"


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Setting:
    """One thing to try: a candle size plus strategy parameters."""
    timeframe: str
    params: tuple = ()  # (("fast", 20), ("slow", 50)), a tuple so it can't be changed by accident

    @property
    def kwargs(self) -> dict:
        return dict(self.params)

    def describe(self) -> str:
        values = "/".join(str(value) for _, value in self.params)
        return f"{self.timeframe} {values}".strip()


BUY_HOLD = Setting("1h")


def settings_for(name: str, grids: dict = GRIDS, timeframes: list[str] = TIMEFRAMES) -> list[Setting]:
    """Every valid combination in the grid, e.g. SMA fast=50/slow=50 is skipped as invalid."""
    if name == "buy_hold":
        return [BUY_HOLD]
    grid = grids[name]
    settings = []
    for timeframe in timeframes:
        for values in product(*grid.values()):
            params = dict(zip(grid.keys(), values))
            try:
                build_strategy(name, None, **params)
            except ValueError:
                continue
            settings.append(Setting(timeframe, tuple(params.items())))
    return settings


# ---------------------------------------------------------------------------
# Running one setting on one window of time
# ---------------------------------------------------------------------------

def evaluate(name: str, setting: Setting, history: pd.DataFrame,
             start: pd.Timestamp, end: pd.Timestamp, config: dict) -> BacktestResult:
    """Backtest one setting on the window [start, end).

    The strategy may look at candles before `start` (that's the past, so it's allowed,
    and long averages need it to warm up). Candles at or after `end` are cut off here,
    before the strategy sees anything.
    """
    history = history[history.index < end]
    candles = resample_candles(history, setting.timeframe)
    signals = build_strategy(name, None, **setting.kwargs).generate_signals(candles)
    in_window = (candles.index >= start) & (candles.index < end)
    return run_backtest(
        candles[in_window], signals[in_window],
        starting_cash=config["starting_cash"],
        fee_rate=config["fee_rate"],
        slippage_rate=config["slippage_rate"],
    )


def summarize(results: list[BacktestResult]) -> dict:
    """Glue one or more back-to-back windows together and measure the whole stretch.

    Each window starts with fresh cash, so we chain their growth: if window 1 makes +10%
    and window 2 makes +10%, together they make +21%. Sharpe is measured on daily equity,
    so settings with different candle sizes are compared fairly.
    """
    level = 1.0
    pieces = []
    trades = 0
    for result in results:
        growth = result.equity / result.starting_cash
        pieces.append(growth * level)
        level *= float(growth.iloc[-1])
        trades += len(result.trades)
    equity = pd.concat(pieces)
    daily = equity.resample("1D").last().dropna()
    return {
        "return": level - 1,
        "sharpe": sharpe_ratio(daily, 1.0, 365),
        "max_dd": max_drawdown(equity),
        "trades": trades,
    }


def tune(name: str, history: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp, config: dict,
         grids: dict = GRIDS, timeframes: list[str] = TIMEFRAMES) -> tuple[Setting, BacktestResult]:
    """Try every setting on [start, end) and return the one with the best Sharpe."""
    best = None
    for setting in settings_for(name, grids, timeframes):
        result = evaluate(name, setting, history, start, end, config)
        score = summarize([result])["sharpe"]
        if best is None or score > best[0]:
            best = (score, setting, result)
    return best[1], best[2]


# ---------------------------------------------------------------------------
# Splitting time
# ---------------------------------------------------------------------------

def split_point(candles: pd.DataFrame, holdout_fraction: float = HOLDOUT_FRACTION) -> pd.Timestamp:
    """Midnight (UTC) where the holdout starts, about `holdout_fraction` from the end."""
    cut = candles.index[int(len(candles) * (1 - holdout_fraction))]
    return cut.floor("D")


def fold_windows(start: pd.Timestamp, end: pd.Timestamp, train_days: int = TRAIN_DAYS,
                 test_days: int = TEST_DAYS) -> list[tuple[pd.Timestamp, pd.Timestamp, pd.Timestamp]]:
    """Walk-forward windows as (train_start, train_end = test_start, test_end).

    Test windows follow each other with no overlap, and all of them end by `end`.
    """
    train, test = pd.Timedelta(days=train_days), pd.Timedelta(days=test_days)
    windows = []
    train_start = start
    while train_start + train + test <= end:
        windows.append((train_start, train_start + train, train_start + train + test))
        train_start += test
    return windows


# ---------------------------------------------------------------------------
# The full study for one symbol
# ---------------------------------------------------------------------------

def overfit_flags(in_sample: dict, holdout: dict) -> list[str]:
    flags = []
    if holdout["trades"] < FEW_TRADES:
        flags.append("few trades")
    if in_sample["sharpe"] > 0 and holdout["sharpe"] < in_sample["sharpe"] / 2:
        flags.append("big drop")
    return flags


def study(candles: pd.DataFrame, config: dict, grids: dict = GRIDS, timeframes: list[str] = TIMEFRAMES,
          train_days: int = TRAIN_DAYS, test_days: int = TEST_DAYS) -> dict:
    holdout_start = split_point(candles)
    holdout_end = (candles.index[-1] + pd.Timedelta(hours=1)).floor("D")  # last full day
    tuning_candles = candles[candles.index < holdout_start]               # all tuning ever sees
    tuning_start = tuning_candles.index[0].ceil("D")
    windows = fold_windows(tuning_start, holdout_start, train_days, test_days)

    def run(name: str) -> dict:
        chosen, in_sample = tune(name, tuning_candles, tuning_start, holdout_start, config, grids, timeframes)

        fold_settings, fold_results = [], []
        for train_start, train_end, test_end in windows:
            setting, _ = tune(name, tuning_candles, train_start, train_end, config, grids, timeframes)
            fold_settings.append(setting.describe())
            fold_results.append(evaluate(name, setting, tuning_candles, train_end, test_end, config))

        # The one and only run on the holdout.
        holdout = evaluate(name, chosen, candles, holdout_start, holdout_end, config)
        return {
            "chosen": chosen.describe(),
            "in_sample": summarize([in_sample]),
            "walk_forward": summarize(fold_results),
            "fold_settings": fold_settings,
            "holdout": summarize([holdout]),
        }

    rows = {"buy_hold": run("buy_hold")}
    for name in grids:
        row = run(name)
        row["flags"] = overfit_flags(row["in_sample"], row["holdout"])
        row["beats_buy_hold"] = (
            row["walk_forward"]["return"] > rows["buy_hold"]["walk_forward"]["return"]
            and row["holdout"]["return"] > rows["buy_hold"]["holdout"]["return"]
        )
        rows[name] = row

    return {
        "periods": {
            "tuning": [str(tuning_start.date()), str(holdout_start.date())],
            "walk_forward_tests": [[str(w[1].date()), str(w[2].date())] for w in windows],
            "holdout": [str(holdout_start.date()), str(holdout_end.date())],
        },
        "strategies": rows,
    }


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def print_study(symbol: str, result: dict) -> None:
    periods = result["periods"]
    tests = periods["walk_forward_tests"]
    print(f"\n{symbol}")
    print(f"  tuning  {periods['tuning'][0]} -> {periods['tuning'][1]}   "
          f"walk-forward tests {tests[0][0]} -> {tests[-1][1]} ({len(tests)} x {TEST_DAYS} days)   "
          f"holdout {periods['holdout'][0]} -> {periods['holdout'][1]}")
    print(f"  {'':<19}{'chosen':<14}{'--- tuning ---':>16}{'-- walk-fwd --':>16}"
          f"{'------------ holdout ------------':>36}")
    print(f"  {'':<19}{'':<14}{'return':>9}{'sharpe':>7}{'return':>9}{'sharpe':>7}"
          f"{'return':>9}{'sharpe':>7}{'max dd':>9}{'trades':>8}   flags")
    for name, row in result["strategies"].items():
        s, w, h = row["in_sample"], row["walk_forward"], row["holdout"]
        flags = ", ".join(row.get("flags", [])) or "-"
        print(f"  {name:<19}{row['chosen']:<14}{s['return']:>+9.1%}{s['sharpe']:>7.2f}"
              f"{w['return']:>+9.1%}{w['sharpe']:>7.2f}"
              f"{h['return']:>+9.1%}{h['sharpe']:>7.2f}{h['max_dd']:>9.1%}{h['trades']:>8}   {flags}")
    print("  walk-forward picks per fold:")
    for name, row in result["strategies"].items():
        if name != "buy_hold":
            print(f"    {name:<19}{' | '.join(row['fold_settings'])}")
    winners = [name for name, row in result["strategies"].items() if row.get("beats_buy_hold")]
    print(f"  beats buy-and-hold on BOTH walk-forward and holdout: {', '.join(winners) or 'none'}")


def main() -> None:
    config = load_config()
    print("Scoring rule: best Sharpe after costs on the tuning data. Holdout run once, at the end.")
    everything = {}
    for symbol in config["symbols"]:
        candles = load_candles(symbol, config["timeframe"], config["exchange"])
        result = study(candles, config)
        print_study(symbol, result)
        everything[symbol] = result
    REPORT_PATH.parent.mkdir(exist_ok=True)
    REPORT_PATH.write_text(json.dumps(everything, indent=2))
    print(f"\nSaved {REPORT_PATH.relative_to(REPORT_PATH.parent.parent)}")


if __name__ == "__main__":
    main()
