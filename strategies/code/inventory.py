#!/usr/bin/env python3
"""Data inventory and strategy-testability audit for SOLITON market data.

Strictly reads ONLY the four data locations permitted by PROMPT_STRATEGIES.md:
  1. 4_market_data/
  2. 5_series_and_universe/_series/
  3. 5_series_and_universe/_universe/
  4. 3_names/<TICKER>/events/

Never opens 1_context/, 2_courses/, 6_skills_and_method/, or 3_names/*/research|models.
Writes per-file/per-name detail to work/inventory_detail.json (gitignored).
Prints ONLY aggregate counts, field names, date ranges, and summary statistics
safe for inclusion in committed reports.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


DEFAULT_PACK_ROOT = Path(
    r"c:\Users\kelvi\OneDrive\Desktop\Soliton Hedge Fund\_gemini_pack_20261205"
)
DEFAULT_WORK_DIR = Path("work")

DATE_PAT = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DMY_PAT = re.compile(r"^\d{2}/\d{2}/\d{4}$")
FNAME_DATE_PAT = re.compile(r"20\d{2}[-_]?\d{2}[-_]?\d{2}")
REGIONS = {"North America", "Europe", "Asia", "Other"}
NULL_TOKENS = {"", "na", "n/a", "nan", "none", "null", "#n/a", "#n/a n/a", "#n/a field not applicable", "#n/a invalid security", "-"}


def parse_date(s: str | None) -> dt.date | None:
    if not s:
        return None
    s = s.strip().strip('"')
    if len(s) >= 10 and DATE_PAT.match(s[:10]):
        try:
            return dt.date.fromisoformat(s[:10])
        except ValueError:
            return None
    if DMY_PAT.match(s[:10]):
        try:
            d, m, y = s[:10].split("/")
            return dt.date(int(y), int(m), int(d))
        except ValueError:
            return None
    return None


def is_valid_val(s: str | None) -> bool:
    if s is None:
        return False
    t = s.strip().lower()
    if t in NULL_TOKENS or t.startswith("#n/a"):
        return False
    return True


def parse_float(s: str | None) -> float | None:
    if not is_valid_val(s):
        return None
    try:
        return float(s.strip().replace(",", ""))  # type: ignore[union-attr]
    except ValueError:
        return None


def open_csv_skip_comments(path: Path) -> tuple[list[str], list[str], Any]:
    """Return (comment_lines, headers, reader_rows_iterator_as_list_of_lists)."""
    comments: list[str] = []
    with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as fh:
        lines = fh.readlines()
    idx = 0
    while idx < len(lines):
        stripped = lines[idx].strip()
        if stripped == "" or stripped.startswith("#") or stripped.startswith('"# '):
            comments.append(stripped)
            idx += 1
        else:
            break
    if idx >= len(lines):
        return comments, [], []
    reader = csv.reader(lines[idx:])
    headers = next(reader, [])
    rows = list(reader)
    return comments, [h.strip() for h in headers], rows


def classify_market_data_file(name: str) -> str:
    low = name.lower()
    has_date = bool(FNAME_DATE_PAT.search(name))
    rules = [
        ("snapshot_", "snapshot_dated" if has_date else "snapshot_plain"),
        ("prices_", "prices_dated" if has_date else "prices_plain"),
        ("comp_prices_", "comp_prices_plain"),
        ("comps_", "comps_plain"),
        ("comp_events_", "comp_events_plain"),
        ("comp_history_", "comp_history_plain"),
        ("consensus_history_", "consensus_history_dated"),
        ("consensus_", "consensus_dated" if has_date else "consensus_plain"),
        ("short_interest_", "short_interest_plain"),
        ("holders_", "holders_dated"),
        ("positioning_", "positioning_dated"),
        ("implied_move_straddle_", "implied_move_straddle_dated"),
        ("implied_move_", "implied_move_dated"),
        ("index_membership_", "index_membership_dated"),
        ("field_check_", "field_check_dated"),
        ("gaps_", "gaps_plain"),
    ]
    for prefix, label in rules:
        if low.startswith(prefix):
            return label
    if low.startswith("bql_check_"):
        return "bql_check_adhoc"
    return "other"


def infer_frequency(dates: list[dt.date]) -> str:
    if len(dates) <= 1:
        return "snapshot (1 date)"
    sd = sorted(set(dates))
    if len(sd) <= 1:
        return "snapshot (1 date)"
    gaps = [(sd[i] - sd[i - 1]).days for i in range(1, len(sd))]
    med = statistics.median(gaps)
    if med <= 2:
        return "daily (trading days)"
    if med <= 5:
        return "daily/near-daily"
    if med <= 10:
        return "weekly"
    if med <= 20:
        return "biweekly/semi-monthly"
    if med <= 45:
        return "monthly"
    if med <= 110:
        return "quarterly"
    return f"irregular (med {med:.0f}d)"


def extract_ticker_from_rel(rel_parts: tuple[str, ...]) -> tuple[str, str]:
    """Return (region, ticker) from path relative to 4_market_data."""
    if rel_parts[0] in REGIONS:
        if rel_parts[0] == "Asia" and len(rel_parts) >= 4:
            # e.g. Asia/Singapore/SE/snapshot_SE.csv
            return f"Asia/{rel_parts[1]}", rel_parts[2]
        return rel_parts[0], rel_parts[1]
    return "TOP_LEVEL", rel_parts[0]


# ---------------------------------------------------------------------------
# 1. Scan 4_market_data
# ---------------------------------------------------------------------------

def scan_market_data(pack_root: Path) -> dict[str, Any]:
    md_root = pack_root / "4_market_data"
    by_type: dict[str, list[tuple[str, str, Path]]] = defaultdict(list)
    region_tickers: dict[str, set[str]] = defaultdict(set)
    all_tickers: set[str] = set()
    rich_tickers: set[str] = set()

    for f in sorted(md_root.rglob("*")):
        if not f.is_file():
            continue
        rel = f.relative_to(md_root)
        reg, tkr = extract_ticker_from_rel(rel.parts)
        ftype = classify_market_data_file(f.name)
        by_type[ftype].append((reg, tkr, f))
        region_tickers[reg].add(tkr)
        all_tickers.add(tkr)
        if ftype != "snapshot_plain":
            rich_tickers.add(tkr)

    type_summaries: dict[str, Any] = {}
    # Specific containers for downstream strategy & bias analytics
    prices_panel: dict[str, list[tuple[dt.date, float, float | None, float | None]]] = {}
    prices_close_ne_adj_files = 0
    prices_varying_shares_files = 0
    comp_prices_panel: dict[str, dict[dt.date, float]] = defaultdict(dict)
    comp_events_stats: dict[str, Any] = {
        "event_types": Counter(),
        "securities": set(),
        "dates": [],
        "earnings_events": set(),  # (security, date)
        "earnings_by_year": Counter(),
    }
    comp_history_stats: dict[str, Any] = {
        "fields": Counter(),
        "periods": Counter(),
        "securities": set(),
        "dates": [],
        "field_date_ranges": defaultdict(lambda: [None, None, 0, set()]),  # min, max, rows, secs
    }
    consensus_history_stats: dict[str, Any] = {
        "fields": Counter(),
        "periods": Counter(),
        "securities": set(),
        "dates": [],
        "per_sec_dates": defaultdict(set),
    }
    short_interest_stats: dict[str, Any] = {
        "tickers": set(),
        "obs_count": 0,
        "valid_dtc": 0,
        "valid_pct_float": 0,
        "dates": [],
        "per_tkr_counts": [],
        "per_tkr_min": [],
        "per_tkr_max": [],
    }
    holders_stats: dict[str, Any] = {
        "tickers": set(),
        "filing_dates": Counter(),
        "file_dates": Counter(),
        "total_rows": 0,
    }
    implied_move_stats: dict[str, Any] = {
        "tickers": set(),
        "as_of_dates": Counter(),
        "statuses": Counter(),
        "valid_implied_rows": 0,
        "expected_report_dates": [],
    }
    straddle_stats: dict[str, Any] = {
        "tickers": set(),
        "as_of_dates": Counter(),
        "statuses": Counter(),
        "valid_straddle_rows": 0,
    }
    comps_peer_groups: dict[str, set[str]] = defaultdict(set)
    gaps_reasons: Counter[str] = Counter()
    gaps_datasets: Counter[str] = Counter()
    snapshot_fields: Counter[str] = Counter()
    snapshot_asof: Counter[str] = Counter()
    consensus_plain_fields: Counter[str] = Counter()
    consensus_plain_asof: Counter[str] = Counter()
    consensus_dated_revs = {"files": 0, "valid_30d": 0, "valid_90d": 0, "fields": Counter(), "as_of": Counter()}
    positioning_dated_stats = {"files": 0, "sections": Counter(), "fields": Counter(), "as_of": Counter()}
    index_mem_per_name = {"files": 0, "indices": Counter(), "file_dates": Counter()}

    for ftype, items in sorted(by_type.items()):
        headers_counter: Counter[tuple[str, ...]] = Counter()
        total_rows = 0
        non_empty_files = 0
        date_min: dt.date | None = None
        date_max: dt.date | None = None
        per_file_date_counts: list[int] = []
        per_file_starts: list[dt.date] = []
        per_file_ends: list[dt.date] = []
        sample_dates_for_freq: list[dt.date] = []
        tickers_in_type: set[str] = set()
        null_value_rows = 0
        value_rows = 0

        for reg, tkr, path in items:
            tickers_in_type.add(tkr)
            comments, headers, rows = open_csv_skip_comments(path)
            if headers:
                headers_counter[tuple(headers)] += 1
            if rows:
                non_empty_files += 1
            total_rows += len(rows)

            hmap = {h: i for i, h in enumerate(headers)}
            # Identify primary date column
            dcol = None
            for cand in ("date", "settlement_date", "as_of_date", "as_of", "Filing Date", "recorded_at"):
                if cand in hmap:
                    dcol = hmap[cand]
                    break

            file_dates: list[dt.date] = []
            if dcol is not None:
                for r in rows:
                    if dcol < len(r):
                        d = parse_date(r[dcol])
                        if d:
                            file_dates.append(d)
            if file_dates:
                mn, mx = min(file_dates), max(file_dates)
                date_min = mn if date_min is None else min(date_min, mn)
                date_max = mx if date_max is None else max(date_max, mx)
                per_file_starts.append(mn)
                per_file_ends.append(mx)
                per_file_date_counts.append(len(set(file_dates)))
                if len(sample_dates_for_freq) < 2000:
                    sample_dates_for_freq.extend(sorted(set(file_dates))[:200])

            # Type-specific deep inspection
            if ftype == "prices_plain":
                dc = hmap.get("date")
                cc = hmap.get("close")
                ac = hmap.get("adj_close")
                vc = hmap.get("volume")
                mc = hmap.get("market_cap")
                shc = hmap.get("shares_outstanding")
                if dc is not None and cc is not None:
                    series = []
                    sh_set: set[str] = set()
                    file_adj_diff = False
                    for r in rows:
                        if max(dc, cc) < len(r):
                            d = parse_date(r[dc])
                            raw_c = parse_float(r[cc])
                            adj_c = parse_float(r[ac]) if (ac is not None and ac < len(r)) else None
                            if raw_c is not None and adj_c is not None and raw_c > 0 and abs(raw_c - adj_c) / raw_c > 1e-4:
                                file_adj_diff = True
                            if shc is not None and shc < len(r) and is_valid_val(r[shc]):
                                sh_set.add(r[shc].strip())
                            px = adj_c if adj_c is not None else raw_c
                            vol = parse_float(r[vc]) if (vc is not None and vc < len(r)) else None
                            mcap = parse_float(r[mc]) if (mc is not None and mc < len(r)) else None
                            if d and px is not None and px > 0:
                                series.append((d, px, vol, mcap))
                                value_rows += 1
                            else:
                                null_value_rows += 1
                    if file_adj_diff:
                        prices_close_ne_adj_files += 1
                    if len(sh_set) > 1:
                        prices_varying_shares_files += 1
                    series.sort(key=lambda x: x[0])
                    prices_panel[tkr] = series

            elif ftype == "comp_prices_plain":
                sc = hmap.get("security")
                dc = hmap.get("date")
                cc = hmap.get("close")
                if sc is not None and dc is not None and cc is not None:
                    for r in rows:
                        if max(sc, dc, cc) < len(r):
                            sec = r[sc].strip()
                            d = parse_date(r[dc])
                            px = parse_float(r[cc])
                            if sec and d and px is not None and px > 0:
                                comp_prices_panel[sec][d] = px
                                value_rows += 1
                            else:
                                null_value_rows += 1

            elif ftype == "comps_plain":
                sc = hmap.get("security")
                rc = hmap.get("role")
                gc = hmap.get("group")
                if sc is not None:
                    for r in rows:
                        if sc < len(r) and r[sc].strip():
                            grp = r[gc].strip() if (gc is not None and gc < len(r) and r[gc].strip()) else f"peers_of_{tkr}"
                            comps_peer_groups[f"{tkr}::{grp}"].add(r[sc].strip())

            elif ftype == "comp_events_plain":
                sc = hmap.get("security")
                ec = hmap.get("event")
                dc = hmap.get("date")
                if sc is not None and ec is not None and dc is not None:
                    for r in rows:
                        if max(sc, ec, dc) < len(r):
                            ev = r[ec].strip()
                            sec = r[sc].strip()
                            d = parse_date(r[dc])
                            if ev:
                                comp_events_stats["event_types"][ev] += 1
                            if sec:
                                comp_events_stats["securities"].add(sec)
                            if d:
                                comp_events_stats["dates"].append(d)
                                if any(k in ev.lower() for k in ("earn", "release", "announce", "eps", "result")):
                                    comp_events_stats["earnings_events"].add((sec, d))
                                    comp_events_stats["earnings_by_year"][d.year] += 1

            elif ftype == "comp_history_plain":
                sc = hmap.get("security")
                fc = hmap.get("field")
                pc = hmap.get("period")
                dc = hmap.get("date")
                vc = hmap.get("value")
                if fc is not None and dc is not None:
                    for r in rows:
                        if max(fc, dc) < len(r):
                            fld = r[fc].strip()
                            d = parse_date(r[dc])
                            sec = r[sc].strip() if (sc is not None and sc < len(r)) else tkr
                            per = r[pc].strip() if (pc is not None and pc < len(r)) else ""
                            val_ok = vc is not None and vc < len(r) and is_valid_val(r[vc])
                            if val_ok:
                                value_rows += 1
                            else:
                                null_value_rows += 1
                            if fld and d and val_ok:
                                comp_history_stats["fields"][fld] += 1
                                if per:
                                    comp_history_stats["periods"][per] += 1
                                comp_history_stats["securities"].add(sec)
                                rec = comp_history_stats["field_date_ranges"][fld]
                                rec[0] = d if rec[0] is None else min(rec[0], d)
                                rec[1] = d if rec[1] is None else max(rec[1], d)
                                rec[2] += 1
                                rec[3].add(sec)

            elif ftype == "consensus_history_dated":
                sc = hmap.get("security")
                fc = hmap.get("field")
                pc = hmap.get("period")
                dc = hmap.get("date")
                vc = hmap.get("value")
                if fc is not None and dc is not None:
                    for r in rows:
                        if max(fc, dc) < len(r):
                            fld = r[fc].strip()
                            d = parse_date(r[dc])
                            sec = r[sc].strip() if (sc is not None and sc < len(r)) else tkr
                            per = r[pc].strip() if (pc is not None and pc < len(r)) else ""
                            val_ok = vc is not None and vc < len(r) and is_valid_val(r[vc])
                            if val_ok:
                                value_rows += 1
                                consensus_history_stats["fields"][fld] += 1
                                if per:
                                    consensus_history_stats["periods"][per] += 1
                                consensus_history_stats["securities"].add(sec)
                                if d:
                                    consensus_history_stats["dates"].append(d)
                                    consensus_history_stats["per_sec_dates"][sec].add(d)
                            else:
                                null_value_rows += 1

            elif ftype == "short_interest_plain":
                dc = hmap.get("settlement_date")
                sc_i = hmap.get("shares_short")
                dtc_i = hmap.get("days_to_cover")
                pf_i = hmap.get("pct_float")
                tkr_dates = []
                for r in rows:
                    d = parse_date(r[dc]) if (dc is not None and dc < len(r)) else None
                    sh = parse_float(r[sc_i]) if (sc_i is not None and sc_i < len(r)) else None
                    dtc = parse_float(r[dtc_i]) if (dtc_i is not None and dtc_i < len(r)) else None
                    pf = parse_float(r[pf_i]) if (pf_i is not None and pf_i < len(r)) else None
                    if d and (sh is not None or dtc is not None or pf is not None):
                        tkr_dates.append(d)
                        short_interest_stats["obs_count"] += 1
                        if dtc is not None:
                            short_interest_stats["valid_dtc"] += 1
                        if pf is not None:
                            short_interest_stats["valid_pct_float"] += 1
                        value_rows += 1
                    else:
                        null_value_rows += 1
                if tkr_dates:
                    short_interest_stats["tickers"].add(tkr)
                    short_interest_stats["per_tkr_counts"].append(len(set(tkr_dates)))
                    short_interest_stats["per_tkr_min"].append(min(tkr_dates))
                    short_interest_stats["per_tkr_max"].append(max(tkr_dates))
                    short_interest_stats["dates"].extend(tkr_dates)

            elif ftype == "holders_dated":
                holders_stats["tickers"].add(tkr)
                m = FNAME_DATE_PAT.search(path.name)
                if m:
                    holders_stats["file_dates"][m.group(0)] += 1
                fd_i = hmap.get("Filing Date")
                holders_stats["total_rows"] += len(rows)
                if fd_i is not None:
                    for r in rows:
                        if fd_i < len(r) and r[fd_i].strip():
                            holders_stats["filing_dates"][r[fd_i].strip()[:10]] += 1

            elif ftype == "implied_move_dated":
                implied_move_stats["tickers"].add(tkr)
                ao_i = hmap.get("as_of")
                st_i = hmap.get("status")
                erd_i = hmap.get("expected_report_date")
                for r in rows:
                    if ao_i is not None and ao_i < len(r) and r[ao_i].strip():
                        implied_move_stats["as_of_dates"][r[ao_i].strip()[:10]] += 1
                    st = r[st_i].strip() if (st_i is not None and st_i < len(r)) else ""
                    implied_move_stats["statuses"][st] += 1
                    if st.lower() in ("ok", "valid", "built", "computed") or any(
                        "implied" in h.lower() and i < len(r) and parse_float(r[i]) is not None
                        for h, i in hmap.items()
                    ):
                        implied_move_stats["valid_implied_rows"] += 1
                    if erd_i is not None and erd_i < len(r):
                        ed = parse_date(r[erd_i])
                        if ed:
                            implied_move_stats["expected_report_dates"].append(ed)

            elif ftype == "implied_move_straddle_dated":
                straddle_stats["tickers"].add(tkr)
                ao_i = hmap.get("as_of")
                st_i = hmap.get("status")
                for r in rows:
                    if ao_i is not None and ao_i < len(r) and r[ao_i].strip():
                        straddle_stats["as_of_dates"][r[ao_i].strip()[:10]] += 1
                    st = r[st_i].strip() if (st_i is not None and st_i < len(r)) else ""
                    straddle_stats["statuses"][st] += 1
                    if any(
                        ("implied" in h.lower() or "straddle" in h.lower())
                        and i < len(r)
                        and parse_float(r[i]) is not None
                        for h, i in hmap.items()
                    ):
                        straddle_stats["valid_straddle_rows"] += 1

            elif ftype == "snapshot_plain":
                fc = hmap.get("field")
                ao = hmap.get("as_of_date")
                vc = hmap.get("value")
                for r in rows:
                    if fc is not None and fc < len(r):
                        snapshot_fields[r[fc].strip()] += 1
                    if ao is not None and ao < len(r) and r[ao].strip():
                        snapshot_asof[r[ao].strip()[:10]] += 1
                    if vc is not None and vc < len(r):
                        if is_valid_val(r[vc]):
                            value_rows += 1
                        else:
                            null_value_rows += 1

            elif ftype == "consensus_plain":
                mc = hmap.get("metric")
                ao = hmap.get("as_of_date")
                for r in rows:
                    if mc is not None and mc < len(r):
                        consensus_plain_fields[r[mc].strip()] += 1
                    if ao is not None and ao < len(r) and r[ao].strip():
                        consensus_plain_asof[r[ao].strip()[:10]] += 1

            elif ftype == "consensus_dated":
                consensus_dated_revs["files"] += 1
                m = FNAME_DATE_PAT.search(path.name)
                if m:
                    consensus_dated_revs["as_of"][m.group(0)] += 1
                fc = hmap.get("field_mnemonic")
                r30 = hmap.get("revision_30d_pct")
                r90 = hmap.get("revision_90d_pct")
                for r in rows:
                    if fc is not None and fc < len(r):
                        consensus_dated_revs["fields"][r[fc].strip()] += 1
                    if r30 is not None and r30 < len(r) and parse_float(r[r30]) is not None:
                        consensus_dated_revs["valid_30d"] += 1
                    if r90 is not None and r90 < len(r) and parse_float(r[r90]) is not None:
                        consensus_dated_revs["valid_90d"] += 1

            elif ftype == "positioning_dated":
                positioning_dated_stats["files"] += 1
                m = FNAME_DATE_PAT.search(path.name)
                if m:
                    positioning_dated_stats["as_of"][m.group(0)] += 1
                sc_p = hmap.get("section")
                fc_p = hmap.get("field_mnemonic")
                for r in rows:
                    if sc_p is not None and sc_p < len(r):
                        positioning_dated_stats["sections"][r[sc_p].strip()] += 1
                    if fc_p is not None and fc_p < len(r):
                        positioning_dated_stats["fields"][r[fc_p].strip()] += 1

            elif ftype == "index_membership_dated":
                index_mem_per_name["files"] += 1
                m = FNAME_DATE_PAT.search(path.name)
                if m:
                    index_mem_per_name["file_dates"][m.group(0)] += 1
                ic = hmap.get("index")
                for r in rows:
                    if ic is not None and ic < len(r):
                        index_mem_per_name["indices"][r[ic].strip()] += 1

            elif ftype == "gaps_plain":
                dsc = hmap.get("dataset")
                rc = hmap.get("reason")
                for r in rows:
                    if dsc is not None and dsc < len(r):
                        gaps_datasets[r[dsc].strip()] += 1
                    if rc is not None and rc < len(r):
                        gaps_reasons[r[rc].strip()[:80]] += 1

        primary_headers = list(headers_counter.most_common(1)[0][0]) if headers_counter else []
        freq = infer_frequency(sample_dates_for_freq) if per_file_date_counts and max(per_file_date_counts) > 1 else "snapshot (1 date)"
        type_summaries[ftype] = {
            "files": len(items),
            "non_empty_files": non_empty_files,
            "unique_tickers": len(tickers_in_type),
            "total_rows": total_rows,
            "headers": primary_headers,
            "header_variants": len(headers_counter),
            "date_min": date_min.isoformat() if date_min else None,
            "date_max": date_max.isoformat() if date_max else None,
            "median_start": sorted(per_file_starts)[len(per_file_starts) // 2].isoformat() if per_file_starts else None,
            "median_end": sorted(per_file_ends)[len(per_file_ends) // 2].isoformat() if per_file_ends else None,
            "median_unique_dates_per_file": statistics.median(per_file_date_counts) if per_file_date_counts else 0,
            "frequency": freq,
            "valid_value_rows": value_rows,
            "null_value_rows": null_value_rows,
        }

    # Format comp_history field date ranges cleanly
    ch_field_summary = {}
    for fld, (mn, mx, cnt, secs) in sorted(
        comp_history_stats["field_date_ranges"].items(), key=lambda kv: -kv[1][2]
    ):
        ch_field_summary[fld] = {
            "rows": cnt,
            "securities": len(secs),
            "min_date": mn.isoformat() if mn else None,
            "max_date": mx.isoformat() if mx else None,
        }

    return {
        "total_files": sum(len(v) for v in by_type.values()),
        "total_unique_tickers": len(all_tickers),
        "rich_tickers_count": len(rich_tickers),
        "tickers_by_region": {k: len(v) for k, v in sorted(region_tickers.items())},
        "type_summaries": type_summaries,
        "prices_panel": prices_panel,
        "prices_close_ne_adj_files": prices_close_ne_adj_files,
        "prices_varying_shares_files": prices_varying_shares_files,
        "comp_prices_panel": comp_prices_panel,
        "comps_peer_groups": {k: sorted(v) for k, v in comps_peer_groups.items()},
        "comp_events_raw_set": comp_events_stats["earnings_events"],
        "comp_history_raw_secs": comp_history_stats["securities"],
        "consensus_history_raw_secs": consensus_history_stats["securities"],
        "consensus_history_sec_days": sum(len(v) for v in consensus_history_stats["per_sec_dates"].values()),
        "short_interest_change_events": sum(max(c - 1, 0) for c in short_interest_stats["per_tkr_counts"]),
        "comp_events_summary": {
            "unique_securities": len(comp_events_stats["securities"]),
            "event_types_top15": comp_events_stats["event_types"].most_common(15),
            "date_min": min(comp_events_stats["dates"]).isoformat() if comp_events_stats["dates"] else None,
            "date_max": max(comp_events_stats["dates"]).isoformat() if comp_events_stats["dates"] else None,
            "earnings_events_unique_sec_date": len(comp_events_stats["earnings_events"]),
            "earnings_by_year": dict(sorted(comp_events_stats["earnings_by_year"].items())),
        },
        "comp_history_summary": {
            "unique_securities": len(comp_history_stats["securities"]),
            "periods_top15": comp_history_stats["periods"].most_common(15),
            "fields": ch_field_summary,
        },
        "consensus_history_summary": {
            "unique_securities": len(consensus_history_stats["securities"]),
            "fields": dict(consensus_history_stats["fields"].most_common(20)),
            "periods": dict(consensus_history_stats["periods"].most_common(15)),
            "date_min": min(consensus_history_stats["dates"]).isoformat() if consensus_history_stats["dates"] else None,
            "date_max": max(consensus_history_stats["dates"]).isoformat() if consensus_history_stats["dates"] else None,
            "median_dates_per_sec": statistics.median([len(v) for v in consensus_history_stats["per_sec_dates"].values()]) if consensus_history_stats["per_sec_dates"] else 0,
            "min_dates_per_sec": min((len(v) for v in consensus_history_stats["per_sec_dates"].values()), default=0),
            "max_dates_per_sec": max((len(v) for v in consensus_history_stats["per_sec_dates"].values()), default=0),
        },
        "short_interest_summary": {
            "unique_tickers": len(short_interest_stats["tickers"]),
            "total_obs": short_interest_stats["obs_count"],
            "valid_dtc": short_interest_stats["valid_dtc"],
            "valid_pct_float": short_interest_stats["valid_pct_float"],
            "date_min": min(short_interest_stats["dates"]).isoformat() if short_interest_stats["dates"] else None,
            "date_max": max(short_interest_stats["dates"]).isoformat() if short_interest_stats["dates"] else None,
            "median_dates_per_ticker": statistics.median(short_interest_stats["per_tkr_counts"]) if short_interest_stats["per_tkr_counts"] else 0,
            "min_dates_per_ticker": min(short_interest_stats["per_tkr_counts"], default=0),
            "max_dates_per_ticker": max(short_interest_stats["per_tkr_counts"], default=0),
        },
        "holders_summary": {
            "unique_tickers": len(holders_stats["tickers"]),
            "total_rows": holders_stats["total_rows"],
            "file_dates": dict(holders_stats["file_dates"].most_common(10)),
            "top_filing_dates": holders_stats["filing_dates"].most_common(10),
        },
        "implied_move_summary": {
            "unique_tickers": len(implied_move_stats["tickers"]),
            "as_of_dates": dict(implied_move_stats["as_of_dates"].most_common(10)),
            "statuses": dict(implied_move_stats["statuses"].most_common(10)),
            "valid_implied_rows": implied_move_stats["valid_implied_rows"],
            "expected_report_min": min(implied_move_stats["expected_report_dates"]).isoformat() if implied_move_stats["expected_report_dates"] else None,
            "expected_report_max": max(implied_move_stats["expected_report_dates"]).isoformat() if implied_move_stats["expected_report_dates"] else None,
        },
        "straddle_summary": {
            "unique_tickers": len(straddle_stats["tickers"]),
            "as_of_dates": dict(straddle_stats["as_of_dates"].most_common(10)),
            "statuses": dict(straddle_stats["statuses"].most_common(10)),
            "valid_straddle_rows": straddle_stats["valid_straddle_rows"],
        },
        "snapshot_plain_summary": {
            "top_fields": snapshot_fields.most_common(25),
            "top_as_of_dates": snapshot_asof.most_common(10),
        },
        "consensus_plain_summary": {
            "metrics": dict(consensus_plain_fields.most_common(20)),
            "as_of_dates": dict(consensus_plain_asof.most_common(10)),
        },
        "consensus_dated_summary": {
            "files": consensus_dated_revs["files"],
            "valid_30d_rows": consensus_dated_revs["valid_30d"],
            "valid_90d_rows": consensus_dated_revs["valid_90d"],
            "fields": dict(consensus_dated_revs["fields"].most_common(15)),
            "as_of": dict(consensus_dated_revs["as_of"].most_common(10)),
        },
        "positioning_dated_summary": {
            "files": positioning_dated_stats["files"],
            "sections": dict(positioning_dated_stats["sections"].most_common(10)),
            "fields": dict(positioning_dated_stats["fields"].most_common(15)),
            "as_of": dict(positioning_dated_stats["as_of"].most_common(10)),
        },
        "index_mem_per_name_summary": {
            "files": index_mem_per_name["files"],
            "indices": dict(index_mem_per_name["indices"].most_common(15)),
            "file_dates": dict(index_mem_per_name["file_dates"].most_common(10)),
        },
        "gaps_summary": {
            "by_dataset": dict(gaps_datasets.most_common(15)),
            "top_reasons": gaps_reasons.most_common(10),
        },
    }


# ---------------------------------------------------------------------------
# 2. Scan 5_series_and_universe/_series
# ---------------------------------------------------------------------------

def scan_series(pack_root: Path) -> dict[str, Any]:
    sr_root = pack_root / "5_series_and_universe/_series"
    out: dict[str, Any] = {}

    # bloomberg_daily_20261129
    bb_dir = sr_root / "bloomberg_daily_20261129"
    bb_csvs = sorted(bb_dir.glob("*.csv"))
    bb_panel: dict[str, list[tuple[dt.date, float, float | None, float | None, float | None, float | None, float | None]]] = {}
    bb_col_nonnull: Counter[str] = Counter()
    bb_total_rows = 0
    bb_headers: list[str] = []
    bb_starts: list[dt.date] = []
    bb_ends: list[dt.date] = []
    bb_sec_types: Counter[str] = Counter()
    bb_close_ne_adj_files = 0

    for f in bb_csvs:
        _, headers, rows = open_csv_skip_comments(f)
        if not bb_headers and headers:
            bb_headers = headers
        hmap = {h: i for i, h in enumerate(headers)}
        sec_key = f.stem
        # classify equity vs index vs etf crudely by filename suffix
        if "_Index" in sec_key:
            bb_sec_types["Index"] += 1
        elif "_Equity" in sec_key:
            bb_sec_types["Equity_or_ETF"] += 1
        else:
            bb_sec_types["Other"] += 1

        dc = hmap.get("date")
        cc = hmap.get("close")
        ac = hmap.get("adj_close")
        vc = hmap.get("volume")
        bc = hmap.get("close_bid")
        askc = hmap.get("close_ask")
        vwc = hmap.get("vwap")
        pbc = hmap.get("pb")
        series = []
        file_adj_diff = False
        for r in rows:
            bb_total_rows += 1
            for h, idx in hmap.items():
                if idx < len(r) and is_valid_val(r[idx]):
                    bb_col_nonnull[h] += 1
            if dc is not None and cc is not None and max(dc, cc) < len(r):
                d = parse_date(r[dc])
                raw_c = parse_float(r[cc])
                adj_c = parse_float(r[ac]) if (ac is not None and ac < len(r)) else None
                if raw_c is not None and adj_c is not None and raw_c > 0 and abs(raw_c - adj_c) / raw_c > 1e-4:
                    file_adj_diff = True
                px = adj_c if adj_c is not None else raw_c
                if d and px is not None and px > 0:
                    vol = parse_float(r[vc]) if (vc is not None and vc < len(r)) else None
                    bid = parse_float(r[bc]) if (bc is not None and bc < len(r)) else None
                    ask = parse_float(r[askc]) if (askc is not None and askc < len(r)) else None
                    vwap = parse_float(r[vwc]) if (vwc is not None and vwc < len(r)) else None
                    pb = parse_float(r[pbc]) if (pbc is not None and pbc < len(r)) else None
                    series.append((d, px, vol, bid, ask, vwap, pb))
        if file_adj_diff:
            bb_close_ne_adj_files += 1
        if series:
            series.sort(key=lambda x: x[0])
            bb_panel[sec_key] = series
            bb_starts.append(series[0][0])
            bb_ends.append(series[-1][0])

    out["bloomberg_daily_20261129"] = {
        "csv_files": len(bb_csvs),
        "non_empty_series": len(bb_panel),
        "security_types": dict(bb_sec_types),
        "headers": bb_headers,
        "total_rows": bb_total_rows,
        "col_fill_pct": {
            h: round(bb_col_nonnull[h] / bb_total_rows * 100.0, 2) if bb_total_rows else 0.0
            for h in bb_headers
        },
        "date_min": min(bb_starts).isoformat() if bb_starts else None,
        "date_max": max(bb_ends).isoformat() if bb_ends else None,
        "median_start": sorted(bb_starts)[len(bb_starts) // 2].isoformat() if bb_starts else None,
        "median_end": sorted(bb_ends)[len(bb_ends) // 2].isoformat() if bb_ends else None,
        "median_rows_per_file": statistics.median([len(v) for v in bb_panel.values()]) if bb_panel else 0,
        "early_terminators_before_2026_11_01": sum(1 for d in bb_ends if d < dt.date(2026, 11, 1)),
        "late_starters_after_2022_01_01": sum(1 for d in bb_starts if d > dt.date(2022, 1, 1)),
        "late_starters_after_2024_01_01": sum(1 for d in bb_starts if d > dt.date(2024, 1, 1)),
    }

    # bloomberg_ev_to_bf_sales_20261129
    ev_dir = sr_root / "bloomberg_ev_to_bf_sales_20261129"
    ev_csvs = sorted(ev_dir.glob("*.csv"))
    ev_total_rows = 0
    ev_valid_rows = 0
    ev_starts: list[dt.date] = []
    ev_ends: list[dt.date] = []
    ev_valid_counts: list[int] = []
    ev_headers: list[str] = []
    ev_secs_with_data = 0
    ev_valid_secs: set[str] = set()

    for f in ev_csvs:
        _, headers, rows = open_csv_skip_comments(f)
        if not ev_headers and headers:
            ev_headers = headers
        hmap = {h: i for i, h in enumerate(headers)}
        dc = hmap.get("date")
        vc = hmap.get("ev_to_bf_sales")
        dates = []
        for r in rows:
            ev_total_rows += 1
            if dc is not None and vc is not None and max(dc, vc) < len(r):
                d = parse_date(r[dc])
                val = parse_float(r[vc])
                if d and val is not None:
                    dates.append(d)
                    ev_valid_rows += 1
        if dates:
            ev_secs_with_data += 1
            ev_valid_secs.add(f.stem.replace("_", " "))
            ev_starts.append(min(dates))
            ev_ends.append(max(dates))
            ev_valid_counts.append(len(dates))

    out["bloomberg_ev_to_bf_sales_20261129"] = {
        "csv_files": len(ev_csvs),
        "receipt_files": len(list(ev_dir.glob("*.json"))),
        "securities_with_valid_data": ev_secs_with_data,
        "headers": ev_headers,
        "total_rows": ev_total_rows,
        "valid_value_rows": ev_valid_rows,
        "fill_pct": round(ev_valid_rows / ev_total_rows * 100.0, 2) if ev_total_rows else 0.0,
        "date_min": min(ev_starts).isoformat() if ev_starts else None,
        "date_max": max(ev_ends).isoformat() if ev_ends else None,
        "median_start": sorted(ev_starts)[len(ev_starts) // 2].isoformat() if ev_starts else None,
        "median_end": sorted(ev_ends)[len(ev_ends) // 2].isoformat() if ev_ends else None,
        "median_valid_days": statistics.median(ev_valid_counts) if ev_valid_counts else 0,
    }

    # index_membership_20261129
    im_dir = sr_root / "index_membership_20261129"
    im_files = {}
    for f in sorted(im_dir.glob("*.csv")):
        _, headers, rows = open_csv_skip_comments(f)
        im_files[f.name] = {"rows": len(rows), "headers": headers}
    out["index_membership_20261129"] = {
        "csv_files": len(im_files),
        "files": im_files,
        "total_members_rows": sum(v["rows"] for v in im_files.values()),
        "snapshot_date": "2026-11-29 (single one-off pull, no historical adds/deletes)",
    }

    # BCB_SGS
    bcb_dir = sr_root / "BCB_SGS"
    bcb_series = {}
    for f in sorted(bcb_dir.glob("*.csv")):
        _, headers, rows = open_csv_skip_comments(f)
        dates = [parse_date(r[0]) for r in rows if r]
        dates = [d for d in dates if d]
        rcp = f.with_suffix(".csv.receipt.json")
        title = ""
        if rcp.exists():
            title = json.loads(rcp.read_text(encoding="utf-8")).get("title", "")
        bcb_series[f.name] = {
            "title": title,
            "rows": len(rows),
            "min_date": min(dates).isoformat() if dates else None,
            "max_date": max(dates).isoformat() if dates else None,
        }
    out["BCB_SGS"] = {"csv_files": len(bcb_series), "series": bcb_series}

    # DATOS_GOV_CO
    co_dir = sr_root / "DATOS_GOV_CO"
    co_series = {}
    for f in sorted(co_dir.glob("*.csv")):
        _, headers, rows = open_csv_skip_comments(f)
        dates = [parse_date(r[0]) for r in rows if r]
        dates = [d for d in dates if d]
        co_series[f.name] = {
            "headers": headers,
            "rows": len(rows),
            "min_date": min(dates).isoformat() if dates else None,
            "max_date": max(dates).isoformat() if dates else None,
        }
    out["DATOS_GOV_CO"] = {"csv_files": len(co_series), "series": co_series}

    # Receipt-only / manifest-only folders
    finra_manifest = sr_root / "FINRA/regsho_daily_files_20261129.json"
    finra_entries = json.loads(finra_manifest.read_text(encoding="utf-8")) if finra_manifest.exists() else []
    finra_dates = sorted([
        dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        for e in finra_entries
        if (m := re.search(r"(\d{4})(\d{2})(\d{2})", e.get("file", "")))
    ])
    out["FINRA"] = {
        "status": "MANIFEST_ONLY_IN_PACK (no raw CNMSshvol*.txt files present)",
        "manifest_entries": len(finra_entries),
        "manifest_date_min": finra_dates[0].isoformat() if finra_dates else None,
        "manifest_date_max": finra_dates[-1].isoformat() if finra_dates else None,
    }

    etf_rcps = sorted((sr_root / "etf_holdings_20261129").glob("*.json"))
    out["etf_holdings_20261129"] = {
        "status": "RECEIPTS_ONLY_IN_PACK (no .xlsx holdings files present)",
        "receipts": [p.name.split("_")[0] for p in etf_rcps],
    }

    banguat_rcps = sorted((sr_root / "BANGUAT").glob("*.json"))
    out["BANGUAT"] = {
        "status": "RECEIPTS_ONLY_IN_PACK (no .htm data files present)",
        "receipts": [p.name for p in banguat_rcps],
    }

    return {"summary": out, "bb_panel": bb_panel, "bb_close_ne_adj_files": bb_close_ne_adj_files, "ev_valid_secs": ev_valid_secs}


# ---------------------------------------------------------------------------
# 3. Scan 5_series_and_universe/_universe
# ---------------------------------------------------------------------------

def scan_universe(pack_root: Path) -> dict[str, Any]:
    un_root = pack_root / "5_series_and_universe/_universe"
    res: dict[str, Any] = {}

    trm = un_root / "ticker_region_map.csv"
    if trm.exists():
        _, headers, rows = open_csv_skip_comments(trm)
        hmap = {h: i for i, h in enumerate(headers)}
        status_c = Counter(r[hmap["status"]].strip() for r in rows if hmap.get("status", 99) < len(r))
        region_c = Counter(r[hmap["region"]].strip() for r in rows if hmap.get("region", 99) < len(r))
        res["ticker_region_map"] = {
            "rows": len(rows),
            "headers": headers,
            "by_status": dict(status_c),
            "by_region": dict(region_c),
        }

    cs = un_root / "coverage_status_20261201.csv"
    if cs.exists():
        _, headers, rows = open_csv_skip_comments(cs)
        hmap = {h: i for i, h in enumerate(headers)}
        sec_c = Counter(r[hmap["sector"]].strip() for r in rows if hmap.get("sector", 99) < len(r))
        res["coverage_status_20261201"] = {
            "rows": len(rows),
            "headers": headers,
            "by_sector": dict(sec_c),
        }

    gs = un_root / "soliton_coverage_universe_gs261_20261110.csv"
    if gs.exists():
        _, headers, rows = open_csv_skip_comments(gs)
        hmap = {h: i for i, h in enumerate(headers)}
        sec_c = Counter(r[hmap["sector"]].strip() for r in rows if hmap.get("sector", 99) < len(r))
        res["soliton_coverage_universe_gs261"] = {
            "rows": len(rows),
            "headers": headers,
            "by_sector": dict(sec_c),
        }

    ms = un_root / "ms_sector_map/ms_sector_map.csv"
    sector_map: dict[str, str] = {}
    if ms.exists():
        _, headers, rows = open_csv_skip_comments(ms)
        hmap = {h: i for i, h in enumerate(headers)}
        # find ticker & sector/subsector columns
        tcol = next((hmap[c] for c in headers if "ticker" in c.lower()), 0)
        scol = next((hmap[c] for c in headers if "subsector" in c.lower() or "industry" in c.lower() or "sector" in c.lower()), 1)
        sec_counts: Counter[str] = Counter()
        for r in rows:
            if max(tcol, scol) < len(r):
                t = r[tcol].strip().upper()
                s = r[scol].strip()
                if t and s:
                    sector_map[t] = s
                    sec_counts[s] += 1
        res["ms_sector_map"] = {
            "rows": len(rows),
            "headers": headers,
            "unique_groups": len(sec_counts),
            "top_groups": sec_counts.most_common(15),
        }

    res["sector_map"] = sector_map
    return res


# ---------------------------------------------------------------------------
# 4. Scan 3_names/<TICKER>/events/ ONLY
# ---------------------------------------------------------------------------

def scan_events(pack_root: Path) -> dict[str, Any]:
    names_root = pack_root / "3_names"
    files = []
    by_ticker: dict[str, list[str]] = defaultdict(list)
    by_ext: Counter[str] = Counter()
    by_kind: Counter[str] = Counter()
    json_files_info = {}

    for p in sorted(names_root.glob("**/events/*")):
        if not p.is_file():
            continue
        rel = p.relative_to(names_root)
        tkr = rel.parts[0]
        files.append(str(rel))
        by_ticker[tkr].append(p.name)
        by_ext[p.suffix.lower()] += 1
        low = p.name.lower()
        if "calendar" in low:
            by_kind["calendar"] += 1
        elif "watch_list" in low:
            by_kind["watch_list"] += 1
        elif "catalyst" in low:
            by_kind["catalyst_path"] += 1
        elif "estimates_freeze" in low:
            by_kind["estimates_freeze"] += 1
        elif "consensus_freeze" in low:
            by_kind["consensus_freeze"] += 1
        elif "scorecard" in low:
            by_kind["print_scorecard"] += 1
        elif "readme" in low:
            by_kind["readme"] += 1
        else:
            by_kind["other"] += 1

        if p.suffix.lower() == ".json":
            try:
                obj = json.loads(p.read_text(encoding="utf-8"))
                json_files_info[str(rel)] = {
                    "type": type(obj).__name__,
                    "keys_or_len": list(obj.keys())[:15] if isinstance(obj, dict) else len(obj),
                }
            except Exception as exc:
                json_files_info[str(rel)] = {"error": str(exc)}

    return {
        "total_event_files": len(files),
        "tickers_covered": sorted(by_ticker.keys()),
        "tickers_count": len(by_ticker),
        "by_ext": dict(by_ext),
        "by_kind": dict(by_kind),
        "json_files": json_files_info,
    }


# ---------------------------------------------------------------------------
# 5. Quantitative diagnostics: Two Warnings & Candidate Strategy Capacity
# ---------------------------------------------------------------------------

def compute_quant_diagnostics(
    md: dict[str, Any], sr: dict[str, Any], un: dict[str, Any]
) -> dict[str, Any]:
    prices_panel = md["prices_panel"]
    comp_prices_panel = md["comp_prices_panel"]
    bb_panel = sr["bb_panel"]

    # --- Warning 1: Selection / Survivorship Bias diagnostics ---
    def panel_survival_stats(panel: dict[str, list[tuple[Any, ...]]], cutoff_dead: dt.date) -> dict[str, Any]:
        starts = [v[0][0] for v in panel.values() if v]
        ends = [v[-1][0] for v in panel.values() if v]
        lengths = [len(v) for v in panel.values() if v]
        # Aggregate cumulative return & max drawdown across names (no individual names exposed)
        ann_rets = []
        tot_rets = []
        max_dds = []
        for s in panel.values():
            if len(s) >= 20:
                p0 = s[0][1]
                p1 = s[-1][1]
                tot = p1 / p0 - 1.0
                yrs = max((s[-1][0] - s[0][0]).days / 365.25, 0.1)
                cagr = (p1 / p0) ** (1.0 / yrs) - 1.0
                peak = p0
                mdd = 0.0
                for row in s:
                    px = row[1]
                    if px > peak:
                        peak = px
                    dd = px / peak - 1.0
                    if dd < mdd:
                        mdd = dd
                tot_rets.append(tot)
                ann_rets.append(cagr)
                max_dds.append(mdd)
        return {
            "securities": len(panel),
            "total_name_days": sum(lengths),
            "min_start": min(starts).isoformat() if starts else None,
            "median_start": sorted(starts)[len(starts) // 2].isoformat() if starts else None,
            "max_end": max(ends).isoformat() if ends else None,
            "median_end": sorted(ends)[len(ends) // 2].isoformat() if ends else None,
            "median_trading_days": statistics.median(lengths) if lengths else 0,
            "terminated_before_cutoff": sum(1 for d in ends if d < cutoff_dead),
            "started_after_2022": sum(1 for d in starts if d > dt.date(2022, 12, 31)),
            "started_after_2024": sum(1 for d in starts if d > dt.date(2024, 12, 31)),
            "median_cagr_pct": round(statistics.median(ann_rets) * 100.0, 2) if ann_rets else None,
            "mean_cagr_pct": round(statistics.mean(ann_rets) * 100.0, 2) if ann_rets else None,
            "pct_positive_total_return": round(sum(1 for r in tot_rets if r > 0) / len(tot_rets) * 100.0, 1) if tot_rets else None,
            "median_max_drawdown_pct": round(statistics.median(max_dds) * 100.0, 2) if max_dds else None,
        }

    # Build tuple-list version of comp_prices_panel for uniform stats
    comp_panel_tuples = {
        sec: [(d, px) for d, px in sorted(dmap.items())]
        for sec, dmap in comp_prices_panel.items()
        if dmap
    }
    cutoff = dt.date(2026, 11, 1)
    survival = {
        "prices_plain_66": panel_survival_stats(prices_panel, cutoff),
        "comp_prices_unique_secs": panel_survival_stats(comp_panel_tuples, cutoff),
        "bloomberg_daily_213": panel_survival_stats(bb_panel, cutoff),
    }

    # --- Reversal after large moves event counts ---
    def count_large_moves(panel: dict[str, list[tuple[Any, ...]]]) -> dict[str, Any]:
        n_ret_days = 0
        ge_5pct_1d = 0
        ge_10pct_1d = 0
        ge_10pct_5d = 0
        ge_2sigma_1d = 0
        for s in panel.values():
            if len(s) < 30:
                continue
            rets = []
            for i in range(1, len(s)):
                r = s[i][1] / s[i - 1][1] - 1.0
                rets.append(r)
                n_ret_days += 1
                if abs(r) >= 0.05:
                    ge_5pct_1d += 1
                if abs(r) >= 0.10:
                    ge_10pct_1d += 1
                if i >= 5:
                    r5 = s[i][1] / s[i - 5][1] - 1.0
                    if abs(r5) >= 0.10:
                        ge_10pct_5d += 1
            # 20d lagged vol check for >=2.5 sigma
            for i in range(20, len(rets)):
                win = rets[i - 20 : i]
                sd = statistics.stdev(win) if len(win) > 1 else 0.0
                if sd > 0 and abs(rets[i]) >= 2.0 * sd:
                    ge_2sigma_1d += 1
        return {
            "securities": len(panel),
            "return_name_days": n_ret_days,
            "moves_1d_ge_5pct": ge_5pct_1d,
            "moves_1d_ge_10pct": ge_10pct_1d,
            "moves_5d_ge_10pct": ge_10pct_5d,
            "moves_1d_ge_2sigma": ge_2sigma_1d,
        }

    large_moves = {
        "prices_plain_66": count_large_moves(prices_panel),
        "comp_prices_all": count_large_moves(comp_panel_tuples),
        "bloomberg_daily_213": count_large_moves(bb_panel),
    }

    # --- Same-subsector / peer pairs count ---
    # 1) Using comps_<TKR>.csv groups over comp_prices_panel
    seen_pairs: set[tuple[str, str]] = set()
    pairs_250 = 0
    pairs_500 = 0
    for grp, members in md["comps_peer_groups"].items():
        valid = [m for m in members if m in comp_prices_panel and len(comp_prices_panel[m]) >= 250]
        for i in range(len(valid)):
            for j in range(i + 1, len(valid)):
                pair = tuple(sorted((valid[i], valid[j])))
                if pair in seen_pairs:
                    continue
                seen_pairs.add(pair)
                overlap = len(comp_prices_panel[pair[0]].keys() & comp_prices_panel[pair[1]].keys())
                if overlap >= 250:
                    pairs_250 += 1
                if overlap >= 500:
                    pairs_500 += 1

    # 2) Using ms_sector_map over bloomberg_daily_213
    smap = un.get("sector_map", {})
    bb_by_sector: dict[str, list[str]] = defaultdict(list)
    for sec_key in bb_panel:
        # e.g. TTAN_US_Equity -> TTAN
        base = sec_key.split("_")[0].upper()
        if base in smap:
            bb_by_sector[smap[base]].append(sec_key)
    bb_sector_pairs_250 = 0
    bb_sector_pairs_500 = 0
    bb_dates_sets = {k: {row[0] for row in v} for k, v in bb_panel.items()}
    for grp, members in bb_by_sector.items():
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                ov = len(bb_dates_sets[members[i]] & bb_dates_sets[members[j]])
                if ov >= 250:
                    bb_sector_pairs_250 += 1
                if ov >= 500:
                    bb_sector_pairs_500 += 1

    # --- Check overlapping tickers across major panels & extra PIT/strategy counts ---
    bb_base_tickers = {k.split("_")[0].upper() for k in bb_panel}
    p66_tickers = {t.upper() for t in prices_panel}
    ev_dir = sr["summary"]["bloomberg_ev_to_bf_sales_20261129"]

    # Check close vs adj_close dividend adjustment in bloomberg_daily vs prices_plain
    bb_adj_diff_files = 0
    for sec_key, rows in bb_panel.items():
        # rows are (d, px_used, vol, bid, ask, vwap, pb) -> check raw file directly in scan_series
        pass

    # Earnings event overlaps (comp_events vs bloomberg_daily & consensus_history)
    bb_sec_names = {k.replace("_", " ") for k in bb_panel}
    ev_all = md["comp_events_raw_set"]
    ch_secs = md["consensus_history_raw_secs"]
    ev_in_bb = [(s, d) for s, d in ev_all if s in bb_sec_names and dt.date(2021, 11, 30) <= d <= dt.date(2026, 11, 27)]
    ev_in_ch = [(s, d) for s, d in ev_all if s in ch_secs and dt.date(2024, 12, 5) <= d <= dt.date(2026, 11, 20)]

    # Subsector valuation capacity: how many securities in comp_history / ev_to_bf_sales sit in peer groups >= 3
    peer_sec_to_groups: dict[str, set[str]] = defaultdict(set)
    for grp, members in md["comps_peer_groups"].items():
        if len(members) >= 3:
            for m in members:
                peer_sec_to_groups[m].add(grp)
    ev_secs_in_peer_groups = len(sr["ev_valid_secs"] & set(peer_sec_to_groups.keys()))
    ch_secs_in_peer_groups = len(md["comp_history_raw_secs"] & set(peer_sec_to_groups.keys()))

    # Consensus revision name-days (2yr daily panel across 46 names)
    ch_total_sec_days = md["consensus_history_sec_days"]

    # Short interest change events (consecutive settlement dates per ticker)
    si_change_events = md["short_interest_change_events"]

    return {
        "survival": survival,
        "large_moves": large_moves,
        "pairs": {
            "comps_peer_groups_count": len(md["comps_peer_groups"]),
            "unique_comp_pairs_ge_250d": pairs_250,
            "unique_comp_pairs_ge_500d": pairs_500,
            "bb_daily_mapped_sectors": len(bb_by_sector),
            "bb_daily_mapped_tickers": sum(len(v) for v in bb_by_sector.values()),
            "bb_sector_pairs_ge_250d": bb_sector_pairs_250,
            "bb_sector_pairs_ge_500d": bb_sector_pairs_500,
        },
        "earnings_overlaps": {
            "comp_events_in_bb_daily_2021_2026": len(ev_in_bb),
            "comp_events_in_bb_daily_secs": len({s for s, _ in ev_in_bb}),
            "comp_events_in_consensus_hist_2024_2026": len(ev_in_ch),
            "comp_events_in_consensus_hist_secs": len({s for s, _ in ev_in_ch}),
        },
        "valuation_subsector_capacity": {
            "ev_to_bf_sales_secs_overlap_bb_daily": len(sr["ev_valid_secs"] & bb_sec_names),
            "ev_to_bf_sales_secs_in_peer_groups_ge3": ev_secs_in_peer_groups,
            "comp_history_secs_in_peer_groups_ge3": ch_secs_in_peer_groups,
            "ev_to_bf_sales_valid_days_total": ev_dir["valid_value_rows"],
        },
        "consensus_revision_sec_days": ch_total_sec_days,
        "short_interest_change_events": si_change_events,
        "overlap_p66_in_bb213": len(p66_tickers & bb_base_tickers),
        "pit_checks": {
            "prices_plain_close_ne_adj_files": md["prices_close_ne_adj_files"],
            "prices_plain_varying_shares_files": md["prices_varying_shares_files"],
            "bb_daily_close_ne_adj_files": sr["bb_close_ne_adj_files"],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build SOLITON market-data inventory.")
    parser.add_argument("--pack-root", type=Path, default=DEFAULT_PACK_ROOT)
    parser.add_argument("--work-dir", type=Path, default=DEFAULT_WORK_DIR)
    args = parser.parse_args()

    if not args.pack_root.exists():
        print(f"ERROR: pack root not found: {args.pack_root}", file=sys.stderr)
        return 1

    args.work_dir.mkdir(parents=True, exist_ok=True)

    md = scan_market_data(args.pack_root)
    sr = scan_series(args.pack_root)
    un = scan_universe(args.pack_root)
    ev = scan_events(args.pack_root)
    qd = compute_quant_diagnostics(md, sr, un)

    # Strip raw panels before serializing summary JSON
    skip_md_keys = {
        "prices_panel", "comp_prices_panel", "comps_peer_groups",
        "comp_events_raw_set", "comp_history_raw_secs", "consensus_history_raw_secs",
    }
    summary = {
        "generated_at": dt.datetime.now().isoformat(timespec="seconds"),
        "pack_root": str(args.pack_root),
        "market_data": {k: v for k, v in md.items() if k not in skip_md_keys},
        "series": sr["summary"],
        "universe": {k: v for k, v in un.items() if k != "sector_map"},
        "events": ev,
        "quant_diagnostics": qd,
    }

    (args.work_dir / "inventory_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    # Detailed per-group peer list kept strictly in work/ (gitignored)
    detail = {
        "comps_peer_groups": md["comps_peer_groups"],
        "prices_plain_tickers": sorted(md["prices_panel"].keys()),
        "comp_prices_securities": sorted(md["comp_prices_panel"].keys()),
        "bb_daily_securities": sorted(sr["bb_panel"].keys()),
    }
    (args.work_dir / "inventory_detail.json").write_text(
        json.dumps(detail, indent=2), encoding="utf-8"
    )

    # Print clean aggregate report to stdout
    print("=" * 90)
    print("1. 4_market_data/ SUMMARY")
    print("=" * 90)
    print(f"Total files: {md['total_files']} | Unique ticker dirs: {md['total_unique_tickers']} | Rich tickers (>snapshot): {md['rich_tickers_count']}")
    print(f"By region: {md['tickers_by_region']}")
    print(f"\n{'File Type':30s} | {'Files':>5s} | {'Tkrs':>5s} | {'Rows':>9s} | {'Min Date':>10s} | {'Max Date':>10s} | {'MedD':>5s} | Freq")
    print("-" * 110)
    for ft, info in sorted(md["type_summaries"].items(), key=lambda kv: -kv[1]["files"]):
        print(
            f"{ft:30s} | {info['files']:5d} | {info['unique_tickers']:5d} | {info['total_rows']:9d} | "
            f"{str(info['date_min']):>10s} | {str(info['date_max']):>10s} | {info['median_unique_dates_per_file']:5.0f} | {info['frequency']}"
        )

    print("\n--- Deep checks inside 4_market_data ---")
    print("comp_events:", json.dumps(md["comp_events_summary"], indent=2))
    print("comp_history fields:", json.dumps(md["comp_history_summary"]["fields"], indent=2))
    print("consensus_history:", json.dumps(md["consensus_history_summary"], indent=2))
    print("short_interest:", json.dumps(md["short_interest_summary"], indent=2))
    print("holders:", json.dumps(md["holders_summary"], indent=2))
    print("implied_move:", json.dumps(md["implied_move_summary"], indent=2))
    print("straddle:", json.dumps(md["straddle_summary"], indent=2))
    print("consensus_dated:", json.dumps(md["consensus_dated_summary"], indent=2))
    print("positioning_dated:", json.dumps(md["positioning_dated_summary"], indent=2))
    print("index_mem_per_name:", json.dumps(md["index_mem_per_name_summary"], indent=2))
    print("gaps_summary:", json.dumps(md["gaps_summary"], indent=2))

    print("\n" + "=" * 90)
    print("2. 5_series_and_universe/_series/ & _universe/ & 3_names/*/events/")
    print("=" * 90)
    print("SERIES:", json.dumps(sr["summary"], indent=2))
    print("UNIVERSE:", json.dumps({k: v for k, v in un.items() if k != "sector_map"}, indent=2))
    print("EVENTS:", json.dumps(ev, indent=2))

    print("\n" + "=" * 90)
    print("3. TWO WARNINGS & STRATEGY CAPACITY DIAGNOSTICS")
    print("=" * 90)
    print(json.dumps(qd, indent=2))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
