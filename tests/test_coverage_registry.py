"""Unit tests for the institutional 2,900+ Coverage Registry & Reminder Engine."""

from __future__ import annotations

import csv
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from strategies.code import coverage_registry as reg


class TestCoverageRegistry(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.cov = self.root / "coverage"
        self.cov.mkdir()
        self.db_path = self.root / "registry.sqlite"
        self.as_of = date(2026, 12, 5)

        # Build synthetic region map (2 core names + 5 universe names)
        self.region_map = self.root / "ticker_region_map.csv"
        with self.region_map.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["ticker", "relpath", "status", "region", "country", "company"])
            w.writeheader()
            w.writerow({"ticker": "ACME", "relpath": "North America/ACME", "status": "ok", "region": "North America", "country": "US", "company": "Acme Corp"})
            w.writerow({"ticker": "BETA", "relpath": "North America/BETA", "status": "ok", "region": "North America", "country": "US", "company": "Beta Tech"})
            w.writerow({"ticker": "EURO", "relpath": "Europe/EURO", "status": "ok", "region": "Europe", "country": "DE", "company": "Euro Energy"})
            for i in range(5):
                w.writerow({"ticker": f"UNI{i}", "relpath": f"North America/UNI{i}", "status": "ok", "region": "North America", "country": "US", "company": f"Uni {i}"})

        # Create open_list_json
        self.open_list = self.root / "market_data_open.json"
        self.open_list.write_text(
            json.dumps(
                {
                    "open_for_writes": ["ACME", "BETA", "EURO"],
                    "bloomberg": {
                        "ACME": {"security": "ACME US Equity"},
                        "BETA": {"security": "BETA US Equity"},
                        "EURO": {"security": "EURO GY Equity"},
                    },
                }
            ),
            encoding="utf-8",
        )

        # Create synthetic calendar: ACME prints in 3 days (Dec 8), BETA printed 2 days ago (Dec 3)
        self.cal_md = self.root / "CALENDAR.md"
        self.cal_md.write_text(
            "\n".join(
                [
                    "## Company events before 10 Dec",
                    "| Date | Name | Event | Status |",
                    "|---|---|---|---|",
                    "| Tue 8 Dec, morning | BETA | First Investor Day | confirmed |",
                    "",
                    "## Next print, by name",
                    "| Name | Next print | Status |",
                    "|---|---|---|",
                    "| ACME | Q3 FY27, Tue 8 Dec | announced |",
                    "| BETA | Q3 FY27, Thu 3 Dec | announced |",
                    "| EURO | Q1 FY27, Thu 11 Feb 2027 | confirmed |",
                ]
            ),
            encoding="utf-8",
        )

        # Create ticker dirs
        for rel in ["North America/ACME", "North America/BETA", "Europe/EURO"] + [f"North America/UNI{i}" for i in range(5)]:
            (self.cov / rel / "market-data").mkdir(parents=True)
            (self.cov / rel / "materials" / "sellside").mkdir(parents=True)
            (self.cov / rel / "materials" / "transcripts").mkdir(parents=True)

        # ACME has company.json + Quartr receipt, NO models/ dir
        (self.cov / "North America/ACME/company.json").write_text(json.dumps({"cik": "123456"}), encoding="utf-8")
        (self.cov / "North America/ACME/sourcepack_addendum_receipt_20261112_1000.json").write_text(
            json.dumps({"provider": "Quartr", "quartr_company_id": 9991}), encoding="utf-8"
        )
        # EURO has German filings (non-SEC)
        (self.cov / "Europe/EURO/materials/filings_de").mkdir(parents=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_sync_tiers_and_non_sec(self) -> None:
        conn = reg.connect_db(self.db_path)
        st = reg.sync_from_disk(
            conn,
            coverage_root=self.cov,
            region_map_csv=self.region_map,
            open_list_json=self.open_list,
            calendar_md=self.cal_md,
            as_of=self.as_of,
        )
        self.assertEqual(st["total"], 8)
        # ACME (+3d) and BETA (-2d) auto-promoted to T0_ACTIVE
        self.assertEqual(st["t0"], 2)
        self.assertEqual(st["t1"], 1)  # EURO
        self.assertEqual(st["t2"], 5)  # UNI0..UNI4

        acme = conn.execute("SELECT * FROM securities WHERE ticker='ACME'").fetchone()
        self.assertEqual(acme["cik"], "0000123456")
        self.assertEqual(acme["quartr_company_id"], "9991")
        self.assertEqual(acme["next_earnings_date"], "2026-12-08")

        euro = conn.execute("SELECT * FROM securities WHERE ticker='EURO'").fetchone()
        self.assertEqual(euro["is_sec_filer"], 0)
        euro_sec = conn.execute(
            "SELECT status FROM source_watermarks WHERE ticker='EURO' AND source='sec_filings'"
        ).fetchone()
        self.assertEqual(euro_sec["status"], "na")
        conn.close()

    def test_budgeted_queue_and_atomic_watermark_commit(self) -> None:
        conn = reg.connect_db(self.db_path)
        reg.sync_from_disk(
            conn,
            coverage_root=self.cov,
            region_map_csv=self.region_map,
            open_list_json=self.open_list,
            calendar_md=self.cal_md,
            as_of=self.as_of,
        )
        # Request budget=3 for bbg_consensus -> T0 (ACME, BETA) + T1 (EURO) come before T2
        batch = reg.next_batch(conn, source="bbg_consensus", limit=3, as_of=self.as_of)
        self.assertEqual([b["ticker"] for b in batch], ["BETA", "ACME", "EURO"])

        # Mark BETA & ACME pulled today -> next batch skips them cleanly
        reg.record_pull(conn, ticker="BETA", source="bbg_consensus", pulled_at="2026-12-05", as_of=self.as_of)
        reg.record_pull(conn, ticker="ACME", source="bbg_consensus", pulled_at="2026-12-05", as_of=self.as_of)

        batch2 = reg.next_batch(conn, source="bbg_consensus", limit=3, as_of=self.as_of)
        self.assertEqual(batch2[0]["ticker"], "EURO")
        self.assertEqual(len(batch2), 3)
        self.assertNotIn("BETA", [b["ticker"] for b in batch2])
        self.assertNotIn("ACME", [b["ticker"] for b in batch2])
        conn.close()

    def test_earnings_triggered_alphasense_reminders_clear_on_pull(self) -> None:
        conn = reg.connect_db(self.db_path)
        reg.sync_from_disk(
            conn,
            coverage_root=self.cov,
            region_map_csv=self.region_map,
            open_list_json=self.open_list,
            calendar_md=self.cal_md,
            as_of=self.as_of,
        )
        rems = reg.generate_reminders(conn, as_of=self.as_of)
        kinds = {(r.ticker, r.kind) for r in rems}
        self.assertIn(("ACME", "ALPHASENSE_PRE_PRINT"), kinds)
        self.assertIn(("ACME", "MODEL_MISSING"), kinds)
        self.assertIn(("BETA", "ALPHASENSE_POST_PRINT"), kinds)
        self.assertIn(("BETA", "QUARTR_POST_PRINT"), kinds)
        self.assertIn(("BETA", "EVENT_FOLLOWUP"), kinds)

        # Once Kelvin files AlphaSense pack for ACME & BETA on Dec 5, both AlphaSense reminders clear!
        reg.record_pull(conn, ticker="ACME", source="sellside", pulled_at="2026-12-05", as_of=self.as_of)
        reg.record_pull(conn, ticker="BETA", source="sellside", pulled_at="2026-12-05", as_of=self.as_of)
        rems_after = reg.generate_reminders(conn, as_of=self.as_of)
        kinds_after = {(r.ticker, r.kind) for r in rems_after}
        self.assertNotIn(("ACME", "ALPHASENSE_PRE_PRINT"), kinds_after)
        self.assertNotIn(("BETA", "ALPHASENSE_POST_PRINT"), kinds_after)
        conn.close()

    def test_export_raj_master(self) -> None:
        conn = reg.connect_db(self.db_path)
        reg.sync_from_disk(
            conn,
            coverage_root=self.cov,
            region_map_csv=self.region_map,
            open_list_json=self.open_list,
            calendar_md=self.cal_md,
            as_of=self.as_of,
        )
        out = self.root / "raj_master.csv"
        n = reg.export_raj_master(conn, out)
        self.assertEqual(n, 3)
        with out.open(encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual([r["ticker"] for r in rows], ["ACME", "BETA", "EURO"])
        conn.close()


if __name__ == "__main__":
    unittest.main()
