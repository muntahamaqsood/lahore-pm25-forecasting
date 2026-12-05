# Run Lahore PM2.5 Forecasting locally

These steps show how to collect your first readings, run a forecast, and open the dashboard. Run the commands one line at a time in **Windows Command Prompt**, from the project folder.

## 1. Set up Python

I used **Python 3.13.17** for this project. You'll need Python 3.13 and an [OpenAQ API key](https://explore.openaq.org/register) to collect live readings.

```cmd
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

These commands use Python from the virtual environment directly, so you can skip the activation step.

In the same Command Prompt, replace `YOUR_OPENAQ_API_KEY` with your own key and run:

```cmd
set "OPENAQ_API_KEY=YOUR_OPENAQ_API_KEY"
```

Keep the key out of Git. If you open a new Command Prompt to run the collector, set the key again in that window.

## 2. Create the database and run the pipeline

On a fresh setup, run the backfill once. It creates `air_quality.db` and loads the available hourly readings from the last 90 complete UTC days.

```cmd
.venv\Scripts\python.exe collect_hourly.py --backfill
```

Then run the live pipeline:

```cmd
run_live.cmd
```

This collects recent readings, saves forecasts for the next eligible hour, and checks earlier forecasts whose actual readings have arrived. The repository includes `ridge_v1.joblib`, the trained model the live pipeline uses.

A run can finish without saving a new forecast if the latest reading is too old or the forecast for that target hour is already saved. Ridge also needs the two hours immediately before the latest reading. If either is missing, the pipeline can still save the simple baseline, which uses the latest reading as its guess.

You can go straight to the dashboard. If you'd rather see the saved forecasts and scores in Command Prompt, run:

```cmd
.venv\Scripts\python.exe show_results.py
```

## 3. Open the dashboard

From the project folder, install Streamlit and start the dashboard:

```cmd
.venv\Scripts\python.exe -m pip install "streamlit==1.67.0"
.venv\Scripts\python.exe -m streamlit run dashboard.py
```

If the browser doesn't open automatically, open the local URL printed in Command Prompt.

The dashboard reads what's already saved in `air_quality.db`. After a manual or scheduled run finishes, click **Refresh data** to see the latest readings and forecasts. You can view saved results without an OpenAQ key.

If a forecast is waiting to be scored, check again after a later run collects its actual reading. That run will calculate how far off each forecast was. You can trigger the pipeline yourself with `run_live.cmd` or let the scheduled job handle it.

Press **Ctrl+C** in the dashboard terminal to stop it.

## 4. Run the tests

```cmd
.venv\Scripts\python.exe -m unittest discover -v
```

With Streamlit installed in Step 3, this command runs all nine tests, including the dashboard scoreboard test. The tests use temporary SQLite databases and simulated readings, so you can run them without an OpenAQ API key.

**Optional developer check.** I used `check_model_parity.py` to check whether the saved Ridge model's training feature statistics match those rebuilt by the current code. This check uses the original training database snapshot. A fresh backfill can contain different hours or revised values, so it may give different results. You can skip this check when setting up the live demo.

## 5. Keep it running hourly

I used Windows Task Scheduler to run collection, forecasting, and scoring once an hour on my PC. My task starts in the project folder, uses the project's virtual environment, and loads `OPENAQ_API_KEY` from a Windows user environment variable.

Once the hourly task is working, you can leave it to collect and score forecasts. To see the results, open the dashboard and click **Refresh data**.

If the PC is off during a scheduled run, a later run can collect available readings from the missed hours. The forecast history will still show gaps for any forecasts that weren't issued at the time.

### If something looks wrong

- **The collector says the OpenAQ key is missing.** For a manual run, set `OPENAQ_API_KEY` in the same Command Prompt that runs `run_live.cmd`. For an hourly run, check that the scheduled task loads the Windows user variable.
- **The run finished without saving a new forecast.** Check the time of the latest sensor reading. It may be too old to use, or the forecast for that target hour may already be saved.
- **The dashboard is empty.** On a fresh setup, let the backfill finish and check that `air_quality.db` is in the same folder as `dashboard.py`.
- **Ridge reports a missing model file.** Check that `ridge_v1.joblib` is in the same folder as `forecast_pair.py`.

[Back to the project overview](../README.md) · [Technical analysis](technical_analysis.md)