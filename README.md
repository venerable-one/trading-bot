# Paper-Trading Bot

> **Paper trading only. No real money is used, and the code has no way to place real orders.**

A learning project: I'm building my own trading bot from scratch to learn how algorithmic
trading works, test strategies honestly (fees, slippage, no lookahead, compared against
buy-and-hold), and run the best one on paper.

**Status:** Milestone 1 (market data). See [PLAN.md](PLAN.md) for the full roadmap.

## Get market data

```powershell
python -m bot.data
```

Downloads ~3 years of hourly candles for the symbols in `config.yaml` from Binance's public
API (no account needed), caches them in `data/`, and checks them for duplicates, ordering,
bad prices and gaps. Re-running only fetches candles newer than the cache. Unfinished
candles are always dropped, so nothing ever sees a price that's still moving.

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
