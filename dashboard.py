"""Read-only dashboard for the Lahore PM2.5 forecasting project.

Reads air_quality.db (never writes). Layout:
  1. Latest collected reading and the newest forecast, with how it was made.
  2. Chart: recent measurements and paired forecasts plotted at their target hours.
  3. Scoreboard and a forecast table: made at, target hour, prediction, actual, error, status.
  4. Pipeline health: how many hours actually had a run and a forecast.
"""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

DATABASE = Path(__file__).resolve().with_name("air_quality.db")
SENSOR = 14599816
PKT = timezone(timedelta(hours=5))
HOUR = timedelta(hours=1)
LEDGER_ROWS = 12

st.set_page_config(page_title="Lahore Air Monitor", page_icon="🌫️", layout="wide")
st.markdown("""
<style>
.block-container {max-width: 1120px; padding-top: 2.5rem;}
.eyebrow {font: 700 .75rem system-ui; letter-spacing: .16em; color: #368b82;}
[data-testid="stMetric"] {
    border: 1px solid rgba(90,130,135,.28); border-radius: 14px;
    padding: 1rem; background: rgba(90,130,135,.06);
}
</style>
""", unsafe_allow_html=True)


def parse(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def local_time(stamp):
    return parse(stamp).astimezone(PKT).strftime("%d %b, %I:%M %p")


def value(number):
    return f"{number:.1f} µg/m³"


PAIR_JOIN = """
    FROM forecasts p
    JOIN forecasts r
      ON p.sensor_id = r.sensor_id
     AND p.target_hour_utc = r.target_hour_utc
     AND p.input_hour_utc = r.input_hour_utc
     AND p.issued_at_utc = r.issued_at_utc
    WHERE p.sensor_id = ? AND p.model = 'persistence' AND r.model = 'ridge_v1'
"""


@st.cache_data(ttl=60, show_spinner=False)
def load_data(uri):
    now = datetime.now(timezone.utc)
    day_ago = (now - timedelta(hours=24)).isoformat()
    with closing(sqlite3.connect(uri + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
        readings = db.execute("""
            SELECT hour_end_utc, pm25_ug_m3 FROM hourly_readings
            WHERE sensor_id = ? ORDER BY hour_end_utc DESC LIMIT 168
        """, (SENSOR,)).fetchall()

        ledger, summary = [], (0, None, None)
        if "forecasts" in tables:
            ledger = db.execute("""
                SELECT p.target_hour_utc AS target, p.input_hour_utc AS input_hour,
                       r.issued_at_utc AS issued,
                       p.predicted_pm25 AS baseline, r.predicted_pm25 AS ridge,
                       p.actual_pm25 AS p_actual, r.actual_pm25 AS r_actual,
                       (SELECT h.pm25_ug_m3 FROM hourly_readings h
                         WHERE h.sensor_id = p.sensor_id
                           AND h.hour_end_utc = p.target_hour_utc) AS observed
            """ + PAIR_JOIN + " ORDER BY p.target_hour_utc DESC LIMIT 48",
                (SENSOR,)).fetchall()
            summary = tuple(db.execute("""
                SELECT COUNT(*) AS pairs,
                       AVG(ABS(r.predicted_pm25 - r.actual_pm25)) AS ridge_mae,
                       AVG(ABS(p.predicted_pm25 - p.actual_pm25)) AS baseline_mae
            """ + PAIR_JOIN + " AND p.actual_pm25 IS NOT NULL"
                " AND p.actual_pm25 = r.actual_pm25", (SENSOR,)).fetchone())

        health = {"last_ok": None, "run_hours": 0, "failed": 0, "incomplete": 0}
        if "collector_runs" in tables:
            health["last_ok"] = db.execute(
                "SELECT MAX(finished_utc) FROM collector_runs WHERE status = 'ok'"
            ).fetchone()[0]
            health["run_hours"] = db.execute("""
                SELECT COUNT(DISTINCT substr(started_utc, 1, 13)) FROM collector_runs
                WHERE status = 'ok' AND julianday(started_utc) >= julianday(?)
            """, (day_ago,)).fetchone()[0]
            health["failed"] = db.execute("""
                SELECT COUNT(*) FROM collector_runs
                WHERE status = 'failed' AND julianday(started_utc) >= julianday(?)
            """, (day_ago,)).fetchone()[0]
            health["incomplete"] = db.execute("""
                SELECT COUNT(*) FROM collector_runs
                WHERE status = 'running' AND julianday(started_utc) < julianday(?)
            """, ((now - timedelta(minutes=30)).isoformat(),)).fetchone()[0]
        health["recovered"] = db.execute(
            "SELECT COUNT(*) FROM hourly_readings WHERE sensor_id = ? AND source = 'recovered'",
            (SENSOR,)).fetchone()[0]

    rows = []
    for row in ledger:
        item = dict(row)
        same = item["p_actual"] is not None and item["p_actual"] == item["r_actual"]
        item["actual"] = item["p_actual"] if same else None
        rows.append(item)
    return [dict(r) for r in readings], rows, summary, health


def chart(readings, ledger):
    data, previous, segment = [], None, 0
    recent = list(reversed(readings[:48]))
    for row in recent:
        hour = parse(row["hour_end_utc"])
        if previous is not None and hour - previous > HOUR:
            segment += 1
        data.append({"hour": hour.astimezone(PKT).replace(tzinfo=None).isoformat(),
                     "pm25": row["pm25_ug_m3"], "series": "Measured",
                     "segment": segment, "made": ""})
        previous = hour
    first_hour = parse(recent[0]["hour_end_utc"])
    for item in ledger:
        target = parse(item["target"])
        if target < first_hour:
            continue
        stamp = target.astimezone(PKT).replace(tzinfo=None).isoformat()
        made = "made " + local_time(item["issued"])
        data.append({"hour": stamp, "pm25": item["ridge"], "series": "Ridge forecast",
                     "segment": 0, "made": made})
        data.append({"hour": stamp, "pm25": item["baseline"], "series": "Simple baseline",
                     "segment": 0, "made": made})

    base = alt.Chart(alt.Data(values=data)).encode(
        x=alt.X("hour:T", title="Pakistan time (hour ending)"),
        y=alt.Y("pm25:Q", title="PM2.5 (µg/m³)"),
        color=alt.Color(
            "series:N", title=None,
            scale=alt.Scale(domain=["Measured", "Ridge forecast", "Simple baseline"],
                            range=["#208a7c", "#7160c7", "#cc722d"])),
        tooltip=[alt.Tooltip("hour:T", title="Target hour", format="%d %b, %I:%M %p"),
                 alt.Tooltip("series:N", title="Type"),
                 alt.Tooltip("pm25:Q", title="PM2.5 (µg/m³)", format=".1f"),
                 alt.Tooltip("made:N", title="Forecast")])
    line = base.transform_filter("datum.series === 'Measured'").mark_line(
        strokeWidth=3, point=True).encode(detail="segment:N")
    points = base.transform_filter("datum.series !== 'Measured'").mark_point(
        size=70, filled=True, opacity=0.75)
    st.altair_chart((line + points).properties(height=300), width="stretch")


def status_of(item, now):
    target = parse(item["target"])
    if item["actual"] is not None:
        return "Scored"
    if item["observed"] is not None:
        return "Reading available · awaiting scoring"
    if target > now:
        return "Waiting for the target hour"
    if now - target > timedelta(hours=3):
        return "Reading missing"
    return "Waiting for the target reading to be collected"


def ledger_table(ledger, now):
    rows = []
    for item in ledger[:LEDGER_ROWS]:
        actual = item["actual"]
        measured = actual if actual is not None else item["observed"]
        rows.append({
            "Target hour (ending)": local_time(item["target"]),
            "Made at": local_time(item["issued"]),
            "From reading": local_time(item["input_hour"]),
            "Ridge": f"{item['ridge']:.1f}",
            "Baseline": f"{item['baseline']:.1f}",
            "Actual": "—" if measured is None else f"{measured:.1f}",
            "Ridge error": "—" if actual is None else f"{abs(item['ridge'] - actual):.1f}",
            "Baseline error": "—" if actual is None else f"{abs(item['baseline'] - actual):.1f}",
            "Status": status_of(item, now),
        })
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


def main():
    header, action = st.columns([4, 1], vertical_alignment="bottom")
    with header:
        st.markdown('<div class="eyebrow">ARC SENSOR · LAHORE, PAKISTAN</div>', unsafe_allow_html=True)
        st.title("🌫️ Lahore Air Monitor")
        st.caption("Fine-particle (PM2.5) readings and forecasts for one station. All times are PKT, "
                   "and an hour is named by the time it ends.")
    with action:
        if st.button("Refresh data", width="stretch"):
            load_data.clear()

    if not DATABASE.is_file():
        st.info("No database yet. Place this file beside air_quality.db, or run your collector first.")
        return
    try:
        readings, ledger, summary, health = load_data(DATABASE.as_uri())
    except sqlite3.Error as error:
        st.error(f"The database could not be read. Check that collection has run. ({error})")
        return
    if not readings:
        st.info("No readings for the ARC sensor yet.")
        return

    now = datetime.now(timezone.utc)
    latest = readings[0]
    age = max(0, (now - parse(latest["hour_end_utc"])).total_seconds() / 3600)
    upcoming = next((row for row in ledger if parse(row["target"]) > now), None)

    displayed = upcoming or next(iter(ledger), None)
    if displayed:
        target = local_time(displayed["target"])
        issued = local_time(displayed["issued"])
        input_hour = local_time(displayed["input_hour"])
        heading = "Upcoming forecast" if upcoming else "Last saved forecast"
        st.info(
            f"**{heading} for the hour ending {target} PKT.** "
            f"Made {issued} PKT using the reading for the hour ending {input_hour} PKT. "
            f"Find **{target}** in Recent paired forecasts to see its status and errors."
        )
    else:
        st.info("No paired forecast has been saved yet. The Air Quality Collector job "
                "targets the hour ending three hours after the input reading.")

    st.caption("The hourly Air Quality Collector job checks for new readings. "
               "It can score a forecast after it collects the matching target reading. "
               "Refresh data reloads saved results.")

    first, second, third = st.columns(3)
    first.metric("Latest collected reading", value(latest["pm25_ug_m3"]))
    first.caption(f"Hour ending {local_time(latest['hour_end_utc'])} · {age:.1f} hours ago")
    second.metric("Ridge forecast", value(displayed["ridge"]) if displayed else "—")
    third.metric("Simple baseline", value(displayed["baseline"]) if displayed else "—")
    if displayed:
        second.caption(f"For the hour ending {target} PKT.")
        third.caption(f"For the hour ending {target} PKT.")
        if not upcoming:
            second.caption(status_of(displayed, now))
    else:
        second.caption("No paired forecast saved yet.")
    if age > 2:
        st.warning("The latest reading is over two hours old. "
                   "A fresh reading is needed to make a new forecast.")

    st.subheader("Recent readings and forecasts")
    chart(readings, ledger)
    st.caption("Each dot is a forecast drawn at the hour it was predicting, so you can compare it "
               "with the measured line. Gaps in the line are missing readings.")

    st.subheader("How close have the forecasts been?")
    pairs, ridge_mae, base_mae = summary
    a, b, c = st.columns(3)
    a.metric("Forecast pairs checked", f"{pairs}")
    b.metric("Ridge average error", value(ridge_mae) if pairs else "—")
    c.metric("Baseline average error", value(base_mae) if pairs else "—")
    if pairs:
        pair_label = "pair" if pairs == 1 else "pairs"
        st.caption(f"Results so far, based on {pairs} scored forecast {pair_label}.")
    if ledger:
        st.markdown("**Recent paired forecasts**")
        ledger_table(ledger, now)
        st.caption("Error = how far the forecast was from the actual reading, in µg/m³. Both models are "
                   "compared with the same reading. This table shows hours with both a Ridge and a baseline forecast.")
    else:
        st.caption("No forecasts saved yet.")

    st.subheader("Is the pipeline keeping up?")
    covered = len({row["target"] for row in ledger
                   if now - timedelta(hours=24) < parse(row["target"]) <= now})
    x, y, z = st.columns(3)
    x.metric("Hours with a successful run (last 24 h)", f"{health['run_hours']} of 24")
    y.metric("Target hours with both forecasts (last 24 h)", f"{covered} of 24")
    z.metric("Unfinished runs", f"{health['incomplete']}")
    z.caption("A run that started but never finished, for example if the PC shut down.")
    with st.expander("Collector details"):
        last_ok = health["last_ok"]
        st.write(f"Last successful run: {local_time(last_ok) if last_ok else 'Unavailable'}")
        st.write(f"Failed runs in the last 24 hours: {health['failed']}")
        st.write(f"Readings recovered after downtime: {health['recovered']} across the database")
        hours = sorted(parse(row["hour_end_utc"]) for row in readings)
        longest = max((int((q - p) // HOUR) - 1 for p, q in zip(hours, hours[1:])), default=0)
        st.write(f"Largest gap between recent stored readings: {max(0, longest)} hours")

    st.caption("Experimental forecast from one low-cost sensor. Not health guidance. "
               "Source: ARC, Lahore via OpenAQ.")


if __name__ == "__main__":
    main()
