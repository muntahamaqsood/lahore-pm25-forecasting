import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from joblib import load

from forecast_features import HOUR, build_features

PROJECT = Path(__file__).resolve().parent
DATABASE = PROJECT / "air_quality.db"
SENSOR_ID = 14599816
KEY_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def main():
    if not DATABASE.is_file():
        raise SystemExit("air_quality.db is missing. Run the collector first.")

    model = load(PROJECT / "ridge_v1.joblib")

    with closing(sqlite3.connect(DATABASE)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""
            CREATE TABLE IF NOT EXISTS forecasts (
                sensor_id INTEGER NOT NULL,
                model TEXT NOT NULL,
                issued_at_utc TEXT NOT NULL,
                input_hour_utc TEXT NOT NULL,
                input_value REAL NOT NULL,
                target_hour_utc TEXT NOT NULL,
                predicted_pm25 REAL NOT NULL,
                actual_pm25 REAL,
                scored_at_utc TEXT,
                PRIMARY KEY (sensor_id, model, target_hour_utc)
            )
        """)
        rows = db.execute("""
            SELECT hour_end_utc, pm25_ug_m3
            FROM hourly_readings
            WHERE sensor_id = ?
            ORDER BY hour_end_utc DESC
            LIMIT 3
        """, (SENSOR_ID,)).fetchall()

        if not rows:
            print("Skipped: no readings available.")
            return

        input_stamp, latest = rows[0]
        input_hour = datetime.fromisoformat(input_stamp.replace("Z", "+00:00"))
        issued = datetime.now(timezone.utc)

        if not timedelta(0) <= issued - input_hour <= 2 * HOUR:
            print("Skipped: newest reading is outside the two-hour freshness window.")
            return

        target = input_hour + 3 * HOUR
        target_stamp = target.strftime(KEY_FORMAT)
        existing = db.execute("""
            SELECT 1 FROM forecasts
            WHERE sensor_id = ? AND target_hour_utc = ?
              AND model IN ('persistence', 'ridge_v1')
            LIMIT 1
        """, (SENSOR_ID, target_stamp)).fetchone()

        if existing:
            print(f"Skipped: a forecast already exists for {target_stamp}.")
            return

        readings = {
            datetime.fromisoformat(stamp.replace("Z", "+00:00")): value
            for stamp, value in rows
        }
        predictions = [("persistence", latest)]
        features = build_features(input_hour, readings)
        if features is not None:
            change = float(model.predict([features])[0])
            predictions.append(("ridge_v1", latest + change))
        else:
            print("Ridge skipped: an earlier input hour is missing.")

        issue_stamp = issued.isoformat(timespec="seconds")
        db.executemany("""
            INSERT INTO forecasts (
                sensor_id, model, issued_at_utc, input_hour_utc,
                input_value, target_hour_utc, predicted_pm25
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, [
            (SENSOR_ID, name, issue_stamp, input_stamp, latest, target_stamp, value)
            for name, value in predictions
        ])

    for name, value in predictions:
        print(f"Saved {name}: {value:.2f} ug/m3 for hour ending {target_stamp}")


if __name__ == "__main__":
    main()