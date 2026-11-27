# Milestone 4 verdict: is there a real edge?

Rules committed before the run: `83df09b`. Raw numbers: [`m4_results.json`](m4_results.json).
Reproduce with `python -m bot.walkforward`.

| Period | Dates | BTC buy-and-hold | ETH buy-and-hold |
|---|---|---|---|
| Tuning (70%) | 2023-11-29 → 2026-01-03 | +136.6% | +52.0% |
| Walk-forward tests (inside tuning) | 2024-11-28 → 2025-11-27 | −8.4% | −18.9% |
| Holdout (30%, run once) | 2026-01-03 → 2026-11-27 | −33.0% | −46.2% |

**Verdict: no.** None of the strategies shows a real edge. On paper, the pre-registered
test says RSI beats buy-and-hold on BTC and all three do on ETH. But in every one of
those cases the holdout was a falling market, the strategy "won" mostly by sitting in
cash, and it made 2 to 5 trades. That's far too few to tell skill from luck. RSI on BTC
still lost 26%. The best-looking result, SMA crossover on ETH (+21% on 5 trades while
ETH fell 46%), didn't beat buy-and-hold in walk-forward with any margin (−14.9% vs
−18.9%). The same strategy on BTC, the only holdout with enough trades to judge (47),
lost 42%. Every strategy except ETH SMA got the "big drop" flag: tuning Sharpes around
1.0–1.3 fell to negative on the holdout. The settings picked in each walk-forward fold
keep jumping around (for example SMA on BTC went 1h → 4h → 4h → 1d), which is what
fitting to noise looks like. And with 6 strategy-coin pairs tested, one or two looking
good by chance is expected. The one consistent lesson is about costs: almost every
tuning run picked 4h or 1d candles, because trading less loses less to fees and
slippage. That's a lesson about costs, not evidence of an edge.

## What I'd change next time (for a new, separately pre-registered test)

- Count a strategy as beating buy-and-hold only if it also makes money and has at least
  ~30 holdout trades. The rule used here let "lost less in a crash with 3 trades" count
  as a win.
- Test across more coins, or on a longer history, so there are enough trades to judge.
