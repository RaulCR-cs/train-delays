"""Average delay by line and hour of day, from delays.db. Saves out/delays.png."""
import os, sqlite3
import pandas as pd
import matplotlib.pyplot as plt
df = pd.read_sql("SELECT * FROM delays", sqlite3.connect("delays.db"))
if df.empty: raise SystemExit("No data yet. Run logger.py first.")
df["hour"] = pd.to_datetime(df.polled_at, unit="s", utc=True).dt.tz_convert("Australia/Sydney").dt.hour
df["delay_min"] = df.arrival_delay.fillna(df.departure_delay) / 60
by_route = df.groupby("route_id").delay_min.mean().sort_values(ascending=False)
print("Average delay (min) by line:\n", by_route.round(2).head(10))
os.makedirs("out", exist_ok=True)
pivot = df.pivot_table(index="hour", columns="route_id", values="delay_min", aggfunc="mean")
pivot.plot(figsize=(9, 5), title="Average delay by hour (minutes)")
plt.ylabel("minutes"); plt.savefig("out/delays.png", dpi=120); print("saved out/delays.png")
