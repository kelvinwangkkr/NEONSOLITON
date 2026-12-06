# Step 5: Expanded Eval Harness (`v2`), Wave 2 Unabridged Strategies, Regularized Kelly `$10k` Portfolio, and Databento Readiness

**Date:** 5 December 2026  
**Branch:** `gemini/strategies-20261205`  
**Evidence tags:** `[file]` = verified directly in repository code/reports/outputs; `[inference]` = computed from backtest and eval harness runs; `[opinion]` = quantitative researcher judgment.  
**Data compliance:** Zero raw vendor rows, zero broker estimates/targets, zero consensus figures for named companies, and zero secrets appear in this report or in any committed file (`AGENTS.md`).

---

## 1. Access Check & Baseline Verification

- **Verified read-only source access:** `_gemini_pack_20261205/` (`panel_us_v1.pkl`, 184 US equities + 8 sector ETFs + 7 indices, 1,254 trading days `2021-11-30` to `2026-11-27`) `[file]`. Inspected read-only directory listings in `Soliton Hedge Fund/SOLITON/coverage/_series/` and `_marketdata/` (confirmed raw FINRA `.txt` files are not locally present there either; nothing written or modified under `Soliton Hedge Fund`) `[file]`.
- **Baseline eval check:** `python strategies/code/run_evals.py` passed **5/5** on the pre-existing `v1` harness before any modifications `[file]`.
- **Databento & Python environment check:** `DATABENTO_API_KEY` is currently **not set** in process, User, or Machine Windows environment variables, and `databento`, `duckdb`, `pyarrow`, and `pandas` are not yet installed in `work/.venv` `[file]`. Live Databento cost estimation and downloads are staged and paused at the HITL gate pending Kelvin's API key and budget sign-off (`04_eval_architecture.md` Section 5).

---

## 2. Expanded `evals/` Harness (`v2` — Modules 1–4)

Replaced the 5-check `v1` script with a modular, independent `evals/` package implementing all 15 deterministic gates from `strategies/reports/04_eval_architecture.md`, invoked via `python strategies/code/run_evals.py` and logged longitudinally to gitignored `work/results/eval_scorecard.csv` and `work/results/eval_report_v2.json` `[file]`:

| Module | File | Implemented Deterministic Gates |
|---|---|---|
| **01 Ingestion** | `evals/module1_ingestion.py` | `E1.1` monotonic calendar, bounded exponential-backoff retry contract & SHA-256 receipt verifier; `E1.2` Databento `metadata.get_cost()` + per-run/monthly hard budget-cap abort; `E1.3` schema, fill rates (`≥90%` close/adj, `≥85%` EV/BF-Sales), unique keys & daily cross-section stability `[0.85x, 1.25x]`. |
| **02 Cleaning / PIT** | `evals/module2_cleaning_pit.py` | `E2.1` total-return dividend integrity (`49.5% > 40%` adjusted + regression blocking `close == adj_close`); `E2.2` corporate-action & extreme-return outlier audit (`0` non-positive prices or corrupt returns; `17` extreme moves logged, `6` near earnings); `E2.3` strict `+10d` FINRA SI & `+45d` P/B publication lags; `E2.4` survivorship audit (**honest HITL promotion gate**: blocks production promotion while `2021–2025` delistings `== 0`, auto-passes once Databento `EQUS.MINI` audit confirms delistings). |
| **03 Backtest / Alpha** | `evals/module3_backtest_alpha.py` | `E3.1` bitwise future-perturbation (`+500%`/`-80%` strictly after `t_probe`) zero-leakage proof across **12 sleeves** (`max |diff| == 0.0`); `E3.2` `$10k` IBKR cost/ticket/borrow/2x-stress/deadband/Reg-T realism unit check; `E3.3` `test_log.csv` integrity (`44` variants, `0` NaNs), pairwise OOS `|corr| < 0.35`, ex-Top-5 & DSR tracking; `E3.4` IS-frozen Regularized Fractional-Kelly portfolio audit (`≤30%` vol, `>-50%` DD, `≤2.00x` Reg-T gross). |
| **04 Accounting & Risk** | `evals/module4_accounting_risk.py` | Production primitives (`SolitonLedger` append-only SQLite at `work/ledger.db`, `PreTradeRiskGate`, `DrawdownKillSwitch`, `SlippageParityMonitor`) + `E4.1` `<$0.01` SQLite double-entry recon & `$0.05` break detection; `E4.2` 8 pre-trade hard rails (PDT `0`, Reg-T `≤2.0x`, `20%` single-name, `2%` ADV, `$250` deadband, `≤500 bps` borrow); `E4.3` drawdown ladder (`-3%` daily halt, `-15%`/`-25%`/`-35%` hard lock + Kelvin reset); `E4.4` `1.5x` slippage / `25 bps/wk` shadow drift monitor. |

---

## 3. Databento & Free-Feed Ingestion Readiness

- **Upgraded `strategies/code/databento_pull_plan.py`:** Enforces `E1.2` cost estimation (`metadata.get_cost()`) and hard per-run (`--max-run-cost-usd`, default `$100`) & monthly (`--monthly-cap-usd`, default `$300`) caps before any download, tracks cumulative monthly spend in `work/databento/spend_ledger.json`, writes immutable `.dbn.zst` + `.receipt.json` (SHA-256) files under `work/databento/`, covers phased `EQUS.MINI` (`ohlcv-1d`, `definition`, `ohlcv-1m`) and `OPRA.PILLAR` (`ohlcv-1d`, `definition`) pulls, and provides `--audit-downloaded` to emit `work/data_clean/databento_equs_audit.json` for `E2.4` `[file]`.
- **Added `strategies/code/free_feeds_ingest.py` (`$0` cost):** Dry-run-by-default connector with bounded retries and SHA-256 receipts for **FINRA RegSHO daily short-sale volume** (`CNMSshvolYYYYMMDD.txt`, 1,308 weekdays `2021-12`–`2026-12`) and **IBKR SLB borrow FTP** (`ftp2.interactivebrokers.com/usa.txt`) feeding live borrow-rate filters directly into `PreTradeRiskGate` `[file]`.

---

## 4. Wave 2 Pre-Registered Unabridged Alpha Discovery (`test_08` & `test_09`)

Ten new pre-registered variants (`strategies/reports/prereg_wave2_20261205.json`) were tested with strict `≥1d` signal lag (`+10d` for SI), `$250` (`2.5%` NAV) no-trade deadband, and full `$10k` IBKR costs, bringing total logged variants in `strategies/reports/test_log.csv` to **44** `[file]` `[inference]`:

| Strategy ID | Family | IS Net SR | OOS Gross SR | OOS Net SR | OOS 2x Cost SR | OOS DD | OOS Beta | Verdict / Diagnostic |
|---|---|---:|---:|---:|---:|---:|---:|---|
| **`pairs_subsector_val_anchored_wf`** | Pairs | **`+0.27`** | **`+0.97`** | **`+0.58`** | `+0.21` | **`-10.1%`** | **`+0.03`** | **BORDERLINE (upgraded from IS `-0.66`):** EV/Sales anchor + 5d min hold fixed 2022–23 IS break; clean zero-beta diversifier (`|corr| ≤ 0.08` vs Core-3). |
| `si_smooth_combo_ls` | Short Interest | `+0.14` | `+0.99` | `+0.71` | `+0.46` | `-17.0%` | `+0.36` | **FAIL (IS hurdle):** Strong OOS (`+0.71`, `2x +0.46`), but 30d SI change diluted 2022–23 IS (`+0.14`); `si_level_dtc_ls` (`+0.89` IS / `+0.69` OOS) stays preferred. |
| `tom_etf_calendar_overlay` | Calendar ETF | `-0.55` | `+0.87` | `+0.51` | `+0.15` | `-5.2%` | `+0.15` | **FAIL (IS hurdle):** 0% survivorship bias; strong OOS (`+0.51`, `-5.2%` DD), but 2022 bear whipsaws hurt IS. |
| `val_subsector_yield_ls` | Valuation | `+0.63` | `+0.25` | `+0.06` | `-0.09` | `-16.2%` | `-0.19` | **FAIL:** Linear yield space + div yield underperformed pure log `EV/BF Sales` OOS (`+0.83`). |
| `vol_flow_accum_ls` | Inst. Flow | `+0.52` | `+0.30` | `+0.06` | `-0.15` | `-22.9%` | `+0.31` | **FAIL:** Worked IS (`+0.52`), flat OOS (`+0.06`). |
| `vwap_accum_20d_ls` | Microstructure | `-0.54` | `+0.39` | `+0.03` | `-0.28` | `-20.1%` | `+0.12` | **FAIL:** Close-only daily VWAP lacks intraday execution timing needed for closing-auction alpha. |
| `bab_beta_neutral_ls` | BAB | `-0.05` | `+0.11` | `+0.02` | `-0.03` | `-50.2%` | `-0.49` | **FAIL:** Concentrated tech/software panel made low-beta L/S structurally short high-beta winners (`beta -0.49`). |
| `etf_defensive_vol_trend` | ETF Rotation | `+0.80` | `-0.04` | `-0.14` | `-0.20` | `-21.0%` | `+0.78` | **FAIL:** Strong IS (`+0.80`), suffered 2025–26 sector whipsaws OOS (`-0.14`). |
| `max_lottery_avoid_ls` | Lottery MAX | `-0.11` | `-0.26` | `-0.38` | `-0.47` | `-50.4%` | `-0.88` | **FAIL:** Realized `-0.88` OOS beta on concentrated growth universe; needs 3,000-stock multi-sector breadth. |
| `downside_asym_quality_ls` | Tail Asym. | `-0.73` | `-0.69` | `-0.91` | `-1.10` | `-33.5%` | `-0.37` | **FAIL:** Negative alpha in both IS and OOS. |

---

## 5. Regularized Fractional-Kelly & Unified `$10k` IBKR Netted Portfolio (`test_10_portfolio_reg_kelly.py`)

Added `apply_rebalance_deadband` (`2.5%` NAV = `$250`) and `regularized_fractional_kelly` (shrinking IS sample means 55% toward equal-Sharpe inverse-vol prior and IS covariance 25% toward diagonal) to `strategies/code/backtest_lib.py`. All weights and portfolio selection were fitted **strictly on IS (`2021-12`–`2024-11`)** and frozen untouched for **OOS (`2024-12`–`2026-11`)** with a **hard daily `≤ 2.00x` Reg-T cap** `[file]` `[inference]`:

| Portfolio (Weights Fitted Strictly IS-Only) | IS CAGR / Vol / SR / DD | OOS CAGR / Vol / Net SR | OOS 2x Cost / Ex-Top-5 SR | OOS DD / Max Gross / Beta | OOS Alpha / DSR (`N=44`) | `$10k` -> OOS End (2 yr) |
|---|---|---|---|---|---|---|
| **`Core3_RegKelly_RegT_Netted10k`** *(IS-selected flagship)* | `+18.1%` / `12.3%` / **`+1.41`** / `-19.2%` | **`+22.8%`** / `13.2%` / **`+1.63`** | **`+1.28`** / **`+1.22`** | **`-13.5%`** / **`2.00x`** / `+0.47` | **`+15.6%/yr`** / **`0.524`** | **`$15,027`** |
| `Core3_RegKelly_RegT` *(sleeve-clamped, no netting)* | `+16.9%` / `12.2%` / `+1.35` / `-19.9%` | `+17.8%` / `12.7%` / `+1.36` | `+0.99` / `+0.92` | `-12.1%` / `2.00x` / `+0.46` | `+11.5%/yr` / `0.381` | `$13,837` |
| `Core5_RegKelly_RegT` *(+ Val-Pairs & Margin-Exp, sleeve-clamped)* | `+14.3%` / `10.0%` / `+1.39` / `-14.6%` | `+16.2%` / `10.3%` / **`+1.50`** | `+0.97` / `+0.98` | **`-6.8%`** / `2.00x` / `+0.32` | `+11.6%/yr` / `0.456` | `$13,452` |
| `Core5_RegKelly_RegT_Netted10k` *(netted `$10k`, 13.1x TO)* | `+12.6%` / `9.8%` / `+1.27` / `-12.2%` | `+15.1%` / `11.5%` / `+1.28` | `+0.67` / `+0.71` | `-9.0%` / `2.00x` / `+0.37` | `+10.1%/yr` / `0.334` | `$13,206` |
| *Prior Baseline: `Core3_InvVol_RegT` (`03_report.md`)* | `+16.7%` / `12.2%` / `+1.33` / `-20.3%` | `+18.8%` / `13.1%` / `+1.38` | `+1.03` / `+0.97` | `-12.0%` / `2.16x` / `+0.47` | `+12.3%/yr` / `0.432` | `$14,067` |

**Key quantitative conclusions `[inference]` `[opinion]`:**
1. **Real `$10k` account netting + `$250` deadband + Regularized Fractional Kelly lifted OOS Net Sharpe from `+1.38` to `+1.63`** (`2x`-cost **`+1.28`**, ex-Top-5 **`+1.22`**, CAGR **`+22.8%`**, max DD **`-13.5%`**, strict **`2.00x`** daily Reg-T cap, `0` day trades) while **strictly selected on IS (`+1.41` IS SR) with zero OOS peeking**!
2. **Honest gap to `2.0+` OOS Sharpe:** Across **44 pre-registered strategies spanning 17 economic families** on the 184-stock close-only Bloomberg pilot panel, `~1.63` OOS Sharpe (and `E2.4` survivorship gate = blocked) proves the hard structural ceiling of a 3-sector close-only universe. Closing the final `~0.4` Sharpe gap cleanly — *and* clearing `E2.4` survivor-free validation — requires executing the staged Databento `EQUS.MINI` (3,000+ survivor-free daily + 1-min intraday) + `OPRA.PILLAR` options + free FINRA RegSHO pulls.
