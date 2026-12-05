#!/usr/bin/env python3
"""Step 2 Test 06: Unabridged Momentum, Residual Momentum, 52-Week High Vol-Compression,
IVOL-Trend, and Regime-Managed Directional Compounding Sleeves.

Pre-registered variants:
  1. mom_12_1_ls: Classic 12-1m vol-scaled momentum, 21d rebal L/S.
  2. mom_residual_6_1_ls: Unabridged Blitz-Huij-Martens residual momentum (stripped of SPXT+IGV+XLI beta), 21d L/S.
  3. mom_52w_high_ls: George-Hwang 52w-high proximity x vol-contraction, 21d rebal L/S.
  4. mom_52w_volcomp_long_vt: Unabridged directional top-10 52w-high x vol-contraction with 28% vol-targeting.
  5. ivol_trend_ls: Unabridged Low-Idiosyncratic-Vol x Trend L/S (long calm uptrends, short volatile downtrends).
  6. quality_trend_regime_long: Unabridged directional barbell (positive 6m trend + rising implied EPS + low vol),
     regime-scaled by lagged SPXT > 100d MA (1.6x bull / 0.4x bear).
"""

from __future__ import annotations

import numpy as np
import backtest_lib as bl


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


def apply_vol_target(panel: bl.MarketPanel, base_w: np.ndarray, target_ann_vol: float = 0.28, max_gross: float = 1.9) -> np.ndarray:
    """Dynamically scale portfolio weights using strictly lagged 20d realized portfolio vol."""
    T, N = base_w.shape
    # Proxy realized return of base_w strictly lagged
    r_clean = np.where(np.isfinite(panel.ret), panel.ret, 0.0)
    raw_pr = np.zeros(T)
    raw_pr[1:] = np.sum(base_w[:-1] * r_clean[1:], axis=1)
    W_out = base_w.copy()
    for t in range(25, T):
        rv = float(np.std(raw_pr[t - 20 : t], ddof=1) * np.sqrt(252.0))
        if rv > 0.05:
            scale = min(target_ann_vol / rv, 1.5)
            scale = max(scale, 0.25)
            w_t = base_w[t] * scale
            g = float(np.sum(np.abs(w_t)))
            if g > max_gross:
                w_t *= max_gross / g
            W_out[t] = w_t
    return W_out


def main() -> int:
    panel = bl.load_panel()
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    vol60 = bl.rolling_vol(panel.ret, 60)

    # 1. Classic 12-1m vol-scaled momentum L/S
    mom_12_1 = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        raw_m = panel.adj_close[231:-21] / panel.adj_close[:-252] - 1.0
        mom_12_1[252:] = raw_m / np.maximum(vol60[252:], 0.008)
    W_m1 = bl.cs_rank_weights(
        mom_12_1, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "mom_12_1_ls", "Momentum", "12-1m vol-scaled CS momentum, 21d rebal L/S",
        W_m1, notes="Standard 12-1m momentum baseline"
    )

    # 2. Unabridged Residual Momentum (6-1m residualized vs SPXT, IGV, XLI) + Residual IVOL
    f_spx = np.where(np.isfinite(panel.benchmarks["SPXT_Index"]), panel.benchmarks["SPXT_Index"], 0.0)
    f_igv = np.where(np.isfinite(panel.benchmarks["IGV_US_Equity"]), panel.benchmarks["IGV_US_Equity"], 0.0)
    f_xli = np.where(np.isfinite(panel.benchmarks["XLI_US_Equity"]), panel.benchmarks["XLI_US_Equity"], 0.0)
    F = np.column_stack([np.ones(T), f_spx, f_igv, f_xli])  # (T, 4)

    res_mom = np.full((T, N), np.nan)
    ivol_mat = np.full((T, N), np.nan)
    # Compute every 21 days on trailing 126d window (skipping last 10d for res_mom)
    for t in range(126, T, 21):
        X = F[t - 126 : t]
        XtX_inv_Xt = np.linalg.pinv(X)  # (4, 126)
        Y = panel.ret[t - 126 : t]
        for j in range(N):
            y = Y[:, j]
            if np.sum(np.isfinite(y)) < 110:
                continue
            y_c = np.where(np.isfinite(y), y, 0.0)
            beta = XtX_inv_Xt @ y_c
            eps = y_c - X @ beta
            sd_e = float(np.std(eps, ddof=1))
            if sd_e > 1e-5:
                # Residual return over [t-126, t-10] normalized by residual vol
                res_cum = float(np.sum(eps[:-10]))
                res_mom[t : min(T, t + 21), j] = res_cum / (sd_e * np.sqrt(116.0))
                ivol_mat[t : min(T, t + 21), j] = sd_e

    W_rm = bl.cs_rank_weights(
        res_mom, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "mom_residual_6_1_ls", "Residual_Momentum", "6-1m residual momentum (ex SPXT/IGV/XLI beta), 21d rebal L/S",
        W_rm, notes="Unabridged Blitz-Huij-Martens factor-stripped idiosyncratic momentum"
    )

    # 3 & 4. 52-Week High Proximity x Volatility Contraction (L/S and Directional Vol-Targeted)
    hi252 = np.full((T, N), np.nan)
    for t in range(251, T):
        win = panel.adj_close[t - 251 : t + 1]
        ok = np.sum(np.isfinite(win), axis=0) >= 180
        with np.errstate(invalid="ignore"):
            hi252[t] = np.where(ok, np.nanmax(win, axis=0), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        prox52 = panel.adj_close / hi252  # in (0, 1]
        vol_comp = np.clip(vol60 / np.maximum(vol20, 0.005), 0.3, 3.0)
    score_52w = np.where(
        np.isfinite(prox52) & np.isfinite(vol_comp),
        0.75 * cs_zscore(prox52) + 0.25 * cs_zscore(vol_comp),
        np.nan,
    )

    W_52_ls = bl.cs_rank_weights(
        score_52w, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "mom_52w_high_ls", "Momentum_52W", "52w-high proximity x vol-contraction, 21d rebal L/S",
        W_52_ls, notes="Unabridged George-Hwang anchoring + tight-base breakout L/S"
    )

    W_52_long_raw = bl.cs_rank_weights(
        score_52w, vol20, top_k=10, long_short=False, target_gross=1.5, single_cap=0.20, rebalance_every=21, signal_lag=1
    )
    W_52_long_vt = apply_vol_target(panel, W_52_long_raw, target_ann_vol=0.28, max_gross=1.9)
    bl.evaluate_and_log(
        panel, "mom_52w_volcomp_long_vt", "Momentum_52W", "Directional long top-10 52w-high x vol-contraction, 28% vol-target",
        W_52_long_vt, notes="Unabridged directional compounding sleeve with dynamic 20d vol scaling"
    )

    # 5. IVOL x Trend L/S (long low-IVOL calm uptrends, short high-IVOL downtrends)
    z_ivol = cs_zscore(-ivol_mat)
    z_rm = cs_zscore(res_mom)
    score_iv = np.where(np.isfinite(z_ivol) & np.isfinite(z_rm), 0.55 * z_ivol + 0.45 * z_rm, np.nan)
    W_iv = bl.cs_rank_weights(
        score_iv, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "ivol_trend_ls", "Low_IVOL", "Low-IVOL x Residual Trend (55/45 z), 21d rebal L/S",
        W_iv, notes="Unabridged Ang-Hodrick-Xing-Zhang IVOL anomaly gated by residual trend"
    )

    # 6. Regime-Managed Directional Quality-Growth-Trend Barbell (SPXT > 100d MA scaling)
    spx_eq = np.cumprod(1.0 + f_spx)
    spx_ma100 = np.full(T, np.nan)
    for t in range(99, T):
        spx_ma100[t] = float(np.mean(spx_eq[t - 99 : t + 1]))
    with np.errstate(divide="ignore", invalid="ignore"):
        imp_eps = np.where((panel.ntm_pe > 1.0) & (panel.ntm_pe < 500.0), panel.close / panel.ntm_pe, np.nan)
        rev60 = np.full((T, N), np.nan)
        tmp = imp_eps[60:] / imp_eps[:-60] - 1.0
        rev60[60:] = np.where(np.isfinite(tmp) & (np.abs(tmp) < 0.8), tmp, np.nan)
    score_q = np.where(
        np.isfinite(prox52) & np.isfinite(z_ivol),
        0.45 * cs_zscore(prox52) + 0.30 * z_ivol + 0.25 * np.where(np.isfinite(rev60), cs_zscore(rev60), 0.0),
        np.nan,
    )
    W_q_base = bl.cs_rank_weights(
        score_q, vol20, top_k=10, long_short=False, target_gross=1.6, single_cap=0.20, rebalance_every=21, signal_lag=1
    )
    # Apply lagged SPXT regime filter (strictly t-1 SPXT vs MA100)
    W_q_reg = W_q_base.copy()
    for t in range(101, T):
        if spx_eq[t - 1] < spx_ma100[t - 1]:
            W_q_reg[t] *= 0.30  # de-risk to 0.48x gross in bear regimes
    bl.evaluate_and_log(
        panel, "quality_trend_regime_long", "Directional_Composite", "Top-10 52w-high+LowIVOL+ImpEPSRev, SPXT>100d MA regime filter",
        W_q_reg, notes="Unabridged directional compounding sleeve with lagged market-trend throttle"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
