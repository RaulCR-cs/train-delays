"""what the trains are doing right now, straight from the live feed"""
import os
import time

import pandas as pd
import requests
from google.transit import gtfs_realtime_pb2

from data_io import COLUMNS, MIXED_UP, as_live
from logger import FEED_STALE, URL, parse


def snapshot(key: str, routes="routes.csv"):
    """one row per train running now (line, line name and delay in minutes), and when the feed was made"""
    r = requests.get(URL, headers={"Authorization": f"apikey {key}"}, timeout=20)
    r.raise_for_status()
    return trains(r.content, routes), feed_time(r.content)

def feed_time(raw: bytes) -> pd.Timestamp:
    feed = gtfs_realtime_pb2.FeedMessage(); feed.ParseFromString(raw)
    made = feed.header.timestamp or int(time.time())
    return pd.Timestamp(made, unit="s", tz="UTC").tz_convert("Australia/Sydney")


def label(line, line_name):
    """T lines go by their code, the others by a short version of their name"""
    if line.startswith("T"):
        return line
    return line_name.removesuffix(" Line").removesuffix(" Train Services")


def trains(raw: bytes, routes="routes.csv") -> pd.DataFrame:
    df = pd.DataFrame(list(parse(raw)), columns=COLUMNS[1:])
    # ages are counted from now, the same as the logger does it. a feed that has stopped
    # updating shows no trains
    df["polled_at"] = int(time.time())
    if time.time() - feed_time(raw).timestamp() > FEED_STALE:
        df = df.iloc[:0]
    df = as_live(df).copy()
    df["delay_min"] = pd.to_numeric(df.arrival_delay.fillna(df.departure_delay)) / 60
    df = df[df.delay_min.notna() & (df.delay_min.abs() <= MIXED_UP)].drop_duplicates("trip_id")
    if os.path.exists(routes):
        df = df.merge(pd.read_csv(routes), on="route_id", how="left")
        df = df[df.line.notna()]
    else:
        df["line"] = df["line_name"] = df.route_id
    return df[["trip_id", "line", "line_name", "delay_min"]].reset_index(drop=True)
