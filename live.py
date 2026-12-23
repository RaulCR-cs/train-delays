"""what the trains are doing right now, straight from the live feed"""
import os

import pandas as pd
import requests
from google.transit import gtfs_realtime_pb2

from logger import URL, parse

STALE = 15 * 60  # a train that hasn't updated in this long is probably stuck in the feed


def snapshot(key: str, routes="routes.csv") -> pd.DataFrame:
    """one row per train running now: line, line name and delay in minutes"""
    r = requests.get(URL, headers={"Authorization": f"apikey {key}"}, timeout=20)
    r.raise_for_status()
    return trains(r.content, routes)


def label(line, line_name):
    """T lines go by their code, the others by a short version of their name"""
    if line.startswith("T"):
        return line
    return line_name.removesuffix(" Line").removesuffix(" Train Services")


def trains(raw: bytes, routes="routes.csv") -> pd.DataFrame:
    feed = gtfs_realtime_pb2.FeedMessage(); feed.ParseFromString(raw)
    fresh = {e.trip_update.trip.trip_id for e in feed.entity if e.HasField("trip_update")
             and (not e.trip_update.timestamp or feed.header.timestamp - e.trip_update.timestamp <= STALE)}
    cols = ["trip_id", "route_id", "stop_id", "stop_seq", "arrival_delay", "departure_delay"]
    df = pd.DataFrame(list(parse(raw)), columns=cols)
    df = df[df.trip_id.isin(fresh)].copy()
    df["delay_min"] = df.arrival_delay.fillna(df.departure_delay) / 60
    df = df[df.delay_min.notna()].drop_duplicates("trip_id")
    if os.path.exists(routes):
        df = df.merge(pd.read_csv(routes), on="route_id", how="left")
        df = df[df.line.notna()]
    else:
        df["line"] = df["line_name"] = df.route_id
    return df[["trip_id", "line", "line_name", "delay_min"]].reset_index(drop=True)
