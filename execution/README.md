# SOLITON Multi-Venue Execution & Onboarding Guide (IBKR, Kalshi Perps, Coinbase Derivatives, Alpaca)

This folder implements the shadow-safe execution, risk-gating, and accounting layer (`Module 4` of `strategies/reports/04_eval_architecture.md`) powering our **Self-Improving Autonomous Trading Swarm** (`swarm_engine/`) across all US-accessible equity, options, and perpetual futures venues.

---

## 1. Multi-Venue US Equity & Perpetual Futures Access Matrix

| Venue | Tradeable Instruments | PDT (<`$25k`)? | Shorting / Leverage | Fee Structure | Sandbox / Paper API | Optimal Swarm Use Case |
|---|---|---|---|---|---|---|
| **Interactive Brokers (IBKR)** | US Cash Equities, Options, CME Futures | **Yes** (equities; `0` day trades via overnight holds) | Full SLB locates (`32.6 bps` median live!); `2.0x` Reg-T overnight | `\$0.35` min / `\$0.0035/sh` tiered | IB Gateway `127.0.0.1:4002` (`DU*` account) | Core `Core4_FINRA` overnight L/S equities (`+2.07` OOS SR) & `OPRA` options |
| **Kalshi Perpetual Futures** (`/trade-api/v2/margin/`) | CFTC Single-Stock Perps, Index Perps (`SPY`/`QQQ`/small-cap), Crypto, Metals | **No (0% PDT)** | Perpetuals Margin Account (no HTB locate/recall fees; periodic funding) | Notional bps (~`5 bps` maker / `12 bps` taker Tier 0; check `/margin/fee_tiers`) | `https://external-api.demo.kalshi.co/trade-api/v2/margin/` | **0%-PDT intraday single-stock perps**, HTB short substitutes, funding/basis sleeves |
| **Coinbase US Derivatives** | Equity-Index Perps (`US5`, `AIP`, `TEK`), 24/7 Gold (`GOL`), Crypto Perps (`BIP`, `ETP`) | **No (0% PDT)** | CFTC margin (`5.24%` overnight on `GOL`; 4 PM ET margin clock) | **`\$0.11` flat/contract** (`~0.4 bp/side`) on `US5`/`AIP`/`TEK`; `0%` funding on `GOL`; `12.5–17.5 bp` intro crypto | Shadow / live preview (`preview()`) | Low-fee index overlays (`US5`/`AIP`), 24/7 `GOL` crisis-trend, passive spot-pegged basis |
| **Alpaca** *(Secondary)* | US Cash Equities, ETFs, Options | **Yes** (equities) | Shallower short inventory than IBKR | `\$0` commission (audit PFOF fill slippage via `E4.4`) | Production-identical Paper REST/WS | Fast secondary long-only equity paper sandbox |
| **Tradier / tastytrade** *(Options)* | US Equities & Multi-Leg Options | **No** in cash account | Defined-risk spreads (cash-secured) | `\$1`/contract open, `\$0` close (tastytrade) / flat sub (Tradier) | Sandbox REST | Dedicated defined-risk earnings straddles / condors |

---

## 2. Three-Stage Promotion Path (Hard-Enforced in Code by `E4.5` & `E4.6`)

1. **Stage 1: `SHADOW` (default on all adapters):** Zero live network/order calls; writes staged blotters to `work/results/` and reconciles mock/shadow fills in `work/ledger.db`.
2. **Stage 2: `PAPER` / `DEMO` (4–6 week forward parity):**
   - **IBKR Paper:** `127.0.0.1:4002` (IB Gateway) or `7497` (TWS); `ibkr_config.py` hard-blocks non-`DU*` accounts and live ports (`4001`/`7496`).
   - **Kalshi Demo:** `https://external-api.demo.kalshi.co/trade-api/v2/margin/`; set `$env:KALSHI_API_KEY_ID` and `$env:KALSHI_PRIVATE_KEY_PATH` (Ed25519/RSA-PSS, never committed to Git).
3. **Stage 3: `LIVE` (`\$10k` official accounts):** Hard-blocked across **IBKR, Kalshi Perps, and Coinbase Perps** until:
   - Databento `EQUS.MINI` certifies `E2.4` survivor-free validation (`delistings_2021_2025 > 0`),
   - Stage 2 Paper/Demo clears `≥20` trading days with slippage parity `≤1.5x` (`E4.4`) and `< \$0.01` daily recon (`E4.1`), AND
   - Kelvin supplies an explicit `KELVIN_LIVE_APPROVE_*` token.

---

## 3. Quick Offline Self-Tests (Zero Credentials Needed)

```powershell
python execution/ibkr_gateway_adapter.py --self-test
python execution/kalshi_perps_adapter.py --self-test
python execution/coinbase_perps_adapter.py --self-test
python swarm_engine/allocator.py
python strategies/code/run_evals.py
```
