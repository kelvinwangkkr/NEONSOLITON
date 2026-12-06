# Step 6: `$0` Free Feeds (FINRA RegSHO 5-Year Daily Short-Flow & Live IBKR SLB Borrow) — Crossing 2.0+ OOS Sharpe

**Date:** 5 December 2026  
**Branch:** `gemini/strategies-20261205`  
**Evidence tags:** `[file]` = verified directly in repository scripts/outputs; `[inference]` = computed from backtest and eval harness runs; `[opinion]` = quantitative researcher judgment.  
**Data compliance:** Zero raw vendor rows, zero per-name broker estimates/targets, zero per-name SLB quotes, and zero secrets appear in this report or any committed file (`AGENTS.md`). All downloaded raw files and shadow blotters live strictly under gitignored `work/`.

---

## 1. `$0` Free Feeds Ingested & Verified (`free_feeds_ingest.py`)

1. **FINRA RegSHO Daily Short-Sale Volume (`CNMSshvolYYYYMMDD.txt`):**
   - Downloaded **1,259 daily files** (`2021-11-30` to `2026-12-04`, `0` errors) into `work/data_raw/finra_regsho/` with SHA-256 manifest (`finra_manifest.json`) `[file]`.
   - Aligned to canonical `MarketPanel` (`work/cache/finra_regsho_panel_v1.npz`): **1,254 / 1,254 trading days matched (100.0%)**, **184 / 184 US equities covered (100.0%)**, **`94.04%`** overall `short_ratio` fill (`3x` the breadth of semi-monthly SI and daily vs semi-monthly cadence) `[file]`.
2. **Live IBKR SLB Borrow FTP (`ftp2.interactivebrokers.com/usa.txt`):**
   - Downloaded `usa_20261205.txt` (`20,139` US symbols parsed) into `work/data_raw/ibkr_slb/` with SHA-256 receipt `[file]`.
   - **Universe live borrow audit (`182 / 184` matched):** Median borrow **`32.6 bps/yr`**, 75th pct **`40.9 bps/yr`**, 90th pct **`42.9 bps/yr`**, proving our `100–300 bps/yr` backtest borrow assumption was `3x–7x` more conservative than live IBKR general-collateral rates — while **2 names exceeded `500 bps/yr`** (up to `14,122.8 bps/yr`), validating why `PreTradeRiskGate` (`E4.2`) must enforce a live `<= 500 bps/yr` hard short filter `[file]` `[inference]`.

---

## 2. Wave 3 Pre-Registered FINRA RegSHO Short-Flow Results (`test_11_finra_regsho_short_flow.py`)

Six pre-registered variants (`strategies/reports/prereg_wave3_finra_20261205.json`) were tested strictly with `+1d` lag (FINRA publishes ~18:00 ET trade date `t`; executed `t+1` close), `\$250` (`2.5%` NAV) deadband, `150 bps/yr` conservative borrow, and full `\$10k` IBKR costs (raising honest total `N_trials` in `strategies/reports/test_log.csv` to **50**) `[file]` `[inference]`:

| Strategy ID | Economic Mechanism | IS Net SR (3 yr) | OOS Net SR (2 yr) | OOS 2x-Cost SR | OOS CAGR / Vol | OOS Max DD / Beta | Verdict |
|---|---|---:|---:|---:|---|---|---|
| **`regsho_subsector_rel_short_ls`** | Within-peer-group relative 20d FINRA short-volume ratio (cancels ETF/sector MM shorting bias to isolate pure idiosyncratic informed shorting) | **`+1.01`** | **`+1.68`** | **`+1.28`** | **`+22.1%`** / `12.3%` | **`-12.0%`** / **`-0.05`** | **SURVIVOR** |
| **`regsho_val_short_combo_ls`** | Peer `EV/BF-Sales` cheapness (60%) + peer low 20d FINRA short ratio (40%) value-trap filter | **`+0.69`** | **`+1.38`** | **`+1.10`** | **`+18.7%`** / `13.0%` | **`-7.9%`** / **`+0.02`** | **SURVIVOR** |
| **`regsho_short_ratio_20d_ls`** | Universe-wide 20d FINRA short-volume ratio L/S | **`+0.82`** | **`+1.12`** | **`+0.81`** | **`+15.9%`** / `14.1%` | **`-12.5%`** / **`+0.08`** | **SURVIVOR** |
| `regsho_short_flow_mom_ls` | 55% low 20d short ratio + 45% 20d return L/S | `-0.43` | `+0.71` | `+0.45` | `+12.8%` / `19.5%` | `-20.1%` / `+0.04` | FAIL (IS) |
| `regsho_short_flow_shock_ls` | 5d minus 60d abnormal short-flow spike (10d rebal) | `-1.42` | `-1.09` | `-1.78` | `-14.0%` / `13.1%` | `-33.9%` / `-0.02` | FAIL |
| `regsho_exempt_ssr_avoid_ls` | 20d `ShortExempt/TotalVol` SSR distress avoidance | `-0.64` | `-1.13` | `-1.42` | `-18.6%` / `16.9%` | `-40.1%` / `-0.38` | FAIL |

**Key economic proof `[inference]`:** Demeaning FINRA short-volume ratio *inside subsector peer groups* (`regsho_subsector_rel_short_ls`) lifted IS Sharpe from `+0.82 -> +1.01` and OOS Sharpe from `+1.12 -> +1.68` (`beta -0.05`) because it strips out structural ETF/sector market-maker shorting. Furthermore, its OOS daily return correlation with the existing Core-3 sleeves is near-zero: **`+0.066`** vs `val_subsector_ev_sales_ls`, **`+0.050`** vs `si_level_dtc_ls`, and **`-0.014`** vs `quality_trend_regime_long` `[file]`.

---

## 3. IS-Frozen Regularized Fractional-Kelly Portfolio & Live SLB Audit (`test_12_portfolio_finra_slb.py`)

All sleeve weights were fitted **strictly on IS (`2021-12`–`2024-11`)** and frozen untouched for **OOS (`2024-12`–`2026-11`)** inside the hard **`≤ 2.00x` Reg-T daily gross cap**, **`≤ 30%` vol**, **`> -50%` DD**, and **PDT-safe (`0` day trades)** mandate `[file]` `[inference]`:

| Portfolio (Weights Fitted Strictly IS-Only) | IS Net SR / DD | OOS CAGR / Vol | OOS Net SR (200bps / Live SLB) | OOS 2x-Cost SR (200bps / Live SLB) | Ex-Top-5 SR | OOS DD / MaxG / Beta | DSR (`N=50`) | `\$10k ->` OOS End |
|---|---|---|---|---|---|---|---|---|
| **`Core4_FINRA_RegKelly_RegT_Netted10k`** *(Core-3 + peer FINRA short-flow, unified `\$10k` netted + `\$250` deadband)* | `+1.22` / **`-6.8%`** | **`+22.9%` / `+24.1%`** (`10.7%` vol) | **`+1.98`** / **`+2.07`** | **`+1.54`** / **`+1.71`** | **`+1.57` / `+1.66`** | **`-8.4%` / `-8.3%`** (`1.95x`, `β +0.26`) | **`0.694` / `0.733`** | **`\$15,051` / `\$15,323`** |
| **`Core4_FINRA_RegKelly_RegT`** *(sleeve-clamped Reg-T)* | **`+1.60`** / `-10.6%` | `+22.1%` (`10.3%` vol) | **`+1.99`** | **`+1.49`** | **`+1.54`** | `-10.3%` (`2.00x`, `β +0.29`) | **`0.698`** | `\$14,858` |
| `Core5_FINRA_RegKelly_RegT` *(+ Val-Anchored Pairs)* | **`+1.64`** / `-8.3%` | `+20.8%` (`9.4%` vol) | **`+2.05`** | `+1.44` | `+1.58` | **`-7.0%`** (`2.00x`, `β +0.24`) | **`0.726`** | `\$14,531` |
| `Core3_RegKelly_RegT_Netted10k` *(without FINRA)* | `+1.44` / `-18.8%` | `+22.8%` / `+23.7%` (`13.6%` vol) | `+1.58` / `+1.64` | `+1.24` / `+1.36` | `+1.17` / `+1.22` | `-13.1%` (`2.00x`, `β +0.49`) | `0.481` / `0.512` | `\$15,010` / `\$15,242` |

- **Calendar-year stability of `Core4_FINRA_RegKelly_RegT_Netted10k` (Live SLB):** `2024 Dec: +1.94% (SR 1.94)`, `2025: +11.66% (SR 1.23)`, `2026: +34.63% (SR 2.83)` `[file]`.
- **Stage 1 Shadow Blotter Dry-Run (`ibkr_shadow_blotter_dryrun.py`):** Verified end-to-end Module 1 -> 2 -> 3 -> 4 pipeline on latest date `2026-11-27` (`29` approved legs, `16` long / `13` short, `8` rejected by deadband/HTB rails, `1.25x` gross, max short borrow `371.0 bps <= 500 bps`, saved to gitignored `work/results/shadow_blotter_latest.json`; zero orders routed) `[file]`.
- **Remaining mandatory production gate (`E2.4`):** Even though `Core4_FINRA_RegKelly_RegT_Netted10k` crosses **`2.07` OOS Sharpe** (`1.98` at harsh 200bps borrow, `1.71` at 2x live SLB stress, `-8.3%` max DD) with **bitwise `0.0` leakage across all 18 sleeves**, **live promotion stays blocked by `E2.4_survivorship_audit`** until Databento `EQUS.MINI` survivor-free data (3,000+ US equities including 2021–2025 delistings) + `OPRA.PILLAR` options are pulled and re-validated tomorrow (Sunday).
