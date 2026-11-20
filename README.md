# Lahore PM2.5 Forecasting

An hourly Python pipeline collects PM2.5 measurements from one OpenAQ sensor at ARC, Lahore. It saves two forecasts for the same hour and scores them when the actual reading arrives.

The historical test did not establish a reliable improvement over persistence. The live snapshot below includes one scored pair, which demonstrates scoring and is too small to assess comparative accuracy.

![Terminal output showing two pending forecasts and one scored pair](docs/images/live-results.png)

## Architecture

```mermaid
flowchart LR
    A["OpenAQ collector"] -->|Hourly readings and run logs| B["SQLite"]
    B -->|Recent readings| C["Forecasts"]
    C -->|Saved predictions| B
    B -->|Predictions and actual readings| D["Scoring"]
    D -->|Scored predictions| B
    B --> E["Results view"]
```

Persistence carries forward the latest reading. Ridge estimates the change using the latest three consecutive hourly readings and time of day in Pakistan. When both forecasts are available, the pipeline saves them with the same issue time, input hour, and target hour. The results view compares scored pairs that share the same actual reading.

## Verified behaviour

- Eight automated tests passed on Windows. They cover catch-up after a gap, duplicate prevention, API failures, missing credentials, revised readings, backfill batch boundaries, stale forecast inputs, and paired scoring.
- A deliberate invalid-key test recorded an HTTP 401 in `collector_runs`. The next run succeeded once the key was restored.
- After a missed run, the collector fetches available observations from the gap. On 20 November at 12:07 a.m. PKT, collector run 13 completed successfully and added nine previously missing readings after the PC came back online. A local database snapshot also contained 17 readings labelled `recovered` across runs.
- Readings carry a source label. `backfill` marks historical imports, `live` marks recent arrivals, `recovered` marks readings first seen more than three hours after the measurement, and `unknown` marks older rows saved before source tracking was added.
- The saved Ridge model loaded successfully in Python 3.13.17. Its scaler statistics matched those rebuilt from 1,599 training examples to the precision shown by the parity check.

## Results

### Historical evaluation

The reported run used 1,599 training examples and 402 test examples in chronological order. Five examples were removed at the split so training targets preceded all test inputs. The latest training target was **1 November 2026 at 13:00 UTC**.

| Model | Test MAE |
|---|---:|
| Persistence | 47.53 µg/m³ |
| Ridge v1 | 45.48 µg/m³ |

The **95% paired block-bootstrap interval** for the MAE ratio was **0.898–1.011** using 24-hour blocks. Ridge had 4.3% lower average error on this split, with uncertainty that includes parity. A later backfill uses a rolling window and can produce different results.

### Live scoring example

Both forecasts were issued at **12:07 a.m. PKT on 20 November 2026**, about **1 hour 52 minutes** before the target hour ended at **2:00 a.m. PKT**. The actual reading was **276.40 µg/m³**.

| Model | Prediction | Absolute error |
|---|---:|---:|
| Persistence | 260.70 µg/m³ | 15.70 µg/m³ |
| Ridge v1 | 234.74 µg/m³ | 41.66 µg/m³ |

The same screenshot shows pending pairs for 8:00 and 9:00 a.m. PKT. Their actual readings had yet to be saved at capture time.

## Limitations

- This is an experimental forecast for one low-cost sensor. It should not guide health decisions.
- Stored PM2.5 readings averaged 70.3 µg/m³ through the training cutoff and 188.8 µg/m³ after it in the 20 November snapshot. The later group overlaps the held-out test period and includes newer observations. The maximum rose from 318.6 to 432.1 µg/m³. These statistics describe all stored readings in each period. The shift in levels may affect live model performance.
- The target is three hours after the latest input hour. Publication and collection delays shorten the lead time from forecast issue. The example above had a lead time of about two hours.
- Hourly collection depends on the Windows PC being available. A later run can fetch missed readings, but missed forecasts cannot be issued retroactively. A successful run can skip forecasting when the input is stale or the target already exists.

## Run it on Windows

The commands below were prepared for Command Prompt and Python 3.13. The project's virtual environment was verified on **Python 3.13.17**.

```cmd
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
set "OPENAQ_API_KEY=YOUR_OPENAQ_API_KEY"
```

Use your own [OpenAQ API key](https://explore.openaq.org/register) and keep it out of Git.

The release includes `ridge_v1.joblib`, trained through the cutoff above. Backfill the local database, run the live pipeline, then display recent forecasts.

```cmd
.venv\Scripts\python.exe collect_hourly.py --backfill
run_live.cmd
.venv\Scripts\python.exe show_results.py
```

An initial run can save a forecast if the newest reading is at most two hours old. Ridge also needs the two preceding hours. Run the pipeline again after the observation is available to score that forecast.

`train_model.py` can run a new backtest on your local readings. It protects the existing model file from being overwritten.

Run the automated tests without an API key or live database.

```cmd
.venv\Scripts\python.exe -m unittest -v test_pipeline test_collector_extra
```

Data source: [ARC, Lahore on OpenAQ](https://explore.openaq.org/locations/6125629), owned by The Urban Unit and provided by AirGradient under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
