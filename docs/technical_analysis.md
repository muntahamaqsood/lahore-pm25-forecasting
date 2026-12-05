# Lahore PM2.5 Forecasting — Technical analysis

I built this project to see how a forecast holds up when the readings it depends on arrive late or go missing. I started by checking how much data I could actually get from OpenAQ. Once the pipeline was running, I used a simple baseline to check whether Ridge was making better predictions.

## Choosing a sensor

I compared ARC and Barki in Lahore. I wanted enough hourly history to train and test a model, and I also wanted to see a recent reading come through the API before I committed to a sensor. I chose ARC, OpenAQ location `6125629` and PM2.5 sensor `14599816`.

| What I checked | What I found |
|---|---|
| ARC coverage in the initial 90-day archive check | 2,011 of 2,160 hours (93.1%) |
| Barki coverage in the same archive check | 947 of 2,160 hours (43.8%) |
| Apparent 52-hour gap at the end of the ARC archive | All 52 readings were available through the hourly API |
| ARC coverage in the 90-day hourly API check | 2,063 of 2,160 hours (95.5%) |
| ARC coverage in the last 14 days of that API check | 336 of 336 hours (100%) |
| Longest gap in that API check | 26 hours |

I also checked the readings stored in SQLite. From 20 August 2026 at 21:00 UTC through 18 November 2026 at 20:00 UTC, the database contained 2,065 of 2,160 expected hourly readings (95.6% coverage). The longest gap was 26 hours. The SQLite window ended at a different hour from the API check above, which reported 95.5% coverage.

## Collecting readings and catching up

Each reading is identified by the sensor and the UTC time when its measurement hour ended. I store the hourly average OpenAQ provides and skip missing, negative, or non-finite values. SQLite keeps one row per sensor and hour. If OpenAQ revises a reading, I update the stored value and keep a copy of the first value I saw.

My first collector always looked back 24 hours. That worked while the PC was running regularly, but a longer break could leave a gap. I changed the collector to start six hours before the newest stored reading. When the job starts again, it can fetch available readings from the hours it missed. The overlap also gives it a chance to pick up late readings and revisions.

One catch-up run added nine readings:

| Run | Started (UTC) | Status | New rows |
|---:|---|---|---:|
| 13 | 19 November 2026, 19:07:15 | `ok` | 9 |

The `9` is the number of new rows added by that run. A separate database snapshot showed 17 rows labelled `recovered` across all runs at the time.

For the historical backfill, I fetch data in weekly chunks with a one-hour overlap. A regression test checks that the collector keeps every hour at the batch boundaries.

I use these labels to track how readings entered the database:

| Label | Meaning |
|---|---|
| `backfill` | The reading was first saved during a historical import. |
| `live` | A normal run first saw the reading within three hours of the measurement hour ending. |
| `recovered` | A normal run first saw the reading more than three hours after the measurement hour ended. |
| `unknown` | The row was saved before I added source tracking. |

The first-fetch timestamp tells me when my collector saw a reading. OpenAQ may have published it earlier.

| SQLite table | What it stores |
|---|---|
| `hourly_readings` | Measurement time, PM2.5, first recorded value, source label, and first-fetch time |
| `collector_runs` | Run times, status, errors, and counts of fetched, inserted, or revised rows |
| `forecasts` | Model, issue time, input hour and value, target hour, prediction, and actual reading once scored |

For hourly runs, I set up Windows Task Scheduler to load the API key from a Windows user environment variable. That lets the task run with the key even when my terminal is closed. I also tried an invalid key to check that the collector logged the failed request. A subsequent run succeeded after I restored the key.

## How the forecasts work

Both forecasts target the hour ending three hours after the latest input hour. For example, if the latest available reading is for 4:00 p.m., the target is 7:00 p.m. If the job gets that reading and issues the forecast at 4:16 p.m., the forecast gives 2 hours and 44 minutes of lead time.

- **Persistence** uses the latest reading as its guess for the target hour. I use it as the simple baseline.
- **Ridge v1** uses the latest reading, the readings from one and two hours earlier, and sine and cosine features for the input hour in Pakistan time. It predicts how much PM2.5 will change. I add that change to the latest reading to get the forecast.

Training and live forecasting use the same function to build the model inputs. In the historical test, I skip examples with a missing input or target reading. In a live run, I skip forecasting if the newest reading is more than two hours old. If the newest reading is fresh but one of the earlier readings is missing, the pipeline can still save persistence. Rerunning the job keeps the original forecast for a target that's already saved.

I used a chronological split and fixed Ridge's regularisation setting at `alpha=1.0`. There were 1,599 training examples and 402 test examples. I removed five examples at the split so the last training target came before the earliest reading used as a test input. The last training target was 1 November 2026 at 13:00 UTC.

After sharing the feature-building code between training and live forecasting, I ran `check_model_parity.py` against the original data. It rebuilt all 1,599 training examples, and the feature means and scales matched those in the saved model to the precision printed by the check.

## Historical results

Mean absolute error (MAE) is the average distance between a forecast and the actual reading. Lower is better.

| Model | MAE on 402 test examples |
|---|---:|
| Persistence | 47.53 µg/m³ |
| Ridge v1 | 45.48 µg/m³ |

Ridge's error was 4.3% lower on this split. I resampled 24-hour blocks of paired errors because errors in neighbouring hours can be related. The 95% block-bootstrap interval for the Ridge-to-persistence MAE ratio was 0.898–1.011. A ratio of 1.0 means equal average error, and the interval includes it. This test leaves it unclear whether Ridge reliably improves on persistence.

The figures come from the original historical test. A fresh rolling backfill can contain different hours or revised readings, so a new test can give different results.

## Live scoring

When both forecasts are available, I save them with the same issue time, input hour, and target hour. Once the target reading arrives, the scorer finds the matching observation and saves it with the forecast.

My first report averaged every scored forecast for each model. The two models could have scores for different hours, so those averages were easy to misread. I added a paired report that compares forecasts only when they share the sensor, input hour, issue time, target hour, and scored observation.

This snapshot shows the first two matched hours I documented on **20 November 2026**. All values are in µg/m³.

| Target hour ending (Pakistan time) | Actual reading | Persistence error | Ridge v1 error |
|---|---:|---:|---:|
| 2:00 a.m. | 276.40 | 15.70 | 41.66 |
| 8:00 a.m. | 348.30 | 56.40 | 109.25 |
| **MAE across these two hours** | | **36.05** | **75.46** |

In a later snapshot, I compared **23 matched forecast pairs**. Persistence had a mean absolute error of **48.17 µg/m³**, compared with **59.19 µg/m³** for Ridge. This sample is too small to tell whether the difference holds across different conditions.

## Dashboard and limitations

I put the latest measurement and the upcoming forecasts at the top of the dashboard. The chart breaks the measured line when an hour is missing. Below the chart, I show each model’s average error and a table of recent forecast pairs with their actual readings and errors once scored. The collector panel shows when collection last succeeded and whether recent readings have gaps. The dashboard reads SQLite in read-only mode.

In one database snapshot, PM2.5 averaged 70.3 µg/m³ through the training cutoff on 1 November 2026 at 13:00 UTC and 188.8 µg/m³ after it. The highest readings were 318.6 and 432.1 µg/m³, respectively. The later period includes hours from the historical test and newer readings. Ridge predicted too low in both early live examples.

The project covers one low-cost sensor in Lahore. Forecast lead time depends on when the sensor's reading becomes available and when the collector picks it up. If my PC is off, a later run can recover available measurements. Any forecasts missed during that time stay missing. This is an experimental dashboard and should not guide health decisions.

[Back to the project overview](../README.md) · [Run locally](setup.md)
