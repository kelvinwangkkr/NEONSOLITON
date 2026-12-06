#!/usr/bin/env python3
"""Kalshi Perpetual Futures (/trade-api/v2/margin/) Shadow-Safe Adapter Scaffold.

Supports CFTC-regulated single-stock, equity-index, crypto, and metals perpetual futures on Kalshi:
  - Demo/Sandbox REST: https://external-api.demo.kalshi.co/trade-api/v2/margin/
  - Production REST  : https://external-api.kalshi.com/trade-api/v2/margin/
  - Demo/Prod WS     : wss://external-api-margin-ws.{demo.kalshi.co|kalshi.com}/trade-api/ws/v2/margin
  - Auth             : API Key ID + timestamp + Ed25519 / RSA-PSS signature (env vars only; never in Git)

Safety architecture (AGENTS.md & 04_eval_architecture.md):
  - Default mode is SHADOW (zero broker network calls; offline fee/funding/margin modeling).
  - DEMO mode targets strictly demo.kalshi.co for Stage 2 live forward testing.
  - LIVE mode is hard-blocked unless E2.4 survivor-free certification + explicit Kelvin token are present.
  - Enforces notional fee accounting (Tier 0 default: 5 bps maker / 12 bps taker), funding accrual,
    leverage ceiling (<=3.0x), and maintenance-margin buffer (<=65% margin utilization).
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from enum import Enum
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.module4_accounting_risk import SolitonLedger  # noqa: E402
from execution.ibkr_config import DATABENTO_AUDIT_JSON, is_e24_survivorship_certified  # noqa: E402


KALSHI_DEMO_REST = "https://external-api.demo.kalshi.co/trade-api/v2/margin"
KALSHI_PROD_REST = "https://external-api.kalshi.com/trade-api/v2/margin"
KALSHI_DEMO_WS = "wss://external-api-margin-ws.demo.kalshi.co/trade-api/ws/v2/margin"
KALSHI_PROD_WS = "wss://external-api-margin-ws.kalshi.com/trade-api/ws/v2/margin"


class KalshiMode(str, Enum):
    SHADOW = "SHADOW"
    DEMO = "DEMO"
    LIVE = "LIVE"


@dataclass(frozen=True)
class KalshiPerpsConfig:
    mode: KalshiMode = KalshiMode.SHADOW
    maker_fee_bps: float = 5.0          # Tier 0 baseline; fetch live via GET /margin/fee_tiers
    taker_fee_bps: float = 12.0         # Tier 0 baseline
    max_effective_leverage: float = 3.0 # Hard risk rail even if venue permits higher leverage
    max_margin_util_pct: float = 0.65   # Hard liquidation buffer (keep >=35% free margin)
    allow_order_submission: bool = False
    live_approval_token: str = ""

    @property
    def base_url(self) -> str:
        return KALSHI_PROD_REST if self.mode == KalshiMode.LIVE else KALSHI_DEMO_REST


def assert_kalshi_mode_safety(
    cfg: KalshiPerpsConfig,
    *,
    audit_path: Path = DATABENTO_AUDIT_JSON,
) -> tuple[bool, str]:
    if cfg.mode == KalshiMode.SHADOW:
        if cfg.allow_order_submission:
            return False, "BLOCK_KALSHI_SHADOW_SUBMIT: SHADOW mode cannot submit orders"
        return True, "KALSHI_SHADOW_SAFE"
    if cfg.mode == KalshiMode.DEMO:
        if "demo.kalshi.co" not in cfg.base_url:
            return False, "BLOCK_KALSHI_DEMO_URL: DEMO mode must target demo.kalshi.co"
        return True, "KALSHI_DEMO_SAFE"
    if cfg.mode == KalshiMode.LIVE:
        if not is_e24_survivorship_certified(audit_path):
            return False, "BLOCK_KALSHI_LIVE_E24: E2.4 survivor-free certification required before LIVE"
        if not cfg.live_approval_token.startswith("KELVIN_LIVE_APPROVE_"):
            return False, "BLOCK_KALSHI_LIVE_TOKEN: Explicit Kelvin live approval token required"
        return True, "KALSHI_LIVE_AUTHORIZED"
    return False, f"Unknown Kalshi mode: {cfg.mode}"


@dataclass
class KalshiOrderProposal:
    ticker: str
    side: str                  # "BUY" or "SELL"
    notional_usd: float        # total notional including leverage
    is_maker: bool = True
    est_annual_funding_bps: float = 0.0
    initial_margin_rate: float = 0.20  # e.g. 20% = 5x max venue leverage


class KalshiPerpsRiskGate:
    """Venue-specific risk rails for Kalshi Perpetual Stock & Index Futures (0% FINRA PDT)."""

    def __init__(self, cfg: KalshiPerpsConfig) -> None:
        self.cfg = cfg

    def estimate_fee_usd(self, notional_usd: float, is_maker: bool) -> float:
        bps = self.cfg.maker_fee_bps if is_maker else self.cfg.taker_fee_bps
        return round(abs(notional_usd) * (bps / 10_000.0), 4)

    def validate(
        self,
        order: KalshiOrderProposal,
        *,
        equity_usd: float,
        existing_notional_usd: float,
        existing_margin_used_usd: float,
    ) -> tuple[bool, str]:
        if equity_usd <= 0:
            return False, "BLOCK_ZERO_EQUITY"
        proj_notional = existing_notional_usd + abs(order.notional_usd)
        eff_lev = proj_notional / equity_usd
        if eff_lev > self.cfg.max_effective_leverage + 1e-6:
            return False, f"BLOCK_LEVERAGE: {eff_lev:.2f}x > {self.cfg.max_effective_leverage:.2f}x cap"
        req_margin = existing_margin_used_usd + abs(order.notional_usd) * order.initial_margin_rate
        margin_util = req_margin / equity_usd
        if margin_util > self.cfg.max_margin_util_pct + 1e-6:
            return False, f"BLOCK_MARGIN_BUFFER: util {margin_util:.1%} > {self.cfg.max_margin_util_pct:.0%} cap"
        return True, "ALLOWED"


def check_kalshi_env_readiness() -> dict[str, Any]:
    """Non-secret check for Kalshi API credentials in environment."""
    return {
        "api_key_id_set": bool(os.environ.get("KALSHI_API_KEY_ID", "").strip()),
        "private_key_path_set": bool(os.environ.get("KALSHI_PRIVATE_KEY_PATH", "").strip()),
        "demo_rest": KALSHI_DEMO_REST,
        "prod_rest": KALSHI_PROD_REST,
    }


def run_offline_self_test() -> dict[str, Any]:
    cfg = KalshiPerpsConfig(mode=KalshiMode.SHADOW)
    gate = KalshiPerpsRiskGate(cfg)
    ok_maker = gate.validate(
        KalshiOrderProposal("NVDA-PERP", "SELL", 2_500.0, is_maker=True, initial_margin_rate=0.20),
        equity_usd=5_000.0,
        existing_notional_usd=5_000.0,
        existing_margin_used_usd=1_000.0,
    )
    bad_lev = gate.validate(
        KalshiOrderProposal("SPY-PERP", "BUY", 12_000.0, is_maker=True, initial_margin_rate=0.20),
        equity_usd=5_000.0,
        existing_notional_usd=5_000.0,
        existing_margin_used_usd=1_000.0,
    )
    fee_maker = gate.estimate_fee_usd(2_500.0, is_maker=True)   # $1.25 (5 bps)
    fee_taker = gate.estimate_fee_usd(2_500.0, is_maker=False)  # $3.00 (12 bps)

    with tempfile.TemporaryDirectory() as td:
        ldg = SolitonLedger(Path(td) / "kalshi_selftest.db")
        ldg.record_order_and_fill(
            order_id="KAL-1",
            fill_id="KALF-1",
            ts_utc="2026-12-05T18:00:00Z",
            symbol="NVDA-PERP",
            side="SELL",
            qty=20.0,
            fill_price=125.0,
            commission_usd=fee_maker,
            sleeve_id="kalshi_stock_perp_shadow",
        )
        ldg.record_cash_flow("2026-12-05", "MARGIN_INTEREST", -0.45, note="8h funding payment")
        ok_rec, comp_nav, diff = ldg.close_day_and_reconcile(
            as_of_date="2026-12-05",
            prev_nav_usd=5_000.0,
            realized_pnl_usd=0.0,
            delta_unrealized_pnl_usd=35.0,
            broker_flex_nav_usd=round(5_035.0 - fee_maker - 0.45, 4),
        )
    return {
        "valid_order_allowed": ok_maker[0],
        "excess_leverage_blocked": not bad_lev[0],
        "maker_fee_usd_2500": fee_maker,
        "taker_fee_usd_2500": fee_taker,
        "ledger_recon_ok": ok_rec,
        "ledger_recon_diff_usd": diff,
        "computed_nav_usd": comp_nav,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Kalshi Perpetual Futures shadow-safe adapter.")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        res = run_offline_self_test()
        print(f"[KALSHI PERPS SELF-TEST] {res}")
        return 0 if (res["valid_order_allowed"] and res["excess_leverage_blocked"] and res["ledger_recon_ok"]) else 1
    print(f"[KALSHI PERPS STATUS] {check_kalshi_env_readiness()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
