import contextlib
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import pandas as pd

import data_io
import logger
import model
from tests.test_pipeline import runs

ROUTES = os.path.abspath("routes.csv")

class Demo(unittest.TestCase):
    def test_demo_readings_stay_out_of_the_real_database_and_can_be_read(self):
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d), \
                mock.patch("sys.argv", ["logger.py", "--demo"]), mock.patch.object(logger, "load_dotenv"):
            logger.main()
            self.assertFalse(os.path.exists(logger.DB))
            df = data_io.load_readings(db=logger.DEMO_DB, csv_dir="none", routes=ROUTES)
            self.assertEqual(len(df), 3)

    def test_demo_readings_cannot_go_into_the_daily_files(self):
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d), \
                mock.patch("sys.argv", ["logger.py", "--demo", "--csv", "out"]), \
                mock.patch.object(logger, "load_dotenv"):
            with self.assertRaises(SystemExit):
                logger.main()
            self.assertFalse(os.path.exists("out"))

class ThinData(unittest.TestCase):
    def test_a_horizon_with_no_pairs_is_marked_and_the_rest_still_report(self):
        real = model.ahead_pairs

        def pairs(df, minutes):
            p = real(df, minutes)
            return p.iloc[:0] if minutes == 30 else p

        with mock.patch.object(model, "ahead_pairs", pairs):
            r = model.evaluate_ahead(runs())
        self.assertIsNone(r["30"]["scores"])
        self.assertEqual(r["30"]["test_rows"], 0)
        self.assertIsNotNone(r["10"]["scores"])

    def test_a_day_with_nothing_to_learn_from_is_skipped(self):
        df = runs()
        first = min(df.time.dt.date)
        real = model.known_by

        def known_by(frame, day):
            seen = real(frame, day)
            return seen.iloc[:0] if day == sorted(frame.time.dt.date.unique())[1] else seen

        with mock.patch.object(model, "known_by", known_by):
            r = model.evaluate_ahead(df)
        self.assertEqual(r["10"]["test_days"], df.time.dt.date.nunique() - 2)

    def test_the_app_says_when_there_is_not_enough_data(self):
        import json
        import streamlit
        from streamlit.testing.v1 import AppTest
        real = json.load

        def load(f, **kw):
            out = real(f, **kw)
            if f.name.endswith("model.json"):
                out["ahead"]["30"] = {"test_days": 0, "test_rows": 0, "late_rows": 0, "scores": None}
            return out

        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        with mock.patch.object(json, "load", load), mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        self.assertIn("Not enough readings yet for 30 minutes ahead", " ".join(c.value for c in at.caption))

if __name__ == "__main__":
    unittest.main()
