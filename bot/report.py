"""Build the public dashboard: a static HTML page plus a JSON summary.

    python -m bot.report                                  # uses state/paper_state.json
    python -m bot.report --state path/to/account.json --out path/to/site

The page shows the paper account against buy-and-hold, its drawdown, every trade,
the recent decisions with their reasons, and a backtest of the exact same hours,
so anyone can see whether the live simulation and the backtester agree.
"""

from __future__ import annotations

import argparse
import html
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from string import Template

import pandas as pd

from bot.backtest import run_backtest, simulate_sell
from bot.data import connect, fetch_candles, load_config, timeframe_ms
from bot.paper import CANDLES_NEEDED, STATE_PATH, candles_path
from bot.strategies import build_strategy

ROOT = Path(__file__).resolve().parent.parent
SITE_DIR = ROOT / "reports" / "site"
PLOTLY_JS = "https://cdn.plot.ly/plotly-basic-4.1.1.min.js"  # charts library, small "basic" build


# ---------------------------------------------------------------------------
# Numbers
# ---------------------------------------------------------------------------

def liquidation_value(state: dict, price: float) -> float:
    """What the account would be worth if it sold everything now, after fee and slippage."""
    if state["units"] == 0:
        return state["cash"]
    return state["cash"] + simulate_sell(state["units"], price, state["fee_rate"], state["slippage_rate"])["cash"]


def max_drawdown_of(values: list[float]) -> float:
    if not values:
        return 0.0
    series = pd.Series(values, dtype=float)
    return float((series / series.cummax() - 1).min())


def summarize_account(state: dict) -> dict:
    start = state["starting_cash"]
    points = state["equity"]
    last = points[-1] if points else None
    equity = last["equity"] if last else start
    buy_hold = last["buy_hold"] if last else start
    return {
        "strategy": state["strategy"],
        "symbol": state["symbol"],
        "timeframe": state["timeframe"],
        "started": state["created_at"],
        "last_candle": state["last_candle"],
        "starting_cash": start,
        "equity": equity,
        "return": equity / start - 1,
        "buy_hold_equity": buy_hold,
        "buy_hold_return": buy_hold / start - 1,
        "if_sold_now": liquidation_value(state, last["price"]) if last else start,
        "max_drawdown": max_drawdown_of([start] + [p["equity"] for p in points]),
        "buy_hold_max_drawdown": max_drawdown_of([start] + [p["buy_hold"] for p in points]),
        "trades_closed": len(state["trades"]),
        "fees": state["fees_paid"],
        "slippage": state["slippage_paid"],
        "position": "holding" if state["units"] > 0 else "cash",
        "steps": len(points),
    }


def load_saved_candles(state_path: Path) -> pd.DataFrame | None:
    """The candles the paper trader saved next to its account, or None if there aren't any."""
    path = candles_path(state_path)
    if not path.exists():
        return None
    candles = pd.read_csv(path)
    candles.index = pd.to_datetime(candles["timestamp"], unit="ms", utc=True).rename("time")
    return candles


def backtest_same_period(state: dict, config: dict, candles: pd.DataFrame | None = None) -> dict | None:
    """Replay the hours the paper trader ran through the backtester.

    If both engines are right they should land close together. They won't match exactly:
    the paper trader fills at the live price a few minutes after each candle closes,
    the backtester at the next candle's open.

    `candles` can be passed in (tests do); otherwise they're downloaded.
    """
    if len(state["equity"]) < 2:
        return None
    strategy = build_strategy(config["paper"]["strategy"], config)
    if repr(strategy) != state["strategy"]:
        return None
    first = pd.Timestamp(state["equity"][0]["candle"])
    last = pd.Timestamp(state["last_candle"])
    if candles is None:
        exchange, _ = connect(config["exchange"], config["fallback_exchange"], [state["symbol"]])
        step_ms = timeframe_ms(state["timeframe"])
        since_ms = int(first.timestamp() * 1000) - CANDLES_NEEDED * step_ms
        candles = fetch_candles(exchange, state["symbol"], state["timeframe"], since_ms)
        candles.index = pd.to_datetime(candles["timestamp"], unit="ms", utc=True).rename("time")
    candles = candles[candles.index <= last]
    signals = strategy.generate_signals(candles)
    window = candles.index >= first
    result = run_backtest(candles[window], signals[window], state["starting_cash"],
                          state["fee_rate"], state["slippage_rate"])
    final = float(result.equity.iloc[-1])  # includes selling at the end, after costs
    return {
        "if_sold_now": final,
        "return": final / state["starting_cash"] - 1,
        "trades": len(result.trades),
        "costs": result.fees_paid + result.slippage_paid,
    }


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def money(value: float) -> str:
    return f"{value:,.2f}"


def pct(value: float) -> str:
    if abs(value) < 0.00005:  # would round to 0.00%: don't show a sign
        return "0.00%"
    return f"{value:+.2%}".replace("-", "−")


def when(iso: str | None) -> str:
    if not iso:
        return "-"
    return pd.Timestamp(iso).strftime("%Y-%m-%d %H:%M UTC")


def delta_class(value: float) -> str:
    if math.isclose(value, 0, abs_tol=1e-9):
        return "flat"
    return "up" if value > 0 else "down"


# ---------------------------------------------------------------------------
# The page
# ---------------------------------------------------------------------------

PAGE = Template("""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Paper-trading bot: live test (no real money)</title>
<meta name="description" content="A trading bot running on paper with simulated money, measured honestly against buy-and-hold.">
<style>
:root {
  color-scheme: light;
  --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e; --muted: #6b6a66;
  --grid: #e1e0d9; --axis: #c3c2b7; --border: rgba(11,11,11,0.10);
  --series-1: #2a78d6; --series-2: #eb6834; --good: #006300; --bad: #d03b3b;
  --banner-bg: #0b0b0b; --banner-ink: #fcfcfb;
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #898781;
    --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);
    --series-1: #3987e5; --series-2: #d95926; --good: #0ca30c; --bad: #e66767;
    --banner-bg: #f0efec; --banner-ink: #0b0b0b;
  }
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif; }
.banner { background: var(--banner-bg); color: var(--banner-ink); text-align: center;
  font-weight: 600; letter-spacing: 0.04em; padding: 8px 16px; font-size: 14px; }
main { max-width: 960px; margin: 0 auto; padding: 24px 16px 64px; }
h1 { font-size: 28px; line-height: 1.2; margin: 8px 0 4px; }
h2 { font-size: 20px; margin: 40px 0 8px; }
p { margin: 0 0 12px; max-width: 68ch; }
.sub { color: var(--ink-2); margin: 0 0 24px; }
a { color: inherit; }
.card { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }
.hero { display: flex; flex-wrap: wrap; gap: 24px 48px; align-items: flex-end; }
.hero .label, .tile .label { color: var(--ink-2); font-size: 14px; }
.hero .value { font-size: 48px; font-weight: 600; line-height: 1.1; }
.hero .compare { font-size: 24px; font-weight: 600; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; margin-top: 12px; }
.tile .value { font-size: 22px; font-weight: 600; }
.up { color: var(--good); } .down { color: var(--bad); } .flat { color: var(--ink-2); }
.key { display: inline-block; width: 16px; height: 2px; vertical-align: middle; margin-right: 6px; }
.key.s1 { background: var(--series-1); } .key.s2 { background: var(--series-2); }
.chart { height: 320px; }
.empty { color: var(--ink-2); padding: 40px 0; text-align: center; }
.table-wrap { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
th, td { text-align: left; padding: 8px 12px 8px 0; border-bottom: 1px solid var(--grid); vertical-align: top; }
th { color: var(--ink-2); font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.action { font-weight: 600; }
details { margin-top: 12px; } summary { cursor: pointer; color: var(--ink-2); }
summary:focus-visible, a:focus-visible { outline: 2px solid var(--series-1); outline-offset: 2px; }
.muted { color: var(--muted); font-size: 14px; }
</style>
</head>
<body>
<div class="banner">PAPER TRADING &middot; SIMULATED MONEY &middot; NO REAL ORDERS</div>
<main>
<h1>Trading bot: live paper test</h1>
<p class="sub">$strategy on $symbol, $timeframe candles. Started $started with $start_cash of simulated cash.
Last updated $updated.</p>

<section class="card" aria-label="Headline numbers">
  <div class="hero">
    <div><div class="label"><span class="key s1"></span>Paper account</div>
      <div class="value">$equity</div>
      <div class="$return_class">$return_text since start</div></div>
    <div><div class="label"><span class="key s2"></span>Buy-and-hold, same start</div>
      <div class="compare">$bh_equity</div>
      <div class="$bh_class">$bh_return_text</div></div>
  </div>
</section>
<div class="tiles">
  <div class="card tile"><div class="label">Ahead of buy-and-hold by</div><div class="value $diff_class">$diff_text</div></div>
  <div class="card tile"><div class="label">Worst drawdown</div><div class="value">$max_dd</div></div>
  <div class="card tile"><div class="label">Trades closed</div><div class="value">$trades</div></div>
  <div class="card tile"><div class="label">Fees + slippage paid</div><div class="value">$costs</div></div>
  <div class="card tile"><div class="label">Now</div><div class="value">$position</div></div>
</div>

<h2>Equity vs buy-and-hold</h2>
<p class="muted">Account value after each hourly step, at the latest price. Hover for exact values.</p>
<div class="card"><div id="equity-chart" class="chart" role="img" aria-label="Line chart of the paper account and buy-and-hold over time"></div></div>

<h2>Drawdown</h2>
<p class="muted">How far each line sits below its own best value so far.</p>
<div class="card"><div id="drawdown-chart" class="chart" role="img" aria-label="Line chart of drawdown for the paper account and buy-and-hold"></div></div>
<details><summary>Show the chart data as a table</summary>
<div class="table-wrap"><table>
<thead><tr><th>Candle</th><th class="num">Price</th><th class="num">Paper account</th><th class="num">Buy-and-hold</th><th>Position</th></tr></thead>
<tbody>$equity_rows</tbody></table></div></details>

<h2>Does the live simulation match the backtest?</h2>
<p>The same strategy, run through the backtester over exactly the hours the paper trader has run.
They should land close together, not identical: the paper trader fills at the live price a few minutes
after each candle closes, the backtester at the next candle's open. Both are valued as if everything
were sold now, after costs.</p>
<div class="card table-wrap">$comparison</div>

<h2>Trades</h2>
<div class="card table-wrap">$trades_table</div>

<h2>Recent decisions</h2>
<p class="muted">Every run is logged with its reason, including the runs where it did nothing.</p>
<div class="card table-wrap"><table>
<thead><tr><th>Run (UTC)</th><th>Action</th><th>Reason</th></tr></thead>
<tbody>$decision_rows</tbody></table></div>

<h2>How to read this honestly</h2>
<p>This is a learning project. No real money is involved and no exchange account exists: the bot reads
public prices and changes numbers in a file. Every simulated trade pays a 0.1% fee and 0.05% slippage
each way.</p>
<p>Before going live on paper, the strategies were tested on three years of history with a held-out
final 30%. None showed a real edge over buy-and-hold after costs, and this strategy in particular
lost money in that test. It runs here to test the machinery and to see how live results compare with
the backtest, not because it's expected to win.$repo_link</p>
<p class="muted">Page built $generated. Data: $source public market data.</p>
</main>
<script type="application/json" id="report-data">$data_json</script>
<script src="$plotly_js" defer></script>
<script>
window.addEventListener("load", function () {
  var data = JSON.parse(document.getElementById("report-data").textContent);
  var root = document.documentElement;
  function token(name) { return getComputedStyle(root).getPropertyValue(name).trim(); }
  function fmt(v) { return v.toLocaleString("en-US", {maximumFractionDigits: 0}); }

  function layout(yTitle, yFormat, annotations) {
    return {
      paper_bgcolor: token("--surface"), plot_bgcolor: token("--surface"),
      font: {family: "system-ui, -apple-system, Segoe UI, sans-serif", size: 12, color: token("--ink-2")},
      margin: {l: 64, r: wide() ? 128 : 16, t: 8, b: 40},
      hovermode: "x unified",
      hoverlabel: {bgcolor: token("--surface"), bordercolor: token("--border"), font: {color: token("--ink")}},
      legend: {orientation: "h", x: 0, y: 1.12, font: {color: token("--ink-2")}},
      xaxis: {showgrid: false, linecolor: token("--axis"), tickcolor: token("--axis"),
              showspikes: true, spikemode: "across", spikethickness: 1, spikecolor: token("--axis"), spikedash: "solid"},
      yaxis: {title: {text: yTitle}, gridcolor: token("--grid"), zeroline: false, tickformat: yFormat,
              linecolor: token("--axis")},
      annotations: annotations
    };
  }

  function line(name, x, y, color, hoverFormat) {
    return {type: "scatter", mode: "lines", name: name, x: x, y: y,
            line: {color: color, width: 2}, hovertemplate: name + ": %{y:" + hoverFormat + "}<extra></extra>"};
  }

  function wide() { return document.getElementById("equity-chart").clientWidth >= 520; }

  function endLabels(x, series) {
    // Direct labels just right of the plot, level with each line's last value. Skipped on
    // narrow screens (the legend names the lines) and when the lines end too close together.
    if (!wide()) return [];
    var all = series[0].y.concat(series[1].y);
    var span = Math.max.apply(null, all) - Math.min.apply(null, all) || 1;
    var a = series[0].y[series[0].y.length - 1], b = series[1].y[series[1].y.length - 1];
    if (Math.abs(a - b) / span < 0.08) return [];
    return series.map(function (s) {
      var v = s.y[s.y.length - 1];
      return {xref: "paper", x: 1, y: v, xanchor: "left", xshift: 6, showarrow: false,
              text: s.label + " " + s.format(v), font: {color: token("--ink-2"), size: 12}};
    });
  }

  function draw() {
    var x = data.times;
    if (x.length < 2 || !window.Plotly) {
      ["equity-chart", "drawdown-chart"].forEach(function (id) {
        document.getElementById(id).innerHTML = '<div class="empty">The chart appears after the second hourly step.</div>';
      });
      return;
    }
    var s1 = token("--series-1"), s2 = token("--series-2"), config = {displayModeBar: false, responsive: true};
    var equity = [
      {y: data.equity, label: "Paper", format: fmt},
      {y: data.buy_hold, label: "Buy-and-hold", format: fmt}
    ];
    Plotly.react("equity-chart", [
      line("Paper account", x, data.equity, s1, ",.2f"),
      line("Buy-and-hold", x, data.buy_hold, s2, ",.2f")
    ], layout("Value", ",.0f", endLabels(x, equity)), config);

    var pctFmt = function (v) { return (v * 100).toFixed(1) + "%"; };
    var drawdown = [
      {y: data.equity_dd, label: "Paper", format: pctFmt},
      {y: data.buy_hold_dd, label: "Buy-and-hold", format: pctFmt}
    ];
    var ddLayout = layout("Below peak", ".0%", endLabels(x, drawdown));
    ddLayout.yaxis.rangemode = "nonpositive";
    Plotly.react("drawdown-chart", [
      line("Paper account", x, data.equity_dd, s1, ".2%"),
      line("Buy-and-hold", x, data.buy_hold_dd, s2, ".2%")
    ], ddLayout, config);
  }
  draw();
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", draw);
  var resizeTimer;
  window.addEventListener("resize", function () { clearTimeout(resizeTimer); resizeTimer = setTimeout(draw, 200); });
});
</script>
</body>
</html>
""")


def comparison_table(summary: dict, backtest: dict | None) -> str:
    if backtest is None:
        return '<p class="empty">Available once the paper trader has run for at least two hours.</p>'
    gap = summary["if_sold_now"] / backtest["if_sold_now"] - 1
    rows = [
        ["Paper trader (live)", money(summary["if_sold_now"]), pct(summary["if_sold_now"] / summary["starting_cash"] - 1),
         str(summary["trades_closed"]), money(summary["fees"] + summary["slippage"])],
        ["Backtester, same hours", money(backtest["if_sold_now"]), pct(backtest["return"]),
         str(backtest["trades"]), money(backtest["costs"])],
    ]
    body = "\n".join(
        f'<tr><td>{r[0]}</td><td class="num">{r[1]}</td><td class="num">{r[2]}</td>'
        f'<td class="num">{r[3]}</td><td class="num">{r[4]}</td></tr>' for r in rows)
    return (
        '<table><thead><tr><th></th><th class="num">Value if sold now</th><th class="num">Return</th>'
        '<th class="num">Trades closed</th><th class="num">Costs</th></tr></thead>'
        f"<tbody>{body}</tbody></table>"
        f'<p class="muted">Gap between the two: {pct(gap)}.</p>'
    )


def trades_table(state: dict) -> str:
    if not state["trades"]:
        return '<p class="empty">No completed trades yet.</p>'
    rows = []
    for trade in reversed(state["trades"]):
        result = trade["cash_out"] / trade["cash_in"] - 1
        rows.append(
            f'<tr><td>{when(trade["entry_time"])}</td><td class="num">{money(trade["entry_price"])}</td>'
            f'<td>{when(trade["exit_time"])}</td><td class="num">{money(trade["exit_price"])}</td>'
            f'<td class="num {delta_class(result)}">{pct(result)}</td><td class="num">{money(trade["fee"])}</td></tr>')
    return ('<table><thead><tr><th>Bought (UTC)</th><th class="num">Price</th><th>Sold (UTC)</th>'
            '<th class="num">Price</th><th class="num">Result after costs</th><th class="num">Fees</th></tr></thead>'
            f"<tbody>{''.join(rows)}</tbody></table>")


def chart_data(state: dict) -> dict:
    points = state["equity"]
    start = state["starting_cash"]
    equity = [p["equity"] for p in points]
    buy_hold = [p["buy_hold"] for p in points]

    def drawdown(values: list[float]) -> list[float]:
        series = pd.Series([start] + values, dtype=float)
        return [round(v, 6) for v in (series / series.cummax() - 1).tolist()[1:]]

    return {
        "times": [p["candle"] for p in points],
        "equity": [round(v, 2) for v in equity],
        "buy_hold": [round(v, 2) for v in buy_hold],
        "equity_dd": drawdown(equity),
        "buy_hold_dd": drawdown(buy_hold),
    }


def build_page(state: dict, backtest: dict | None, repo_url: str | None = None,
               generated: str | None = None, source: str = "Binance") -> str:
    summary = summarize_account(state)
    generated = generated or datetime.now(timezone.utc).isoformat(timespec="seconds")
    diff = summary["return"] - summary["buy_hold_return"]
    position = "Holding" if summary["position"] == "holding" else "In cash"

    # Table view of the charts: one row per day (the last hourly point of each day).
    daily = {}
    for point in state["equity"]:
        daily[point["candle"][:10]] = point
    equity_rows = "\n".join(
        f'<tr><td>{when(p["candle"])}</td><td class="num">{money(p["price"])}</td>'
        f'<td class="num">{money(p["equity"])}</td><td class="num">{money(p["buy_hold"])}</td>'
        f'<td>{"holding" if p["position"] else "cash"}</td></tr>'
        for p in reversed(list(daily.values())))

    decision_rows = "\n".join(
        f'<tr><td>{when(d["run_at"])}</td><td class="action">{html.escape(d["action"])}</td>'
        f'<td>{html.escape(d["reason"])}</td></tr>'
        for d in reversed(state["decisions"][-24:]))

    repo_link = (f' The code, tests and full testing write-up are on '
                 f'<a href="{html.escape(repo_url)}">GitHub</a>.') if repo_url else ""

    # "</" inside the JSON would end the <script> tag early, so escape it.
    data_json = json.dumps(chart_data(state)).replace("</", "<\\/")

    return PAGE.substitute(
        strategy=html.escape(summary["strategy"]),
        symbol=html.escape(summary["symbol"]),
        timeframe=html.escape(summary["timeframe"]),
        started=when(summary["started"]),
        start_cash=money(summary["starting_cash"]),
        updated=when(state["decisions"][-1]["run_at"]) if state["decisions"] else "never",
        equity=money(summary["equity"]),
        return_text=pct(summary["return"]),
        return_class=delta_class(summary["return"]),
        bh_equity=money(summary["buy_hold_equity"]),
        bh_return_text=pct(summary["buy_hold_return"]),
        bh_class=delta_class(summary["buy_hold_return"]),
        diff_text=pct(diff).replace("%", " pts"),  # percentage points
        diff_class=delta_class(diff),
        max_dd=f"{summary['max_drawdown']:.1%}".replace("-", "−"),
        trades=summary["trades_closed"],
        costs=money(summary["fees"] + summary["slippage"]),
        position=position,
        equity_rows=equity_rows,
        comparison=comparison_table(summary, backtest),
        trades_table=trades_table(state),
        decision_rows=decision_rows,
        repo_link=repo_link,
        generated=when(generated),
        source=html.escape(source),
        data_json=data_json,
        plotly_js=PLOTLY_JS,
    )


def build_summary(state: dict, backtest: dict | None, generated: str) -> dict:
    return {"generated": generated, "paper_trading_only": True,
            **summarize_account(state), "backtest_same_period": backtest}


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="Build the paper-trading dashboard.")
    parser.add_argument("--state", type=Path, default=STATE_PATH)
    parser.add_argument("--out", type=Path, default=SITE_DIR)
    args = parser.parse_args()

    config = load_config()
    if not args.state.exists():
        raise SystemExit(f"No paper account at {args.state}. Run: python -m bot.paper")
    state = json.loads(args.state.read_text())

    try:
        backtest = backtest_same_period(state, config, load_saved_candles(args.state))
    except Exception as error:  # the page must still build if the exchange is unreachable
        print(f"Backtest comparison skipped: {error}")
        backtest = None

    sources = {d.get("exchange") for d in state["decisions"] if d.get("exchange")}
    source = ", ".join(sorted(sources)).title() or "exchange"
    generated = datetime.now(timezone.utc).isoformat(timespec="seconds")
    repo_url = (config.get("report") or {}).get("repo_url")

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "index.html").write_text(build_page(state, backtest, repo_url, generated, source), encoding="utf-8")
    (args.out / "summary.json").write_text(json.dumps(build_summary(state, backtest, generated), indent=2))
    print(f"Wrote {args.out / 'index.html'} and summary.json")


if __name__ == "__main__":
    main()
