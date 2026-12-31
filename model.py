"""can line, time and weather predict how late a train is?

  python model.py

each row is one train in one 10 min slot. each of the last 7 days gets predicted using only what
had been logged when that day started, so nothing is ever tested on a day it trained on. a train
only drops out of training once it had already sat stuck for 2 hours by then. the readings being
scored are cleaned with hindsight, the same as the charts.

four guesses, all scored on the same readings:
  on_time      every train is on time
  line_median  the line's middle delay so far
  line_mean    the line's average delay so far
  model        gradient boosted trees on line, hour, day of week, rain, temperature and wind

most readings are exactly on time, so guessing zero gets a small average miss while missing
every late train. that's why each guess also gets scored on the trains 5 or more minutes late:
how many it caught, and how many of its late calls were wrong.

the weather is the forecast that was out before the day started (weather.py), for the days it
trains on as well as the day it predicts. some readings can have no forecast, so each test day
says how many had one, and the guesses are also compared on just those.

a second test asks how late the same train will be 10, 20 and 30 minutes from now, once you can
see how late it is at the moment. it only counts trains that moved stop in the last 10 minutes,
so ones the feed lists before they set off stay out. it compares guessing on time, guessing no
change, and a model that predicts the change.
"""
import hashlib
import json
import os
import platform

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_info

import weather
from data_io import STALE, hour_start, load_readings

WEATHER = ["rain_mm", "temp_c", "wind_kmh"]
FEATURES = ["line_code", "hour", "weekday"] + WEATHER
TEST_DAYS = 7
LATE = 5  # minutes
AHEAD = (10, 20, 30)  # minutes
AHEAD_FEATURES = ["line_code", "delay_min", "change", "stop_seq", "hour", "weekday"]


def build(df: pd.DataFrame, forecasts: pd.DataFrame) -> pd.DataFrame:
    df = df.assign(hour_start=hour_start(df.time))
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
        "late_calls": int(called.sum()),
        "late_right": int((called & late).sum()),
    }


def table(part: pd.DataFrame, features: list, codes: list) -> np.ndarray:
    """the features, with one yes/no column for each line in place of line_code.
    scikit-learn's own category split orders tied lines differently on Windows and Linux"""
    lines = np.column_stack([part.line_code.to_numpy() == c for c in codes])
    return np.column_stack([lines, part[features[1:]].to_numpy(float)])


def guesses(train: pd.DataFrame, test: pd.DataFrame) -> pd.DataFrame:
    by_line = train.groupby("line_name").delay_min
    codes = sorted(set(train.line_code) | set(test.line_code))
    m = HistGradientBoostingRegressor(max_iter=200, learning_rate=0.05, random_state=0)
    m.fit(table(train, FEATURES, codes), train.delay_min)
    return pd.DataFrame({
        "on_time": 0.0,
        "line_median": test.line_name.map(by_line.median()).fillna(train.delay_min.median()),
        "line_mean": test.line_name.map(by_line.mean()).fillna(train.delay_min.mean()),
        "model": m.predict(table(test, FEATURES, codes)),
    }, index=test.index)


def known_by(df: pd.DataFrame, day) -> pd.DataFrame:
    """what you had when that day started, cleaned the way you could have cleaned it then"""
    cutoff = pd.Timestamp(day).tz_localize("Australia/Sydney").timestamp()
    df = df[df.polled_at < cutoff]
    return df[~(df.stuck_at < cutoff)] if "stuck_at" in df else df

def settled(df: pd.DataFrame) -> pd.DataFrame:
    """what's left once the whole run has been seen. this is what gets scored"""
    return df[df.stuck_at.isna()] if "stuck_at" in df else df

def evaluate(df: pd.DataFrame) -> dict:
    seen = settled(df)
    day = seen.time.dt.date
    days = sorted(day.unique())[1:][-TEST_DAYS:]
    got = []
    for d in days:
        train = known_by(df, d)
        if len(train):  # a day with nothing before it to learn from can't be tested
            got.append(guesses(train, seen[day == d]))
    if not got:
        raise SystemExit("Not enough readings yet to test anything.")
    g = pd.concat(got)
    days = sorted(seen.time.loc[g.index].dt.date.unique())
    test = df.loc[g.index]
    # a day can have no forecast, or only part of one. count it, and compare the guesses on
    # the readings that have one as well as on all of them
    covered = test[WEATHER].notna().all(axis=1)
    per_day = covered.groupby(test.time.dt.date).agg(["size", "sum"])
    # the live view leaves out a report older than 15 minutes. score the readings that pass that
    # rule on their own, and count apart the ones that don't say when they were reported
    said = test.updated_at if "updated_at" in test else pd.Series(np.nan, index=test.index)
    age = (test.polled_at - said).where(said > 0)
    fresh = age <= STALE
    return {
        "test_days": len(days), "test_rows": int(len(test)),
        "test_from": str(test.time.min()), "test_to": str(test.time.max()),
        "late_rows": int((test.delay_min >= LATE).sum()),
        "scores": {name: score(test.delay_min, g[name]) for name in g},
        "coverage": [{"day": str(d), "rows": int(r["size"]), "with_forecast": int(r["sum"])}
                     for d, r in per_day.iterrows()],
        "covered_rows": int(covered.sum()),
        "covered_late_rows": int((test.delay_min[covered] >= LATE).sum()),
        "covered_scores": {name: score(test.delay_min[covered], g[name][covered]) for name in g}
                          if covered.any() else None,
        "freshness": {"fresh_rows": int(fresh.sum()), "old_rows": int((age > STALE).sum()),
                      "unknown_rows": int(age.isna().sum()),
                      "fresh_scores": {name: score(test.delay_min[fresh], g[name][fresh]) for name in g}
                                      if fresh.any() else None},
    }


def ahead_pairs(df: pd.DataFrame, minutes: int) -> pd.DataFrame:
    """readings from trains on the move, next to how late the same train is later"""
    if "line_code" not in df:
        df = df.assign(line_code=df.line_name.astype("category").cat.codes)
    if "updated_at" in df:  # a report known to be old says nothing about where the train is now
        df = df[~((df.updated_at > 0) & (df.polled_at - df.updated_at > STALE))]
    df = df.assign(day=df.time.dt.date, slot=df.polled_at // 600)
    same = ["trip_id", "day", "slot"]
    before = df[same + ["delay_min", "stop_id"]].rename(columns={"delay_min": "before", "stop_id": "stop_before"})
    later = df[same + ["delay_min"]].rename(columns={"delay_min": "later"})
    p = df.merge(before.assign(slot=before.slot + 1), on=same)
    p = p[p.stop_id != p.stop_before]
    p = p.merge(later.assign(slot=later.slot - minutes // 10), on=same)
    return p.assign(change=p.delay_min - p.before)


def fingerprint(frame: pd.DataFrame) -> str:
    """the same rows in any order give the same code, so two computers can be compared"""
    text = frame.sort_values(list(frame.columns)).to_csv(index=False, float_format="%.4f", lineterminator="\n")
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def environment() -> dict:
    """what produced the numbers. a rerun that differs can start here"""
    openmp = [p["num_threads"] for p in threadpool_info() if p["user_api"] == "openmp"]
    return {"python": platform.python_version(), "system": platform.system(), "numpy": np.__version__,
            "pandas": pd.__version__, "scikit-learn": sklearn.__version__, "openmp_threads": max(openmp, default=1)}


def evaluate_ahead(df: pd.DataFrame) -> dict:
    out = {}
    # number the lines once, so a training set with a line missing still agrees with the test set
    df = df.assign(line_code=df.line_name.astype("category").cat.codes)
    for minutes in AHEAD:
        p = ahead_pairs(settled(df), minutes)
        days = sorted(p.day.unique())[1:][-TEST_DAYS:]
        got, daily = [], []
        for d in days:
            train, test = ahead_pairs(known_by(df, d), minutes), p[p.day == d]
            if train.empty or test.empty:
                continue
            codes = sorted(set(train.line_code) | set(test.line_code))
            m = HistGradientBoostingRegressor(loss="absolute_error", max_iter=200, learning_rate=0.05,
                                              random_state=0)
            m.fit(table(train, AHEAD_FEATURES, codes), train.later - train.delay_min)
            got.append(test.assign(model=test.delay_min + m.predict(table(test, AHEAD_FEATURES, codes))))
            daily.append({"day": str(d), "train_rows": int(len(train)),
                          "train_code": fingerprint(train[AHEAD_FEATURES + ["later"]]),
                          "prediction_code": fingerprint(got[-1][AHEAD_FEATURES + ["later", "model"]]),
                          "trees": int(m.n_iter_)})
        if not got:  # too little data for this gap yet. the others can still be reported
            out[str(minutes)] = {"test_days": 0, "test_rows": 0, "late_rows": 0, "scores": None}
            continue
        t = pd.concat(got)
        guess = {"on_time": t.later * 0, "same_as_now": t.delay_min, "model": t.model}
        out[str(minutes)] = {
            "test_days": len(got), "test_rows": int(len(t)),
            "late_rows": int((t.later >= LATE).sum()),
            "scores": {name: score(t.later, g) for name, g in guess.items()},
            "daily": daily,
        }
    return out


def main():
    df = build(load_readings(keep_stuck=True), weather.load_forecasts())
    if df.time.dt.date.nunique() < 2 or len(df) < 500:
        raise SystemExit("Not enough readings yet to train anything.")
    r = evaluate(df)
    r["ahead"] = evaluate_ahead(df)
    r["environment"] = environment()
    print(f"Tested on {r['test_rows']:,} readings over {r['test_days']} days "
          f"({r['test_from'][:16]} to {r['test_to'][:16]}), {r['late_rows']:,} of them 5+ min late")
    print(pd.DataFrame(r["scores"]).T.to_string())
    if r["covered_scores"]:
        print(f"\nOnly the {r['covered_rows']:,} readings that had a forecast")
        print(pd.DataFrame(r["covered_scores"]).T.to_string())
    print(pd.DataFrame(r["coverage"]).to_string(index=False))
    for minutes, a in r["ahead"].items():
        if not a["scores"]:
            print(f"\n{minutes} minutes ahead: not enough readings yet")
            continue
        print(f"\n{minutes} minutes ahead, {a['test_rows']:,} readings")
        print(pd.DataFrame(a["scores"]).T.to_string())
    os.makedirs("summary", exist_ok=True)
    with open("summary/model.json", "w") as f:
        json.dump(r, f, indent=1)


if __name__ == "__main__":
    main()
