#!/usr/bin/env python3
"""Unified Module 1 — E1.5: Tier 1 Deterministic Fundamental Run Verifier (`verify_run`).

Runs fast, zero-LLM deterministic checks on any SOLITON coverage/post-print run directory
BEFORE Kelvin or Tier 2 Blind Red-Team reviews it. Catches the exact real defects found
in Phase A (TTAN) and Phase 0 (NAVN):
  1. Frozen lock integrity & in-place mutation detection (e.g. TTAN P7 chat override
     overwriting a Pass-1A JSON in place while leaving Pass-1A prose & fragility stale).
  2. Unlocked draft prediction records (`lock: null` / `"not locked"`).
  3. Excel model Valuation / SUM spot-price and balance-sheet cash freshness (stdlib
     zipfile/xml parser — zero openpyxl dependency; catches TTAN 13 Nov $82.61 & 31 Jul cash
     and NAVN 25 Nov $27.11).
  4. Scorecard JSON vs. Pass 1A markdown total reconciliation.
  5. Single canonical paper NAV check ($100mm default; catches stray $1bn NAV outside
     explicitly labeled capacity checks).
  6. Multi-preview stance contradiction check (catches NAVN's Watch vs. light-short conflict).

Prints NO raw licensed vendor/broker consensus values. Emits a mandatory
ASSUMPTIONS & SKIPPED CHECKS footer on every run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

from evals.soliton_lock import verify_path
from evals.types import EvalResult

NS_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
NS_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
NS_PKG_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
DATE_DMY_RE = re.compile(r"\b(\d{1,2})\s+(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(20\d{2})\b", re.IGNORECASE)
DATE_ISO_RE = re.compile(r"\b(20\d{2})-(\d{2})-(\d{2})\b")
SCORE_OF_10_RE = re.compile(r"\*\*(\d+(?:\.\d+)?)\s+of\s+10\*\*|\bscore\s+(?:is\s+)?(\d+(?:\.\d+)?)\s+of\s+10\b", re.IGNORECASE)


def parse_date_from_text(text: str) -> dt.date | None:
    m = DATE_DMY_RE.search(text)
    if m:
        try:
            return dt.date(int(m.group(3)), MONTHS[m.group(2).lower()[:3]], int(m.group(1)))
        except ValueError:
            pass
    m2 = DATE_ISO_RE.search(text)
    if m2:
        try:
            return dt.date(int(m2.group(1)), int(m2.group(2)), int(m2.group(3)))
        except ValueError:
            pass
    return None


def read_xlsx_text_labels(xlsx_path: Path, target_sheets: set[str]) -> dict[str, list[tuple[str, Any]]]:
    """Read cached values from specified sheet names using stdlib zipfile + ElementTree."""
    out: dict[str, list[tuple[str, Any]]] = {}
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{NS_MAIN}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{NS_MAIN}t")))

        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        rid_map = {r.attrib["Id"]: r.attrib["Target"] for r in rels.findall(f"{NS_PKG_REL}Relationship")}

        sheets_el = wb.find(f"{NS_MAIN}sheets")
        if sheets_el is None:
            return out
        for s in sheets_el.findall(f"{NS_MAIN}sheet"):
            name = s.attrib["name"]
            if name.lower() not in target_sheets:
                continue
            target = rid_map[s.attrib[f"{NS_REL}id"]].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            s_root = ET.fromstring(zf.read(target))
            rows: list[tuple[str, Any]] = []
            for c in s_root.iter(f"{NS_MAIN}c"):
                ref = c.attrib.get("r", "")
                t = c.attrib.get("t")
                v_el = c.find(f"{NS_MAIN}v")
                val: Any = None
                if v_el is not None and v_el.text is not None:
                    raw = v_el.text
                    if t == "s":
                        val = shared[int(raw)]
                    elif t in ("str", "e", "b"):
                        val = raw
                    else:
                        try:
                            val = float(raw)
                        except ValueError:
                            val = raw
                elif t == "inlineStr":
                    is_el = c.find(f"{NS_MAIN}is")
                    if is_el is not None:
                        val = "".join(x.text or "" for x in is_el.iter(f"{NS_MAIN}t"))
                if val is not None:
                    rows.append((ref, val))
            out[name] = rows
    return out


def verify_run(
    run_dir: Path,
    *,
    as_of: dt.date | None = None,
    expected_nav_mm: float = 100.0,
    max_spot_age_days: int = 5,
    max_cash_age_days: int = 120,
    require_frozen_locks: bool = True,
) -> dict[str, Any]:
    """Run all Tier 1 deterministic checks against a single coverage/post-print run directory."""
    today = as_of or dt.date.today()
    findings: list[dict[str, str]] = []
    skipped: list[str] = []

    def add_finding(code: str, severity: str, detail: str) -> None:
        findings.append({"code": code, "severity": severity, "detail": detail})

    if not run_dir.exists() or not run_dir.is_dir():
        add_finding("MISSING_RUN_DIR", "FAIL", f"Run directory does not exist: {run_dir}")
        return {"passed": False, "run_dir": str(run_dir), "as_of": today.isoformat(), "findings": findings, "skipped": skipped}

    # 1. Frozen lock verification (E1.4)
    lock_res = verify_path(run_dir, require_frozen_locks=require_frozen_locks)
    for m in lock_res["mismatches"]:
        add_finding("FROZEN_HASH_MISMATCH", "FAIL", m)
    if lock_res["missing_locks"]:
        add_finding(
            "UNLOCKED_FROZEN_FILES",
            "FAIL",
            f"{len(lock_res['missing_locks'])} _FROZEN_ file(s) lack .sha256 lockfile: {', '.join(lock_res['missing_locks'][:5])}",
        )

    # 2. Scorecard in-place mutation & JSON-vs-prose check
    scorecard_jsons = sorted(run_dir.glob("events/*scorecard*.json"))
    pass1a_mds = sorted(run_dir.glob("research/*pass1A*.md"))
    for sc_path in scorecard_jsons:
        try:
            sc = json.loads(sc_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            add_finding("CORRUPT_SCORECARD_JSON", "FAIL", f"{sc_path.name}: {exc}")
            continue
        written = str(sc.get("written", ""))
        sc_total = sc.get("score_total")
        # Detect in-place override stamped as Pass 1A
        raw_text = sc_path.read_text(encoding="utf-8")
        if ("operator ruling" in raw_text.lower() or "was mixed" in raw_text.lower()) and "pass 1a" in written.lower():
            add_finding(
                "IN_PLACE_SCORECARD_MUTATION",
                "FAIL",
                f"{sc_path.name} carries an operator override while still stamped '{written}' (must be a separate dated addendum)",
            )
        # Reconcile against Pass 1A markdown total
        for p1a in pass1a_mds:
            p1a_txt = p1a.read_text(encoding="utf-8", errors="replace")
            scores = [float(m.group(1) or m.group(2)) for m in SCORE_OF_10_RE.finditer(p1a_txt)]
            if scores and isinstance(sc_total, (int, float)):
                if all(abs(s - float(sc_total)) > 1e-6 for s in scores):
                    add_finding(
                        "SCORECARD_PROSE_MISMATCH",
                        "FAIL",
                        f"{sc_path.name} score_total={sc_total} disagrees with {p1a.name} prose scores {sorted(set(scores))}",
                    )

    # 3. Unlocked draft prediction records
    for pr_json in sorted(run_dir.rglob("*prediction_record*.json")):
        try:
            pr = json.loads(pr_json.read_text(encoding="utf-8"))
            if pr.get("lock") is None or "not locked" in json.dumps(pr).lower():
                add_finding("UNLOCKED_PREDICTION_RECORD", "FAIL", f"{pr_json.name} is still unlocked (lock=null / draft)")
        except Exception:  # noqa: BLE001
            pass

    # 4. Excel model Valuation / SUM spot-price & cash date freshness
    xlsx_files = sorted(run_dir.glob("models/*.xlsx"))
    if not xlsx_files:
        skipped.append("No models/*.xlsx found — skipped Excel Valuation/SUM freshness check")
    for xf in xlsx_files:
        try:
            sheets = read_xlsx_text_labels(xf, {"valuation", "sum"})
        except Exception as exc:  # noqa: BLE001
            add_finding("CORRUPT_MODEL_XLSX", "FAIL", f"{xf.name}: {exc}")
            continue
        for sname, cells in sheets.items():
            for ref, val in cells:
                if not isinstance(val, str):
                    continue
                low = val.lower()
                d = parse_date_from_text(val)
                if d is None:
                    continue
                age = (today - d).days
                if ("share price" in low or "spot price" in low or "close (" in low) and age > max_spot_age_days:
                    add_finding(
                        "STALE_MODEL_SPOT_PRICE",
                        "FAIL",
                        f"{xf.name} ({sname}!{ref}) references spot price from {d.isoformat()} ({age}d old > {max_spot_age_days}d SLA)",
                    )
                if ("cash and equivalents" in low or "cash & equivalents" in low) and age > max_cash_age_days:
                    add_finding(
                        "STALE_MODEL_CASH_DATE",
                        "FAIL",
                        f"{xf.name} ({sname}!{ref}) references cash balance from {d.isoformat()} ({age}d old > {max_cash_age_days}d SLA)",
                    )

    # 5. Canonical Paper NAV check ($100mm) across markdown files
    nav_re = re.compile(r"\$([0-9,.]+)\s*(bn|b|billion|mm|m|million)\s+(?:paper\s+)?NAV\b|\b(?:paper\s+)?NAV\s*(?:of|=|:)?\s*\$([0-9,.]+)\s*(bn|b|billion|mm|m|million)", re.IGNORECASE)
    for md in sorted(run_dir.rglob("*.md")):
        if "_brief" in md.parts:
            continue
        txt = md.read_text(encoding="utf-8", errors="replace")
        for line in txt.splitlines():
            if "capacity" in line.lower():
                continue  # explicit $1bn capacity check allowed per mandate line 9
            for m in nav_re.finditer(line):
                num_str = (m.group(1) or m.group(3) or "").replace(",", "")
                unit = (m.group(2) or m.group(4) or "").lower()
                try:
                    val_mm = float(num_str) * (1000.0 if unit.startswith("b") else 1.0)
                except ValueError:
                    continue
                if abs(val_mm - expected_nav_mm) > 1e-6:
                    add_finding(
                        "NON_CANONICAL_PAPER_NAV",
                        "FAIL",
                        f"{md.name} cites ${val_mm:g}mm NAV (expected canonical ${expected_nav_mm:g}mm)",
                    )

    # 6. Multi-preview stance contradiction check (e.g. Watch vs. light short across previews)
    preview_mds = sorted(run_dir.glob("previews/**/*.md"))
    if len(preview_mds) >= 2:
        has_watch_no_pos: list[str] = []
        has_short_rec: list[str] = []
        for pm in preview_mds:
            txt = pm.read_text(encoding="utf-8", errors="replace").lower()
            if ("no position before" in txt) or ("stance: watch" in txt) or ("no action: weak signal" in txt):
                has_watch_no_pos.append(pm.name)
            if ("light short" in txt) or ("recommend a short" in txt) or ("puts or put spread" in txt):
                has_short_rec.append(pm.name)
        if has_watch_no_pos and has_short_rec:
            add_finding(
                "PREVIEW_STANCE_CONTRADICTION",
                "FAIL",
                f"Conflicting stances across preview files: Watch/No-Position in {has_watch_no_pos} vs. Short recommendation in {has_short_rec}",
            )

    fail_count = sum(1 for f in findings if f["severity"] == "FAIL")
    passed = fail_count == 0
    return {
        "passed": passed,
        "run_dir": str(run_dir),
        "as_of": today.isoformat(),
        "fail_count": fail_count,
        "findings": findings,
        "assumptions_and_skipped_checks": [
            f"expected_nav_mm={expected_nav_mm}, max_spot_age_days={max_spot_age_days}, max_cash_age_days={max_cash_age_days}",
            "Explicitly labeled capacity-check lines (containing 'capacity') are exempt from the $100mm NAV rule",
            *skipped,
        ],
    }


def eval_e1_4_and_e1_5_research_integrity() -> list[EvalResult]:
    """Self-test E1.4 (SHA-256 lock immutability) and E1.5 (Tier 1 verifier regression checks)."""
    import tempfile

    # E1.4: lock, verify pass, refuse overwrite, detect 1-byte tamper
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "TEST_preview_FROZEN_20261205.md"
        p.write_text("# Frozen preview\n", encoding="utf-8")
        from evals.soliton_lock import lock_file

        lock_file(p, locked_by="eval_harness")
        clean_ok = verify_path(p)["passed"]
        overwrite_blocked = False
        try:
            lock_file(p, locked_by="eval_harness")
        except FileExistsError:
            overwrite_blocked = True
        p.write_text("# Frozen preview (tampered)\n", encoding="utf-8")
        tamper_caught = not verify_path(p)["passed"]
        e14_pass = clean_ok and overwrite_blocked and tamper_caught

    # E1.5: verify_run catches in-place mutation, stale NAV, and preview contradiction; passes clean fixture
    with tempfile.TemporaryDirectory() as td:
        bad = Path(td) / "bad_run"
        (bad / "events").mkdir(parents=True)
        (bad / "research").mkdir(parents=True)
        (bad / "previews/Q3").mkdir(parents=True)
        (bad / "events/X_scorecard.json").write_text(
            json.dumps({"written": "pass 1A", "score_total": 10.0, "rows": [{"band": "operator ruling: was mixed"}]}),
            encoding="utf-8",
        )
        (bad / "research/X_pass1A.md").write_text("Total score is **9.5 of 10**.\nPaper NAV of $1bn.\n", encoding="utf-8")
        (bad / "previews/Q3/a.md").write_text("Stance: Watch. No position before print.\n", encoding="utf-8")
        (bad / "previews/Q3/b.md").write_text("Recommend light short via puts or put spread.\n", encoding="utf-8")
        bad_res = verify_run(bad, as_of=dt.date(2026, 12, 5), require_frozen_locks=False)
        codes = {f["code"] for f in bad_res["findings"]}
        catches_all = {
            "IN_PLACE_SCORECARD_MUTATION",
            "SCORECARD_PROSE_MISMATCH",
            "NON_CANONICAL_PAPER_NAV",
            "PREVIEW_STANCE_CONTRADICTION",
        }.issubset(codes)

        good = Path(td) / "good_run"
        (good / "events").mkdir(parents=True)
        (good / "research").mkdir(parents=True)
        (good / "events/X_scorecard.json").write_text(json.dumps({"written": "pass 1A", "score_total": 9.5}), encoding="utf-8")
        (good / "research/X_pass1A.md").write_text("Total score is **9.5 of 10** on $100mm NAV.\n", encoding="utf-8")
        good_res = verify_run(good, as_of=dt.date(2026, 12, 5), require_frozen_locks=False)
        e15_pass = (not bad_res["passed"]) and catches_all and good_res["passed"]

    return [
        EvalResult(
            id="E1.4_frozen_lock_integrity",
            module="01_ingestion",
            passed=e14_pass,
            escalate_hitl=not e14_pass,
            metrics={
                "clean_lock_verified": clean_ok,
                "overwrite_refused": overwrite_blocked,
                "tamper_detected": tamper_caught,
            },
            reason="SHA-256 lock creation, overwrite refusal, and 1-byte tamper detection verified" if e14_pass else "Lock check failed",
        ),
        EvalResult(
            id="E1.5_research_run_reconciliation",
            module="01_ingestion",
            passed=e15_pass,
            escalate_hitl=not e15_pass,
            metrics={
                "bad_fixture_codes_caught": sorted(codes),
                "clean_fixture_passed": good_res["passed"],
            },
            reason="Tier 1 verifier catches mutation, prose mismatch, stray NAV & stance conflict; passes clean run" if e15_pass else "Verifier self-test failed",
        ),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SOLITON Tier 1 Deterministic Fundamental Run Verifier.")
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--as-of", type=str, default=dt.date.today().isoformat())
    parser.add_argument("--expected-nav-mm", type=float, default=100.0)
    parser.add_argument("--max-spot-age-days", type=int, default=5)
    parser.add_argument("--allow-unlocked-frozen", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    res = verify_run(
        args.run_dir,
        as_of=dt.date.fromisoformat(args.as_of),
        expected_nav_mm=args.expected_nav_mm,
        max_spot_age_days=args.max_spot_age_days,
        require_frozen_locks=not args.allow_unlocked_frozen,
    )
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print("=" * 84)
        print(f"SOLITON MODULE 1B — TIER 1 RUN VERIFIER ({'PASS' if res['passed'] else 'FAIL'})")
        print("=" * 84)
        print(f"  Run dir : {res['run_dir']} | as_of={res['as_of']} | fails={res['fail_count']}")
        for f in res["findings"]:
            print(f"  [{f['severity']}] {f['code']}: {f['detail']}")
        print("  ASSUMPTIONS & SKIPPED CHECKS:")
        for note in res["assumptions_and_skipped_checks"]:
            print(f"    - {note}")
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
