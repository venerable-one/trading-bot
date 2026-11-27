"""Cross-check our backtester against the backtesting.py library.

If two independently written engines get roughly the same answer from the
same signals, a big bug in ours is unlikely.

    python -m bot.crosscheck

Differences in how backtesting.py models costs (so results match "roughly", not exactly):
  * Its `spread` is charged ONCE, on entry. Ours charges slippage on entry AND exit.
    We pass spread = 2s / (1 - s), which makes one round trip cost the same overall.
  * It charges commission on the raw open price; we charge fees on the slipped fill price.
  * It trades whole units, so we use FractionalBacktest (units of 1 satoshi = 0.00000001 coin)
    and it leaves a few satoshis of cash unspent on each buy.
"""

from __future__ import annotations

import warnings

import pandas as pd
from backtesting import Strategy as LibraryStrategy
from backtesting.lib import FractionalBacktest

from bot.backtest import run_backtest
from bot.data import load_candles, load_config
from bot.strategies import build_strategy


def run_with_library(candles: pd.DataFrame, signals: pd.Series, starting_cash: float,
                     fee_rate: float, slippage_rate: float) -> dict:
    data = candles.rename(columns=str.capitalize)  # backtesting.py wants Open, High, ...
    data.index = data.index.tz_localize(None)
    targets = signals.to_numpy()

    class FollowSignals(LibraryStrategy):
        def init(self):
            pass

        def next(self):
            # Called at the close of candle i; orders fill at the open of i+1, like ours.
            i = len(self.data) - 1
            if targets[i] == 1 and not self.position:
                self.buy()
            elif targets[i] == 0 and self.position:
                self.position.close()

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        backtest = FractionalBacktest(
            data, FollowSignals,
            cash=starting_cash,
            commission=fee_rate,
            spread=2 * slippage_rate / (1 - slippage_rate),
            finalize_trades=True,  # sell anything still held at the end, like ours
        )
        stats = backtest.run()

    trades = stats["_trades"]
    return {
        "final_equity": float(stats["Equity Final [$]"]),
        "trades": int(stats["# Trades"]),
        "entry_times": list(trades["EntryTime"]),
    }


def compare(candles: pd.DataFrame, strategy_name: str, config: dict) -> dict:
    strategy = build_strategy(strategy_name, config)
    signals = strategy.generate_signals(candles)
    costs = dict(starting_cash=config["starting_cash"], fee_rate=config["fee_rate"],
                 slippage_rate=config["slippage_rate"])

    ours = run_backtest(candles, signals, **costs)
    theirs = run_with_library(candles, signals, **costs)

    our_entries = [trade.entry_time.tz_localize(None) for trade in ours.trades]
    return {
        "ours_final": float(ours.equity.iloc[-1]),
        "theirs_final": theirs["final_equity"],
        "ours_trades": len(ours.trades),
        "theirs_trades": theirs["trades"],
        "same_entry_times": our_entries == theirs["entry_times"],
    }


def main() -> None:
    config = load_config()
    print("SMA crossover: our backtester vs backtesting.py (same signals, same costs)\n")
    print(f"  {'symbol':<10}{'ours':>12}{'library':>12}{'gap':>9}{'trades':>14}  same entry times?")
    for symbol in config["symbols"]:
        candles = load_candles(symbol, config["timeframe"], config["exchange"])
        result = compare(candles, "sma_cross", config)
        gap = result["ours_final"] / result["theirs_final"] - 1
        print(f"  {symbol:<10}{result['ours_final']:>12,.2f}{result['theirs_final']:>12,.2f}{gap:>+9.3%}"
              f"{result['ours_trades']:>7} / {result['theirs_trades']:<5} {result['same_entry_times']}")


if __name__ == "__main__":
    main()
