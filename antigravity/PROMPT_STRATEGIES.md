# Equity strategies from the data alone

Read `AGENTS.md` in this repository first and follow it. Work on the branch `gemini/strategies-20261205`.

## Role
A quantitative researcher. Find candidate equity trading strategies using only the data. Use no theses, memos or research notes.

## Data (in `_gemini_pack_20261205`)
- `4_market_data/<region>/<TICKER>/`: per-name files. Depending on the name: prices, consensus and consensus history, short interest, 13F holders, implied move and straddles, comps and comp prices, snapshots. Regions are North America, Europe, Asia and Other; a few names sit at the top level.
- `5_series_and_universe/_series/`: cross-section series (daily market data, EV to forward sales, ETF holdings, index membership, short-sale data, macro series).
- `5_series_and_universe/_universe/`: the coverage universe and `ticker_region_map.csv`.
- `3_names/<TICKER>/events/`: print calendars and frozen estimates, for ten names.
- Do not open `1_context/`, `2_courses/`, `6_skills_and_method/`, or the research and model folders under `3_names/`.

Send no data anywhere. Install nothing system-wide; a Python virtual environment under `work/` is fine.

## Two warnings. Check both before anything else
1. The universe is a coverage list chosen in late 2026. Names that failed or were delisted earlier are probably absent, so any backtest on it has selection bias. Measure it, or say it cannot be measured.
2. Much of the consensus and positioning history may start only in November 2026. For each dataset, say how far back it truly goes. A strategy that needs years of point-in-time consensus cannot be tested on a few weeks of it.

## Step 1: inventory
Write `strategies/reports/01_inventory.md`:
- A data dictionary: each file type, its fields, date range, frequency, number of names covered, gaps. Build it with code (`strategies/code/inventory.py`). Field names and counts may be committed; rows of data may not.
- For each dataset: point-in-time or possibly hindsight, and why.
- A table of candidate strategies, each marked testable or not, with the number of independent events or name-days available: post-earnings drift by surprise; consensus revision momentum; short-interest change and days to cover; realized move against the options-implied move at prints; valuation against subsector; 13F crowding and its changes; index additions and deletions; reversal after large moves; pairs within a subsector. Add others the data suggests.
- A short list of what is worth testing and what is not, with reasons.

**Stop point.** Commit, push the branch, summarise in fifteen lines, and wait for the go-ahead and the list of strategies to test.

## Step 2: tests, only for approved strategies
- Lagged inputs only. Enter at the next tradeable price after the signal is known.
- Include costs, slippage and borrow for shorts. State each assumption.
- Fix the in-sample and out-of-sample split (or the walk-forward scheme) before looking at any result.
- One script per test in `strategies/code/`. Per-name result tables go in `work/results/` (not committed). Keep `strategies/reports/test_log.csv`: one row per variant tried, failures too.
- For each strategy: hit rate, mean return and its spread across names, Sharpe ratio, worst drawdown, turnover, capacity judged from traded volume, and dependence on a few names or dates.
- Adjust for the number of variants tried. If a result looks too good, check for look-ahead and leakage before reporting it.

## Step 3: report
Write `strategies/reports/03_report.md`:
- Survivors, ranked: the exact rule (universe, entry, exit, sizing), the out-of-sample result with its range, the conditions under which it stops working.
- Correlations between survivors.
- Failures in one table, with the reason.
- The data that would most improve the tests, and the tests each addition would unlock.
- Not verified, and assumptions.

Every number traces to a file and a script. Every claim that a strategy works has an out-of-sample figure beside it. Commit and push the branch.
