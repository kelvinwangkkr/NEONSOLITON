# SOLITON IBKR Paper & Official `$10k` Account Connection Guide

This folder provides the shadow-safe execution & accounting scaffold (`Module 4` of `strategies/reports/04_eval_architecture.md`) connecting our validated strategies to **IBKR Paper Trading** first and, once promoted by Kelvin, to an **official `$10,000` IBKR Reg-T account**.

## Three-Stage Promotion Path (Enforced in Code by `ibkr_config.py`)

| Stage | Mode | IBKR Endpoint | Hard Safety Gates |
|---|---|---|---|
| **Stage 1: Shadow (default)** | `SHADOW` | None (offline) | Zero broker calls; generates `work/results/shadow_blotter_latest.json` using live IBKR SLB borrow rates + `PreTradeRiskGate`. |
| **Stage 2: IBKR Paper (4–6 wk parity)** | `PAPER` | `127.0.0.1:4002` (IB Gateway) or `7497` (TWS) | Refuses any non-`DU*` account ID and refuses live ports (`4001`/`7496`). Reconciles daily fills & Flex NAV in `work/ledger.db` (`< $0.01`, `E4.1`) and tracks slippage parity (`E4.4`). |
| **Stage 3: Official `$10k` Live IBKR** | `LIVE` | `127.0.0.1:4001` (IB Gateway) or `7496` (TWS) | Hard-blocked until: **(1)** Databento `EQUS.MINI` clears `E2.4` survivorship audit (`delistings_2021_2025 > 0`), **(2)** 4–6 wk Stage 2 parity passes with `0%` false passes, and **(3)** Kelvin supplies explicit `KELVIN_LIVE_APPROVE_*` token. |

## Hard Broker & Risk Rails Always Active on `$10k`
- **Strategy freedom:** Unabridged directional, L/S, equities, ETFs, and defined-risk options (once `OPRA.PILLAR` validated).
- **Non-negotiable broker/risk rails (`PreTradeRiskGate` + `DrawdownKillSwitch`):**
  - `0` same-day round trips while NAV `< $25,000` (FINRA PDT protection; overnight holds only).
  - Hard `≤ 2.00x` Reg-T overnight gross leverage, `≤ 20%` NAV single-name cap, `≤ 2%` 20d ADV cap.
  - `$250` (`2.5%` NAV) no-trade rebalance deadband (except full exits) to prevent `$0.35` IBKR minimum-ticket churn.
  - Live IBKR SLB FTP borrow-rate filter (`≤ 500 bps/yr`, blocking HTB names like the 2 names `> 500 bps` caught on Dec 5).
  - Drawdown kill-switch ladder: `-3%` daily halt; `-15%` DD -> `1.0x` gross; `-25%` DD -> `0.5x` gross; `-35%` DD -> flatten & lock requiring Kelvin reset (`-50%` ceiling never reached).

## Quick Setup for IBKR Paper (`DU*`)
1. Install **IB Gateway** (or TWS) and log into your **Paper Trading** account (`DUxxxxxxx`).
2. In IB Gateway -> *Configure -> Settings -> API -> Settings*: enable **ActiveX and Socket Clients**, set Socket Port = `4002` (Paper), check **Read-Only API** first for Stage 1 verification.
3. Inside `work/.venv`, install `ib_async` (`pip install ib_async`).
4. Run offline self-test anytime:
   ```powershell
   python execution/ibkr_gateway_adapter.py --self-test
   ```
