#!/usr/bin/env python3
"""Self-Improving Autonomous Swarm Capital Allocator & Multi-Venue Coordinator.

Combines:
  - Strategy Registry lifecycle transitions (promotion, decay throttling, retirement)
  - Multi-Venue Router Advisor (IBKR vs Kalshi Perps vs Coinbase Perps vs Alpaca)
  - Regularized risk-budget allocation (never chases short 7d trailing PnL noise)
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from execution.venue_router import SleeveRoutingProfile, recommend_venue  # noqa: E402
from swarm_engine.registry import (  # noqa: E402
    StrategyRecord,
    StrategyStage,
    evaluate_lifecycle_transition,
    load_or_init_registry,
)


def run_swarm_allocation_cycle(
    records: list[StrategyRecord] | None = None,
    *,
    nav_usd: float = 10_000.0,
    e24_survivor_free_certified: bool = False,
    kelvin_live_approved: bool = False,
) -> dict[str, Any]:
    """Evaluate all swarm strategies, compute venue routing, and produce regularized risk weights."""
    recs = records if records is not None else load_or_init_registry()
    transitions = []
    venue_plan = []
    eligible_for_paper_or_live: list[tuple[StrategyRecord, str, float]] = []

    for r in recs:
        new_st, mult, reason = evaluate_lifecycle_transition(
            r,
            e24_survivor_free_certified=e24_survivor_free_certified,
            kelvin_live_approved=kelvin_live_approved,
        )
        transitions.append(
            {
                "strategy_id": r.strategy_id,
                "origin": r.origin,
                "old_stage": r.stage,
                "new_stage": new_st,
                "risk_multiplier": mult,
                "reason": reason,
            }
        )
        route = recommend_venue(
            SleeveRoutingProfile(
                sleeve_id=r.strategy_id,
                asset_class=r.asset_class,
                avg_hold_days=0.5 if "intraday" in r.strategy_id else 15.0,
                uses_htb_shorts=("si_" in r.strategy_id or "perp" in r.strategy_id),
            ),
            nav_usd=nav_usd,
        )
        venue_plan.append({"strategy_id": r.strategy_id, "stage": new_st, **route})
        if new_st in (StrategyStage.ACTIVE_LIVE.value, StrategyStage.DECAY_THROTTLED.value, StrategyStage.PAPER_SHADOW.value):
            # Conservative regularized score: shrunk IS+OOS Sharpe * decay risk_multiplier (min 0.25)
            sr_is = max(r.is_sharpe or 0.0, 0.0)
            sr_oos = max(r.oos_sharpe or 0.0, 0.0)
            # 50% equal-weight shrinkage prevents overfitting to single winner
            score = (0.5 * 0.8 + 0.5 * (0.5 * sr_is + 0.5 * sr_oos)) * max(mult, 0.25 if new_st == StrategyStage.PAPER_SHADOW.value else mult)
            if score > 0:
                eligible_for_paper_or_live.append((r, new_st, score))

    tot_score = sum(s for _, _, s in eligible_for_paper_or_live)
    allocations = {}
    for r, st, sc in eligible_for_paper_or_live:
        allocations[r.strategy_id] = {
            "stage": st,
            "venue": r.primary_venue,
            "risk_share_pct": round(100.0 * sc / max(tot_score, 1e-9), 2),
        }

    return {
        "nav_usd": nav_usd,
        "e24_certified": e24_survivor_free_certified,
        "live_capital_unlocked": bool(e24_survivor_free_certified and kelvin_live_approved),
        "total_registered_strategies": len(recs),
        "transitions": transitions,
        "venue_plan": venue_plan,
        "shadow_or_live_allocations": allocations,
    }


def main() -> int:
    report = run_swarm_allocation_cycle()
    out_path = ROOT / "work/swarm/last_allocation_cycle.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"[SWARM CYCLE] registered={report['total_registered_strategies']} | live_unlocked={report['live_capital_unlocked']}")
    for sid, alloc in report["shadow_or_live_allocations"].items():
        print(f"  - {sid:34s} | {alloc['stage']:13s} | venue={alloc['venue']:14s} | risk_share={alloc['risk_share_pct']:5.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
