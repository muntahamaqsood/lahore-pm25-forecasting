import math
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch

import collect_hourly as collector
import forecast_pair as issuer
import score_forecasts as scorer


class PipelineTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "air_quality.db"
        self.db = sqlite3.connect(self.path)
        self.addCleanup(self.db.close)
        self.now = datetime(2026, 11, 20, 2, 30, tzinfo=timezone.utc)
        self.hour = self.now.replace(minute=0)
        for module in (collector, issuer, scorer):
            patcher = patch.object(module, "DATABASE", self.path)
            patcher.start()
            self.addCleanup(patcher.stop)
        collector.prepare(self.db)
        self.db.commit()

    def add_reading(self, hour, value):
        self.db.execute("""
            INSERT INTO hourly_readings
              (sensor_id, hour_end_utc, pm25_ug_m3, first_fetched_at_utc)
            VALUES (?, ?, ?, ?)
        """, (issuer.SENSOR_ID, hour.strftime(issuer.KEY_FORMAT), value,
              self.now.isoformat()))
        self.db.commit()

    def issue(self, model):
        with patch.object(issuer, "load", return_value=model), patch.object(issuer, "datetime") as clock:
            clock.now.return_value = self.now
            clock.fromisoformat.side_effect = datetime.fromisoformat
            issuer.main()

    def test_stale_reading_creates_no_forecast(self):
        self.add_reading(self.hour - timedelta(hours=3), 100)
        model = Mock()
        self.issue(model)
        model.predict.assert_not_called()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM forecasts").fetchone()[0], 0)

    def test_pair_is_idempotent_and_both_scores_are_saved(self):
        for lag, value in enumerate((100, 90, 80)):
            self.add_reading(self.hour - timedelta(hours=lag), value)
        model = Mock()
        model.predict.return_value = [12]
        self.issue(model)
        self.issue(model)
        angle = 2 * math.pi * 7 / 24
        model.predict.assert_called_once_with([[100, 90, 80, math.sin(angle), math.cos(angle)]])
        rows = self.db.execute("""
            SELECT model, issued_at_utc, target_hour_utc, predicted_pm25
            FROM forecasts ORDER BY model
        """).fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0][1:3], rows[1][1:3])
        self.assertEqual([row[3] for row in rows], [100, 112])
        self.add_reading(self.hour + timedelta(hours=3), 120)
        with patch.object(scorer, "datetime") as clock:
            clock.now.return_value = self.now + timedelta(hours=4)
            scorer.main()
        scores = self.db.execute("""
            SELECT actual_pm25, ABS(predicted_pm25 - actual_pm25)
            FROM forecasts ORDER BY model
        """).fetchall()
        self.assertEqual(scores, [(120, 20), (120, 8)])

    def test_missing_lag_only_saves_persistence(self):
        self.add_reading(self.hour, 100)
        self.add_reading(self.hour - timedelta(hours=2), 80)
        model = Mock()
        self.issue(model)
        model.predict.assert_not_called()
        self.assertEqual(
            self.db.execute("SELECT model FROM forecasts").fetchall(),
            [("persistence",)],
        )

    def test_collector_recovers_a_gap_and_does_not_duplicate_hours(self):
        old = self.hour - timedelta(hours=30)
        recovered = old + timedelta(hours=1)
        self.add_reading(old, 100)
        data = {old: 100, recovered: 110, self.hour: 120}
        def fake_fetch(start, end, key):
            return {hour: value for hour, value in data.items() if start < hour <= end}

        with patch.object(collector, "utc_now", return_value=self.now), \
             patch.object(collector, "fetch_rows", side_effect=fake_fetch), \
             patch.dict("os.environ", {"OPENAQ_API_KEY": "test-key"}), \
             patch("sys.argv", ["collect_hourly.py"]):
            collector.main()
            collector.main()

        self.assertEqual(self.db.execute("""
            SELECT source FROM hourly_readings ORDER BY hour_end_utc
        """).fetchall(), [("unknown",), ("recovered",), ("live",)])
        self.assertEqual(self.db.execute("""
            SELECT rows_new FROM collector_runs ORDER BY run_id
        """).fetchall(), [(2,), (0,)])


if __name__ == "__main__":
    unittest.main()
