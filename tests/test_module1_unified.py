"""Unit tests for Unified Module 1 (Bloomberg Watchdog, SHA-256 Lock, Tier 1 Run Verifier).

Uses Python standard library `unittest` (also runnable directly under `pytest`).
"""

from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.soliton_lock import lock_file, verify_path
from evals.verify_run import verify_run
from strategies.code.run_bloomberg_job import (
    audit_bloomberg_health,
    run_with_bounded_retry,
    scan_log_for_errors,
)


class TestModule1Unified(unittest.TestCase):
    def test_soliton_lock_immutability_and_tamper_detection(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "NAVN_preview_FROZEN_20261207.md"
            f.write_text("# NAVN Frozen Preview\n", encoding="utf-8")

            self.assertFalse(verify_path(f, require_frozen_locks=True)["passed"])

            rec = lock_file(f, locked_by="test")
            self.assertEqual(len(rec["sha256"]), 64)
            self.assertTrue(verify_path(f, require_frozen_locks=True)["passed"])

            with self.assertRaises(FileExistsError):
                lock_file(f, locked_by="test")

            f.write_text("# NAVN Frozen Preview!\n", encoding="utf-8")
            res = verify_path(f, require_frozen_locks=True)
            self.assertFalse(res["passed"])
            self.assertEqual(len(res["mismatches"]), 1)

    def test_verify_run_catches_all_defects_and_passes_clean_run(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bad = Path(td) / "bad"
            (bad / "events").mkdir(parents=True)
            (bad / "research").mkdir(parents=True)
            (bad / "previews/Q3").mkdir(parents=True)
            (bad / "events/TTAN_scorecard.json").write_text(
                json.dumps({"written": "2026-12-04 pass 1A", "score_total": 10.0, "rows": [{"band": "operator ruling: was mixed"}]}),
                encoding="utf-8",
            )
            (bad / "research/TTAN_pass1A.md").write_text("Score is **9.5 of 10**.\nPaper NAV of $1bn.\n", encoding="utf-8")
            (bad / "previews/Q3/prediction_record_draft_v1.json").write_text(json.dumps({"lock": None}), encoding="utf-8")
            (bad / "previews/Q3/a.md").write_text("Stance: Watch. No position before 8 Dec.\n", encoding="utf-8")
            (bad / "previews/Q3/b.md").write_text("Recommend light short via puts or put spread.\n", encoding="utf-8")

            res_bad = verify_run(bad, as_of=dt.date(2026, 12, 5), require_frozen_locks=False)
            codes = {f["code"] for f in res_bad["findings"]}
            self.assertFalse(res_bad["passed"])
            self.assertTrue(
                {
                    "IN_PLACE_SCORECARD_MUTATION",
                    "SCORECARD_PROSE_MISMATCH",
                    "UNLOCKED_PREDICTION_RECORD",
                    "NON_CANONICAL_PAPER_NAV",
                    "PREVIEW_STANCE_CONTRADICTION",
                }.issubset(codes)
            )

            good = Path(td) / "good"
            (good / "events").mkdir(parents=True)
            (good / "research").mkdir(parents=True)
            (good / "events/NAVN_scorecard.json").write_text(json.dumps({"written": "pass 1A", "score_total": 9.5}), encoding="utf-8")
            (good / "research/NAVN_pass1A.md").write_text(
                "Score is **9.5 of 10** on $100mm NAV.\nCapacity check at $1bn NAV shown beside.\n",
                encoding="utf-8",
            )
            res_good = verify_run(good, as_of=dt.date(2026, 12, 5), require_frozen_locks=False)
            self.assertTrue(res_good["passed"])

    def test_bloomberg_watchdog_flags_na_review_errno22_and_missing_igv(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sol = Path(td) / "SOLITON"
            ulogs = sol / "Claude outputs/market_data_refresh/universe_logs"
            ulogs.mkdir(parents=True)
            log_f = ulogs / "universe_20261205_013000.log"
            log_f.write_text(
                "2026-12-05T02:47:42 import: field BEST_EBITDA 1FY: FAILED, 0 values, 2721 blank, last error '#N/A Review'\n"
                "2026-12-05T02:47:43 ERROR OSError [Errno 22] Invalid argument\n",
                encoding="utf-8",
            )
            frozen_dir = sol / "coverage/North America/TTAN/market-data/frozen"
            frozen_dir.mkdir(parents=True)
            (frozen_dir / "TTAN_pull-20261205_abc.json").write_text("{}", encoding="utf-8")

            err_scan = scan_log_for_errors(log_f)
            self.assertEqual(err_scan["error_counts"]["BBG_ZERO_FILL_NA_REVIEW"], 1)
            self.assertEqual(err_scan["error_counts"]["ONEDRIVE_ERRNO22"], 1)

            health = audit_bloomberg_health(sol, as_of=dt.date(2026, 12, 5), tickers_override=["TTAN"])
            self.assertFalse(health["passed"])
            self.assertTrue(health["escalate_hitl"])
            self.assertEqual(health["fresh_count"], 1)
            self.assertNotEqual(health["igv"]["status"], "FRESH")

    def test_bounded_retry_recovers_after_transient_rpc_failure(self) -> None:
        calls = {"n": 0}

        def _flaky_rpc() -> str:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("0x800706BA The RPC server is unavailable")
            return "recovered"

        val, attempts = run_with_bounded_retry(_flaky_rpc, max_attempts=2, base_delay_sec=0.0)
        self.assertEqual(val, "recovered")
        self.assertEqual(attempts, 2)


if __name__ == "__main__":
    unittest.main()
