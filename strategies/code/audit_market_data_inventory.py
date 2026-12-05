#!/usr/bin/env python3
"""Aggregate inventory and schema audit of SOLITON's market-data and series folders
inside _gemini_pack_20261205 (read-only).

Prints ONLY aggregate counts, file-type breakdowns, CSV column schemas,
date-span summaries, and missing-data diagnostics. Prints NO raw vendor rows,
NO per-company prices, and NO consensus/broker figures.
"""

from __future__ import annotations

import argparse
import collections
import csv
import re
import sys
from pathlib import Path


DEFAULT_PACK_ROOT = Path(
    r"c:\Users\kelvi\OneDrive\Desktop\Soliton Hedge Fund\_gemini_pack_20261205"
)

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def classify_filename(name: str) -> str:
    low = name.lower()
    if low.startswith("prices_") or low.endswith("_prices.csv"):
        return "prices_history"
    if low.startswith("comp_prices_"):
        return "comp_prices"
    if low.startswith("comp_history_"):
        return "comp_history"
    if low.startswith("comp_events_"):
        return "comp_events"
    if low.startswith("comps_"):
        return "comps_table"
    if low.startswith("consensus_history_"):
        return "consensus_history"
    if low.startswith("consensus_"):
        return "consensus_snapshot"
    if low.startswith("short_interest_"):
        return "short_interest"
    if low.startswith("holders_"):
        return "holders_13f"
    if low.startswith("implied_move_straddle_"):
        return "implied_move_straddle"
    if low.startswith("implied_move_"):
        return "implied_move"
    if low.startswith("snapshot_"):
        return "daily_snapshot"
    if "ev_to_bf_sales" in low or "forward_mult" in low or "mult" in low:
        return "multiple_history"
    if "earnings" in low or "calendar" in low:
        return "earnings_dates"
    if low.endswith(".json"):
        return "json_record"
    if low.endswith(".xlsx"):
        return "excel_workbook"
    return "other_csv"


def inspect_csv_meta(path: Path) -> tuple[list[str], int, str | None, str | None]:
    """Return (headers, row_count, min_date, max_date) without exposing values."""
    try:
        with path.open("r", encoding="utf-8-sig", errors="ignore", newline="") as fh:
            reader = csv.reader(fh)
            headers = next(reader, [])
            date_idx = None
            for i, h in enumerate(headers):
                hl = h.strip().lower()
                if hl in ("date", "as_of_date", "trade_date", "dt", "period_end", "settlement_date"):
                    date_idx = i
                    break
            rows = 0
            dmin = None
            dmax = None
            for row in reader:
                rows += 1
                if date_idx is not None and date_idx < len(row):
                    v = row[date_idx].strip()[:10]
                    if DATE_RE.match(v):
                        if dmin is None or v < dmin:
                            dmin = v
                        if dmax is None or v > dmax:
                            dmax = v
            return [h.strip() for h in headers], rows, dmin, dmax
    except Exception:
        return [], 0, None, None


def audit_pack(pack_root: Path) -> int:
    md_root = pack_root / "4_market_data"
    su_root = pack_root / "5_series_and_universe"
    if not md_root.exists() or not su_root.exists():
        print("ERROR: expected 4_market_data and 5_series_and_universe under pack root", file=sys.stderr)
        return 1

    region_counts: dict[str, int] = {}
    type_counts: collections.Counter[str] = collections.Counter()
    type_schemas: dict[str, collections.Counter[tuple[str, ...]]] = collections.defaultdict(collections.Counter)
    type_date_min: dict[str, str] = {}
    type_date_max: dict[str, str] = {}
    type_row_sum: collections.Counter[str] = collections.Counter()
    tickers_with_type: dict[str, set[str]] = collections.defaultdict(set)
    conflict_files = 0
    total_files = 0

    for region_dir in sorted(md_root.iterdir()):
        if not region_dir.is_dir():
            continue
        r_files = 0
        for f in region_dir.rglob("*"):
            if not f.is_file():
                continue
            r_files += 1
            total_files += 1
            if "kwworkstation" in f.name.lower() or "conflict" in f.name.lower():
                conflict_files += 1
            kind = classify_filename(f.name)
            type_counts[kind] += 1
            # ticker folder heuristic: parent folder name (unless frozen/inputs)
            rel_parts = f.relative_to(region_dir).parts
            ticker_key = f"{region_dir.name}/{rel_parts[0]}" if rel_parts else region_dir.name
            tickers_with_type[kind].add(ticker_key)
            if f.suffix.lower() == ".csv":
                hdrs, nrows, dmin, dmax = inspect_csv_meta(f)
                if hdrs:
                    type_schemas[kind][tuple(hdrs[:10])] += 1
                type_row_sum[kind] += nrows
                if dmin:
                    if kind not in type_date_min or dmin < type_date_min[kind]:
                        type_date_min[kind] = dmin
                if dmax:
                    if kind not in type_date_max or dmax > type_date_max[kind]:
                        type_date_max[kind] = dmax
        region_counts[region_dir.name] = r_files

    print("=" * 84)
    print("1. 4_market_data/ AGGREGATE INVENTORY (NO RAW VALUES)")
    print("=" * 84)
    print(f"  Total files scanned: {total_files:,} | OneDrive conflict-named files: {conflict_files}")
    print("  Files by top-level directory:")
    for k, v in region_counts.items():
        print(f"    {k:18s}: {v:,}")
    print("\n  Files by inferred data category:")
    print(f"  {'Category':24s} | {'Files':>6s} | {'Tickers':>7s} | {'TotalRows':>10s} | {'DateRange':23s}")
    print("  " + "-" * 80)
    for kind, cnt in type_counts.most_common():
        dr = f"{type_date_min.get(kind, 'n/a')} .. {type_date_max.get(kind, 'n/a')}"
        print(
            f"  {kind:24s} | {cnt:6d} | {len(tickers_with_type[kind]):7d} | "
            f"{type_row_sum[kind]:10,d} | {dr:23s}"
        )
    print("\n  Most common CSV schemas (first 10 columns) per category:")
    for kind, _ in type_counts.most_common():
        if type_schemas[kind]:
            top_schema, scnt = type_schemas[kind].most_common(1)[0]
            print(f"    {kind:24s} ({scnt:4d} files): {list(top_schema)}")

    print("\n" + "=" * 84)
    print("2. 5_series_and_universe/ AGGREGATE INVENTORY")
    print("=" * 84)
    for sub in ("_series", "_universe", "_themes", "_paper_book"):
        p = su_root / sub
        if not p.exists():
            continue
        files = [f for f in p.rglob("*") if f.is_file()]
        ext_cnt = collections.Counter(f.suffix.lower() for f in files)
        subfolders = sorted({f.relative_to(p).parts[0] for f in files if len(f.relative_to(p).parts) > 1})
        print(f"  {sub:14s}: {len(files):4d} files | exts={dict(ext_cnt)} | top_subfolders={subfolders[:12]}")

    # Check universe daily snapshot coverage (bloomberg_daily_* in _series)
    daily_dirs = sorted((su_root / "_series").glob("bloomberg_daily_*"))
    if daily_dirs:
        print(f"\n  Bloomberg daily universe folders in _series/: {[d.name for d in daily_dirs]}")
        for d in daily_dirs:
            csvs = sorted(d.glob("*.csv"))
            dates = []
            row_counts = []
            sample_hdrs: list[str] = []
            for c in csvs:
                m = re.search(r"(\d{4}-\d{2}-\d{2}|\d{8})", c.name)
                if m:
                    dates.append(m.group(1))
                h, nr, _, _ = inspect_csv_meta(c)
                if not sample_hdrs and h:
                    sample_hdrs = h
                row_counts.append(nr)
            if csvs:
                print(
                    f"    {d.name}: {len(csvs)} CSVs | date_span={min(dates) if dates else 'n/a'}..{max(dates) if dates else 'n/a'} "
                    f"| rows_per_file min/max={min(row_counts)}/{max(row_counts)} | cols({len(sample_hdrs)})={sample_hdrs[:12]}"
                )

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit SOLITON market-data inventory (aggregate only).")
    parser.add_argument("--pack-root", type=Path, default=DEFAULT_PACK_ROOT)
    args = parser.parse_args()
    return audit_pack(args.pack_root)


if __name__ == "__main__":
    raise SystemExit(main())
