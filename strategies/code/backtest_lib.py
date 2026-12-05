#!/usr/bin/env python3
"""Shared data loader, zero-lookahead backtest engine, $10k IBKR cost model,
Deflated Sharpe Ratio (DSR), and Fractional-Kelly optimizer for SOLITON Step 2/3.

Strictly reads ONLY the four allowed data locations in _gemini_pack_20261205.
Saves per-name result tables and cached panels strictly under work/ (gitignored).
"""

from __future__ import annotations

import csv
import datetime as dt
import json
import math
import pickle
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np


PACK_ROOT = Path(
    r"c:\Users\kelvi\OneDrive\Desktop\Soliton Hedge Fund\_gemini_pack_20261205"
)
WORK_DIR = Path("work")
CACHE_PATH = WORK_DIR / "cache/panel_us_v1.pkl"
RESULTS_DIR = WORK_DIR / "results"
TEST_LOG_PATH = Path("strategies/reports/test_log.csv")

# Pre-registered fixed splits (NEVER tuned on OOS)
IS_START_5Y = dt.date(2021, 12, 1)
IS_END_5Y = dt.date(2024, 11, 30)
OOS_START_5Y = dt.date(2024, 12, 1)
OOS_END_5Y = dt.date(2026, 11, 27)

IS_START_2Y = dt.date(2024, 12, 1)
IS_END_2Y = dt.date(2025, 11, 30)
OOS_START_2Y = dt.date(2025, 12, 1)
OOS_END_2Y = dt.date(2026, 11, 27)

ETF_BENCHMARKS = {
    "IGV_US_Equity",
    "IWM_US_Equity",
    "XLC_US_Equity",
    "XLF_US_Equity",
    "XLI_US_Equity",
    "XLK_US_Equity",
    "XLRE_US_Equity",
    "XLY_US_Equity",
}

TEST_LOG_FIELDS = [
    "strategy_id",
    "family",
    "variant",
    "split_type",
    "n_names",
    "n_events_or_days",
    "is_cagr_pct",
    "is_vol_pct",
    "is_sharpe_net",
    "is_max_dd_pct",
    "oos_cagr_pct",
    "oos_vol_pct",
    "oos_sharpe_gross",
    "oos_sharpe_net",
    "oos_sharpe_2x_cost",
    "oos_sortino",
    "oos_max_dd_pct",
    "oos_hit_rate_pct",
    "oos_mean_daily_bps",
    "oos_cross_name_iqr_bps",
    "oos_turnover_ann",
    "oos_avg_gross",
    "oos_avg_net",
    "oos_beta_spx",
    "oos_alpha_ann_pct",
    "oos_top5_names_share",
    "oos_top5_dates_share",
    "capacity_1pct_adv_mm",
    "verdict",
    "notes",
]


def _pfloat(val: str | None) -> float:
    if not val:
        return math.nan
    s = val.strip()
    if not s or s.startswith("#") or s.lower() in ("na", "n/a", "nan", "null", "none"):
        return math.nan
    try:
        return float(s)
    except ValueError:
        return math.nan


def _pdate(val: str | None) -> dt.date | None:
    if not val or len(val.strip()) < 10:
        return None
    try:
        return dt.date.fromisoformat(val.strip()[:10])
    except ValueError:
        return None


@dataclass
class MarketPanel:
    dates: list[dt.date]
    date_to_idx: dict[dt.date, int]
    tickers: list[str]            # canonical US equity keys e.g. 'ACN_US_Equity'
    base_tickers: list[str]       # short ticker e.g. 'ACN'
    sec_names: list[str]          # Bloomberg string e.g. 'ACN US Equity'
    ticker_to_idx: dict[str, int]
    sec_to_idx: dict[str, int]
    base_to_idx: dict[str, int]

    # (T, N) float64 matrices
    adj_close: np.ndarray
    close: np.ndarray
    ret: np.ndarray               # daily simple return on adj_close: adj[t]/adj[t-1] - 1
    volume: np.ndarray
    adv20_usd: np.ndarray         # trailing 20d average dollar volume (lagged 1d safe)
    half_spread: np.ndarray       # 0.5*(ask-bid)/close clipped [1bp, 50bp], fallback 5bp
    vwap: np.ndarray
    pb: np.ndarray
    ev_sales: np.ndarray          # from bloomberg_ev_to_bf_sales_20261129
    ntm_pe: np.ndarray            # from comp_history_plain
    ntm_ev_ebitda: np.ndarray     # from comp_history_plain
    is_earnings: np.ndarray       # bool (T, N) from comp_events_plain
    si_pct_float: np.ndarray      # semi-monthly short interest % float (aligned to settlement_date)
    si_dtc: np.ndarray            # semi-monthly days to cover (aligned to settlement_date)
    si_shares: np.ndarray         # semi-monthly shares short (aligned to settlement_date)

    # 2-year daily consensus (46 names) aligned to master calendar (T, N)
    best_eps_bf: np.ndarray
    best_sales_bf: np.ndarray
    best_ebitda_bf: np.ndarray

    # Benchmark return series aligned to master calendar (T,)
    benchmarks: dict[str, np.ndarray]

    # Groupings
    peer_groups: dict[str, list[int]]     # group_name -> list of col indices
    ms_sectors: dict[str, list[int]]      # subsector -> list of col indices


def load_panel(force_rebuild: bool = False) -> MarketPanel:
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    if CACHE_PATH.exists() and not force_rebuild:
        with CACHE_PATH.open("rb") as fh:
            return pickle.load(fh)

    bb_dir = PACK_ROOT / "5_series_and_universe/_series/bloomberg_daily_20261129"
    ev_dir = PACK_ROOT / "5_series_and_universe/_series/bloomberg_ev_to_bf_sales_20261129"
    md_dir = PACK_ROOT / "4_market_data"
    ms_path = PACK_ROOT / "5_series_and_universe/_universe/ms_sector_map/ms_sector_map.csv"

    # 1. Identify US equities vs benchmarks (Indices + sector ETFs)
    eq_files: list[Path] = []
    bench_files: list[Path] = []
    for f in sorted(bb_dir.glob("*.csv")):
        stem = f.stem
        if "_Index" in stem or stem in ETF_BENCHMARKS:
            bench_files.append(f)
        elif stem.endswith("_US_Equity"):
            eq_files.append(f)

    # Master trading calendar from SPXT_Index (fallback union of US dates)
    spxt_path = bb_dir / "SPXT_Index.csv"
    cal_dates: list[dt.date] = []
    with spxt_path.open("r", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            d = _pdate(row.get("date"))
            if d:
                cal_dates.append(d)
    cal_dates = sorted(set(cal_dates))
    date_to_idx = {d: i for i, d in enumerate(cal_dates)}
    T = len(cal_dates)

    tickers = [f.stem for f in eq_files]
    base_tickers = [t.replace("_US_Equity", "").replace("_", ".").upper() for t in tickers]
    sec_names = [t.replace("_", " ") for t in tickers]
    N = len(tickers)
    ticker_to_idx = {t: i for i, t in enumerate(tickers)}
    sec_to_idx = {s: i for i, s in enumerate(sec_names)}
    base_to_idx = {b: i for i, b in enumerate(base_tickers)}
    # Also map e.g. 'BRK B US Equity' and 'BRK.B'
    for i, t in enumerate(tickers):
        b_alt = t.split("_")[0].upper()
        if b_alt not in base_to_idx:
            base_to_idx[b_alt] = i

    adj_close = np.full((T, N), np.nan)
    close = np.full((T, N), np.nan)
    volume = np.full((T, N), np.nan)
    half_spread = np.full((T, N), 0.0005)
    vwap = np.full((T, N), np.nan)
    pb = np.full((T, N), np.nan)

    for j, f in enumerate(eq_files):
        with f.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                d = _pdate(row.get("date"))
                if d is None or d not in date_to_idx:
                    continue
                i = date_to_idx[d]
                c = _pfloat(row.get("close"))
                ac = _pfloat(row.get("adj_close"))
                if math.isnan(ac):
                    ac = c
                close[i, j] = c
                adj_close[i, j] = ac
                volume[i, j] = _pfloat(row.get("volume"))
                vwap[i, j] = _pfloat(row.get("vwap"))
                pb[i, j] = _pfloat(row.get("pb"))
                bid = _pfloat(row.get("close_bid"))
                ask = _pfloat(row.get("close_ask"))
                if not math.isnan(bid) and not math.isnan(ask) and not math.isnan(c) and c > 0 and ask >= bid > 0:
                    hs = 0.5 * (ask - bid) / c
                    half_spread[i, j] = min(max(hs, 0.0001), 0.0050)

    # Daily simple total returns on adj_close (guard extreme corrupted ticks)
    ret = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        raw_ret = adj_close[1:] / adj_close[:-1] - 1.0
    # Guard against impossible prices (<=0) or non-finite
    raw_ret[~np.isfinite(raw_ret)] = np.nan
    ret[1:] = raw_ret

    # Trailing 20d average dollar volume
    dvol = close * volume
    adv20_usd = np.full((T, N), np.nan)
    for t in range(19, T):
        win = dvol[t - 19 : t + 1]
        with np.errstate(invalid="ignore"):
            adv20_usd[t] = np.nanmean(win, axis=0)

    # Benchmarks
    benchmarks: dict[str, np.ndarray] = {}
    for f in bench_files:
        arr = np.full(T, np.nan)
        with f.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                d = _pdate(row.get("date"))
                if d is not None and d in date_to_idx:
                    ac = _pfloat(row.get("adj_close"))
                    c = _pfloat(row.get("close"))
                    arr[date_to_idx[d]] = ac if not math.isnan(ac) else c
        bret = np.full(T, np.nan)
        with np.errstate(divide="ignore", invalid="ignore"):
            r = arr[1:] / arr[:-1] - 1.0
        r[~np.isfinite(r)] = np.nan
        bret[1:] = r
        benchmarks[f.stem] = bret

    # 2. EV / Blended Forward Sales
    ev_sales = np.full((T, N), np.nan)
    for f in sorted(ev_dir.glob("*.csv")):
        if f.stem not in ticker_to_idx:
            continue
        j = ticker_to_idx[f.stem]
        with f.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                d = _pdate(row.get("date"))
                if d is not None and d in date_to_idx:
                    v = _pfloat(row.get("ev_to_bf_sales"))
                    if not math.isnan(v) and v > 0:
                        ev_sales[date_to_idx[d], j] = v

    # 3. comp_history (NTM pe, NTM ev_ebitda) & comp_events (earnings dates) & comps (peer groups)
    ntm_pe = np.full((T, N), np.nan)
    ntm_ev_ebitda = np.full((T, N), np.nan)
    is_earnings = np.zeros((T, N), dtype=bool)
    peer_sets: dict[str, set[int]] = defaultdict(set)

    for f in sorted(md_dir.rglob("comp_history_*.csv")):
        with f.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                sec = (row.get("security") or "").strip()
                j = sec_to_idx.get(sec)
                if j is None:
                    continue
                d = _pdate(row.get("date"))
                if d is None or d not in date_to_idx:
                    continue
                v = _pfloat(row.get("value"))
                if math.isnan(v) or v <= 0:
                    continue
                fld = (row.get("field") or "").strip().lower()
                i = date_to_idx[d]
                if fld == "pe":
                    ntm_pe[i, j] = v
                elif fld == "ev_ebitda":
                    ntm_ev_ebitda[i, j] = v

    for f in sorted(md_dir.rglob("comp_events_*.csv")):
        with f.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                sec = (row.get("security") or "").strip()
                j = sec_to_idx.get(sec)
                if j is None:
                    continue
                d = _pdate(row.get("date"))
                if d is None:
                    continue
                # Map weekend/holiday announcement date to next trading day if within 4 days
                idx = date_to_idx.get(d)
                if idx is None:
                    for off in range(1, 5):
                        d2 = d + dt.timedelta(days=off)
                        if d2 in date_to_idx:
                            idx = date_to_idx[d2]
                            break
                if idx is not None:
                    is_earnings[idx, j] = True

    for f in sorted(md_dir.rglob("comps_*.csv")):
        tkr_parent = f.parent.name
        with f.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                sec = (row.get("security") or "").strip()
                j = sec_to_idx.get(sec)
                if j is None:
                    continue
                grp = (row.get("group") or "").strip() or f"peers_{tkr_parent}"
                peer_sets[f"{tkr_parent}::{grp}"].add(j)

    # 4. Short interest (semi-monthly, indexed by settlement_date)
    si_pct_float = np.full((T, N), np.nan)
    si_dtc = np.full((T, N), np.nan)
    si_shares = np.full((T, N), np.nan)
    for f in sorted(md_dir.rglob("short_interest_*.csv")):
        tkr_b = f.parent.name.upper()
        j = base_to_idx.get(tkr_b)
        if j is None:
            continue
        with f.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                d = _pdate(row.get("settlement_date"))
                if d is None:
                    continue
                idx = date_to_idx.get(d)
                if idx is None:
                    # snap backward or forward 1-3 days to nearest trading day <= d
                    for off in range(1, 5):
                        d2 = d - dt.timedelta(days=off)
                        if d2 in date_to_idx:
                            idx = date_to_idx[d2]
                            break
                if idx is not None:
                    pf = _pfloat(row.get("pct_float"))
                    dtc = _pfloat(row.get("days_to_cover"))
                    sh = _pfloat(row.get("shares_short"))
                    if not math.isnan(pf):
                        si_pct_float[idx, j] = pf
                    if not math.isnan(dtc):
                        si_dtc[idx, j] = dtc
                    if not math.isnan(sh):
                        si_shares[idx, j] = sh

    # 5. Consensus history (2yr daily, 46 names)
    best_eps_bf = np.full((T, N), np.nan)
    best_sales_bf = np.full((T, N), np.nan)
    best_ebitda_bf = np.full((T, N), np.nan)
    for f in sorted(md_dir.rglob("consensus_history_*.csv")):
        with f.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                if (row.get("period") or "").strip() != "BF":
                    continue
                sec = (row.get("security") or "").strip()
                j = sec_to_idx.get(sec)
                if j is None:
                    continue
                d = _pdate(row.get("date"))
                if d is None or d not in date_to_idx:
                    continue
                v = _pfloat(row.get("value"))
                if math.isnan(v):
                    continue
                fld = (row.get("field") or "").strip()
                i = date_to_idx[d]
                if fld == "BEST_EPS":
                    best_eps_bf[i, j] = v
                elif fld == "BEST_SALES":
                    best_sales_bf[i, j] = v
                elif fld == "BEST_EBITDA":
                    best_ebitda_bf[i, j] = v

    # 6. MS sector map
    ms_sectors_sets: dict[str, set[int]] = defaultdict(set)
    if ms_path.exists():
        with ms_path.open("r", encoding="utf-8-sig", errors="replace") as fh:
            for row in csv.DictReader(fh):
                t = (row.get("ticker") or "").strip().upper()
                sec_grp = (row.get("ms_sector_package") or "").strip()
                j = base_to_idx.get(t)
                if j is not None and sec_grp:
                    ms_sectors_sets[sec_grp].add(j)

    panel = MarketPanel(
        dates=cal_dates,
        date_to_idx=date_to_idx,
        tickers=tickers,
        base_tickers=base_tickers,
        sec_names=sec_names,
        ticker_to_idx=ticker_to_idx,
        sec_to_idx=sec_to_idx,
        base_to_idx=base_to_idx,
        adj_close=adj_close,
        close=close,
        ret=ret,
        volume=volume,
        adv20_usd=adv20_usd,
        half_spread=half_spread,
        vwap=vwap,
        pb=pb,
        ev_sales=ev_sales,
        ntm_pe=ntm_pe,
        ntm_ev_ebitda=ntm_ev_ebitda,
        is_earnings=is_earnings,
        si_pct_float=si_pct_float,
        si_dtc=si_dtc,
        si_shares=si_shares,
        best_eps_bf=best_eps_bf,
        best_sales_bf=best_sales_bf,
        best_ebitda_bf=best_ebitda_bf,
        benchmarks=benchmarks,
        peer_groups={k: sorted(v) for k, v in peer_sets.items() if len(v) >= 2},
        ms_sectors={k: sorted(v) for k, v in ms_sectors_sets.items() if len(v) >= 2},
    )
    with CACHE_PATH.open("wb") as fh:
        pickle.dump(panel, fh, protocol=pickle.HIGHEST_PROTOCOL)
    return panel


# ---------------------------------------------------------------------------
# Backtest simulator & metrics
# ---------------------------------------------------------------------------

def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def deflated_sharpe_ratio(
    returns: np.ndarray, n_trials: int, sr_benchmark: float = 0.0
) -> float:
    """Bailey & Lopez de Prado (2014) Deflated Sharpe Ratio probability [0, 1]."""
    r = returns[np.isfinite(returns)]
    T = len(r)
    if T < 30:
        return 0.0
    sd = float(np.std(r, ddof=1))
    if sd <= 1e-12:
        return 0.0
    sr_daily = float(np.mean(r)) / sd
    # Skewness and excess kurtosis
    z = (r - float(np.mean(r))) / sd
    skew = float(np.mean(z ** 3))
    kurt = float(np.mean(z ** 4))
    # Expected max SR under null for n_trials (approx Euler-Mascheroni)
    n_eff = max(int(n_trials), 1)
    if n_eff == 1:
        sr0 = sr_benchmark / math.sqrt(252.0)
    else:
        euler_gamma = 0.5772156649
        # Approximate inverse normal for (1 - 1/N)
        def inv_norm(p: float) -> float:
            # Acklam/Beasley-Springer rough accurate rational or binary search
            lo, hi = -8.0, 8.0
            for _ in range(40):
                mid = 0.5 * (lo + hi)
                if _norm_cdf(mid) < p:
                    lo = mid
                else:
                    hi = mid
            return 0.5 * (lo + hi)

        sr_std_trials = 1.0 / math.sqrt(T)
        z1 = inv_norm(1.0 - 1.0 / n_eff)
        z2 = inv_norm(1.0 - 1.0 / (n_eff * math.e))
        sr0 = sr_benchmark / math.sqrt(252.0) + sr_std_trials * (
            (1.0 - euler_gamma) * z1 + euler_gamma * z2
        )
    denom_sq = max(1.0 - skew * sr_daily + ((kurt - 1.0) / 4.0) * (sr_daily ** 2), 1e-8)
    z_stat = (sr_daily - sr0) * math.sqrt(T - 1) / math.sqrt(denom_sq)
    return _norm_cdf(z_stat)


def simulate_weights(
    panel: MarketPanel,
    target_w: np.ndarray,
    *,
    nav_usd: float = 10_000.0,
    max_gross: float = 2.0,
    impact_bps_per_side: float = 5.0,
    borrow_bps_ann: float = 100.0,
    margin_spread_bps_ann: float = 150.0,
    cost_multiplier: float = 1.0,
    min_adv_usd: float = 1_000_000.0,
    min_price: float = 5.0,
    include_ticket_fee: bool = True,
) -> dict[str, Any]:
    """Simulate daily portfolio returns from target weights W[t] held over (t -> t+1).

    IMPORTANT CONVENTION:
      W[t] MUST be computed strictly from data available BEFORE/AT close of t
      (all strategy scripts enforce >=1-day signal lag so W[t] uses <= t-1 data
      or t-close reaction -> held t+1..).
      Gross return on day t+1 is sum_i W[t, i] * panel.ret[t+1, i].
      Trade cost is charged on day t when rebalancing from W[t-1] to W[t].
    """
    T, N = panel.ret.shape
    W = np.where(np.isfinite(target_w), target_w, 0.0).copy()

    # Enforce tradability mask (price >= min_price, adv20 >= min_adv_usd, valid close)
    # Using lagged t-1 price/ADV so mask itself has zero look-ahead
    tradable = np.zeros((T, N), dtype=bool)
    tradable[1:] = (
        np.isfinite(panel.close[:-1])
        & (panel.close[:-1] >= min_price)
        & np.isfinite(panel.adv20_usd[:-1])
        & (panel.adv20_usd[:-1] >= min_adv_usd)
    )
    W[~tradable] = 0.0

    # Enforce Reg-T gross cap <= max_gross
    gross = np.sum(np.abs(W), axis=1)
    over = gross > max_gross
    if np.any(over):
        W[over] *= (max_gross / gross[over])[:, None]

    # Portfolio daily PnL on day t earned from holding W[t-1] over (t-1 -> t)
    W_prev = np.zeros_like(W)
    W_prev[1:] = W[:-1]
    r_clean = np.where(np.isfinite(panel.ret), panel.ret, 0.0)
    per_name_gross = W_prev * r_clean               # (T, N)
    gross_ret = np.sum(per_name_gross, axis=1)      # (T,)

    # Rebalance turnover on day t: |W[t] - W[t-1]| (paid at close t)
    dW = np.abs(W - W_prev)
    turnover_oneway = 0.5 * np.sum(dW, axis=1)      # one-way daily turnover

    # Variable cost: half_spread + impact per side
    per_side_rate = cost_multiplier * (panel.half_spread + impact_bps_per_side / 10_000.0)
    var_cost_mat = dW * per_side_rate

    # IBKR $10k tiered ticket cost: max($0.35, $0.0035 * shares), capped at 1% trade value
    ticket_cost_mat = np.zeros_like(dW)
    if include_ticket_fee and nav_usd > 0:
        traded = dW > 1e-4
        notional = dW * nav_usd
        px_safe = np.where(np.isfinite(panel.close) & (panel.close > 0), panel.close, 50.0)
        shares = notional / px_safe
        fee_usd = np.minimum(0.01 * notional, np.maximum(0.35, 0.0035 * shares)) * cost_multiplier
        ticket_cost_mat = np.where(traded, fee_usd / nav_usd, 0.0)

    trade_cost = np.sum(var_cost_mat + ticket_cost_mat, axis=1)

    # Financing & borrow cost accrued daily on W_prev
    short_gross = np.sum(np.maximum(-W_prev, 0.0), axis=1)
    total_gross = np.sum(np.abs(W_prev), axis=1)
    borrow_cost = short_gross * (borrow_bps_ann * cost_multiplier / 10_000.0 / 252.0)
    margin_cost = np.maximum(total_gross - 1.0, 0.0) * (margin_spread_bps_ann / 10_000.0 / 252.0)

    net_ret = gross_ret - trade_cost - borrow_cost - margin_cost
    # Clip single-day return at -0.95 to keep log-wealth finite
    net_ret = np.clip(net_ret, -0.95, 5.0)
    per_name_net = per_name_gross - var_cost_mat - ticket_cost_mat

    # Capacity estimate at 1% of 20d ADV across active positions
    active = np.abs(W_prev) > 1e-4
    cap_per_day = []
    for t in range(T):
        idx = np.where(active[t])[0]
        if len(idx) == 0:
            continue
        advs = panel.adv20_usd[t, idx]
        ws = np.abs(W_prev[t, idx])
        valid = np.isfinite(advs) & (advs > 0) & (ws > 0)
        if np.any(valid):
            # max portfolio NAV such that for every active stock: NAV * |w_i| <= 0.01 * ADV_i
            cap_usd = float(np.min(0.01 * advs[valid] / ws[valid]))
            cap_per_day.append(cap_usd)
    cap_mm = float(np.median(cap_per_day) / 1e6) if cap_per_day else 0.0

    return {
        "gross_ret": gross_ret,
        "net_ret": net_ret,
        "per_name_net": per_name_net,
        "weights": W,
        "turnover_oneway": turnover_oneway,
        "gross_exposure": total_gross,
        "net_exposure": np.sum(W_prev, axis=1),
        "capacity_1pct_adv_mm": cap_mm,
    }


def slice_metrics(
    panel: MarketPanel,
    sim: dict[str, Any],
    start: dt.date,
    end: dt.date,
) -> dict[str, Any]:
    mask = np.array([start <= d <= end for d in panel.dates], dtype=bool)
    r_net = sim["net_ret"][mask]
    r_gross = sim["gross_ret"][mask]
    gross_exp = sim["gross_exposure"][mask]
    net_exp = sim["net_exposure"][mask]
    to = sim["turnover_oneway"][mask]
    pn = sim["per_name_net"][mask]
    spx = panel.benchmarks["SPXT_Index"][mask]
    dates_sub = [d for d, m in zip(panel.dates, mask) if m]

    T = len(r_net)
    if T < 10:
        return {k: 0.0 for k in (
            "cagr_pct", "vol_pct", "sharpe_gross", "sharpe_net", "sortino",
            "max_dd_pct", "hit_rate_pct", "mean_daily_bps", "cross_name_iqr_bps",
            "turnover_ann", "avg_gross", "avg_net", "beta_spx", "alpha_ann_pct",
            "top5_names_share", "top5_dates_share", "active_days",
        )}

    eq = np.cumprod(1.0 + r_net)
    yrs = T / 252.0
    cagr = (eq[-1] ** (1.0 / yrs) - 1.0) if eq[-1] > 0 else -1.0
    vol = float(np.std(r_net, ddof=1) * math.sqrt(252.0))
    mean_ann = float(np.mean(r_net) * 252.0)
    sharpe_net = mean_ann / vol if vol > 1e-10 else 0.0

    vol_g = float(np.std(r_gross, ddof=1) * math.sqrt(252.0))
    sharpe_gross = (float(np.mean(r_gross) * 252.0) / vol_g) if vol_g > 1e-10 else 0.0

    neg = r_net[r_net < 0]
    down_vol = float(np.std(neg, ddof=1) * math.sqrt(252.0)) if len(neg) > 2 else vol
    sortino = mean_ann / down_vol if down_vol > 1e-10 else 0.0

    peak = np.maximum.accumulate(eq)
    dd = eq / peak - 1.0
    max_dd = float(np.min(dd))

    active_mask = gross_exp > 1e-4
    active_days = int(np.sum(active_mask))
    hit_rate = float(np.mean(r_net[active_mask] > 0)) if active_days > 0 else 0.0
    mean_daily_bps = float(np.mean(r_net[active_mask]) * 10_000.0) if active_days > 0 else 0.0

    # Cross-name PnL spread & top-5 concentration
    name_pnl = np.sum(pn, axis=0)
    active_names = np.sum(np.abs(pn) > 1e-9, axis=0) > 0
    if np.sum(active_names) >= 4:
        q75, q25 = np.percentile(name_pnl[active_names] * 10_000.0, [75, 25])
        iqr_bps = float(q75 - q25)
    else:
        iqr_bps = 0.0

    tot_pnl = float(np.sum(r_net))
    if abs(tot_pnl) > 1e-6:
        top5_names_share = float(np.sum(np.sort(name_pnl)[-5:]) / abs(tot_pnl))
        top5_dates_share = float(np.sum(np.sort(r_net)[-5:]) / abs(tot_pnl))
    else:
        top5_names_share = 0.0
        top5_dates_share = 0.0

    # Beta & Alpha vs SPXT
    valid_b = np.isfinite(spx) & np.isfinite(r_net)
    if np.sum(valid_b) > 20 and np.var(spx[valid_b]) > 1e-12:
        cov = np.cov(r_net[valid_b], spx[valid_b])[0, 1]
        var_b = np.var(spx[valid_b], ddof=1)
        beta = float(cov / var_b)
        alpha_ann = float((np.mean(r_net[valid_b]) - beta * np.mean(spx[valid_b])) * 252.0)
    else:
        beta, alpha_ann = 0.0, 0.0

    # Per-name dict (for saving to work/results/ only)
    per_name_table = {
        panel.base_tickers[j]: round(float(name_pnl[j] * 100.0), 4)
        for j in range(len(panel.base_tickers))
        if active_names[j]
    }

    return {
        "cagr_pct": round(cagr * 100.0, 2),
        "vol_pct": round(vol * 100.0, 2),
        "sharpe_gross": round(sharpe_gross, 3),
        "sharpe_net": round(sharpe_net, 3),
        "sortino": round(sortino, 3),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "hit_rate_pct": round(hit_rate * 100.0, 2),
        "mean_daily_bps": round(mean_daily_bps, 2),
        "cross_name_iqr_bps": round(iqr_bps, 1),
        "turnover_ann": round(float(np.mean(to) * 252.0), 2),
        "avg_gross": round(float(np.mean(gross_exp)), 3),
        "avg_net": round(float(np.mean(net_exp)), 3),
        "beta_spx": round(beta, 3),
        "alpha_ann_pct": round(alpha_ann * 100.0, 2),
        "top5_names_share": round(top5_names_share, 3),
        "top5_dates_share": round(top5_dates_share, 3),
        "active_days": active_days,
        "r_net": r_net,
        "dates": [d.isoformat() for d in dates_sub],
        "per_name_pct": per_name_table,
    }


def evaluate_and_log(
    panel: MarketPanel,
    strategy_id: str,
    family: str,
    variant: str,
    target_w: np.ndarray,
    *,
    split_type: str = "5y",
    borrow_bps_ann: float = 100.0,
    n_events_or_days: int | None = None,
    notes: str = "",
) -> dict[str, Any]:
    if split_type == "5y":
        is_s, is_e = IS_START_5Y, IS_END_5Y
        oos_s, oos_e = OOS_START_5Y, OOS_END_5Y
    else:
        is_s, is_e = IS_START_2Y, IS_END_2Y
        oos_s, oos_e = OOS_START_2Y, OOS_END_2Y

    sim1 = simulate_weights(panel, target_w, borrow_bps_ann=borrow_bps_ann, cost_multiplier=1.0)
    sim2 = simulate_weights(panel, target_w, borrow_bps_ann=borrow_bps_ann, cost_multiplier=2.0)

    m_is = slice_metrics(panel, sim1, is_s, is_e)
    m_oos = slice_metrics(panel, sim1, oos_s, oos_e)
    m_oos2 = slice_metrics(panel, sim2, oos_s, oos_e)

    n_names_active = int(np.sum(np.any(np.abs(sim1["weights"]) > 1e-4, axis=0)))
    ev_cnt = n_events_or_days if n_events_or_days is not None else m_oos["active_days"]

    # Preliminary verdict tag
    if m_oos["sharpe_net"] >= 0.70 and m_oos2["sharpe_net"] >= 0.35 and m_is["sharpe_net"] >= 0.30:
        verdict = "SURVIVOR"
    elif m_oos["sharpe_net"] >= 0.40 and m_is["sharpe_net"] >= 0.20:
        verdict = "BORDERLINE"
    else:
        verdict = "FAIL"

    row = {
        "strategy_id": strategy_id,
        "family": family,
        "variant": variant,
        "split_type": split_type,
        "n_names": n_names_active,
        "n_events_or_days": ev_cnt,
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
        "capacity_1pct_adv_mm": round(sim1["capacity_1pct_adv_mm"], 2),
        "verdict": verdict,
        "notes": notes,
    }

    # Upsert into strategies/reports/test_log.csv
    TEST_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    existing: list[dict[str, Any]] = []
    if TEST_LOG_PATH.exists():
        with TEST_LOG_PATH.open("r", encoding="utf-8", newline="") as fh:
            existing = [r for r in csv.DictReader(fh) if r.get("strategy_id") != strategy_id]
    existing.append(row)
    with TEST_LOG_PATH.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=TEST_LOG_FIELDS)
        w.writeheader()
        w.writerows(existing)

    # Save detailed per-name & daily returns to gitignored work/results/
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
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
    (RESULTS_DIR / f"{strategy_id}.json").write_text(json.dumps(out_obj), encoding="utf-8")

    print(
        f"[{verdict:10s}] {strategy_id:28s} | IS SR={row['is_sharpe_net']:+5.2f} ({row['is_cagr_pct']:+6.1f}%) | "
        f"OOS SR={row['oos_sharpe_net']:+5.2f} (2x={row['oos_sharpe_2x_cost']:+5.2f}) "
        f"CAGR={row['oos_cagr_pct']:+6.1f}% Vol={row['oos_vol_pct']:4.1f}% DD={row['oos_max_dd_pct']:6.1f}% "
        f"TO={row['oos_turnover_ann']:5.1f}x Beta={row['oos_beta_spx']:+4.2f}"
    )
    return row


# ---------------------------------------------------------------------------
# Signal & Sizing Utilities (Strictly Lagged)
# ---------------------------------------------------------------------------

def rolling_vol(ret: np.ndarray, window: int = 20) -> np.ndarray:
    T, N = ret.shape
    out = np.full((T, N), np.nan)
    for t in range(window - 1, T):
        win = ret[t - window + 1 : t + 1]
        valid = np.sum(np.isfinite(win), axis=0) >= max(window // 2, 5)
        with np.errstate(invalid="ignore"):
            sd = np.nanstd(win, axis=0, ddof=1)
        out[t] = np.where(valid & (sd > 1e-6), sd, np.nan)
    return out


def cs_rank_weights(
    score: np.ndarray,
    vol: np.ndarray,
    *,
    top_k: int = 10,
    long_short: bool = True,
    target_gross: float = 1.6,
    single_cap: float = 0.20,
    rebalance_every: int = 1,
    signal_lag: int = 1,
) -> np.ndarray:
    """Build strictly lagged inverse-vol weighted top-K / bottom-K portfolio.

    On rebalance day t, uses score[t - signal_lag] and vol[t - signal_lag].
    Holds weights constant between rebalance days.
    """
    T, N = score.shape
    W = np.zeros((T, N))
    cur = np.zeros(N)
    for t in range(signal_lag, T):
        if (t - signal_lag) % rebalance_every == 0:
            s = score[t - signal_lag]
            v = vol[t - signal_lag]
            ok = np.isfinite(s) & np.isfinite(v) & (v > 1e-5)
            idx = np.where(ok)[0]
            new_w = np.zeros(N)
            if len(idx) >= (2 * top_k if long_short else top_k):
                order = idx[np.argsort(s[idx])]
                longs = order[-top_k:]
                inv_v_l = 1.0 / np.clip(v[longs], 0.005, 0.15)
                inv_v_l /= np.sum(inv_v_l)
                long_gross = target_gross / 2.0 if long_short else target_gross
                new_w[longs] = np.minimum(inv_v_l * long_gross, single_cap)
                if np.sum(new_w[longs]) > 0:
                    new_w[longs] *= long_gross / np.sum(new_w[longs])
                if long_short:
                    shorts = order[:top_k]
                    inv_v_s = 1.0 / np.clip(v[shorts], 0.005, 0.15)
                    inv_v_s /= np.sum(inv_v_s)
                    short_gross = target_gross / 2.0
                    new_w[shorts] = -np.minimum(inv_v_s * short_gross, single_cap)
                    if np.sum(np.abs(new_w[shorts])) > 0:
                        new_w[shorts] *= short_gross / np.sum(np.abs(new_w[shorts]))
            cur = new_w
        W[t] = cur
    return W


def joint_kelly_weights(
    R: np.ndarray,
    *,
    kelly_fraction: float = 0.5,
    max_sum_weights: float = 2.0,
    max_single_sleeve: float = 1.0,
    n_iter: int = 800,
    lr: float = 0.25,
) -> np.ndarray:
    """Solve max_{w >= 0, sum(w) <= max_sum_weights} mean(log(1 + R @ w)) via projected ascent,
    then scale by kelly_fraction (matching trading-main/trading/core/optimize.py philosophy).
    """
    T, K = R.shape
    if K == 0 or T < 20:
        return np.zeros(K)
    w = np.full(K, min(0.25, max_sum_weights / K))
    for it in range(n_iter):
        port_r = R @ w
        denom = np.clip(1.0 + port_r, 0.05, None)
        grad = np.mean(R / denom[:, None], axis=0)
        step = lr / (1.0 + 0.003 * it)
        w = w + step * grad
        # Project onto [0, max_single_sleeve] and sum(w) <= max_sum_weights
        w = np.clip(w, 0.0, max_single_sleeve)
        s = float(np.sum(w))
        if s > max_sum_weights:
            w *= max_sum_weights / s
    return w * kelly_fraction


def apply_rebalance_deadband(
    target_w: np.ndarray,
    *,
    deadband_w: float = 0.025,
    max_gross: float = 2.0,
) -> np.ndarray:
    """Strictly causal $250 (2.5% NAV) no-trade deadband filter for $10k IBKR accounts.

    - Always executes full exits (target == 0.0).
    - Skips partial trades where |target_w[t, i] - cur[i]| < deadband_w.
    - Re-scales daily gross to <= max_gross if held drift exceeds Reg-T cap.
    """
    T, N = target_w.shape
    W_clean = np.where(np.isfinite(target_w), target_w, 0.0)
    W_out = np.zeros((T, N), dtype=float)
    cur = np.zeros(N, dtype=float)
    for t in range(T):
        tgt = W_clean[t]
        nxt = cur.copy()
        full_exit = (tgt == 0.0) & (cur != 0.0)
        trade_ok = np.abs(tgt - cur) >= deadband_w
        update = full_exit | trade_ok
        nxt[update] = tgt[update]
        g = float(np.sum(np.abs(nxt)))
        if g > max_gross:
            nxt *= max_gross / g
        W_out[t] = nxt
        cur = nxt
    return W_out


def regularized_fractional_kelly(
    R: np.ndarray,
    *,
    kelly_fraction: float = 0.50,
    mean_shrinkage: float = 0.55,
    cov_shrinkage: float = 0.25,
    target_ann_vol: float = 0.28,
    max_single_share: float = 0.45,
) -> np.ndarray:
    """IS-only Regularized Fractional-Kelly sleeve allocator.

    Shrinks sample sleeve means toward an equal-Sharpe (inverse-vol) prior and shrinks
    sample covariance toward its diagonal (Ledoit-Wolf style) to prevent high-beta IS
    over-allocation while still rewarding genuinely negative/low-correlation diversifiers.
    """
    T, K = R.shape
    if K == 0 or T < 30:
        return np.zeros(K)
    mu_d = np.mean(R, axis=0)
    cov_d = np.cov(R.T, ddof=1) if K > 1 else np.array([[float(np.var(R[:, 0], ddof=1))]])
    diag_var = np.maximum(np.diag(cov_d), 1e-10)
    sig_d = np.sqrt(diag_var)

    # 1. Covariance shrinkage toward diagonal
    cov_reg = (1.0 - cov_shrinkage) * cov_d + cov_shrinkage * np.diag(diag_var)

    # 2. Mean shrinkage toward equal-Sharpe prior (positive sleeves only)
    sr_d = np.clip(mu_d / sig_d, 0.0, 0.20)
    pos_sr = sr_d[sr_d > 0]
    sr_prior = float(np.mean(pos_sr)) if len(pos_sr) > 0 else 0.0
    mu_prior = sr_prior * sig_d
    mu_reg = (1.0 - mean_shrinkage) * np.maximum(mu_d, 0.0) + mean_shrinkage * mu_prior

    # 3. Non-negative quadratic Kelly optimum: max_{w >= 0} w^T mu_reg - 0.5 w^T cov_reg w
    # Projected gradient ascent with exact Hessian Lipschitz step
    eig_max = float(np.max(np.linalg.eigvalsh(cov_reg)))
    step = 0.5 / max(eig_max, 1e-10)
    w = np.full(K, 1.0 / K)
    for _ in range(1500):
        grad = mu_reg - cov_reg @ w
        w = np.maximum(w + step * grad, 0.0)

    # Cap any single sleeve's share of total weight sum to preserve diversification
    w_sum = float(np.sum(w))
    if w_sum <= 1e-12:
        w = (1.0 / sig_d)
        w /= float(np.sum(w))
    else:
        w = w / w_sum
        for _ in range(10):
            over = w > max_single_share
            if not np.any(over):
                break
            w = np.minimum(w, max_single_share)
            w /= float(np.sum(w))

    # Scale by fractional Kelly & target annualized vol (evaluated strictly on IS R)
    port_var_ann = float(w @ cov_reg @ w) * 252.0
    port_vol_ann = math.sqrt(max(port_var_ann, 1e-10))
    # Full Kelly scale on regularized moments = (w^T mu_reg) / (w^T cov_reg w)
    full_k_scale = float(w @ mu_reg) / max(float(w @ cov_reg @ w), 1e-10)
    frac_k_scale = max(full_k_scale * kelly_fraction, 0.0)
    vol_cap_scale = target_ann_vol / port_vol_ann
    final_scale = min(frac_k_scale, vol_cap_scale)
    return w * final_scale
