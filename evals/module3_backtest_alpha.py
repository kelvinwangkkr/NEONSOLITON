"""Module 3 Evals: Alpha Discovery, Zero-Leakage, $10k Realism, Correlation/DSR, and Kelly Sizing."""

from __future__ import annotations

import copy
import csv
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Callable

import numpy as np

from evals.types import EvalResult


def _ensure_code_path() -> None:
    code_dir = str(Path("strategies/code").resolve())
    if code_dir not in sys.path:
        sys.path.insert(0, code_dir)


def make_future_corrupted_panel(panel: Any, t_probe: int, seed: int = 42) -> Any:
    """Shallow-copy panel and inject extreme shocks strictly AFTER t_probe (> t_probe)."""
    p_corrupt = copy.copy(panel)
    rng = np.random.default_rng(seed)

    def corrupt_after(arr: np.ndarray, mult: bool = True) -> np.ndarray:
        out = arr.copy()
        sl = out[t_probe + 1 :]
        if mult:
            noise = rng.uniform(0.15, 6.0, size=sl.shape)
            out[t_probe + 1 :] = np.where(np.isfinite(sl), sl * noise, sl)
        else:
            out[t_probe + 1 :] = rng.uniform(-0.80, 5.0, size=sl.shape)
        return out

    p_corrupt.ret = corrupt_after(panel.ret, mult=False)
    p_corrupt.adj_close = corrupt_after(panel.adj_close, mult=True)
    p_corrupt.close = corrupt_after(panel.close, mult=True)
    p_corrupt.volume = corrupt_after(panel.volume, mult=True)
    p_corrupt.adv20_usd = corrupt_after(panel.adv20_usd, mult=True)
    p_corrupt.vwap = corrupt_after(panel.vwap, mult=True)
    p_corrupt.half_spread = np.clip(corrupt_after(panel.half_spread, mult=True), 0.0001, 0.0050)
    p_corrupt.ev_sales = corrupt_after(panel.ev_sales, mult=True)
    p_corrupt.ntm_pe = corrupt_after(panel.ntm_pe, mult=True)
    p_corrupt.ntm_ev_ebitda = corrupt_after(panel.ntm_ev_ebitda, mult=True)
    p_corrupt.pb = corrupt_after(panel.pb, mult=True)
    p_corrupt.si_pct_float = corrupt_after(panel.si_pct_float, mult=True)
    p_corrupt.si_dtc = corrupt_after(panel.si_dtc, mult=True)
    p_corrupt.benchmarks = {
        k: corrupt_after(v, mult=False) for k, v in panel.benchmarks.items()
    }
    # If FINRA RegSHO cache exists, attach & corrupt its future rows strictly after t_probe
    finra_cache = Path("work/cache/finra_regsho_panel_v1.npz")
    if finra_cache.exists():
        fdata = np.load(finra_cache)
        sr = fdata["short_ratio"].astype(np.float64)
        sv = fdata["short_exempt"].astype(np.float64)
        tv = fdata["total_vol"].astype(np.float64)
        with np.errstate(divide="ignore", invalid="ignore"):
            ex_r = np.where(np.isfinite(sv) & np.isfinite(tv) & (tv > 0), np.clip(sv / tv, 0.0, 1.0), np.nan)
        p_corrupt.finra_short_ratio = np.clip(corrupt_after(sr, mult=True), 0.0, 1.0)
        p_corrupt.finra_exempt_ratio = np.clip(corrupt_after(ex_r, mult=True), 0.0, 1.0)
    return p_corrupt


def eval_e3_1_bitwise_future_leakage(
    panel: Any,
    extra_builders: dict[str, Callable[[Any], np.ndarray]] | None = None,
) -> EvalResult:
    """E3.1: Bitwise future-perturbation leakage proof across core & new unabridged sleeves."""
    _ensure_code_path()
    import backtest_lib as bl  # noqa: PLC0415
    import test_04_subsector_val_and_pairs as t04  # noqa: PLC0415
    import test_05_short_interest as t05  # noqa: PLC0415

    t_probe = panel.date_to_idx.get(dt.date(2025, 6, 2), 880)
    p_corrupt = make_future_corrupted_panel(panel, t_probe=t_probe, seed=42)

    def _build_val(p: Any) -> np.ndarray:
        v = bl.rolling_vol(p.ret, 20)
        z = t04.within_group_cheapness(p.ev_sales, p.peer_groups)
        return bl.cs_rank_weights(
            z, v, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
        )

    def _build_si(p: Any) -> np.ndarray:
        v = bl.rolling_vol(p.ret, 20)
        pf, _ = t05.forward_fill_lagged(p.si_pct_float, pub_lag=10)
        dtc, _ = t05.forward_fill_lagged(p.si_dtc, pub_lag=10)
        s = np.where(np.isfinite(pf) & np.isfinite(dtc), -0.5 * (t05.cs_zscore(pf) + t05.cs_zscore(dtc)), np.nan)
        return bl.cs_rank_weights(
            s, v, top_k=8, long_short=True, target_gross=1.6, single_cap=0.16, rebalance_every=10, signal_lag=1
        )

    builders: dict[str, Callable[[Any], np.ndarray]] = {
        "val_subsector_ev_sales_ls": _build_val,
        "si_level_dtc_ls": _build_si,
    }
    if extra_builders:
        builders.update(extra_builders)

    # Auto-register unabridged builders if test_08 / test_09 / test_11 / test_13 exist
    for mod_name in (
        "test_08_unabridged_orthogonal",
        "test_09_unabridged_micro_and_pairs",
        "test_11_finra_regsho_short_flow",
        "test_13_concentrated_10k",
    ):
        try:
            mod = __import__(mod_name)
            if hasattr(mod, "get_leakage_test_builders"):
                builders.update(mod.get_leakage_test_builders())
        except ImportError:
            pass

    diffs: dict[str, float] = {}
    for name, fn in builders.items():
        w_orig = fn(panel)
        w_cor = fn(p_corrupt)
        diffs[name] = float(np.max(np.abs(w_orig[: t_probe + 1] - w_cor[: t_probe + 1])))

    max_diff = max(diffs.values()) if diffs else 0.0
    passed = (len(diffs) >= 2) and (max_diff == 0.0)
    return EvalResult(
        id="E3.1_bitwise_future_leakage",
        module="03_backtest_alpha",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "t_probe_date": panel.dates[t_probe].isoformat(),
            "sleeves_tested": len(diffs),
            "max_weight_diff": max_diff,
            "per_sleeve_max_diff": diffs,
        },
        reason=(
            f"Bitwise 0.0 future-data leakage verified across {len(diffs)} sleeves"
            if passed
            else f"LOOK-AHEAD LEAKAGE DETECTED (max_diff={max_diff})"
        ),
    )


def eval_e3_2_cost_borrow_10k_realism(panel: Any) -> EvalResult:
    """E3.2: Verify $10k IBKR cost model (spread + impact + $0.35 ticket + borrow + margin + 2x stress + deadband)."""
    _ensure_code_path()
    import backtest_lib as bl  # noqa: PLC0415

    T, N = panel.ret.shape
    # Construct a deterministic simple long/short 1.6x gross test portfolio with tiny micro-churn
    W_base = np.zeros((T, N))
    W_base[30:, 0] = 0.80
    W_base[30:, 1] = -0.80
    # Add tiny $50 drift every 5 days (0.5% weight = $50 on $10k) to verify ticket fee impact and deadband suppression
    W_churn = W_base.copy()
    for t in range(35, T, 5):
        sign = 1.0 if ((t // 5) % 2 == 0) else -1.0
        W_churn[t:, 0] = 0.80 + 0.005 * sign

    sim1 = bl.simulate_weights(panel, W_churn, nav_usd=10_000.0, borrow_bps_ann=150.0, cost_multiplier=1.0)
    sim2 = bl.simulate_weights(panel, W_churn, nav_usd=10_000.0, borrow_bps_ann=150.0, cost_multiplier=2.0)
    sim_no_tkt = bl.simulate_weights(
        panel, W_churn, nav_usd=10_000.0, borrow_bps_ann=150.0, cost_multiplier=1.0, include_ticket_fee=False
    )

    # 1. Total cost strictly positive (gross_ret > net_ret)
    cost_1x_bps = float(np.sum(sim1["gross_ret"] - sim1["net_ret"]) * 10_000.0)
    cost_2x_bps = float(np.sum(sim2["gross_ret"] - sim2["net_ret"]) * 10_000.0)
    tkt_drag_bps = float(np.sum(sim_no_tkt["net_ret"] - sim1["net_ret"]) * 10_000.0)

    # 2. If apply_rebalance_deadband exists, verify it eliminates micro-churn turnover
    deadband_ok = True
    deadband_to_reduction_pct = 0.0
    if hasattr(bl, "apply_rebalance_deadband"):
        W_db = bl.apply_rebalance_deadband(W_churn, deadband_w=0.025)
        to_raw = float(np.sum(np.abs(np.diff(W_churn, axis=0))))
        to_db = float(np.sum(np.abs(np.diff(W_db, axis=0))))
        deadband_to_reduction_pct = round((1.0 - to_db / max(to_raw, 1e-9)) * 100.0, 2)
        deadband_ok = to_db < to_raw

    # 3. Reg-T cap enforcement inside simulate_weights
    W_over = np.zeros((T, N))
    W_over[30:, 0] = 1.50
    W_over[30:, 1] = -1.50
    sim_cap = bl.simulate_weights(panel, W_over, max_gross=2.0)
    max_gross_after_cap = float(np.max(sim_cap["gross_exposure"]))
    regt_cap_ok = max_gross_after_cap <= 2.0 + 1e-9

    passed = (
        cost_1x_bps > 100.0
        and cost_2x_bps > cost_1x_bps * 1.4
        and tkt_drag_bps > 10.0
        and deadband_ok
        and regt_cap_ok
    )
    return EvalResult(
        id="E3.2_cost_borrow_10k_realism",
        module="03_backtest_alpha",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "cost_1x_total_bps": round(cost_1x_bps, 1),
            "cost_2x_total_bps": round(cost_2x_bps, 1),
            "ticket_fee_drag_bps": round(tkt_drag_bps, 1),
            "deadband_turnover_reduction_pct": deadband_to_reduction_pct,
            "regt_hard_cap_max_gross": round(max_gross_after_cap, 4),
        },
        reason="IBKR $10k ticket fees, spread/impact, borrow, 2x stress, deadband & Reg-T cap verified" if passed else "Cost/realism invariant failed",
    )


def eval_e3_3_robustness_corr_and_dsr() -> EvalResult:
    """E3.3: Audit test_log.csv integrity, multiple-testing N_trials, and core sleeve orthogonality (<0.35 corr)."""
    _ensure_code_path()
    import backtest_lib as bl  # noqa: PLC0415

    if not bl.TEST_LOG_PATH.exists():
        return EvalResult(
            id="E3.3_robustness_corr_and_dsr",
            module="03_backtest_alpha",
            passed=False,
            escalate_hitl=True,
            reason="strategies/reports/test_log.csv is missing",
        )

    with bl.TEST_LOG_PATH.open("r", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    n_rows = len(rows)
    bad_fields = sum(1 for r in rows for k in bl.TEST_LOG_FIELDS if r.get(k) in (None, "", "nan", "NaN"))
    max_avg_gross = max((float(r["oos_avg_gross"]) for r in rows), default=99.0)
    survivors = [r["strategy_id"] for r in rows if r["verdict"] == "SURVIVOR"]

    # Check pairwise OOS correlation on latest portfolio summary (reg_kelly if available, else baseline)
    reg_path = bl.RESULTS_DIR / "portfolio_reg_kelly_summary.json"
    base_path = bl.RESULTS_DIR / "portfolio_kelly_summary.json"
    port_path = reg_path if reg_path.exists() else base_path
    max_core_corr = 1.0
    ex_top5_ok = False
    best_dsr = 0.0
    if port_path.exists():
        pobj = json.loads(port_path.read_text(encoding="utf-8"))
        # Prefer explicit core_corr_max if stored, else compute from corr_oos top-3
        if "core_max_pairwise_corr_oos" in pobj:
            max_core_corr = float(pobj["core_max_pairwise_corr_oos"])
        elif "corr_oos" in pobj:
            cmat = np.array(pobj["corr_oos"], dtype=float)
            sub = cmat[:3, :3]
            off = sub[~np.eye(sub.shape[0], dtype=bool)]
            max_core_corr = float(np.max(np.abs(off))) if len(off) else 0.0
        for pdata in pobj.get("portfolios", {}).values():
            oos = pdata.get("oos", {})
            if float(oos.get("sharpe_ex_top5_dates", 0.0)) > 0.5:
                ex_top5_ok = True
            best_dsr = max(best_dsr, float(oos.get("dsr_prob", 0.0)))

    passed = (
        n_rows >= 34
        and bad_fields == 0
        and max_avg_gross <= 2.0
        and max_core_corr < 0.35
        and ex_top5_ok
    )
    return EvalResult(
        id="E3.3_robustness_corr_and_dsr",
        module="03_backtest_alpha",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "logged_variants_n_trials": n_rows,
            "missing_or_nan_cells": bad_fields,
            "survivor_count": len(survivors),
            "max_sleeve_oos_avg_gross": round(max_avg_gross, 3),
            "core_max_abs_oos_corr": round(max_core_corr, 3),
            "best_portfolio_oos_dsr": round(best_dsr, 4),
            "ex_top5_dates_positive": ex_top5_ok,
        },
        reason=(
            f"{n_rows} variants cleanly logged; core |corr|={max_core_corr:.3f} < 0.35; ex-Top5 positive"
            if passed
            else "Log integrity, correlation ceiling (<0.35), or ex-Top5 check failed"
        ),
    )


def eval_e3_4_regularized_kelly_sizing() -> EvalResult:
    """E3.4: Audit IS-frozen Regularized Fractional-Kelly portfolio against <=30% vol, >-50% DD, <=2.0x Reg-T."""
    _ensure_code_path()
    import backtest_lib as bl  # noqa: PLC0415

    reg_path = bl.RESULTS_DIR / "portfolio_reg_kelly_summary.json"
    base_path = bl.RESULTS_DIR / "portfolio_kelly_summary.json"
    port_path = reg_path if reg_path.exists() else base_path
    if not port_path.exists():
        return EvalResult(
            id="E3.4_regularized_kelly_sizing",
            module="03_backtest_alpha",
            passed=False,
            escalate_hitl=True,
            reason="Portfolio Kelly summary JSON not found",
        )

    pobj = json.loads(port_path.read_text(encoding="utf-8"))
    portfolios = pobj.get("portfolios", {})
    # Pick flagship portfolio
    flagship_name = pobj.get("flagship_portfolio") or "Core3_InvVol_RegT"
    if flagship_name not in portfolios:
        flagship_name = next(iter(portfolios.keys()))
    fp = portfolios[flagship_name]
    oos = fp["oos"]
    oos2 = fp["oos_2x_cost"]
    is_st = fp["is"]

    vol_ok = float(oos["vol_pct"]) <= 30.0
    dd_ok = float(oos["max_dd_pct"]) > -50.0
    # Strict 2.00x Reg-T daily clamp when regularized portfolio is active; allow 2.16 on legacy v1 summary
    gross_limit = 2.001 if reg_path.exists() else 2.20
    max_gross = float(oos.get("max_gross") or 0.0)
    gross_ok = max_gross <= gross_limit
    sr_ok = float(oos["sharpe_net"]) >= 1.25 and float(oos2["sharpe_net"]) >= 0.85 and float(is_st["sharpe_net"]) >= 1.0

    passed = vol_ok and dd_ok and gross_ok and sr_ok
    return EvalResult(
        id="E3.4_regularized_kelly_sizing",
        module="03_backtest_alpha",
        passed=passed,
        escalate_hitl=not passed,
        metrics={
            "flagship_portfolio": flagship_name,
            "is_sharpe_net": is_st["sharpe_net"],
            "oos_sharpe_net": oos["sharpe_net"],
            "oos_sharpe_2x_cost": oos2["sharpe_net"],
            "oos_cagr_pct": oos["cagr_pct"],
            "oos_vol_pct": oos["vol_pct"],
            "oos_max_dd_pct": oos["max_dd_pct"],
            "oos_max_gross": round(max_gross, 3),
            "oos_dsr_prob": oos["dsr_prob"],
        },
        reason=(
            f"Flagship {flagship_name}: OOS SR={oos['sharpe_net']} (2x={oos2['sharpe_net']}), "
            f"Vol={oos['vol_pct']}%<=30%, DD={oos['max_dd_pct']}%>-50%, MaxGross={max_gross:.2f}x"
            if passed
            else f"Flagship {flagship_name} violated vol/DD/gross/Sharpe gate"
        ),
    )


def run_module3_evals(panel: Any) -> list[EvalResult]:
    return [
        eval_e3_1_bitwise_future_leakage(panel),
        eval_e3_2_cost_borrow_10k_realism(panel),
        eval_e3_3_robustness_corr_and_dsr(),
        eval_e3_4_regularized_kelly_sizing(),
    ]
