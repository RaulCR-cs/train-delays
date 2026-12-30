"""load every delay reading i have, from the local db and the github action's CSVs.

the laptop logger polls every minute and the action every 10, so a train the laptop saw would
count ten times as much. to weigh them the same each train keeps one reading per 10 min slot.
"""
import contextlib
import glob
import os
import sqlite3

import pandas as pd

COLUMNS = ["polled_at", "trip_id", "route_id", "stop_id", "stop_seq", "arrival_delay", "departure_delay", "updated_at"]
SLOT = 600  # seconds
FROZEN = 2 * 3600  # same stop, same delay for this long means the feed forgot to drop the trip
MIXED_UP = 12 * 60  # minutes. anything over this looks like the feed mixing up the day, so it's left out
STALE = 15 * 60  # a train that hasn't reported in this long is probably stuck in the feed
USUAL_READINGS, USUAL_DAYS = 30, 3  # how much history a "normal day" needs


def hour_start(times: pd.Series) -> pd.Series:
    """the sydney hour each time falls in. rounded down in utc, because 2 am happens twice when the
    clocks go back and rounding in local time can't tell which one is meant"""
    return times.dt.tz_convert("UTC").dt.floor("h").dt.tz_convert("Australia/Sydney")

def interval_count(first, last):
    """count the 10 min slots the observations touch, both ends included"""
    return int(last.timestamp()) // SLOT - int(first.timestamp()) // SLOT + 1


def as_live(df: pd.DataFrame) -> pd.DataFrame:
    """the trains the live view would have counted: reported in the last 15 minutes, or no time given.
    rows logged before the report time was saved can't be checked, so they're left out"""
    age = df.polled_at - df.updated_at
    return df[df.updated_at.notna() & ((df.updated_at == 0) | (age <= STALE))]


def usual_rows(table: pd.DataFrame, hour, day_type) -> pd.DataFrame:
    """lines with enough matching history to say what a normal day looks like at this hour"""
    t = table[(table.hour == hour) & (table.day_type == day_type)]
    return t[(t.readings >= USUAL_READINGS) & (t.days >= USUAL_DAYS)]


def load_readings(db="delays.db", csv_dir="store/data", routes="routes.csv", keep_stuck=False) -> pd.DataFrame:
    parts = []
    if os.path.exists(db):
        with contextlib.closing(sqlite3.connect(db)) as con:
            parts.append(pd.read_sql("SELECT * FROM delays", con).reindex(columns=COLUMNS))
    for path in sorted(glob.glob(os.path.join(csv_dir, "*.csv*"))):
        parts.append(pd.read_csv(path).reindex(columns=COLUMNS))  # older files have no updated_at
    if not parts:
        return pd.DataFrame(columns=COLUMNS + ["line", "line_name", "delay_min", "time"])
    return tidy(pd.concat(parts, ignore_index=True), routes, keep_stuck)


def tidy(df: pd.DataFrame, routes="routes.csv", keep_stuck=False) -> pd.DataFrame:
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
    run = moved.cumsum()
    past = df.polled_at - df.groupby(run).polled_at.transform("min") > FROZEN
    # when a run first showed up as stuck, blank if it never did. the model needs the moment,
    # because at midnight you can't know a train will still be sitting there at 2 am
    df["stuck_at"] = df.polled_at.where(past).groupby(run).transform("min")
    if not keep_stuck:
        df = df[df.stuck_at.isna()].drop(columns="stuck_at")
    df = df.sort_values(["polled_at", "trip_id"])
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
