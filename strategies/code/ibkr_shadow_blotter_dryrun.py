#!/usr/bin/env python3
"""Stage 1 Shadow Dry-Run Blotter Generator (READ-ONLY RECOMMENDATION — ZERO ORDER ROUTING).

Demonstrates end-to-end Module 1 -> 2 -> 3 -> 4 integration on a $10,000 IBKR Reg-T account:
  - Loads latest IS-frozen Core4_FINRA_RegKelly_RegT_Netted10k target weights on latest panel date.
  - Cross-checks every proposed position against live IBKR SLB FTP borrow rates (work/data_raw/ibkr_slb/).
  - Runs every order proposal through evals.module4_accounting_risk.PreTradeRiskGate & DrawdownKillSwitch.
  - Writes shadow blotter strictly to gitignored work/results/shadow_blotter_latest.json (never routes orders).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.module4_accounting_risk import DrawdownKillSwitch, OrderProposal, PreTradeRiskGate  # noqa: E402
import backtest_lib as bl  # noqa: E402
import test_10_portfolio_reg_kelly as t10  # noqa: E402
import test_11_finra_regsho_short_flow as t11  # noqa: E402
import test_12_portfolio_finra_slb as t12  # noqa: E402


def main() -> int:
    panel = bl.load_panel()
    summary_path = bl.RESULTS_DIR / "portfolio_reg_kelly_summary.json"
    if not summary_path.exists():
        print("Run strategies/code/test_12_portfolio_finra_slb.py first.")
        return 1

    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    flagship = summary["flagship_portfolio"]
    fp = summary["portfolios"][flagship]
    w_dict = fp["weights"]
    net_scale = float(fp.get("is_net_scale", 1.0))

    W_map = t10.build_core_weight_matrices(panel)
    W_map["regsho_subsector_rel_short_ls"] = t11.build_regsho_subsector_rel_short_ls(panel)

    W_combo = np.zeros_like(panel.ret)
    for sname, wv in w_dict.items():
        W_combo += float(wv) * W_map[sname]
    W_scaled = np.clip(W_combo * net_scale, -0.20, 0.20)
    W_db = bl.apply_rebalance_deadband(W_scaled, deadband_w=0.025, max_gross=2.0)

    t_last = len(panel.dates) - 1
    as_of = panel.dates[t_last].isoformat()
    w_last = W_db[t_last]
    slb_fees, htb_block = t12.build_slb_borrow_vector(panel)

    nav_usd = 10_000.0
    gate = PreTradeRiskGate()
    ks = DrawdownKillSwitch(initial_hwm=nav_usd)
    ks_state = ks.evaluate(nav_usd, 0.0)

    approved = []
    rejected = []
    running_gross = 0.0
    # Process largest magnitude legs first
    order_idx = np.argsort(-np.abs(w_last))
    for j in order_idx:
        wj = float(w_last[j])
        if abs(wj) < 1e-4:
            continue
        sym = panel.base_tickers[j]
        tgt_usd = round(wj * nav_usd, 2)
        adv = float(panel.adv20_usd[t_last, j]) if np.isfinite(panel.adv20_usd[t_last, j]) else 0.0
        borrow_bps = float(slb_fees[j])
        prop = OrderProposal(
            symbol=sym,
            current_notional_usd=0.0,
            target_notional_usd=tgt_usd,
            opened_today=False,
            adv20_usd=adv,
            short_borrow_bps_ann=borrow_bps,
        )
        ok, reason = gate.validate(
            prop,
            nav_usd=nav_usd,
            other_gross_usd=running_gross,
            allowed_gross_override=ks_state["max_gross"],
        )
        px = float(panel.close[t_last, j]) if np.isfinite(panel.close[t_last, j]) else 0.0
        rec = {
            "symbol": sym,
            "side": "LONG" if tgt_usd > 0 else "SHORT",
            "target_usd": tgt_usd,
            "est_shares": round(abs(tgt_usd) / px, 2) if px > 0 else 0.0,
            "borrow_fee_bps_ann": round(borrow_bps, 1) if tgt_usd < 0 else 0.0,
            "gate_status": reason,
        }
        if ok:
            running_gross += abs(tgt_usd)
            approved.append(rec)
        else:
            rejected.append(rec)

    blotter = {
        "mode": "STAGE1_SHADOW_DRYRUN_RECOMMENDATION_ONLY",
        "as_of_date": as_of,
        "flagship_portfolio": flagship,
        "nav_usd": nav_usd,
        "kill_switch_state": ks_state,
        "approved_count": len(approved),
        "rejected_count": len(rejected),
        "approved_gross_usd": round(running_gross, 2),
        "approved_gross_leverage": round(running_gross / nav_usd, 3),
        "approved_net_usd": round(sum(x["target_usd"] for x in approved), 2),
        "approved_long_count": sum(1 for x in approved if x["side"] == "LONG"),
        "approved_short_count": sum(1 for x in approved if x["side"] == "SHORT"),
        "max_short_borrow_bps": max((x["borrow_fee_bps_ann"] for x in approved if x["side"] == "SHORT"), default=0.0),
        "approved_orders": approved,
        "rejected_orders": rejected,
    }
    out_path = bl.RESULTS_DIR / "shadow_blotter_latest.json"
    out_path.write_text(json.dumps(blotter, indent=2), encoding="utf-8")
    print(
        f"[SHADOW BLOTTER {as_of}] flagship={flagship} | approved={len(approved)} "
        f"(L={blotter['approved_long_count']}, S={blotter['approved_short_count']}) | rejected={len(rejected)} | "
        f"gross=${blotter['approved_gross_usd']:,.2f} ({blotter['approved_gross_leverage']:.2f}x) | "
        f"net=${blotter['approved_net_usd']:+,.2f} | max_short_borrow={blotter['max_short_borrow_bps']:.1f} bps"
    )
    print(f"Saved (gitignored): {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
