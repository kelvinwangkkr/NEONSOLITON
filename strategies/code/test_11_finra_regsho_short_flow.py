#!/usr/bin/env python3
"""Wave 3 Test 11: Pre-Registered FINRA RegSHO Daily Short-Flow Alpha Sleeves ($0 Public Feed).

Strict PIT discipline:
  - FINRA publishes CNMSshvolYYYYMMDD.txt ~18:00 ET on trade date t.
  - Every builder enforces signal_lag >= 1 trading day (signal from <= t-1 -> rebalance at t close -> earn t+1).
  - Enforces $250 (2.5% NAV) deadband, IBKR $10k ticket fees, observed half-spread + 5bps impact,
    and cross-audits short exposure against live IBKR SLB FTP borrow rates (work/data_raw/ibkr_slb/slb_latest.json).
  - Exposes `get_leakage_test_builders()` for E3.1 bitwise future-perturbation proof.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import numpy as np

import backtest_lib as bl
import test_04_subsector_val_and_pairs as t04


ROOT = Path(__file__).resolve().parents[2]
FINRA_CACHE = ROOT / "work/cache/finra_regsho_panel_v1.npz"
IBKR_SLB_JSON = ROOT / "work/data_raw/ibkr_slb/slb_latest.json"


def load_finra_matrices(panel: bl.MarketPanel) -> tuple[np.ndarray, np.ndarray]:
    """Return (short_ratio, short_exempt_ratio) shaped (T, N), preferring panel override if attached for E3.1 tests."""
    if hasattr(panel, "finra_short_ratio") and hasattr(panel, "finra_exempt_ratio"):
        return panel.finra_short_ratio, panel.finra_exempt_ratio
    if not FINRA_CACHE.exists():
        raise FileNotFoundError(
            f"{FINRA_CACHE} not found. Run `python strategies/code/free_feeds_ingest.py --download --feed finra` "
            "and `--feed build_cache` first."
        )
    data = np.load(FINRA_CACHE)
    sr = data["short_ratio"].astype(np.float64)
    sv = data["short_exempt"].astype(np.float64)
    tv = data["total_vol"].astype(np.float64)
    with np.errstate(divide="ignore", invalid="ignore"):
        ex_r = np.where(np.isfinite(sv) & np.isfinite(tv) & (tv > 0), np.clip(sv / tv, 0.0, 1.0), np.nan)
    return sr, ex_r


def rolling_mean_nan(mat: np.ndarray, window: int, min_obs: int) -> np.ndarray:
    T, N = mat.shape
    out = np.full((T, N), np.nan)
    for t in range(window - 1, T):
        win = mat[t - window + 1 : t + 1]
        ok = np.sum(np.isfinite(win), axis=0) >= min_obs
        with np.errstate(invalid="ignore"):
            out[t] = np.where(ok, np.nanmean(win, axis=0), np.nan)
    return out


def cs_zscore(mat: np.ndarray, min_valid: int = 12) -> np.ndarray:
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
# Strictly Causal Wave 3 Builders
# ---------------------------------------------------------------------------

def build_regsho_short_ratio_20d_ls(panel: bl.MarketPanel) -> np.ndarray:
    vol20 = bl.rolling_vol(panel.ret, 20)
    sr, _ = load_finra_matrices(panel)
    sr20 = rolling_mean_nan(sr, 20, min_obs=14)
    score = cs_zscore(-sr20)
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_regsho_subsector_rel_short_ls(panel: bl.MarketPanel) -> np.ndarray:
    vol20 = bl.rolling_vol(panel.ret, 20)
    sr, _ = load_finra_matrices(panel)
    sr20 = rolling_mean_nan(sr, 20, min_obs=14)
    score = within_group_z(-sr20, panel.peer_groups)
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_regsho_short_flow_shock_ls(panel: bl.MarketPanel) -> np.ndarray:
    vol20 = bl.rolling_vol(panel.ret, 20)
    sr, _ = load_finra_matrices(panel)
    sr5 = rolling_mean_nan(sr, 5, min_obs=4)
    sr60 = rolling_mean_nan(sr, 60, min_obs=40)
    shock = np.where(np.isfinite(sr5) & np.isfinite(sr60), -(sr5 - sr60), np.nan)
    score = cs_zscore(shock)
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=10, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_regsho_short_flow_mom_ls(panel: bl.MarketPanel) -> np.ndarray:
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    sr, _ = load_finra_matrices(panel)
    sr20 = rolling_mean_nan(sr, 20, min_obs=14)
    ret20 = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        ret20[20:] = panel.adj_close[20:] / panel.adj_close[:-20] - 1.0
    z_sr = cs_zscore(-sr20)
    z_r20 = cs_zscore(ret20)
    score = np.where(np.isfinite(z_sr) & np.isfinite(z_r20), 0.55 * z_sr + 0.45 * z_r20, np.nan)
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_regsho_exempt_ssr_avoid_ls(panel: bl.MarketPanel) -> np.ndarray:
    vol20 = bl.rolling_vol(panel.ret, 20)
    _, ex_r = load_finra_matrices(panel)
    ex20 = rolling_mean_nan(np.log1p(ex_r * 100.0), 20, min_obs=14)
    score = cs_zscore(-ex20)
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def build_regsho_val_short_combo_ls(panel: bl.MarketPanel) -> np.ndarray:
    vol20 = bl.rolling_vol(panel.ret, 20)
    sr, _ = load_finra_matrices(panel)
    sr20 = rolling_mean_nan(sr, 20, min_obs=14)
    z_val = t04.within_group_cheapness(panel.ev_sales, panel.peer_groups)
    z_sr_peer = within_group_z(-sr20, panel.peer_groups)
    score = np.where(
        np.isfinite(z_val),
        0.60 * cs_zscore(z_val) + 0.40 * np.where(np.isfinite(z_sr_peer), z_sr_peer, 0.0),
        np.nan,
    )
    w = bl.cs_rank_weights(
        score, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    return bl.apply_rebalance_deadband(w, deadband_w=0.025, max_gross=2.0)


def get_leakage_test_builders() -> dict[str, Callable[[bl.MarketPanel], np.ndarray]]:
    if not FINRA_CACHE.exists():
        return {}
    return {
        "regsho_short_ratio_20d_ls": build_regsho_short_ratio_20d_ls,
        "regsho_subsector_rel_short_ls": build_regsho_subsector_rel_short_ls,
        "regsho_short_flow_shock_ls": build_regsho_short_flow_shock_ls,
        "regsho_short_flow_mom_ls": build_regsho_short_flow_mom_ls,
        "regsho_exempt_ssr_avoid_ls": build_regsho_exempt_ssr_avoid_ls,
        "regsho_val_short_combo_ls": build_regsho_val_short_combo_ls,
    }


def audit_ibkr_slb_borrow_on_universe(panel: bl.MarketPanel) -> dict[str, Any]:
    """Compute aggregate IBKR live SLB borrow-rate distribution across the 184-stock panel."""
    if not IBKR_SLB_JSON.exists():
        return {"available": False}
    raw = json.loads(IBKR_SLB_JSON.read_text(encoding="utf-8"))
    rates = raw.get("rates", {})
    matched_fees: list[float] = []
    htb_over_500 = 0
    unmatched = 0
    for b in panel.base_tickers:
        rec = rates.get(b.upper()) or rates.get(b.replace(".", " ").upper())
        if rec is None:
            unmatched += 1
        else:
            fee = float(rec["borrow_fee_bps_ann"])
            matched_fees.append(fee)
            if fee > 500.0:
                htb_over_500 += 1
    arr = np.array(matched_fees, dtype=float)
    return {
        "available": True,
        "slb_total_us_symbols": len(rates),
        "panel_matched": len(matched_fees),
        "panel_unmatched": unmatched,
        "median_borrow_bps_ann": round(float(np.median(arr)), 1) if len(arr) else None,
        "p75_borrow_bps_ann": round(float(np.percentile(arr, 75)), 1) if len(arr) else None,
        "p90_borrow_bps_ann": round(float(np.percentile(arr, 90)), 1) if len(arr) else None,
        "max_borrow_bps_ann": round(float(np.max(arr)), 1) if len(arr) else None,
        "htb_gt_500bps_count": htb_over_500,
    }


def main() -> int:
    panel = bl.load_panel()
    slb_stats = audit_ibkr_slb_borrow_on_universe(panel)
    print(f"[IBKR SLB LIVE BORROW AUDIT] {slb_stats}")

    bl.evaluate_and_log(
        panel, "regsho_short_ratio_20d_ls", "FINRA_ShortFlow",
        "20d FINRA daily short-volume ratio (long low / short high), 21d + $250 deadband",
        build_regsho_short_ratio_20d_ls(panel),
        borrow_bps_ann=150.0,
        notes="Wave3 pre-registered $0 FINRA RegSHO 20d short ratio; lag=+1d"
    )
    bl.evaluate_and_log(
        panel, "regsho_subsector_rel_short_ls", "FINRA_ShortFlow",
        "Within-peer-group relative 20d FINRA short-volume ratio, 21d + $250 deadband",
        build_regsho_subsector_rel_short_ls(panel),
        borrow_bps_ann=150.0,
        notes="Wave3 pre-registered peer-demeaned FINRA short flow (removes ETF MM sector bias)"
    )
    bl.evaluate_and_log(
        panel, "regsho_short_flow_shock_ls", "FINRA_ShortFlow",
        "Abnormal FINRA short-flow surge (5d minus 60d short ratio), 10d + $250 deadband",
        build_regsho_short_flow_shock_ls(panel),
        borrow_bps_ann=150.0,
        notes="Wave3 pre-registered short-flow shock reversal/continuation; lag=+1d"
    )
    bl.evaluate_and_log(
        panel, "regsho_short_flow_mom_ls", "FINRA_ShortFlow",
        "55% low 20d FINRA short ratio + 45% 20d return, 21d L/S + $250 deadband",
        build_regsho_short_flow_mom_ls(panel),
        borrow_bps_ann=150.0,
        notes="Wave3 pre-registered informed short-flow confirmed momentum"
    )
    bl.evaluate_and_log(
        panel, "regsho_exempt_ssr_avoid_ls", "FINRA_ShortFlow",
        "20d FINRA ShortExempt/TotalVol (Rule 201 SSR distress avoidance), 21d + deadband",
        build_regsho_exempt_ssr_avoid_ls(panel),
        borrow_bps_ann=150.0,
        notes="Wave3 pre-registered FINRA short-exempt SSR stress avoidance L/S"
    )
    bl.evaluate_and_log(
        panel, "regsho_val_short_combo_ls", "FINRA_ShortFlow_Val",
        "Peer EV/BF-Sales cheapness (60%) + peer low 20d FINRA short ratio (40%), 21d + deadband",
        build_regsho_val_short_combo_ls(panel),
        borrow_bps_ann=150.0,
        notes="Wave3 pre-registered value-trap filter using daily FINRA short flow across 151+ peers"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
