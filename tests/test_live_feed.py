import os
import sqlite3
import tempfile
import subprocess
import sys
import time
import unittest
from unittest import mock

import pandas as pd

import live
import logger

def feed(age):
    """the made up feed, with every timestamp `age` seconds old"""
    f = logger.gtfs_realtime_pb2.FeedMessage()
    f.ParseFromString(logger.fake_feed())
    f.header.timestamp = int(time.time()) - age
    for e in f.entity:
        e.trip_update.timestamp = f.header.timestamp
    return f.SerializeToString()

class FrozenFeed(unittest.TestCase):
    def test_the_logger_runs_without_pandas(self):
        # the logging action installs only requests, the protobuf bindings and python-dotenv
        code = "import sys; sys.modules['pandas'] = None; import logger"
        self.assertEqual(subprocess.run([sys.executable, "-c", code]).returncode, 0)

    def test_a_fresh_feed_is_shown(self):
        self.assertEqual(len(live.trains(feed(30), routes="none.csv")), 3)

    def test_a_frozen_feed_is_not_shown_as_live(self):
        self.assertEqual(len(live.trains(feed(3600), routes="none.csv")), 0)

    def test_the_logger_does_not_save_a_frozen_feed_as_new(self):
        with mock.patch.object(logger, "fetch_feed", return_value=feed(3600)), tempfile.TemporaryDirectory() as d:
            with self.assertRaises(ValueError):
                logger.poll(None, "key", False, csv_dir=d)
            self.assertEqual(os.listdir(d), [])

    def test_the_app_says_how_old_the_feed_is(self):
        import streamlit
        from streamlit.testing.v1 import AppTest
        old = pd.Timestamp.now(tz="Australia/Sydney") - pd.Timedelta(hours=1)
        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        empty = live.trains(feed(3600), routes="none.csv")
        with mock.patch.object(live, "snapshot", lambda key, routes: (empty, old)), \
                mock.patch.dict(os.environ, {"TFNSW_API_KEY": "made up"}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        self.assertIn(f"last updated at {old:%H:%M}", " ".join(w.value for w in at.warning))

if __name__ == "__main__":
    unittest.main()
