# SOLITON Autonomous Swarm Strategy Wiki (Living Institutional Memory)

Every autonomous research agent reads this wiki **before** proposing a new strategy, and writes back **every verified survivor AND every failure lesson** after backtesting or live/paper trading. This prevents repeating dead hypotheses and compounds institutional edge over time.

---

## 1. Active Verified Alpha Families (Passed `E3.1–E3.4` on 5-Year Panel)

| Family | Flagship ID | Venue | Mechanism (Who Is Forced / Slow?) | Empirical Edge (`IS -> OOS`) | Known Failure Modes |
|---|---|---|---|---|---|
| **FINRA Peer-Relative Short Flow** | `regsho_subsector_rel_short_ls` | IBKR / Kalshi Perps | Demeaning 20d daily FINRA short-volume ratio inside peer groups strips ETF/MM sector bias and isolates informed single-stock shorting. | IS `+1.01` -> OOS **`+1.68`** (`2x +1.28`, `β -0.05`, `|corr| ≤ 0.07` vs Core-3). | Sudden short-covering squeezes; needs live SLB `≤500 bps` filter or Kalshi Perps for HTB names. |
| **Peer-Relative Multiple Value** | `val_subsector_ev_sales_ls` | IBKR | Within-peer cheapness on `EV/BF-Sales` captures relative multiple mean reversion without sector/market beta. | IS `+0.81` -> OOS **`+0.83`** (`2x +0.62`, `β +0.01`, DD `-9.2%`). | Prolonged hyper-growth multiple bubbles (2020–21) or secular value traps inside dying subsectors. |
| **Regime Quality-Trend** | `quality_trend_regime_long` | IBKR | 52w-high proximity + low IVOL + implied NTM EPS revision, throttled to `0.30x` when lagged `SPXT < 100d MA`. | IS `+0.64` -> OOS **`+0.82`** (`2x +0.71`, `β +0.81`). | Repeated `100d MA` whipsaws; violent low-quality bear-market junk rallies. |
| **Semi-Monthly Short Interest** | `si_level_dtc_ls` | IBKR / Kalshi Perps | Low `% float` + low DTC vs crowded shorts strictly lagged `+10` trading days (FINRA pub delay). | IS `+0.89` -> OOS **`+0.69`** (`2x +0.40` at harsh `300 bps`). | Retail/meme short squeezes (2025 `-7.6%`); hard-to-borrow spikes (`>500 bps`). |
| **Valuation-Anchored Pairs** | `pairs_subsector_val_anchored_wf` | IBKR | Walk-forward cointegrated peer pairs gated by EV/Sales valuation anchor + 5d min hold. | IS `+0.27` -> OOS **`+0.58`** (`β +0.03`, DD `-10.1%`). | Permanent fundamental pair breakups; needs 3,000-stock Databento pool for higher breadth. |

---

## 2. Queued Wiki-Inspired & Multi-Venue Hypotheses (Ready for Databento / Kalshi / Coinbase)

1. **Overnight-vs-Intraday Return Tug-of-War & `15:50` Close-VWAP Reversal** *(Databento `EQUS.MINI` `ohlcv-1m` + IBKR overnight / Kalshi Perps 0%-PDT)*: Lou-Polk-Skouras decomposition — close-to-open vs open-to-close persistence/reversal failed at `t+1` close (`118x` turnover) because alpha decays between `16:00` and `09:35`; requires 1-min bars + Kalshi Perps or overnight auction holds.
2. **Opening-Auction PEAD & Same-Morning Peer Spillover** *(Databento `EQUS.MINI` `ohlcv-1m` + exact BMO/AMC earnings timestamps)*: Enters at `09:35` open after release instead of `t+1` close.
3. **Options IV Skew & Earnings Realized-vs-Implied Move** *(Databento `OPRA.PILLAR` + IBKR/Tradier/tastytrade cash sub-account)*: Xing-Zhang-Zhao 25-delta skew equity selection + systematic defined-risk post/pre-earnings straddles/condors (`ρ ≈ 0` vs equity book).
4. **Kalshi Single-Stock & Index Perps Funding/Basis + 0%-PDT Intraday Mean Reversion** *(Kalshi `/trade-api/v2/margin/` Demo -> Live)*: Harvests funding-rate extremes and intraday liquidity shocks on single-stock perps with **zero FINRA PDT** and **zero HTB locate fees** (maker-first `5 bps` Tier 0).
5. **Coinbase 24/7 Gold (`GOL`) Crisis-Trend + `US5`/`AIP` Low-Fee Macro Overlay** *(Coinbase Derivatives)*: `0%` funding, `5.24%` overnight margin, `\$0.11`/contract on `US5`/`AIP` (`0%` PDT). Passive maker fills during active hours only.
6. **Spot-Anchored Passive Basis Capture on Thin Perp Books** *(Coinbase / Kalshi L2 tick data)*: Post-only maker orders pegged to **live spot mid** (NEVER lagging venue `index_price`), strictly gated by stale-book pause & adverse-selection filters.
7. **Distributional Random Forest (Quantile-Pinball Tuned)** *(Cross-Venue Risk & Sizing Engine)*: Tune leaf-sampling forests via `TimeSeriesSplit` + **5/25/50/75/95% quantile pinball loss** (never MSE) to produce empirical joint scenarios `(rows, samples, targets)` for tail-aware Regularized Fractional Kelly.

---

## 3. Graveyard of Verified Failures (Do NOT Re-Test Without Fixing Root Cause)

- **3-day close-only VWAP reversal (`rev_vwap_disloc_3d_ls`, OOS SR `-4.85`, `118x` TO):** Edge decays overnight before `t+1` close; IBKR `\$0.35` min tickets destroy equity. *Fix:* Intraday `15:50 -> 09:35` bars + Kalshi/overnight hold.
- **Unhedged MAX lottery / BAB / downside-asymmetry L/S on 184-stock tech-heavy universe (`beta -0.37` to `-0.88`):** Structurally short high-beta AI/software winners. *Fix:* Re-test only on 3,000-stock multi-sector survivor-free Databento panel with sector-neutrality.
- **Hard Top-18/Top-24 truncation on `Core4_FINRA` (`test_13_concentrated_10k.py`):** Nearly doubled turnover (`9.38x -> 17.72x` border churn) and doubled DD (`-8.3% -> -18.3%`) vs full netted book with `\$250` deadband (`+2.07` OOS SR).
- **High-turnover intro-tier crypto perp churning (`12.5–17.5 bp/side` on Coinbase `BIP`/`ETP`):** Live desk burned `-2.01%` equity in 1 day in fees. *Fix:* Maker-only, high per-trade edge, or low-fee `US5`/`AIP`/`GOL`.
- **Unregularized IS Kelly (`All5_HalfKelly`, IS `+1.72 ->` OOS `+0.85`) or 7-day trailing PnL weights:** Chases high-beta/short-window noise. *Fix:* Always shrink IS means `≥50%` toward equal-Sharpe prior and covariance `≥25%` toward diagonal.
