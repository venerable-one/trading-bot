"""Milestone 1 tests: validation, caching logic and pagination. No internet needed."""

import pandas as pd
import pytest

from bot.data import (
    drop_unclosed,
    fetch_candles,
    make_exchange,
    merge_candles,
    validate_candles,
)

HOUR = 3_600_000
START = 1_700_000_000_000 - (1_700_000_000_000 % HOUR)  # a whole hour in Nov 2023


def make_candles(n: int, start: int = START) -> pd.DataFrame:
    """n clean hourly candles with sensible prices."""
    rows = []
    for i in range(n):
        price = 100.0 + i
        rows.append([start + i * HOUR, price, price + 2, price - 2, price + 1, 10.0])
    return pd.DataFrame(rows, columns=["timestamp", "open", "high", "low", "close", "volume"])


# --- Validation -------------------------------------------------------------

def test_clean_data_passes():
    report = validate_candles(make_candles(50), "1h")
    assert report.ok
    assert report.rows == 50
    assert report.gaps == []


def test_duplicate_timestamps_are_a_problem():
    candles = make_candles(10)
    candles = pd.concat([candles, candles.iloc[[3]]]).sort_values("timestamp")
    report = validate_candles(candles, "1h")
    assert not report.ok
    assert any("duplicate" in p for p in report.problems)


def test_unsorted_timestamps_are_a_problem():
    candles = make_candles(10).iloc[::-1]  # newest first
    report = validate_candles(candles, "1h")
    assert any("not sorted" in p for p in report.problems)


@pytest.mark.parametrize("bad_price", [0.0, -5.0])
def test_zero_or_negative_price_is_a_problem(bad_price):
    candles = make_candles(10)
    candles.loc[4, "low"] = bad_price
    report = validate_candles(candles, "1h")
    assert any("zero or negative" in p for p in report.problems)


def test_high_below_close_is_a_problem():
    candles = make_candles(10)
    candles.loc[2, "high"] = candles.loc[2, "close"] - 1
    report = validate_candles(candles, "1h")
    assert any("high/low" in p for p in report.problems)


def test_missing_value_is_a_problem():
    candles = make_candles(10)
    candles.loc[5, "close"] = None
    report = validate_candles(candles, "1h")
    assert any("missing values" in p for p in report.problems)


def test_gap_is_reported_but_not_a_problem():
    candles = make_candles(20).drop(index=[5, 6, 7]).reset_index(drop=True)
    report = validate_candles(candles, "1h")
    assert report.ok  # gaps happen on real exchanges; we report them, we don't fail
    assert len(report.gaps) == 1
    assert report.gaps[0].missing == 3
    assert report.gaps[0].before == pd.Timestamp(START + 4 * HOUR, unit="ms", tz="UTC")


# --- Caching logic ----------------------------------------------------------

def test_merge_removes_overlap_and_keeps_order():
    old = make_candles(10)              # hours 0..9
    new = make_candles(7, START + 8 * HOUR)  # hours 8..14 (overlaps 8 and 9)
    merged = merge_candles(old, new)
    assert len(merged) == 15
    assert merged["timestamp"].is_unique
    assert merged["timestamp"].is_monotonic_increasing


def test_unclosed_candle_is_dropped():
    candles = make_candles(5)
    # "Now" is halfway through the last candle, so that candle isn't finished yet.
    now = START + 4 * HOUR + HOUR // 2
    assert len(drop_unclosed(candles, "1h", now)) == 4


# --- Pagination -------------------------------------------------------------

class FakeExchange:
    """Pretends to be an exchange that only returns 3 candles per request."""

    def __init__(self, candles: pd.DataFrame):
        self.rows = candles.values.tolist()
        self.requests = 0

    def fetch_ohlcv(self, symbol, timeframe, since, limit):
        self.requests += 1
        return [row for row in self.rows if row[0] >= since][:3]


def test_fetch_pages_through_everything_once():
    candles = make_candles(10)
    exchange = FakeExchange(candles)
    now = START + 10 * HOUR  # all 10 candles have closed

    fetched = fetch_candles(exchange, "BTC/USDT", "1h", since_ms=START, now_ms=now)

    assert fetched["timestamp"].tolist() == candles["timestamp"].tolist()
    assert exchange.requests == 4  # 3 + 3 + 3 + 1


def test_exchange_has_no_credentials():
    # Hard rule 1: we never configure API keys.
    exchange = make_exchange("binance")
    assert not exchange.apiKey
    assert not exchange.secret
