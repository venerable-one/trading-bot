"""Download, cache and validate OHLCV candles.

OHLCV = Open, High, Low, Close, Volume. One row per candle.

Only public market-data endpoints are used: no API keys, no accounts (hard rule 1).

Run it with:
    python -m bot.data
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

import ccxt
import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CONFIG_PATH = ROOT / "config.yaml"

COLUMNS = ["timestamp", "open", "high", "low", "close", "volume"]
PRICE_COLUMNS = ["open", "high", "low", "close"]
PAGE_LIMIT = 1000  # max candles Binance returns per request
MS_PER_DAY = 24 * 60 * 60 * 1000


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def load_config(path: Path = CONFIG_PATH) -> dict:
    return yaml.safe_load(Path(path).read_text())


def timeframe_ms(timeframe: str) -> int:
    """Length of one candle in milliseconds, e.g. '1h' -> 3,600,000."""
    return ccxt.Exchange.parse_timeframe(timeframe) * 1000


def to_utc(ms: int) -> pd.Timestamp:
    return pd.Timestamp(ms, unit="ms", tz="UTC")


def cache_path(exchange_name: str, symbol: str, timeframe: str) -> Path:
    """data/binance_BTC-USDT_1h.csv  (the '/' in the symbol isn't allowed in file names)."""
    return DATA_DIR / f"{exchange_name}_{symbol.replace('/', '-')}_{timeframe}.csv"


# ---------------------------------------------------------------------------
# Talking to the exchange (public data only)
# ---------------------------------------------------------------------------

def make_exchange(name: str) -> ccxt.Exchange:
    # No API key or secret on purpose: we only read public market data.
    exchange_class = getattr(ccxt, name)
    return exchange_class({"enableRateLimit": True, "timeout": 20_000})


def connect(primary: str, fallback: str, symbols: list[str]) -> tuple[ccxt.Exchange, str]:
    """Try the primary exchange; if it's unreachable or lacks a symbol, use the fallback."""
    for name in (primary, fallback):
        try:
            exchange = make_exchange(name)
            exchange.load_markets()
            missing = [s for s in symbols if s not in exchange.markets]
            if missing:
                print(f"{name}: doesn't list {missing}, trying next exchange")
                continue
            return exchange, name
        except ccxt.BaseError as error:
            print(f"{name}: unreachable ({type(error).__name__}: {str(error)[:120]})")
    raise SystemExit("Could not reach any exchange. Check your internet connection.")


def drop_unclosed(candles: pd.DataFrame, timeframe: str, now_ms: int) -> pd.DataFrame:
    """Remove candles that haven't finished yet.

    A 1h candle that opened at 10:00 closes at 11:00. Before 11:00 its close price
    is still moving, so using it would be peeking at the future (hard rule 4).
    """
    step = timeframe_ms(timeframe)
    closed = candles["timestamp"] + step <= now_ms
    return candles[closed].reset_index(drop=True)


def fetch_candles(exchange, symbol: str, timeframe: str, since_ms: int, now_ms: int | None = None) -> pd.DataFrame:
    """Download every closed candle from since_ms up to now, one page at a time."""
    step = timeframe_ms(timeframe)
    now_ms = now_ms if now_ms is not None else exchange.milliseconds()

    rows: list[list] = []
    cursor = since_ms
    while cursor < now_ms:
        page = exchange.fetch_ohlcv(symbol, timeframe, since=cursor, limit=PAGE_LIMIT)
        if not page:
            break
        rows.extend(page)
        last_timestamp = page[-1][0]
        if last_timestamp < cursor:  # exchange went backwards: stop rather than loop forever
            break
        cursor = last_timestamp + step
        print(f"\r  {symbol}: {len(rows):,} candles, up to {to_utc(last_timestamp):%Y-%m-%d %H:%M}", end="")
    if rows:
        print()

    candles = pd.DataFrame(rows, columns=COLUMNS)
    return drop_unclosed(candles, timeframe, now_ms)


# ---------------------------------------------------------------------------
# Cache on disk
# ---------------------------------------------------------------------------

def load_cache(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=COLUMNS)
    return pd.read_csv(path)


def save_cache(candles: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    candles.to_csv(path, index=False)


def merge_candles(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """Join cached and fresh candles. If a timestamp appears twice, keep the fresh one."""
    if old.empty:
        combined = new
    elif new.empty:
        combined = old
    else:
        combined = pd.concat([old, new], ignore_index=True)
    combined = combined.drop_duplicates(subset="timestamp", keep="last")
    return combined.sort_values("timestamp").reset_index(drop=True)


def update_symbol(exchange, exchange_name: str, symbol: str, timeframe: str, history_years: float) -> tuple[pd.DataFrame, int]:
    """Bring the cached candles for one symbol up to date. Returns (all candles, number of new ones)."""
    path = cache_path(exchange_name, symbol, timeframe)
    cached = load_cache(path)
    now_ms = exchange.milliseconds()

    if cached.empty:
        since_ms = now_ms - int(history_years * 365 * MS_PER_DAY)
    else:
        since_ms = int(cached["timestamp"].iloc[-1]) + timeframe_ms(timeframe)

    fresh = fetch_candles(exchange, symbol, timeframe, since_ms, now_ms)
    new_count = len(fresh[~fresh["timestamp"].isin(cached["timestamp"])])
    combined = merge_candles(cached, fresh)
    save_cache(combined, path)
    return combined, new_count


def load_candles(symbol: str, timeframe: str = "1h", exchange_name: str = "binance") -> pd.DataFrame:
    """Read cached candles, indexed by UTC time. Used by the strategies and backtester."""
    candles = load_cache(cache_path(exchange_name, symbol, timeframe))
    if candles.empty:
        raise FileNotFoundError(f"No cached data for {symbol}. Run: python -m bot.data")
    candles.index = pd.to_datetime(candles["timestamp"], unit="ms", utc=True).rename("time")
    return candles[PRICE_COLUMNS + ["volume"]]


def resample_candles(candles: pd.DataFrame, timeframe: str, source_timeframe: str = "1h") -> pd.DataFrame:
    """Combine small candles into bigger ones, e.g. 24 x 1h -> 1 x 1d.

    open = first open, high = highest high, low = lowest low, close = last close,
    volume = total. Bins line up with UTC midnight. A bin with any candle missing
    (including the unfinished one at the very end) is dropped, because a
    half-built candle would hide part of the period.
    """
    if timeframe == source_timeframe:
        return candles
    size = pd.Timedelta(milliseconds=timeframe_ms(timeframe))
    needed = size // pd.Timedelta(milliseconds=timeframe_ms(source_timeframe))
    bins = candles.resample(size, label="left", closed="left")
    combined = bins.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    complete = bins["close"].count() == needed
    return combined[complete]


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

@dataclass
class Gap:
    before: pd.Timestamp  # last candle before the gap
    after: pd.Timestamp   # first candle after the gap
    missing: int          # how many candles are missing in between


@dataclass
class ValidationReport:
    rows: int
    start: pd.Timestamp | None
    end: pd.Timestamp | None
    problems: list[str] = field(default_factory=list)  # real errors: data can't be trusted
    gaps: list[Gap] = field(default_factory=list)      # just reported: exchanges do have outages

    @property
    def ok(self) -> bool:
        return not self.problems

    @property
    def missing_candles(self) -> int:
        return sum(gap.missing for gap in self.gaps)


def validate_candles(candles: pd.DataFrame, timeframe: str) -> ValidationReport:
    step = timeframe_ms(timeframe)
    timestamps = candles["timestamp"]
    report = ValidationReport(
        rows=len(candles),
        start=to_utc(timestamps.min()) if len(candles) else None,
        end=to_utc(timestamps.max()) if len(candles) else None,
    )

    duplicates = int(timestamps.duplicated().sum())
    if duplicates:
        report.problems.append(f"{duplicates} duplicate timestamps")

    if not timestamps.is_monotonic_increasing:
        report.problems.append("timestamps are not sorted oldest to newest")

    missing_values = int(candles[COLUMNS].isna().any(axis=1).sum())
    if missing_values:
        report.problems.append(f"{missing_values} candles with missing values")

    bad_prices = int((candles[PRICE_COLUMNS] <= 0).any(axis=1).sum())
    if bad_prices:
        report.problems.append(f"{bad_prices} candles with zero or negative prices")

    body_top = candles[["open", "close"]].max(axis=1)
    body_bottom = candles[["open", "close"]].min(axis=1)
    impossible = int(((candles["high"] < body_top) | (candles["low"] > body_bottom)).sum())
    if impossible:
        report.problems.append(f"{impossible} candles where high/low don't contain open/close")

    # Gaps: look at the distance between neighbouring candles (after sorting, ignoring duplicates).
    unique_sorted = timestamps.drop_duplicates().sort_values().reset_index(drop=True)
    distance = unique_sorted.diff()
    for i in distance.index[distance > step]:
        report.gaps.append(Gap(
            before=to_utc(unique_sorted[i - 1]),
            after=to_utc(unique_sorted[i]),
            missing=int(distance[i] // step) - 1,
        ))

    return report


# ---------------------------------------------------------------------------
# Command line: python -m bot.data
# ---------------------------------------------------------------------------

def print_report(symbol: str, report: ValidationReport, new_count: int) -> None:
    print(f"\n{symbol}")
    print(f"  rows:       {report.rows:,} ({new_count:,} new this run)")
    print(f"  date range: {report.start:%Y-%m-%d %H:%M} -> {report.end:%Y-%m-%d %H:%M} UTC")
    print(f"  gaps:       {len(report.gaps)} ({report.missing_candles} candles missing in total)")
    for gap in sorted(report.gaps, key=lambda g: g.missing, reverse=True)[:5]:
        print(f"              {gap.before:%Y-%m-%d %H:%M} -> {gap.after:%Y-%m-%d %H:%M} ({gap.missing} missing)")
    print(f"  checks:     {'OK' if report.ok else 'FAILED: ' + '; '.join(report.problems)}")


def main() -> int:
    config = load_config()
    timeframe = config["timeframe"]
    symbols = config["symbols"]
    years = config["history_years"]

    exchange, name = connect(config["exchange"], config["fallback_exchange"], symbols)
    print(f"Exchange: {name} (public data, no account)\n")

    all_ok = True
    requested_start = exchange.milliseconds() - int(years * 365 * MS_PER_DAY)
    for symbol in symbols:
        candles, new_count = update_symbol(exchange, name, symbol, timeframe, years)
        report = validate_candles(candles, timeframe)
        print_report(symbol, report, new_count)
        if report.start is not None and report.start > to_utc(requested_start + 2 * MS_PER_DAY):
            print(f"  WARNING: asked for {years} years but history only starts {report.start:%Y-%m-%d}."
                  f" ({name} may limit how far back it serves candles.)")
        all_ok = all_ok and report.ok

    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
