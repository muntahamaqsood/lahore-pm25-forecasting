# Lahore PM2.5 Forecasting

Lahore’s smog is one reason I wanted to build this project. I wanted to see whether I could use recent air pollution readings to predict what a sensor in Lahore would report a few hours later, then check how close I was once the actual reading came in.

In my Retail Intelligence project, I worked with a fixed dataset. Here, I built a pipeline that fetches hourly PM2.5 readings for ARC, Lahore, from OpenAQ on a schedule. It makes predictions from the latest available readings and checks earlier predictions when the actual readings arrive. That meant learning to handle late data and catch up after missed runs.

**[Watch the project demo](https://drive.google.com/file/d/1fiTheotP8SihpN32dSvwKb_6NsnrIsn4/view?usp=sharing)**

![Lahore dashboard showing the latest measurement, two upcoming forecasts, and recent readings](docs/images/dashboard-overview.png)

## Why I picked this sensor

I wanted enough hourly readings to train a model and a live feed I could check regularly. I compared ARC and Barki, both in Lahore. In my initial 90-day archive check, ARC had **93.1% hourly coverage**, compared with **43.8%** for Barki. ARC also had a recent reading when I tested the live API.

The ARC archive appeared to be missing its last 52 hours. I checked those hours through OpenAQ’s hourly API and found **all 52 readings**. The API check showed **95.5% coverage** over 90 days, with every hour available in the final 14 days. The longest gap was **26 hours**. That gave me enough data to start with one sensor.

## How it works

```mermaid
flowchart LR
    A["OpenAQ collector"] -->|Readings and run logs| B["SQLite"]
    B -->|Recent readings| C["Forecasts"]
    C -->|Saved predictions| B
    B -->|Predictions and observations| D["Scoring"]
    D -->|Scored forecasts| B
    B --> E["Streamlit dashboard"]
```

I use **persistence** as my baseline. It takes the latest sensor reading and uses it as the guess for the target hour. **Ridge regression** uses the last three hourly readings and the time of day to estimate how much PM2.5 will change.

Both methods target the hour ending three hours after the latest input reading. For example, a **4:00 p.m.** reading is used to predict **7:00 p.m.** If the job picks up that reading at **4:16 p.m.**, the forecast gives **2 hours and 44 minutes** of lead time.

## Things I had to fix

| What I ran into | What I changed |
|---|---|
| My PC was off during scheduled runs. | I made the collector start a few hours before the newest stored reading so it could catch up. One catch-up run added nine readings, and SQLite kept one row per sensor and hour. |
| The hourly job needed a way to load the API key when my terminal was closed. | I set up the task to read the key from my Windows user environment when it starts. The collector logs failed requests so I can see what went wrong. |
| The latest reading could be too old, or one of the previous hours could be missing. | I skip forecasts when the latest reading is more than two hours old. If the latest reading is fresh but Ridge is missing an earlier input, I save the baseline alone. |
| The first report compared models scored on different hours. | I added a paired comparison so both forecasts are checked against the same actual reading for the same target hour. |
| Training and live forecasting needed to build the model inputs the same way. | I moved that logic into one function that both scripts use. |

All nine automated tests passed on my Windows setup. They cover duplicate prevention, API failures, backfill boundaries, stale readings, paired scoring, and the average errors shown on the dashboard.

## What I found

### Historical test

On **402 held-out examples**, Ridge had a mean absolute error of **45.48 µg/m³**, compared with **47.53 µg/m³** for persistence. The 95% block-bootstrap interval for the Ridge-to-persistence error ratio was **0.898–1.011**. The interval includes 1.0, so this test didn’t establish that Ridge reliably improves on the baseline.

### Live results

In a later snapshot of **23 matched forecast pairs**, persistence had a mean absolute error of **48.17 µg/m³**, compared with **59.19 µg/m³** for Ridge. This is an early live comparison.

The screenshot below shows an earlier example from **20 November 2026**. Both forecasts targeted the hour ending at **8:00 a.m. Pakistan time**. The sensor recorded **348.3 µg/m³**. Persistence was off by **56.4 µg/m³**, and Ridge was off by **109.3 µg/m³**.

![Earlier dashboard capture showing one scored forecast pair and the collector status](docs/images/dashboard-scoring.png)

This is an experimental forecast for one low-cost sensor. The readings are useful for exploring the pipeline and should not guide health decisions.

## Documentation

- [Run the live pipeline and dashboard](docs/setup.md)
- [Read the technical analysis, including how PM2.5 levels changed over time](docs/technical_analysis.md)

**Data source** — [ARC, Lahore on OpenAQ](https://explore.openaq.org/locations/6125629), owned by The Urban Unit and provided by AirGradient under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
