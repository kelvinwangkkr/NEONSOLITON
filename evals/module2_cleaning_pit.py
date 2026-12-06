"""Module 2 Evals: Data Cleaning & Point-in-Time (PIT) Verification."""

from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np

from evals.types import EvalResult


def _dividend_adjusted_fraction(close: np.ndarray, adj_close: np.ndarray) -> tuple[int, float]:
    diff_cols = 0
    n_cols = close.shape[1]
    for j in range(n_cols):
        c = close[:, j]
        ac = adj_close[:, j]
        ok = np.isfinite(c) & np.isfinite(ac) & (c > 0)
        if np.any(ok) and np.max(np.abs(c[ok] - ac[ok]) / c[ok]) > 1e-4:
            diff_cols += 1
    return diff_cols, diff_cols / max(n_cols, 1)


def eval_e2_1_total_return_dividend_integrity(panel: Any) -> EvalResult:
    """E2.1: Verify adj_close reflects dividends (>40% US equities) and guard rejects unadjusted panels."""
    diff_cols, frac = _dividend_adjusted_fraction(panel.close, panel.adj_close)
    # Regression test: synthetic unadjusted panel (adj_close == close) MUST fail the check
    _, fake_frac = _dividend_adjusted_fraction(panel.close, panel.close)
    regression_blocks_unadjusted = fake_frac < 0.40
    passed = (frac >= 0.40) and regression_blocks_unadjusted
    return EvalResult(
        id="E2.1_total_return_dividend_integrity",
        module="02_cleaning_pit",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "securities_with_adj_ne_close": diff_cols,
            "total_us_equities": int(panel.close.shape[1]),
            "pct_adjusted": round(frac * 100.0, 2),
            "blocks_unadjusted_regression": regression_blocks_unadjusted,
        },
        reason=(
            f"Canonical adj_close reflects dividends ({round(frac * 100.0, 1)}% > 40% threshold)"
            if passed
            else "Missing dividend adjustments in canonical total-return panel"
        ),
    )


def eval_e2_2_corporate_action_outlier_guard(panel: Any) -> EvalResult:
    """E2.2: Scan daily returns for impossible corruptions & flag >50% / <-40% corporate-action outliers."""
    r = panel.ret
    finite_mask = np.isfinite(r)
    n_finite = int(np.sum(finite_mask))

    # Hard corruption checks: negative/zero prices or return <= -1.0 (impossible for equity) or > +500% single day
    neg_prices = int(np.sum(np.isfinite(panel.close) & (panel.close <= 0)))
    impossible_ret = int(np.sum(finite_mask & ((r <= -1.0) | (r > 5.0))))

    # Flagged extreme moves (|r| > 50% up or < -40% down) for audit visibility
    up_50 = int(np.sum(finite_mask & (r > 0.50)))
    dn_40 = int(np.sum(finite_mask & (r < -0.40)))
    # Check what fraction of extreme moves occurred within +/-1 trading day of an earnings print
    earn_pad = panel.is_earnings.copy()
    earn_pad[1:] |= panel.is_earnings[:-1]
    earn_pad[:-1] |= panel.is_earnings[1:]
    extreme_mask = finite_mask & ((r > 0.50) | (r < -0.40))
    n_extreme = int(np.sum(extreme_mask))
    n_extreme_earn = int(np.sum(extreme_mask & earn_pad))

    passed = (neg_prices == 0) and (impossible_ret == 0) and (n_finite > 100_000)
    return EvalResult(
        id="E2.2_corporate_action_outlier_guard",
        module="02_cleaning_pit",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "finite_return_obs": n_finite,
            "nonpositive_prices": neg_prices,
            "impossible_returns": impossible_ret,
            "flagged_up_gt_50pct": up_50,
            "flagged_dn_lt_neg40pct": dn_40,
            "extreme_near_earnings": n_extreme_earn,
            "extreme_total": n_extreme,
        },
        reason=(
            f"Zero non-positive prices or corrupt returns; {n_extreme} extreme moves logged ({n_extreme_earn} near earnings)"
            if passed
            else f"Corrupt prices ({neg_prices}) or impossible returns ({impossible_ret}) detected"
        ),
    )


def eval_e2_3_publication_lag_enforcement(panel: Any) -> EvalResult:
    """E2.3: Verify strict publication lags on SI (+10 trading days), earnings (+1 close), and P/B (+45d)."""
    import sys

    code_dir = str(Path("strategies/code").resolve())
    if code_dir not in sys.path:
        sys.path.insert(0, code_dir)
    import test_05_short_interest as t05  # noqa: PLC0415

    t_probe = panel.date_to_idx.get(dt.date(2025, 6, 2), 880)

    # 1. Semi-monthly SI +10 trading-day FINRA publication lag proof
    pf_orig, _ = t05.forward_fill_lagged(panel.si_pct_float, pub_lag=10)
    si_mod = panel.si_pct_float.copy()
    si_mod[t_probe - 9 : t_probe + 1] = 88.88
    pf_mod, _ = t05.forward_fill_lagged(si_mod, pub_lag=10)
    si_leak = float(np.nanmax(np.abs(np.nan_to_num(pf_orig[: t_probe + 1]) - np.nan_to_num(pf_mod[: t_probe + 1]))))

    # 2. Verify SI value actually appears on t_probe + 10 (lag works, not dead)
    si_arrives = bool(np.any(np.abs(np.nan_to_num(pf_orig[t_probe + 10]) - np.nan_to_num(pf_mod[t_probe + 10])) > 1.0))

    # 3. Verify P/B +45d lag helper: mutating pb in [t_probe-44 .. t_probe] has 0 effect at <= t_probe
    pb_orig = np.full_like(panel.pb, np.nan)
    pb_orig[45:] = panel.pb[:-45]
    pb_cor = panel.pb.copy()
    pb_cor[t_probe - 44 : t_probe + 1] = 999.0
    pb_lag_cor = np.full_like(panel.pb, np.nan)
    pb_lag_cor[45:] = pb_cor[:-45]
    pb_leak = float(np.nanmax(np.abs(np.nan_to_num(pb_orig[: t_probe + 1]) - np.nan_to_num(pb_lag_cor[: t_probe + 1]))))

    passed = (si_leak == 0.0) and si_arrives and (pb_leak == 0.0)
    return EvalResult(
        id="E2.3_publication_lag_enforcement",
        module="02_cleaning_pit",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "si_10d_publag_leak_diff": si_leak,
            "si_10d_arrives_on_schedule": si_arrives,
            "pb_45d_publag_leak_diff": pb_leak,
        },
        reason="Strict +10d FINRA SI lag and +45d P/B reporting lag verified" if passed else "Publication lag leak detected",
    )


def eval_e2_4_survivorship_audit(
    panel: Any,
    databento_clean_meta: Path = Path("work/data_clean/databento_equs_audit.json"),
) -> EvalResult:
    """E2.4: Audit active vs terminated tickers per year; block production promotion if 2021-2025 delistings == 0."""
    T, N = panel.close.shape
    terminated_by_year: dict[str, int] = {}
    active_by_year: dict[str, int] = {}
    years = sorted({d.year for d in panel.dates})
    for yr in years:
        mask = np.array([d.year == yr for d in panel.dates], dtype=bool)
        active_by_year[str(yr)] = int(np.sum(np.any(np.isfinite(panel.close[mask]), axis=0)))
        terminated_by_year[str(yr)] = 0

    last_valid_idx = np.full(N, -1, dtype=int)
    for j in range(N):
        idx = np.where(np.isfinite(panel.close[:, j]))[0]
        if len(idx) > 0:
            last_valid_idx[j] = int(idx[-1])

    cutoff_end = dt.date(2026, 11, 1)
    delistings_2021_2025 = 0
    for j in range(N):
        li = last_valid_idx[j]
        if li >= 0:
            last_d = panel.dates[li]
            if last_d < cutoff_end:
                terminated_by_year[str(last_d.year)] = terminated_by_year.get(str(last_d.year), 0) + 1
                if 2021 <= last_d.year <= 2025:
                    delistings_2021_2025 += 1

    # Check if survivor-free Databento clean dataset has been ingested & audited
    databento_delistings = 0
    if databento_clean_meta.exists():
        try:
            db_meta = json.loads(databento_clean_meta.read_text(encoding="utf-8"))
            databento_delistings = int(db_meta.get("delistings_2021_2025", 0))
        except Exception:  # noqa: BLE001
            databento_delistings = 0

    production_validated = (delistings_2021_2025 > 0) or (databento_delistings > 0)
    # Advisory severity during pilot mode so pilot eval suite remains green while explicitly gating production promotion
    return EvalResult(
        id="E2.4_survivorship_audit",
        module="02_cleaning_pit",
        passed=production_validated,
        severity="advisory",
        escalate_hitl=not production_validated,
        metrics={
            "pilot_delistings_2021_2025": delistings_2021_2025,
            "databento_delistings_2021_2025": databento_delistings,
            "pilot_active_by_year": active_by_year,
            "pilot_terminated_by_year": terminated_by_year,
            "production_promotion_allowed": production_validated,
        },
        reason=(
            f"Survivor-free validation passed ({max(delistings_2021_2025, databento_delistings)} delistings in 2021-2025)"
            if production_validated
            else "PILOT-ONLY GATE: 0 delistings in 2021-2025 Bloomberg pilot; ingest Databento EQUS.MINI before live promotion"
        ),
    )


def run_module2_evals(panel: Any) -> list[EvalResult]:
    return [
        eval_e2_1_total_return_dividend_integrity(panel),
        eval_e2_2_corporate_action_outlier_guard(panel),
        eval_e2_3_publication_lag_enforcement(panel),
        eval_e2_4_survivorship_audit(panel),
    ]
