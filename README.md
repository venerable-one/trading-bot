# Paper-Trading Bot

> **Paper trading only. No real money is used, and the code has no way to place real orders.**

A learning project: I'm building my own trading bot from scratch to learn how algorithmic
trading works, test strategies honestly (fees, slippage, no lookahead, compared against
buy-and-hold), and run the best one on paper.

**Status:** Milestone 2 (strategies). See [PLAN.md](PLAN.md) for the full roadmap.

## Get market data

```powershell
python -m bot.data
```

Downloads ~3 years of hourly candles for the symbols in `config.yaml` from Binance's public
API (no account needed), caches them in `data/`, and checks them for duplicates, ordering,
bad prices and gaps. Re-running only fetches candles newer than the cache. Unfinished
candles are always dropped, so nothing ever sees a price that's still moving.

## Strategies

Each strategy turns candles into a target position per candle (1 = hold, 0 = cash), using
only candles that have already closed. Settings live in `config.yaml`.

| Strategy | Idea |
|---|---|
| `buy_hold` | Always hold. The baseline everything must beat. |
| `sma_cross` | Hold while the fast moving average is above the slow one (trend following). |
| `rsi_meanrev` | Buy when RSI says "oversold", sell once it recovers (mean reversion). |
| `donchian_breakout` | Buy when price beats the previous N-candle high, sell below the previous M-candle low. |

```powershell
python -m bot.strategies   # how often each one is in the market (not returns yet)
```

Every strategy has a lookahead test: delete the future, and past signals must not change.

## Setup (Windows, PowerShell)

```powershell
cd trading-bot
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m pytest
```

If PowerShell blocks the activate script, run this once:

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

## Layout

- `config.yaml`: symbols, timeframe, fees, slippage, starting cash
- `bot/`: the bot's code (data, strategies, backtester, paper trader, report)
- `tests/`: automated tests
- `data/`, `state/`: local only, never committed
- `reports/`: generated HTML/JSON reports

_More to come: how it works, testing method, and honest results._
