# Agentic Platform & Post-Training Eval Architecture (`v1`)

**Date:** 5 December 2026  
**Branch:** `gemini/strategies-20261205`  
**Runnable v1 harness:** `strategies/code/run_evals.py`  
**Design Goal:** Replicate a production **Sierra / Decagon agentic engineering + post-training eval** operating loop so autonomous agents handle **90%–95%** of data ingestion, data cleaning, strategy discovery/backtesting, and accounting/reconciliation, while **Kelvin acts as the Eval Lead & Policy Owner** (owning rubrics, golden failure sets, and capital/risk gates—never manual copy-paste).

---

## 1. Core Operating Principle: Separation of Builders and Evaluators

1. **Agents build; deterministic + graded evals certify.** No agent marks its own work "production-ready." Every code change, data pull, strategy variant, and daily accounting close must pass its module's eval suite before advancing.
2. **Immutable Eval & Risk Boundary:** Builder agents (data, quant research, execution) may propose PRs to code, **never** loosen or disable tests in `evals/` or risk kill-switches without Kelvin's explicit merge.
3. **Post-Training Regression Flywheel:** Every real failure discovered in backtesting, paper trading, or human review becomes a **permanent automated regression test**. Already encoded in `strategies/code/run_evals.py`:
   - Silent 0%-fill column bug (caught on `bloomberg_daily_20261129` `ev_sales_ntm`).
   - Missing dividend adjustment bug (caught on `prices_<TKR>.csv`, where `close == adj_close` on 66/66 files).
   - Future-data leakage test (perturb all market data strictly after `t_probe` and assert weights at `<= t_probe` are bitwise identical).
   - Reg-T gross cap (`≤ 2.0x`) & PDT-safe overnight holding (`0` day trades under `\$25k`).
   - IBKR `\$10k` minimum-ticket churn (`\$0.35` min fee -> enforce `\$250` / `2.5%` NAV rebalance deadband) and double-entry NAV reconciliation (`< \$0.01`).

---

## 2. Module-by-Module Contract, Evals, and HITL Escalation Rules

### Module 1: Data Ingestion (`databento`, `FINRA RegSHO`, `IBKR SLB FTP`, `SEC EDGAR`)
- **I/O Contract:** Raw immutable files + SHA-256 receipts written to local `work/data_raw/<vendor>/<dataset>/` (never OneDrive-synced folders; never committed to Git).
- **Deterministic Evals (100% must-pass):**
  - `E1.1 Exit & Freshness:` Zero non-zero exits after bounded retry (3x exponential backoff); latest trading date matches NYSE calendar within SLA (`T+0` 18:00 ET for EOD).
  - `E1.2 Cost Guard:` Before any Databento `timeseries.get_range()`, call `metadata.get_cost()` and hard-abort if cost exceeds approved per-run / monthly budget cap.
  - `E1.3 Schema & Fill Guard:` Assert expected columns exist, zero silent `0%`-fill columns on required fields, row count within `[0.85x, 1.25x]` of trailing 20-day baseline, and zero duplicate `(symbol, timestamp)` keys.
- **Escalate to Kelvin (HITL):** Only on persistent feed outage after retries, vendor schema change, or cost-cap breach.

### Module 2: Data Cleaning & Point-in-Time (PIT) Verification
- **I/O Contract:** Cleaned, typed Parquet/DuckDB tables in `work/data_clean/` with explicit `as_of_date`, `available_at_ts` (strictly when observable!), and `delisted_flag`.
- **Deterministic Evals (100% must-pass):**
  - `E2.1 Total-Return Integrity:` Assert `adj_close != close` on known dividend-paying benchmarks/equities (blocks dividend-stripped panels like `prices_plain` from entering backtests).
  - `E2.2 Corporate-Action & Outlier Guard:` Flag any `|r_1d| > 50%` or `|r_1d| < -40%`; auto-pass only if reconciled against split/dividend/delisting record.
  - `E2.3 Publication-Lag Enforcement:` Automated check that semi-monthly SI carries `available_at >= settlement_date + 10 trading days`, earnings without BMO/AMC flags carry `available_at >= ann_date + 1 close`, and fundamentals carry exact SEC filing `datekey` (or `+45d` lag if unavailable).
  - `E2.4 Survivorship Audit:` Report delisted-ticker count and fraction of active symbols per calendar year; fail any "production validation" tag if 2021–2025 delistings == 0.
- **Escalate to Kelvin (HITL):** Only on unreconciled price jumps or missing delisting payouts.

### Module 3: Unabridged Alpha Discovery & Backtesting Swarm
- **I/O Contract:** Each candidate strategy has a pre-registered spec JSON (frozen *before* OOS run), standalone script in `strategies/code/`, full row in `strategies/reports/test_log.csv` (failures included), and per-name attribution in `work/results/`.
- **Deterministic Evals (100% must-pass):**
  - `E3.1 Bitwise Future-Perturbation Leakage Test:` Inject extreme random shocks (`+500%` / `-80%`) into all market/fundamental rows strictly after `t_probe`; re-run signal + sizing and assert `max(|W_orig[:t_probe+1] - W_perturbed[:t_probe+1]|) == 0.0`.
  - `E3.2 Cost, Borrow & \$10k Realism:` Enforce observed half-spread + impact + IBKR `\$0.35` minimum ticket fee + borrow (`100–300 bps` or live IBKR SLB rate) + margin financing (`150 bps` above `1.0x`), plus `2x`-cost stress test.
  - `E3.3 Robustness & Multiple-Testing Gate:` Require positive IS & OOS Sharpe, `2x`-cost OOS Sharpe `≥ 0.35`, positive leave-top-5-dates-out Sharpe, max OOS correlation `< 0.35` with existing live sleeves, and Deflated Sharpe Ratio (DSR) tracked over total variants `N` in `test_log.csv`.
  - `E3.4 Regularized Fractional-Kelly Sizing Check:` Sleeve weights fitted strictly IS-only (shrunk toward inverse-vol to prevent high-beta IS overfitting, as proven in `test_07_portfolio_kelly.py`), targeting `≤ 30%` vol and `≤ 2.0x` Reg-T gross.
- **Graded Evals (LLM-Judge + Kelvin Rubric, scored 0–2 each):**
  1. *Economic mechanism:* Who is forced or slow on the other side?
  2. *Failure-mode honesty:* Are exact regime/squeeze/crowding failure modes stated?
  3. *Execution feasibility at \$10k:* Position count (`10–18`), `\$250` deadband, PDT-safe (`0` day trades), liquid option/equity strikes.
- **Escalate to Kelvin (HITL):** Only when a new sleeve passes ALL deterministic + graded evals and requests promotion to **IBKR Paper Trading**.

### Module 4: Accounting, Risk & IBKR Execution (`ib_async` / IB Gateway)
- **I/O Contract:** Append-only SQLite ledger (`orders`, `fills`, `positions`, `cash_flows`, `daily_nav`, `reconciliation_runs`) outside Git (`work/ledger.db`).
- **Deterministic Evals (100% must-pass, run pre-trade and EOD):**
  - `E4.1 Double-Entry Reconciliation:` `prev_nav + realized_pnl + delta_unrealized_pnl + dividends - commissions - borrow_fees - margin_interest == ibkr_flex_nav` within `\$0.01`.
  - `E4.2 Pre-Trade Hard Risk Rails (Independent Daemon):` Reject any order violating: PDT day-trade count `> 0` (while NAV `< \$25k`), projected gross `> 2.0x` Reg-T, single-name weight `> 20%` NAV (or `> 2%` 20d ADV), trade size `< \$250` deadband (unless closing to `0`), or short borrow fee `> 500 bps/yr` (from IBKR SLB FTP).
  - `E4.3 Drawdown Kill-Switch Ladder:` Automated gross throttle: `-15%` DD -> halve gross (`≤ 1.0x`); `-25%` DD -> quarter gross (`≤ 0.5x`); `-35%` DD -> flatten all & lock trading until Kelvin reset (`-50%` ceiling never reached).
  - `E4.4 Live-vs-Backtest Slippage Parity:` Alert if rolling 20-trade realized slippage exceeds `1.5x` modeled slippage or live shadow PnL diverges from backtest replay by `> 25 bps/week`.
- **Escalate to Kelvin (HITL):** Reconciliation mismatch `> \$0.01`, rejected short locate / recall, slippage drift alert, drawdown tier trip, or Paper -> Live capital promotion.

---

## 3. Autonomy Promotion Ladder (Measured Weekly)

Track four KPIs per module in `work/results/eval_scorecard.csv`:
- **`auto_pass_rate`** (% of runs passing all evals without human intervention)
- **`escalation_rate`** (% of runs escalated to Kelvin)
- **`false_pass_rate`** (% of auto-passed runs later found defective by Kelvin or downstream reconciliation — **must stay 0.0%**)
- **`human_minutes_per_week`** (target `< 30–60 min/wk` across all 4 modules once mature)

| Stage | Authority | Promotion Criterion |
|---|---|---|
| **Stage 1: Shadow** | Runs automatically; outputs logged only, zero downstream writes or orders. | 10 consecutive clean runs with `false_pass_rate == 0%`. |
| **Stage 2: HITL-Gated** | Stages data/orders/reports; Kelvin approves via 1-line sign-off. | 20 consecutive clean runs (or 4–6 weeks IBKR Paper) with `false_pass_rate == 0%` and live-vs-backtest parity within tolerance. |
| **Stage 3: Autonomous-with-Alerts** | Executes end-to-end automatically inside hard risk rails; wakes Kelvin only on failed evals or boundary gates. | Instant demotion back to Stage 2 on any `false_pass` or reconciliation break. |

---

## 4. Multi-Agent Swarm Topology (For Fresh Chat)

```text
                       [Kelvin: Eval Lead & Capital Owner]
                                 |        ^
                     approves    |        | escalations & weekly
                    evals/promo  v        | scorecard only
                    +------------------------------------+
                    |  Independent Eval & Risk Auditor   |  <-- owns evals/ & hard rails
                    +------------------------------------+
                      ^          ^          ^          ^
             must pass|          |          |          |
        +-------------+   +------+---+  +---+------+  +------------------+
        | Data Engineer | | PIT/Clean|  | Alpha/BT |  | IBKR & Accounting|
        | (Databento,   | | Engineer |  | Swarm    |  | Engineer         |
        |  FINRA, SLB)  | | (DuckDB) |  | (Step 2) |  | (Paper -> Live)  |
        +---------------+ +----------+  +----------+  +------------------+
```

---

## 5. Next-Chat Execution Order (Once Opened)

1. Run `python strategies/code/run_evals.py` to confirm green baseline on branch `gemini/strategies-20261205`.
2. Connect `$env:DATABENTO_API_KEY`, run `python strategies/code/databento_pull_plan.py --estimate-only`, get Kelvin's budget sign-off, and ingest `EQUS.MINI` (`ohlcv-1d` full survivor-free US universe + `ohlcv-1m` intraday) and `OPRA.PILLAR` options into `work/databento/`.
3. Stand up `evals/` Module 1 & Module 2 gates on the new Databento + free FINRA RegSHO + IBKR SLB FTP feeds.
4. Run the unabridged Alpha Swarm on 3,000 survivor-free US equities + intraday + OPRA options (re-testing Core-3 at 15x breadth + overnight/intraday VWAP + opening-auction PEAD/spillover + options IV skew & earnings vol) under `E3.1`–`E3.4` to cross **2.0+ OOS Sharpe**.
5. Connect **IBKR Paper Gateway (`ib_async`)**, turn on Module 4 accounting reconciliation & hard risk rails, and run the 4–6 week Stage 2 parity check before live `$10k` deployment.
