# Paper-Trading Bot

> **Paper trading only. No real money is used, and the code has no way to place real orders.**
> There are no exchange accounts or API keys, and a test fails if order-placing code ever appears.

I built a trading bot from scratch to learn how algorithmic trading works. It downloads public
crypto prices, tests a few classic strategies honestly, and runs one of them live on simulated
money with a public dashboard.

**Live dashboard:** [bot.joshuahabakkuk.com](https://bot.joshuahabakkuk.com). It runs on simulated money and updates every 2 hours.

**Status:** All milestones in [PLAN.md](PLAN.md) are done (M0 to M7). The paper trader keeps running.

## The short answer

**None of the strategies I tested has a real edge.** After fees and slippage, every one of
them lost to plain buy-and-hold over three years of hourly data. Tuning them properly on
past data and then testing on months they had never seen didn't change that. The few
"wins" came from sitting in cash during a crash, on 2 to 5 trades, which is too few to tell
skill from luck. Details are in [Results](#results) and the
[full verdict](reports/m4_verdict.md).

The paper trader still runs live, so its real-time results can be checked against the
backtest. That isn't because it's expected to make money.

## How it works

```
public prices ──► strategies ──► backtester ──► honest test ──► paper trader ──► dashboard
 (bot/data.py)   (bot/strategies)  (backtest.py)  (walkforward.py)  (paper.py)     (report.py)
```

1. **Data.** Downloads about 3 years of hourly candles (open, high, low, close, volume) for
   BTC/USDT and ETH/USDT from Binance's public API. No account is needed, and Kraken is the
   fallback. Candles are cached in `data/` and checked for gaps, duplicates and bad prices.
   Unfinished candles are always dropped.
2. **Strategies.** Each strategy turns candles into "hold" (1) or "cash" (0) for every candle,
   using only candles that have already closed.
3. **Backtester.** Replays history one candle at a time and charges realistic costs.
4. **Honest test.** Tunes settings on old data, then checks them once on data the tuning
   never saw.
5. **Paper trader.** Runs every hour on GitHub Actions and acts on the newest closed candle
   with simulated money.
6. **Dashboard.** A static page comparing the paper account to buy-and-hold and to a
   backtest of exactly the same hours.

| Strategy | Idea |
|---|---|
| `buy_hold` | Always hold. The baseline everything has to beat. |
| `sma_cross` | Hold while the fast moving average is above the slow one (trend following). |
| `rsi_meanrev` | Buy when RSI says "oversold", sell once it recovers (mean reversion). |
| `donchian_breakout` | Buy when price beats the previous N-candle high, sell below the previous M-candle low. |

All strategies are long-only: they hold the coin or hold cash, never borrow or short.

## Run it yourself

You need Python (built and tested on 3.14) and Git. Nothing else needs installing.

```powershell
git clone https://github.com/venerable-one/trading-bot.git
```

```powershell
cd trading-bot
```

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\Activate.ps1
```

On macOS or Linux, activate with `source .venv/bin/activate` instead.

```powershell
pip install -r requirements.txt
```

```powershell
python -m pytest
```

All 71 tests should pass. They use made-up prices, so they don't need the internet.

Then work through the pipeline. Each command prints its results in the terminal:

| Command | What it does | Time |
|---|---|---|
| `python -m bot.data` | Download and check ~3 years of hourly candles (later runs fetch only new ones) | under a minute the first time |
| `python -m bot.strategies` | How often each strategy is in the market | seconds |
| `python -m bot.backtest` | Every strategy vs buy-and-hold, with and without costs | seconds |
| `python -m bot.crosscheck` | My backtester vs the `backtesting.py` library on the same trades | seconds |
| `python -m bot.walkforward` | Tuning, walk-forward and the one-time holdout test | under a minute |
| `python -m bot.paper` | One paper-trading step on the newest closed candle | seconds |
| `python -m bot.paper --status` | Where the paper account stands, without trading | instant |
| `python -m bot.report` | Build the dashboard into `reports/site/` | seconds |

Settings live in [`config.yaml`](config.yaml): coins, candle size, costs, starting cash,
strategy settings and which strategy the paper trader runs.

> **Region note:** Binance's public API is blocked in some places, including the US.
> The bot then falls back to Kraken, but Kraken serves only about the last 30 days of
> hourly candles. That's enough for paper trading, but too little for the backtests.

## The testing method

Most backtests that look great are wrong in one of a few known ways. These are the rules
this project follows, and the tests that enforce them:

- **No peeking at the future.** A decision at a candle uses only candles that have already
  closed, and the trade fills at the *next* candle's open. Every strategy has a test that
  deletes future candles and checks that no past decision changes. A deliberately cheating
  strategy is included to prove the test can catch one.
- **Costs on every trade.** Each buy and each sell pays a 0.1% fee and 0.05% slippage: you
  buy slightly above the price and sell slightly below. Anything still held at the end is
  sold with costs too, so buy-and-hold pays to get out as well.
- **Always compared to buy-and-hold** over exactly the same period.
- **Cross-checked.** My backtester matches the independent
  [`backtesting.py`](https://kernc.github.io/backtesting.py/) library to within 0.02%.
- **A holdout the tuning never sees.** The first 70% of history is for tuning and the last
  30% is kept aside. A test scrambles the holdout prices and checks that the tuning picks
  don't change.
- **Walk-forward.** Inside the tuning period: tune on 12 months, test on the next 3, slide
  forward, and repeat. This gives several more "unseen" results.
- **Rules fixed before looking.** The settings grid, the split and the scoring rule (best
  Sharpe ratio after costs) were committed in [`f5ea405`](https://github.com/venerable-one/trading-bot/commit/f5ea405)
  *before* the first run on real data, so I couldn't adjust them after seeing results.
- **Flags for overfitting.** A result is flagged "few trades" (under 10 on the holdout) or
  "big drop" (the holdout Sharpe is less than half the tuning Sharpe).

## Results

### 1. Three years, default settings (`python -m bot.backtest`)

Hourly candles, 2023-11-28 → 2026-11-27, starting with 10,000 of simulated cash. The download
always covers the last 3 years, so if you run this later your numbers will differ a little.

| | BTC after costs | BTC without costs | ETH after costs | ETH without costs | Trades (BTC / ETH) |
|---|---|---|---|---|---|
| **Buy-and-hold** | **+57.4%** | +57.9% | **−18.9%** | −18.6% | 1 / 1 |
| SMA crossover 20/50 | −52.3% | +18.3% | −57.9% | +4.5% | 303 / 303 |
| RSI 14, buy <30, sell >55 | −35.7% | +10.3% | −68.1% | −47.6% | 180 / 165 |
| Donchian 20/10 | −53.8% | +43.9% | −54.6% | +38.2% | 379 / 371 |

The "without costs" columns are the lesson. Donchian on BTC made +43.9% before costs and
lost 53.8% after them. Hundreds of trades at about 0.3% each round trip add up to more
than the strategy earns.

### 2. Tuned, then tested on unseen data (`python -m bot.walkforward`)

The holdout (2026-01-03 → 2026-11-27) was run once, after tuning. It was a falling
market: BTC −33.0%, ETH −46.2%.

| Coin | Strategy | Setting picked by tuning | Tuning return | Holdout return | Holdout trades | Flags |
|---|---|---|---|---|---|---|
| BTC | Buy-and-hold | n/a | +136.6% | −33.0% | 1 | |
| BTC | SMA crossover | 1h, 50/100 | +100.5% | −42.4% | 47 | big drop |
| BTC | RSI | 4h, 14/20/50 | +35.7% | −26.2% | 4 | few trades, big drop |
| BTC | Donchian | 1d, 55/10 | +71.5% | −4.4% | 4 | few trades, big drop |
| ETH | Buy-and-hold | n/a | +52.0% | −46.2% | 1 | |
| ETH | SMA crossover | 4h, 50/200 | +99.8% | +21.1% | 5 | few trades |
| ETH | RSI | 1d, 7/20/70 | +69.9% | −33.6% | 3 | few trades, big drop |
| ETH | Donchian | 1d, 55/20 | +80.7% | −10.4% | 2 | few trades, big drop |

Some rows "beat" buy-and-hold here, but none of them is convincing:

- The one result with enough trades to judge, SMA on BTC (47 trades), lost more than buy-and-hold.
- Every row that did better than buy-and-hold did it with 2 to 5 trades, mostly by sitting in cash during a crash.
- The best-looking row, ETH SMA (+21.1%), lost money in walk-forward (−14.9%).
- Tuning Sharpe ratios of about 1.0 fell below zero on unseen data for 5 of the 6 tuned strategies.
- The settings picked in each walk-forward window kept changing, which is what fitting to noise looks like.

Testing 6 coin-strategy pairs, one or two looking good by chance is expected.
Raw numbers are in [`reports/m4_results.json`](reports/m4_results.json).

### 3. Live paper trading

The paper trader runs SMA crossover 20/50 on BTC, 1h candles, starting from 2026-11-27. I
chose it because it trades often enough to compare live results with the backtest, not
because it won. Current numbers are on the
[dashboard](https://bot.joshuahabakkuk.com). Expect it to look like the backtest: roughly
following BTC, minus a steady drag from costs.

### What I learned

- **Costs decide almost everything.** Strategies that trade a lot on hourly candles can't
  overcome 0.3% per round trip. Nearly every tuning run picked 4h or daily candles,
  because trading less loses less.
- **A good backtest is easy to get by accident.** Tuning gave Sharpe ratios around 1 for
  every strategy. Unseen data took almost all of that away.
- **"Beat buy-and-hold" needs a stricter definition.** The rule I fixed in advance counted
  "lost less in a crash on 3 trades" as a win. Next time a win must also make money and
  have at least ~30 trades.

## Paper trading and the hourly run

```powershell
python -m bot.paper            # one step: act on the newest closed candle
python -m bot.paper --status   # where the paper account stands
```

Each step does the following:
- fetches public candles and asks the strategy for its signal on the newest closed candle
- simulates the fill at the current price, with slippage and fees
- saves the account and a log of every decision, with the reason, to `state/paper_state.json`

It's safe to run as often as you like. It never acts twice on the same candle, it skips
stale data, and it refuses to continue an account if `config.yaml` has switched to a
different strategy. Set `kill_switch: true` in `config.yaml` to stop all trading. "Buying"
only ever changes numbers in a file.

A GitHub Action ([`.github/workflows/paper.yml`](.github/workflows/paper.yml)) runs every hour at :07.
Each run does three things:
1. Takes one paper step.
2. Rebuilds the dashboard.
3. Saves both to the `paper-data` branch, so `main` only ever holds code.

Every two hours it also copies the dashboard to the `dashboard` branch. Cloudflare Pages
publishes that branch, about 360 times a month, which fits the free plan's 500. No
Cloudflare token is stored anywhere: Cloudflare reads the branch from GitHub.

The dashboard also shows a backtest of exactly the hours the paper trader has run. A test
replays identical prices through both engines and checks that they agree to within
0.0000001%.

**Running it in your own fork:**
1. Create the two empty branches the workflow expects:
   ```powershell
   git switch --orphan paper-data; git commit --allow-empty -m "Start paper-data"; git push -u origin paper-data
   ```
   ```powershell
   git switch --orphan dashboard; git commit --allow-empty -m "Start dashboard"; git push -u origin dashboard; git switch main
   ```
2. Enable Actions in the fork and trigger "Paper trade" once by hand.
3. Point any static host at the `dashboard` branch. Here that's Cloudflare Pages with no build
   command.

## Project layout

```
bot/
  data.py              download, cache, validate and resample candles
  strategies/          one file per strategy + the shared interface (base.py)
  backtest.py          event-by-event backtester and shared buy/sell cost maths
  metrics.py           return, CAGR, max drawdown, Sharpe, win rate, ...
  crosscheck.py        compare against the backtesting.py library
  walkforward.py       tuning grid, walk-forward, holdout and overfitting flags
  paper.py             the paper trader (one step per run, saved state)
  report.py            the static dashboard and summary.json
tests/                 71 tests (lookahead, costs, holdout isolation, paper safety, ...)
reports/               M4 results and verdict
config.yaml            every setting in one place
PLAN.md                the original roadmap, milestone by milestone
```

`data/` and `state/` are local only and never committed.

## What I'd try next

Each of these would be a new test with its own rules committed in advance, not a re-run
of this one until something looks good.

- **Trade less.** Daily or weekly candles, or only act when the signal is strong, so costs
  matter less.
- **More markets and longer history.** More coins (and stocks, maybe through Alpaca's paper
  API) so there are enough trades to judge a result.
- **Volatility-based position sizing.** Hold less when prices swing harder, instead of
  all-in or all-out.
- **Stricter win rule.** Beat buy-and-hold *and* make money *and* have at least 30 holdout
  trades.
- **Compare against a random strategy** with the same number of trades, to see if a result
  beats luck.

## Limits

- Fees and slippage are fixed estimates. Real slippage is worse during fast moves and for
  larger orders.
- Fills use the candle open (backtest) or the last traded price (paper). There's no order
  book, so partial fills and queues aren't modelled.
- Three years is short, and it's one market cycle for two coins that move together.
- Prices are in USDT, which is treated as equal to US dollars.

## Not financial advice

This is a learning project. Nothing here is a recommendation to buy or sell anything, and
the results above say these strategies don't work. The project is paper-only by design.
Anything involving real money is a separate decision, made outside this project.
