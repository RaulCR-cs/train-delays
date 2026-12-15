"""How late does my train usually run? A small Streamlit page over the logged delays.

  streamlit run app.py

It reads the summary/ folder that analyze.py writes (the daily GitHub Action refreshes it),
so the page itself never calls the Transport for NSW API.
"""
import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from data_io import interval_count

HERE = Path(__file__).parent
SEA, SEA_LIGHT, INK, GOLD = "#5f7a85", "#99adb6", "#0f0f12", "#a7802f"

st.set_page_config(page_title="Sydney Trains delays", layout="centered")


def styled(chart):
    """Quiet grid and axes in the page's palette, so the data marks stand out."""
    return (chart.configure_axis(gridColor="#c9ccc7", domainColor="#4c5157", tickColor="#4c5157",
                                 labelColor="#4c5157", titleColor="#4c5157", labelFont="Inter",
                                 titleFont="Inter", titleFontWeight=500)
                 .configure_view(stroke=None))


@st.cache_data(ttl=3600)
def load():
    lh = pd.read_csv(HERE / "summary/line_hour.csv")
    hourly = pd.read_csv(HERE / "summary/hourly.csv", parse_dates=["hour_start"])
    meta = json.loads((HERE / "summary/meta.json").read_text())
    model_path = HERE / "summary/model.json"
    model = json.loads(model_path.read_text()) if model_path.exists() else None
    return lh, hourly, meta, model


lh, hourly, meta, model = load()
first, last = pd.Timestamp(meta["first"]), pd.Timestamp(meta["last"])

st.caption("Raahul Chatupa's projects: [Casino lab](https://raulcr-cs.github.io/casino-lab/), "
           "[Drop Desk](https://raulcr-cs.github.io/drop-desk/), "
           "[Fit Frequency](https://raulcr-cs.github.io/fit-frequency/) and this one.")
st.image(str(HERE / "banner.webp"), width="stretch",
         caption="Rendered in Blender from one live check of the feed at 11:59 am on 11 December: "
                 "403 trains, each as tall as its delay.",
         alt="A curving row of blocks, one per train, each as tall as its delay. "
             "The tallest is 23 minutes 41 seconds late, on the T4 line.")
st.title("Sydney Trains delays")
total_slots = interval_count(first, last)
st.markdown(f"**{meta['readings']:,} readings** from Transport for NSW. "
            f"The latest reading was at **{last:%H:%M on %d %b %Y}** Sydney time.")
st.caption(f"From {first:%H:%M on %d %b %Y}, the feed recorded trains in "
           f"{meta['slots']:,} of {total_slots:,} ten-minute intervals. "
           "Each train counts once per interval. Gaps mean we have no readings.")

st.subheader("How late is your train?")
lines = (lh.groupby(["line", "line_name"]).readings.sum().reset_index()
           .sort_values("readings", ascending=False))
names = dict(zip(lines.line_name, lines.line))
c1, c2 = st.columns([2, 1])
pick = c1.selectbox("Line", list(names), index=0)
by_day = lh[lh.line == names[pick]].groupby("day_type").readings.sum()
day_types = sorted(by_day.index)
day = c2.radio("Day", day_types, horizontal=True, index=day_types.index(by_day.idxmax()))
rows = lh[(lh.line == names[pick]) & (lh.day_type == day)].sort_values("hour")

hours = rows.hour.tolist()
now_hour = pd.Timestamp.now(tz="Australia/Sydney").hour
start = min(hours, key=lambda h: abs(h - now_hour)) if hours else None
hour = st.select_slider("Hour", options=hours, value=start, format_func=lambda h: f"{h:02d}:00") if hours else None

if hour is not None:
    r = rows[rows.hour == hour].iloc[0]
    m1, m2, m3 = st.columns(3)
    m1.metric("Average delay", f"{r.avg_delay_min:.1f} min", border=True)
    m2.metric("5+ minutes late", f"{r.late_5min_pct:.0f}%", border=True)
    m3.metric("Readings", f"{int(r.readings):,}", border=True)
    if r.readings < 30:
        st.caption("Fewer than 30 readings for this hour, so treat it as a rough guess for now.")

    bars = alt.Chart(rows).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        x=alt.X("hour:O", title="hour (Sydney time)"),
        y=alt.Y("avg_delay_min:Q", title="average delay, minutes"),
        color=alt.condition(alt.datum.hour == hour, alt.value(INK), alt.value(SEA_LIGHT)),
        tooltip=[alt.Tooltip("hour:O"), alt.Tooltip("avg_delay_min:Q", format=".2f", title="minutes"),
                 alt.Tooltip("late_5min_pct:Q", format=".0f", title="% 5+ late"), "readings:Q"],
    ).properties(height=220)
    st.altair_chart(styled(bars), width="stretch", alt=f"Average delay by hour for {pick} on {day}s. "
                    f"At {hour:02d}:00 the average delay was {r.avg_delay_min:.1f} minutes.")

st.subheader("Every line")
overall = (lh.assign(w=lh.avg_delay_min * lh.readings, lw=lh.late_5min_pct * lh.readings)
             .groupby("line_name")[["w", "lw", "readings"]].sum())
overall = pd.DataFrame({
    "average delay (min)": (overall.w / overall.readings).round(2),
    "5+ min late (%)": (overall.lw / overall.readings).round(1),
    "readings": overall.readings.astype(int),
}).sort_values("average delay (min)", ascending=False).rename_axis("line")
st.dataframe(overall, width="stretch", alt="Lines ranked by average delay, with the share at least five minutes late and the number of readings.")
st.caption("Lines with only a few hundred readings move around a lot from day to day.")

st.subheader("Weather")
if "rain_mm" in hourly:
    # a new run starts after every hour with no readings, so the line breaks there instead of bridging it
    hourly["run"] = hourly.avg_delay_min.isna().cumsum()
    logged = hourly[hourly.avg_delay_min.notna()]
    base = alt.Chart(hourly).encode(x=alt.X("hour_start:T", title=None))
    delay = alt.Chart(logged).mark_line(color=SEA, strokeWidth=2, point=alt.OverlayMarkDef(color=SEA, size=18)).encode(
        x=alt.X("hour_start:T", title=None), y=alt.Y("avg_delay_min:Q", title="average delay, min"),
        detail="run:N", tooltip=[alt.Tooltip("hour_start:T", format="%d %b %H:00"),
                                 alt.Tooltip("avg_delay_min:Q", format=".2f", title="minutes")])
    top = max(float(hourly.rain_mm.max() or 0), 1.0)
    rain = base.mark_bar(color=GOLD).encode(
        y=alt.Y("rain_mm:Q", title="rain, mm", scale=alt.Scale(domain=[0, top]), axis=alt.Axis(format=".0f", values=[0, round(top)]))
    ).properties(height=90)
    st.altair_chart(styled(alt.vconcat(delay.properties(height=200), rain)), width="stretch",
                    alt="Average train delay and rainfall each hour. Gaps in the delay line mark hours without readings.")
    wet = logged[logged.rain_mm.fillna(0) > 0]
    if len(wet) >= 3:
        dry = logged[logged.rain_mm.fillna(0) == 0]
        st.write(f"Rainy hours averaged {wet.avg_delay_min.mean():.2f} min late, "
                 f"dry hours {dry.avg_delay_min.mean():.2f} min ({len(wet)} rainy hours so far).")
    else:
        st.write(f"It has rained in {len(wet)} of the logged hours so far, which is too few to compare.")
else:
    st.write("No weather data yet. Run weather.py.")

if model:
    st.subheader("Prediction test")
    st.write(f"Held back {model['test_rows']:,} readings and predicted them two ways. "
             f"Guessing each line's average delay was off by {model['baseline_mae']:.2f} min on average. "
             f"The model (line, hour, day, rain, temperature, wind) was off by {model['model_mae']:.2f} min.")

st.caption("Data: Transport for NSW Open Data (CC BY 4.0) and Open-Meteo. "
           "Code: github.com/RaulCR-cs/train-delays")
