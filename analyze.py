"""Average delay by line and hour, and how it lines up with the weather.

  python analyze.py

Reads delays.db and the Action's CSVs (data_io.py), plus weather.csv (weather.py). Writes:
  out/delays.png         line by hour heatmap
  out/weather.png        each hour's average delay, with that hour's rain along the bottom
  summary/line_hour.csv  what the Streamlit app shows
  summary/hourly.csv     one row per clock hour: readings, delay, rain, temperature
"""
import json
import os

import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.colors import LinearSegmentedColormap

import weather
from data_io import load_readings

BONE, INK, SEA, SEA_LIGHT, GOLD = "#e0e2de", "#0f0f12", "#6e7f84", "#99adb6", "#c9a35c"


def stats(g):
    return g.agg(readings=("delay_min", "size"),
                 avg_delay_min=("delay_min", "mean"),
                 late_5min_pct=("delay_min", lambda s: (s >= 5).mean() * 100))


def line_hour(df: pd.DataFrame) -> pd.DataFrame:
    return stats(df.groupby(["line", "line_name", "day_type", "hour"])).reset_index()


def hourly(df: pd.DataFrame, wx: pd.DataFrame) -> pd.DataFrame:
    h = stats(df.assign(hour_start=df.time.dt.floor("h")).groupby("hour_start")).reset_index()
    # every clock hour gets a row, so charts show gaps where the logger wasn't running
    full = pd.date_range(h.hour_start.min(), h.hour_start.max(), freq="h")
    h = h.set_index("hour_start").reindex(full).rename_axis("hour_start").reset_index()
    if len(wx):
        h = h.merge(wx, on="hour_start", how="left")
    return h


def rain_split(h: pd.DataFrame):
    h = h[h.avg_delay_min.notna()]
    if "rain_mm" not in h:
        return h.iloc[0:0], h
    wet = h.rain_mm.fillna(0) > 0
    return h[wet], h[~wet]


def heatmap(df, summary, slots):
    grid = (df.pivot_table(index="line", columns="hour", values="delay_min", aggfunc="mean")
              .reindex(index=summary.index, columns=range(24)))
    cmap = LinearSegmentedColormap.from_list("bone_sea", [BONE, SEA_LIGHT, SEA, INK])
    cmap.set_bad("#ffffff")
    fig, ax = plt.subplots(figsize=(11, 0.38 * len(grid) + 1.6))
    im = ax.imshow(grid.values, aspect="auto", cmap=cmap, vmin=0)
    ax.set_xticks(range(0, 24, 2)); ax.set_xlabel("hour (Sydney time)")
    ax.set_yticks(range(len(grid))); ax.set_yticklabels(grid.index, fontsize=9)
    ax.set_title(f"Average delay by line and hour, minutes ({slots:,} ten minute slots). White means no readings yet.",
                 fontsize=11)
    fig.colorbar(im, ax=ax, label="minutes late", fraction=0.025)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    plt.tight_layout(); plt.savefig("out/delays.png", dpi=120); plt.close(fig)


def weather_chart(h):
    # two panels sharing the time axis, so delay and rain each keep their own honest scale
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(11, 4.6), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    a1.plot(h.hour_start, h.avg_delay_min, color=SEA, lw=2)
    a1.set_ylabel("average delay, min")
    a1.set_title("Average delay each hour (top) and rain in that hour (bottom)", fontsize=11)
    if "rain_mm" in h:
        a2.bar(h.hour_start, h.rain_mm.fillna(0), width=0.035, color=GOLD)
    a2.set_ylabel("rain, mm")
    for a in (a1, a2):
        for side in ("top", "right"):
            a.spines[side].set_visible(False)
    plt.tight_layout(); plt.savefig("out/weather.png", dpi=120); plt.close(fig)


def main():
    df = load_readings()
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
        print(f"\nRainy hours: {len(wet)}, average delay {wet.avg_delay_min.mean():.2f} min. "
              f"Dry hours: {len(dry)}, {dry.avg_delay_min.mean():.2f} min.")
    else:
        print(f"\nOnly {len(wet)} rainy hours so far, too few to compare with dry ones.")

    os.makedirs("out", exist_ok=True); os.makedirs("summary", exist_ok=True)
    heatmap(df, summary, slots)
    weather_chart(h)
    line_hour(df).round(3).to_csv("summary/line_hour.csv", index=False)
    h.round(3).to_csv("summary/hourly.csv", index=False)
    meta = {"slots": int(slots), "readings": int(len(df)), "first": str(df.time.min()),
            "last": str(df.time.max()), "rainy_hours": int(len(wet))}
    with open("summary/meta.json", "w") as f:
        json.dump(meta, f, indent=1)
    print("\nsaved out/delays.png, out/weather.png and summary/")


if __name__ == "__main__":
    main()
