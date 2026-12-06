#!/usr/bin/env python3
"""Wave 3 Test 12: IS-Frozen Regularized Fractional-Kelly Portfolio with FINRA RegSHO Daily Short-Flow,
True Unified $10k IBKR Position Netting, $250 Deadband, Hard 2.00x Reg-T, and Live IBKR SLB Borrow Audit.

STRICT ZERO-LEAKAGE PROTOCOL:
  1. Candidate sleeves entering portfolio optimization MUST have passed IS Net SR >= 0.60
     (selected strictly on IS 2021-12..2024-11, zero OOS peeking).
  2. Regularized Fractional-Kelly weights (55% mean shrinkage toward equal-Sharpe prior,
     25% covariance shrinkage toward diagonal) are fitted STRICTLY on IS and frozen untouched for OOS.
  3. Evaluates BOTH harsh conservative 150-200bps borrow AND live IBKR SLB per-ticker borrow
     rates (blocking any short leg > 500 bps/yr per E4.2 PreTradeRiskGate).
  4. Computes DSR honestly across ALL N_trials logged in strategies/reports/test_log.csv (N=50).
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

import backtest_lib as bl
import test_10_portfolio_reg_kelly as t10
import test_11_finra_regsho_short_flow as t11
from test_07_portfolio_kelly import load_sleeve_result, portfolio_stats


ROOT = Path(__file__).resolve().parents[2]
IBKR_SLB_JSON = ROOT / "work/data_raw/ibkr_slb/slb_latest.json"

CORE3_SLEEVES = [
    "val_subsector_ev_sales_ls",
    "si_level_dtc_ls",
    "quality_trend_regime_long",
]

# Wave 3 Core-4: adds the pre-registered zero-beta peer-relative FINRA RegSHO short-flow sleeve (IS SR=+1.01)
CORE4_FINRA_SLEEVES = CORE3_SLEEVES + [
    "regsho_subsector_rel_short_ls",
]

# Wave 3 Core-5: adds valuation-anchored zero-beta pairs
CORE5_FINRA_SLEEVES = CORE4_FINRA_SLEEVES + [
    "pairs_subsector_val_anchored_wf",
]


def build_slb_borrow_vector(panel: bl.MarketPanel, fallback_bps: float = 150.0) -> tuple[np.ndarray, np.ndarray]:
    """Return (per_ticker_borrow_bps, htb_blocked_mask) from live IBKR SLB FTP snapshot."""
    N = len(panel.base_tickers)
    fees = np.full(N, fallback_bps, dtype=float)
    htb_block = np.zeros(N, dtype=bool)
    if not IBKR_SLB_JSON.exists():
        return fees, htb_block
    rates = json.loads(IBKR_SLB_JSON.read_text(encoding="utf-8")).get("rates", {})
    for j, b in enumerate(panel.base_tickers):
        rec = rates.get(b.upper()) or rates.get(b.replace(".", " ").upper())
        if rec is not None:
            fee_bps = float(rec["borrow_fee_bps_ann"])
            fees[j] = fee_bps
            if fee_bps > 500.0 or int(rec.get("available_shares", 0)) < 1000:
                htb_block[j] = True
    return fees, htb_block


def simulate_with_per_name_slb(
    panel: bl.MarketPanel,
    target_w: np.ndarray,
    slb_fees_bps: np.ndarray,
    htb_block: np.ndarray,
    *,
    nav_usd: float = 10_000.0,
    max_gross: float = 2.0,
    cost_multiplier: float = 1.0,
) -> dict[str, Any]:
    """Simulate $10k IBKR account enforcing E4.2 HTB block (>500bps) & per-ticker live SLB borrow fees."""
    W = target_w.copy()
    # Block short legs on HTB names (>500 bps/yr or <1000 shares available)
    W[:, htb_block] = np.maximum(W[:, htb_block], 0.0)
    sim = bl.simulate_weights(
        panel, W, nav_usd=nav_usd, max_gross=max_gross, borrow_bps_ann=0.0, cost_multiplier=cost_multiplier
    )
    W_prev = np.zeros_like(sim["weights"])
    W_prev[1:] = sim["weights"][:-1]
    short_w = np.maximum(-W_prev, 0.0)
    # Apply exact per-stock live IBKR SLB borrow rate (clamped [25bps, 500bps] * cost_multiplier)
    eff_rates = np.clip(slb_fees_bps, 25.0, 500.0) * cost_multiplier / 10_000.0 / 252.0
    borrow_daily = short_w @ eff_rates
    sim["net_ret"] = np.clip(sim["net_ret"] - borrow_daily, -0.95, 5.0)
    return sim


def main() -> int:
    panel = bl.load_panel()
    with bl.TEST_LOG_PATH.open("r", encoding="utf-8") as fh:
        all_rows = list(csv.DictReader(fh))
    n_total_variants = len(all_rows)
    print(f"Total pre-registered variants in test_log.csv: {n_total_variants}")

    sleeves = {sid: load_sleeve_result(sid) for sid in CORE5_FINRA_SLEEVES}
    is_dates = sleeves[CORE5_FINRA_SLEEVES[0]]["is_dates"]
    oos_dates = sleeves[CORE5_FINRA_SLEEVES[0]]["oos_dates"]

    is_mask = np.array([bl.IS_START_5Y <= d <= bl.IS_END_5Y for d in panel.dates])
    oos_mask = np.array([bl.OOS_START_5Y <= d <= bl.OOS_END_5Y for d in panel.dates])
    spx_is = panel.benchmarks["SPXT_Index"][is_mask]
    spx_oos = panel.benchmarks["SPXT_Index"][oos_mask]

    R_is_all = np.column_stack([np.array(sleeves[s]["is_r_net"]) for s in CORE5_FINRA_SLEEVES])
    R_oos_all = np.column_stack([np.array(sleeves[s]["oos_r_net"]) for s in CORE5_FINRA_SLEEVES])
    R_oos2_all = np.column_stack([np.array(sleeves[s]["oos_r_net_2x"]) for s in CORE5_FINRA_SLEEVES])
    G_full_all = np.column_stack([np.array(sleeves[s]["full_gross_exp"]) for s in CORE5_FINRA_SLEEVES])
    G_is_all = G_full_all[is_mask]
    G_oos_all = G_full_all[oos_mask]

    # Pairwise OOS correlation matrix for Core-4 FINRA
    corr_oos4 = np.corrcoef(R_oos_all[:, :4].T)
    off4 = corr_oos4[~np.eye(4, dtype=bool)]
    core4_max_corr = float(np.max(np.abs(off4)))
    print(f"\n=== CORE-4 (+ FINRA RegSHO) OOS CORRELATION MATRIX (max |corr| = {core4_max_corr:.3f}) ===")
    for i, s in enumerate(CORE4_FINRA_SLEEVES):
        row_s = " ".join(f"{corr_oos4[i, j]:+8.3f}" for j in range(4))
        print(f"  {s:32s}: {row_s}")

    # Build weight matrices + FINRA peer-relative short flow
    W_map = t10.build_core_weight_matrices(panel)
    W_map["regsho_subsector_rel_short_ls"] = t11.build_regsho_subsector_rel_short_ls(panel)
    slb_fees, htb_block = build_slb_borrow_vector(panel)
    print(f"\n[LIVE IBKR SLB] HTB blocked tickers (>500bps or <1k avail): {int(np.sum(htb_block))}/184")

    def fit_reg_kelly(sleeve_list: list[str], target_vol: float = 0.25) -> np.ndarray:
        idxs = [CORE5_FINRA_SLEEVES.index(s) for s in sleeve_list]
        R_is = R_is_all[:, idxs]
        G_is = G_is_all[:, idxs]
        w_rk = bl.regularized_fractional_kelly(
            R_is,
            kelly_fraction=0.50,
            mean_shrinkage=0.55,
            cov_shrinkage=0.25,
            target_ann_vol=target_vol,
            max_single_share=0.40,
        )
        avg_g = float(np.mean(G_is @ w_rk))
        if avg_g > 1.90:
            w_rk = w_rk * (1.90 / avg_g)
        return w_rk

    configs = [
        ("Core3_RegKelly_RegT", CORE3_SLEEVES, fit_reg_kelly(CORE3_SLEEVES, target_vol=0.25)),
        ("Core4_FINRA_RegKelly_RegT", CORE4_FINRA_SLEEVES, fit_reg_kelly(CORE4_FINRA_SLEEVES, target_vol=0.25)),
        ("Core5_FINRA_RegKelly_RegT", CORE5_FINRA_SLEEVES, fit_reg_kelly(CORE5_FINRA_SLEEVES, target_vol=0.25)),
    ]

    portfolios_out: dict[str, Any] = {}
    print("\n=== WAVE 3 IS-FITTED REGULARIZED KELLY PORTFOLIOS (DAILY GROSS <= 2.00x) ===")
    for pname, slist, w_vec in configs:
        idxs = [CORE5_FINRA_SLEEVES.index(s) for s in slist]
        r_is_c, g_is_c = t10.simulate_clamped_sleeve_blend(R_is_all[:, idxs], G_is_all[:, idxs], w_vec, max_gross=2.0)
        r_oos_c, g_oos_c = t10.simulate_clamped_sleeve_blend(R_oos_all[:, idxs], G_oos_all[:, idxs], w_vec, max_gross=2.0)
        r_oos2_c, _ = t10.simulate_clamped_sleeve_blend(R_oos2_all[:, idxs], G_oos_all[:, idxs], w_vec, max_gross=2.0)

        st_is = portfolio_stats(r_is_c, spx_is, is_dates, n_total_variants, g_is_c)
        st_oos = portfolio_stats(r_oos_c, spx_oos, oos_dates, n_total_variants, g_oos_c)
        st_oos2 = portfolio_stats(r_oos2_c, spx_oos, oos_dates, n_total_variants, g_oos_c)
        w_dict = {n: round(float(wv), 4) for n, wv in zip(slist, w_vec)}
        portfolios_out[pname] = {
            "mode": "sleeve_clamped_regt",
            "weights": w_dict,
            "is": st_is,
            "oos": st_oos,
            "oos_2x_cost": st_oos2,
        }
        print(f"\n  [{pname}] weights={w_dict}")
        print(
            f"    IS  (3y): CAGR={st_is['cagr_pct']:+6.1f}% Vol={st_is['vol_pct']:4.1f}% "
            f"SR={st_is['sharpe_net']:+5.2f} DD={st_is['max_dd_pct']:6.1f}% MaxG={st_is['max_gross']:.2f}x"
        )
        print(
            f"    OOS (2y): CAGR={st_oos['cagr_pct']:+6.1f}% Vol={st_oos['vol_pct']:4.1f}% "
            f"SR={st_oos['sharpe_net']:+5.2f} (2x={st_oos2['sharpe_net']:+5.2f}, exTop5={st_oos['sharpe_ex_top5_dates']:+5.2f}) "
            f"DSR(N={n_total_variants})={st_oos['dsr_prob']:.3f} DD={st_oos['max_dd_pct']:6.1f}% MaxG={st_oos['max_gross']:.2f}x "
            f"Beta={st_oos['beta_spx']:+4.2f} Alpha={st_oos['alpha_ann_pct']:+5.1f}% $10k->${st_oos['end_wealth_10k_usd']:,.0f}"
        )

        # True Unified $10k IBKR Netted Simulation (+ $250 deadband + 2.00x hard cap)
        W_combo_raw = np.zeros_like(panel.ret)
        for sname, wv in zip(slist, w_vec):
            W_combo_raw += wv * W_map[sname]
        is_net_gross_mean = float(np.mean(np.sum(np.abs(W_combo_raw[is_mask]), axis=1)))
        net_scale = min(1.85 / max(is_net_gross_mean, 0.1), 1.6)
        W_combo_scaled = np.clip(W_combo_raw * net_scale, -0.20, 0.20)
        W_combo_db = bl.apply_rebalance_deadband(W_combo_scaled, deadband_w=0.025, max_gross=2.0)

        # Conservative harsh 200bps borrow
        sim1 = bl.simulate_weights(panel, W_combo_db, nav_usd=10_000.0, max_gross=2.0, borrow_bps_ann=200.0, cost_multiplier=1.0)
        sim2 = bl.simulate_weights(panel, W_combo_db, nav_usd=10_000.0, max_gross=2.0, borrow_bps_ann=200.0, cost_multiplier=2.0)

        # Live IBKR SLB per-ticker borrow + HTB >500bps block
        sim_slb1 = simulate_with_per_name_slb(panel, W_combo_db, slb_fees, htb_block, nav_usd=10_000.0, max_gross=2.0, cost_multiplier=1.0)
        sim_slb2 = simulate_with_per_name_slb(panel, W_combo_db, slb_fees, htb_block, nav_usd=10_000.0, max_gross=2.0, cost_multiplier=2.0)

        st_is_n = portfolio_stats(sim1["net_ret"][is_mask], spx_is, is_dates, n_total_variants, sim1["gross_exposure"][is_mask])
        st_oos_n = portfolio_stats(sim1["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim1["gross_exposure"][oos_mask])
        st_oos2_n = portfolio_stats(sim2["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim1["gross_exposure"][oos_mask])
        st_oos_slb = portfolio_stats(sim_slb1["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim_slb1["gross_exposure"][oos_mask])
        st_oos_slb2 = portfolio_stats(sim_slb2["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim_slb1["gross_exposure"][oos_mask])

        to_ann_oos = round(float(np.mean(sim1["turnover_oneway"][oos_mask]) * 252.0), 2)
        active_pos_oos = round(float(np.mean(np.sum(np.abs(sim1["weights"][oos_mask]) > 1e-4, axis=1))), 1)

        net_name = f"{pname}_Netted10k"
        portfolios_out[net_name] = {
            "mode": "unified_netted_10k_deadband_200bps",
            "weights": w_dict,
            "is_net_scale": round(net_scale, 4),
            "oos_turnover_ann": to_ann_oos,
            "oos_avg_active_positions": active_pos_oos,
            "is": st_is_n,
            "oos": st_oos_n,
            "oos_2x_cost": st_oos2_n,
            "oos_live_slb_borrow": st_oos_slb,
            "oos_live_slb_2x_cost": st_oos_slb2,
        }
        print(f"  [{net_name}] net_scale={net_scale:.3f} | avg_pos={active_pos_oos} | OOS_TO={to_ann_oos}x")
        print(
            f"    IS  (3y, 200bps): CAGR={st_is_n['cagr_pct']:+6.1f}% Vol={st_is_n['vol_pct']:4.1f}% "
            f"SR={st_is_n['sharpe_net']:+5.2f} DD={st_is_n['max_dd_pct']:6.1f}% MaxG={st_is_n['max_gross']:.2f}x"
        )
        print(
            f"    OOS (2y, 200bps): CAGR={st_oos_n['cagr_pct']:+6.1f}% Vol={st_oos_n['vol_pct']:4.1f}% "
            f"SR={st_oos_n['sharpe_net']:+5.2f} (2x={st_oos2_n['sharpe_net']:+5.2f}, exTop5={st_oos_n['sharpe_ex_top5_dates']:+5.2f}) "
            f"DSR(N={n_total_variants})={st_oos_n['dsr_prob']:.3f} DD={st_oos_n['max_dd_pct']:6.1f}% MaxG={st_oos_n['max_gross']:.2f}x "
            f"Beta={st_oos_n['beta_spx']:+4.2f} Alpha={st_oos_n['alpha_ann_pct']:+5.1f}% $10k->${st_oos_n['end_wealth_10k_usd']:,.0f}"
        )
        print(
            f"    OOS (Live SLB)  : CAGR={st_oos_slb['cagr_pct']:+6.1f}% Vol={st_oos_slb['vol_pct']:4.1f}% "
            f"SR={st_oos_slb['sharpe_net']:+5.2f} (2x={st_oos_slb2['sharpe_net']:+5.2f}, exTop5={st_oos_slb['sharpe_ex_top5_dates']:+5.2f}) "
            f"DSR(N={n_total_variants})={st_oos_slb['dsr_prob']:.3f} DD={st_oos_slb['max_dd_pct']:6.1f}% $10k->${st_oos_slb['end_wealth_10k_usd']:,.0f} | "
            f"Yrs={st_oos_slb['by_year']}"
        )

    # Select flagship STRICTLY by IS Sharpe among netted $10k portfolios (ZERO OOS peeking!)
    netted_names = [k for k in portfolios_out if k.endswith("_Netted10k")]
    flagship = max(netted_names, key=lambda k: portfolios_out[k]["is"]["sharpe_net"])
    print(f"\n[IS-SELECTED FLAGSHIP (ZERO OOS PEEKING)] {flagship}")

    out_summary = {
        "n_total_variants": n_total_variants,
        "core4_finra_sleeves": CORE4_FINRA_SLEEVES,
        "corr_oos": np.round(corr_oos4, 4).tolist(),
        "core_max_pairwise_corr_oos": round(core4_max_corr, 4),
        "flagship_portfolio": flagship,
        "portfolios": portfolios_out,
    }
    out_path = bl.RESULTS_DIR / "portfolio_reg_kelly_summary.json"
    out_path.write_text(json.dumps(out_summary, indent=2), encoding="utf-8")
    print(f"Saved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
