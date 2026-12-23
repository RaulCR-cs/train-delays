"""load every delay reading i have, from the local db and the github action's CSVs.

the laptop logger polls every minute and the action every 10, so a train the laptop saw would
count ten times as much. to weigh them the same each train keeps one reading per 10 min slot.
"""
import glob
import os
import sqlite3

import pandas as pd

COLUMNS = ["polled_at", "trip_id", "route_id", "stop_id", "stop_seq", "arrival_delay", "departure_delay"]
SLOT = 600  # seconds
FROZEN = 2 * 3600  # same stop, same delay for this long means the feed forgot to drop the trip
MIXED_UP = 12 * 60  # minutes. nothing runs this late, the feed has the day wrong


def interval_count(first, last):
    """count the 10 min slots the observations touch, both ends included"""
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
    # files with only number ids load as ints and the rest as text, and 214074 != "214074"
    df["stop_id"] = df.stop_id.astype(str)
    df["slot"] = df.polled_at // SLOT
    df["delay_min"] = df.arrival_delay.where(df.arrival_delay.notna(), pd.to_numeric(df.departure_delay)) / 60
    df = df[df.delay_min.notna() & (df.delay_min.abs() <= MIXED_UP)]
    # the feed sometimes lists a train twice at the same moment, so sort on enough columns to
    # always keep the same one
    order = ["polled_at", "trip_id", "stop_seq", "stop_id", "delay_min"]
    df = df.sort_values(order).drop_duplicates(["trip_id", "slot"])
    df = df.sort_values(["trip_id", "polled_at"])
    prev = df.groupby("trip_id")[["stop_id", "delay_min", "polled_at"]].shift()
    moved = (df.stop_id != prev.stop_id) | (df.delay_min.round(2) != prev.delay_min.round(2)) | (df.polled_at - prev.polled_at > 3600)
    same = df.groupby(moved.cumsum()).polled_at.transform(lambda t: t.max() - t.min())
    df = df[same <= FROZEN].sort_values(["polled_at", "trip_id"])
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
