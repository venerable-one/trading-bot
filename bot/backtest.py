"""Event-by-event backtester: replay history one candle at a time.

How one candle is processed (candle i):
  1. At the OPEN of candle i, act on the signal from candle i-1 (the last closed candle).
       signal 1 and we hold nothing -> buy with all our cash
       signal 0 and we hold coins   -> sell everything
     Buys fill a little ABOVE the open and sells a little BELOW it (slippage),
     and every fill pays a fee. Both make results worse, which is the point.
  2. At the CLOSE of candle i, record equity = cash + coins x close price.

At the end of the data any open position is sold at the last close, with costs,
so every strategy (including buy-and-hold) pays to get out.

Run the comparison table with:
    python -m bot.backtest
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from bot.data import load_candles, load_config
from bot.strategies import STRATEGIES, build_strategy


@dataclass
class Trade:
    """One round trip: buy, then sell."""
    entry_time: pd.Timestamp
    entry_price: float      # what we actually paid per coin (open + slippage)
    exit_time: pd.Timestamp
    exit_price: float       # what we actually got per coin (open - slippage)
    units: float            # how many coins
    cash_in: float          # cash before the buy
    cash_out: float         # cash after the sell
    fees: float             # entry fee + exit fee

    @property
    def pnl(self) -> float:
        return self.cash_out - self.cash_in

    @property
    def return_pct(self) -> float:
        return self.cash_out / self.cash_in - 1


@dataclass
class BacktestResult:
    equity: pd.Series                 # account value at each candle's close
    units_held: pd.Series             # coins held at each candle's close
    trades: list[Trade] = field(default_factory=list)
    fees_paid: float = 0.0
    slippage_paid: float = 0.0        # how much worse our fills were than the open price
    starting_cash: float = 0.0


def simulate_buy(cash: float, market_price: float, fee_rate: float, slippage_rate: float) -> dict:
    """Spend all cash on coins. Shared by the backtester and the paper trader.

    We fill a little above the market price (slippage), and keep back exactly
    enough cash to pay the fee:  units x fill x (1 + fee_rate) = cash
    """
    fill = market_price * (1 + slippage_rate)
    units = cash / (fill * (1 + fee_rate))
    return {
        "units": units,
        "fill": fill,
        "fee": units * fill * fee_rate,
        "slippage": units * (fill - market_price),
    }


def simulate_sell(units: float, market_price: float, fee_rate: float, slippage_rate: float) -> dict:
    """Sell all coins. We fill a little below the market price and pay a fee on the proceeds."""
    fill = market_price * (1 - slippage_rate)
    proceeds = units * fill
    fee = proceeds * fee_rate
    return {
        "cash": proceeds - fee,
        "fill": fill,
        "fee": fee,
        "slippage": units * (market_price - fill),
    }


def run_backtest(
    candles: pd.DataFrame,
    signals: pd.Series,
    starting_cash: float = 10_000,
    fee_rate: float = 0.001,
    slippage_rate: float = 0.0005,
) -> BacktestResult:
    opens = candles["open"].to_numpy()
    closes = candles["close"].to_numpy()
    times = candles.index
    targets = signals.reindex(candles.index).fillna(0).to_numpy()

    cash = float(starting_cash)
    units = 0.0
    fees_paid = 0.0
    slippage_paid = 0.0
    trades: list[Trade] = []
    open_trade: dict | None = None  # details of the buy while we're holding

    equity = []
    held = []

    def sell(i: int, market_price: float) -> None:
        nonlocal cash, units, fees_paid, slippage_paid, open_trade
        sale = simulate_sell(units, market_price, fee_rate, slippage_rate)
        cash += sale["cash"]
        fees_paid += sale["fee"]
        slippage_paid += sale["slippage"]
        trades.append(Trade(
            entry_time=open_trade["time"], entry_price=open_trade["price"],
            exit_time=times[i], exit_price=sale["fill"], units=units,
            cash_in=open_trade["cash_in"], cash_out=cash, fees=open_trade["fee"] + sale["fee"],
        ))
        units = 0.0
        open_trade = None

    for i in range(len(candles)):
        # 1. Act at the open of candle i on the signal from candle i-1.
        if i > 0:
            want_long = targets[i - 1] == 1
            if want_long and units == 0:
                buy = simulate_buy(cash, opens[i], fee_rate, slippage_rate)
                open_trade = {"time": times[i], "price": buy["fill"], "cash_in": cash, "fee": buy["fee"]}
                units = buy["units"]
                cash = 0.0
                fees_paid += buy["fee"]
                slippage_paid += buy["slippage"]
            elif not want_long and units > 0:
                sell(i, opens[i])

        # 2. Mark to market at the close.
        held.append(units)
        equity.append(cash + units * closes[i])

    # End of data: get out at the last close, paying costs like any other sell.
    if units > 0:
        sell(len(candles) - 1, closes[-1])
        equity[-1] = cash

    return BacktestResult(
        equity=pd.Series(equity, index=times, name="equity"),
        units_held=pd.Series(held, index=times, name="units"),
        trades=trades,
        fees_paid=fees_paid,
        slippage_paid=slippage_paid,
        starting_cash=starting_cash,
    )


def backtest_strategy(name: str, candles: pd.DataFrame, config: dict, **overrides) -> BacktestResult:
    """Build a strategy from config, generate its signals and backtest them."""
    strategy = build_strategy(name, config, **overrides)
    return run_backtest(
        candles,
        strategy.generate_signals(candles),
        starting_cash=config["starting_cash"],
        fee_rate=config["fee_rate"],
        slippage_rate=config["slippage_rate"],
    )


# ---------------------------------------------------------------------------
# Command line: python -m bot.backtest
# ---------------------------------------------------------------------------

def main() -> None:
    from bot.metrics import compute_metrics, periods_per_year, print_table

    config = load_config()
    free_config = {**config, "fee_rate": 0.0, "slippage_rate": 0.0}
    per_year = periods_per_year(config["timeframe"])

    print(f"Starting cash {config['starting_cash']:,} (simulated) | "
          f"fee {config['fee_rate']:.2%} per side | slippage {config['slippage_rate']:.2%} per side")
    print("Settings: " + ", ".join(repr(build_strategy(name, config)) for name in STRATEGIES))

    for symbol in config["symbols"]:
        candles = load_candles(symbol, config["timeframe"], config["exchange"])
        rows = {}
        for name in STRATEGIES:
            metrics = compute_metrics(backtest_strategy(name, candles, config), per_year)
            # Same run with zero costs, to show how much the costs take.
            free = compute_metrics(backtest_strategy(name, candles, free_config), per_year)
            metrics["return_before_costs"] = free["total_return"]
            rows[name] = metrics

        print(f"\n{symbol}  {candles.index[0]:%Y-%m-%d} -> {candles.index[-1]:%Y-%m-%d}")
        print_table(rows)


if __name__ == "__main__":
    main()
