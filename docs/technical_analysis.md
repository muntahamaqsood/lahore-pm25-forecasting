# Lahore PM2.5 Forecasting — Technical analysis

This is where I explain the choices behind the live pipeline, what broke while I was building it, and what I can conclude from the results.

## Sensor selection and coverage

I use OpenAQ location **6125629** and PM2.5 sensor **14599816** at ARC, Lahore. I wanted a single sensor with both enough history to test a forecast and a recent measurement arriving through the API. Comparing coverage upfront also helped me avoid building the pipeline around whichever source returned a single good reading first.

| Check | Result |
|---|---|
| ARC initial archive coverage | 2,011 / 2,160 hours (93.1%) |
| Barki initial archive coverage | 947 / 2,160 hours (43.8%) |
| ARC missing end-of-archive block | All 52 hours found through the hourly API |
| ARC complete 90-day hourly API check | 2,063 / 2,160 hours (95.5%) |
| ARC final 14 days in that API window | 336 / 336 hours |
| ARC longest gap in that API window | 26 hours |

I also checked what actually landed in SQLite. The rolling window ending at the newest stored hour had 2,065 of 2,160 hours (95.6%) and the same 26-hour longest gap. Its window ends at a different hour from the API feasibility check, so the counts need not be identical.

## Collection and recovery

I treat each reading as an hourly observation identified by sensor and the end of its measurement hour in UTC. I read the average from the hourly response and skip missing, negative, or non-finite values. The database key prevents duplicate rows. If OpenAQ changes a value, I retain the first stored value alongside the latest one.

My first collector always looked back 24 hours. That was easy to test, but it could leave holes after longer downtime. I changed normal collection to start six hours before the latest stored hour. Windows can fetch the missed observations when the collector comes back online. In one real catch-up, **run 13 added nine readings**. The local run log showed:

| Run | Started (UTC) | Status | New rows |
|---:|---|---|---:|
| 13 | 19 November 2026, 19:07:15 | `ok` | 9 |

Separately, one database snapshot showed **17 `recovered` readings** across runs. Those numbers answer different questions.

The backfill uses weekly requests with a one-hour overlap so the request boundaries don't drop a reading. Rows first saved in backfill are labelled `backfill`. During normal collection, new rows first seen within three hours are labelled `live`, and later ones are labelled `recovered`. Existing rows without a recorded source use `unknown`. First fetch time records when my collector saw a reading. OpenAQ may have published it earlier.

| Table | What I keep there |
|---|---|
| `hourly_readings` | Measurement time, PM2.5, first recorded value, source, and first fetch time |
| `collector_runs` | Run timing, status, errors, and counts of fetched, inserted, or revised rows |
| `forecasts` | Model name, issue and target times, input hour and value, prediction, and scored actual |

When Task Scheduler first ran the script, it could find Python and the database but couldn't see the API key I had set in my terminal. I changed its action to read the key from my Windows user environment at launch. I also used an intentionally invalid key to check that a failed request was logged and a subsequent valid run succeeded.

## Forecast design

I use the concentration three hours after the latest input hour as the target. Persistence carries the latest reading forward. Ridge sees the latest reading, the readings one and two hours earlier, and sine and cosine features for the input hour in Pakistan time. It estimates the **change** in concentration, which I add to the latest reading to get the forecast.

Training and live forecasting call the same feature builder. For historical evaluation, I skip examples with a missing input or target. For live forecasts, I skip an input more than two hours old. If the latest reading is fresh and an earlier input is missing, the pipeline can save persistence alone. Each predicted hour keeps the original forecast rather than replacing it on a rerun.

I trained Ridge with fixed regularisation (`alpha=1.0`) and used a chronological split. The model trained on **1,599 examples** and tested on **402**. I dropped **five** examples near the boundary so their target readings wouldn't overlap with the hours feeding the test inputs. The last training target was **1 November 2026 at 13:00 UTC**. The parity check rebuilt the 1,599 examples and matched the saved scaler's feature statistics to the precision shown.

## Historical evaluation

| Model | Mean absolute error |
|---|---:|
| Persistence | 47.53 µg/m³ |
| Ridge v1 | 45.48 µg/m³ |

Ridge had 4.3% lower mean absolute error on this test. I resampled **24-hour blocks of paired errors** to account for neighbouring hours being related. The 95% interval for the Ridge-to-persistence MAE ratio was **0.898–1.011**, which includes equal performance. A new training run on a rolling backfill can produce different results.

## Live scoring and what it showed

I save both forecasts with the same issue time and target when both are available. A later scorer joins them to the matching measurement and saves the actual value. My first summary showed averages for different sets of hours, which made them easy to misread. The paired report now requires the same sensor, input hour, issue time, target, and scored actual.

| Target hour ending (PKT) | Actual | Persistence absolute error | Ridge absolute error |
|---|---:|---:|---:|
| 20 November, 2:00 a.m. | 276.40 | 15.70 | 41.66 |
| 20 November, 8:00 a.m. | 348.30 | 56.40 | 109.25 |

Values are in µg/m³. Across these two matched hours, the report showed **36.05** MAE for persistence and **75.46** for Ridge. That is an early snapshot. The paired sample is too small to estimate how either model will perform over a wider range of conditions.

## Dashboard and limitations

The dashboard reads SQLite in read-only mode. I put the latest measured value and the upcoming forecasts at the top. The chart breaks the measured line across missing hours, so a gap doesn't look like a continuous trend. The scoring view shows the actual reading and how far off each prediction was. Collector details sit in an expandable panel for readers who want to inspect the pipeline.

In the dashboard-era database check, stored readings averaged **70.3 µg/m³** through the last training target at **13:00 UTC on 1 November 2026** and **188.8 µg/m³** afterward. The corresponding maxima were **318.6** and **432.1 µg/m³**. The later group overlaps the held-out test period and includes newer observations. These values describe the two stored periods. They show a level shift, but they do not establish why Ridge underpredicted the early live hours.

The system covers one low-cost sensor, and observation delays affect the actual forecast lead time. Collection also depends on the Windows PC being available. I can recover available measurements after downtime, but I cannot issue past forecasts retroactively. The dashboard is experimental and should not guide health decisions.

[Back to the project overview](../README.md) · [Run locally](setup.md)
