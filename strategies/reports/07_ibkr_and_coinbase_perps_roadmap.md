# Step 7: `$10k` Concentration Findings, IBKR Paper/Live Execution Scaffold, and Coinbase US Derivatives (Perps) Roadmap

**Date:** 5 December 2026  
**Branch:** `gemini/finra-slb-20261205`  
**Evidence tags:** `[file]` = verified directly in repository scripts/outputs; `[inference]` = computed from backtest and eval harness runs; `[opinion]` = quantitative researcher judgment.

---

## 1. Pre-Registered `$10k` Concentration Experiment (`test_13_concentrated_10k.py`)

We tested pruning `Core4_FINRA_RegKelly_RegT_Netted10k` (~49 netted legs) down to Top-18 and Top-24 highest-conviction netted legs (`≤ 18%` single-name cap, `≤ 2.00x` Reg-T gross, `\$250` deadband, `0` day trades) using strictly IS-frozen sleeve weights `[file]` `[inference]`:

| Variant (`\$10k` Unified Netted + `\$250` Deadband) | Avg Active Legs | OOS Turnover | IS SR (200bps / SLB) | OOS CAGR (SLB) | OOS Net SR (200bps / SLB) | OOS 2x-Cost SR (SLB) | OOS Max DD | `\$10k ->` End (2 yr, SLB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`Core4_FINRA_RegKelly_RegT_Netted10k`** *(Full Netted)* | **`49.0`** | **`9.38x`** | **`+1.22`** / — | `+24.1%` | **`+1.98` / `+2.07`** | **`+1.71`** | **`-8.3%`** | `\$15,323` |
| `Core4_FINRA_Top24_Netted10k` *(Hard Top-24 Cutoff)* | `23.5` | `17.49x` | `+1.07` / `+1.15` | `+26.6%` | `+1.73` / `+1.79` | `+1.41` | `-18.6%` | `\$15,964` |
| `Core4_FINRA_Top18_Netted10k` *(Hard Top-18 Cutoff)* | `17.6` | `17.72x` | `+0.90` / `+0.96` | **`+27.1%`** | `+1.69` / `+1.74` | `+1.40` | `-18.3%` | **`\$16,080`** |

**Conclusion `[inference]`:** Hard Top-K truncation lifted raw CAGR (`+27.1%`), **but** nearly doubled turnover (`9.38x -> 17.72x` due to border-rank churn on every rebalance), more than doubled OOS Max DD (`-8.3% -> -18.6%`), and dropped OOS Sharpe from **`+2.07` to `+1.74`**. Because IBKR tiered tickets are only `\$0.35`, keeping the full netted `~40–49` leg book with a `\$250` deadband **strictly dominates** on risk-adjusted return and drawdown protection.

---

## 2. Shadow-Safe IBKR Paper & Official `$10k` Execution Scaffold (`execution/`)

Built a modular, eval-gated execution & accounting layer ([execution/README.md](file:///c:/Users/kelvi/dev/NEONSOLITON/execution/README.md)):
- **[ibkr_config.py](file:///c:/Users/kelvi/dev/NEONSOLITON/execution/ibkr_config.py):** Enforces three hard stages:
  1. **`SHADOW` (default):** Zero broker socket calls; stages blotters only.
  2. **`PAPER` (IB Gateway `4002` / TWS `7497`):** Hard-blocks any non-`DU*` account ID and any live port (`4001`/`7496`) for safe 4–6 week Stage 2 parity testing.
  3. **`LIVE` (official `\$10k` IBKR account):** Hard-blocked until Databento `EQUS.MINI` certifies `E2.4` survivorship (`delistings_2021_2025 > 0`), Stage 2 parity passes with `0%` false passes, AND Kelvin provides an explicit `KELVIN_LIVE_APPROVE_*` token.
- **[ibkr_gateway_adapter.py](file:///c:/Users/kelvi/dev/NEONSOLITON/execution/ibkr_gateway_adapter.py):** `ib_async`-ready read-only/staging adapter wired directly to `PreTradeRiskGate` (`E4.2`), live IBKR SLB FTP borrow rates (`work/data_raw/ibkr_slb/slb_latest.json`), `DrawdownKillSwitch` (`E4.3`), and `SolitonLedger` (`work/ledger.db`, `< \$0.01` EOD recon, `E4.1`). Verified offline via `--self-test` and hard eval **`E4.5_execution_scaffold_safety`** `[file]`.

---

## 3. Dual-Venue Expansion Roadmap: Adding Coinbase US Derivatives (Perps) Alongside IBKR `\$10k`

Incorporating verified live Coinbase Derivatives venue mechanics (Dec 4–5, 2026) alongside the IBKR equities/options book creates a genuinely orthogonal multi-venue portfolio — **with zero FINRA PDT restriction on CFTC-regulated perps/futures** `[opinion]`:

### A. Instrument Economics & Strategy Priority
1. **Tier 1 — Low-Fee Macro / Equity-Index & 24/7 Metals Perps (Best fit for `\$10k`):**
   - **Equity-index perps (`US5`, `AIP`, `TEK`):** Only **`\$0.11` flat/contract** (`0%` pct commission ≈ `0.3–0.5 bp/side` ex-spread). *Guards:* Pause Fri `22:00Z` -> Mon `01:00Z` + daily `17:00–18:00 ET`; passive maker execution during active hours only (off-hours spread `0.86%–1.02%` kills edge); account for `AIP`/`US5` `0.91` correlation (`~28.6%` constituent overlap).
   - **24/7 Gold futures (`GOL`):** `~8.3–9.4 bp/side`, **`0%` funding**, `3.7 bp` weekend spread, `5.24%` overnight margin (strictly dominates ERC-20 `PAU` with token depeg risk). Ideal orthogonal crisis-hedge / trend sleeve (`ρ ≈ 0` vs US equities).
2. **Tier 2 — Crypto Perps (`BIP`, `ETP`, `SLP`, `DOP`, `AVP`) — Maker-Only / Low-Churn Only:**
   - Intro tier (`0.095%` maker / `0.10%` taker + `\$0.11`/contract) = **`~12.5 bp/side` on `BIP` (`0.01` BTC) and `~17.5 bp/side` on `ETP` (`0.1` ETH)**. High-turnover churning destroys equity (`-2.01%` in 1 day observed live).
   - **Only viable crypto perp sleeves to evaluate in `evals/`:** (a) **Spot-anchored passive basis capture** (post-only maker orders pegged to **live Coinbase spot mid**, strictly gated by stale-book & adverse-selection filters, validated on L2/tick data), and (b) **Funding-regime & multi-protocol liquidation-cascade positioning** (low-frequency, maker-first).
3. **Cross-Venue Quant Modeling Upgrade — Distributional Random Forest (Quantile Pinball Tuning):**
   - Tune distributional leaf-sampling forests via `TimeSeriesSplit` + **multi-quantile pinball loss** (`5/25/50/75/95%`, never default MSE) to output empirical joint return scenarios `(rows, samples, targets)` for earnings-day moves, `OPRA.PILLAR` straddle pricing, and tail-aware Fractional-Kelly sizing.

### B. Mandatory Coinbase Venue Guards (To Encode as Module 1 & Module 4 Evals `E4.6` Before Paper/Live)
1. **Margin Clock Guard:** Enforce overnight margin step-up at **4:00 PM ET (`21:00Z`)** and weekends automatically before `15:50 ET`.
2. **Stop-Order & Price-Band Guard:** Because Coinbase API lacks stop-market orders and cancels `stop_limit` orders outside undisclosed price bands (`125 ms`), implement a 2-second software-stop loop (2-cycle confirmation + fresh-print check on `>0.5%` spreads + IOC limit escalation) paired with an auto-tightened exchange catastrophe stop.
3. **Spot-Mid Anchor (Never Venue `index_price`):** Compute all basis/pegs strictly against **live Coinbase spot mid** (venue `index_price` lagged spot by `7–30 bp` normally and `97–145 bp` in fast moves).
4. **`open_orders_hold` Stacking Guard:** Keep far profit targets as software TPs so reduce-only limits do not stack margin holds against catastrophe stops.
5. **Settlement & Double-Count Reconciliation Guard (`E4.1`):** Model the `~10:12Z` next-morning `daily_realized_pnl` settlement, the `20–25 min` `total_balance` double-count window, and post-fill fee deduction explicitly inside `SolitonLedger`.
6. **Risk Discipline Preserved:** Retain our **hard `-35%` DD lock (`-50%` ceiling)**, **IS-frozen Regularized Fractional-Kelly**, **full-history OOS falsification**, and **zero `--danger-override` bypasses**.
