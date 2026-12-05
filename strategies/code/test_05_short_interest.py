#!/usr/bin/env python3
"""Step 2 Test 05: Semi-Monthly Short Interest Level, Change, and Squeeze/Breakdown Interaction.

STRICT PIT GUARDRAIL:
  short_interest_<TKR>.csv is keyed by settlement_date. FINRA publishes semi-monthly
  short interest ~8 trading days after settlement. We enforce a strict +10 trading-day
  publication lag on ALL short-interest fields before any trade is allowed, and apply
  300 bps/yr borrow cost on short exposure.

Pre-registered variants:
  1. si_level_dtc_ls: Long low lagged SI (% float + DTC), short high lagged SI, biweekly L/S.
  2. si_change_4w_ls: Long falling lagged SI (covering), short rising lagged SI (short build), biweekly L/S.
  3. si_squeeze_trend_ls: Unabridged interaction: long high-SI + positive 20d trend (squeeze),
     short rising-SI + negative 20d trend (breakdown), biweekly L/S.
"""

from __future__ import annotations

import numpy as np
import backtest_lib as bl


def forward_fill_lagged(mat: np.ndarray, pub_lag: int = 10) -> tuple[np.ndarray, np.ndarray]:
    """Shift semi-monthly observations forward by `pub_lag` trading days and forward-fill.
    Also returns the previous distinct observation for clean change computation.
    """
    T, N = mat.shape
    cur = np.full((T, N), np.nan)
    prev = np.full((T, N), np.nan)
    for j in range(N):
        last_v = np.nan
        prev_v = np.nan
        last_seen_idx = -999
        for t in range(T):
            src = t - pub_lag
            if src >= 0 and np.isfinite(mat[src, j]):
                v = mat[src, j]
                if src != last_seen_idx:
                    prev_v = last_v
                    last_v = v
                    last_seen_idx = src
            cur[t, j] = last_v
            prev[t, j] = prev_v
    return cur, prev


def cs_zscore(mat: np.ndarray) -> np.ndarray:
    T, N = mat.shape
    out = np.full((T, N), np.nan)
    for t in range(T):
        row = mat[t]
        ok = np.isfinite(row)
        if np.sum(ok) >= 12:
            mu = np.median(row[ok])
            sd = np.std(row[ok], ddof=1)
            if sd > 1e-8:
                out[t, ok] = np.clip((row[ok] - mu) / sd, -3.0, 3.0)
    return out


def main() -> int:
    panel = bl.load_panel()
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)

    # Strictly lag SI by +10 trading days for FINRA publication delay
    pf_cur, pf_prev = forward_fill_lagged(panel.si_pct_float, pub_lag=10)
    dtc_cur, dtc_prev = forward_fill_lagged(panel.si_dtc, pub_lag=10)

    # 1. SI Level: long low SI, short high SI
    z_pf = cs_zscore(pf_cur)
    z_dtc = cs_zscore(dtc_cur)
    si_lvl = np.where(np.isfinite(z_pf) & np.isfinite(z_dtc), -0.5 * (z_pf + z_dtc), np.nan)
    W_lvl = bl.cs_rank_weights(
        si_lvl, vol20, top_k=8, long_short=True, target_gross=1.6, single_cap=0.16, rebalance_every=10, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "si_level_dtc_ls", "Short_Interest", "Long low lagged SI (%float+DTC), short high SI, 10d rebal",
        W_lvl, borrow_bps_ann=300.0, notes="Strict +10 trading-day FINRA publication lag; 300bps borrow"
    )

    # 2. SI Change: long falling SI (covering), short rising SI (informed short build)
    si_chg = np.where(np.isfinite(pf_cur) & np.isfinite(pf_prev), -(pf_cur - pf_prev), np.nan)
    W_chg = bl.cs_rank_weights(
        si_chg, vol20, top_k=8, long_short=True, target_gross=1.6, single_cap=0.16, rebalance_every=10, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "si_change_4w_ls", "Short_Interest", "Long falling lagged SI, short rising lagged SI, 10d rebal",
        W_chg, borrow_bps_ann=300.0, notes="Strict +10d pub lag; 300bps borrow"
    )

    # 3. Unabridged Squeeze x Trend Interaction
    ret20 = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        ret20[20:] = panel.adj_close[20:] / panel.adj_close[:-20] - 1.0
    z_r20 = cs_zscore(ret20)
    # Positive score = high SI + positive momentum (squeeze) OR falling SI + positive momentum
    # Negative score = high/rising SI + negative momentum (informed breakdown)
    z_chg = cs_zscore(pf_cur - pf_prev)
    score_sq = np.where(
        np.isfinite(z_pf) & np.isfinite(z_r20),
        z_r20 * (1.0 + 0.5 * np.maximum(z_pf, 0.0)) - 0.3 * np.where(np.isfinite(z_chg), z_chg, 0.0),
        np.nan,
    )
    W_sq = bl.cs_rank_weights(
        score_sq, vol20, top_k=8, long_short=True, target_gross=1.6, single_cap=0.16, rebalance_every=10, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "si_squeeze_trend_ls", "Short_Interest", "High-SI x positive trend (squeeze) vs rising-SI breakdown, 10d rebal",
        W_sq, borrow_bps_ann=300.0, notes="Unabridged positioning x momentum interaction; +10d lag; 300bps borrow"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
