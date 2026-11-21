# Lahore PM2.5 Forecasting

Lahore’s smog is one reason I wanted to build this project. I wanted to see whether I could use recent air pollution readings to predict what a sensor in Lahore would report a few hours later, then check how close I was once the actual reading came in.

In my Retail Intelligence project, I worked with a fixed dataset. Here, I built a pipeline that fetches hourly PM2.5 readings for ARC, Lahore, from OpenAQ on a schedule. It makes predictions from the latest available measurements and scores earlier predictions when their actual readings arrive. That meant learning to handle late data and catch up after missed runs.

![Lahore dashboard showing the latest measurement, two upcoming forecasts, and recent readings](docs/images/dashboard-overview.png)

## Why I picked this sensor

I wanted measured PM2.5 with enough history to train a model and a live feed I could check regularly. I compared ARC and Barki, both in Lahore. In my initial archive check, ARC had **93.1% hourly coverage** across 90 days, compared with **43.8%** for Barki. ARC also had a fresh reading when I tested the live API.

The ARC archive ended with an apparent 52-hour gap. I checked the same hours through OpenAQ's hourly API and found **all 52 readings**. The full API check gave **95.5% coverage** over 90 days, **100%** over the final 14 days of that check, and a **26-hour** longest gap. That gave me enough history to start while keeping the project focused on one sensor.

## How it works

```mermaid
flowchart LR
    A["OpenAQ collector"] -->|Readings and run logs| B["SQLite"]
    B -->|Recent readings| C["Forecasts"]
    C -->|Saved predictions| B
    B -->|Predictions and observations| D["Scoring"]
    D -->|Forecast errors| B
    B --> E["Streamlit dashboard"]
```

I used **persistence** as a baseline: it assumes the latest reading stays the same. **Ridge regression** uses the last three hourly readings and the time of day to estimate how much PM2.5 might change. Both predict the hour ending three hours after the latest input reading. The lead time from when the program actually issues the forecast varies with how late that reading arrives.

## Things I had to fix

| What I ran into | What I changed |
|---|---|
| My PC was off during scheduled runs. | I made the collector start from the newest stored hour with an overlap. One catch-up run added **nine missing readings**, and SQLite kept one row per sensor and hour. |
| A scheduled run couldn't see the API key from my terminal. | I made the task load the saved Windows user variable at launch. I also kept failed requests in the run log so I could see what happened. |
| A reading could be old or one of the previous hours could be missing. | I skip forecasts when the latest reading is more than two hours old. If an earlier input is missing, I only save the baseline. |
| The first report compared models scored on different hours. | I added a paired comparison so the models are judged on the same target, issue time, and actual reading. Training and live forecasts now use the same feature-building function. |

Eight automated tests passed on my Windows setup. They cover cases such as duplicate prevention, API errors, backfill boundaries, stale inputs, and paired scoring.

## What I found

On **402 held-out historical examples**, Ridge's mean absolute error was **45.48 µg/m³**, compared with **47.53 µg/m³** for persistence. The 95% block-bootstrap interval for the error ratio was **0.898–1.011**. It includes 1.0, so this test didn't establish that Ridge reliably improves on the baseline.

In the live example shown below, both models predicted the hour ending at **8:00 a.m. PKT on 20 November 2026**. The sensor recorded **348.3 µg/m³**. Ridge was off by **109.3 µg/m³**, and persistence was off by **56.4 µg/m³**. The baseline was closer on both scored live pairs in this snapshot (n = 2). Its mean absolute error was **36.05 µg/m³**, compared with **75.46 µg/m³** for Ridge. Two pairs are too few to judge live accuracy.

In the stored-reading snapshot shown in the [technical analysis](docs/technical_analysis.md), average PM2.5 rose from **70.3 µg/m³** through the last training target at **13:00 UTC on 1 November 2026** to **188.8 µg/m³** afterward. The later group includes test-period and newer readings. That shift is worth watching as more live forecasts are scored.

![Dashboard showing the actual reading, both forecast errors, and collector status](docs/images/dashboard-scoring.png)

This is an experimental forecast for one low-cost sensor. The readings are useful for exploring the pipeline and should not guide health decisions.

## Documentation

- [Run the live pipeline and dashboard](docs/setup.md)
- [Read the technical analysis](docs/technical_analysis.md)

**Data source:** [ARC, Lahore on OpenAQ](https://explore.openaq.org/locations/6125629), owned by The Urban Unit and provided by AirGradient under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
