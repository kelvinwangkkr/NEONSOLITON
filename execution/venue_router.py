#!/usr/bin/env python3
"""Multi-Venue Execution Router Advisor (IBKR vs Kalshi Perps vs Coinbase Perps vs Alpaca).

Recommends the lowest-friction, regulation-compliant venue for each strategy sleeve on a $10k book:
  - IBKR: Slow/medium-horizon US cash equities (32.6 bps median SLB borrow, deep locates) + US options.
  - Kalshi Perps: Intraday/0%-PDT single-stock & index perps, HTB short substitutes (no locate fee),
    extended/24-7 single-stock risk transfer (5 bps maker / 12 bps taker Tier 0).
  - Coinbase Derivatives: Low-fee equity-index perps ($0.11/contract on US5/AIP/TEK), 24/7 0%-funding
    Gold (GOL), and maker-only spot-anchored basis sleeves (0% PDT).
  - Alpaca: Zero-commission US equity paper/sandbox complement (measure PFOF slippage via E4.4).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SleeveRoutingProfile:
    sleeve_id: str
    asset_class: str              # "us_equity", "us_index", "us_option", "metal_gold", "crypto"
    avg_hold_days: float          # < 1.0 implies intraday (PDT risk on <$25k cash equities)
    uses_htb_shorts: bool = False
    is_maker_passive: bool = True
    avg_leg_notional_usd: float = 1_000.0


def recommend_venue(profile: SleeveRoutingProfile, nav_usd: float = 10_000.0) -> dict[str, Any]:
    """Return optimal primary venue + backup venue + cost/regulatory rationale."""
    if profile.asset_class == "metal_gold":
        return {
            "primary_venue": "COINBASE_PERPS",
            "instrument": "GOL-27JAN27-CDE",
            "reason": "24/7 fiat-settled gold, 0% funding, 5.24% overnight margin, 0% PDT",
        }
    if profile.asset_class == "crypto":
        return {
            "primary_venue": "COINBASE_PERPS",
            "backup_venue": "KALSHI_PERPS",
            "reason": "CFTC-regulated US crypto perps (maker-only required; beware 12.5-17.5 bp/side intro fees on CB)",
        }
    if profile.asset_class == "us_option":
        return {
            "primary_venue": "IBKR",
            "backup_venue": "TRADIER_OR_TASTYTRADE",
            "reason": "Full OPRA equity/ETF options liquidity; defined-risk spreads in cash sub-account bypass PDT",
        }
    if profile.asset_class == "us_index":
        return {
            "primary_venue": "COINBASE_PERPS",
            "backup_venue": "KALSHI_PERPS",
            "reason": "US5/AIP/TEK charge $0.11 flat/contract (~0.4 bp/side ex-spread) with 0% FINRA PDT",
        }
    # US Single-Stock Equities
    if profile.avg_hold_days < 1.0 or profile.uses_htb_shorts:
        return {
            "primary_venue": "KALSHI_PERPS",
            "backup_venue": "IBKR",
            "reason": "Single-stock perpetuals bypass <$25k FINRA PDT & IBKR HTB locate/recall fees (5 bps maker Tier 0)",
        }
    if profile.avg_leg_notional_usd < 450.0 and not profile.uses_htb_shorts:
        return {
            "primary_venue": "IBKR",
            "backup_venue": "ALPACA",
            "reason": "IBKR ($0.35 min + 32.6 bps median SLB) for L/S with shorts; Alpaca ($0 comm) viable for long-only small legs pending E4.4 fill parity",
        }
    return {
        "primary_venue": "IBKR",
        "backup_venue": "KALSHI_PERPS",
        "reason": "Overnight equity L/S (>=1d hold = 0 PDT) gets deepest liquidity & 32.6 bps median SLB on IBKR",
    }
