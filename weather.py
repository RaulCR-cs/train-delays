"""Hourly Sydney weather from Open-Meteo (free, no key), saved to weather.csv.

  python weather.py            # fills in every hour from the first reading to now

Open-Meteo's forecast endpoint also returns the last few days, so running this at least
once a week keeps weather.csv complete. Observatory Hill is the point used.
"""
import os

import pandas as pd
import requests

URL = "https://api.open-meteo.com/v1/forecast"
SYDNEY = {"latitude": -33.86, "longitude": 151.21}
FIELDS = ["precipitation", "temperature_2m", "wind_speed_10m"]
OUT = "weather.csv"


def fetch(past_days: int = 14) -> pd.DataFrame:
    params = dict(SYDNEY, hourly=",".join(FIELDS), past_days=past_days, forecast_days=1,
                  timezone="Australia/Sydney")
    r = requests.get(URL, params=params, timeout=30)
    r.raise_for_status()
    return from_response(r.json())


def from_response(body: dict) -> pd.DataFrame:
    h = body["hourly"]
    df = pd.DataFrame({"hour_start": h["time"], **{f: h[f] for f in FIELDS}})
    df = df.rename(columns={"precipitation": "rain_mm", "temperature_2m": "temp_c", "wind_speed_10m": "wind_kmh"})
    df["hour_start"] = pd.to_datetime(df.hour_start).dt.tz_localize("Australia/Sydney", ambiguous="NaT",
                                                                    nonexistent="NaT")
    return df.dropna(subset=["hour_start"])


def merge(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    """New rows win over old ones for the same hour (forecast hours get replaced by measured ones)."""
    both = pd.concat([old, new], ignore_index=True)
    return both.drop_duplicates("hour_start", keep="last").sort_values("hour_start").reset_index(drop=True)


def load(path=OUT) -> pd.DataFrame:
    if not os.path.exists(path):
        return pd.DataFrame(columns=["hour_start", "rain_mm", "temp_c", "wind_kmh"])
    df = pd.read_csv(path)
    df["hour_start"] = pd.to_datetime(df.hour_start, utc=True).dt.tz_convert("Australia/Sydney")
    return df


def main():
    now = pd.Timestamp.now(tz="Australia/Sydney").floor("h")
    df = merge(load(), fetch())
    df = df[df.hour_start <= now]  # keep measured hours only
    df.to_csv(OUT, index=False)
    print(f"weather.csv: {len(df)} hours, {df.hour_start.min()} to {df.hour_start.max()}, "
          f"{(df.rain_mm > 0).sum()} with rain")


if __name__ == "__main__":
    main()
