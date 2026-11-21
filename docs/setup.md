# Run Lahore PM2.5 Forecasting locally

These steps take you from a fresh copy of the project to a live forecast and the dashboard. Run the commands one line at a time in **Windows Command Prompt**, from the project folder.

## 1. Set up Python

I used Python **3.13.17** in the project environment. You'll need Python 3.13 and your own [OpenAQ API key](https://explore.openaq.org/register) for live collection.

```cmd
py -3.13 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

I call the virtual environment's Python directly, so there's no activation step. Set your key in the same Command Prompt before running the collector. Replace the placeholder with your actual key and keep it out of Git.

```cmd
set "OPENAQ_API_KEY=YOUR_OPENAQ_API_KEY"
```

The key set this way is available in that terminal session. Set it again if you open a new one.

## 2. Create the database and run a forecast

Run the backfill once to create `air_quality.db` and load the available readings from the last 90 complete UTC days. The repository includes the frozen `ridge_v1.joblib` model, so the live demo can use it immediately.

```cmd
.venv\Scripts\python.exe collect_hourly.py --backfill
run_live.cmd
.venv\Scripts\python.exe show_results.py
```

`run_live.cmd` collects recent readings, issues forecasts for a new eligible target, and scores earlier forecasts when observations are available. A run can skip forecasting when the latest input is stale or the target already has a forecast. Ridge also needs two consecutive readings before the latest one. In the results view, a pending forecast becomes scored after OpenAQ publishes its target reading and the collector saves it. Run `run_live.cmd` again then to check the error.

## 3. Open the dashboard

Place `dashboard.py` beside `air_quality.db` if it isn't already there. Install Streamlit and start it from the project folder.

```cmd
.venv\Scripts\python.exe -m pip install "streamlit==1.67.0"
.venv\Scripts\python.exe -m streamlit run dashboard.py
```

Open the local URL printed in the terminal if your browser doesn't open automatically. The dashboard reads the local database, so it can display stored results without an API key. Use **Refresh data** after collection to load the newest rows. Press **Ctrl+C** in the dashboard terminal to stop the dashboard.

## 4. Run the tests

```cmd
.venv\Scripts\python.exe -m unittest -v test_pipeline test_collector_extra
```

The eight tests use temporary SQLite databases and simulated inputs. They run without OpenAQ credentials or a live database.

To check the included model against the original training inputs, run `check_model_parity.py` with the project environment and the original database snapshot. A fresh rolling backfill can contain different hours or revisions and produce different statistics.

## 5. Keep it running hourly

I used Windows Task Scheduler on my PC to run collection, forecasting, and scoring once an hour. The scheduled process needs access to the API key, the project folder, and the same Python environment as the model. My task reads the key from a Windows user environment variable when it starts. A later run can recover measurements after the PC has been off. Forecasts that would have been made during that downtime are unavailable.

### If something looks wrong

- **OpenAQ key missing:** Set it again in the same terminal that launches `run_live.cmd`.
- **No upcoming forecast:** Check the latest reading time. OpenAQ may still be publishing the next hour, or that target may already be saved.
- **Dashboard has no data:** Check that `dashboard.py` and `air_quality.db` are in the same folder and that the collector has finished.
- **Model file missing:** Check that `ridge_v1.joblib` is present beside `forecast_pair.py`. The live demo uses that saved model.

[Back to the project overview](../README.md) · [Technical analysis](technical_analysis.md)
