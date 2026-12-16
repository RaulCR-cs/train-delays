import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import pandas as pd

import live
import logger
import weather
from data_io import tidy
from model import build, evaluate


class Logger(unittest.TestCase):
    def test_scheduled_poll_retries_a_temporary_outage(self):
        response = mock.Mock(content=logger.fake_feed())
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch("sys.argv", ["logger.py", "--once", "--csv", folder]), \
                mock.patch.object(logger, "load_dotenv"), \
                mock.patch.dict(os.environ, {"TFNSW_API_KEY": "test"}), \
                mock.patch.object(logger.time, "sleep"), \
                mock.patch.object(logger.requests, "get", side_effect=[logger.requests.Timeout, response]) as get:
            logger.main()
            self.assertEqual(get.call_count, 2)
            self.assertEqual(len(pd.read_csv(os.path.join(folder, os.listdir(folder)[0]))), 3)

    def test_failed_single_poll_exits_with_an_error(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch("sys.argv", ["logger.py", "--once", "--csv", folder]), \
                mock.patch.object(logger, "load_dotenv"), \
                mock.patch.dict(os.environ, {"TFNSW_API_KEY": "test"}), \
                mock.patch.object(logger.time, "sleep"), \
                mock.patch.object(logger.requests, "get", side_effect=logger.requests.Timeout) as get:
            with self.assertRaises(SystemExit) as exit_status:
                logger.main()
            self.assertTrue(exit_status.exception.code)
            self.assertEqual(get.call_count, 3)
            self.assertEqual(os.listdir(folder), [])

    def test_http_error_does_not_write_a_csv(self):
        response = logger.requests.Response()
        response.status_code = 503
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(logger.requests, "get", return_value=response):
            with self.assertRaises(logger.requests.HTTPError):
                logger.poll(None, "test", False, csv_dir=folder)
            self.assertEqual(os.listdir(folder), [])

    def test_empty_snapshot_does_not_create_a_header_only_file(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(logger, "parse", return_value=[]):
            with self.assertRaisesRegex(ValueError, "no train"):
                logger.poll(None, None, True, csv_dir=folder)
            self.assertEqual(os.listdir(folder), [])

    def test_feed_distinguishes_missing_delay_from_zero(self):
        feed = logger.gtfs_realtime_pb2.FeedMessage()
        feed.ParseFromString(logger.fake_feed())
        stop = feed.entity[0].trip_update.stop_time_update[0]
        stop.arrival.ClearField("delay")
        stop.arrival.time = 123
        stop.departure.delay = 0
        self.assertEqual(next(logger.parse(feed.SerializeToString()))[-2:], (None, 0))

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


def readings(n_slots=40, trips=("t1", "t2"), every=60, wobble=False):
    rows = []
    start = 1797000000
    for k in range(n_slots * 600 // every):
        for i, trip in enumerate(trips):
            rows.append((start + k * every, trip, "T1" if i == 0 else "T4", "s", 1, 60 * (i + 1) + (k % 7 * 10 if wobble else 0), None))
    return pd.DataFrame(rows, columns=logger.HEADER)


class DataIO(unittest.TestCase):
    def test_interval_count_includes_partial_first_and_last_slots(self):
        from data_io import interval_count
        first = pd.Timestamp("2026-12-11 11:59:05+11:00")
        self.assertEqual(interval_count(first, first), 1)
        self.assertEqual(interval_count(first, pd.Timestamp("2026-12-12 12:30:13+11:00")), 149)
        # the clock skips 02:00 in sydney when daylight saving starts
        self.assertEqual(interval_count(pd.Timestamp("2026-10-04 01:55+10:00"),
                                        pd.Timestamp("2026-10-04 03:05+11:00")), 2)

    def test_later_reading_fills_in_an_unknown_delay(self):
        frame = readings(n_slots=1, trips=("t1",))
        frame.loc[0, "arrival_delay"] = None
        self.assertEqual(tidy(frame, routes=None).delay_min.tolist(), [1.0])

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
        df = build(tidy(readings(n_slots=60, trips=("a", "b", "c"), wobble=True), routes=None), pd.DataFrame())
        r = evaluate(df)
        self.assertGreater(r["test_rows"], 0)
        self.assertGreaterEqual(r["baseline_mae"], 0)


if __name__ == "__main__":
    unittest.main()


class Live(unittest.TestCase):
    def test_one_row_per_train_with_its_delay(self):
        df = live.trains(logger.fake_feed(), routes="missing.csv")
        self.assertEqual(len(df), df.trip_id.nunique())
        self.assertFalse(df.delay_min.isna().any())
        self.assertEqual(list(df.columns), ["trip_id", "line", "line_name", "delay_min"])

    def test_trains_that_stopped_updating_are_left_out(self):
        feed = logger.gtfs_realtime_pb2.FeedMessage(); feed.ParseFromString(logger.fake_feed())
        trips = [e.trip_update for e in feed.entity if e.HasField("trip_update")]
        trips[0].timestamp = feed.header.timestamp - 3600
        for tu in trips[1:]:
            tu.timestamp = feed.header.timestamp
        df = live.trains(feed.SerializeToString(), routes="missing.csv")
        self.assertNotIn(trips[0].trip.trip_id, set(df.trip_id))
        self.assertEqual(len(df), len(trips) - 1)


class Ghosts(unittest.TestCase):
    def test_a_trip_frozen_at_one_stop_and_delay_is_dropped(self):
        rows = [(t, "ghost", "R", "S1", 0, 2716, None) for t in range(0, 4 * 3600, 600)]
        rows += [(t, "real", "R", "S1", 0, 120 + t // 60, None) for t in range(0, 4 * 3600, 600)]
        df = tidy(pd.DataFrame(rows, columns=["polled_at", "trip_id", "route_id", "stop_id", "stop_seq",
                                              "arrival_delay", "departure_delay"]), routes=None)
        self.assertEqual(set(df.trip_id), {"real"})
