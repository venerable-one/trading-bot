# Paper-Trading Bot

> **Paper trading only. No real money is used, and the code has no way to place real orders.**

A learning project: I'm building my own trading bot from scratch to learn how algorithmic
trading works, test strategies honestly (fees, slippage, no lookahead, compared against
buy-and-hold), and run the best one on paper.

**Status:** Milestone 6 (dashboard + hourly run). Verdict so far: [no real edge found](reports/m4_verdict.md). See [PLAN.md](PLAN.md) for the full roadmap.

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

## Backtesting

```powershell
python -m bot.backtest     # every strategy vs buy-and-hold, with and without costs
python -m bot.crosscheck   # our engine vs the backtesting.py library on SMA crossover
```

The backtester replays history one candle at a time. A signal at candle t is filled at the
open of candle t+1, buys fill 0.05% above the open and sells 0.05% below (slippage), and
every fill pays a 0.1% fee. Anything still held at the end is sold at the last close, with
costs, so buy-and-hold pays to get out too. The fee and fill logic is tested against numbers
worked out by hand, and the engine matches `backtesting.py` to within 0.02%.

## Honest testing

```powershell
python -m bot.walkforward
```

The first 70% of the data is for tuning and the last 30% is a holdout that tuning never
sees (a test scrambles the holdout prices and checks the tuning picks don't change). A small
grid of settings and candle sizes is tried on the tuning period and the best Sharpe after
costs is kept. Walk-forward (tune 12 months, test the next 3, slide) gives more unseen
results, and the chosen settings run once on the holdout. The grid and rules were committed
before the first real run (`83df09b`).

## Paper trading

```powershell
python -m bot.paper            # one step: act on the newest closed candle
python -m bot.paper --status   # where the paper account stands
```

Each step fetches public candles, asks the strategy (set in `config.yaml` under `paper:`)
for its signal on the newest closed candle, simulates the fill at the current price with
slippage and fees, and saves everything to `state/paper_state.json`, including a log of
every decision and its reason. It's safe to run as often as you like: it never acts twice
on the same candle, and skips stale data. Set `kill_switch: true` in `config.yaml` to stop
all trading. There is no order-placing code anywhere in the project, and a test checks that.

## Dashboard and hourly run

```powershell
python -m bot.report   # builds reports/site/index.html + summary.json from the local account
```

The dashboard shows the paper account against buy-and-hold, drawdown, every trade, recent
decisions with their reasons, and a backtest of exactly the same hours (a test replays identical
prices through both and checks they agree).

A GitHub Action (`.github/workflows/paper.yml`) runs every hour: one paper step, then a fresh
dashboard, both saved to the `paper-data` branch so `main` only holds code. Every two hours it also
publishes the dashboard to Cloudflare Pages (about 360 deploys a month, under the free plan's 500),
once the `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` repository secrets are set.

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
