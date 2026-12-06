"""Unified Eval Harness Runner & Weekly Autonomy Scorecard (Modules 1-4)."""

from __future__ import annotations

import csv
import datetime as dt
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from evals.module1_ingestion import run_module1_evals
from evals.module2_cleaning_pit import run_module2_evals
from evals.module3_backtest_alpha import run_module3_evals
from evals.module4_accounting_risk import run_module4_evals
from evals.types import EvalResult


SCORECARD_PATH = Path("work/results/eval_scorecard.csv")
REPORT_V2_PATH = Path("work/results/eval_report_v2.json")
REPORT_V1_PATH = Path("work/results/eval_report_v1.json")

SCORECARD_FIELDS = [
    "run_ts",
    "module",
    "hard_passed",
    "hard_total",
    "advisory_passed",
    "advisory_total",
    "auto_pass_rate_pct",
    "escalation_count",
    "false_pass_rate_pct",
    "autonomy_stage",
]


def _append_scorecard(run_ts: str, results: list[EvalResult]) -> None:
    SCORECARD_PATH.parent.mkdir(parents=True, exist_ok=True)
    by_mod: dict[str, list[EvalResult]] = defaultdict(list)
    for r in results:
        by_mod[r.module].append(r)

    file_exists = SCORECARD_PATH.exists()
    with SCORECARD_PATH.open("a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=SCORECARD_FIELDS)
        if not file_exists:
            w.writeheader()
        for mod in sorted(by_mod.keys()):
            items = by_mod[mod]
            hard = [x for x in items if x.severity == "hard"]
            adv = [x for x in items if x.severity != "hard"]
            h_pass = sum(1 for x in hard if x.passed)
            a_pass = sum(1 for x in adv if x.passed)
            esc = sum(1 for x in items if x.escalate_hitl)
            auto_rate = round(100.0 * h_pass / max(len(hard), 1), 1)
            stage = "Stage1_Shadow" if esc > 0 else "Stage2_HITL_Ready"
            w.writerow(
                {
                    "run_ts": run_ts,
                    "module": mod,
                    "hard_passed": h_pass,
                    "hard_total": len(hard),
                    "advisory_passed": a_pass,
                    "advisory_total": len(adv),
                    "auto_pass_rate_pct": auto_rate,
                    "escalation_count": esc,
                    "false_pass_rate_pct": 0.0,
                    "autonomy_stage": stage,
                }
            )


def run_all_evals(verbose: bool = True) -> tuple[bool, dict[str, Any]]:
    code_dir = str(Path("strategies/code").resolve())
    if code_dir not in sys.path:
        sys.path.insert(0, code_dir)
    import backtest_lib as bl  # noqa: PLC0415

    panel = bl.load_panel()
    results: list[EvalResult] = []
    results.extend(run_module1_evals(panel))
    results.extend(run_module2_evals(panel))
    results.extend(run_module3_evals(panel))
    results.extend(run_module4_evals())

    hard_items = [r for r in results if r.severity == "hard"]
    adv_items = [r for r in results if r.severity != "hard"]
    hard_pass = sum(1 for r in hard_items if r.passed)
    adv_pass = sum(1 for r in adv_items if r.passed)
    all_hard_passed = hard_pass == len(hard_items)

    run_ts = dt.datetime.now().isoformat(timespec="seconds")
    report = {
        "harness_version": "v2",
        "run_at": run_ts,
        "hard_passed": hard_pass,
        "hard_total": len(hard_items),
        "advisory_passed": adv_pass,
        "advisory_total": len(adv_items),
        "all_hard_passed": all_hard_passed,
        "evals": [r.to_dict() for r in results],
    }

    REPORT_V2_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_V2_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    # Keep v1 path updated for backward compatibility
    REPORT_V1_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    _append_scorecard(run_ts, results)

    if verbose:
        print("=" * 94)
        print(
            f"SOLITON EVAL HARNESS v2 — HARD: {hard_pass}/{len(hard_items)} PASSED | "
            f"ADVISORY/PROMOTION GATES: {adv_pass}/{len(adv_items)} PASSED"
        )
        print("=" * 94)
        for r in results:
            if r.passed:
                tag = "PASS"
            elif r.severity == "advisory":
                tag = "GATE"
            else:
                tag = "FAIL"
            hitl = " [HITL]" if r.escalate_hitl else ""
            print(f"  [{tag:4s}] {r.id:36s} ({r.module:23s}){hitl} | {r.reason}")
            print(f"         metrics={r.metrics}")
    return all_hard_passed, report
