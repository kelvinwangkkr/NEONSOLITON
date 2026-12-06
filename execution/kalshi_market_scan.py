#!/usr/bin/env python3
"""Read-only live market liquidity, spread & universe-overlap scanner for Kalshi Perpetual Futures."""

from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "strategies/code"))

import backtest_lib as bl  # noqa: E402


def main() -> int:
    panel = bl.load_panel()
    our_syms = {b.upper() for b in panel.base_tickers}

    req = urllib.request.Request(
        "https://external-api.kalshi.com/trade-api/v2/margin/markets?limit=500",
        headers={"User-Agent": "SOLITON/1.0"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        mkts = json.loads(resp.read().decode("utf-8"))["markets"]

    by_ac: dict[str, int] = {}
    rows = []
    for m in mkts:
        ac = str(m.get("asset_class") or "Unknown")
        by_ac[ac] = by_ac.get(ac, 0) + 1
        tk = str(m.get("ticker") or "").upper()
        base = tk[2:-4] if tk.startswith("KX") and tk.endswith("PERP") else tk
        vol = float(m.get("volume_24h_notional_value_dollars") or 0.0)
        oi = float(m.get("open_interest_notional_value_dollars") or 0.0)
        bid = float(m.get("bid") or 0.0)
        ask = float(m.get("ask") or 0.0)
        sp_bps = ((ask - bid) / (0.5 * (ask + bid)) * 10_000.0) if (bid > 0 and ask > bid and ask < 1e9) else -1.0
        rows.append(
            {
                "ticker": tk,
                "base": base,
                "asset_class": ac,
                "vol_24h_usd": vol,
                "oi_usd": oi,
                "spread_bps": sp_bps,
                "leverage": m.get("leverage_estimate"),
                "min_qty": m.get("minimum_quantity"),
                "contract_size": m.get("contract_size"),
                "in_panel": base in our_syms,
            }
        )

    rows.sort(key=lambda x: x["vol_24h_usd"], reverse=True)
    print(f"Total Live Kalshi Production Perps: {len(rows)} | By Asset Class: {by_ac}")
    print(f"Overlap with our 184-stock panel: {sum(1 for r in rows if r['in_panel'])} equities")

    print("\nTOP 12 ALL KALSHI PERPS BY 24H NOTIONAL VOLUME:")
    for r in rows[:12]:
        sp_s = f"{r['spread_bps']:6.1f}bp" if r["spread_bps"] >= 0 else "  no_ask"
        print(
            f"  {r['ticker']:16s} ({r['asset_class']:8s}) | 24hVol=${r['vol_24h_usd']:12,.0f} | "
            f"OI=${r['oi_usd']:11,.0f} | lev={str(r['leverage']):6s} | minQ={r['min_qty']} | sz={r['contract_size']} | spread={sp_s}"
        )

    eq_rows = [r for r in rows if r["asset_class"] == "Equities"]
    print("\nTOP 10 SINGLE-STOCK EQUITIES BY 24H NOTIONAL VOLUME:")
    for r in eq_rows[:10]:
        sp_s = f"{r['spread_bps']:6.1f}bp" if r["spread_bps"] >= 0 else "  no_ask"
        tag = "*PANEL*" if r["in_panel"] else "       "
        print(
            f"  {r['ticker']:16s} {tag} | 24hVol=${r['vol_24h_usd']:12,.0f} | "
            f"OI=${r['oi_usd']:11,.0f} | lev={str(r['leverage']):6s} | minQ={r['min_qty']} | sz={r['contract_size']} | spread={sp_s}"
        )

    out_path = ROOT / "work/results/kalshi_perps_live_scan.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"asset_classes": by_ac, "markets": rows}, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
