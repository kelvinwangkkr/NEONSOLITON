#!/usr/bin/env python3
"""Step 2 Test 06b: Unabridged Original Strategies Derived from Ratio Algebra & Cross-Asset ETFs.

Economic hypotheses & ratio algebra:
  1. Implied NTM EBITDA Margin = (EV / BF Sales) / (NTM EV / EBITDA) == NTM EBITDA / BF Sales.
     Implied Forward ROE       = (P / B lagged 45d) / (NTM P / E)    == NTM EPS / Book Value.
  2. Combining Quality (Implied Forward ROE + Implied EBITDA Margin + Margin Expansion)
     with Subsector Valuation (EV/BF Sales) creates a low-turnover QARP factor.
  3. Institutional Liquidity Accumulation: tightening bid-ask spread + rising 20d/60d dollar volume
     with calm volatility predicts medium-term outperformance.
  4. Liquid US Sector ETF Dual-Momentum Rotation (across IGV, IWM, XLC, XLF, XLI, XLK, XLRE, XLY):
     ultra-low cost ($10k-friendly), zero borrow drag, zero single-stock earnings gap risk.

Pre-registered variants:
  1. qarp_imp_margin_val_ls: Peer EV/Sales cheapness + Implied NTM EBITDA Margin + 60d Margin Expansion, 21d L/S.
  2. qarp_imp_roe_val_ls: Peer EV/Sales cheapness + Implied Forward ROE (pb lagged 45d / ntm_pe), 21d L/S.
  3. imp_margin_expand_ls: Pure 60d Implied NTM EBITDA Margin Expansion (operating leverage momentum), 21d L/S.
  4. liq_spread_tighten_ls: Tightening bid-ask spread (20d vs 60d) + low vol, 21d rebal L/S.
  5. etf_sector_dual_mom: Directional Top-3 US Sector ETFs (of 8) by 60d/126d vol-scaled trend above 100d MA, 21d rebal.
  6. etf_sector_ls: Long Top-2 / Short Bottom-2 US Sector ETFs by 60d vol-scaled momentum, 21d rebal L/S.
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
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


def within_group_cheapness(mat: np.ndarray, groups: dict[str, list[int]]) -> np.ndarray:
    T, N = mat.shape
    sum_z = np.zeros((T, N))
    cnt_z = np.zeros((T, N))
    with np.errstate(divide="ignore", invalid="ignore"):
        lmat = np.where(np.isfinite(mat) & (mat > 0.05), np.log(mat), np.nan)
    for members in groups.values():
        if len(members) < 3:
            continue
        sub = lmat[:, members]
        for t in range(T):
            row = sub[t]
            ok = np.isfinite(row)
            if np.sum(ok) >= 3:
                med = np.median(row[ok])
                sd = np.std(row[ok], ddof=1)
                if sd > 1e-6:
                    z = np.clip(-(row[ok] - med) / sd, -3.0, 3.0)
                    idxs = np.array(members)[ok]
                    sum_z[t, idxs] += z
                    cnt_z[t, idxs] += 1.0
    return np.where(cnt_z > 0, sum_z / np.maximum(cnt_z, 1.0), np.nan)


def run_etf_sleeve(
    panel: bl.MarketPanel,
    strategy_id: str,
    variant: str,
    long_short: bool,
    top_k: int,
    target_gross: float,
    notes: str,
) -> None:
    """Self-contained simulation over the 8 liquid US sector ETFs in panel.benchmarks."""
    etf_names = sorted(bl.ETF_BENCHMARKS)
    T = len(panel.dates)
    M = len(etf_names)
    R = np.zeros((T, M))
    P = np.ones((T, M))
    for j, name in enumerate(etf_names):
        r = np.where(np.isfinite(panel.benchmarks[name]), panel.benchmarks[name], 0.0)
        R[:, j] = r
        P[:, j] = np.cumprod(1.0 + r)

    # Trailing 20d vol, 60d/126d momentum, 100d MA
    vol20 = np.full((T, M), np.nan)
    ma100 = np.full((T, M), np.nan)
    mom60 = np.full((T, M), np.nan)
    mom126 = np.full((T, M), np.nan)
    for t in range(20, T):
        vol20[t] = np.std(R[t - 20 : t], axis=0, ddof=1)
    for t in range(100, T):
        ma100[t] = np.mean(P[t - 100 : t], axis=0)
    mom60[60:] = P[60:] / P[:-60] - 1.0
    mom126[126:] = P[126:] / P[:-126] - 1.0

    W = np.zeros((T, M))
    cur = np.zeros(M)
    for t in range(127, T):
        if (t - 127) % 21 == 0:
            s = (0.5 * mom60[t - 1] + 0.5 * mom126[t - 1]) / np.maximum(vol20[t - 1], 0.005)
            v = np.maximum(vol20[t - 1], 0.005)
            order = np.argsort(s)
            new_w = np.zeros(M)
            if long_short:
                ls = order[-top_k:]
                ss = order[:top_k]
                iv_l = (1.0 / v[ls]); iv_l /= np.sum(iv_l)
                iv_s = (1.0 / v[ss]); iv_s /= np.sum(iv_s)
                new_w[ls] = iv_l * (target_gross / 2.0)
                new_w[ss] = -iv_s * (target_gross / 2.0)
            else:
                # Dual momentum: top_k ETFs only if above their 100d MA (else cash)
                ls = order[-top_k:]
                active = [idx for idx in ls if P[t - 1, idx] > ma100[t - 1, idx]]
                if active:
                    iv = 1.0 / v[active]
                    iv /= np.sum(iv)
                    # Scale proportionally to fraction of top_k passing trend filter
                    g = target_gross * (len(active) / top_k)
                    new_w[active] = iv * g
            cur = new_w
        W[t] = cur

    # Simulate with realistic ETF costs (2 bps half-spread + 2 bps impact + $0.35 ticket on $10k + borrow/margin)
    def sim_etf(cost_mult: float) -> dict:
        W_prev = np.zeros_like(W)
        W_prev[1:] = W[:-1]
        per_name_g = W_prev * R
        g_ret = np.sum(per_name_g, axis=1)
        dW = np.abs(W - W_prev)
        to = 0.5 * np.sum(dW, axis=1)
        var_c = dW * (0.0004 * cost_mult)
        # $0.35 ticket fee on $10k NAV for each active rebalance leg
        tkt_c = np.where(dW > 1e-4, (0.35 * cost_mult) / 10_000.0, 0.0)
        tc = np.sum(var_c + tkt_c, axis=1)
        sh_g = np.sum(np.maximum(-W_prev, 0.0), axis=1)
        tot_g = np.sum(np.abs(W_prev), axis=1)
        bc = sh_g * (0.0050 * cost_mult / 252.0)  # 50bps ETF borrow
        mc = np.maximum(tot_g - 1.0, 0.0) * (0.0150 / 252.0)
        n_ret = g_ret - tc - bc - mc
        return {
            "gross_ret": g_ret,
            "net_ret": n_ret,
            "per_name_net": per_name_g - var_c - tkt_c,
            "weights": W,
            "turnover_oneway": to,
            "gross_exposure": tot_g,
            "net_exposure": np.sum(W_prev, axis=1),
            "capacity_1pct_adv_mm": 50.0,  # major US sector ETFs ($500mm-$5bn ADV)
        }

    sim1 = sim_etf(1.0)
    sim2 = sim_etf(2.0)
    # Reuse backtest_lib slice_metrics by temporarily supplying dummy base_tickers length M
    class _Dummy:
        dates = panel.dates
        benchmarks = panel.benchmarks
        base_tickers = [e.split("_")[0] for e in etf_names]

    m_is = bl.slice_metrics(_Dummy(), sim1, bl.IS_START_5Y, bl.IS_END_5Y)  # type: ignore[arg-type]
    m_oos = bl.slice_metrics(_Dummy(), sim1, bl.OOS_START_5Y, bl.OOS_END_5Y)  # type: ignore[arg-type]
    m_oos2 = bl.slice_metrics(_Dummy(), sim2, bl.OOS_START_5Y, bl.OOS_END_5Y)  # type: ignore[arg-type]

    verdict = (
        "SURVIVOR" if (m_oos["sharpe_net"] >= 0.70 and m_oos2["sharpe_net"] >= 0.35 and m_is["sharpe_net"] >= 0.30)
        else ("BORDERLINE" if (m_oos["sharpe_net"] >= 0.40 and m_is["sharpe_net"] >= 0.20) else "FAIL")
    )
    row = {
        "strategy_id": strategy_id,
        "family": "ETF_Rotation",
        "variant": variant,
        "split_type": "5y",
        "n_names": M,
        "n_events_or_days": m_oos["active_days"],
        "is_cagr_pct": m_is["cagr_pct"],
        "is_vol_pct": m_is["vol_pct"],
        "is_sharpe_net": m_is["sharpe_net"],
        "is_max_dd_pct": m_is["max_dd_pct"],
        "oos_cagr_pct": m_oos["cagr_pct"],
        "oos_vol_pct": m_oos["vol_pct"],
        "oos_sharpe_gross": m_oos["sharpe_gross"],
        "oos_sharpe_net": m_oos["sharpe_net"],
        "oos_sharpe_2x_cost": m_oos2["sharpe_net"],
        "oos_sortino": m_oos["sortino"],
        "oos_max_dd_pct": m_oos["max_dd_pct"],
        "oos_hit_rate_pct": m_oos["hit_rate_pct"],
        "oos_mean_daily_bps": m_oos["mean_daily_bps"],
        "oos_cross_name_iqr_bps": m_oos["cross_name_iqr_bps"],
        "oos_turnover_ann": m_oos["turnover_ann"],
        "oos_avg_gross": m_oos["avg_gross"],
        "oos_avg_net": m_oos["avg_net"],
        "oos_beta_spx": m_oos["beta_spx"],
        "oos_alpha_ann_pct": m_oos["alpha_ann_pct"],
        "oos_top5_names_share": m_oos["top5_names_share"],
        "oos_top5_dates_share": m_oos["top5_dates_share"],
        "capacity_1pct_adv_mm": 50.0,
        "verdict": verdict,
        "notes": notes,
    }
    existing = []
    if bl.TEST_LOG_PATH.exists():
        with bl.TEST_LOG_PATH.open("r", encoding="utf-8", newline="") as fh:
            existing = [r for r in csv.DictReader(fh) if r.get("strategy_id") != strategy_id]
    existing.append(row)
    with bl.TEST_LOG_PATH.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=bl.TEST_LOG_FIELDS)
        w.writeheader()
        w.writerows(existing)

    bl.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out_obj = {
        "summary": row,
        "is_dates": m_is["dates"],
        "is_r_net": [round(float(x), 7) for x in m_is["r_net"]],
        "oos_dates": m_oos["dates"],
        "oos_r_net": [round(float(x), 7) for x in m_oos["r_net"]],
        "oos_r_net_2x": [round(float(x), 7) for x in m_oos2["r_net"]],
        "full_dates": [d.isoformat() for d in panel.dates],
        "full_r_net": [round(float(x), 7) for x in sim1["net_ret"]],
        "full_gross_exp": [round(float(x), 5) for x in sim1["gross_exposure"]],
        "oos_per_name_pct": m_oos["per_name_pct"],
    }
    (bl.RESULTS_DIR / f"{strategy_id}.json").write_text(json.dumps(out_obj), encoding="utf-8")
    print(
        f"[{verdict:10s}] {strategy_id:28s} | IS SR={row['is_sharpe_net']:+5.2f} ({row['is_cagr_pct']:+6.1f}%) | "
        f"OOS SR={row['oos_sharpe_net']:+5.2f} (2x={row['oos_sharpe_2x_cost']:+5.2f}) "
        f"CAGR={row['oos_cagr_pct']:+6.1f}% Vol={row['oos_vol_pct']:4.1f}% DD={row['oos_max_dd_pct']:6.1f}% "
        f"TO={row['oos_turnover_ann']:5.1f}x Beta={row['oos_beta_spx']:+4.2f}"
    )


def main() -> int:
    panel = bl.load_panel()
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)

    # Implied NTM EBITDA Margin = (EV / BF Sales) / (NTM EV / EBITDA)
    with np.errstate(divide="ignore", invalid="ignore"):
        imp_margin = np.where(
            (panel.ev_sales > 0.1) & (panel.ntm_ev_ebitda > 1.0) & (panel.ntm_ev_ebitda < 250.0),
            panel.ev_sales / panel.ntm_ev_ebitda,
            np.nan,
        )
        imp_margin = np.where((imp_margin > 0.01) & (imp_margin < 0.85), imp_margin, np.nan)

    # 60d Implied NTM EBITDA Margin Expansion (pp change)
    m_exp60 = np.full((T, N), np.nan)
    m_exp60[60:] = imp_margin[60:] - imp_margin[:-60]
    m_exp60 = np.where(np.isfinite(m_exp60) & (np.abs(m_exp60) < 0.25), m_exp60, np.nan)

    # Implied Forward ROE = (P/B lagged 45d for book-value reporting lag) / (NTM P/E)
    pb_lag45 = np.full((T, N), np.nan)
    pb_lag45[45:] = panel.pb[:-45]
    with np.errstate(divide="ignore", invalid="ignore"):
        imp_roe = np.where(
            (pb_lag45 > 0.1) & (pb_lag45 < 100.0) & (panel.ntm_pe > 1.0) & (panel.ntm_pe < 300.0),
            pb_lag45 / panel.ntm_pe,
            np.nan,
        )
        imp_roe = np.where((imp_roe > 0.0) & (imp_roe < 1.5), imp_roe, np.nan)

    z_val_s = within_group_cheapness(panel.ev_sales, panel.peer_groups)
    z_m_lvl = cs_zscore(imp_margin)
    z_m_exp = cs_zscore(m_exp60)
    z_roe = cs_zscore(imp_roe)

    # 1. QARP: Peer EV/Sales cheapness + Implied EBITDA Margin + Margin Expansion
    qarp1 = np.where(
        np.isfinite(z_val_s) & np.isfinite(z_m_lvl),
        0.50 * cs_zscore(z_val_s) + 0.30 * z_m_lvl + 0.20 * np.where(np.isfinite(z_m_exp), z_m_exp, 0.0),
        np.nan,
    )
    W_q1 = bl.cs_rank_weights(
        qarp1, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "qarp_imp_margin_val_ls", "Unabridged_QARP", "Peer EV/Sales cheapness + Implied NTM EBITDA Margin & Expansion, 21d L/S",
        W_q1, notes="Unabridged ratio-algebra QARP (EV/Sales / EV/EBITDA = implied margin)"
    )

    # 2. QARP-ROE: Peer EV/Sales cheapness + Implied Forward ROE (pb lagged 45d / ntm_pe)
    qarp2 = np.where(
        np.isfinite(z_val_s) & np.isfinite(z_roe),
        0.55 * cs_zscore(z_val_s) + 0.45 * z_roe,
        np.nan,
    )
    W_q2 = bl.cs_rank_weights(
        qarp2, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "qarp_imp_roe_val_ls", "Unabridged_QARP", "Peer EV/Sales cheapness + Implied Fwd ROE (pb_lag45/ntm_pe), 21d L/S",
        W_q2, notes="Unabridged profitability-at-reasonable-price; pb lagged 45d for PIT safety"
    )

    # 3. Pure Implied Margin Expansion Momentum
    W_mexp = bl.cs_rank_weights(
        m_exp60, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "imp_margin_expand_ls", "Unabridged_QARP", "60d Implied NTM EBITDA Margin Expansion, 21d rebal L/S",
        W_mexp, notes="Unabridged operating-leverage expansion signal"
    )

    # 4. Liquidity Accumulation: tightening bid-ask spread (20d vs 60d) + low vol
    sp20 = np.full((T, N), np.nan)
    sp60 = np.full((T, N), np.nan)
    for t in range(59, T):
        sp20[t] = np.nanmean(panel.half_spread[t - 19 : t + 1], axis=0)
        sp60[t] = np.nanmean(panel.half_spread[t - 59 : t + 1], axis=0)
    with np.errstate(divide="ignore", invalid="ignore"):
        sp_tight = -(sp20 / np.maximum(sp60, 1e-5) - 1.0)
    score_liq = np.where(np.isfinite(sp_tight) & np.isfinite(vol20), 0.5 * cs_zscore(sp_tight) + 0.5 * cs_zscore(-vol20), np.nan)
    W_liq = bl.cs_rank_weights(
        score_liq, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "liq_spread_tighten_ls", "Unabridged_Liquidity", "Bid-ask spread tightening (20d/60d) + low vol, 21d rebal L/S",
        W_liq, notes="Unabridged microstructure liquidity-improvement sleeve"
    )

    # 5 & 6. Liquid US Sector ETF Rotation (Dual Momentum & L/S)
    run_etf_sleeve(
        panel, "etf_sector_dual_mom", "Top-3 US Sector ETFs (of 8) by 60/126d vol-mom > 100d MA, 21d rebal",
        long_short=False, top_k=3, target_gross=1.6,
        notes="Ultra-low-cost $10k-friendly sector ETF trend rotation (zero single-stock gap risk)"
    )
    run_etf_sleeve(
        panel, "etf_sector_ls", "Long Top-2 / Short Bot-2 US Sector ETFs by 60/126d vol-mom, 21d rebal L/S",
        long_short=True, top_k=2, target_gross=1.6,
        notes="Market-neutral US sector ETF momentum spread"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
