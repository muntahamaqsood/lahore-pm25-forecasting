import math
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from forecast_features import HOUR, build_features

SENSOR_ID = 14599816
DATABASE = Path(__file__).with_name("air_quality.db")


# Read the historical hourly PM2.5 values for ARC, Lahore.
with closing(sqlite3.connect(DATABASE.resolve().as_uri() + "?mode=ro", uri=True)) as db:
    rows = db.execute(
        """
        SELECT hour_end_utc, pm25_ug_m3
        FROM hourly_readings
        WHERE sensor_id = ?
        """,
        (SENSOR_ID,),
    ).fetchall()

readings = {
    datetime.fromisoformat(timestamp.replace("Z", "+00:00")): value
    for timestamp, value in rows
}

# Each example uses three consecutive readings and the actual value at +3 hours.
examples = []
for input_hour in sorted(readings):
    target_hour = input_hour + 3 * HOUR
    features = build_features(input_hour, readings)
    if features is None or target_hour not in readings:
        continue

    latest = features[0]
    actual = readings[target_hour]
    examples.append((input_hour, features, latest, actual))

if len(examples) < 10:
    raise SystemExit("Too few complete examples for a chronological split.")

# Use the newest 20% for testing. Remove training examples whose target
# reaches the first test example's earliest input hour.
split = int(len(examples) * 0.8)
test = examples[split:]
first_test_input = test[0][0] - 2 * HOUR
train = [row for row in examples[:split] if row[0] + 3 * HOUR < first_test_input]

if not train:
    raise SystemExit("No training examples remain after the time gap.")

x_train = np.array([row[1] for row in train])
change_train = np.array([row[3] - row[2] for row in train])

model = make_pipeline(StandardScaler(), Ridge(alpha=1.0))
model.fit(x_train, change_train)

x_test = np.array([row[1] for row in test])
persistence = np.array([row[2] for row in test])
actual = np.array([row[3] for row in test])
regression = persistence + model.predict(x_test)

baseline_error = np.abs(persistence - actual)
model_error = np.abs(regression - actual)
baseline_mae = baseline_error.mean()
model_mae = model_error.mean()

print(f"Complete examples: {len(examples)}")
print(f"Train: {len(train)} | Test: {len(test)} | Purged: {split - len(train)}")
print(f"First test input hour (UTC): {test[0][0].isoformat()}")
print(f"Persistence MAE: {baseline_mae:.2f} ug/m3")
print(f"Ridge MAE:       {model_mae:.2f} ug/m3")
if baseline_mae > 0:
    print(f"MAE ratio (Ridge / persistence): {model_mae / baseline_mae:.3f}")

# Resample paired forecast errors in moving 24-hour blocks.
target_hours = [row[0] + 3 * HOUR for row in test]
offsets = np.array([(hour - target_hours[0]) // HOUR for hour in target_hours])
span = int(offsets[-1]) + 1
block_hours = 24

if span >= 2 * block_hours and baseline_mae > 0:
    block_sums = []
    for start_hour in range(span - block_hours + 1):
        in_block = (offsets >= start_hour) & (offsets < start_hour + block_hours)
        if in_block.any():
            block_sums.append([
                model_error[in_block].sum(),
                baseline_error[in_block].sum(),
            ])

    blocks = np.array(block_sums)
    rng = np.random.default_rng(42)
    draws = rng.integers(
        0, len(blocks), size=(2000, math.ceil(span / block_hours))
    )
    totals = blocks[draws].sum(axis=1)
    valid = totals[:, 1] > 0

    if valid.any():
        ratios = totals[valid, 0] / totals[valid, 1]
        low, high = np.percentile(ratios, [2.5, 97.5])
        print(f"95% block-bootstrap interval for MAE ratio: {low:.3f} to {high:.3f}")
else:
    print("Skipped the interval: test window too short or persistence MAE is zero.")

from joblib import dump

model_path = Path(__file__).with_name("ridge_v1.joblib")
if model_path.exists():
    raise SystemExit("ridge_v1.joblib already exists. Keep the saved version.")

dump(model, model_path)
print(f"Last training target (UTC): {(train[-1][0] + 3 * HOUR).isoformat()}")
print(f"Saved trained model: {model_path}")