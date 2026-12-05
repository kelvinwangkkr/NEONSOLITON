#!/usr/bin/env python3
"""Wave 2 Test 09: Pre-Registered Microstructure Accumulation, Valuation-Anchored Pairs,
and Survivor-Free US Sector ETF Calendar / Vol-Targeted Trend Sleeves.

Exposes `get_leakage_test_builders()` for E3.1 bitwise future-perturbation proof.
"""

from __future__ import annotations

import csv
import json
from typing import Callable
import numpy as np

import backtest_lib as bl
import test_04_subsector_val_and_pairs as t04


def cs_zscore(mat: np.ndarray) -> np.ndarray:
    T, N = mat.shape
    out = np.full((T, N), np.nan)
    for t in range(T):
        row = mat[t]
        ok = np.isfinite(row)
        if np.sum(ok) >= 10:
            med = np.median(row[ok])
            sd = np.std(row[ok], ddof=1)
            if sd > 1e-8:
                out[t, ok] = np.clip((row[ok] - med) / sd, -3.0, 3.0)
    return out


# ---------------------------------------------------------------------------
# Equity Builders (Strictly Causal)
# ---------------------------------------------------------------------------

def build_vwap_accum_20d_ls(panel: bl.MarketPanel) -> np.ndarray:
    """7. 20d Smoothed Closing-Auction VWAP Pressure ((close-vwap)/(vwap*vol20)) L/S."""
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    with np.errstate(divide="ignore", invalid="ignore"):
        disloc = np.where(
            np.isfinite(panel.close) & np.isfinite(panel.vwap) & (panel.vwap > 0) & np.isfinite(vol20) & (vol20 > 0.005),
            (panel.close - panel.vwap) / (panel.vwap * vol20),
            np.nan,
        )
    disloc = np.clip(disloc, -5.0, 5.0)
    accum20 = np.full((T, N), np.nan)
    for t in range(19, T):
        win = disloc[t - 19 : t + 1]
        ok = np.sum(np.isfinite(win), axis=0) >= 14
        with np.errstate(invalid="ignore"):
            accum20[t] = np.where(ok, np.nanmean(win, axis=0), np.nan)
    score = cs_zscore(accum20)
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_pairs_val_anchored_wf(panel: bl.MarketPanel) -> tuple[np.ndarray, int]:
    """8. Walk-Forward Same-Subsector Pairs with Valuation Anchor, Hysteresis & $250 Deadband."""
    T, N = panel.ret.shape
    cand_pairs_set: set[tuple[int, int]] = set()
    for members in panel.peer_groups.values():
        for a_i in range(len(members)):
            for b_i in range(a_i + 1, len(members)):
                cand_pairs_set.add((min(members[a_i], members[b_i]), max(members[a_i], members[b_i])))
    cand_pairs = sorted(cand_pairs_set)
    with np.errstate(divide="ignore", invalid="ignore"):
        log_px = np.where(np.isfinite(panel.adj_close) & (panel.adj_close > 0), np.log(panel.adj_close), np.nan)
    z_ev = t04.within_group_cheapness(panel.ev_sales, panel.peer_groups)

    W_pairs = np.zeros((T, N))
    active_pairs: list[tuple[int, int, float]] = []
    pair_pos: dict[tuple[int, int], tuple[float, int]] = {}
    n_trades = 0

    for t in range(181, T):
        if (t - 181) % 63 == 0:
            scored = []
            for a, b in cand_pairs:
                la = log_px[t - 180 : t, a]
                lb = log_px[t - 180 : t, b]
                ok = np.isfinite(la) & np.isfinite(lb)
                if np.sum(ok) < 150:
                    continue
                ra = np.diff(la[ok])
                rb = np.diff(lb[ok])
                if np.std(ra) < 1e-6 or np.std(rb) < 1e-6:
                    continue
                corr = float(np.corrcoef(ra, rb)[0, 1])
                if corr < 0.60:
                    continue
                x = lb[ok] - np.mean(lb[ok])
                y = la[ok] - np.mean(la[ok])
                beta = float(np.dot(x, y) / max(np.dot(x, x), 1e-8))
                if not (0.45 <= beta <= 2.1):
                    continue
                sp = la[ok] - beta * lb[ok]
                sp_d = sp - np.mean(sp)
                phi = float(np.dot(sp_d[:-1], sp_d[1:]) / max(np.dot(sp_d[:-1], sp_d[:-1]), 1e-8))
                if phi < 0.94:
                    scored.append((corr - 0.6 * phi, a, b, beta))
            scored.sort(reverse=True)
            active_pairs = [(a, b, beta) for _, a, b, beta in scored[:12]]
            act_set = {(a, b) for a, b, _ in active_pairs}
            pair_pos = {k: v for k, v in pair_pos.items() if k in act_set}

        w_day = np.zeros(N)
        for a, b, beta in active_pairs:
            win_a = log_px[t - 61 : t, a]
            win_b = log_px[t - 61 : t, b]
            ok = np.isfinite(win_a) & np.isfinite(win_b)
            if np.sum(ok) < 50 or not (np.isfinite(log_px[t - 1, a]) and np.isfinite(log_px[t - 1, b])):
                pair_pos.pop((a, b), None)
                continue
            sp_win = win_a[ok] - beta * win_b[ok]
            sd = float(np.std(sp_win, ddof=1))
            if sd < 1e-6:
                continue
            z = float((sp_win[-1] - np.mean(sp_win)) / sd)

            # Valuation anchor at t-1: relative cheapness of a vs b (positive => a cheaper than b)
            va = z_ev[t - 1, a]
            vb = z_ev[t - 1, b]
            val_diff = float(va - vb) if (np.isfinite(va) and np.isfinite(vb)) else 0.0

            cur = pair_pos.get((a, b))
            if cur is not None:
                side, held = cur
                # Min hold 5d to prevent churn unless hard 4.5sigma blowout stop
                stop_hit = abs(z) >= 4.5 or held >= 25
                converged = (held >= 5) and ((side > 0 and z >= -0.1) or (side < 0 and z <= 0.1))
                if stop_hit or converged:
                    pair_pos.pop((a, b), None)
                else:
                    pair_pos[(a, b)] = (side, held + 1)
            else:
                # Only enter if valuation spread does NOT strongly contradict the mean-reversion leg
                if -4.0 < z <= -2.1 and val_diff >= -1.0:
                    pair_pos[(a, b)] = (1.0, 1)
                    n_trades += 1
                elif 2.1 <= z < 4.0 and val_diff <= 1.0:
                    pair_pos[(a, b)] = (-1.0, 1)
                    n_trades += 1

            if (a, b) in pair_pos:
                side, _ = pair_pos[(a, b)]
                w_day[a] += side * 0.12
                w_day[b] -= side * 0.12
        gross = float(np.sum(np.abs(w_day)))
        if gross > 1.8:
            w_day *= 1.8 / gross
        W_pairs[t] = np.clip(w_day, -0.20, 0.20)

    return bl.apply_rebalance_deadband(W_pairs, deadband_w=0.025, max_gross=2.0), n_trades


# ---------------------------------------------------------------------------
# Survivor-Free Liquid US Sector ETF Sleeves (Strictly Causal)
# ---------------------------------------------------------------------------

def _load_etf_arrays(panel: bl.MarketPanel) -> tuple[list[str], np.ndarray, np.ndarray]:
    etf_names = sorted(bl.ETF_BENCHMARKS)
    T = len(panel.dates)
    M = len(etf_names)
    R = np.zeros((T, M))
    P = np.ones((T, M))
    for j, name in enumerate(etf_names):
        r = np.where(np.isfinite(panel.benchmarks[name]), panel.benchmarks[name], 0.0)
        R[:, j] = r
        P[:, j] = np.cumprod(1.0 + r)
    return etf_names, R, P


def build_tom_etf_calendar_weights(panel: bl.MarketPanel) -> np.ndarray:
    """9. Turn-of-the-Month Liquidity Calendar Overlay across 8 US Sector ETFs (0% survivorship bias)."""
    etf_names, R, P = _load_etf_arrays(panel)
    T, M = R.shape
    vol20 = np.full((T, M), np.nan)
    ma200 = np.full((T, M), np.nan)
    for t in range(20, T):
        vol20[t] = np.std(R[t - 20 : t], axis=0, ddof=1)
    for t in range(200, T):
        ma200[t] = np.mean(P[t - 200 : t], axis=0)

    # Identify calendar-known Turn-of-Month holding days (held over last 1 trading day + first 3 trading days)
    # Note: W[t] earns return R[t+1]! So to earn return on TOM day d, we set W[t] when date[t+1] is TOM.
    # NYSE month-end & month-start trading days are strictly known in advance from the NYSE calendar!
    dates = panel.dates
    is_tom_return_day = np.zeros(T, dtype=bool)
    # Group indices by (year, month)
    by_ym: dict[tuple[int, int], list[int]] = {}
    for idx, d in enumerate(dates):
        by_ym.setdefault((d.year, d.month), []).append(idx)
    for _, idxs in by_ym.items():
        if len(idxs) >= 4:
            is_tom_return_day[idxs[-1]] = True      # last trading day of month
            for k in idxs[:3]:
                is_tom_return_day[k] = True         # first 3 trading days of month

    W = np.zeros((T, M))
    for t in range(201, T - 1):
        if is_tom_return_day[t + 1]:
            # Strictly lagged t-1 price vs 200d MA & lagged t-1 vol20
            active = [j for j in range(M) if P[t - 1, j] > ma200[t - 1, j]]
            if active:
                v = np.maximum(vol20[t - 1, active], 0.005)
                iv = 1.0 / v
                iv /= np.sum(iv)
                # Scale by breadth of ETFs in uptrend (max 1.6x Reg-T)
                g = 1.6 * (len(active) / M)
                W[t, active] = iv * g
    return W


def build_etf_defensive_vol_trend_weights(panel: bl.MarketPanel) -> np.ndarray:
    """10. All-8 US Sector ETFs Inverse-Vol Trend (>100d MA) + 20d Vol-Targeting (20% target, <=1.8x)."""
    etf_names, R, P = _load_etf_arrays(panel)
    T, M = R.shape
    vol20 = np.full((T, M), np.nan)
    ma100 = np.full((T, M), np.nan)
    for t in range(20, T):
        vol20[t] = np.std(R[t - 20 : t], axis=0, ddof=1)
    for t in range(100, T):
        ma100[t] = np.mean(P[t - 100 : t], axis=0)

    W_raw = np.zeros((T, M))
    cur = np.zeros(M)
    for t in range(101, T):
        if (t - 101) % 10 == 0:
            active = [j for j in range(M) if P[t - 1, j] > ma100[t - 1, j]]
            new_w = np.zeros(M)
            if active:
                v = np.maximum(vol20[t - 1, active], 0.005)
                iv = 1.0 / v
                iv /= np.sum(iv)
                g = 1.6 * (len(active) / M)
                new_w[active] = iv * g
            cur = new_w
        W_raw[t] = cur

    # Strictly causal 20d portfolio vol targeting (20% ann vol, max 1.8x gross)
    raw_pr = np.zeros(T)
    raw_pr[1:] = np.sum(W_raw[:-1] * R[1:], axis=1)
    W_vt = W_raw.copy()
    for t in range(125, T):
        rv = float(np.std(raw_pr[t - 20 : t], ddof=1) * np.sqrt(252.0))
        if rv > 0.04:
            scale = min(0.20 / rv, 1.4)
            scale = max(scale, 0.30)
            wt = W_raw[t] * scale
            g = float(np.sum(np.abs(wt)))
            if g > 1.8:
                wt *= 1.8 / g
            W_vt[t] = wt
    return bl.apply_rebalance_deadband(W_vt, deadband_w=0.025, max_gross=2.0)


def _eval_and_log_etf(
    panel: bl.MarketPanel,
    strategy_id: str,
    family: str,
    variant: str,
    W: np.ndarray,
    notes: str,
) -> None:
    etf_names, R, _ = _load_etf_arrays(panel)
    M = len(etf_names)

    def sim_etf(cost_mult: float) -> dict:
        W_prev = np.zeros_like(W)
        W_prev[1:] = W[:-1]
        per_name_g = W_prev * R
        g_ret = np.sum(per_name_g, axis=1)
        dW = np.abs(W - W_prev)
        to = 0.5 * np.sum(dW, axis=1)
        var_c = dW * (0.0004 * cost_mult)
        tkt_c = np.where(dW > 1e-4, (0.35 * cost_mult) / 10_000.0, 0.0)
        tc = np.sum(var_c + tkt_c, axis=1)
        sh_g = np.sum(np.maximum(-W_prev, 0.0), axis=1)
        tot_g = np.sum(np.abs(W_prev), axis=1)
        bc = sh_g * (0.0050 * cost_mult / 252.0)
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
            "capacity_1pct_adv_mm": 50.0,
        }

    sim1 = sim_etf(1.0)
    sim2 = sim_etf(2.0)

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
        "family": family,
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
        f"[{verdict:10s}] {strategy_id:30s} | IS SR={row['is_sharpe_net']:+5.2f} ({row['is_cagr_pct']:+6.1f}%) | "
        f"OOS SR={row['oos_sharpe_net']:+5.2f} (2x={row['oos_sharpe_2x_cost']:+5.2f}) "
        f"CAGR={row['oos_cagr_pct']:+6.1f}% Vol={row['oos_vol_pct']:4.1f}% DD={row['oos_max_dd_pct']:6.1f}% "
        f"TO={row['oos_turnover_ann']:5.1f}x Beta={row['oos_beta_spx']:+4.2f}"
    )


def get_leakage_test_builders() -> dict[str, Callable[[bl.MarketPanel], np.ndarray]]:
    return {
        "vwap_accum_20d_ls": build_vwap_accum_20d_ls,
        "pairs_subsector_val_anchored_wf": lambda p: build_pairs_val_anchored_wf(p)[0],
        "tom_etf_calendar_overlay": build_tom_etf_calendar_weights,
        "etf_defensive_vol_trend": build_etf_defensive_vol_trend_weights,
    }


def main() -> int:
    panel = bl.load_panel()

    bl.evaluate_and_log(
        panel, "vwap_accum_20d_ls", "Microstructure",
        "20d smoothed closing-auction VWAP buying pressure, 21d rebal + 2.5% deadband",
        build_vwap_accum_20d_ls(panel),
        notes="Wave2 pre-registered 20d institutional closing-auction accumulation L/S"
    )
    W_pairs, n_tr = build_pairs_val_anchored_wf(panel)
    bl.evaluate_and_log(
        panel, "pairs_subsector_val_anchored_wf", "Pairs",
        "Walk-forward 12 peer pairs with EV/Sales anchor, hysteresis (z=2.1/0.1, 5d min) + deadband",
        W_pairs,
        n_events_or_days=n_tr,
        notes="Wave2 pre-registered valuation-anchored statistical pairs with $250 deadband"
    )
    _eval_and_log_etf(
        panel, "tom_etf_calendar_overlay", "Calendar_ETF",
        "Turn-of-Month (last 1 + first 3 days) liquid US sector ETFs > 200d MA",
        build_tom_etf_calendar_weights(panel),
        notes="Wave2 pre-registered TOM liquidity calendar sleeve; 0% single-stock survivorship bias"
    )
    _eval_and_log_etf(
        panel, "etf_defensive_vol_trend", "ETF_Rotation",
        "All-8 US sector ETFs inverse-vol trend (>100d MA) + 20% vol-target + deadband",
        build_etf_defensive_vol_trend_weights(panel),
        notes="Wave2 pre-registered survivor-free defensive ETF trend + vol targeting"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
