"""Average delay by line and hour of day, from delays.db. Saves out/delays.png.

Line names come from routes.csv (run routes.py once). Without it, lines show as the
feed's route codes.
"""
import os, sqlite3
import pandas as pd
import matplotlib.pyplot as plt

df = pd.read_sql("SELECT * FROM delays ORDER BY rowid", sqlite3.connect("delays.db"))
# one row per train per poll: its next stop (older polls saved every later stop too)
df = df.drop_duplicates(["polled_at", "trip_id"])
if df.empty: raise SystemExit("No data yet. Run logger.py first.")

if os.path.exists("routes.csv"):
    routes = pd.read_csv("routes.csv")
    df = df.merge(routes, on="route_id", how="left")
    df = df[df.line.notna()]  # drops out of service runs, which have no line
else:
    df["line"] = df.route_id

df["hour"] = pd.to_datetime(df.polled_at, unit="s", utc=True).dt.tz_convert("Australia/Sydney").dt.hour
df["delay_min"] = df.arrival_delay.fillna(df.departure_delay) / 60

polls = df.polled_at.nunique()
print(f"{polls} polls, {df.trip_id.nunique()} trains, {len(df):,} readings")
summary = df.groupby("line").agg(
    readings=("delay_min", "size"),
    avg_delay_min=("delay_min", "mean"),
    late_5min_pct=("delay_min", lambda s: (s >= 5).mean() * 100),
).sort_values("avg_delay_min", ascending=False)
print("\nBy line (late = 5 minutes or more):\n", summary.round(2).to_string())

# grid of line by hour, shaded by average delay; hours with no readings stay blank
from matplotlib.colors import LinearSegmentedColormap
os.makedirs("out", exist_ok=True)
grid = (df.pivot_table(index="line", columns="hour", values="delay_min", aggfunc="mean")
          .reindex(index=summary.index, columns=range(24)))
cmap = LinearSegmentedColormap.from_list("ecru_cognac", ["#ece7df", "#c49a6c", "#80522a", "#3a2412"])
cmap.set_bad("#ffffff")
fig, ax = plt.subplots(figsize=(11, 0.38 * len(grid) + 1.6))
im = ax.imshow(grid.values, aspect="auto", cmap=cmap, vmin=0)
ax.set_xticks(range(0, 24, 2)); ax.set_xlabel("hour (Sydney time)")
ax.set_yticks(range(len(grid))); ax.set_yticklabels(grid.index, fontsize=9)
ax.set_title(f"Average delay by line and hour, minutes ({polls} polls). White means no readings yet.", fontsize=11)
fig.colorbar(im, ax=ax, label="minutes late", fraction=0.025)
for side in ("top", "right"): ax.spines[side].set_visible(False)
plt.tight_layout(); plt.savefig("out/delays.png", dpi=120); print("\nsaved out/delays.png")
