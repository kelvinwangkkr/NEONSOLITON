#!/usr/bin/env python3
"""Databento onboarding & cost-estimation template for SOLITON Step 2/3 expansion.

Safe by design:
  - Reads DATABENTO_API_KEY strictly from the environment (never stores secrets in Git).
  - Defaults to --estimate-only (prints exact dollar cost via metadata.get_cost()
    WITHOUT downloading or spending credits until --download is explicitly passed).
  - Writes downloaded parquet/csv data strictly under gitignored work/databento/.

Usage (after installing databento in a venv under work/.venv):
  $env:DATABENTO_API_KEY = "db-..."
  python strategies/code/databento_pull_plan.py --estimate-only
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path


OUT_DIR = Path("work/databento")

# Recommended phased pulls to bridge from 184-stock pilot -> 2.0+ Sharpe US book
PULL_SPEC = [
    {
        "name": "us_equities_daily_5y",
        "dataset": "EQUS.MINI",
        "schema": "ohlcv-1d",
        "stype_in": "raw_symbol",
        "symbols": "ALL_SYMBOLS",
        "start": "2021-01-01",
        "end": "2026-12-04",
        "purpose": "Full US NMS survivorship-free daily OHLCV (~3,000+ liquid equities incl. delisted)",
    },
    {
        "name": "us_equities_1m_top500_3y",
        "dataset": "EQUS.MINI",
        "schema": "ohlcv-1m",
        "stype_in": "raw_symbol",
        "symbols": ["SPY", "QQQ", "IWM", "IGV", "XLK", "XLI", "XLF", "XLY", "XLC"],
        "start": "2023-12-01",
        "end": "2026-12-04",
        "purpose": "Pilot 1-min intraday bars for overnight-vs-intraday, VWAP dislocation & auction timing (expand symbol list from liquid ADV screen)",
    },
    {
        "name": "opra_options_pilot_1y",
        "dataset": "OPRA.PILLAR",
        "schema": "ohlcv-1d",
        "stype_in": "parent",
        "symbols": ["SPY.OPT", "QQQ.OPT", "IWM.OPT"],
        "start": "2025-12-01",
        "end": "2026-12-04",
        "purpose": "Pilot OPRA options pull for IV skew, earnings implied move, and defined-risk $10k spreads",
    },
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Estimate cost or pull Databento datasets into work/databento/.")
    parser.add_argument("--estimate-only", action="store_true", default=True, help="Only query metadata.get_cost() without downloading.")
    parser.add_argument("--download", action="store_true", help="Actually download datasets to work/databento/ (spends Databento credits).")
    args = parser.parse_args()

    api_key = os.environ.get("DATABENTO_API_KEY", "").strip()
    if not api_key:
        print("DATABENTO_API_KEY is not set in environment. Planned pulls:")
        for spec in PULL_SPEC:
            print(f"  - {spec['name']:26s} | {spec['dataset']:10s} | {spec['schema']:8s} | {spec['start']}..{spec['end']} | {spec['purpose']}")
        print("\nSet $env:DATABENTO_API_KEY and install `databento` in work/.venv to query live cost estimates.")
        return 0

    try:
        import databento as db  # type: ignore[import-not-found]
    except ImportError:
        print("ERROR: `databento` package not installed. Create venv under work/.venv and run `pip install databento`.", file=sys.stderr)
        return 1

    client = db.Historical(key=api_key)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    for spec in PULL_SPEC:
        cost = client.metadata.get_cost(
            dataset=spec["dataset"],
            symbols=spec["symbols"],
            schema=spec["schema"],
            stype_in=spec["stype_in"],
            start=spec["start"],
            end=spec["end"],
        )
        print(f"[COST] {spec['name']:26s} | {spec['dataset']} {spec['schema']} ({spec['start']}..{spec['end']}) -> ${cost:,.2f}")
        if args.download:
            out_path = OUT_DIR / f"{spec['name']}.dbn.zst"
            print(f"       Downloading to {out_path} ...")
            client.timeseries.get_range(
                dataset=spec["dataset"],
                symbols=spec["symbols"],
                schema=spec["schema"],
                stype_in=spec["stype_in"],
                start=spec["start"],
                end=spec["end"],
                path=str(out_path),
            )
            print(f"       Saved {out_path} ({out_path.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
