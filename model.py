"""can line, time and weather predict how late a train is?

  python model.py

each row is one train in one 10 min slot. each of the last 7 days gets predicted using only the
days before it, so nothing is ever tested on a day it trained on.

four guesses, all scored on the same readings:
  on_time      every train is on time
  line_median  the line's middle delay so far
  line_mean    the line's average delay so far
  model        gradient boosted trees on line, hour, day of week, rain, temperature and wind

most readings are exactly on time, so guessing zero gets a small average miss while missing
every late train. that's why each guess also gets scored on the trains 5 or more minutes late:
how many it caught, and how many of its late calls were wrong.

the weather is the forecast that was out before the day started (weather.py), for the days it
trains on as well as the day it predicts.
"""
import json
import os

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

import weather
from data_io import load_readings

FEATURES = ["line_code", "hour", "weekday", "rain_mm", "temp_c", "wind_kmh"]
TEST_DAYS = 7
LATE = 5  # minutes


def build(df: pd.DataFrame, forecasts: pd.DataFrame) -> pd.DataFrame:
    df = df.assign(hour_start=df.time.dt.floor("h"))
    if len(forecasts):
        wx = weather.as_of(forecasts)[["hour_start", "rain_mm", "temp_c", "wind_kmh"]]
        df = df.merge(wx, on="hour_start", how="left")
    for col in ("rain_mm", "temp_c", "wind_kmh"):
        if col not in df:
            df[col] = np.nan
    df["line_code"] = df.line_name.astype("category").cat.codes  # T1 is two lines, so use the name
    return df


def score(actual: pd.Series, guess: pd.Series) -> dict:
    miss = guess - actual
    late, called = actual >= LATE, guess >= LATE
    return {
        "mae": round(float(miss.abs().mean()), 3),
        "rmse": round(float((miss ** 2).mean() ** 0.5), 3),
        "late_caught_pct": round(float(called[late].mean() * 100), 1) if late.any() else None,
        "late_wrong_pct": round(float((~late)[called].mean() * 100), 1) if called.any() else None,
    }


def guesses(train: pd.DataFrame, test: pd.DataFrame) -> pd.DataFrame:
    by_line = train.groupby("line_name").delay_min
    m = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, categorical_features=[0],
                                      random_state=0)
    m.fit(train[FEATURES], train.delay_min)
    return pd.DataFrame({
        "on_time": 0.0,
        "line_median": test.line_name.map(by_line.median()).fillna(train.delay_min.median()),
        "line_mean": test.line_name.map(by_line.mean()).fillna(train.delay_min.mean()),
        "model": m.predict(test[FEATURES]),
    }, index=test.index)


def evaluate(df: pd.DataFrame) -> dict:
    day = df.time.dt.date
    days = sorted(day.unique())[1:][-TEST_DAYS:]
    g = pd.concat([guesses(df[day < d], df[day == d]) for d in days])
    test = df.loc[g.index]
    return {
        "test_days": len(days), "test_rows": int(len(test)),
        "test_from": str(test.time.min()), "test_to": str(test.time.max()),
        "late_rows": int((test.delay_min >= LATE).sum()),
        "scores": {name: score(test.delay_min, g[name]) for name in g},
    }


def main():
    df = build(load_readings(), weather.load_forecasts())
    if df.time.dt.date.nunique() < 2 or len(df) < 500:
        raise SystemExit("Not enough readings yet to train anything.")
    r = evaluate(df)
    print(f"Tested on {r['test_rows']:,} readings over {r['test_days']} days "
          f"({r['test_from'][:16]} to {r['test_to'][:16]}), {r['late_rows']:,} of them 5+ min late")
    print(pd.DataFrame(r["scores"]).T.to_string())
    os.makedirs("summary", exist_ok=True)
    with open("summary/model.json", "w") as f:
        json.dump(r, f, indent=1)


if __name__ == "__main__":
    main()
