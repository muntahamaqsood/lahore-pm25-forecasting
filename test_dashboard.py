"""Regression test: the dashboard scoreboard must show each model's OWN average error.

(An earlier version showed the Ridge and baseline averages swapped.)
Skipped automatically if Streamlit is not installed.

Run:  .venv\\Scripts\\python.exe -m unittest -v test_dashboard
"""
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:  # pragma: no cover
    AppTest = None

HOUR = timedelta(hours=1)
KEY_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@unittest.skipIf(AppTest is None, "streamlit is not installed")
class DashboardScoreboardTest(unittest.TestCase):
    def test_scoreboard_shows_each_models_own_average(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        shutil.copy(Path(__file__).with_name("dashboard.py"), folder / "dashboard.py")

        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        with closing(sqlite3.connect(folder / "air_quality.db")) as db:
            db.execute("""CREATE TABLE hourly_readings (
                sensor_id INTEGER, hour_end_utc TEXT, pm25_ug_m3 REAL,
                first_fetched_at_utc TEXT, source TEXT, first_pm25_ug_m3 REAL)""")
            for i in range(1, 49):
                db.execute("INSERT INTO hourly_readings VALUES (14599816, ?, 100, 'x', 'live', 100)",
                           ((now - i * HOUR).strftime(KEY_FORMAT),))
            db.execute("""CREATE TABLE forecasts (
                sensor_id INTEGER, model TEXT, issued_at_utc TEXT, input_hour_utc TEXT,
                input_value REAL, target_hour_utc TEXT, predicted_pm25 REAL,
                actual_pm25 REAL, scored_at_utc TEXT)""")
            # (ridge forecast, baseline forecast, actual): Ridge errors 100 and 10,
            # baseline errors 50 and 20  ->  Ridge average 55.0, baseline average 35.0
            for i, (ridge, baseline, actual) in enumerate([(100, 150, 200), (190, 180, 200)]):
                target = (now - (10 + i) * HOUR).strftime(KEY_FORMAT)
                inp = (now - (13 + i) * HOUR).strftime(KEY_FORMAT)
                issued = (now - (13 + i) * HOUR + 13 * timedelta(minutes=1)).isoformat()
                for model, prediction in (("ridge_v1", ridge), ("persistence", baseline)):
                    db.execute("INSERT INTO forecasts VALUES (14599816, ?, ?, ?, 0, ?, ?, ?, 'x')",
                               (model, issued, inp, target, prediction, actual))
            db.commit()

        app = AppTest.from_file(str(folder / "dashboard.py"), default_timeout=60).run()
        self.assertFalse(app.exception)
        metrics = {m.label: m.value for m in app.metric}
        self.assertEqual(metrics["Forecast pairs checked"], "2")
        self.assertEqual(metrics["Ridge average error"], "55.0 µg/m³")
        self.assertEqual(metrics["Baseline average error"], "35.0 µg/m³")


if __name__ == "__main__":
    unittest.main()
