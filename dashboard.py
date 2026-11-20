"""Read-only dashboard for the Lahore PM2.5 forecasting project."""
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

import altair as alt
import streamlit as st

DATABASE = Path(__file__).resolve().with_name("air_quality.db")
SENSOR = 14599816
PKT = timezone(timedelta(hours=5))
HOUR = timedelta(hours=1)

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


@st.cache_data(ttl=60, show_spinner=False)
def load_data(path):
    now = datetime.now(timezone.utc)
    with closing(sqlite3.connect(path + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        readings = db.execute("""
            SELECT hour_end_utc, pm25_ug_m3
            FROM hourly_readings WHERE sensor_id = ?
            ORDER BY hour_end_utc DESC LIMIT 168
        """, (SENSOR,)).fetchall()
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
        pairs = []
        if "forecasts" in tables:
            pairs = db.execute("""
                SELECT p.issued_at_utc, p.target_hour_utc,
                       p.predicted_pm25 AS baseline, r.predicted_pm25 AS ridge,
                       CASE WHEN p.actual_pm25 = r.actual_pm25 THEN p.actual_pm25 END AS actual
                FROM forecasts p
                JOIN forecasts r
                  ON p.sensor_id = r.sensor_id
                 AND p.target_hour_utc = r.target_hour_utc
                 AND p.input_hour_utc = r.input_hour_utc
                 AND p.issued_at_utc = r.issued_at_utc
                WHERE p.sensor_id = ? AND p.model = 'persistence' AND r.model = 'ridge_v1'
                  AND (p.actual_pm25 IS NULL OR r.actual_pm25 IS NULL
                       OR p.actual_pm25 = r.actual_pm25)
                ORDER BY p.target_hour_utc DESC LIMIT 48
            """, (SENSOR,)).fetchall()
        last_ok, ok, failed = None, 0, 0
        if "collector_runs" in tables:
            last_ok = db.execute("""
                SELECT MAX(finished_utc) FROM collector_runs WHERE status = 'ok'
            """).fetchone()[0]
            ok, failed = db.execute("""
                SELECT COUNT(CASE WHEN status = 'ok' THEN 1 END),
                       COUNT(CASE WHEN status = 'failed' THEN 1 END)
                FROM collector_runs WHERE julianday(started_utc) >= julianday(?)
            """, ((now - timedelta(hours=24)).isoformat(),)).fetchone()
        recovered = db.execute("""
            SELECT COUNT(*) FROM hourly_readings
            WHERE sensor_id = ? AND source = 'recovered'
        """, (SENSOR,)).fetchone()[0]
    return [dict(row) for row in readings], [dict(row) for row in pairs], (last_ok, ok, failed, recovered)


def chart(readings, forecast):
    data = []
    previous = None
    segment = 0
    for row in reversed(readings[:48]):
        hour = parse(row["hour_end_utc"])
        if previous is not None and hour - previous > HOUR:
            segment += 1
        data.append({
            "hour": hour.astimezone(PKT).replace(tzinfo=None).isoformat(),
            "pm25": row["pm25_ug_m3"],
            "series": "Measured",
            "segment": segment,
        })
        previous = hour
    if forecast and parse(forecast["target_hour_utc"]) > parse(readings[0]["hour_end_utc"]):
        target = parse(forecast["target_hour_utc"]).astimezone(PKT).replace(tzinfo=None).isoformat()
        for label, key in (("Ridge forecast", "ridge"), ("Simple baseline", "baseline")):
            data.append({"hour": target, "pm25": forecast[key], "series": label, "segment": 0})

    base = alt.Chart(alt.Data(values=data)).encode(
        x=alt.X("hour:T", title="Pakistan time"),
        y=alt.Y("pm25:Q", title="PM2.5 (µg/m³)"),
        color=alt.Color(
            "series:N", title=None,
            scale=alt.Scale(domain=["Measured", "Ridge forecast", "Simple baseline"],
                            range=["#208a7c", "#7160c7", "#cc722d"]),
        ),
        tooltip=[alt.Tooltip("hour:T", title="Pakistan time", format="%d %b, %I:%M %p"),
                 alt.Tooltip("series:N", title="Type"),
                 alt.Tooltip("pm25:Q", title="PM2.5 (µg/m³)", format=".1f")],
    )
    line = base.transform_filter("datum.series === 'Measured'").mark_line(
        strokeWidth=3, point=True
    ).encode(detail="segment:N")
    points = base.transform_filter("datum.series !== 'Measured'").mark_point(
        size=115, filled=True
    )
    st.altair_chart((line + points).properties(height=295), width="stretch")


def main():
    header, action = st.columns([4, 1], vertical_alignment="bottom")
    with header:
        st.markdown('<div class="eyebrow">ARC SENSOR · LAHORE, PAKISTAN</div>', unsafe_allow_html=True)
        st.title("🌫️ Lahore Air Monitor")
        st.caption("Recent fine-particle readings and forecasts for one station. All times are PKT.")
    with action:
        if st.button("Refresh data", width="stretch"):
            load_data.clear()

    if not DATABASE.is_file():
        st.info("No database yet. Place this file beside air_quality.db, or run your collector first.")
        return
    try:
        readings, pairs, health = load_data(DATABASE.as_uri())
    except sqlite3.Error as error:
        st.error(f"The database could not be read. Check that collection has run. ({error})")
        return
    if not readings:
        st.info("No readings for the ARC sensor yet.")
        return

    now = datetime.now(timezone.utc)
    latest = readings[0]
    age = max(0, (now - parse(latest["hour_end_utc"])).total_seconds() / 3600)
    future = next((row for row in pairs if parse(row["target_hour_utc"]) > now), None)
    first, second, third = st.columns(3)
    first.metric("Latest measured PM2.5", value(latest["pm25_ug_m3"]))
    first.caption(f"Hour ending {local_time(latest['hour_end_utc'])} · {age:.1f} hours ago")
    second.metric("Ridge forecast", value(future["ridge"]) if future else "—")
    third.metric("Simple baseline", value(future["baseline"]) if future else "—")
    if future:
        second.caption(f"For {local_time(future['target_hour_utc'])}")
        third.caption("Assumes the input reading stays the same")
    else:
        second.caption("No upcoming paired forecast saved")
    if age > 2:
        st.info("The latest measurement is over two hours old. Check the collector for a newer reading.")

    st.subheader("Recent readings")
    chart(readings, future)
    st.caption("PM2.5 measures fine particles in the air. A higher number means more particles per cubic metre.")

    st.subheader("How close were the forecasts?")
    scored = next((row for row in pairs if row["actual"] is not None), None)
    if scored:
        st.caption(f"Latest scored pair · {local_time(scored['target_hour_utc'])} · "
                   f"Issued {local_time(scored['issued_at_utc'])}")
        actual, ridge, baseline = st.columns(3)
        actual.metric("Actual reading", value(scored["actual"]))
        ridge.metric("Ridge was off by", value(abs(scored["ridge"] - scored["actual"])))
        baseline.metric("Baseline was off by", value(abs(scored["baseline"] - scored["actual"])))
    else:
        st.caption("The first pair will be scored when its actual measurement is saved.")
    if future:
        st.caption(f"Upcoming forecast issued {local_time(future['issued_at_utc'])}. "
                   "Its score will be available after the measurement arrives.")

    with st.expander("Collector status"):
        last_ok, ok, failed, recovered = health
        st.write(f"Last successful run: {local_time(last_ok) if last_ok else 'Unavailable'}")
        st.write(f"Runs in the last 24 hours: {ok} successful, {failed} failed")
        st.write(f"Readings labelled recovered: {recovered} across the database")
        hours = sorted(parse(row["hour_end_utc"]) for row in readings)
        longest = max((int((b - a) // HOUR) - 1 for a, b in zip(hours, hours[1:])), default=0)
        st.write(f"Largest gap between recent stored readings: {max(0, longest)} hours")

    st.caption("Experimental forecast from one low-cost sensor. Not health guidance. "
               "Source: ARC, Lahore via OpenAQ.")


if __name__ == "__main__":
    main()
