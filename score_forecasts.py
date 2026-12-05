"""Score saved forecasts once the target hour's reading has arrived.

Run from the project folder:   python .\\score_forecasts.py

Fills actual_pm25 and scored_at_utc (once; the actual is then frozen) and prints
the mean absolute error per model. Forecasts still waiting for their reading, and
those overdue by more than 3 hours (Overdue), are counted separately so gaps
stay visible.
"""
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

DATABASE = Path(__file__).with_name("air_quality.db")
OVERDUE = timedelta(hours=3)
KEY_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def main():
    if not DATABASE.is_file():
        sys.exit("air_quality.db is missing.")
    now = datetime.now(timezone.utc)

    with closing(sqlite3.connect(DATABASE)) as db, db:
        if not db.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'forecasts'"
        ).fetchone():
            print("No forecasts have been saved yet. Run run_live.cmd again after a fresh reading arrives.")
            return

        newly = db.execute("""
            UPDATE forecasts
            SET actual_pm25 = (SELECT r.pm25_ug_m3 FROM hourly_readings r
                               WHERE r.sensor_id = forecasts.sensor_id
                                 AND r.hour_end_utc = forecasts.target_hour_utc),
                scored_at_utc = ?
            WHERE actual_pm25 IS NULL
              AND EXISTS (SELECT 1 FROM hourly_readings r
                          WHERE r.sensor_id = forecasts.sensor_id
                            AND r.hour_end_utc = forecasts.target_hour_utc)
        """, (now.isoformat(timespec="seconds"),)).rowcount

        cutoff = (now - OVERDUE).strftime(KEY_FORMAT)
        waiting = db.execute(
            "SELECT COUNT(*) FROM forecasts WHERE actual_pm25 IS NULL "
            "AND target_hour_utc > ?", (cutoff,)).fetchone()[0]
        missing = db.execute(
            "SELECT COUNT(*) FROM forecasts WHERE actual_pm25 IS NULL "
            "AND target_hour_utc <= ?", (cutoff,)).fetchone()[0]
        results = db.execute(
            "SELECT model, COUNT(*), AVG(ABS(predicted_pm25 - actual_pm25)) "
            "FROM forecasts WHERE actual_pm25 IS NOT NULL GROUP BY model").fetchall()
        paired = db.execute(
            "SELECT m.model, COUNT(*), "
            "AVG(ABS(p.predicted_pm25 - p.actual_pm25)), "
            "AVG(ABS(m.predicted_pm25 - m.actual_pm25)) "
            "FROM forecasts p JOIN forecasts m "
            "ON p.sensor_id = m.sensor_id AND p.target_hour_utc = m.target_hour_utc "
            "AND p.input_hour_utc = m.input_hour_utc AND p.issued_at_utc = m.issued_at_utc "
            "WHERE p.model = 'persistence' AND m.model <> 'persistence' "
            "AND p.actual_pm25 IS NOT NULL AND m.actual_pm25 IS NOT NULL "
            "AND p.actual_pm25 = m.actual_pm25 GROUP BY m.model").fetchall()

    print(f"Newly scored this run: {newly}")
    print(f"Waiting for the target reading: {waiting} | Overdue (overdue > 3 h): {missing}")
    if not results:
        print("No scored forecasts yet.")
    else:
        print("All scored forecasts per model (may cover DIFFERENT hours; not a fair comparison):")
    for model, count, mae in results:
        print(f"  {model}: {count} scored, MAE {mae:.2f} ug/m3")
    print("Paired comparison (same input hour, target hour, and issue time):")
    if not paired:
        print("  none yet")
    for model, count, base_mae, model_mae in paired:
        note = "" if count >= 100 else "  <- too few hours to compare"
        print(f"  {model} vs persistence, n={count}: persistence MAE {base_mae:.2f}, "
              f"{model} MAE {model_mae:.2f}{note}")


if __name__ == "__main__":
    main()
