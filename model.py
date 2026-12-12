"""Can line, time and weather predict how late a train is?

  python model.py

Each row is one train in one 10 minute slot. The last quarter of the time range is held
back as the test set, so the model is always predicting hours it hasn't seen.

Two guesses are compared on that test set:
  baseline  the line's average delay in the training data
  model     gradient boosted trees on line, hour, day of week, rain, temperature and wind

The score is mean absolute error in minutes. A model that can't beat the baseline isn't
learning anything useful yet, and with only a few days of data that's the likely result.
"""
import json
import os

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import mean_absolute_error

import weather
from data_io import load_readings

FEATURES = ["line_code", "hour", "weekday", "rain_mm", "temp_c", "wind_kmh"]


def build(df: pd.DataFrame, wx: pd.DataFrame) -> pd.DataFrame:
    df = df.assign(hour_start=df.time.dt.floor("h"))
    if len(wx):
        df = df.merge(wx, on="hour_start", how="left")
    for col in ("rain_mm", "temp_c", "wind_kmh"):
        if col not in df:
            df[col] = np.nan
    df["line_code"] = df.line.astype("category").cat.codes
    return df


def split(df: pd.DataFrame, test_share=0.25):
    cut = df.time.quantile(1 - test_share)
    return df[df.time < cut], df[df.time >= cut]


def evaluate(df: pd.DataFrame) -> dict:
    train, test = split(df)
    line_mean = train.groupby("line").delay_min.mean()
    base = test.line.map(line_mean).fillna(train.delay_min.mean())
    m = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, categorical_features=[0],
                                      random_state=0)
    m.fit(train[FEATURES], train.delay_min)
    pred = m.predict(test[FEATURES])
    return {
        "train_rows": int(len(train)), "test_rows": int(len(test)),
        "test_from": str(test.time.min()), "test_to": str(test.time.max()),
        "baseline_mae": round(float(mean_absolute_error(test.delay_min, base)), 3),
        "model_mae": round(float(mean_absolute_error(test.delay_min, pred)), 3),
    }


def main():
    df = build(load_readings(), weather.load())
    if len(df) < 500:
        raise SystemExit("Not enough readings yet to train anything.")
    r = evaluate(df)
    better = (1 - r["model_mae"] / r["baseline_mae"]) * 100
    r["model_vs_baseline_pct"] = round(better, 1)
    print(f"Trained on {r['train_rows']:,} readings, tested on {r['test_rows']:,} "
          f"({r['test_from'][:16]} to {r['test_to'][:16]})")
    print(f"Baseline (line average): off by {r['baseline_mae']:.2f} min on average")
    print(f"Model:                   off by {r['model_mae']:.2f} min on average "
          f"({better:+.1f}% vs baseline)")
    os.makedirs("summary", exist_ok=True)
    with open("summary/model.json", "w") as f:
        json.dump(r, f, indent=1)


if __name__ == "__main__":
    main()
