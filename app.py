"""how late does my train usually run? small streamlit page over the logged delays

  streamlit run app.py

the history comes from the summary/ folder analyze.py writes (a github action refreshes it).
the "right now" part calls the live feed, about once a minute, if there's a TFNSW_API_KEY.
"""
import json
import math
import os
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from data_io import USUAL_DAYS, interval_count, usual_rows
from live import FEED_STALE, label as line_label, snapshot

HERE = Path(__file__).parent
WINE, WINE_LIGHT, INK, GOLD = "#a3324f", "#d66a89", "#240a13", "#a07820"

st.set_page_config(page_title="Sydney Trains delays", layout="centered")


def styled(chart):
    """grid and axes in the page's colors"""
    return (chart.configure_axis(gridColor="#d4b6be", domainColor="#5e2d3a", tickColor="#5e2d3a",
                                 labelColor="#5e2d3a", titleColor="#5e2d3a", labelFont="Inter",
                                 titleFont="Inter", titleFontWeight=500)
                 .configure_view(stroke=None))


@st.cache_data(ttl=3600)
def load():
    lh = pd.read_csv(HERE / "summary/line_hour.csv")
    hourly = pd.read_csv(HERE / "summary/hourly.csv")
    # the offset changes with daylight saving, so read the hours as utc and then convert
    hourly["hour_start"] = pd.to_datetime(hourly.hour_start, utc=True).dt.tz_convert("Australia/Sydney")
    meta = json.loads((HERE / "summary/meta.json").read_text())
    model_path = HERE / "summary/model.json"
    model = None
    if model_path.exists():
        with model_path.open(encoding="utf-8") as f:
            model = json.load(f)
    usual_path = HERE / "summary/usual.csv"
    columns = ["line", "day_type", "hour", "readings", "days", "avg_delay_min", "late_5min_pct"]
    usual = pd.read_csv(usual_path) if usual_path.exists() else pd.DataFrame(columns=columns)
    return lh, hourly, meta, model, usual


lh, hourly, meta, model, history = load()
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
if meta.get("data_rev"):
    st.caption(f"These numbers come from data version {meta['data_rev']}.")
st.caption(f"From {first:%H:%M on %d %b %Y}, the feed recorded trains in "
           f"{meta['slots']:,} of {total_slots:,} ten-minute intervals. "
           "Gaps just mean nothing got logged then.")



def api_key():
    try:
        if "TFNSW_API_KEY" in st.secrets:
            return st.secrets["TFNSW_API_KEY"]
    except Exception:
        pass
    from dotenv import load_dotenv
    load_dotenv(HERE / ".env")
    return os.environ.get("TFNSW_API_KEY")


@st.cache_data(ttl=50, show_spinner=False)  # under the 60 s timer, so every tick gets new data
def live_trains(key):
    return snapshot(key, HERE / "routes.csv")


def overall_usual(rows):
    """average delay and share 5+ late over every line with enough history"""
    w = rows.readings.sum()
    if not w:
        return None, None
    return (rows.avg_delay_min * rows.readings).sum() / w, (rows.late_5min_pct * rows.readings).sum() / w


def gap(x, places, unit):
    """the text and color for how far from usual; a gap that rounds to zero is grey, with no sign"""
    n = round(x, places)
    return (f"{n:+.{places}f} {unit}", "inverse") if n else (f"{0:.{places}f} {unit}", "off")


@st.fragment(run_every="60s")
def right_now(key):
    try:
        now_df, made = live_trains(key)
    except Exception:
        st.warning("Couldn't reach the live feed just now. It tries again in a minute.")
        return
    at = pd.Timestamp.now(tz="Australia/Sydney")
    if (at - made).total_seconds() > FEED_STALE:
        st.warning(f"The live feed last updated at {made:%H:%M} on {made.day} {made:%B}, so there's "
                   "nothing current to show. It tries again in a minute.")
        return
    if now_df.empty:
        st.write("No trains in the feed right now.")
        return
    day_type = "weekend" if at.dayofweek >= 5 else "weekday"
    avg, late = now_df.delay_min.mean(), (now_df.delay_min >= 5).mean() * 100
    normal = usual_rows(history, at.hour, day_type)
    u_avg, u_late = overall_usual(normal)
    m1, m2, m3 = st.columns(3)
    m1.metric("Trains running", f"{len(now_df):,}", border=True)
    text, color = None, "inverse"
    if u_avg is not None:
        text, color = gap(avg - u_avg, 1, "min vs usual")
    m2.metric("Average delay", f"{avg:.1f} min", border=True, delta=text, delta_color=color, delta_arrow="off")
    text, color = None, "inverse"
    if u_late is not None:
        text, color = gap(late - u_late, 0, "points vs usual")
    m3.metric("5+ minutes late", f"{late:.0f}%", border=True, delta=text, delta_color=color, delta_arrow="off")

    by_line = (now_df.groupby("line").agg(now=("delay_min", "mean"), trains=("delay_min", "size"),
                                          line_name=("line_name", lambda s: " and ".join(sorted(s.unique())))).reset_index())
    by_line = by_line[by_line.trains >= 3]
    ref = normal.set_index("line").avg_delay_min.astype(float).rename("usual")
    by_line = by_line.merge(ref, left_on="line", right_index=True, how="left")
    by_line["label"] = list(map(line_label, by_line.line, by_line.line_name))
    if not by_line.empty:
        order = by_line.sort_values("now", ascending=False).label.tolist()
        y = alt.Y("label:N", sort=order, title=None, axis=alt.Axis(labelOverlap=False, labelLimit=220))
        bars = alt.Chart(by_line).mark_bar(color=WINE, cornerRadiusTopRight=4, cornerRadiusBottomRight=4).encode(
            x=alt.X("now:Q", title="average delay, minutes"), y=y,
            tooltip=["line_name:N", alt.Tooltip("now:Q", format=".1f", title="now, min"),
                     alt.Tooltip("usual:Q", format=".1f", title="usual, min"), "trains:Q"])
        ticks = alt.Chart(by_line.dropna(subset=["usual"])).mark_tick(color=INK, thickness=2, size=14).encode(
            x="usual:Q", y=y)
        has_ticks = by_line.usual.notna().any()
        st.altair_chart(styled((bars + ticks).properties(height=alt.Step(26))), width="stretch",
                        alt="Average delay on each line right now"
                            + (", with a black tick for a normal day at this hour." if has_ticks else "."))
        if has_ticks:
            note = (f"Black ticks show a normal {day_type} at {at.hour:02d}:00, counting trains the same way "
                    "as the bars. Lines without much history have no tick.")
        else:
            note = (f"There's no normal {day_type} to compare with at {at.hour:02d}:00 yet. It takes {USUAL_DAYS} days "
                    "of readings counted the same way as the bars, and those are still being collected.")
        st.caption(f"Bars show now. {note} Lines with fewer than 3 trains running are left out.")
    worst = now_df.nlargest(5, "delay_min")
    worst = worst[worst.delay_min >= 1]
    if not worst.empty:
        st.markdown("**Running latest:** " + ", ".join(
            f"{line_label(r.line, r.line_name)} {r.delay_min:.0f} min" for r in worst.itertuples()))
    st.caption(f"Live from Transport for NSW, as of {made:%H:%M:%S}. Updates every minute.")


key = api_key()
if key:
    st.subheader("Right now")
    right_now(key)

st.subheader("How late is your train?")
lines = (lh.groupby(["line", "line_name"]).readings.sum().reset_index()
           .sort_values("readings", ascending=False))
# T1 is one code for two lines (North Shore and Western), so go by the name and not the code
c1, c2 = st.columns([2, 1])
pick = c1.selectbox("Line", lines.line_name.tolist(), index=0)
by_day = lh[lh.line_name == pick].groupby("day_type").readings.sum()
day_types = sorted(by_day.index)
day = c2.radio("Day", day_types, horizontal=True, index=day_types.index(by_day.idxmax()))
rows = lh[(lh.line_name == pick) & (lh.day_type == day)].sort_values("hour")

hours = rows.hour.tolist()
now_hour = pd.Timestamp.now(tz="Australia/Sydney").hour
start = min(hours, key=lambda h: abs(h - now_hour)) if hours else None
hour = st.select_slider("Hour", options=hours, value=start, format_func=lambda h: f"{h:02d}:00") if hours else None

if hour is not None:
    r = rows[rows.hour == hour].iloc[0]
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Average delay", f"{r.avg_delay_min:.1f} min", border=True)
    m2.metric("Median delay", f"{r.median_delay_min:.1f} min", border=True)
    m3.metric("5+ minutes late", f"{r.late_5min_pct:.0f}%", border=True)
    m4.metric("Readings", f"{int(r.readings):,}", border=True)
    st.caption("A few very late readings can drag the average up. The median is the middle one.")
    if r.readings < 30:
        st.caption("Fewer than 30 readings for this hour, so treat it as a rough guess for now.")

    bars = alt.Chart(rows).mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4).encode(
        x=alt.X("hour:O", title="hour (Sydney time)"),
        y=alt.Y("avg_delay_min:Q", title="average delay, minutes"),
        color=alt.condition(alt.datum.hour == hour, alt.value(INK), alt.value(WINE_LIGHT)),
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
st.caption(f"Readings up to {last:%H:%M} on {last.day} {last:%B}. Lines with only a few hundred readings "
           "move around a lot from day to day.")
if meta.get("over_2h"):
    st.caption(f"{meta['over_2h']:,} readings from {meta['trains_over_2h']:,} trains were over 2 hours late. They count in "
               "the averages. Some are trains the feed left sitting at one stop, so it can't show whether they ever arrived.")

st.subheader("Weather")
if "rain_mm" in hourly:
    # a new run starts after every hour with no readings, so the line breaks there instead of joining across
    hourly["run"] = hourly.avg_delay_min.isna().cumsum()
    logged = hourly[hourly.avg_delay_min.notna()]
    base = alt.Chart(hourly).encode(x=alt.X("hour_start:T", title=None))
    delay = alt.Chart(logged).mark_line(color=WINE, strokeWidth=2, point=alt.OverlayMarkDef(color=WINE, size=18)).encode(
        x=alt.X("hour_start:T", title=None), y=alt.Y("avg_delay_min:Q", title="average delay, min"),
        detail="run:N", tooltip=[alt.Tooltip("hour_start:T", format="%d %b %H:00"),
                                 alt.Tooltip("avg_delay_min:Q", format=".2f", title="minutes")])
    known = hourly.hour_start[hourly.rain_mm.notna()].max()
    top = max(math.ceil(hourly.rain_mm.fillna(0).max()), 1)
    rain = base.mark_bar(color=GOLD).encode(
        y=alt.Y("rain_mm:Q", title="estimated rain, mm", scale=alt.Scale(domain=[0, top]),
                axis=alt.Axis(format=".0f", values=sorted({0, top // 2, top})))
    ).properties(height=90)
    st.altair_chart(styled(alt.vconcat(delay.properties(height=200), rain)), width="stretch",
                    alt="Average train delay and estimated rainfall each hour. Gaps in the delay line mark hours without readings.")
    wet = logged[logged.rain_mm.fillna(0) > 0]
    if len(wet) >= 3:
        dry = logged[logged.rain_mm == 0]
        st.write(f"Hours where the estimate had rain averaged {wet.avg_delay_min.mean():.2f} min late, "
                 f"hours without it {dry.avg_delay_min.mean():.2f} min ({len(wet)} hours with rain so far).")
    else:
        st.write(f"The estimate has rain in {len(wet)} of the logged hours so far, which is too few to compare.")
    st.caption("The weather is Open-Meteo's estimate for central Sydney, near Observatory Hill. "
               "It can't say what fell on each line.")
    if pd.notna(known) and known < hourly.hour_start.max():
        st.caption(f"The estimates stop after {known:%H:%M} on {known.day} {known:%B}. Later hours have "
                   "no weather, which isn't the same as no rain.")
else:
    st.write("No weather data yet. Run weather.py.")

if model:
    st.subheader("Prediction test")
    s = model["scores"]
    cutoff = pd.Timestamp(model["test_to"])
    # compare on the readings that had a forecast, when the summary has that split
    every = s
    s = model.get("covered_scores") or every
    late_rows = model["covered_late_rows"] if s is not every else model["late_rows"]
    st.write(f"I predicted each of the last {model['test_days']} days using only the days before it, with readings "
             f"up to {cutoff:%H:%M} on {cutoff.day} {cutoff:%B}. "
             f"Guessing that every train is on time was off by {s['on_time']['mae']:.2f} min on average, "
             f"and the model (line, hour, day, forecast rain, temperature, wind) by {s['model']['mae']:.2f} min.")
    if s is not every:
        none = model["test_rows"] - model["covered_rows"]
        if none:
            st.write(f"Those numbers come from the {model['covered_rows']:,} readings that had a forecast. Over all "
                     f"{model['test_rows']:,} readings, including {none:,} with no forecast, guessing on time was off "
                     f"by {every['on_time']['mae']:.2f} min and the model by {every['model']['mae']:.2f} min.")
        bare = [f"{day.day} {day:%B} ({row['rows']:,} readings)" for row in model["coverage"]
                if not row["with_forecast"] for day in [pd.Timestamp(row["day"])]]
        if bare:
            st.warning(f"No forecast at all for {' and '.join(bare)}, so the numbers from readings with a forecast "
                       "leave that out.")
        with st.expander("Forecast coverage by test day"):
            st.dataframe(pd.DataFrame(model["coverage"]).rename(
                columns={"rows": "readings", "with_forecast": "with a forecast"}).set_index("day"), width="stretch",
                alt="For each test day, how many readings there were and how many had a forecast.")
    aged = model.get("freshness")
    if aged and aged["fresh_scores"]:
        st.write(f"The live view skips a train that hasn't reported in 15 minutes. On the {aged['fresh_rows']:,} "
                 f"readings that pass that rule, guessing on time was off by "
                 f"{aged['fresh_scores']['on_time']['mae']:.2f} min and the model by "
                 f"{aged['fresh_scores']['model']['mae']:.2f} min. {aged['old_rows']:,} readings were older than "
                 f"that and {aged['unknown_rows']:,} don't say when they were reported.")
    calls, right = s["model"].get("late_calls"), s["model"].get("late_right")
    if calls is not None:
        caught = s["model"]["late_caught_pct"]
        lead = ("No readings were 5 or more minutes late. The model" if caught is None else
                f"There were {late_rows:,} readings that were 5 or more minutes late, and the model caught "
                f"{caught:.1f}% of them. It")
        wrong = calls - right
        st.write(f"{lead} made {calls:,} late call{'' if calls == 1 else 's'} and "
                 f"{wrong:,} {'was' if wrong == 1 else 'were'} wrong.")
    model_names = {"on_time": "every train on time", "line_median": "the line's median", "line_mean": "the line's average",
             "model": "the model"}
    st.dataframe(pd.DataFrame({
        "off by (min)": {model_names[k]: v["mae"] for k, v in s.items()},
        "late readings caught (%)": {model_names[k]: v["late_caught_pct"] for k, v in s.items()},
        "late calls": {model_names[k]: v.get("late_calls") for k, v in s.items()},
        "late calls that were wrong (%)": {model_names[k]: v["late_wrong_pct"] for k, v in s.items()},
    }).rename_axis("guess"), width="stretch", placeholder="nothing to count",
        alt="Each way of guessing, with its average miss, the late readings it caught, how many late calls it made "
            "and how often they were wrong.")
    st.caption("Most readings are exactly on time, so guessing on time gets a small average miss and still misses "
               "every late reading.")
    if "ahead" in model:
        st.write("This is a different question from the one above: how late the same train will be a bit "
                 "later, once you can see how late it is now. The two sets of numbers can't be compared. "
                 "It's the average miss in minutes, counting trains on the move.")
        st.dataframe(pd.DataFrame([
            {"min ahead": int(k), "on time": a["scores"]["on_time"]["mae"],
             "same as now": a["scores"]["same_as_now"]["mae"], "model": a["scores"]["model"]["mae"]}
            for k, a in model["ahead"].items() if a["scores"]
        ], columns=["min ahead", "on time", "same as now", "model"]).set_index("min ahead"), width="stretch",
            alt="Average miss in minutes at 10, 20 and 30 minutes ahead for guessing on time, guessing no change and the model.")
        short = [k for k, a in model["ahead"].items() if not a["scores"]]
        if short:
            st.caption(f"Not enough readings yet for {' or '.join(short)} minutes ahead.")

st.caption("Data: Transport for NSW Open Data (CC BY 4.0) and Open-Meteo. "
           "Code: github.com/RaulCR-cs/train-delays")
