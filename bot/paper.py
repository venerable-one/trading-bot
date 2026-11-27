"""Paper trader: one decision per closed candle, with saved state.

PAPER ONLY. Nothing here (or anywhere in this project) can place a real order:
there is no exchange account, no API key, and no order-placing code. "Buying"
means changing numbers in state/paper_state.json.

One step:
  1. Kill switch on?                        -> log it, do nothing else.
  2. Fetch the latest closed candles (public data).
  3. Already acted on the newest candle?    -> log it, do nothing else.
  4. Newest candle stale (exchange lagging)? -> log it, do nothing else.
  5. Ask the strategy for its signal on that candle, and why.
  6. Simulate the buy/sell at the current price, with slippage and fee.
  7. Save cash, coins, trades, equity history and the decision log.

    python -m bot.paper            # run one step
    python -m bot.paper --status   # show where things stand, without trading
"""

from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from bot.backtest import simulate_buy, simulate_sell
from bot.data import (COLUMNS, PRICE_COLUMNS, connect, drop_unclosed, load_cache, load_config,
                      merge_candles, save_cache, timeframe_ms)
from bot.strategies import build_strategy

ROOT = Path(__file__).resolve().parent.parent
STATE_PATH = ROOT / "state" / "paper_state.json"
CANDLES_NEEDED = 300  # plenty for the slowest setting we use (a 200-candle average)


# ---------------------------------------------------------------------------
# Where prices come from (public data only)
# ---------------------------------------------------------------------------

class LiveMarket:
    """Reads public prices from the exchange. Tests swap this for a fake one."""

    def __init__(self, config: dict):
        self.exchange, self.exchange_name = connect(
            config["exchange"], config["fallback_exchange"], [config["paper"]["symbol"]])

    def now_ms(self) -> int:
        return self.exchange.milliseconds()

    def closed_candles(self, symbol: str, timeframe: str, limit: int) -> pd.DataFrame:
        rows = self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit + 1)
        candles = drop_unclosed(pd.DataFrame(rows, columns=COLUMNS), timeframe, self.now_ms())
        candles.index = pd.to_datetime(candles["timestamp"], unit="ms", utc=True).rename("time")
        return candles[PRICE_COLUMNS + ["volume"]]

    def latest_price(self, symbol: str) -> float:
        return float(self.exchange.fetch_ticker(symbol)["last"])


# ---------------------------------------------------------------------------
# Saved state
# ---------------------------------------------------------------------------

def identity(config: dict) -> dict:
    """What this paper account is trading. If config changes, we refuse to mix the two."""
    paper = config["paper"]
    return {
        "symbol": paper["symbol"],
        "timeframe": config["timeframe"],
        "strategy": repr(build_strategy(paper["strategy"], config)),
    }


def new_state(config: dict) -> dict:
    return {
        **identity(config),
        "created_at": iso_now(),
        "starting_cash": config["starting_cash"],
        "fee_rate": config["fee_rate"],
        "slippage_rate": config["slippage_rate"],
        "cash": float(config["starting_cash"]),
        "units": 0.0,
        "open_trade": None,
        "benchmark_units": None,   # buy-and-hold comparison, bought on the first step
        "last_candle": None,       # newest candle we've acted on
        "fees_paid": 0.0,
        "slippage_paid": 0.0,
        "trades": [],
        "equity": [],
        "decisions": [],
    }


def load_state(path: Path, config: dict) -> dict:
    if not path.exists():
        return new_state(config)
    state = json.loads(path.read_text())
    saved = {key: state[key] for key in identity(config)}
    if saved != identity(config):
        raise SystemExit(
            f"The saved paper account was made for {saved}, but config.yaml now says {identity(config)}.\n"
            f"Put config.yaml back, or move {path.name} somewhere else to start a fresh account.")
    return state


def save_state(state: dict, path: Path) -> None:
    """Write to a temporary file first, then swap it in, so a crash can't leave half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, indent=2))
    os.replace(temporary, path)


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def candles_path(state_path: Path) -> Path:
    """Candles are saved next to the account, e.g. account/candles.csv."""
    return state_path.with_name("candles.csv")


def remember_candles(candles: pd.DataFrame, state_path: Path) -> None:
    """Add the candles we just fetched to the saved copy.

    The dashboard replays these through the backtester. Saving them matters because
    some exchanges (Kraken) only serve the last ~720 candles, so after a few weeks the
    start of the paper period couldn't be downloaded again.
    """
    fresh = candles.reset_index(drop=True)
    fresh.insert(0, "timestamp", [int(t.timestamp() * 1000) for t in candles.index])
    path = candles_path(state_path)
    save_cache(merge_candles(load_cache(path), fresh), path)


# ---------------------------------------------------------------------------
# One step
# ---------------------------------------------------------------------------

def step(config: dict, market=None, state_path: Path = STATE_PATH) -> dict:
    """Run one paper-trading step and return the decision that was logged."""
    state = load_state(state_path, config)
    paper = config["paper"]
    symbol, timeframe = paper["symbol"], config["timeframe"]
    decision = {"run_at": iso_now(), "candle": None, "action": "SKIP", "reason": ""}

    def finish(action: str, reason: str) -> dict:
        decision.update(action=action, reason=reason)
        state["decisions"].append(decision)
        save_state(state, state_path)
        print(f"[{decision['run_at']}] {action}: {reason}")
        return decision

    # 1. Kill switch: checked before touching the network at all.
    if paper.get("kill_switch"):
        return finish("SKIP", "kill switch is on in config.yaml, so no trading")

    market = market or LiveMarket(config)
    decision["exchange"] = getattr(market, "exchange_name", "unknown")
    candles = market.closed_candles(symbol, timeframe, CANDLES_NEEDED)
    remember_candles(candles, state_path)
    newest = candles.index[-1]
    decision["candle"] = newest.isoformat()
    step_ms = timeframe_ms(timeframe)

    # 2. Never act twice on the same candle.
    if state["last_candle"] is not None and pd.Timestamp(state["last_candle"]) >= newest:
        return finish("SKIP", f"already acted on the {newest:%Y-%m-%d %H:%M} candle; waiting for the next one")

    # 3. Don't act on stale data.
    closed_at_ms = int(newest.timestamp() * 1000) + step_ms
    if market.now_ms() - closed_at_ms > step_ms:
        return finish("SKIP", f"newest closed candle ({newest:%Y-%m-%d %H:%M}) is stale; exchange data may be delayed")

    missed = 0
    if state["last_candle"] is not None:
        missed = int((newest - pd.Timestamp(state["last_candle"])) / pd.Timedelta(milliseconds=step_ms)) - 1
    decision["missed_candles"] = missed

    # 4. What does the strategy want?
    strategy = build_strategy(paper["strategy"], config)
    signal = int(strategy.generate_signals(candles).iloc[-1])
    wants = "wants to HOLD" if signal == 1 else "wants CASH"
    why = f"{strategy.explain(candles)} -> {wants}".strip(" ->")
    price = market.latest_price(symbol)
    decision.update(signal=signal, price=price)
    fee, slippage = state["fee_rate"], state["slippage_rate"]

    # 5. Simulate the fill.
    if signal == 1 and state["units"] == 0:
        buy = simulate_buy(state["cash"], price, fee, slippage)
        state["open_trade"] = {"entry_time": decision["run_at"], "entry_price": buy["fill"],
                               "units": buy["units"], "cash_in": state["cash"], "fee": buy["fee"]}
        state["units"] = buy["units"]
        state["cash"] = 0.0
        state["fees_paid"] += buy["fee"]
        state["slippage_paid"] += buy["slippage"]
        action = "BUY"
        detail = f"bought {buy['units']:.6f} at {buy['fill']:,.2f} (incl. slippage), fee {buy['fee']:,.2f}"
    elif signal == 0 and state["units"] > 0:
        sale = simulate_sell(state["units"], price, fee, slippage)
        trade = state["open_trade"]
        state["trades"].append({**trade, "exit_time": decision["run_at"], "exit_price": sale["fill"],
                                "cash_out": sale["cash"], "fee": trade["fee"] + sale["fee"]})
        state["cash"] = sale["cash"]
        state["units"] = 0.0
        state["open_trade"] = None
        state["fees_paid"] += sale["fee"]
        state["slippage_paid"] += sale["slippage"]
        action = "SELL"
        detail = f"sold at {sale['fill']:,.2f} (incl. slippage), fee {sale['fee']:,.2f}"
    else:
        action = "HOLD"
        detail = "already holding" if state["units"] > 0 else "already in cash"

    # 6. Record where we stand.
    if state["benchmark_units"] is None:
        state["benchmark_units"] = simulate_buy(state["starting_cash"], price, fee, slippage)["units"]
    state["last_candle"] = newest.isoformat()
    state["equity"].append({
        "candle": newest.isoformat(),
        "price": price,
        "equity": state["cash"] + state["units"] * price,
        "buy_hold": state["benchmark_units"] * price,
        "position": 1 if state["units"] > 0 else 0,
    })
    note = f" (missed {missed} candles since last run)" if missed > 0 else ""
    return finish(action, f"{newest:%Y-%m-%d %H:%M} candle: {why}; {detail}{note}")


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def print_status(state_path: Path = STATE_PATH) -> None:
    if not state_path.exists():
        print("No paper account yet. Run: python -m bot.paper")
        return
    state = json.loads(state_path.read_text())
    print(f"PAPER ACCOUNT (no real money): {state['strategy']} on {state['symbol']} {state['timeframe']}")
    print(f"  started {state['created_at']} with {state['starting_cash']:,.2f}")
    if state["equity"]:
        last = state["equity"][-1]
        print(f"  equity {last['equity']:,.2f}   buy-and-hold {last['buy_hold']:,.2f}   "
              f"(at price {last['price']:,.2f}, candle {last['candle']})")
    print(f"  position: {'holding ' + format(state['units'], '.6f') if state['units'] else 'cash'}   "
          f"trades closed: {len(state['trades'])}   fees {state['fees_paid']:,.2f}   "
          f"slippage {state['slippage_paid']:,.2f}")
    print("  last decisions:")
    for decision in state["decisions"][-5:]:
        print(f"    [{decision['run_at']}] {decision['action']}: {decision['reason']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Paper trader (no real money).")
    parser.add_argument("--status", action="store_true", help="show the account without trading")
    parser.add_argument("--state", type=Path, default=STATE_PATH, help="where the account is saved")
    args = parser.parse_args()
    if args.status:
        print_status(args.state)
    else:
        step(load_config(), state_path=args.state)


if __name__ == "__main__":
    main()
