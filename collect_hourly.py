"""Hourly PM2.5 collector for one OpenAQ sensor, stored in SQLite.

Normal run  : python .\\collect_hourly.py
Backfill    : python .\\collect_hourly.py --backfill     (90 complete UTC days)

- A normal run starts from the newest stored hour minus a 6-hour overlap, so a
  sleeping computer or an outage is recovered automatically on the next run.
- Every run is written to the collector_runs table (ok, failed or running).
- Rows get a source label: backfill, live, or recovered (first seen more than
  3 hours after the hour ended).
- If OpenAQ later revises an hour, the first value is kept in first_pm25_ug_m3.
"""
import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SENSOR_ID = 14599816
DATABASE = Path(__file__).with_name("air_quality.db")
HOUR = timedelta(hours=1)
OVERLAP = timedelta(hours=6)      # re-fetch recent hours to catch late or revised data
LATE_AFTER = timedelta(hours=3)   # first seen later than this = "recovered"
KEY_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_now():
    return datetime.now(timezone.utc)


def iso(moment):
    return moment.isoformat(timespec="seconds")


def parse(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def fetch_rows(start, end, api_key):
    """One API request. Returns {hour_end (datetime): average PM2.5}."""
    query = urlencode({
        "datetime_from": iso(start),
        "datetime_to": iso(end),
        "limit": 200,
    })
    request = Request(
        f"https://api.openaq.org/v3/sensors/{SENSOR_ID}/hours?{query}",
        headers={"X-API-Key": api_key},
    )
    with urlopen(request, timeout=30) as response:
        records = json.load(response)["results"]

    values = {}
    for record in records:
        average = (record.get("summary") or {}).get("avg")
        if average is None or not isfinite(average) or average < 0:
            continue
        values[parse(record["period"]["datetimeTo"]["utc"])] = average
    return values


def fetch_window(start, end, api_key):
    """Fetch in 7-day batches that overlap by one hour, so no hour is lost."""
    values, cursor = {}, start - HOUR
    while True:
        batch_end = min(cursor + timedelta(days=7), end)
        values.update(fetch_rows(cursor, batch_end, api_key))
        if batch_end >= end:
            break
        cursor = batch_end - HOUR
    return values


def prepare(database):
    database.execute("""
        CREATE TABLE IF NOT EXISTS hourly_readings (
            sensor_id INTEGER NOT NULL,
            hour_end_utc TEXT NOT NULL,
            pm25_ug_m3 REAL NOT NULL,
            first_fetched_at_utc TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'unknown',
            first_pm25_ug_m3 REAL,
            PRIMARY KEY (sensor_id, hour_end_utc)
        )
    """)
    columns = {r[1] for r in database.execute("PRAGMA table_info(hourly_readings)")}
    if "source" not in columns:
        database.execute(
            "ALTER TABLE hourly_readings ADD COLUMN source TEXT NOT NULL DEFAULT 'unknown'")
    if "first_pm25_ug_m3" not in columns:
        database.execute("ALTER TABLE hourly_readings ADD COLUMN first_pm25_ug_m3 REAL")
    database.execute(
        "UPDATE hourly_readings SET first_pm25_ug_m3 = pm25_ug_m3 "
        "WHERE first_pm25_ug_m3 IS NULL")
    database.execute("""
        CREATE TABLE IF NOT EXISTS collector_runs (
            run_id INTEGER PRIMARY KEY AUTOINCREMENT,
            started_utc TEXT NOT NULL,
            finished_utc TEXT,
            mode TEXT NOT NULL,
            window_start_utc TEXT,
            window_end_utc TEXT,
            status TEXT NOT NULL,
            rows_fetched INTEGER,
            rows_new INTEGER,
            rows_changed INTEGER,
            error TEXT
        )
    """)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--backfill", action="store_true")
    args = parser.parse_args()

    api_key = os.getenv("OPENAQ_API_KEY")  # checked inside the run, so a missing key is logged

    started = utc_now()
    mode = "backfill" if args.backfill else "normal"

    with closing(sqlite3.connect(DATABASE)) as database:
        with database:
            prepare(database)
            newest = database.execute(
                "SELECT MAX(hour_end_utc) FROM hourly_readings WHERE sensor_id = ?",
                (SENSOR_ID,),
            ).fetchone()[0]

        if args.backfill:
            end = started.replace(hour=0, minute=0, second=0, microsecond=0)
            start = end - timedelta(days=90)
        else:
            end = started
            start = parse(newest) - OVERLAP if newest else end - timedelta(hours=24)

        with database:
            run_id = database.execute(
                "INSERT INTO collector_runs "
                "(started_utc, mode, window_start_utc, window_end_utc, status) "
                "VALUES (?, ?, ?, ?, 'running')",
                (iso(started), mode, iso(start), iso(end)),
            ).lastrowid

        try:
            if not api_key:
                raise RuntimeError("OPENAQ_API_KEY is not set for this process")
            values = fetch_window(start, end, api_key)
            if args.backfill:
                values = {h: v for h, v in values.items() if start <= h < end}
            fetched_at = utc_now()

            with database:
                existing = dict(database.execute(
                    "SELECT hour_end_utc, pm25_ug_m3 FROM hourly_readings "
                    "WHERE sensor_id = ?", (SENSOR_ID,)))
                new = changed = 0
                for hour, value in sorted(values.items()):
                    key = hour.strftime(KEY_FORMAT)
                    if key not in existing:
                        new += 1
                        if args.backfill:
                            source = "backfill"
                        else:
                            source = "live" if fetched_at - hour <= LATE_AFTER else "recovered"
                        database.execute(
                            "INSERT INTO hourly_readings (sensor_id, hour_end_utc, "
                            "pm25_ug_m3, first_fetched_at_utc, source, first_pm25_ug_m3) "
                            "VALUES (?, ?, ?, ?, ?, ?)",
                            (SENSOR_ID, key, value, iso(fetched_at), source, value))
                    elif abs(existing[key] - value) > 1e-9:
                        changed += 1
                        database.execute(
                            "UPDATE hourly_readings SET pm25_ug_m3 = ? "
                            "WHERE sensor_id = ? AND hour_end_utc = ?",
                            (value, SENSOR_ID, key))
                database.execute(
                    "UPDATE collector_runs SET finished_utc = ?, status = 'ok', "
                    "rows_fetched = ?, rows_new = ?, rows_changed = ? WHERE run_id = ?",
                    (iso(utc_now()), len(values), new, changed, run_id))
        except Exception as error:  # log the failure, then tell the scheduler
            with database:
                database.execute(
                    "UPDATE collector_runs SET finished_utc = ?, status = 'failed', "
                    "error = ? WHERE run_id = ?",
                    (iso(utc_now()), f"{type(error).__name__}: {error}"[:500], run_id))
            print(f"Run {run_id} FAILED and was logged: {error}")
            sys.exit(1)

        total = database.execute("SELECT COUNT(*) FROM hourly_readings").fetchone()[0]

    print(f"Run {run_id} ({mode}) ok. Window {iso(start)} to {iso(end)}")
    print(f"Fetched {len(values)} | new {new} | revised {changed} | total in database {total}")


if __name__ == "__main__":
    main()
