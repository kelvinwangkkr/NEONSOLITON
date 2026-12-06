#!/usr/bin/env python3
"""Step 2 Test 01: Non-earnings large-move reversal & Close-vs-VWAP microstructure.

Pre-registered variants:
  1. rev_non_earn_5d_ls: 5d cross-sectional reversal excluding [-2,+2]d around earnings (5d overlapping tranches, lag=1d).
  2. rev_shock_2sigma_non_earn: Event fade of |1d ret| >= 2.0*vol20 on non-earnings days, held 5d (lag=1d).
  3. rev_vwap_disloc_3d_ls: Fade end-of-day (close - vwap)/vwap / vol20 on non-earnings days, held 3d (lag=1d).
  4. rev_5d_trend_dip_long: Directional pullback buy (worst 5d non-earnings dip among stocks > 100d MA, held 5d, lag=1d).
"""

from __future__ import annotations

import numpy as np
import backtest_lib as bl


def non_earnings_mask(is_earnings: np.ndarray, pad: int = 2) -> np.ndarray:
    T, N = is_earnings.shape
    near = is_earnings.copy()
    for k in range(1, pad + 1):
        near[k:] |= is_earnings[:-k]
        near[:-k] |= is_earnings[k:]
    return ~near


def overlapping_tranche_weights(daily_entries: np.ndarray, hold_days: int) -> np.ndarray:
    """Average of active tranches entered over the last `hold_days` days."""
    T, N = daily_entries.shape
    W = np.zeros((T, N))
    for k in range(hold_days):
        W[k:] += daily_entries[: T - k] / hold_days
    return W


def main() -> int:
    panel = bl.load_panel()
    T, N = panel.ret.shape
    vol20 = bl.rolling_vol(panel.ret, 20)
    clean_non_earn = non_earnings_mask(panel.is_earnings, pad=2)

    # 5-day cumulative return
    ret5 = np.full((T, N), np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        ret5[5:] = panel.adj_close[5:] / panel.adj_close[:-5] - 1.0

    # 100-day moving average
    ma100 = np.full((T, N), np.nan)
    for t in range(99, T):
        win = panel.adj_close[t - 99 : t + 1]
        ok = np.sum(np.isfinite(win), axis=0) >= 80
        with np.errstate(invalid="ignore"):
            ma100[t] = np.where(ok, np.nanmean(win, axis=0), np.nan)

    # 1. rev_non_earn_5d_ls: daily entry tranche based on lagged -ret5 / vol20
    score_rev5 = np.where(clean_non_earn & np.isfinite(ret5) & np.isfinite(vol20), -ret5 / (vol20 * np.sqrt(5.0)), np.nan)
    raw_daily_w = bl.cs_rank_weights(
        score_rev5, vol20, top_k=10, long_short=True, target_gross=1.6, single_cap=0.16, rebalance_every=1, signal_lag=1
    )
    W_rev5 = overlapping_tranche_weights(raw_daily_w, hold_days=5)
    bl.evaluate_and_log(
        panel, "rev_non_earn_5d_ls", "Reversal", "5d CS non-earnings reversal, 5d overlap, lag=1d",
        W_rev5, notes="Top/bot 10 inv-vol L/S; excludes [-2,+2]d around earnings"
    )

    # 2. rev_shock_2sigma_non_earn: fade |ret_1d| >= 2.0 * vol20 on non-earnings days
    # Signal at t-1 -> enter at close t -> hold 5d
    entries_shock = np.zeros((T, N))
    n_shocks = 0
    for t in range(22, T):
        r_lag = panel.ret[t - 1]
        v_lag = vol20[t - 2]  # vol strictly before the shock day
        ne = clean_non_earn[t - 1]
        ok = ne & np.isfinite(r_lag) & np.isfinite(v_lag) & (v_lag > 0.005)
        z = np.where(ok, r_lag / v_lag, 0.0)
        hits = np.where(ok & (np.abs(z) >= 2.0))[0]
        if len(hits) > 0:
            n_shocks += len(hits)
            # Fade direction: -sign(z), inv-vol sized
            inv_v = 1.0 / np.clip(v_lag[hits], 0.008, 0.12)
            inv_v /= np.sum(inv_v)
            raw = -np.sign(z[hits]) * np.minimum(inv_v * 1.5, 0.25)
            entries_shock[t, hits] = raw
    W_shock = overlapping_tranche_weights(entries_shock, hold_days=5)
    bl.evaluate_and_log(
        panel, "rev_shock_2sigma_non_earn", "Reversal", "Fade >=2sigma 1d non-earnings shock, 5d hold, lag=1d",
        W_shock, n_events_or_days=n_shocks, notes="Event-driven liquidity shock fade; vol strictly t-2"
    )

    # 3. rev_vwap_disloc_3d_ls: fade (close - vwap) / vwap / vol20 on non-earnings days
    with np.errstate(divide="ignore", invalid="ignore"):
        disloc = (panel.close - panel.vwap) / panel.vwap
    score_vwap = np.where(
        clean_non_earn & np.isfinite(disloc) & np.isfinite(vol20) & (np.abs(disloc) < 0.25),
        -disloc / vol20,
        np.nan,
    )
    raw_vwap_w = bl.cs_rank_weights(
        score_vwap, vol20, top_k=10, long_short=True, target_gross=1.6, single_cap=0.16, rebalance_every=1, signal_lag=1
    )
    W_vwap = overlapping_tranche_weights(raw_vwap_w, hold_days=3)
    bl.evaluate_and_log(
        panel, "rev_vwap_disloc_3d_ls", "Microstructure", "Fade (close-vwap)/vwap/vol20 non-earnings, 3d overlap, lag=1d",
        W_vwap, notes="Tests end-of-day auction/flow pressure reversal"
    )

    # 4. rev_5d_trend_dip_long: buy 5d non-earnings dips in stocks above 100d MA
    in_uptrend = np.isfinite(panel.adj_close) & np.isfinite(ma100) & (panel.adj_close > ma100)
    score_dip = np.where(clean_non_earn & in_uptrend & np.isfinite(ret5) & (ret5 < -0.02) & np.isfinite(vol20), -ret5 / (vol20 * np.sqrt(5.0)), np.nan)
    raw_dip = bl.cs_rank_weights(
        score_dip, vol20, top_k=8, long_short=False, target_gross=1.4, single_cap=0.22, rebalance_every=1, signal_lag=1
    )
    W_dip = overlapping_tranche_weights(raw_dip, hold_days=5)
    bl.evaluate_and_log(
        panel, "rev_5d_trend_dip_long", "Reversal", "Directional long 5d non-earnings dip in >100d MA uptrend, 5d hold",
        W_dip, notes="Long-only trend-filtered liquidity provision for $10k compounding"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
