"""Extra collector tests (no network, no API key, no real database needed).

Run:  .venv\\Scripts\\python.exe -m unittest -v test_collector_extra
"""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import collect_hourly as collector

HOUR = timedelta(hours=1)


class CollectorExtraTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "air_quality.db"
        patcher = patch.object(collector, "DATABASE", self.path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.now = datetime(2026, 11, 20, 2, 30, tzinfo=timezone.utc)
        self.hour = self.now.replace(minute=0)

    def run_collector(self, fetch, argv=()):
        with patch.object(collector, "utc_now", return_value=self.now), \
             patch.object(collector, "fetch_rows", side_effect=fetch), \
             patch.dict("os.environ", {"OPENAQ_API_KEY": "test-key"}), \
             patch("sys.argv", ["collect_hourly.py", *argv]):
            collector.main()

    def query(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute(sql).fetchall()

    def test_failed_fetch_is_logged_then_next_run_recovers(self):
        data = {self.hour - h * HOUR: 100.0 for h in range(4)}

        def good(start, end, key):
            return {h: v for h, v in data.items() if start < h <= end}

        def bad(start, end, key):
            raise RuntimeError("HTTP Error 503")

        with self.assertRaises(SystemExit) as caught:
            self.run_collector(bad)
        self.assertEqual(caught.exception.code, 1)
        status, error = self.query("SELECT status, error FROM collector_runs")[0]
        self.assertEqual(status, "failed")
        self.assertIn("503", error)
        self.assertEqual(self.query("SELECT COUNT(*) FROM hourly_readings"), [(0,)])

        self.run_collector(good)
        self.assertEqual(self.query("SELECT COUNT(*) FROM hourly_readings"), [(4,)])
        self.assertEqual(
            [r[0] for r in self.query("SELECT status FROM collector_runs ORDER BY run_id")],
            ["failed", "ok"])

    def test_missing_api_key_is_logged_as_a_failed_run(self):
        with patch.object(collector, "utc_now", return_value=self.now), \
             patch.dict("os.environ", {}, clear=True), \
             patch("sys.argv", ["collect_hourly.py"]):
            with self.assertRaises(SystemExit) as caught:
                collector.main()
        self.assertEqual(caught.exception.code, 1)
        status, error = self.query("SELECT status, error FROM collector_runs")[0]
        self.assertEqual(status, "failed")
        self.assertIn("OPENAQ_API_KEY", error)

    def test_revised_reading_keeps_its_first_value(self):
        data = {self.hour: 100.0}

        def fetch(start, end, key):
            return {h: v for h, v in data.items() if start < h <= end}

        self.run_collector(fetch)
        data[self.hour] = 140.0
        self.run_collector(fetch)
        self.assertEqual(
            self.query("SELECT pm25_ug_m3, first_pm25_ug_m3 FROM hourly_readings"),
            [(140.0, 100.0)])
        self.assertEqual(
            self.query("SELECT rows_changed FROM collector_runs ORDER BY run_id")[-1], (1,))

    def test_backfill_loses_no_hour_at_batch_boundaries(self):
        """Regression test: an API that treats both range ends as exclusive used to
        drop one hour at every 7-day batch boundary."""
        end = self.now.replace(hour=0, minute=0)
        start = end - timedelta(days=90)
        everything = {start - 2 * HOUR + i * HOUR: 50.0 for i in range(90 * 24 + 6)}

        def exclusive_api(a, b, key):
            return {h: v for h, v in everything.items() if a < h < b}

        self.run_collector(exclusive_api, ["--backfill"])
        self.assertEqual(self.query("SELECT COUNT(*) FROM hourly_readings"), [(90 * 24,)])


if __name__ == "__main__":
    unittest.main()
