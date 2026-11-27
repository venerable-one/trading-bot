"""Quick look at what each strategy does on the cached data.

    python -m bot.strategies

These are NOT returns (that's the backtester, Milestone 3). They show how often
each strategy wants to be in the market and how often it changes its mind.
"""

from bot.data import load_candles, load_config
from bot.strategies import STRATEGIES, build_strategy


def main() -> None:
    config = load_config()
    for symbol in config["symbols"]:
        candles = load_candles(symbol, config["timeframe"], config["exchange"])
        print(f"\n{symbol}: {len(candles):,} candles, "
              f"{candles.index[0]:%Y-%m-%d} -> {candles.index[-1]:%Y-%m-%d}")
        print(f"  {'strategy':<55} {'in market':>10} {'entries':>8} {'avg hold':>10}")
        for name in STRATEGIES:
            strategy = build_strategy(name, config)
            signals = strategy.generate_signals(candles)
            entries = int((signals.diff() == 1).sum() + signals.iloc[0])
            in_market = signals.mean()
            avg_hold = signals.sum() / entries if entries else 0
            print(f"  {repr(strategy):<55} {in_market:>10.1%} {entries:>8,} {avg_hold:>8.1f} h")


if __name__ == "__main__":
    main()
