#!/usr/bin/env python3
"""$0 Complementary Data Feed Ingestion: FINRA RegSHO Daily Short Volume & IBKR SLB Borrow FTP.

Implements Module 1 ingestion contracts from strategies/reports/04_eval_architecture.md:
  - Writes raw immutable files + SHA-256 receipts to work/data_raw/<vendor>/ (gitignored).
  - Defaults to --dry-run (prints exact endpoints and planned date range without network calls).
  - Pass --download to pull FINRA CNMSshvolYYYYMMDD.txt files and/or IBKR SLB usa.txt borrow rates.

Economic unlocks (03_report.md Section 4):
  1. FINRA RegSHO Daily Short-Sale Volume (free public): daily short_vol / total_vol ratio across
     all ~3,000+ US NMS stocks -> upgrades semi-monthly SI into a daily short-flow & crowding sleeve.
  2. IBKR SLB Borrow FTP (free with IBKR): live borrowable shares & fee rates -> enforces the
     <=500 bps/yr hard borrow cap in evals/module4_accounting_risk.py PreTradeRiskGate.
"""

from __future__ import annotations

import argparse
import datetime as dt
import ftplib
import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.module1_ingestion import run_with_bounded_retry, sha256_file  # noqa: E402


FINRA_BASE_URL = "https://cdn.finra.org/equity/regsho/daily"
FINRA_OUT_DIR = Path("work/data_raw/finra_regsho")
IBKR_SLB_OUT_DIR = Path("work/data_raw/ibkr_slb")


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
        try:
            fee_pct = float(parts[6]) if parts[6] not in ("", "NA") else 999.0
            avail = int(parts[7].replace(">", "").strip()) if parts[7] not in ("", "NA") else 0
        except ValueError:
            continue
        out[sym] = {"borrow_fee_bps_ann": round(fee_pct * 100.0, 2), "available_shares": avail}
    return out


def download_finra_range(start: dt.date, end: dt.date) -> dict[str, int]:
    FINRA_OUT_DIR.mkdir(parents=True, exist_ok=True)
    ok_cnt = 0
    skip_cnt = 0
    miss_cnt = 0
    for d in iter_weekdays(start, end):
        fname = f"CNMSshvol{d.strftime('%Y%m%d')}.txt"
        dest = FINRA_OUT_DIR / fname
        if dest.exists() and dest.stat().st_size > 100:
            skip_cnt += 1
            continue
        url = f"{FINRA_BASE_URL}/{fname}"
        try:
            def _fetch(u: str = url) -> bytes:
                req = urllib.request.Request(u, headers={"User-Agent": "SOLITON-Research/1.0"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    return resp.read()

            raw, _ = run_with_bounded_retry(_fetch, max_attempts=3, base_delay_sec=0.5)
            dest.write_bytes(raw)
            rec = {
                "filename": fname,
                "url": url,
                "sha256": sha256_file(dest),
                "bytes": len(raw),
                "pulled_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            }
            (FINRA_OUT_DIR / f"{fname}.receipt.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
            ok_cnt += 1
        except Exception:  # noqa: BLE001
            # Market holidays return 404
            miss_cnt += 1
    return {"downloaded": ok_cnt, "skipped_existing": skip_cnt, "holidays_or_404": miss_cnt}


def download_ibkr_slb() -> Path:
    IBKR_SLB_OUT_DIR.mkdir(parents=True, exist_ok=True)
    today_tag = dt.date.today().strftime("%Y%m%d")
    dest = IBKR_SLB_OUT_DIR / f"usa_{today_tag}.txt"

    def _ftp_pull() -> None:
        with ftplib.FTP("ftp2.interactivebrokers.com", timeout=20) as ftp:
            ftp.login("shortstock", "")
            with dest.open("wb") as fh:
                ftp.retrbinary("RETR usa.txt", fh.write)

    run_with_bounded_retry(_ftp_pull, max_attempts=3, base_delay_sec=1.0)
    rec = {
        "filename": dest.name,
        "source": "ftp2.interactivebrokers.com/usa.txt",
        "sha256": sha256_file(dest),
        "bytes": dest.stat().st_size,
        "pulled_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
    }
    (IBKR_SLB_OUT_DIR / f"{dest.name}.receipt.json").write_text(json.dumps(rec, indent=2), encoding="utf-8")
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest free FINRA RegSHO daily short volume & IBKR SLB FTP borrow rates.")
    parser.add_argument("--feed", choices=["all", "finra", "ibkr_slb"], default="all")
    parser.add_argument("--start", default="2021-12-01", help="FINRA start date YYYY-MM-DD.")
    parser.add_argument("--end", default=dt.date.today().isoformat(), help="FINRA end date YYYY-MM-DD.")
    parser.add_argument("--download", action="store_true", help="Execute live network downloads into work/data_raw/.")
    args = parser.parse_args()

    s_date = dt.date.fromisoformat(args.start)
    e_date = dt.date.fromisoformat(args.end)
    if not args.download:
        n_days = len(iter_weekdays(s_date, e_date))
        print(f"[DRY-RUN] Free feeds ready (cost = $0.00):")
        if args.feed in ("all", "finra"):
            print(f"  - FINRA RegSHO: {n_days} weekday files ({s_date}..{e_date}) -> {FINRA_OUT_DIR}")
        if args.feed in ("all", "ibkr_slb"):
            print(f"  - IBKR SLB FTP: ftp2.interactivebrokers.com/usa.txt -> {IBKR_SLB_OUT_DIR}")
        print("Pass --download (with network access) to pull raw files + SHA-256 receipts.")
        return 0

    if args.feed in ("all", "finra"):
        stats = download_finra_range(s_date, e_date)
        print(f"[FINRA RegSHO] {stats}")
    if args.feed in ("all", "ibkr_slb"):
        p = download_ibkr_slb()
        parsed = parse_ibkr_slb_usa(p)
        print(f"[IBKR SLB FTP] Saved {p} ({len(parsed):,} symbols parsed)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
