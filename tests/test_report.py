"""Milestone 6 tests: the dashboard page and summary, and paper vs backtest agreement."""

import copy
import json
import re

import pandas as pd
import pytest

from bot.paper import new_state, step
from bot.report import (backtest_same_period, build_page, build_summary, load_saved_candles,
                        summarize_account)
from tests.helpers import random_walk_candles
from tests.test_paper import CONFIG, FakeMarket, RISING, RISING_THEN_FALLING


class ReplayMarket:
    """Plays back history one hour at a time, like the live market would.

    After candle i closes, the 'live price' is the next candle's open, which is exactly
    where the backtester fills. So both engines see identical prices.
    """

    exchange_name = "replay"

    def __init__(self, candles: pd.DataFrame):
        self.candles = candles
        self.i = 0

    def closed_candles(self, symbol, timeframe, limit):
        return self.candles.iloc[max(0, self.i - limit + 1): self.i + 1]

    def latest_price(self, symbol):
        return float(self.candles["open"].iloc[self.i + 1])

    def now_ms(self):
        closed_at = self.candles.index[self.i] + pd.Timedelta(hours=1, minutes=5)
        return int(closed_at.timestamp() * 1000)


def replay(candles, config, state_path, first, last):
    market = ReplayMarket(candles)
    for i in range(first, last + 1):
        market.i = i
        step(config, market, state_path)
    return json.loads(state_path.read_text())


# --- The page ---------------------------------------------------------------------

def test_page_builds_for_a_brand_new_account():
    page = build_page(new_state(CONFIG), backtest=None)
    assert "PAPER TRADING" in page and "NO REAL ORDERS" in page
    assert "No completed trades yet" in page
    assert "$" not in re.sub(r"<script.*?</script>", "", page, flags=re.S)  # every placeholder filled


def test_page_shows_trades_and_escapes_text(tmp_path):
    path = tmp_path / "state.json"
    step(CONFIG, FakeMarket(RISING), path)
    step(CONFIG, FakeMarket(RISING_THEN_FALLING, price=150), path)
    state = json.loads(path.read_text())
    state["decisions"][-1]["reason"] = "<script>alert(1)</script>"

    page = build_page(state, backtest=None, repo_url="https://github.com/example/repo")

    assert "Result after costs" in page          # trade table is there
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
    assert 'href="https://github.com/example/repo"' in page


def test_embedded_chart_data_is_valid_json(tmp_path):
    path = tmp_path / "state.json"
    step(CONFIG, FakeMarket(RISING[:-1]), path)
    step(CONFIG, FakeMarket(RISING), path)
    page = build_page(json.loads(path.read_text()), backtest=None)
    raw = re.search(r'<script type="application/json" id="report-data">(.*?)</script>', page, re.S).group(1)
    data = json.loads(raw)
    assert len(data["times"]) == len(data["equity"]) == len(data["buy_hold"]) == 2
    assert all(value <= 0 for value in data["equity_dd"])  # drawdown is never above zero


def test_summary_values(tmp_path):
    path = tmp_path / "state.json"
    step(CONFIG, FakeMarket(RISING, price=200), path)
    state = json.loads(path.read_text())
    summary = build_summary(state, None, "2026-01-01T00:00:00+00:00")
    assert summary["paper_trading_only"] is True
    assert summary["position"] == "holding"
    # Selling now costs slippage and a fee, so it's worth a little less than the marked value.
    assert summary["if_sold_now"] == pytest.approx(state["units"] * 200 * 0.9995 * 0.999)
    assert summary["if_sold_now"] < summary["equity"]


# --- Paper trader vs backtester -------------------------------------------------------

def test_paper_trader_and_backtester_agree_on_identical_prices(tmp_path):
    candles = random_walk_candles(600, seed=3)   # open = previous close, so no gaps
    config = copy.deepcopy(CONFIG)
    config["strategies"]["sma_cross"] = {"fast": 5, "slow": 20}

    state_path = tmp_path / "state.json"
    state = replay(candles, config, state_path, first=300, last=598)
    summary = summarize_account(state)
    # Use ONLY the candles the paper trader saved, not the full history: proves they're enough.
    saved = load_saved_candles(state_path)
    assert saved.index[0] == candles.index[1]   # first step saved 300 candles of warm-up
    assert saved.index.is_unique and saved.index.is_monotonic_increasing
    backtest = backtest_same_period(state, config, saved)

    holding = 1 if state["units"] > 0 else 0
    assert summary["trades_closed"] >= 5                           # it actually traded
    assert backtest["trades"] == summary["trades_closed"] + holding  # backtest sells at the end
    assert summary["if_sold_now"] == pytest.approx(backtest["if_sold_now"], rel=1e-9)
