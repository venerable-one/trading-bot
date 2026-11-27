"""Milestone 5 tests: the paper trader, run against a fake market. No internet needed."""

import copy
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from bot.paper import step

HOUR = pd.Timedelta(hours=1)
CONFIG = {
    "timeframe": "1h",
    "exchange": "binance",
    "fallback_exchange": "kraken",
    "starting_cash": 10_000,
    "fee_rate": 0.001,
    "slippage_rate": 0.0005,
    "strategies": {"sma_cross": {"fast": 20, "slow": 50}},
    "paper": {"strategy": "sma_cross", "symbol": "BTC/USDT", "kill_switch": False},
}


def candles_from_closes(closes, start="2026-01-01") -> pd.DataFrame:
    close = np.array(closes, dtype=float)
    index = pd.date_range(start, periods=len(close), freq="h", tz="UTC", name="time")
    return pd.DataFrame({"open": close, "high": close + 1, "low": close - 1,
                         "close": close, "volume": 1.0}, index=index)


RISING = [100 + i for i in range(100)]                    # SMA20 above SMA50 -> hold
RISING_THEN_FALLING = RISING + [199 - 5 * i for i in range(1, 30)]  # SMA20 drops below -> cash


class FakeMarket:
    """Serves whatever candles we give it. `now` defaults to 5 minutes after the last close."""

    def __init__(self, closes, price=None, minutes_late=5):
        self.candles = candles_from_closes(closes)
        self.price = price
        self.minutes_late = minutes_late
        self.calls = 0

    def closed_candles(self, symbol, timeframe, limit):
        self.calls += 1
        return self.candles.iloc[-limit:]

    def latest_price(self, symbol):
        return self.price if self.price is not None else float(self.candles["close"].iloc[-1])

    def now_ms(self):
        now = self.candles.index[-1] + HOUR + pd.Timedelta(minutes=self.minutes_late)
        return int(now.timestamp() * 1000)


@pytest.fixture
def state_path(tmp_path) -> Path:
    return tmp_path / "state" / "paper_state.json"


def read(path: Path) -> dict:
    return json.loads(path.read_text())


# --- Normal running -------------------------------------------------------------

def test_first_step_buys_when_strategy_wants_to_hold(state_path):
    decision = step(CONFIG, FakeMarket(RISING, price=200), state_path)
    state = read(state_path)
    assert decision["action"] == "BUY"
    assert state["cash"] == 0
    # 10,000 / (200 x 1.0005 x 1.001)
    assert state["units"] == pytest.approx(10_000 / (200 * 1.0005 * 1.001))
    assert len(state["equity"]) == 1
    assert "SMA20" in decision["reason"] and "SMA50" in decision["reason"]


def test_holding_signal_on_next_candle_just_holds(state_path):
    step(CONFIG, FakeMarket(RISING[:-1]), state_path)
    decision = step(CONFIG, FakeMarket(RISING), state_path)
    assert decision["action"] == "HOLD"
    assert len(read(state_path)["equity"]) == 2


def test_sell_uses_fee_and_slippage(state_path):
    step(CONFIG, FakeMarket(RISING), state_path)
    units = read(state_path)["units"]
    decision = step(CONFIG, FakeMarket(RISING_THEN_FALLING, price=150), state_path)
    state = read(state_path)
    assert decision["action"] == "SELL"
    assert state["units"] == 0
    assert state["cash"] == pytest.approx(units * 150 * (1 - 0.0005) * (1 - 0.001))
    assert len(state["trades"]) == 1
    assert decision["missed_candles"] == 28  # 29 new candles, we only act on the newest


# --- Safety -------------------------------------------------------------------------

def test_same_candle_twice_does_nothing_the_second_time(state_path):
    market = FakeMarket(RISING)
    step(CONFIG, market, state_path)
    before = read(state_path)

    decision = step(CONFIG, market, state_path)
    after = read(state_path)

    assert decision["action"] == "SKIP"
    assert "already acted" in decision["reason"]
    for key in ["cash", "units", "trades", "equity", "fees_paid", "last_candle"]:
        assert after[key] == before[key]
    assert len(after["decisions"]) == len(before["decisions"]) + 1  # the skip is still logged


def test_kill_switch_stops_all_trading(state_path):
    config = copy.deepcopy(CONFIG)
    config["paper"]["kill_switch"] = True
    market = FakeMarket(RISING)

    decision = step(config, market, state_path)
    state = read(state_path)

    assert decision["action"] == "SKIP"
    assert "kill switch" in decision["reason"]
    assert market.calls == 0          # didn't even fetch prices
    assert state["cash"] == 10_000 and state["units"] == 0
    assert state["equity"] == []


def test_kill_switch_keeps_an_open_position_untouched(state_path):
    step(CONFIG, FakeMarket(RISING), state_path)
    units = read(state_path)["units"]
    config = copy.deepcopy(CONFIG)
    config["paper"]["kill_switch"] = True
    step(config, FakeMarket(RISING_THEN_FALLING), state_path)  # would be a SELL without the switch
    assert read(state_path)["units"] == units


def test_stale_data_is_not_traded_on(state_path):
    decision = step(CONFIG, FakeMarket(RISING, minutes_late=150), state_path)
    assert decision["action"] == "SKIP"
    assert "stale" in decision["reason"]
    assert read(state_path)["units"] == 0


def test_changed_config_is_refused(state_path):
    step(CONFIG, FakeMarket(RISING), state_path)
    config = copy.deepcopy(CONFIG)
    config["strategies"]["sma_cross"]["fast"] = 10
    with pytest.raises(SystemExit):
        step(config, FakeMarket(RISING), state_path)


def test_no_code_can_place_real_orders():
    # Hard rule 1: none of these ccxt account methods may appear anywhere in the bot.
    forbidden = ["create_order", "create_market", "create_limit", "cancel_order",
                 "withdraw", "transfer(", "apiKey", "secret="]
    bot_dir = Path(__file__).resolve().parent.parent / "bot"
    for source in bot_dir.rglob("*.py"):
        text = source.read_text()
        for word in forbidden:
            assert word not in text, f"{word!r} found in {source.name}"
