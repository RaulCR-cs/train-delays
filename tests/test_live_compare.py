import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import pandas as pd

import data_io
import live
import logger

OLD = ["polled_at", "trip_id", "route_id", "stop_id", "stop_seq", "arrival_delay", "departure_delay"]
NOW = 1797038918


def feed():
    f = logger.gtfs_realtime_pb2.FeedMessage()
    f.ParseFromString(logger.fake_feed())
    return f


class SavingUpdateTimes(unittest.TestCase):
    def test_each_train_keeps_when_it_last_reported(self):
        f = feed()
        trips = [e.trip_update for e in f.entity]
        trips[0].timestamp = 1000
        trips[1].ClearField("timestamp")
        rows = list(logger.parse(f.SerializeToString()))
        self.assertEqual((rows[0][6], rows[1][6]), (1000, 0))

    def test_a_day_file_started_the_old_way_stays_that_way(self):
        with tempfile.TemporaryDirectory() as d:
            path = logger.save_csv([(NOW, "a", "T1", "s", 1, 60, 60, NOW)], d, NOW)
            pd.DataFrame([(NOW, "a", "T1", "s", 1, 60, 60)], columns=OLD).to_csv(path, index=False)
            logger.save_csv([(NOW + 600, "b", "T1", "s", 1, 0, 0, NOW)], d, NOW)
            df = pd.read_csv(path)
            self.assertEqual(list(df.columns), OLD)
            self.assertEqual(list(df.trip_id), ["a", "b"])

    def test_an_old_database_gets_the_new_column(self):
        with tempfile.TemporaryDirectory() as d:
            db = sqlite3.connect(os.path.join(d, "t.db"))
            db.execute("CREATE TABLE delays (polled_at INT, trip_id TEXT, route_id TEXT, stop_id TEXT,"
                       " stop_seq INT, arrival_delay INT, departure_delay INT)")
            logger.init(db)
            self.assertEqual(logger.poll(db, None, demo=True), 3)
            db.close()

    def test_old_and_new_files_load_together(self):
        with tempfile.TemporaryDirectory() as d:
            pd.DataFrame([(NOW, "a", "T1", "s", 1, 60, 60)], columns=OLD).to_csv(
                os.path.join(d, "2026-01-01.csv"), index=False)
            logger.save_csv([(NOW + 600, "b", "T1", "s", 1, 0, 0, NOW + 590)], d, NOW + 600)
            df = data_io.load_readings(db="nope.db", csv_dir=d, routes=None).set_index("trip_id")
            self.assertTrue(pd.isna(df.updated_at["a"]))
            self.assertEqual(df.updated_at["b"], NOW + 590)


class LikeWithLike(unittest.TestCase):
    def test_history_uses_the_same_freshness_rule_as_the_live_view(self):
        df = pd.DataFrame({"trip_id": ["fresh", "stale", "no stamp", "never saved"],
                           "polled_at": [NOW] * 4,
                           "updated_at": [NOW - 60, NOW - 3600, 0, None]})
        self.assertEqual(list(data_io.as_live(df).trip_id), ["fresh", "no stamp"])

    def test_the_live_view_drops_day_mix_ups_like_the_history_does(self):
        f = feed()
        f.entity[0].trip_update.stop_time_update[0].arrival.delay = 13 * 3600
        for e in f.entity:
            e.trip_update.timestamp = f.header.timestamp
        df = live.trains(f.SerializeToString(), routes="missing.csv")
        self.assertNotIn(f.entity[0].trip_update.trip.trip_id, set(df.trip_id))
        self.assertEqual(len(df), len(f.entity) - 1)

    def test_a_normal_day_needs_a_few_days_of_matching_readings(self):
        from analyze import usual_table
        times = pd.to_datetime(["2026-12-21 08:00", "2026-12-22 08:00", "2026-12-23 08:00"]).tz_localize("Australia/Sydney")
        df = pd.DataFrame({"time": times.repeat(20), "line": "T1", "day_type": "weekday", "hour": 8,
                           "delay_min": 2.0})
        df["polled_at"] = [int(t.timestamp()) for t in df.time]
        df["updated_at"] = df.polled_at
        table = usual_table(df)
        self.assertEqual((table.readings.iloc[0], table.days.iloc[0]), (60, 3))
        self.assertEqual(data_io.usual_rows(table, 8, "weekday").line.tolist(), ["T1"])
        self.assertTrue(data_io.usual_rows(usual_table(df.head(40)), 8, "weekday").empty)

    def test_no_update_times_yet_means_an_empty_table(self):
        from analyze import usual_table
        df = pd.DataFrame(columns=["time", "line", "day_type", "hour", "delay_min", "polled_at", "updated_at"])
        table = usual_table(df)
        self.assertTrue(table.empty)
        self.assertIn("readings", table.columns)


class PredictionWording(unittest.TestCase):
    def test_score_counts_the_late_calls(self):
        from model import score
        s = score(pd.Series([0, 0, 6, 10]), pd.Series([0, 5, 0, 8]))
        self.assertEqual((s["late_calls"], s["late_right"]), (2, 1))

    def test_app_counts_late_readings_and_shows_the_cutoff(self):
        import json
        from streamlit.testing.v1 import AppTest
        scores = {k: {"mae": 1.0, "late_caught_pct": 12.3, "late_wrong_pct": 91.4, "late_calls": 12095, "late_right": 1037}
                  for k in ("on_time", "line_median", "line_mean", "model")}
        fake = {"test_days": 7, "test_to": "2026-12-24 10:30:01+11:00", "late_rows": 8404, "scores": scores}
        real = json.load

        def load(f, **kw):
            return dict(fake) if f.name.endswith("model.json") else real(f, **kw)

        import streamlit
        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)  # or the made up model stays cached for other tests
        with mock.patch.object(json, "load", load), mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        text = " ".join(m.value for m in at.markdown) + " ".join(c.value for c in at.caption)
        self.assertIn("8,404 readings that were 5 or more minutes late", text)
        self.assertIn("12,095 late calls", text)
        self.assertIn("11,058 were wrong", text)
        self.assertIn("10:30 on 24 December", text)
        self.assertNotIn("late trains", text)

    def test_app_names_the_days_with_no_forecast(self):
        import json
        import streamlit
        from streamlit.testing.v1 import AppTest
        from model import score
        one = score(pd.Series([0, 6]), pd.Series([0, 6]))
        scores = {k: one for k in ("on_time", "line_median", "line_mean", "model")}
        fake = {"test_days": 3, "test_to": "2026-12-31 10:30:01+11:00", "late_rows": 3, "scores": scores,
                "test_rows": 30, "covered_rows": 10, "covered_late_rows": 1, "covered_scores": dict(scores),
                "coverage": [{"day": "2026-12-29", "rows": 10, "with_forecast": 10},
                             {"day": "2026-12-30", "rows": 17162, "with_forecast": 0},
                             {"day": "2026-12-31", "rows": 10, "with_forecast": 0}]}
        real = json.load

        def load(f, **kw):
            return dict(fake) if f.name.endswith("model.json") else real(f, **kw)

        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        with mock.patch.object(json, "load", load), mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        text = " ".join(w.value for w in at.warning)
        self.assertIn("No forecast at all for 30 December (17,162 readings) and 31 December (10 readings)", text)
        self.assertNotIn("29 December", text)

    def test_app_shows_the_score_on_fresh_readings(self):
        import json
        import streamlit
        from streamlit.testing.v1 import AppTest
        from model import score
        one = score(pd.Series([0, 6]), pd.Series([0, 6]))
        scores = {k: one for k in ("on_time", "line_median", "line_mean", "model")}
        fresh = {k: dict(one, mae=0.5 if k == "on_time" else 1.25) for k in scores}
        fake = {"test_days": 3, "test_to": "2026-12-31 10:30:01+11:00", "late_rows": 3, "scores": scores,
                "freshness": {"fresh_rows": 9000, "old_rows": 400, "unknown_rows": 70, "fresh_scores": fresh}}
        real = json.load

        def load(f, **kw):
            return dict(fake) if f.name.endswith("model.json") else real(f, **kw)

        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        with mock.patch.object(json, "load", load), mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        text = " ".join(m.value for m in at.markdown)
        self.assertIn("9,000 readings that pass that rule, guessing on time was off by 0.50 min and the model "
                      "by 1.25 min", text)
        self.assertIn("400 readings were older than that", text)
        self.assertIn("70 don't say when", text)

    def test_app_copes_with_no_late_readings(self):
        import json
        import streamlit
        from streamlit.testing.v1 import AppTest
        from model import score
        real = json.load
        self.addCleanup(streamlit.cache_data.clear)
        for guess, calls in (([0, 1], 0), ([5, 1], 1)):
            with self.subTest(late_calls=calls):
                one = score(pd.Series([0, 1]), pd.Series(guess))
                scores = {k: one for k in ("on_time", "line_median", "line_mean", "model")}
                fake = {"test_days": 7, "test_to": "2026-12-24 10:30:01+11:00", "late_rows": 0, "scores": scores}

                def load(f, **kw):
                    return dict(fake) if f.name.endswith("model.json") else real(f, **kw)

                streamlit.cache_data.clear()
                with mock.patch.object(json, "load", load), mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):
                    at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
                self.assertFalse(at.exception)
                text = " ".join(m.value for m in at.markdown)
                self.assertIn("No readings were 5 or more minutes late", text)
                self.assertIn(f"made {calls} late call", text)

    def test_the_live_view_really_updates_every_minute(self):
        import streamlit
        from streamlit.runtime.caching import cache_utils
        from streamlit.testing.v1 import AppTest
        clock, calls = [1000.0], []

        def snapshot(key, routes):
            calls.append(clock[0])
            return pd.DataFrame(columns=logger.HEADER[:7]), pd.Timestamp.now(tz="Australia/Sydney")

        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        with mock.patch.object(cache_utils, "TTLCACHE_TIMER", lambda: clock[0]), \
                mock.patch.object(live, "snapshot", snapshot), mock.patch.dict(os.environ, {"TFNSW_API_KEY": "made up"}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60)
            for wait in (0, 10, 49):  # first load, someone else 10 s later, then the next timer tick
                clock[0] += wait
                self.assertFalse(at.run().exception)
        self.assertEqual(calls, [1000.0, 1059.0])  # the feed took a second, so the tick lands 59 s after it


if __name__ == "__main__":
    unittest.main()
