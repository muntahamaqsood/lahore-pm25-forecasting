"""Check that the SAVED Ridge model was trained on the same features the current
code builds (train/serve parity).

How: the model's StandardScaler remembers the mean and spread of every feature
column it saw in training. We rebuild the training set from air_quality.db with
the current build_features() and compare. A different feature order, lag, or hour
definition (for example UTC instead of Pakistan time) shifts these numbers.

Run from the project folder:
    .venv\\Scripts\\python.exe check_model_parity.py
"""
import argparse
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

import numpy as np
from joblib import load

from forecast_features import HOUR, build_features

SENSOR_ID = 14599816
PROJECT = Path(__file__).resolve().parent
COLUMNS = ["latest", "1 h earlier", "2 h earlier", "sin(hour)", "cos(hour)"]
LAG_TOLERANCE = 0.05      # ug/m3: allows tiny later revisions of old readings
TRIG_TOLERANCE = 1e-6


def parse(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--first-test-input", default="2026-11-01T16:00:00Z",
                        help="first test input hour printed by train_model.py")
    parser.add_argument("--expected-train", type=int, default=1599,
                        help="the 'Train:' count printed by train_model.py")
    args = parser.parse_args()

    model = load(PROJECT / "ridge_v1.joblib")
    scaler = model[0]

    database = PROJECT / "air_quality.db"
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute(
            "SELECT hour_end_utc, pm25_ug_m3 FROM hourly_readings WHERE sensor_id = ?",
            (SENSOR_ID,)).fetchall()
    readings = {parse(stamp): value for stamp, value in rows}

    # Same rule as train_model.py: a training target must end before the first
    # test example's earliest input hour.
    cutoff = parse(args.first_test_input) - 2 * HOUR
    features = []
    for hour in sorted(readings):
        if hour + 3 * HOUR >= cutoff:
            continue
        row = build_features(hour, readings)
        if row is not None and hour + 3 * HOUR in readings:
            features.append(row)
    x = np.array(features)

    print(f"Rebuilt training examples: {len(x)} (train_model.py reported {args.expected_train})")
    mean_gap = np.abs(x.mean(axis=0) - scaler.mean_)
    scale_gap = np.abs(x.std(axis=0) - scaler.scale_)
    print(f"\n{'column':<12}{'saved mean':>12}{'rebuilt mean':>14}{'|diff|':>11}"
          f"{'|scale diff|':>14}")
    for i, name in enumerate(COLUMNS):
        print(f"{name:<12}{scaler.mean_[i]:>12.4f}{x.mean(axis=0)[i]:>14.4f}"
              f"{mean_gap[i]:>11.6f}{scale_gap[i]:>14.6f}")

    lag_ok = bool((mean_gap[:3] < LAG_TOLERANCE).all() and (scale_gap[:3] < LAG_TOLERANCE).all())
    trig_ok = bool((mean_gap[3:] < TRIG_TOLERANCE).all() and (scale_gap[3:] < TRIG_TOLERANCE).all())
    count_ok = len(x) == args.expected_train
    print(f"\n{'PASS' if count_ok else 'FAIL'} | training example count matches")
    print(f"{'PASS' if lag_ok else 'FAIL'} | the three reading columns match")
    print(f"{'PASS' if trig_ok else 'FAIL'} | the hour-of-day columns match")
    if not (count_ok and lag_ok and trig_ok):
        print("\nA FAIL means the saved model may have been trained on different "
              "features than the live code builds. Do not trust live Ridge forecasts "
              "until this is explained.")
        sys.exit(1)


if __name__ == "__main__":
    main()
