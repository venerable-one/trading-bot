"""Turn a backtest result into the numbers we judge strategies by.

total_return  how much the account grew overall (0.25 = +25%)
cagr          the same growth expressed per year ("compound annual growth rate")
max_drawdown  the worst fall from a previous peak (-0.30 = at one point down 30% from the top)
sharpe        return per unit of bumpiness, scaled to a year. Higher = smoother gains.
              Rough guide: below 0 losing, ~0.5 meh, ~1 good, 2+ suspicious for a backtest.
trades        number of completed round trips (buy then sell)
win_rate      share of trades that made money after costs
avg_trade     average return per trade after costs
exposure      share of time we were holding the coin
fees / slippage  money lost to costs over the whole run
"""

from __future__ import annotations

import math

import pandas as pd

from bot.backtest import BacktestResult
from bot.data import timeframe_ms

MS_PER_YEAR = 365 * 24 * 60 * 60 * 1000  # crypto trades every day, so 365 not ~252


def periods_per_year(timeframe: str) -> float:
    """How many candles in a year, e.g. '1h' -> 8,760."""
    return MS_PER_YEAR / timeframe_ms(timeframe)


def max_drawdown(equity: pd.Series) -> float:
    peak_so_far = equity.cummax()
    return float((equity / peak_so_far - 1).min())


def sharpe_ratio(equity: pd.Series, starting_cash: float, per_year: float) -> float:
    """Mean return per candle / spread of returns per candle, scaled up to a year.

    Scaling: returns add up over time (x N) but their spread only grows with sqrt(N),
    so the ratio is multiplied by sqrt(candles per year). Risk-free rate taken as 0.
    """
    values = pd.concat([pd.Series([starting_cash]), equity.reset_index(drop=True)])
    returns = values.pct_change().dropna()
    spread = returns.std()
    if not spread or math.isnan(spread):
        return 0.0
    return float(returns.mean() / spread * math.sqrt(per_year))


def compute_metrics(result: BacktestResult, per_year: float) -> dict:
    start = result.starting_cash
    final = float(result.equity.iloc[-1])
    years = len(result.equity) / per_year
    trade_returns = [trade.return_pct for trade in result.trades]

    return {
        "total_return": final / start - 1,
        "cagr": (final / start) ** (1 / years) - 1 if final > 0 else -1.0,
        "max_drawdown": max_drawdown(result.equity),
        "sharpe": sharpe_ratio(result.equity, start, per_year),
        "trades": len(trade_returns),
        "win_rate": sum(r > 0 for r in trade_returns) / len(trade_returns) if trade_returns else math.nan,
        "avg_trade": sum(trade_returns) / len(trade_returns) if trade_returns else math.nan,
        "exposure": float((result.units_held > 0).mean()),
        "fees": result.fees_paid,
        "slippage": result.slippage_paid,
        "final_equity": final,
    }


# ---------------------------------------------------------------------------
# Printing
# ---------------------------------------------------------------------------

COLUMNS = [
    # (heading, metric key, format)
    ("Return", "total_return", "{:+.1%}"),
    ("No costs", "return_before_costs", "{:+.1%}"),
    ("CAGR", "cagr", "{:+.1%}"),
    ("Max DD", "max_drawdown", "{:.1%}"),
    ("Sharpe", "sharpe", "{:.2f}"),
    ("Trades", "trades", "{:,}"),
    ("Win %", "win_rate", "{:.0%}"),
    ("Avg trade", "avg_trade", "{:+.2%}"),
    ("In mkt", "exposure", "{:.0%}"),
    ("Fees", "fees", "{:,.0f}"),
    ("Slippage", "slippage", "{:,.0f}"),
]


def format_value(value, fmt: str) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return "-"
    return fmt.format(value)


def print_table(rows: dict[str, dict]) -> None:
    """rows = {row label: metrics dict}."""
    label_width = max(len(label) for label in rows) + 2
    header = "".join(f"{heading:>10}" for heading, _, _ in COLUMNS)
    print(f"  {'':<{label_width}}{header}")
    for label, metrics in rows.items():
        cells = "".join(f"{format_value(metrics.get(key), fmt):>10}" for _, key, fmt in COLUMNS)
        print(f"  {label:<{label_width}}{cells}")
