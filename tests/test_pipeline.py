import os
import sqlite3
import tempfile
import unittest

import pandas as pd

import logger
import weather
from data_io import tidy
from model import build, evaluate


class Logger(unittest.TestCase):
    def test_parse_keeps_next_stop_only(self):
        rows = list(logger.parse(logger.fake_feed()))
        self.assertEqual([r[1] for r in rows], ["T1", "T4", "T8"])
        self.assertEqual(rows[2][4], 300)

    def test_csv_and_db_outputs(self):
        with tempfile.TemporaryDirectory() as d:
            path = logger.save_csv([(1, "a", "T1", "s", 1, 60, 60)], d, 1797038918)
            logger.save_csv([(2, "b", "T1", "s", 1, 0, 0)], d, 1797038918)
            df = pd.read_csv(path)
            self.assertEqual(list(df.columns), logger.HEADER)
            self.assertEqual(len(df), 2)
            db = sqlite3.connect(os.path.join(d, "t.db")); logger.init(db)
            self.assertEqual(logger.poll(db, None, demo=True), 3)
            db.close()


def readings(n_slots=40, trips=("t1", "t2"), every=60):
    rows = []
    start = 1797000000
    for k in range(n_slots * 600 // every):
        for i, trip in enumerate(trips):
            rows.append((start + k * every, trip, "T1" if i == 0 else "T4", "s", 1, 60 * (i + 1), None))
    return pd.DataFrame(rows, columns=logger.HEADER)


class DataIO(unittest.TestCase):
    def test_one_reading_per_train_per_slot(self):
        df = tidy(readings(n_slots=3), routes=None)
        self.assertEqual(len(df), 6)  # 2 trains x 3 slots, from 60 polls
        self.assertEqual(sorted(df.delay_min.unique()), [1.0, 2.0])
        self.assertTrue((df.hour >= 0).all())


class Weather(unittest.TestCase):
    body = {"hourly": {"time": ["2026-12-12T09:00", "2026-12-12T10:00"],
                       "precipitation": [0.0, 1.2], "temperature_2m": [22.1, 21.0],
                       "wind_speed_10m": [10.0, 12.0]}}

    def test_parse_and_merge(self):
        new = weather.from_response(self.body)
        self.assertEqual(list(new.columns), ["hour_start", "rain_mm", "temp_c", "wind_kmh"])
        old = new.assign(rain_mm=0.0)
        merged = weather.merge(old, new)
        self.assertEqual(len(merged), 2)
        self.assertEqual(merged.rain_mm.tolist(), [0.0, 1.2])


class Model(unittest.TestCase):
    def test_runs_and_scores(self):
        df = build(tidy(readings(n_slots=60, trips=("a", "b", "c")), routes=None), pd.DataFrame())
        r = evaluate(df)
        self.assertGreater(r["test_rows"], 0)
        self.assertGreaterEqual(r["baseline_mae"], 0)


if __name__ == "__main__":
    unittest.main()
