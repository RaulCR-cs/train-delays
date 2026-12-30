"""average delay by line and hour, and how it lines up with the weather

  python analyze.py

reads delays.db and the action's CSVs (data_io.py), plus weather.csv (weather.py). writes:
  out/delays.png         line by hour heatmap
  out/weather.png        each hour's average delay, with that hour's estimated rain along the bottom
  summary/line_hour.csv  what the streamlit app shows
  summary/hourly.csv     one row per clock hour: readings, delay, rain, temperature
  summary/usual.csv      what a normal hour looks like, counted the way the live view counts
"""
import json
import os

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

import weather
from data_io import as_live, hour_start, load_readings

BG, INK, WINE, WINE_LIGHT, GOLD = "#efdfe3", "#240a13", "#a3324f", "#d66a89", "#a07820"


def stats(g):
    return g.agg(readings=("delay_min", "size"),
                 avg_delay_min=("delay_min", "mean"),
                 median_delay_min=("delay_min", "median"),
                 late_5min_pct=("delay_min", lambda s: (s >= 5).mean() * 100))


def line_hour(df: pd.DataFrame) -> pd.DataFrame:
    return stats(df.groupby(["line", "line_name", "day_type", "hour"])).reset_index()


def usual_table(df: pd.DataFrame) -> pd.DataFrame:
    d = as_live(df)
    if d.empty:
        return pd.DataFrame(columns=["line", "day_type", "hour", "readings", "days", "avg_delay_min", "late_5min_pct"])
    g = d.assign(day=d.time.dt.date).groupby(["line", "day_type", "hour"])
    return g.agg(readings=("delay_min", "size"), days=("day", "nunique"), avg_delay_min=("delay_min", "mean"),
                 late_5min_pct=("delay_min", lambda s: (s >= 5).mean() * 100)).reset_index()


def hourly(df: pd.DataFrame, wx: pd.DataFrame) -> pd.DataFrame:
    h = stats(df.assign(hour_start=hour_start(df.time)).groupby("hour_start")).reset_index()
    # every clock hour gets a row so the charts show gaps where the logger wasn't running
    full = pd.date_range(h.hour_start.min(), h.hour_start.max(), freq="h")
    h = h.set_index("hour_start").reindex(full).rename_axis("hour_start").reset_index()
    if len(wx):
        h = h.merge(wx, on="hour_start", how="left")
    return h


def rain_split(h: pd.DataFrame):
    h = h[h.avg_delay_min.notna()]
    if "rain_mm" not in h:
        return h.iloc[0:0], h
    return h[h.rain_mm > 0], h[h.rain_mm == 0]  # hours with no rain reading count as neither


def heatmap(df, summary, slots):
    grid = (df.pivot_table(index="line", columns="hour", values="delay_min", aggfunc="mean")
              .reindex(index=summary.index, columns=range(24)))
    cmap = LinearSegmentedColormap.from_list("rose_wine", [BG, WINE_LIGHT, WINE, INK])
    cmap.set_bad("#ffffff")
    fig, ax = plt.subplots(figsize=(11, 0.38 * len(grid) + 1.6))
    im = ax.imshow(grid.values, aspect="auto", cmap=cmap, vmin=0, vmax=20)  # a few very late trains would wash out the rest
    ax.set_xticks(range(0, 24, 2)); ax.set_xlabel("hour (Sydney time)")
    ax.set_yticks(range(len(grid))); ax.set_yticklabels(grid.index, fontsize=9)
    ax.set_title(f"Average delay by line and hour, minutes ({slots:,} ten minute slots). White means no readings yet.",
                 fontsize=11)
    fig.colorbar(im, ax=ax, label="minutes late (darkest is 20 or more)", fraction=0.025, extend="max")
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    plt.tight_layout(); plt.savefig("out/delays.png", dpi=120); plt.close(fig)


def weather_chart(h):
    # two panels sharing the time axis so delay and rain each keep their own scale
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(11, 4.6), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    a1.plot(h.hour_start, h.avg_delay_min, color=WINE, lw=2)
    a1.set_ylabel("average delay, min")
    title = "Average delay each hour (top) and estimated rain in central Sydney (bottom)"
    if "rain_mm" in h:
        a2.bar(h.hour_start, h.rain_mm, width=0.035, color=GOLD)
        # an hour with no estimate gets shaded, so it doesn't pass for a dry one
        unknown = h.hour_start[h.rain_mm.isna()]
        for start in unknown:
            a2.axvspan(start, start + pd.Timedelta(hours=1), color=INK, alpha=0.15, lw=0)
        if len(unknown):
            title += ". Shaded: no estimate"
    a1.set_title(title, fontsize=11)
    a2.set_ylabel("rain, mm")
    for a in (a1, a2):
        for side in ("top", "right"):
            a.spines[side].set_visible(False)
    plt.tight_layout(); plt.savefig("out/weather.png", dpi=120); plt.close(fig)


def main():
    everything = load_readings(keep_stuck=True)
    df = everything[everything.stuck_at.isna()] if len(everything) else everything
    if df.empty:
        raise SystemExit("No data yet. Run logger.py first.")
    slots = (df.polled_at // 600).nunique()
    print(f"{slots:,} ten minute slots between {df.time.min():%d %b %H:%M} and {df.time.max():%d %b %H:%M}, "
          f"{df.trip_id.nunique():,} trains, {len(df):,} readings")

    summary = stats(df.groupby("line")).sort_values("avg_delay_min", ascending=False)
    print("\nBy line (late = 5 minutes or more):\n", summary.round(2).to_string())

    h = hourly(df, weather.load())
    wet, dry = rain_split(h)
    if len(wet) >= 3:
        print(f"\nHours with estimated rain: {len(wet)}, average delay {wet.avg_delay_min.mean():.2f} min. "
              f"Hours without: {len(dry)}, {dry.avg_delay_min.mean():.2f} min.")
    else:
        print(f"\nOnly {len(wet)} rainy hours so far, too few to compare with dry ones.")

    os.makedirs("out", exist_ok=True); os.makedirs("summary", exist_ok=True)
    heatmap(df, summary, slots)
    weather_chart(h)
    line_hour(df).round(3).to_csv("summary/line_hour.csv", index=False)
    h.round(3).to_csv("summary/hourly.csv", index=False)
    usual_table(everything).round(3).to_csv("summary/usual.csv", index=False)
    meta = {"slots": int(slots), "readings": int(len(df)), "first": str(df.time.min()),
            "last": str(df.time.max()), "rainy_hours": int(len(wet)),
            "over_2h": int((df.delay_min > 120).sum()),
            "trains_over_2h": int(df[df.delay_min > 120].trip_id.nunique()),
            "data_rev": os.getenv("DATA_REV", "")}
    with open("summary/meta.json", "w") as f:
        json.dump(meta, f, indent=1)
    print("\nsaved out/delays.png, out/weather.png and summary/")


if __name__ == "__main__":
    main()
