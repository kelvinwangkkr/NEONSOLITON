#!/usr/bin/env python3
"""Step 2 Test 04: Subsector Relative Valuation, Own-History Multiple Compression,
GARP-Revision Composite, and Walk-Forward Same-Subsector Statistical Pairs.

Pre-registered variants:
  1. val_subsector_ev_sales_ls: Within-peer-group cheapness on EV/BF Sales, 21d rebal L/S.
  2. val_subsector_multi_ls: Multi-metric peer cheapness (EV/Sales + EV/EBITDA + P/E), 21d rebal L/S.
  3. val_x_mom_subsector_ls: Subsector Value + 6-1m Momentum composite, 21d rebal L/S.
  4. val_x_imp_rev_ls: Unabridged GARP-Revision (peer cheapness + 60d implied NTM EPS rev), 21d rebal L/S.
  5. val_own_history_z_ls: Unabridged Own-252d Valuation Compression (cheap vs own 1yr multiple), 21d rebal L/S.
  6. pairs_subsector_wf: Walk-forward same-subsector statistical pairs (strict trailing 180d selection + 60d z-score).
"""

from __future__ import annotations

import numpy as np
import backtest_lib as bl


def within_group_cheapness(mat: np.ndarray, groups: dict[str, list[int]]) -> np.ndarray:
    """Compute average within-peer-group cheapness z-score: -(log(mult) - grp_median) / grp_std."""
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


def own_history_cheapness(mat: np.ndarray, window: int = 252) -> np.ndarray:
    T, N = mat.shape
    out = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        lmat = np.where(np.isfinite(mat) & (mat > 0.05), np.log(mat), np.nan)
    for t in range(window - 1, T):
        win = lmat[t - window + 1 : t + 1]
        ok = np.sum(np.isfinite(win), axis=0) >= 120
        cur = lmat[t]
        with np.errstate(invalid="ignore"):
            mu = np.nanmean(win, axis=0)
            sd = np.nanstd(win, axis=0, ddof=1)
        valid = ok & np.isfinite(cur) & (sd > 1e-5)
        out[t] = np.where(valid, np.clip(-(cur - mu) / sd, -3.0, 3.0), np.nan)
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

    # 1. Pure peer-relative EV/BF Sales
    z_ev_s = within_group_cheapness(panel.ev_sales, panel.peer_groups)
    W_v1 = bl.cs_rank_weights(
        z_ev_s, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "val_subsector_ev_sales_ls", "Valuation", "Peer-group cheapness on EV/BF Sales, 21d rebal L/S",
        W_v1, notes="151+ US stocks in >=3-name peer groups; pure subsector relative value"
    )

    # 2. Multi-metric peer-relative valuation (EV/Sales + NTM EV/EBITDA + NTM P/E)
    z_ev_eb = within_group_cheapness(panel.ntm_ev_ebitda, panel.peer_groups)
    z_pe = within_group_cheapness(panel.ntm_pe, panel.peer_groups)
    st_v = np.stack([z_ev_s, z_ev_eb, z_pe], axis=0)
    with np.errstate(invalid="ignore"):
        val_multi = np.where(np.sum(np.isfinite(st_v), axis=0) >= 1, np.nanmean(st_v, axis=0), np.nan)
    W_v2 = bl.cs_rank_weights(
        val_multi, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "val_subsector_multi_ls", "Valuation", "Multi-metric peer cheapness (EV/Sales+EV/EBITDA+PE), 21d rebal L/S",
        W_v2, notes="Blends 3 daily NTM multiples within peer groups"
    )

    # 3. Subsector Value x 6-1m Momentum
    mom_6_1 = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        mom_6_1[126:] = panel.adj_close[105:-21] / panel.adj_close[:-126] - 1.0
    z_mom = cs_zscore(mom_6_1)
    val_x_mom = np.where(np.isfinite(val_multi) & np.isfinite(z_mom), 0.5 * cs_zscore(val_multi) + 0.5 * z_mom, np.nan)
    W_v3 = bl.cs_rank_weights(
        val_x_mom, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "val_x_mom_subsector_ls", "Valuation_Composite", "Subsector Value + 6-1m Momentum (50/50 z), 21d rebal L/S",
        W_v3, notes="Value-trap guard via 6-1m trend filter"
    )

    # 4. Unabridged GARP-Revision: Subsector Value + 60d Implied NTM EPS Revision
    with np.errstate(divide="ignore", invalid="ignore"):
        imp_eps = np.where((panel.ntm_pe > 1.0) & (panel.ntm_pe < 500.0), panel.close / panel.ntm_pe, np.nan)
        rev60 = np.full((T, N), np.nan)
        r_tmp = imp_eps[60:] / imp_eps[:-60] - 1.0
        rev60[60:] = np.where(np.isfinite(r_tmp) & (np.abs(r_tmp) < 0.8), r_tmp, np.nan)
    z_rev = cs_zscore(rev60)
    garp = np.where(np.isfinite(val_multi) & np.isfinite(z_rev), 0.5 * cs_zscore(val_multi) + 0.5 * z_rev, np.nan)
    W_v4 = bl.cs_rank_weights(
        garp, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "val_x_imp_rev_ls", "Valuation_Composite", "Peer Value + 60d Implied NTM EPS Revision (50/50 z), 21d rebal L/S",
        W_v4, notes="Unabridged GARP-revision signal on 5yr panel"
    )

    # 5. Unabridged Own-History Multiple Compression (cheap vs stock's own 252d multiple)
    own_s = own_history_cheapness(panel.ev_sales, 252)
    own_eb = own_history_cheapness(panel.ntm_ev_ebitda, 252)
    st_own = np.stack([own_s, own_eb], axis=0)
    with np.errstate(invalid="ignore"):
        own_val = np.where(np.sum(np.isfinite(st_own), axis=0) >= 1, np.nanmean(st_own, axis=0), np.nan)
    W_v5 = bl.cs_rank_weights(
        own_val, vol20, top_k=12, long_short=True, target_gross=1.6, single_cap=0.14, rebalance_every=21, signal_lag=1
    )
    bl.evaluate_and_log(
        panel, "val_own_history_z_ls", "Valuation", "Own-252d multiple compression (EV/Sales+EV/EBITDA), 21d rebal L/S",
        W_v5, notes="Unabridged time-series relative valuation avoiding structural low-multiple traps"
    )

    # 6. Walk-Forward Same-Subsector Statistical Pairs
    # Candidate pairs: unique pairs sharing a peer group
    cand_pairs_set: set[tuple[int, int]] = set()
    for members in panel.peer_groups.values():
        for a_i in range(len(members)):
            for b_i in range(a_i + 1, len(members)):
                cand_pairs_set.add((min(members[a_i], members[b_i]), max(members[a_i], members[b_i])))
    cand_pairs = sorted(cand_pairs_set)
    with np.errstate(divide="ignore", invalid="ignore"):
        log_px = np.where(np.isfinite(panel.adj_close) & (panel.adj_close > 0), np.log(panel.adj_close), np.nan)

    W_pairs = np.zeros((T, N))
    active_pairs: list[tuple[int, int, float]] = []  # (i, j, beta_hedge)
    pair_pos: dict[tuple[int, int], tuple[float, int]] = {}  # (i, j) -> (side on spread i - beta*j, days_held)
    n_pair_trades = 0
    for t in range(181, T):
        # Every 63 trading days, re-select top 12 highest-correlation / most-mean-reverting pairs strictly on [t-180, t-1]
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
                if corr < 0.55:
                    continue
                # OLS hedge ratio on log prices
                x = lb[ok] - np.mean(lb[ok])
                y = la[ok] - np.mean(la[ok])
                beta = float(np.dot(x, y) / max(np.dot(x, x), 1e-8))
                if not (0.4 <= beta <= 2.2):
                    continue
                sp = la[ok] - beta * lb[ok]
                # Mean-reversion speed via AR(1) coeff phi on spread
                sp_d = sp - np.mean(sp)
                phi = float(np.dot(sp_d[:-1], sp_d[1:]) / max(np.dot(sp_d[:-1], sp_d[:-1]), 1e-8))
                if phi < 0.96:
                    # Prefer high correlation and faster mean reversion (lower phi)
                    scored.append((corr - 0.5 * phi, a, b, beta))
            scored.sort(reverse=True)
            active_pairs = [(a, b, beta) for _, a, b, beta in scored[:12]]
            # Keep only existing positions still in active_pairs
            act_set = {(a, b) for a, b, _ in active_pairs}
            pair_pos = {k: v for k, v in pair_pos.items() if k in act_set}

        # Signal strictly at t-1 -> hold on day t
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
            cur = pair_pos.get((a, b))
            if cur is not None:
                side, held = cur
                # Exit on convergence or 20d time stop or 4.5sigma blowout stop
                if (side > 0 and z >= -0.4) or (side < 0 and z <= 0.4) or held >= 20 or abs(z) >= 4.5:
                    pair_pos.pop((a, b), None)
                else:
                    pair_pos[(a, b)] = (side, held + 1)
            else:
                if z <= -2.0 and z > -4.0:
                    pair_pos[(a, b)] = (1.0, 1)
                    n_pair_trades += 1
                elif z >= 2.0 and z < 4.0:
                    pair_pos[(a, b)] = (-1.0, 1)
                    n_pair_trades += 1

            if (a, b) in pair_pos:
                side, _ = pair_pos[(a, b)]
                # Equal gross leg budget (~15% per pair -> 7.5% long, 7.5% short)
                w_day[a] += side * 0.12
                w_day[b] -= side * 0.12
        gross = float(np.sum(np.abs(w_day)))
        if gross > 1.8:
            w_day *= 1.8 / gross
        W_pairs[t] = np.clip(w_day, -0.20, 0.20)

    bl.evaluate_and_log(
        panel, "pairs_subsector_wf", "Pairs", "Walk-forward 12 peer pairs (180d select, 60d z=2.0/0.4, 20d stop)",
        W_pairs, n_events_or_days=n_pair_trades, notes="Strict walk-forward pair selection & OLS hedge ratio; lag=1d"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
