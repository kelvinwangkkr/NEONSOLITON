#!/usr/bin/env python3
"""Wave 2 Test 08: Pre-Registered Unabridged Orthogonal Equity Sleeves ($10k IBKR Deadband).

Every builder function is strictly causal (lag >= 1d; +10d pub lag for SI) and exposes
`get_leakage_test_builders()` so evals/module3_backtest_alpha.py (E3.1) proves bitwise
zero future-data leakage across every sleeve.
"""

from __future__ import annotations

from typing import Callable
import numpy as np

import backtest_lib as bl
import test_05_short_interest as t05


def cs_zscore(mat: np.ndarray, min_valid: int = 10) -> np.ndarray:
    T, N = mat.shape
    out = np.full((T, N), np.nan)
    for t in range(T):
        row = mat[t]
        ok = np.isfinite(row)
        if np.sum(ok) >= min_valid:
            med = np.median(row[ok])
            sd = np.std(row[ok], ddof=1)
            if sd > 1e-8:
                out[t, ok] = np.clip((row[ok] - med) / sd, -3.0, 3.0)
    return out


def within_group_z(mat: np.ndarray, groups: dict[str, list[int]]) -> np.ndarray:
    T, N = mat.shape
    sum_z = np.zeros((T, N))
    cnt_z = np.zeros((T, N))
    for members in groups.values():
        if len(members) < 3:
            continue
        sub = mat[:, members]
        for t in range(T):
            row = sub[t]
            ok = np.isfinite(row)
            if np.sum(ok) >= 3:
                med = np.median(row[ok])
                sd = np.std(row[ok], ddof=1)
                if sd > 1e-8:
                    z = np.clip((row[ok] - med) / sd, -3.0, 3.0)
                    idxs = np.array(members)[ok]
                    sum_z[t, idxs] += z
                    cnt_z[t, idxs] += 1.0
    return np.where(cnt_z > 0, sum_z / np.maximum(cnt_z, 1.0), np.nan)


# ---------------------------------------------------------------------------
# Strictly Causal Sleeve Builders
# ---------------------------------------------------------------------------

def build_max_lottery_avoid_ls(panel: bl.MarketPanel) -> np.ndarray:
    """1. Bali-Cakici-Whitelaw Lottery Demand (MAX5 over 63d) L/S with $250 deadband."""
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    max5 = np.full((T, N), np.nan)
    for t in range(62, T):
        win = panel.ret[t - 62 : t + 1]
        for j in range(N):
            col = win[:, j]
            ok = col[np.isfinite(col)]
            if len(ok) >= 45:
                top5 = np.sort(ok)[-5:]
                max5[t, j] = float(np.mean(top5))
    score = cs_zscore(-max5)
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_bab_beta_neutral_ls(panel: bl.MarketPanel) -> np.ndarray:
    """2. Frazzini-Pedersen Betting Against Beta (126d Vasicek-shrunk beta) L/S."""
    T, N = panel.ret.shape
    spx = np.where(np.isfinite(panel.benchmarks["SPXT_Index"]), panel.benchmarks["SPXT_Index"], 0.0)
    beta_mat = np.full((T, N), np.nan)
    for t in range(125, T, 21):
        m = spx[t - 125 : t + 1]
        m_c = m - np.mean(m)
        var_m = float(np.dot(m_c, m_c))
        if var_m < 1e-8:
            continue
        Y = panel.ret[t - 125 : t + 1]
        for j in range(N):
            y = Y[:, j]
            ok = np.isfinite(y)
            if np.sum(ok) >= 90:
                y_c = y[ok] - np.mean(y[ok])
                m_ok = m[ok] - np.mean(m[ok])
                vm = float(np.dot(m_ok, m_ok))
                if vm > 1e-8:
                    b_ols = float(np.dot(y_c, m_ok) / vm)
                    b_shrunk = 0.6 * np.clip(b_ols, 0.1, 3.5) + 0.4 * 1.0
                    beta_mat[t : min(T, t + 21), j] = b_shrunk

    # Beta-weighted legs: long low-beta weighted by 1/beta, short high-beta weighted by 1/beta
    W = np.zeros((T, N))
    cur = np.zeros(N)
    for t in range(127, T):
        if (t - 127) % 21 == 0:
            b = beta_mat[t - 1]
            ok = np.isfinite(b) & (b > 0.15)
            idx = np.where(ok)[0]
            new_w = np.zeros(N)
            if len(idx) >= 24:
                order = idx[np.argsort(b[idx])]
                lows = order[:12]
                highs = order[-12:]
                inv_b_l = 1.0 / np.clip(b[lows], 0.35, 2.5)
                inv_b_h = 1.0 / np.clip(b[highs], 0.35, 2.5)
                # Normalize each leg to 1.0 beta unit, then scale total gross to 1.6x
                w_l = inv_b_l / np.sum(inv_b_l * b[lows])
                w_h = inv_b_h / np.sum(inv_b_h * b[highs])
                tot_g = float(np.sum(w_l) + np.sum(w_h))
                scale = 1.6 / max(tot_g, 1e-6)
                new_w[lows] = np.minimum(w_l * scale, 0.16)
                new_w[highs] = -np.minimum(w_h * scale, 0.16)
            cur = new_w
        W[t] = cur
    return bl.apply_rebalance_deadband(W, deadband_w=0.025, max_gross=2.0)


def build_si_smooth_combo_ls(panel: bl.MarketPanel) -> np.ndarray:
    """3. Low-Turnover Smoothed Short-Interest Level + 6-Week Covering Flow (+10d pub lag)."""
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    pf_cur, _ = t05.forward_fill_lagged(panel.si_pct_float, pub_lag=10)
    dtc_cur, _ = t05.forward_fill_lagged(panel.si_dtc, pub_lag=10)

    # 30-trading-day (~3 semi-monthly reports) smoothed SI change (strictly lagged!)
    pf_chg30 = np.full((T, N), np.nan)
    pf_chg30[30:] = pf_cur[30:] - pf_cur[:-30]
    z_lvl = -0.5 * (cs_zscore(pf_cur, min_valid=12) + cs_zscore(dtc_cur, min_valid=12))
    z_chg = cs_zscore(-pf_chg30, min_valid=12)
    score = np.where(
        np.isfinite(z_lvl),
        0.65 * z_lvl + 0.35 * np.where(np.isfinite(z_chg), z_chg, 0.0),
        np.nan,
    )
    w = bl.cs_rank_weights(
        score, vol20, top_k=8, long_short=True, target_gross=1.6, single_cap=0.16, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_val_subsector_yield_ls(panel: bl.MarketPanel) -> np.ndarray:
    """4. Yield-Space Within-Peer Valuation (Sales/EV + EBITDA/EV) + Implied 252d Div Yield."""
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    with np.errstate(divide="ignore", invalid="ignore"):
        sales_yield = np.where(np.isfinite(panel.ev_sales) & (panel.ev_sales > 0.1), 1.0 / panel.ev_sales, np.nan)
        ebitda_yield = np.where(
            np.isfinite(panel.ntm_ev_ebitda) & (panel.ntm_ev_ebitda > 1.0) & (panel.ntm_ev_ebitda < 200.0),
            1.0 / panel.ntm_ev_ebitda,
            np.nan,
        )
        # Implied trailing 252d dividend yield from adj_close / close ratio algebra
        ratio = np.where(
            np.isfinite(panel.adj_close) & np.isfinite(panel.close) & (panel.close > 0),
            panel.adj_close / panel.close,
            np.nan,
        )
        div_y = np.full((T, N), np.nan)
        dy_tmp = ratio[252:] / ratio[:-252] - 1.0
        div_y[252:] = np.where(np.isfinite(dy_tmp) & (dy_tmp >= -0.005) & (dy_tmp <= 0.15), np.maximum(dy_tmp, 0.0), np.nan)

    z_sy = within_group_z(sales_yield, panel.peer_groups)
    z_ey = within_group_z(ebitda_yield, panel.peer_groups)
    z_dy = cs_zscore(div_y)
    # Require peer sales_yield; blend ebitda_yield and implied dividend yield when finite
    score = np.where(
        np.isfinite(z_sy),
        0.65 * z_sy
        + 0.20 * np.where(np.isfinite(z_ey), z_ey, 0.0)
        + 0.15 * np.where(np.isfinite(z_dy), z_dy, 0.0),
        np.nan,
    )
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_downside_asym_quality_ls(panel: bl.MarketPanel) -> np.ndarray:
    """5. 63d Upside-vs-Downside Semivolatility Asymmetry + Low Downside Vol L/S."""
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    asym = np.full((T, N), np.nan)
    dvol = np.full((T, N), np.nan)
    for t in range(62, T):
        win = panel.ret[t - 62 : t + 1]
        for j in range(N):
            r = win[:, j]
            ok = r[np.isfinite(r)]
            if len(ok) >= 45:
                pos = ok[ok > 0]
                neg = ok[ok < 0]
                if len(pos) >= 10 and len(neg) >= 10:
                    up_s = float(np.sqrt(np.mean(pos ** 2)))
                    dn_s = float(np.sqrt(np.mean(neg ** 2)))
                    if dn_s > 1e-6 and up_s > 1e-6:
                        asym[t, j] = np.log(up_s / dn_s)
                        dvol[t, j] = dn_s
    score = np.where(
        np.isfinite(asym) & np.isfinite(dvol),
        0.50 * cs_zscore(asym) + 0.50 * cs_zscore(-dvol),
        np.nan,
    )
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_vol_flow_accum_ls(panel: bl.MarketPanel) -> np.ndarray:
    """6. 42d Signed Dollar-Volume Accumulation + Low Amihud Illiquidity L/S."""
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    dvol_usd = np.where(
        np.isfinite(panel.close) & np.isfinite(panel.volume) & (panel.close > 0) & (panel.volume > 0),
        panel.close * panel.volume,
        np.nan,
    )
    signed_flow = np.full((T, N), np.nan)
    amihud = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        raw_amihud = np.where(np.isfinite(panel.ret) & np.isfinite(dvol_usd) & (dvol_usd > 1e4), np.abs(panel.ret) / dvol_usd, np.nan)
        signed_dv = np.where(np.isfinite(panel.ret) & np.isfinite(dvol_usd), panel.ret * dvol_usd, np.nan)
    for t in range(41, T):
        w_sdv = signed_dv[t - 41 : t + 1]
        w_dv = dvol_usd[t - 41 : t + 1]
        w_am = raw_amihud[t - 41 : t + 1]
        ok_cnt = np.sum(np.isfinite(w_sdv), axis=0) >= 30
        with np.errstate(divide="ignore", invalid="ignore"):
            s_num = np.nansum(w_sdv, axis=0)
            s_den = np.nansum(w_dv, axis=0)
            signed_flow[t] = np.where(ok_cnt & (s_den > 1e6), s_num / s_den, np.nan)
            am_mean = np.nanmean(w_am, axis=0)
            amihud[t] = np.where(ok_cnt & (am_mean > 0), np.log(am_mean), np.nan)

    score = np.where(
        np.isfinite(signed_flow) & np.isfinite(amihud),
        0.55 * cs_zscore(signed_flow) + 0.45 * cs_zscore(-amihud),
        np.nan,
    )
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def get_leakage_test_builders() -> dict[str, Callable[[bl.MarketPanel], np.ndarray]]:
    return {
        "max_lottery_avoid_ls": build_max_lottery_avoid_ls,
        "bab_beta_neutral_ls": build_bab_beta_neutral_ls,
        "si_smooth_combo_ls": build_si_smooth_combo_ls,
        "val_subsector_yield_ls": build_val_subsector_yield_ls,
        "downside_asym_quality_ls": build_downside_asym_quality_ls,
        "vol_flow_accum_ls": build_vol_flow_accum_ls,
    }


def main() -> int:
    panel = bl.load_panel()

    bl.evaluate_and_log(
        panel, "max_lottery_avoid_ls", "Lottery_MAX",
        "Short high-MAX5 (63d) lottery stocks / long low-MAX5, 21d rebal + 2.5% deadband",
        build_max_lottery_avoid_ls(panel),
        notes="Wave2 pre-registered Bali-Cakici-Whitelaw lottery anomaly; $250 deadband"
    )
    bl.evaluate_and_log(
        panel, "bab_beta_neutral_ls", "Betting_Against_Beta",
        "Frazzini-Pedersen BAB (126d Vasicek beta), beta-balanced 21d rebal + deadband",
        build_bab_beta_neutral_ls(panel),
        notes="Wave2 pre-registered BAB; strictly lagged 126d beta vs SPXT"
    )
    bl.evaluate_and_log(
        panel, "si_smooth_combo_ls", "Short_Interest",
        "Smoothed 30d SI covering + SI level/DTC (+10d pub lag), 21d rebal + deadband",
        build_si_smooth_combo_ls(panel),
        borrow_bps_ann=300.0,
        notes="Wave2 pre-registered low-turnover SI combo; +10d FINRA lag; 300bps borrow"
    )
    bl.evaluate_and_log(
        panel, "val_subsector_yield_ls", "Valuation",
        "Yield-space peer value (Sales/EV + EBITDA/EV) + implied 252d div yield, 21d + deadband",
        build_val_subsector_yield_ls(panel),
        notes="Wave2 pre-registered yield-space peer valuation + adj/close div-yield algebra"
    )
    bl.evaluate_and_log(
        panel, "downside_asym_quality_ls", "Tail_Asymmetry",
        "63d upside/downside semivol asymmetry + low downside semivol, 21d rebal + deadband",
        build_downside_asym_quality_ls(panel),
        notes="Wave2 pre-registered tail-risk asymmetry L/S; $250 deadband"
    )
    bl.evaluate_and_log(
        panel, "vol_flow_accum_ls", "Institutional_Flow",
        "42d signed dollar-volume accumulation + low Amihud illiquidity, 21d + deadband",
        build_vol_flow_accum_ls(panel),
        notes="Wave2 pre-registered institutional flow / Amihud liquidity L/S"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
