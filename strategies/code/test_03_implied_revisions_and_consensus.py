#!/usr/bin/env python3
"""Step 2 Test 03: Unabridged 5-Year Implied NTM EPS/Sales/EBITDA Revision Momentum
+ 2-Year Direct Consensus Revision Pilot.

Key insight:
  While direct consensus_history covers only 46 names over 2 years,
  close / ntm_pe == Implied NTM EPS (190 secs, 5 yr),
  close / ev_sales == Implied Forward Sales proxy (189 secs, 5 yr),
  close / ntm_ev_ebitda == Implied NTM EBITDA proxy (184 secs, 5 yr).
  We first validate the 60d % change in these implied fundamentals against actual
  consensus_history BF revisions over 2024-12..2026-11, then backtest across 5 years.

Pre-registered variants:
  1. imp_eps_rev_60d_ls: 60d % change in implied NTM EPS (close/ntm_pe), monthly L/S.
  2. imp_sales_rev_60d_ls: 60d % change in implied NTM sales (close/ev_sales), monthly L/S.
  3. imp_rev_composite_ls: Z-blend of implied EPS + Sales + EBITDA 60d revisions, monthly L/S.
  4. imp_rev_composite_long: Directional top-12 implied fundamental revision leaders, monthly long-only.
  5. direct_cons_rev_2y_ls: Direct 40d BEST_EPS_BF + BEST_SALES_BF revision on 46 names (2y split: 1y IS / 1y OOS).
"""

from __future__ import annotations

import numpy as np
import backtest_lib as bl


def pct_change_clean(arr: np.ndarray, lookback: int, clip_lim: float = 1.0) -> np.ndarray:
    T, N = arr.shape
    out = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        prev = arr[:-lookback]
        curr = arr[lookback:]
        ok = np.isfinite(prev) & np.isfinite(curr) & (prev > 0) & (curr > 0)
        chg = np.where(ok, curr / prev - 1.0, np.nan)
    # Remove extreme outliers (>100% jump likely share-split or sign flip artifact)
    chg = np.where(np.isfinite(chg) & (np.abs(chg) <= clip_lim), chg, np.nan)
    out[lookback:] = chg
    return out


def cs_zscore(mat: np.ndarray) -> np.ndarray:
    T, N = mat.shape
    out = np.full((T, N), np.nan)
    for t in range(T):
        row = mat[t]
        ok = np.isfinite(row)
        if np.sum(ok) >= 10:
            mu = np.median(row[ok])
            sd = np.std(row[ok], ddof=1)
            if sd > 1e-8:
                out[t, ok] = np.clip((row[ok] - mu) / sd, -3.0, 3.0)
    return out


def main() -> int:
    panel = bl.load_panel()
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)

    # Synthetic 5-year implied forward fundamental levels
    with np.errstate(divide="ignore", invalid="ignore"):
        imp_eps = np.where((panel.ntm_pe > 1.0) & (panel.ntm_pe < 500.0), panel.close / panel.ntm_pe, np.nan)
        imp_sales = np.where((panel.ev_sales > 0.1) & (panel.ev_sales < 150.0), panel.close / panel.ev_sales, np.nan)
        imp_ebitda = np.where((panel.ntm_ev_ebitda > 1.0) & (panel.ntm_ev_ebitda < 300.0), panel.close / panel.ntm_ev_ebitda, np.nan)

    rev_eps60 = pct_change_clean(imp_eps, 60, clip_lim=0.80)
    rev_sales60 = pct_change_clean(imp_sales, 60, clip_lim=0.60)
    rev_ebitda60 = pct_change_clean(imp_ebitda, 60, clip_lim=0.80)

    # Validation check vs actual consensus_history BF revisions (60d)
    act_eps60 = pct_change_clean(panel.best_eps_bf, 60, clip_lim=0.80)
    act_sales60 = pct_change_clean(panel.best_sales_bf, 60, clip_lim=0.60)
    m_eps = np.isfinite(rev_eps60) & np.isfinite(act_eps60)
    m_sal = np.isfinite(rev_sales60) & np.isfinite(act_sales60)
    corr_eps = float(np.corrcoef(rev_eps60[m_eps], act_eps60[m_eps])[0, 1]) if np.sum(m_eps) > 50 else 0.0
    corr_sal = float(np.corrcoef(rev_sales60[m_sal], act_sales60[m_sal])[0, 1]) if np.sum(m_sal) > 50 else 0.0
    print(f"PROXY VALIDATION vs consensus_history BF (60d): EPS corr={corr_eps:.3f} (n={int(np.sum(m_eps))}), Sales corr={corr_sal:.3f} (n={int(np.sum(m_sal))})")

    # 1. Implied NTM EPS revision L/S
    W_eps = bl.cs_rank_weights(
        rev_eps60, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "imp_eps_rev_60d_ls", "Implied_Revisions", "60d Implied NTM EPS (close/ntm_pe) rev, 21d rebal L/S",
        W_eps, notes=f"Unabridged 5yr synthetic EPS revision; corr vs BEST_EPS_BF={corr_eps:.2f}"
    )

    # 2. Implied Forward Sales revision L/S
    W_sal = bl.cs_rank_weights(
        rev_sales60, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "imp_sales_rev_60d_ls", "Implied_Revisions", "60d Implied NTM Sales (close/ev_sales) rev, 21d rebal L/S",
        W_sal, notes=f"Unabridged 5yr synthetic sales revision; corr vs BEST_SALES_BF={corr_sal:.2f}"
    )

    # 3. Composite implied fundamental revision (EPS + Sales + EBITDA z-scores)
    z_e = cs_zscore(rev_eps60)
    z_s = cs_zscore(rev_sales60)
    z_b = cs_zscore(rev_ebitda60)
    stack = np.stack([z_e, z_s, z_b], axis=0)
    with np.errstate(invalid="ignore"):
        cnt = np.sum(np.isfinite(stack), axis=0)
        comp_rev = np.where(cnt >= 1, np.nanmean(stack, axis=0), np.nan)

    W_comp_ls = bl.cs_rank_weights(
        comp_rev, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "imp_rev_composite_ls", "Implied_Revisions", "60d Composite Implied EPS+Sales+EBITDA rev, 21d rebal L/S",
        W_comp_ls, notes="Unabridged 5yr multi-metric implied revision momentum L/S"
    )

    # 4. Directional long-only fundamental revision leaders
    W_comp_long = bl.cs_rank_weights(
        comp_rev, vol20, top_k=12, long_short=False, target_gross=1.4, single_cap=0.18, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "imp_rev_composite_long", "Implied_Revisions", "Directional long top-12 Implied EPS+Sales+EBITDA rev, 21d rebal",
        W_comp_long, notes="Directional fundamental-acceleration growth sleeve"
    )

    # 5. Direct 2-year consensus_history pilot (46 names, 1y IS / 1y OOS)
    act_eps40 = pct_change_clean(panel.best_eps_bf, 40, clip_lim=0.80)
    act_sal40 = pct_change_clean(panel.best_sales_bf, 40, clip_lim=0.60)
    z_ae = cs_zscore(act_eps40)
    z_as = cs_zscore(act_sal40)
    st_a = np.stack([z_ae, z_as], axis=0)
    with np.errstate(invalid="ignore"):
        cnt_a = np.sum(np.isfinite(st_a), axis=0)
        direct_rev = np.where(cnt_a >= 1, np.nanmean(st_a, axis=0), np.nan)
    W_dir = bl.cs_rank_weights(
        direct_rev, vol20, top_k=6, long_short=True, target_gross=1.6, single_cap=0.20, rebalance_every=10, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "direct_cons_rev_2y_ls", "Consensus_Pilot", "Direct 40d BEST_EPS+SALES BF rev on 46 names, 10d rebal L/S",
        W_dir, split_type="2y", notes="2-year window only (IS Dec24-Nov25, OOS Dec25-Nov26)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
