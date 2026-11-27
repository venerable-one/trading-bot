# Project: Paper-Trading Bot (learning + portfolio build)

## Context

A learning project: build a trading bot from scratch to learn algorithmic trading properly,
and end up with a public portfolio project. It isn't expected to make money.

Explain each step in plain words, keep code readable over clever, and stop after every
milestone to show results and wait for an OK.

## Hard rules (never break these)

1. **Paper only.** No code path that places real orders. No exchange or broker API keys,
   accounts or sign-ups. All market data comes from public endpoints that need no authentication.
2. **No real money.** If I ask to go live, refuse and point me back to this rule. Going live is a
   separate decision I'll make later, offline.
3. **Honest results.** Every result includes trading fees and slippage and is compared to plain
   buy-and-hold over the same period. If a strategy doesn't beat buy-and-hold on data it never saw
   during tuning, say so plainly. Don't tune until the numbers look good.
4. **No lookahead.** A decision made at a candle may only use data from candles that have already
   closed. Fills happen at the next candle's open.
5. **No secrets in the repo.** `.gitignore` covers `.env`, `data/`, `*.db` and `state/`.

## Stack

- Python 3.11+, `venv`, `pip`
- `ccxt` for public OHLCV data (Binance; fall back to Kraken if Binance is unreachable)
- `pandas`, `numpy` for data and signals
- Own small backtester (so I learn how it works), cross-checked against `backtesting.py` on one strategy
- `pytest` for tests
- `matplotlib` or `plotly` for charts; static HTML report
- SQLite or JSON for paper-trading state
- Git + GitHub; GitHub Actions for the scheduled paper run (later milestone)

## Repo layout

```
trading-bot/
  README.md
  PLAN.md
  requirements.txt
  .gitignore
  config.yaml            # symbols, timeframe, fees, slippage, starting cash
  bot/
    data.py              # download + cache + validate OHLCV
    strategies/
      base.py            # Strategy interface: generate_signals(df) -> Series of target positions
      buy_hold.py
      sma_cross.py
      rsi_meanrev.py
      donchian_breakout.py
    backtest.py          # event-by-event engine, next-bar-open fills, fees, slippage
    metrics.py           # return, CAGR, max drawdown, Sharpe, win rate, trades, exposure
    walkforward.py       # train/test splits, parameter search on train only
    paper.py             # paper trader: one step per closed candle, persistent state
    report.py            # HTML report + JSON summary
  tests/
  data/                  # cached candles (gitignored)
  reports/               # generated HTML/JSON
  .github/workflows/paper.yml
```

## Milestones

Each milestone ends with: tests passing, a commit, and a short plain-English summary of what was
built and what the numbers mean.

### M0: Setup
- Create the repo, venv, `requirements.txt`, `.gitignore`, README stub, `config.yaml`.
- Defaults: BTC/USDT and ETH/USDT, 1h candles, fee 0.1% per side, slippage 0.05%, starting cash 10,000 (simulated).
- Done when: `python -m pytest` runs (even with zero tests) and I can activate the venv myself.

### M1: Market data
- `data.py` downloads about 3 years of 1h candles via `ccxt.fetch_ohlcv` (paginated), caches them to disk, and only fetches new candles on re-run.
- Validate: no duplicate timestamps, sorted, gaps reported, no zero or negative prices.
- Done when: one command downloads both symbols, prints row counts, date range and gap count, and a test covers the validation.

### M2: Strategy interface + 4 simple strategies
- `Strategy.generate_signals(df)` returns the target position per candle (0 = flat, 1 = long). Long-only for now, no leverage, no shorting.
- Implement buy-and-hold (baseline), SMA crossover, RSI mean-reversion, Donchian breakout. Parameters come from config.
- Done when: each strategy has a test proving signals at candle t don't change when future candles are deleted (lookahead test).

### M3: Backtester + metrics
- Event-by-event loop: a signal on candle t fills at open of t+1, with fees and slippage applied. Track cash, position, equity curve and a trade list.
- Metrics: total return, CAGR, max drawdown, Sharpe (hourly → annualised), number of trades, win rate, average trade, exposure %, total fees paid.
- Cross-check: run SMA crossover through `backtesting.py` with the same costs. Results should roughly match; explain any gap.
- Done when: one command prints a comparison table of all 4 strategies vs buy-and-hold, with hand-checked tests for fee and fill logic on a tiny fake dataset.

### M4: Honest testing
- Split the data: first ~70% for tuning, last ~30% held out and untouched until the end.
- Small parameter grid search on the tuning period only, then a single run on the held-out period.
- Walk-forward: rolling tune/test windows; report out-of-sample results stitched together.
- Flag overfitting: big drop from tuning to out-of-sample, or very few trades.
- Done when: I get a table showing in-sample vs out-of-sample for each strategy, buy-and-hold alongside, and a one-paragraph verdict in plain words on whether anything has a real edge.

### M5: Paper trader
- `paper.py` runs one step: fetch latest closed candles, compute the signal with the chosen strategy and parameters, simulate the fill at the latest price plus slippage, update persistent state (cash, position, trade log, equity history).
- Safe to run repeatedly: never acts twice on the same candle. A kill switch in config stops trading.
- Log every decision with its reason.
- Done when: running it several times in a row behaves correctly, with tests for the "same candle twice" and kill-switch cases.

### M6: Report + public dashboard
- `report.py` builds a static HTML page: equity curve vs buy-and-hold, drawdown chart, trade list, metrics, backtest vs live-paper comparison, and a clear "paper trading, no real money" label.
- GitHub Actions workflow runs `paper.py` + `report.py` hourly and commits the updated state and report.
- Deploy the report to a path on joshuahabakkuk.com via Cloudflare. Ask me before any deploy or DNS change.
- Done when: the page is live and updates on its own.

### M7: Write-up
- README: what the bot does, how to run it, the testing method, honest results (including what didn't work), and what I'd try next.
- Done when: someone who has never seen the project can understand and run it from the README.

## Later (not part of this build)

- Alpaca paper-trading API as a second paper backend (stocks).
- More strategies, position sizing and multi-asset portfolios.
- Anything involving real money is a separate decision, made offline, outside this project.
