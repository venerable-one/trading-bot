# Paper-Trading Bot

> **Paper trading only. No real money is used, and the code has no way to place real orders.**

A learning project: I'm building my own trading bot from scratch to learn how algorithmic
trading works, test strategies honestly (fees, slippage, no lookahead, compared against
buy-and-hold), and run the best one on paper.

**Status:** Milestone 0 (setup). See [PLAN.md](PLAN.md) for the full roadmap.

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
