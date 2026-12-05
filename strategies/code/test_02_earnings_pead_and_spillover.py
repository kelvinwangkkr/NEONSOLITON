#!/usr/bin/env python3
"""Step 2 Test 02: Earnings Announcement Return (EAR) PEAD & Subsector Peer Earnings Spillover.

Pre-registered variants (strict BMO/AMC safety: reaction measured across [t-1, t+1],
position entered at t+1 close so return starts t+2!):
  1. pead_ear_20d_ls: Long AR > +1.0sigma, short AR < -1.0sigma, held 20d.
  2. pead_ear_40d_ls: Same EAR PEAD held 40d.
  3. pead_ear_long_breakout: Directional long positive EAR (> +1.0sigma) near 60d high, held 30d.
  4. peer_earn_spillover_10d: Unabridged lead-lag peer spillover when same-comps peer prints |AR| >= 1.5sigma, held 10d.
"""

from __future__ import annotations

import numpy as np
import backtest_lib as bl


def main() -> int:
    panel = bl.load_panel()
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    spx = np.where(np.isfinite(panel.benchmarks["SPXT_Index"]), panel.benchmarks["SPXT_Index"], 0.0)

    # 60d high for breakout filter
    hi60 = np.full((T, N), np.nan)
    for t in range(59, T):
        win = panel.adj_close[t - 59 : t + 1]
        with np.errstate(invalid="ignore"):
            hi60[t] = np.nanmax(win, axis=0)

    # Map each security to its peer set (union across comps groups)
    peers_of: list[set[int]] = [set() for _ in range(N)]
    for members in panel.peer_groups.values():
        for m in members:
            for other in members:
                if other != m:
                    peers_of[m].add(other)

    # Precompute earnings reactions strictly known at close of t_entry = t_ann + 1
    # Reaction = (adj[t+1]/adj[t-1] - 1) - (spx 2d cumulative return), normalized by sqrt(2)*vol20[t-2]
    ear_events: list[tuple[int, int, float, float]] = []  # (entry_idx, j, z_ar, vol_pre)
    for t in range(25, T - 2):
        ann_js = np.where(panel.is_earnings[t])[0]
        if len(ann_js) == 0:
            continue
        t_ent = t + 1
        spx_2d = (1.0 + spx[t]) * (1.0 + spx[t_ent]) - 1.0
        for j in ann_js:
            p_pre = panel.adj_close[t - 1, j]
            p_post = panel.adj_close[t_ent, j]
            v_pre = vol20[t - 2, j]
            if np.isfinite(p_pre) and np.isfinite(p_post) and p_pre > 0 and np.isfinite(v_pre) and v_pre > 0.005:
                ar = (p_post / p_pre - 1.0) - spx_2d
                z_ar = ar / (v_pre * np.sqrt(2.0))
                ear_events.append((t_ent, int(j), float(z_ar), float(v_pre)))

    def build_pead_weights(hold_days: int, z_thresh: float, long_only_breakout: bool = False) -> tuple[np.ndarray, int]:
        W_raw = np.zeros((T, N))
        n_ev = 0
        for t_ent, j, z_ar, v_pre in ear_events:
            if long_only_breakout:
                if z_ar < z_thresh:
                    continue
                if not (np.isfinite(hi60[t_ent, j]) and panel.adj_close[t_ent, j] >= 0.90 * hi60[t_ent, j]):
                    continue
                side = 1.0
            else:
                if abs(z_ar) < z_thresh:
                    continue
                side = 1.0 if z_ar > 0 else -1.0
            n_ev += 1
            # Inverse-vol base size (scaled so ~10 concurrent positions ~ 1.5x gross)
            sz = side * min(0.15, 0.0030 / max(v_pre, 0.01))
            t_end = min(T, t_ent + hold_days)
            W_raw[t_ent:t_end, j] += sz
        # Normalize daily gross gently (preserve 0 gross when no events, cap single name at 20%)
        W = np.clip(W_raw, -0.20, 0.20)
        gross = np.sum(np.abs(W), axis=1)
        over = gross > 1.8
        if np.any(over):
            W[over] *= (1.8 / gross[over])[:, None]
        return W, n_ev

    W20, n20 = build_pead_weights(hold_days=20, z_thresh=1.0, long_only_breakout=False)
    bl.evaluate_and_log(
        panel, "pead_ear_20d_ls", "Earnings_PEAD", "EAR PEAD |AR|>1.0sigma, enter t+1 close, hold 20d L/S",
        W20, n_events_or_days=n20, notes="Strict BMO/AMC-safe t+1 close entry; market-adjusted [t-1,t+1] reaction"
    )

    W40, n40 = build_pead_weights(hold_days=40, z_thresh=1.0, long_only_breakout=False)
    bl.evaluate_and_log(
        panel, "pead_ear_40d_ls", "Earnings_PEAD", "EAR PEAD |AR|>1.0sigma, enter t+1 close, hold 40d L/S",
        W40, n_events_or_days=n40, notes="40-day quarterly drift horizon; BMO/AMC-safe"
    )

    Wbo, nbo = build_pead_weights(hold_days=30, z_thresh=1.0, long_only_breakout=True)
    bl.evaluate_and_log(
        panel, "pead_ear_long_breakout", "Earnings_PEAD", "Directional long EAR>+1.0sigma near 60d high, hold 30d",
        Wbo, n_events_or_days=nbo, notes="Post-earnings breakout drift for directional compounding"
    )

    # 4. Unabridged: Subsector Peer Earnings Lead-Lag Spillover
    W_sp_raw = np.zeros((T, N))
    n_sp = 0
    for t_ent, j, z_ar, _ in ear_events:
        if abs(z_ar) < 1.5:
            continue
        side = 1.0 if z_ar > 0 else -1.0
        for peer in peers_of[j]:
            # Skip peer if peer itself reported within [-2, +2] days
            if np.any(panel.is_earnings[max(0, t_ent - 3) : min(T, t_ent + 2), peer]):
                continue
            v_p = vol20[t_ent - 1, peer]
            if not np.isfinite(v_p) or v_p <= 0.005:
                continue
            n_sp += 1
            sz = side * min(0.10, 0.0020 / max(v_p, 0.01))
            t_end = min(T, t_ent + 10)
            W_sp_raw[t_ent:t_end, peer] += sz
    W_sp = np.clip(W_sp_raw, -0.18, 0.18)
    gross = np.sum(np.abs(W_sp), axis=1)
    over = gross > 1.8
    if np.any(over):
        W_sp[over] *= (1.8 / gross[over])[:, None]
    bl.evaluate_and_log(
        panel, "peer_earn_spillover_10d", "Earnings_Spillover", "Peer earnings lead-lag spillover (|peer AR|>1.5sigma -> trade peers 10d)",
        W_sp, n_events_or_days=n_sp, notes="Unabridged cross-stock info propagation across 68 US peer groups"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
