#!/usr/bin/env python3
"""Step 2/3 Test 07: Joint Fractional-Kelly Portfolio Assembly, Correlation Matrix,
Deflated Sharpe Ratio (DSR across all variants), Leave-Top-5-Out, and Regime Checks.

CRITICAL ZERO-LEAKAGE RULE:
  All sleeve selection and Joint Kelly weights are fitted STRICTLY on In-Sample
  (2021-12-01 to 2024-11-30) and then frozen and evaluated untouched on
  Out-of-Sample (2024-12-01 to 2026-11-27).
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import backtest_lib as bl


# Candidate sleeves evaluated for IS->OOS portfolio combination
CANDIDATE_SLEEVES = [
    "val_subsector_ev_sales_ls",
    "si_level_dtc_ls",
    "quality_trend_regime_long",
    "imp_margin_expand_ls",
    "imp_rev_composite_long",
]


def load_sleeve_result(sid: str) -> dict[str, Any]:
    return json.loads((bl.RESULTS_DIR / f"{sid}.json").read_text(encoding="utf-8"))


def portfolio_stats(
    r: np.ndarray,
    spx: np.ndarray,
    dates: list[str],
    n_trials_total: int,
    gross_series: np.ndarray | None = None,
) -> dict[str, Any]:
    T = len(r)
    eq = np.cumprod(1.0 + r)
    yrs = T / 252.0
    cagr = (eq[-1] ** (1.0 / yrs) - 1.0) if eq[-1] > 0 else -1.0
    vol = float(np.std(r, ddof=1) * math.sqrt(252.0))
    mean_ann = float(np.mean(r) * 252.0)
    sr = mean_ann / vol if vol > 1e-10 else 0.0
    neg = r[r < 0]
    down_v = float(np.std(neg, ddof=1) * math.sqrt(252.0)) if len(neg) > 2 else vol
    sortino = mean_ann / down_v if down_v > 1e-10 else 0.0
    peak = np.maximum.accumulate(eq)
    dd = eq / peak - 1.0
    mdd = float(np.min(dd))
    hit = float(np.mean(r > 0)) * 100.0

    # Leave-top-5-best-dates-out Sharpe (concentration check)
    idx_top5 = set(np.argsort(r)[-5:].tolist())
    r_ex5 = np.array([val for i, val in enumerate(r) if i not in idx_top5])
    sr_ex5 = (float(np.mean(r_ex5) * 252.0) / float(np.std(r_ex5, ddof=1) * math.sqrt(252.0))) if len(r_ex5) > 20 else 0.0

    # Beta & Alpha vs SPXT
    ok = np.isfinite(spx) & np.isfinite(r)
    cov = np.cov(r[ok], spx[ok])[0, 1]
    beta = float(cov / np.var(spx[ok], ddof=1)) if np.var(spx[ok], ddof=1) > 1e-12 else 0.0
    alpha = float((np.mean(r[ok]) - beta * np.mean(spx[ok])) * 252.0)

    # Calendar-year breakdown
    by_yr: dict[str, list[float]] = {}
    for d_s, rv in zip(dates, r):
        yr = d_s[:4]
        by_yr.setdefault(yr, []).append(float(rv))
    yr_stats = {}
    for yr, vals in sorted(by_yr.items()):
        arr = np.array(vals)
        eq_y = float(np.prod(1.0 + arr) - 1.0)
        sd_y = float(np.std(arr, ddof=1) * math.sqrt(252.0)) if len(arr) > 5 else 0.0
        sr_y = float(np.mean(arr) * 252.0 / sd_y) if sd_y > 1e-10 else 0.0
        yr_stats[yr] = {"ret_pct": round(eq_y * 100.0, 2), "sharpe": round(sr_y, 2), "days": len(vals)}

    dsr = bl.deflated_sharpe_ratio(r, n_trials=n_trials_total)
    return {
        "cagr_pct": round(cagr * 100.0, 2),
        "vol_pct": round(vol * 100.0, 2),
        "sharpe_net": round(sr, 3),
        "sharpe_ex_top5_dates": round(sr_ex5, 3),
        "sortino": round(sortino, 3),
        "max_dd_pct": round(mdd * 100.0, 2),
        "hit_rate_pct": round(hit, 2),
        "beta_spx": round(beta, 3),
        "alpha_ann_pct": round(alpha * 100.0, 2),
        "dsr_prob": round(dsr, 4),
        "avg_gross": round(float(np.mean(gross_series)), 3) if gross_series is not None else None,
        "max_gross": round(float(np.max(gross_series)), 3) if gross_series is not None else None,
        "by_year": yr_stats,
        "end_wealth_10k_usd": round(10_000.0 * float(eq[-1]), 2),
    }


def main() -> int:
    panel = bl.load_panel()
    with bl.TEST_LOG_PATH.open("r", encoding="utf-8") as fh:
        all_rows = list(csv.DictReader(fh))
    n_total_variants = len(all_rows)
    print(f"Total pre-registered variants in test_log.csv: {n_total_variants}")

    # Load candidate sleeves
    sleeves = {sid: load_sleeve_result(sid) for sid in CANDIDATE_SLEEVES}

    # Build aligned IS, OOS, OOS_2x, and Full return + gross matrices
    is_dates = sleeves[CANDIDATE_SLEEVES[0]]["is_dates"]
    oos_dates = sleeves[CANDIDATE_SLEEVES[0]]["oos_dates"]
    full_dates = sleeves[CANDIDATE_SLEEVES[0]]["full_dates"]

    R_is = np.column_stack([np.array(sleeves[s]["is_r_net"]) for s in CANDIDATE_SLEEVES])
    R_oos = np.column_stack([np.array(sleeves[s]["oos_r_net"]) for s in CANDIDATE_SLEEVES])
    R_oos2 = np.column_stack([np.array(sleeves[s]["oos_r_net_2x"]) for s in CANDIDATE_SLEEVES])
    G_full = np.column_stack([np.array(sleeves[s]["full_gross_exp"]) for s in CANDIDATE_SLEEVES])

    is_mask = np.array([bl.IS_START_5Y <= d <= bl.IS_END_5Y for d in panel.dates])
    oos_mask = np.array([bl.OOS_START_5Y <= d <= bl.OOS_END_5Y for d in panel.dates])
    spx_is = panel.benchmarks["SPXT_Index"][is_mask]
    spx_oos = panel.benchmarks["SPXT_Index"][oos_mask]
    G_is = G_full[is_mask]
    G_oos = G_full[oos_mask]

    # 1. Print OOS & IS Correlation Matrices across candidate sleeves
    corr_is = np.corrcoef(R_is.T)
    corr_oos = np.corrcoef(R_oos.T)
    print("\n=== OOS PAIRWISE CORRELATION MATRIX (5 Candidate Sleeves) ===")
    short_lbls = [s[:18] for s in CANDIDATE_SLEEVES]
    print(" " * 20 + " ".join(f"{l:>14s}" for l in short_lbls))
    for i, s in enumerate(CANDIDATE_SLEEVES):
        row_str = " ".join(f"{corr_oos[i, j]:+14.3f}" for j in range(len(CANDIDATE_SLEEVES)))
        print(f"{s[:18]:20s}{row_str}")

    # 2. Compute DSR for each individual candidate sleeve on OOS (accounting for ALL variants tried)
    print("\n=== INDIVIDUAL CANDIDATE SLEEVE OOS DIAGNOSTICS (DSR adjusted for N_trials) ===")
    indiv_diag = {}
    for i, s in enumerate(CANDIDATE_SLEEVES):
        st = portfolio_stats(R_oos[:, i], spx_oos, oos_dates, n_total_variants, G_oos[:, i])
        indiv_diag[s] = st
        print(
            f"  {s:28s} | OOS SR={st['sharpe_net']:+5.2f} (exTop5={st['sharpe_ex_top5_dates']:+5.2f}) | "
            f"DSR(N={n_total_variants})={st['dsr_prob']:.3f} | CAGR={st['cagr_pct']:+6.1f}% DD={st['max_dd_pct']:6.1f}% | "
            f"Yrs={st['by_year']}"
        )

    # 3. Core 3-Sleeve Orthogonal Portfolio (Val EV/Sales + Short-Interest DTC + Quality-Trend Regime)
    # Weights fitted STRICTLY on IS (2021-12..2024-11), evaluated untouched on OOS!
    core3 = ["val_subsector_ev_sales_ls", "si_level_dtc_ls", "quality_trend_regime_long"]
    idx3 = [CANDIDATE_SLEEVES.index(s) for s in core3]
    R3_is = R_is[:, idx3]
    R3_oos = R_oos[:, idx3]
    R3_oos2 = R_oos2[:, idx3]
    G3_is = G_is[:, idx3]
    G3_oos = G_oos[:, idx3]

    # Method A: IS Inverse-Vol Equal-Risk-Contribution (scaled so avg gross <= 1.85 Reg-T & target vol <= 30%)
    iv3_is = 1.0 / np.std(R3_is, axis=0, ddof=1)
    iv3_is /= np.sum(iv3_is)
    # Scale for Reg-T gross cap: average combined gross <= 1.80x
    avg_g_unit = float(np.mean(G3_is @ iv3_is))
    scale_regt_iv = min(1.80 / max(avg_g_unit, 0.1), 1.8)
    # Also check IS vol -> scale toward 25-30% vol within Reg-T 1.90x cap
    w_iv_regt = iv3_is * scale_regt_iv

    # Method B: IS Joint Fractional Kelly (0.5x Kelly, capped at Reg-T gross <= 1.90x and target IS vol <= 30%)
    w_kelly_raw = bl.joint_kelly_weights(R3_is, kelly_fraction=0.5, max_sum_weights=1.35, max_single_sleeve=0.80)
    # Enforce Reg-T gross cap strictly on IS mean gross <= 1.85x and IS vol <= 30%
    is_port_k = R3_is @ w_kelly_raw
    is_vol_k = float(np.std(is_port_k, ddof=1) * math.sqrt(252.0))
    is_gross_k = float(np.mean(G3_is @ w_kelly_raw))
    scale_k = min(0.28 / max(is_vol_k, 1e-6), 1.85 / max(is_gross_k, 1e-6), 1.5)
    w_kelly_regt = w_kelly_raw * scale_k

    # Method C: 5-Sleeve Joint Fractional Kelly (all 5 candidates fitted strictly on IS!)
    w_kelly5_raw = bl.joint_kelly_weights(R_is, kelly_fraction=0.5, max_sum_weights=1.35, max_single_sleeve=0.70)
    is_vol_k5 = float(np.std(R_is @ w_kelly5_raw, ddof=1) * math.sqrt(252.0))
    is_gross_k5 = float(np.mean(G_is @ w_kelly5_raw))
    scale_k5 = min(0.28 / max(is_vol_k5, 1e-6), 1.85 / max(is_gross_k5, 1e-6), 1.5)
    w_kelly5_regt = w_kelly5_raw * scale_k5

    # Benchmark: Buy & Hold SPXT_Index (1.0x)
    spx_is_st = portfolio_stats(np.where(np.isfinite(spx_is), spx_is, 0.0), spx_is, is_dates, 1)
    spx_oos_st = portfolio_stats(np.where(np.isfinite(spx_oos), spx_oos, 0.0), spx_oos, oos_dates, 1)

    portfolios = {
        "Core3_InvVol_RegT": (core3, w_iv_regt, R3_is, R3_oos, R3_oos2, G3_is, G3_oos),
        "Core3_HalfKelly_RegT": (core3, w_kelly_regt, R3_is, R3_oos, R3_oos2, G3_is, G3_oos),
        "All5_HalfKelly_RegT": (CANDIDATE_SLEEVES, w_kelly5_regt, R_is, R_oos, R_oos2, G_is, G_oos),
    }

    summary_out: dict[str, Any] = {
        "n_total_variants": n_total_variants,
        "corr_is": np.round(corr_is, 4).tolist(),
        "corr_oos": np.round(corr_oos, 4).tolist(),
        "candidate_sleeves": CANDIDATE_SLEEVES,
        "individual_oos": indiv_diag,
        "spx_benchmark": {"is": spx_is_st, "oos": spx_oos_st},
        "portfolios": {},
    }

    print("\n=== COMBINED PORTFOLIOS (IS-FITTED WEIGHTS, STRICTLY FROZEN FOR OOS) ===")
    for pname, (names, w, r_i, r_o, r_o2, g_i, g_o) in portfolios.items():
        st_is = portfolio_stats(r_i @ w, spx_is, is_dates, n_total_variants, g_i @ w)
        st_oos = portfolio_stats(r_o @ w, spx_oos, oos_dates, n_total_variants, g_o @ w)
        st_oos2 = portfolio_stats(r_o2 @ w, spx_oos, oos_dates, n_total_variants, g_o @ w)
        w_dict = {n: round(float(wv), 4) for n, wv in zip(names, w)}
        summary_out["portfolios"][pname] = {
            "weights": w_dict,
            "is": st_is,
            "oos": st_oos,
            "oos_2x_cost": st_oos2,
        }
        print(f"\n  [{pname}] weights={w_dict}")
        print(
            f"    IS  (3y): CAGR={st_is['cagr_pct']:+6.1f}% Vol={st_is['vol_pct']:4.1f}% "
            f"SR={st_is['sharpe_net']:+5.2f} DD={st_is['max_dd_pct']:6.1f}% Gross={st_is['avg_gross']:.2f}x"
        )
        print(
            f"    OOS (2y): CAGR={st_oos['cagr_pct']:+6.1f}% Vol={st_oos['vol_pct']:4.1f}% "
            f"SR={st_oos['sharpe_net']:+5.2f} (2xCost={st_oos2['sharpe_net']:+5.2f}, exTop5={st_oos['sharpe_ex_top5_dates']:+5.2f}) "
            f"DSR={st_oos['dsr_prob']:.3f} DD={st_oos['max_dd_pct']:6.1f}% Beta={st_oos['beta_spx']:+4.2f} "
            f"Alpha={st_oos['alpha_ann_pct']:+5.1f}% $10k->${st_oos['end_wealth_10k_usd']:,.0f}"
        )
        print(f"    OOS by year: {st_oos['by_year']}")

    print(
        f"\n  [SPXT Benchmark] IS: CAGR={spx_is_st['cagr_pct']:+5.1f}% SR={spx_is_st['sharpe_net']:+5.2f} DD={spx_is_st['max_dd_pct']:6.1f}% | "
        f"OOS: CAGR={spx_oos_st['cagr_pct']:+5.1f}% SR={spx_oos_st['sharpe_net']:+5.2f} DD={spx_oos_st['max_dd_pct']:6.1f}%"
    )

    # Save portfolio summary to work/results/portfolio_kelly_summary.json
    (bl.RESULTS_DIR / "portfolio_kelly_summary.json").write_text(
        json.dumps(summary_out, indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
