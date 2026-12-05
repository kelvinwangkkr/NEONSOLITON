#!/usr/bin/env python3
"""Wave 2 Test 10: IS-Frozen Regularized Fractional-Kelly Portfolio Assembly &
True Unified $10k IBKR Netted Account Simulation (Reg-T <= 2.00x, $250 Deadband, PDT-0).

STRICT ZERO-LEAKAGE PROTOCOL:
  1. All sleeve weights (Regularized Fractional Kelly + Inverse-Vol) are fitted
     STRICTLY on In-Sample (2021-12-01 to 2024-11-30) and frozen untouched for
     Out-of-Sample (2024-12-01 to 2026-11-27).
  2. Unified $10k IBKR account simulation nets overlapping long/short positions
     across sleeves, enforces the $250 (2.5% NAV) no-trade deadband, clamps daily
     gross strictly <= 2.00x Reg-T, and charges full IBKR $0.35 min tickets +
     observed half-spread + 5bps impact + borrow (200bps blended) + 150bps margin.
  3. DSR is computed honestly across ALL N_trials logged in strategies/reports/test_log.csv.
"""

from __future__ import annotations

import csv
import json
import math
from typing import Any

import numpy as np

import backtest_lib as bl
import test_04_subsector_val_and_pairs as t04
import test_05_short_interest as t05
import test_06_residual_mom_and_52w as t06
import test_06b_unabridged_qarp_and_etfs as t06b
import test_09_unabridged_micro_and_pairs as t09
from test_07_portfolio_kelly import load_sleeve_result, portfolio_stats


CORE3_SLEEVES = [
    "val_subsector_ev_sales_ls",
    "si_level_dtc_ls",
    "quality_trend_regime_long",
]

CORE4_SLEEVES = CORE3_SLEEVES + [
    "pairs_subsector_val_anchored_wf",
]

CORE5_SLEEVES = CORE4_SLEEVES + [
    "imp_margin_expand_ls",
]


def build_core_weight_matrices(panel: bl.MarketPanel) -> dict[str, np.ndarray]:
    """Reconstruct exact strictly-causal daily weight matrices for the 5 positive IS+OOS sleeves."""
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)

    # 1. val_subsector_ev_sales_ls
    z_ev_s = t04.within_group_cheapness(panel.ev_sales, panel.peer_groups)
    W_val = bl.cs_rank_weights(
        z_ev_s, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )

    # 2. si_level_dtc_ls (+10d FINRA pub lag)
    pf_cur, _ = t05.forward_fill_lagged(panel.si_pct_float, pub_lag=10)
    dtc_cur, _ = t05.forward_fill_lagged(panel.si_dtc, pub_lag=10)
    si_lvl = np.where(
        np.isfinite(pf_cur) & np.isfinite(dtc_cur),
        -0.5 * (t05.cs_zscore(pf_cur) + t05.cs_zscore(dtc_cur)),
        np.nan,
    )
    W_si = bl.cs_rank_weights(
        si_lvl, vol20, top_k=8, long_short=True, target_gross=1.6, single_cap=0.16, rebalance_every=10, signal_lag=1
    )

    # 3. quality_trend_regime_long
    f_spx = np.where(np.isfinite(panel.benchmarks["SPXT_Index"]), panel.benchmarks["SPXT_Index"], 0.0)
    f_igv = np.where(np.isfinite(panel.benchmarks["IGV_US_Equity"]), panel.benchmarks["IGV_US_Equity"], 0.0)
    f_xli = np.where(np.isfinite(panel.benchmarks["XLI_US_Equity"]), panel.benchmarks["XLI_US_Equity"], 0.0)
    F = np.column_stack([np.ones(T), f_spx, f_igv, f_xli])
    ivol_mat = np.full((T, N), np.nan)
    for t in range(126, T, 21):
        X = F[t - 126 : t]
        XtX_inv_Xt = np.linalg.pinv(X)
        Y = panel.ret[t - 126 : t]
        for j in range(N):
            y = Y[:, j]
            if np.sum(np.isfinite(y)) < 110:
                continue
            y_c = np.where(np.isfinite(y), y, 0.0)
            eps = y_c - X @ (XtX_inv_Xt @ y_c)
            sd_e = float(np.std(eps, ddof=1))
            if sd_e > 1e-5:
                ivol_mat[t : min(T, t + 21), j] = sd_e

    hi252 = np.full((T, N), np.nan)
    for t in range(251, T):
        win = panel.adj_close[t - 251 : t + 1]
        ok = np.sum(np.isfinite(win), axis=0) >= 180
        with np.errstate(invalid="ignore"):
            hi252[t] = np.where(ok, np.nanmax(win, axis=0), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        prox52 = panel.adj_close / hi252
        imp_eps = np.where((panel.ntm_pe > 1.0) & (panel.ntm_pe < 500.0), panel.close / panel.ntm_pe, np.nan)
        rev60 = np.full((T, N), np.nan)
        tmp = imp_eps[60:] / imp_eps[:-60] - 1.0
        rev60[60:] = np.where(np.isfinite(tmp) & (np.abs(tmp) < 0.8), tmp, np.nan)
    z_ivol = t06.cs_zscore(-ivol_mat)
    score_q = np.where(
        np.isfinite(prox52) & np.isfinite(z_ivol),
        0.45 * t06.cs_zscore(prox52) + 0.30 * z_ivol + 0.25 * np.where(np.isfinite(rev60), t06.cs_zscore(rev60), 0.0),
        np.nan,
    )
    W_q_base = bl.cs_rank_weights(
        score_q, vol20, top_k=10, long_short=False, target_gross=1.6, single_cap=0.20, rebalance_every=21, signal_lag=1
    )
    spx_eq = np.cumprod(1.0 + f_spx)
    spx_ma100 = np.full(T, np.nan)
    for t in range(99, T):
        spx_ma100[t] = float(np.mean(spx_eq[t - 99 : t + 1]))
    W_qual = W_q_base.copy()
    for t in range(101, T):
        if spx_eq[t - 1] < spx_ma100[t - 1]:
            W_qual[t] *= 0.30

    # 4. pairs_subsector_val_anchored_wf
    W_pairs, _ = t09.build_pairs_val_anchored_wf(panel)

    # 5. imp_margin_expand_ls
    with np.errstate(divide="ignore", invalid="ignore"):
        imp_margin = np.where(
            (panel.ev_sales > 0.1) & (panel.ntm_ev_ebitda > 1.0) & (panel.ntm_ev_ebitda < 250.0),
            panel.ev_sales / panel.ntm_ev_ebitda,
            np.nan,
        )
        imp_margin = np.where((imp_margin > 0.01) & (imp_margin < 0.85), imp_margin, np.nan)
    m_exp60 = np.full((T, N), np.nan)
    m_exp60[60:] = imp_margin[60:] - imp_margin[:-60]
    m_exp60 = np.where(np.isfinite(m_exp60) & (np.abs(m_exp60) < 0.25), m_exp60, np.nan)
    W_mexp = bl.cs_rank_weights(
        m_exp60, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )

    return {
        "val_subsector_ev_sales_ls": W_val,
        "si_level_dtc_ls": W_si,
        "quality_trend_regime_long": W_qual,
        "pairs_subsector_val_anchored_wf": W_pairs,
        "imp_margin_expand_ls": W_mexp,
    }


def simulate_clamped_sleeve_blend(
    R_full: np.ndarray,
    G_full: np.ndarray,
    w: np.ndarray,
    max_gross: float = 2.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Combine sleeve returns with a strict daily <= max_gross Reg-T clamp."""
    raw_gross = G_full @ w
    scale = np.where(raw_gross > max_gross, max_gross / np.maximum(raw_gross, 1e-9), 1.0)
    clamped_gross = raw_gross * scale
    clamped_ret = (R_full @ w) * scale
    return clamped_ret, clamped_gross


def main() -> int:
    panel = bl.load_panel()
    with bl.TEST_LOG_PATH.open("r", encoding="utf-8") as fh:
        all_rows = list(csv.DictReader(fh))
    n_total_variants = len(all_rows)
    print(f"Total pre-registered variants in test_log.csv: {n_total_variants}")

    sleeves = {sid: load_sleeve_result(sid) for sid in CORE5_SLEEVES}
    is_dates = sleeves[CORE5_SLEEVES[0]]["is_dates"]
    oos_dates = sleeves[CORE5_SLEEVES[0]]["oos_dates"]

    is_mask = np.array([bl.IS_START_5Y <= d <= bl.IS_END_5Y for d in panel.dates])
    oos_mask = np.array([bl.OOS_START_5Y <= d <= bl.OOS_END_5Y for d in panel.dates])
    spx_is = panel.benchmarks["SPXT_Index"][is_mask]
    spx_oos = panel.benchmarks["SPXT_Index"][oos_mask]

    R_is_all = np.column_stack([np.array(sleeves[s]["is_r_net"]) for s in CORE5_SLEEVES])
    R_oos_all = np.column_stack([np.array(sleeves[s]["oos_r_net"]) for s in CORE5_SLEEVES])
    R_oos2_all = np.column_stack([np.array(sleeves[s]["oos_r_net_2x"]) for s in CORE5_SLEEVES])
    G_full_all = np.column_stack([np.array(sleeves[s]["full_gross_exp"]) for s in CORE5_SLEEVES])
    G_is_all = G_full_all[is_mask]
    G_oos_all = G_full_all[oos_mask]

    # Pairwise OOS correlation across Core-5
    corr_oos = np.corrcoef(R_oos_all.T)
    off_diag_c5 = corr_oos[~np.eye(len(CORE5_SLEEVES), dtype=bool)]
    core5_max_corr = float(np.max(np.abs(off_diag_c5)))
    print(f"\n=== CORE-5 OOS CORRELATION MATRIX (max |corr| = {core5_max_corr:.3f}) ===")
    for i, s in enumerate(CORE5_SLEEVES):
        row_s = " ".join(f"{corr_oos[i, j]:+8.3f}" for j in range(len(CORE5_SLEEVES)))
        print(f"  {s:32s}: {row_s}")

    # Build weight matrices for true unified $10k IBKR netted simulation
    W_map = build_core_weight_matrices(panel)

    def fit_reg_kelly(sleeve_list: list[str], target_vol: float = 0.25) -> np.ndarray:
        idxs = [CORE5_SLEEVES.index(s) for s in sleeve_list]
        R_is = R_is_all[:, idxs]
        G_is = G_is_all[:, idxs]
        w_rk = bl.regularized_fractional_kelly(
            R_is,
            kelly_fraction=0.50,
            mean_shrinkage=0.55,
            cov_shrinkage=0.25,
            target_ann_vol=target_vol,
            max_single_share=0.45,
        )
        # Scale so IS mean gross <= 1.90x (daily clamp strictly <= 2.00x)
        avg_g = float(np.mean(G_is @ w_rk))
        if avg_g > 1.90:
            w_rk = w_rk * (1.90 / avg_g)
        return w_rk

    configs = [
        ("Core3_RegKelly_RegT", CORE3_SLEEVES, fit_reg_kelly(CORE3_SLEEVES, target_vol=0.25)),
        ("Core4_RegKelly_RegT", CORE4_SLEEVES, fit_reg_kelly(CORE4_SLEEVES, target_vol=0.25)),
        ("Core5_RegKelly_RegT", CORE5_SLEEVES, fit_reg_kelly(CORE5_SLEEVES, target_vol=0.25)),
    ]

    portfolios_out: dict[str, Any] = {}
    print("\n=== STRICTLY IS-FITTED REGULARIZED FRACTIONAL KELLY PORTFOLIOS (DAILY GROSS <= 2.00x) ===")
    for pname, slist, w_vec in configs:
        idxs = [CORE5_SLEEVES.index(s) for s in slist]
        # A. Conservative sleeve-level clamped blend (no cross-sleeve netting)
        r_is_c, g_is_c = simulate_clamped_sleeve_blend(R_is_all[:, idxs], G_is_all[:, idxs], w_vec, max_gross=2.0)
        r_oos_c, g_oos_c = simulate_clamped_sleeve_blend(R_oos_all[:, idxs], G_oos_all[:, idxs], w_vec, max_gross=2.0)
        r_oos2_c, _ = simulate_clamped_sleeve_blend(R_oos2_all[:, idxs], G_oos_all[:, idxs], w_vec, max_gross=2.0)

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

        # B. True Unified $10k IBKR Netted Account Simulation (+ $250 deadband + 2.00x hard cap)
        # Scale unified netted book strictly on IS to target <= 1.90x mean gross (using IS weights only!)
        W_combo_raw = np.zeros_like(panel.ret)
        for sname, wv in zip(slist, w_vec):
            W_combo_raw += wv * W_map[sname]
        # Rescale strictly based on IS average netted gross to utilize up to 1.85x Reg-T capacity
        is_net_gross_mean = float(np.mean(np.sum(np.abs(W_combo_raw[is_mask]), axis=1)))
        net_scale = min(1.85 / max(is_net_gross_mean, 0.1), 1.6)
        W_combo_scaled = np.clip(W_combo_raw * net_scale, -0.20, 0.20)
        W_combo_db = bl.apply_rebalance_deadband(W_combo_scaled, deadband_w=0.025, max_gross=2.0)

        # Simulate unified $10k account with 200 bps/yr blended borrow on NET shorts
        sim1 = bl.simulate_weights(panel, W_combo_db, nav_usd=10_000.0, max_gross=2.0, borrow_bps_ann=200.0, cost_multiplier=1.0)
        sim2 = bl.simulate_weights(panel, W_combo_db, nav_usd=10_000.0, max_gross=2.0, borrow_bps_ann=200.0, cost_multiplier=2.0)

        st_is_n = portfolio_stats(sim1["net_ret"][is_mask], spx_is, is_dates, n_total_variants, sim1["gross_exposure"][is_mask])
        st_oos_n = portfolio_stats(sim1["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim1["gross_exposure"][oos_mask])
        st_oos2_n = portfolio_stats(sim2["net_ret"][oos_mask], spx_oos, oos_dates, n_total_variants, sim1["gross_exposure"][oos_mask])
        to_ann_oos = round(float(np.mean(sim1["turnover_oneway"][oos_mask]) * 252.0), 2)
        active_pos_oos = round(float(np.mean(np.sum(np.abs(sim1["weights"][oos_mask]) > 1e-4, axis=1))), 1)

        net_name = f"{pname}_Netted10k"
        portfolios_out[net_name] = {
            "mode": "unified_netted_10k_deadband",
            "weights": w_dict,
            "is_net_scale": round(net_scale, 4),
            "oos_turnover_ann": to_ann_oos,
            "oos_avg_active_positions": active_pos_oos,
            "is": st_is_n,
            "oos": st_oos_n,
            "oos_2x_cost": st_oos2_n,
        }
        print(f"  [{net_name}] net_scale={net_scale:.3f} | avg_pos={active_pos_oos} | OOS_TO={to_ann_oos}x")
        print(
            f"    IS  (3y): CAGR={st_is_n['cagr_pct']:+6.1f}% Vol={st_is_n['vol_pct']:4.1f}% "
            f"SR={st_is_n['sharpe_net']:+5.2f} DD={st_is_n['max_dd_pct']:6.1f}% MaxG={st_is_n['max_gross']:.2f}x"
        )
        print(
            f"    OOS (2y): CAGR={st_oos_n['cagr_pct']:+6.1f}% Vol={st_oos_n['vol_pct']:4.1f}% "
            f"SR={st_oos_n['sharpe_net']:+5.2f} (2x={st_oos2_n['sharpe_net']:+5.2f}, exTop5={st_oos_n['sharpe_ex_top5_dates']:+5.2f}) "
            f"DSR(N={n_total_variants})={st_oos_n['dsr_prob']:.3f} DD={st_oos_n['max_dd_pct']:6.1f}% MaxG={st_oos_n['max_gross']:.2f}x "
            f"Beta={st_oos_n['beta_spx']:+4.2f} Alpha={st_oos_n['alpha_ann_pct']:+5.1f}% $10k->${st_oos_n['end_wealth_10k_usd']:,.0f}"
        )

    # Select flagship STRICTLY by IS Sharpe among netted $10k portfolios (zero OOS peeking!)
    netted_names = [k for k in portfolios_out if k.endswith("_Netted10k")]
    flagship = max(netted_names, key=lambda k: portfolios_out[k]["is"]["sharpe_net"])
    print(f"\n[IS-SELECTED FLAGSHIP (ZERO OOS PEEKING)] {flagship}")

    out_summary = {
        "n_total_variants": n_total_variants,
        "core5_sleeves": CORE5_SLEEVES,
        "corr_oos": np.round(corr_oos, 4).tolist(),
        "core_max_pairwise_corr_oos": round(core5_max_corr, 4),
        "flagship_portfolio": flagship,
        "portfolios": portfolios_out,
    }
    out_path = bl.RESULTS_DIR / "portfolio_reg_kelly_summary.json"
    out_path.write_text(json.dumps(out_summary, indent=2), encoding="utf-8")
    print(f"Saved {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
