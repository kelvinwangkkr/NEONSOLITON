#!/usr/bin/env python3
"""Unified Module 1A: Live Bloomberg Refresh Watchdog & 46-Name + IGV SLA Auditor.

Wraps the live Bloomberg refresh runner (C:\\Users\\kelvi\\dev\\soliton-market-data\\ops\\marketdata\\run_refresh.cmd)
with:
  1. Bounded retry on non-zero exit codes / transient Excel COM RPC crashes.
  2. Post-run log forensic scan for FAILED / STOPPED / Errno 22 / #NAME? / RPC errors.
  3. Post-run freshness SLA verification across all 46 active MVP tickers
     (from coverage/_mvp/2026-11-25_coverage_list_v12.csv) plus benchmark IGV.
  4. Structured JSON health status output (work/results/bloomberg_health_latest.json,
     gitignored) and optional webhook/stderr alert payload on any failure.

Defaults to --audit-only (read-only check against latest logs and frozen snapshots;
never invokes Excel unless --execute is explicitly passed). Prints NO raw licensed
prices, broker estimates, or consensus values.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.module1_ingestion import run_with_bounded_retry  # noqa: E402


DEFAULT_SOLITON_ROOT = Path(r"c:\Users\kelvi\OneDrive\Desktop\Soliton Hedge Fund\SOLITON")
DEFAULT_REFRESH_CMD = Path(r"c:\Users\kelvi\dev\soliton-market-data\ops\marketdata\run_refresh.cmd")
DEFAULT_HEALTH_OUT = ROOT / "work/results/bloomberg_health_latest.json"

ERROR_PATTERNS = [
    ("BBG_ZERO_FILL_NA_REVIEW", re.compile(r"FAILED,\s+0\s+values|#N/A Review|#N/A Limit", re.IGNORECASE)),
    ("FAILED_TICKER", re.compile(r"\bFAILED\b", re.IGNORECASE)),
    ("STOPPED_FATAL", re.compile(r"\bSTOPPED:", re.IGNORECASE)),
    ("ONEDRIVE_ERRNO22", re.compile(r"Errno\s+22|Invalid argument", re.IGNORECASE)),
    ("BBG_ADDIN_NAME_ERR", re.compile(r"#NAME\?|Bloomberg add-in is not loaded", re.IGNORECASE)),
    ("EXCEL_RPC_CRASH", re.compile(r"RPC server|0x800706BA|0x80010105|did not open the workbook", re.IGNORECASE)),
]


def load_active_mvp_tickers(soliton_root: Path) -> list[str]:
    """Read the latest coverage_list CSV under coverage/_mvp/ and return sorted tickers."""
    mvp_dir = soliton_root / "coverage/_mvp"
    if not mvp_dir.exists():
        return []
    csvs = sorted(mvp_dir.glob("*coverage_list*.csv"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not csvs:
        return []
    with csvs[0].open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return []
    tcol = next((c for c in rows[0].keys() if "tick" in c.lower() or "sym" in c.lower()), list(rows[0].keys())[0])
    seen: set[str] = set()
    out: list[str] = []
    for r in rows:
        t = (r.get(tcol) or "").strip().upper()
        if t and t not in seen:
            seen.add(t)
            out.append(t)
    return out


def scan_log_for_errors(log_path: Path) -> dict[str, Any]:
    """Scan a Bloomberg refresh log for known failure signatures."""
    if not log_path.exists():
        return {"exists": False, "path": str(log_path), "error_counts": {}, "sample_errors": []}
    counts: dict[str, int] = {}
    samples: list[str] = []
    lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
    for idx, line in enumerate(lines, start=1):
        for label, pat in ERROR_PATTERNS:
            if pat.search(line):
                counts[label] = counts.get(label, 0) + 1
                if len(samples) < 12:
                    samples.append(f"L{idx} [{label}]: {line[:140]}")
                break
    return {
        "exists": True,
        "path": str(log_path),
        "line_count": len(lines),
        "mtime_utc": dt.datetime.fromtimestamp(log_path.stat().st_mtime, tz=dt.timezone.utc).isoformat(timespec="seconds"),
        "error_counts": counts,
        "total_errors": sum(counts.values()),
        "sample_errors": samples,
    }


def find_ticker_dir(coverage_root: Path, ticker: str) -> Path | None:
    """Locate a ticker's region folder under coverage/ (including nested country folders under Other/Asia)."""
    for region in ("North America", "Europe", "Asia", "Other"):
        reg_dir = coverage_root / region
        cand = reg_dir / ticker
        if cand.is_dir():
            return cand
        if region in ("Other", "Asia") and reg_dir.is_dir():
            for country_dir in reg_dir.iterdir():
                if country_dir.is_dir():
                    nested = country_dir / ticker
                    if nested.is_dir():
                        return nested
    direct = coverage_root / ticker
    return direct if direct.is_dir() else None


def check_ticker_freshness(
    coverage_root: Path,
    ticker: str,
    *,
    as_of: dt.date,
    max_age_days: int = 4,
) -> dict[str, Any]:
    """Check whether a ticker has a fresh frozen snapshot or prices CSV without reading values."""
    tdir = find_ticker_dir(coverage_root, ticker)
    if tdir is None:
        return {"ticker": ticker, "status": "MISSING_FOLDER", "latest_date": None, "age_days": None}

    md_dir = tdir / "market-data"
    if not md_dir.exists():
        return {"ticker": ticker, "status": "MISSING_MARKET_DATA", "latest_date": None, "age_days": None}

    latest_dt: dt.date | None = None
    source_kind: str | None = None

    # 1. Check frozen pull JSON timestamps (preferred SHA-256 snapshot output)
    frozen_dir = md_dir / "frozen"
    if frozen_dir.exists():
        for jf in frozen_dir.glob("*_pull-*.json"):
            m = re.search(r"pull-(\d{8})", jf.name)
            if m:
                d = dt.date(int(m.group(1)[:4]), int(m.group(1)[4:6]), int(m.group(1)[6:8]))
                if latest_dt is None or d > latest_dt:
                    latest_dt = d
                    source_kind = "frozen_snapshot"

    # 2. Fallback: check mtime/date on prices_<TKR>.csv or bbg values workbook
    if latest_dt is None:
        for pat, kind in ((f"prices_{ticker}.csv", "prices_csv"), (f"snapshot_{ticker}.csv", "snapshot_csv")):
            p = md_dir / pat
            if p.exists():
                d = dt.date.fromtimestamp(p.stat().st_mtime)
                if latest_dt is None or d > latest_dt:
                    latest_dt = d
                    source_kind = kind

    if latest_dt is None:
        return {"ticker": ticker, "status": "NO_PULL_FOUND", "latest_date": None, "age_days": None}

    age = (as_of - latest_dt).days
    status = "FRESH" if age <= max_age_days else "STALE"
    return {
        "ticker": ticker,
        "status": status,
        "latest_date": latest_dt.isoformat(),
        "age_days": age,
        "source": source_kind,
    }


def check_igv_benchmark(soliton_root: Path, *, as_of: dt.date, max_age_days: int = 4) -> dict[str, Any]:
    """Verify benchmark ETF IGV exists and is fresh across coverage or _series/."""
    cov = soliton_root / "coverage"
    res = check_ticker_freshness(cov, "IGV", as_of=as_of, max_age_days=max_age_days)
    if res["status"] == "FRESH":
        return res

    # Also check comp_prices_*.csv or _series/bloomberg_daily_* for IGV presence
    series_root = cov / "_series"
    best_date: dt.date | None = None
    best_src: str | None = None
    if series_root.exists():
        for f in series_root.rglob("*IGV*.csv"):
            d = dt.date.fromtimestamp(f.stat().st_mtime)
            if best_date is None or d > best_date:
                best_date = d
                best_src = str(f.relative_to(cov))
    # Check TTAN comp_prices as secondary benchmark file indicator
    ttan_comp = cov / "North America/TTAN/market-data/comp_prices_TTAN.csv"
    if ttan_comp.exists():
        d = dt.date.fromtimestamp(ttan_comp.stat().st_mtime)
        if best_date is None or d > best_date:
            best_date = d
            best_src = "North America/TTAN/market-data/comp_prices_TTAN.csv"

    if best_date is not None:
        age = (as_of - best_date).days
        return {
            "ticker": "IGV",
            "status": "FRESH" if age <= max_age_days else "STALE",
            "latest_date": best_date.isoformat(),
            "age_days": age,
            "source": best_src,
        }
    return res


def run_refresh_with_retry(
    refresh_cmd: Path,
    *,
    max_attempts: int = 2,
    timeout_sec: int = 5400,
) -> dict[str, Any]:
    """Execute the Bloomberg refresh .cmd with bounded retry on transient failure."""
    if not refresh_cmd.exists():
        return {"executed": False, "exit_code": 127, "attempts": 0, "error": f"Missing {refresh_cmd}"}

    def _run_once() -> int:
        proc = subprocess.run(
            ["cmd.exe", "/c", str(refresh_cmd)],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"refresh_cmd exited {proc.returncode}: {(proc.stderr or proc.stdout)[-300:]}")
        return proc.returncode

    try:
        code, attempts = run_with_bounded_retry(_run_once, max_attempts=max_attempts, base_delay_sec=5.0)
        return {"executed": True, "exit_code": code, "attempts": attempts, "error": None}
    except Exception as exc:  # noqa: BLE001
        return {"executed": True, "exit_code": 1, "attempts": max_attempts, "error": str(exc)}


def audit_bloomberg_health(
    soliton_root: Path,
    *,
    as_of: dt.date | None = None,
    max_age_days: int = 4,
    tickers_override: list[str] | None = None,
) -> dict[str, Any]:
    """Run full Module 1A health audit over logs + 46 MVP tickers + IGV."""
    today = as_of or dt.date.today()
    tickers = tickers_override if tickers_override is not None else load_active_mvp_tickers(soliton_root)
    coverage_root = soliton_root / "coverage"

    # Latest universe refresh log
    ulogs = soliton_root / "Claude outputs/market_data_refresh/universe_logs"
    latest_log: Path | None = None
    if ulogs.exists():
        logs = sorted(ulogs.glob("universe_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
        if logs:
            latest_log = logs[0]

    log_audit = scan_log_for_errors(latest_log) if latest_log else {"exists": False, "total_errors": 1, "error_counts": {"MISSING_LOG": 1}, "sample_errors": ["No universe_*.log found"]}

    # Ticker freshness across all 46 active MVP names
    ticker_results = [
        check_ticker_freshness(coverage_root, t, as_of=today, max_age_days=max_age_days)
        for t in tickers
    ]
    igv_result = check_igv_benchmark(soliton_root, as_of=today, max_age_days=max_age_days)

    fresh_cnt = sum(1 for r in ticker_results if r["status"] == "FRESH")
    stale_tickers = [r["ticker"] for r in ticker_results if r["status"] == "STALE"]
    missing_tickers = [r["ticker"] for r in ticker_results if r["status"] not in ("FRESH", "STALE")]

    # Hard pass criteria: latest log exists with 0 fatal/Errno22/#NAME?/RPC errors, IGV fresh,
    # and >= 80% of 46 MVP names fresh (allowing for non-US / newly added names during rollout,
    # while still explicitly reporting every stale/missing ticker).
    fatal_err_cnt = sum(
        log_audit.get("error_counts", {}).get(k, 0)
        for k in ("BBG_ZERO_FILL_NA_REVIEW", "STOPPED_FATAL", "ONEDRIVE_ERRNO22", "BBG_ADDIN_NAME_ERR", "EXCEL_RPC_CRASH")
    )
    fresh_pct = (fresh_cnt / len(tickers) * 100.0) if tickers else 0.0
    passed = (
        bool(log_audit.get("exists"))
        and fatal_err_cnt == 0
        and igv_result["status"] == "FRESH"
        and fresh_pct >= 80.0
    )

    return {
        "as_of": today.isoformat(),
        "passed": passed,
        "escalate_hitl": not passed,
        "mvp_ticker_count": len(tickers),
        "fresh_count": fresh_cnt,
        "fresh_pct": round(fresh_pct, 2),
        "stale_tickers": stale_tickers,
        "missing_tickers": missing_tickers,
        "igv": igv_result,
        "latest_universe_log": log_audit,
        "assumptions_and_skipped_checks": [
            f"max_age_days={max_age_days} (allows weekend/holiday gaps up to 4 calendar days)",
            "Non-US tickers in 46-name MVP list may lack US frozen snapshot files until FX/non-US pull completes",
            "Audit inspects filenames, timestamps, and error signatures only (no raw licensed prices read or emitted)",
        ],
    }


def send_webhook_alert(webhook_url: str, report: dict[str, Any]) -> bool:
    """Send a concise JSON alert to a Slack/Teams webhook if configured."""
    msg = (
        f"[SOLITON Data Watchdog] FAILED as_of={report['as_of']} | "
        f"fresh={report['fresh_count']}/{report['mvp_ticker_count']} ({report['fresh_pct']}%) | "
        f"IGV={report['igv']['status']} | log_errors={report['latest_universe_log'].get('error_counts', {})}"
    )
    payload = json.dumps({"text": msg}).encode("utf-8")
    req = urllib.request.Request(webhook_url, data=payload, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception:  # noqa: BLE001
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="SOLITON Bloomberg Watchdog & 46-Name + IGV Health Auditor.")
    parser.add_argument("--soliton-root", type=Path, default=DEFAULT_SOLITON_ROOT)
    parser.add_argument("--refresh-cmd", type=Path, default=DEFAULT_REFRESH_CMD)
    parser.add_argument("--execute", action="store_true", help="Actually invoke Bloomberg refresh_cmd with retry before auditing.")
    parser.add_argument("--max-age-days", type=int, default=4)
    parser.add_argument("--out", type=Path, default=DEFAULT_HEALTH_OUT)
    parser.add_argument("--webhook-url", type=str, default="", help="Optional Slack/Teams alert webhook on failure.")
    args = parser.parse_args()

    exec_meta: dict[str, Any] = {"executed": False, "exit_code": 0, "attempts": 0, "error": None}
    if args.execute:
        exec_meta = run_refresh_with_retry(args.refresh_cmd, max_attempts=2)

    report = audit_bloomberg_health(args.soliton_root, max_age_days=args.max_age_days)
    report["execution"] = exec_meta
    if args.execute and exec_meta["exit_code"] != 0:
        report["passed"] = False
        report["escalate_hitl"] = True

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")

    print("=" * 84)
    print(f"SOLITON MODULE 1A — BLOOMBERG WATCHDOG ({'PASS' if report['passed'] else 'FAIL / ESCALATE HITL'})")
    print("=" * 84)
    print(f"  As-of date       : {report['as_of']}")
    print(f"  46 MVP freshness : {report['fresh_count']}/{report['mvp_ticker_count']} ({report['fresh_pct']}%) FRESH")
    print(f"  Benchmark IGV    : {report['igv']['status']} (latest={report['igv']['latest_date']}, src={report['igv'].get('source')})")
    print(f"  Latest log       : {report['latest_universe_log'].get('path')} | errors={report['latest_universe_log'].get('error_counts')}")
    if report["stale_tickers"]:
        print(f"  Stale tickers    : {', '.join(report['stale_tickers'])}")
    if report["missing_tickers"]:
        print(f"  Missing tickers  : {', '.join(report['missing_tickers'])}")
    print("  ASSUMPTIONS & SKIPPED CHECKS:")
    for note in report["assumptions_and_skipped_checks"]:
        print(f"    - {note}")

    if (not report["passed"]) and args.webhook_url:
        sent = send_webhook_alert(args.webhook_url, report)
        print(f"  Webhook alert    : {'sent' if sent else 'failed'}")

    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
