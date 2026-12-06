#!/usr/bin/env python3
"""Pre-Registered $10k Concentration Engineering: Top-K Focused Netted Legs on Core4_FINRA.

Motivation (03_report.md Section 5):
  Combining 4 sleeves directly produced ~49 tiny legs (~$370/leg) on a $10,000 account,
  creating ticket drag and deadband friction during IS. Pruning the unified netted weight
  vector strictly causally to the Top-18 largest-magnitude netted legs (~$900-$1,100/leg,
  capped at 18% NAV per name, <=2.00x Reg-T gross, $250 deadband, PDT=0) aligns the
  backtest with exact $10k IBKR live execution.

ZERO OOS PEEKING:
  - Uses the exact IS-fitted Regularized Fractional-Kelly sleeve weights from test_12.
  - Evaluates K=18 (and K=24 reference) strictly causally; exposes leakage test builder for E3.1.
"""

from __future__ import annotations

import csv
import json
from typing import Any, Callable

import numpy as np

import backtest_lib as bl
import test_10_portfolio_reg_kelly as t10
import test_11_finra_regsho_short_flow as t11
import test_12_portfolio_finra_slb as t12
from test_07_portfolio_kelly import load_sleeve_result, portfolio_stats


def concentrate_top_k_weights(
    W_raw: np.ndarray,
    *,
    max_positions: int = 18,
    target_gross: float = 1.85,
    single_cap: float = 0.18,
    deadband_w: float = 0.025,
    max_gross: float = 2.0,
) -> np.ndarray:
    """Strictly causal daily concentration filter for $10k IBKR execution.

    On each day t, retains only the top `max_positions` legs by |W_raw[t]|,
    rescales proportionally toward `target_gross` (capped at `single_cap` per name
    and never exceeding `max_gross`), then applies the causal $250 (2.5% NAV) deadband.
    """
    T, N = W_raw.shape
    W_conc = np.zeros((T, N), dtype=float)
    for t in range(T):
        row = np.where(np.isfinite(W_raw[t]), W_raw[t], 0.0)
        nz = np.where(np.abs(row) > 1e-6)[0]
        if len(nz) == 0:
            continue
        if len(nz) > max_positions:
            top_idx = nz[np.argsort(-np.abs(row[nz]))[:max_positions]]
        else:
            top_idx = nz
        sub = row[top_idx].copy()
        g = float(np.sum(np.abs(sub)))
        if g > 1e-6:
            # Rescale up/down toward target_gross without distorting relative sleeve conviction
            scale = min(target_gross / g, 2.0)
            sub = np.clip(sub * scale, -single_cap, single_cap)
            g2 = float(np.sum(np.abs(sub)))
            if g2 > max_gross:
                sub *= max_gross / g2
            W_conc[t, top_idx] = sub
    return bl.apply_rebalance_deadband(W_conc, deadband_w=deadband_w, max_gross=max_gross)


def build_core4_concentrated_weights(
    panel: bl.MarketPanel,
    sleeve_weights: dict[str, float],
    max_positions: int = 18,
) -> np.ndarray:
    W_map = t10.build_core_weight_matrices(panel)
    W_map["regsho_subsector_rel_short_ls"] = t11.build_regsho_subsector_rel_short_ls(panel)
    W_raw = np.zeros_like(panel.ret)
    for sname, wv in sleeve_weights.items():
        W_raw += float(wv) * W_map[sname]
    return concentrate_top_k_weights(
        W_raw,
        max_positions=max_positions,
        target_gross=1.85,
        single_cap=0.18,
        deadband_w=0.025,
        max_gross=2.0,
    )


def get_leakage_test_builders() -> dict[str, Callable[[bl.MarketPanel], np.ndarray]]:
    # Fixed IS-only weights from test_12 Core4_FINRA_RegKelly_RegT
    fixed_w = {
        "val_subsector_ev_sales_ls": 0.3502,
        "si_level_dtc_ls": 0.2628,
        "quality_trend_regime_long": 0.2815,
        "regsho_subsector_rel_short_ls": 0.4700,
    }
    return {
        "core4_finra_top18_netted10k": lambda p: build_core4_concentrated_weights(p, fixed_w, max_positions=18),
    }


def main() -> int:
    panel = bl.load_panel()
    with bl.TEST_LOG_PATH.open("r", encoding="utf-8") as fh:
        n_total_variants = len(list(csv.DictReader(fh)))

    summary_path = bl.RESULTS_DIR / "portfolio_reg_kelly_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    c4_weights = summary["portfolios"]["Core4_FINRA_RegKelly_RegT"]["weights"]

    is_mask = np.array([bl.IS_START_5Y <= d <= bl.IS_END_5Y for d in panel.dates])
    oos_mask = np.array([bl.OOS_START_5Y <= d <= bl.OOS_END_5Y for d in panel.dates])
    is_dates = [d.isoformat() for d, m in zip(panel.dates, is_mask) if m]
    oos_dates = [d.isoformat() for d, m in zip(panel.dates, oos_mask) if m]
    spx_is = panel.benchmarks["SPXT_Index"][is_mask]
    spx_oos = panel.benchmarks["SPXT_Index"][oos_mask]

    slb_fees, htb_block = t12.build_slb_borrow_vector(panel)

    print(f"=== PRE-REGISTERED $10K CONCENTRATION TEST (IS-FROZEN CORE4 WEIGHTS, N={n_total_variants}) ===")
    for k_pos in (18, 24):
        W_k = build_core4_concentrated_weights(panel, c4_weights, max_positions=k_pos)
        sim1 = bl.simulate_weights(panel, W_k, nav_usd=10_000.0, max_gross=2.0, borrow_bps_ann=200.0, cost_multiplier=1.0)
        sim2 = bl.simulate_weights(panel, W_k, nav_usd=10_000.0, max_gross=2.0, borrow_bps_ann=200.0, cost_multiplier=2.0)
        sim_slb1 = t12.simulate_with_per_name_slb(panel, W_k, slb_fees, htb_block, nav_usd=10_000.0, max_gross=2.0, cost_multiplier=1.0)
        sim_slb2 = t12.simulate_with_per_name_slb(panel, W_k, slb_fees, htb_block, nav_usd=10_000.0, max_gross=2.0, cost_multiplier=2.0)

        st_is = portfolio_stats(sim1["net_ret"][is_mask], spx_is, is_dates, n_total_variants, sim1["gross_exposure"][is_mask])
        st_is_slb = portfolio_stats(sim_slb1["net_ret"][is_mask], spx_is, is_dates, n_total_variants, sim_slb1["gross_exposure"][is_mask])
        st_oos = portfolio_stats(sim1["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim1["gross_exposure"][oos_mask])
        st_oos2 = portfolio_stats(sim2["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim1["gross_exposure"][oos_mask])
        st_oos_slb = portfolio_stats(sim_slb1["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim_slb1["gross_exposure"][oos_mask])
        st_oos_slb2 = portfolio_stats(sim_slb2["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim_slb1["gross_exposure"][oos_mask])

        avg_pos = round(float(np.mean(np.sum(np.abs(sim1["weights"][oos_mask]) > 1e-4, axis=1))), 1)
        to_ann = round(float(np.mean(sim1["turnover_oneway"][oos_mask]) * 252.0), 2)
        pname = f"Core4_FINRA_Top{k_pos}_Netted10k"

        summary["portfolios"][pname] = {
            "mode": f"concentrated_top{k_pos}_netted_10k_deadband",
            "weights": c4_weights,
            "max_positions": k_pos,
            "oos_avg_active_positions": avg_pos,
            "oos_turnover_ann": to_ann,
            "is": st_is,
            "is_live_slb_borrow": st_is_slb,
            "oos": st_oos,
            "oos_2x_cost": st_oos2,
            "oos_live_slb_borrow": st_oos_slb,
            "oos_live_slb_2x_cost": st_oos_slb2,
        }
        print(f"\n  [{pname}] avg_pos={avg_pos} | OOS_TO={to_ann}x")
        print(
            f"    IS  (3y, 200bps/SLB): SR={st_is['sharpe_net']:+5.2f} / {st_is_slb['sharpe_net']:+5.2f} | "
            f"CAGR={st_is['cagr_pct']:+6.1f}% Vol={st_is['vol_pct']:4.1f}% DD={st_is['max_dd_pct']:6.1f}% MaxG={st_is['max_gross']:.2f}x"
        )
        print(
            f"    OOS (2y, 200bps)    : CAGR={st_oos['cagr_pct']:+6.1f}% Vol={st_oos['vol_pct']:4.1f}% "
            f"SR={st_oos['sharpe_net']:+5.2f} (2x={st_oos2['sharpe_net']:+5.2f}, exTop5={st_oos['sharpe_ex_top5_dates']:+5.2f}) "
            f"DSR={st_oos['dsr_prob']:.3f} DD={st_oos['max_dd_pct']:6.1f}% MaxG={st_oos['max_gross']:.2f}x Beta={st_oos['beta_spx']:+4.2f} "
            f"$10k->${st_oos['end_wealth_10k_usd']:,.0f}"
        )
        print(
            f"    OOS (2y, Live SLB)  : CAGR={st_oos_slb['cagr_pct']:+6.1f}% Vol={st_oos_slb['vol_pct']:4.1f}% "
            f"SR={st_oos_slb['sharpe_net']:+5.2f} (2x={st_oos_slb2['sharpe_net']:+5.2f}, exTop5={st_oos_slb['sharpe_ex_top5_dates']:+5.2f}) "
            f"DSR={st_oos_slb['dsr_prob']:.3f} DD={st_oos_slb['max_dd_pct']:6.1f}% $10k->${st_oos_slb['end_wealth_10k_usd']:,.0f} | "
            f"Yrs={st_oos_slb['by_year']}"
        )

    # Re-evaluate IS-only flagship selection across ALL netted $10k portfolios (ZERO OOS peeking!)
    netted_names = [k for k in summary["portfolios"] if k.endswith("_Netted10k")]
    flagship = max(netted_names, key=lambda k: summary["portfolios"][k]["is"]["sharpe_net"])
    summary["flagship_portfolio"] = flagship
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\n[IS-SELECTED FLAGSHIP (ZERO OOS PEEKING)] {flagship}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
