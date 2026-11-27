# paper-data

**Paper trading only. Simulated money, no real orders.**

This branch holds data, not code. It's written by the hourly GitHub Action
(`.github/workflows/paper.yml` on `main`):

- `account/paper_account.json`: the paper account (cash, coins held, trades,
  equity history and every decision with its reason)
- `site/`: the dashboard built from it (`index.html` + `summary.json`)

The code lives on the `main` branch.
