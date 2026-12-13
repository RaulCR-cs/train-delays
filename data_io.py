"""Load every delay reading I have, from the local database and the GitHub Action's CSVs.

The laptop logger polls every minute and the Action every 10 minutes, so a train seen by
the laptop would count ten times as often. To weigh both the same, each train keeps one
reading per 10 minute slot.
"""
import glob
import os
import sqlite3

import pandas as pd

COLUMNS = ["polled_at", "trip_id", "route_id", "stop_id", "stop_seq", "arrival_delay", "departure_delay"]
SLOT = 600  # seconds


def interval_count(first, last):
    """Count ten-minute slots touched by the observations, including both ends."""
    return int(last.timestamp()) // SLOT - int(first.timestamp()) // SLOT + 1


def load_readings(db="delays.db", csv_dir="store/data", routes="routes.csv") -> pd.DataFrame:
    parts = []
    if os.path.exists(db):
        with sqlite3.connect(db) as con:
            parts.append(pd.read_sql("SELECT * FROM delays", con))
    for path in sorted(glob.glob(os.path.join(csv_dir, "*.csv*"))):
        parts.append(pd.read_csv(path, names=COLUMNS, header=0))
    if not parts:
        return pd.DataFrame(columns=COLUMNS + ["line", "line_name", "delay_min", "time"])
    return tidy(pd.concat(parts, ignore_index=True), routes)


def tidy(df: pd.DataFrame, routes="routes.csv") -> pd.DataFrame:
    df = df.copy()
    df["slot"] = df.polled_at // SLOT
    df["delay_min"] = df.arrival_delay.where(df.arrival_delay.notna(), pd.to_numeric(df.departure_delay)) / 60
    df = df[df.delay_min.notna()]
    df = df.sort_values("polled_at").drop_duplicates(["trip_id", "slot"])
    if routes and os.path.exists(routes):
        df = df.merge(pd.read_csv(routes), on="route_id", how="left")
        df = df[df.line.notna()]  # out of service runs have no line
    else:
        df["line"] = df.route_id
        df["line_name"] = df.route_id
    t = pd.to_datetime(df.polled_at, unit="s", utc=True).dt.tz_convert("Australia/Sydney")
    df["time"] = t
    df["hour"] = t.dt.hour
    df["weekday"] = t.dt.dayofweek
    df["day_type"] = df.weekday.map(lambda d: "weekend" if d >= 5 else "weekday")
    return df.drop(columns="slot").reset_index(drop=True)
