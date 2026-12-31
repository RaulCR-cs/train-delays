"""hourly sydney weather estimates from open-meteo (free, no key), saved to weather.csv

  python weather.py            # fills in every hour from the first reading to now

open-meteo's forecast endpoint also gives the last few days, so running this at least once a
week keeps weather.csv complete. it asks for one point in central sydney, near observatory
hill. the numbers come out of weather models, so they're an estimate and not a gauge reading,
and one point can't say what fell on each line.

times are asked for in utc and turned into sydney time here, so both of the 2 am hours on
the night the clocks go back are kept.

open-meteo stamps rain with the end of the hour it fell in: 11:00 means 10:00 to 11:00. so the
rain moves back an hour here, and hour_start 10:00 holds the rain from 10:00 to 11:00.
temperature and wind are readings at the stamped time, so they stay.

weather.csv is open-meteo's later estimate of each hour, which is what the chart compares
delays with. the model can't use that, since nobody has it in advance. forecast.csv holds the
ECMWF run from the day before each day (two before if that one is missing), with when it was issued and when it could be had.

open-meteo sometimes says it's too busy. each request gets a few tries, and if they all fail
the old weather.csv stays as it is, so the rest of the summary can still run.
"""
import os
import time

import pandas as pd
import requests

URL = "https://api.open-meteo.com/v1/forecast"
SYDNEY = {"latitude": -33.86, "longitude": 151.21}
FIELDS = ["precipitation", "temperature_2m", "wind_speed_10m"]
OUT = "weather.csv"
RUNS_URL = "https://single-runs-api.open-meteo.com/v1/forecast"
FORECASTS = "forecast.csv"
ATTEMPTS = 4
BUSY = (429, 500, 502, 503, 504)  # worth another try
# open-meteo doesn't say when a run came out, so allow 12 hours to be safe
DELAY = pd.Timedelta("12h")


def get(url, params):
    """requests.get with a few more tries, waiting longer each time"""
    for attempt in range(1, ATTEMPTS + 1):
        try:
            r = requests.get(url, params=params, timeout=30)
            r.raise_for_status()
            return r
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as err:
            status = getattr(err.response, "status_code", None)
            if attempt == ATTEMPTS or (status is not None and status not in BUSY):
                raise
            time.sleep(10 * 2 ** (attempt - 1))

def fetch(past_days: int = 14) -> pd.DataFrame:
    params = dict(SYDNEY, hourly=",".join(FIELDS), past_days=past_days, forecast_days=1,
                  timezone="GMT")
    return from_response(get(URL, params).json())


def from_response(body: dict) -> pd.DataFrame:
    h = body["hourly"]
    df = pd.DataFrame({"hour_start": h["time"], **{f: h[f] for f in FIELDS}})
    df = df.rename(columns={"precipitation": "rain_mm", "temperature_2m": "temp_c", "wind_speed_10m": "wind_kmh"})
    df["rain_mm"] = df.rain_mm.shift(-1)
    if body.get("timezone") == "GMT":
        df["hour_start"] = pd.to_datetime(df.hour_start, utc=True).dt.tz_convert("Australia/Sydney")
        return df
    df["hour_start"] = pd.to_datetime(df.hour_start).dt.tz_localize("Australia/Sydney", ambiguous="NaT",
                                                                    nonexistent="NaT")
    return df.dropna(subset=["hour_start"])


def merge(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """new rows win over old ones for the same hour (forecast hours get swapped for measured ones)"""
    both = pd.concat([old, new], ignore_index=True)
    return both.drop_duplicates("hour_start", keep="last").sort_values("hour_start").reset_index(drop=True)


def load(path=OUT) -> pd.DataFrame:
    if not os.path.exists(path):
        return pd.DataFrame(columns=["hour_start", "rain_mm", "temp_c", "wind_kmh"])
    df = pd.read_csv(path)
    df["hour_start"] = pd.to_datetime(df.hour_start, utc=True).dt.tz_convert("Australia/Sydney")
    return df


def from_run(body: dict, day, back: int = 1) -> pd.DataFrame:
    """one day's hours out of the run started at 00:00 UTC, `back` days earlier"""
    df = from_response(body)
    df = df[df.hour_start.dt.date == day].dropna(subset=["rain_mm"])
    issued = pd.Timestamp(day, tz="UTC") - pd.Timedelta(days=back)
    return df.assign(issued=issued, available=issued + DELAY)

def fetch_run(day) -> pd.DataFrame:
    """the run from the day before, or the one before that if the service never got it"""
    for back in (1, 2):
        run = pd.Timestamp(day) - pd.Timedelta(days=back)
        params = dict(SYDNEY, hourly=",".join(FIELDS), models="ecmwf_ifs025", forecast_days=3,
                      run=f"{run:%Y-%m-%d}T00:00", timezone="GMT")
        try:
            return from_run(get(RUNS_URL, params).json(), day, back)
        except requests.HTTPError as err:
            # 400 is the service saying it hasn't got that run; anything else is worth waiting out
            if back == 2 or getattr(err.response, "status_code", None) != 400:
                raise

def as_of(fc: pd.DataFrame) -> pd.DataFrame:
    """for each hour, the newest run that was out before that day started"""
    fc = fc[fc.available <= fc.hour_start.dt.normalize()]
    return fc.sort_values("issued").drop_duplicates("hour_start", keep="last").sort_values("hour_start")

def load_forecasts(path=FORECASTS) -> pd.DataFrame:
    if not os.path.exists(path):
        return pd.DataFrame(columns=["hour_start", "rain_mm", "temp_c", "wind_kmh", "issued", "available"])
    df = pd.read_csv(path)
    for col in ("hour_start", "issued", "available"):
        df[col] = pd.to_datetime(df[col], utc=True).dt.tz_convert("Australia/Sydney")
    return df

def hours_in(day) -> int:
    """24, or 23 and 25 on the days the clocks change"""
    start = pd.Timestamp(day).tz_localize("Australia/Sydney")
    return len(pd.date_range(start, start + pd.DateOffset(days=1), freq="h", inclusive="left"))

def update_forecasts(days) -> None:
    fc = load_forecasts()
    have = fc.dropna(subset=["rain_mm", "temp_c", "wind_kmh"]).hour_start.dt.date.value_counts().to_dict() if len(fc) else {}
    # a day with only some of its hours gets asked for again, the same as a missing one
    for day in sorted(d for d in set(days) if have.get(d, 0) < hours_in(d)):
        try:
            new = fetch_run(day)
        except requests.RequestException as e:
            print(f"no forecast run for {day} yet ({type(e).__name__})")
            continue
        if len(new) < have.get(day, 0):
            continue
        if not fc.empty:
            new = pd.concat([fc[fc.hour_start.dt.date != day], new], ignore_index=True)
        fc = new
    fc.sort_values("hour_start").to_csv(FORECASTS, index=False)
    print(f"forecast.csv: {len(fc)} hours")

def main():
    now = pd.Timestamp.now(tz="UTC").floor("h")
    old = load()
    try:
        df = merge(old, fetch())
    except requests.RequestException as e:
        upto = old.hour_start.max() if len(old) else "nothing yet"
        print(f"couldn't update the weather ({type(e).__name__}). keeping what's there, up to {upto}")
        df = old
    else:
        df = df[df.hour_start < now]  # finished hours only, the rest is still a forecast
        df.to_csv(OUT, index=False)
    if df.empty:
        return
    update_forecasts(df.hour_start.dt.date)
    print(f"weather.csv: {len(df)} hours, {df.hour_start.min()} to {df.hour_start.max()}, "
          f"{(df.rain_mm > 0).sum()} with rain")


if __name__ == "__main__":
    main()
