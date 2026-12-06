#!/usr/bin/env python3
"""$0 Complementary Data Feed Ingestion: FINRA RegSHO Daily Short Volume & IBKR SLB Borrow FTP.

Implements Module 1 ingestion contracts from strategies/reports/04_eval_architecture.md:
  - Writes raw immutable files + SHA-256 manifest to work/data_raw/<vendor>/ (gitignored).
  - Builds a strictly-aligned numpy cache work/cache/finra_regsho_panel_v1.npz for fast backtesting.
  - Parses live IBKR SLB borrow fee rates & available shares into work/data_raw/ibkr_slb/slb_latest.json.
  - Defaults to --dry-run (zero network calls until --download is passed).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime as dt
import ftplib
import hashlib
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.module1_ingestion import run_with_bounded_retry, sha256_file  # noqa: E402


FINRA_BASE_URL = "https://cdn.finra.org/equity/regsho/daily"
FINRA_OUT_DIR = ROOT / "work/data_raw/finra_regsho"
FINRA_MANIFEST = FINRA_OUT_DIR / "finra_manifest.json"
FINRA_PANEL_CACHE = ROOT / "work/cache/finra_regsho_panel_v1.npz"
IBKR_SLB_OUT_DIR = ROOT / "work/data_raw/ibkr_slb"
IBKR_SLB_JSON = IBKR_SLB_OUT_DIR / "slb_latest.json"


def iter_weekdays(start: dt.date, end: dt.date) -> list[dt.date]:
    days: list[dt.date] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            days.append(cur)
        cur += dt.timedelta(days=1)
    return days


def parse_ibkr_slb_usa(path: Path) -> dict[str, dict[str, Any]]:
    """Parse IBKR ftp2.interactivebrokers.com/usa.txt into {symbol: {fee_bps, available}}."""
    out: dict[str, dict[str, Any]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("|")
        if len(parts) < 8:
            continue
        sym = parts[0].strip().upper()
        if sym in ("#SYM", "SYM"):
            continue
        try:
            # IBKR usa.txt format: #SYM|CUR|NAME|CON|ISIN|REBATERATE|FEERATE|AVAILABLE|
            fee_raw = parts[6].strip()
            avail_raw = parts[7].replace(">", "").strip()
            fee_pct = float(fee_raw) if fee_raw not in ("", "NA") else 999.0
            avail = int(avail_raw) if avail_raw not in ("", "NA") else 0
        except ValueError:
            continue
        out[sym] = {"borrow_fee_bps_ann": round(fee_pct * 100.0, 2), "available_shares": avail}
    return out


def _download_one_finra(d: dt.date) -> tuple[str, str, dict[str, Any] | None]:
    fname = f"CNMSshvol{d.strftime('%Y%m%d')}.txt"
    dest = FINRA_OUT_DIR / fname
    if dest.exists() and dest.stat().st_size > 1000:
        return "skipped", fname, {
            "date": d.isoformat(),
            "filename": fname,
            "sha256": sha256_file(dest),
            "bytes": dest.stat().st_size,
        }
    url = f"{FINRA_BASE_URL}/{fname}"

    def _fetch() -> bytes:
        req = urllib.request.Request(url, headers={"User-Agent": "SOLITON-Research/1.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read()

    try:
        raw, _ = run_with_bounded_retry(_fetch, max_attempts=2, base_delay_sec=0.3)
        if len(raw) < 1000 or b"Symbol|ShortVolume" not in raw[:512]:
            return "invalid", fname, None
        dest.write_bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        return "downloaded", fname, {
            "date": d.isoformat(),
            "filename": fname,
            "sha256": digest,
            "bytes": len(raw),
        }
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return "not_found", fname, None
        return f"http_{e.code}", fname, None
    except Exception:  # noqa: BLE001
        return "error", fname, None


def download_finra_range(start: dt.date, end: dt.date, max_workers: int = 12) -> dict[str, int]:
    FINRA_OUT_DIR.mkdir(parents=True, exist_ok=True)
    days = iter_weekdays(start, end)
    counts = {"downloaded": 0, "skipped": 0, "not_found": 0, "error": 0}
    manifest_entries: list[dict[str, Any]] = []

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_download_one_finra, d): d for d in days}
        for fut in as_completed(futs):
            status, _, entry = fut.result()
            if status in counts:
                counts[status] += 1
            else:
                counts["error"] += 1
            if entry is not None:
                manifest_entries.append(entry)

    manifest_entries.sort(key=lambda x: x["date"])
    manifest_obj = {
        "source": FINRA_BASE_URL,
        "updated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "file_count": len(manifest_entries),
        "files": manifest_entries,
    }
    FINRA_MANIFEST.write_text(json.dumps(manifest_obj, indent=2), encoding="utf-8")
    return counts


def build_finra_panel_cache() -> dict[str, Any]:
    """Parse downloaded CNMSshvol*.txt files into numpy matrices aligned to MarketPanel."""
    code_dir = str(Path("strategies/code").resolve())
    if code_dir not in sys.path:
        sys.path.insert(0, code_dir)
    import backtest_lib as bl  # noqa: PLC0415

    panel = bl.load_panel()
    T, N = panel.close.shape
    short_vol = np.full((T, N), np.nan, dtype=np.float64)
    short_exempt = np.full((T, N), np.nan, dtype=np.float64)
    total_vol = np.full((T, N), np.nan, dtype=np.float64)
    short_ratio = np.full((T, N), np.nan, dtype=np.float64)

    # Map both dotted ('BRK.B') and FINRA space/slash variants to panel col indices
    sym_map: dict[str, int] = {}
    for j, b in enumerate(panel.base_tickers):
        sym_map[b.upper()] = j
        sym_map[b.replace(".", " ").upper()] = j
        sym_map[b.replace(".", "/").upper()] = j

    files_parsed = 0
    matched_dates = 0
    for f in sorted(FINRA_OUT_DIR.glob("CNMSshvol*.txt")):
        stem = f.stem
        ds = stem.replace("CNMSshvol", "")
        if len(ds) != 8 or not ds.isdigit():
            continue
        d = dt.date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
        i = panel.date_to_idx.get(d)
        if i is None:
            continue
        files_parsed += 1
        matched_dates += 1
        with f.open("r", encoding="utf-8", errors="replace") as fh:
            header = fh.readline()
            if "Symbol" not in header:
                continue
            for line in fh:
                parts = line.strip().split("|")
                if len(parts) < 5:
                    continue
                sym = parts[1].strip().upper()
                j = sym_map.get(sym)
                if j is None:
                    continue
                try:
                    sv = float(parts[2])
                    sev = float(parts[3])
                    tv = float(parts[4])
                except ValueError:
                    continue
                if tv > 0:
                    short_vol[i, j] = sv
                    short_exempt[i, j] = sev
                    total_vol[i, j] = tv
                    short_ratio[i, j] = np.clip(sv / tv, 0.0, 1.0)

    FINRA_PANEL_CACHE.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        FINRA_PANEL_CACHE,
        short_vol=short_vol,
        short_exempt=short_exempt,
        total_vol=total_vol,
        short_ratio=short_ratio,
    )
    fill_pct = float(np.mean(np.isfinite(short_ratio)) * 100.0)
    names_covered = int(np.sum(np.any(np.isfinite(short_ratio), axis=0)))
    return {
        "files_parsed": files_parsed,
        "matched_trading_days": matched_dates,
        "total_panel_days": T,
        "names_covered": names_covered,
        "total_panel_names": N,
        "short_ratio_fill_pct": round(fill_pct, 2),
        "cache_path": str(FINRA_PANEL_CACHE),
    }


def download_ibkr_slb() -> tuple[Path, dict[str, dict[str, Any]]]:
    IBKR_SLB_OUT_DIR.mkdir(parents=True, exist_ok=True)
    today_tag = dt.date.today().strftime("%Y%m%d")
    dest = IBKR_SLB_OUT_DIR / f"usa_{today_tag}.txt"

    def _ftp_pull() -> None:
        with ftplib.FTP("ftp2.interactivebrokers.com", timeout=20) as ftp:
            ftp.login("shortstock", "")
            with dest.open("wb") as fh:
                ftp.retrbinary("RETR usa.txt", fh.write)

    run_with_bounded_retry(_ftp_pull, max_attempts=3, base_delay_sec=1.0)
    parsed = parse_ibkr_slb_usa(dest)
    rec = {
        "filename": dest.name,
        "source": "ftp2.interactivebrokers.com/usa.txt",
        "sha256": sha256_file(dest),
        "bytes": dest.stat().st_size,
        "symbols_parsed": len(parsed),
        "pulled_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    (IBKR_SLB_OUT_DIR / f"{dest.name}.receipt.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    IBKR_SLB_JSON.write_text(json.dumps({"receipt": rec, "rates": parsed}), encoding="utf-8")
    return dest, parsed


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest free FINRA RegSHO daily short volume & IBKR SLB FTP borrow rates.")
    parser.add_argument("--feed", choices=["all", "finra", "ibkr_slb", "build_cache"], default="all")
    parser.add_argument("--start", default="2021-11-30", help="FINRA start date YYYY-MM-DD.")
    parser.add_argument("--end", default="2026-12-04", help="FINRA end date YYYY-MM-DD.")
    parser.add_argument("--workers", type=int, default=12, help="Concurrent HTTP workers for FINRA download.")
    parser.add_argument("--download", action="store_true", help="Execute live network downloads into work/data_raw/.")
    args = parser.parse_args()

    s_date = dt.date.fromisoformat(args.start)
    e_date = dt.date.fromisoformat(args.end)

    if args.feed == "build_cache":
        stats = build_finra_panel_cache()
        print(f"[FINRA CACHE] {stats}")
        return 0

    if not args.download:
        n_days = len(iter_weekdays(s_date, e_date))
        print("[DRY-RUN] Free feeds ready (cost = $0.00):")
        if args.feed in ("all", "finra"):
            print(f"  - FINRA RegSHO: {n_days} weekday files ({s_date}..{e_date}) -> {FINRA_OUT_DIR}")
        if args.feed in ("all", "ibkr_slb"):
            print(f"  - IBKR SLB FTP: ftp2.interactivebrokers.com/usa.txt -> {IBKR_SLB_OUT_DIR}")
        print("Pass --download (with network access) to pull raw files + SHA-256 receipts.")
        return 0

    if args.feed in ("all", "finra"):
        stats = download_finra_range(s_date, e_date, max_workers=args.workers)
        print(f"[FINRA RegSHO] {stats}")

    if args.feed in ("all", "ibkr_slb"):
        p, parsed = download_ibkr_slb()
        print(f"[IBKR SLB FTP] Saved {p} ({len(parsed):,} US symbols parsed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
