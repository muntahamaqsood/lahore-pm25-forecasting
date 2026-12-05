"""Show the latest persistence and Ridge forecast pairs in Pakistan time.

Run from the project folder: python show_results.py

A pair shares the same sensor, input hour, target hour, and issue time.
This script reads the database without changing it.
"""
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

PKT = timezone(timedelta(hours=5))
DATABASE = Path(__file__).resolve().with_name("air_quality.db")
SENSOR_ID = 14599816
BASE, MODEL = "persistence", "ridge_v1"
TRAIN_END = "2026-11-01T13:00:00Z"   # last training target for the reported model


def local_time(stamp):
    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return moment.astimezone(PKT).strftime("%d %b %Y %I:%M %p")


def main():
    if not DATABASE.is_file():
        sys.exit("air_quality.db is missing.")
    with closing(sqlite3.connect(DATABASE.as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'forecasts'"
        ).fetchone():
            print("No forecasts have been saved yet. Run run_live.cmd again after a fresh reading arrives.")
            return

        pairs = db.execute("""
            SELECT p.target_hour_utc, p.issued_at_utc, r.issued_at_utc,
                   p.predicted_pm25, r.predicted_pm25, p.actual_pm25, r.actual_pm25
            FROM forecasts AS p
            JOIN forecasts AS r
              ON p.sensor_id = r.sensor_id
             AND p.target_hour_utc = r.target_hour_utc
             AND p.input_hour_utc = r.input_hour_utc
             AND p.issued_at_utc = r.issued_at_utc
            WHERE p.model = ? AND r.model = ?
            ORDER BY p.target_hour_utc DESC
            LIMIT 5
        """, (BASE, MODEL)).fetchall()
        summary = db.execute("""
            SELECT COUNT(*), AVG(ABS(p.predicted_pm25 - p.actual_pm25)),
                   AVG(ABS(r.predicted_pm25 - r.actual_pm25))
            FROM forecasts AS p
            JOIN forecasts AS r
              ON p.sensor_id = r.sensor_id
             AND p.target_hour_utc = r.target_hour_utc
             AND p.input_hour_utc = r.input_hour_utc
             AND p.issued_at_utc = r.issued_at_utc
            WHERE p.model = ? AND r.model = ?
              AND p.actual_pm25 IS NOT NULL AND p.actual_pm25 = r.actual_pm25
        """, (BASE, MODEL)).fetchone()
        levels = db.execute("""
            SELECT CASE WHEN hour_end_utc <= ? THEN 'through training cutoff'
                        ELSE 'after training cutoff' END AS part,
                   COUNT(*), AVG(pm25_ug_m3), MAX(pm25_ug_m3)
            FROM hourly_readings WHERE sensor_id = ? GROUP BY 1 ORDER BY 1 DESC
        """, (TRAIN_END, SENSOR_ID)).fetchall()

    print("Lahore PM2.5 | Latest paired forecasts | Pakistan time | ug/m3")
    if not pairs:
        print("No paired forecasts saved yet.")
    for target, issued_p, issued_r, pred_p, pred_r, act_p, act_r in pairs:
        print(f"\nTarget: {local_time(target)}")
        print(f"Issued: persistence {local_time(issued_p)} | ridge {local_time(issued_r)}")
        print(f"Persistence: {pred_p:.2f} | Ridge v1: {pred_r:.2f}")
        if act_p is None or act_r is None:
            print("Waiting for both forecasts to be scored.")
        elif act_p != act_r:
            print("Stored actual values differ. This pair cannot be compared.")
        else:
            print(f"Actual: {act_p:.2f}")
            print(f"Absolute error | Persistence: {abs(pred_p - act_p):.2f}"
                  f" | Ridge v1: {abs(pred_r - act_p):.2f}")

    count, base_mae, model_mae = summary
    print("\nPaired summary (same hours only)")
    if not count:
        print("No scored pairs yet.")
    else:
        note = "  <- too few hours to compare" if count < 100 else ""
        print(f"n={count} | Persistence MAE {base_mae:.2f} | Ridge v1 MAE {model_mae:.2f}{note}")

    print("\nLevel check (readings, ug/m3):")
    for part, n, avg, peak in levels:
        print(f"  {part}: {n} hours, average {avg:.1f}, maximum {peak:.1f}")


if __name__ == "__main__":
    main()
