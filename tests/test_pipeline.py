import os
import sqlite3
import tempfile
import unittest
from unittest import mock

import numpy
import pandas as pd
import sklearn

import live
import logger
import weather
from analyze import rain_split
from data_io import tidy
from model import ahead_pairs, build, environment, evaluate, evaluate_ahead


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
        self.assertEqual(next(logger.parse(feed.SerializeToString()))[4:6], (None, 0))

    def test_parse_keeps_next_stop_only(self):
        rows = list(logger.parse(logger.fake_feed()))
        self.assertEqual([r[1] for r in rows], ["NSN_1a", "ESI_1a", "APS_1a"])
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
    return pd.DataFrame(rows, columns=logger.HEADER[:7])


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


    def test_stop_ids_match_whether_they_load_as_text_or_numbers(self):
        # pandas reads an all-number file as ints and a mixed one as text
        rows = [(t, "ghost", "R", 214074 if t % 1200 else "214074", 0, 2716, None) for t in range(0, 4 * 3600, 600)]
        self.assertEqual(len(tidy(pd.DataFrame(rows, columns=logger.HEADER[:7]), routes=None)), 0)

    def test_row_order_does_not_change_the_result(self):
        # same train, same moment, two different delays
        rows = pd.DataFrame([(600, "a", "R", "S1", 1, 60, None), (600, "a", "R", "S2", 2, 300, None),
                             (600, "b", "R", "S1", 1, 0, None)], columns=logger.HEADER[:7])
        one, two = tidy(rows, routes=None), tidy(rows.iloc[::-1], routes=None)
        pd.testing.assert_frame_equal(one, two)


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
        self.assertEqual(merged.temp_c.tolist(), [22.1, 21.0])

    def test_rain_goes_to_the_hour_it_fell_in(self):
        # open-meteo stamps rain with the end of the hour, so 1.2 mm at 10:00 fell from 9:00 to 10:00
        new = weather.from_response(self.body)
        self.assertEqual(new.rain_mm.iloc[0], 1.2)
        self.assertTrue(pd.isna(new.rain_mm.iloc[1]))

    def test_hours_without_a_rain_reading_are_not_called_dry(self):
        h = pd.DataFrame({"avg_delay_min": [1.0, 2.0, 3.0], "rain_mm": [0.0, 0.4, None]})
        wet, dry = rain_split(h)
        self.assertEqual((len(wet), len(dry)), (1, 1))


class Suspect(unittest.TestCase):
    def rows(self, delay, hours):
        start = 1797000000
        return pd.DataFrame([(start + k * 600, "t1", "T1", "s", 0, delay, None) for k in range(hours * 6 + 1)],
                            columns=logger.HEADER[:7])

    def test_an_on_time_train_stuck_at_one_stop_for_hours_is_dropped(self):
        self.assertEqual(len(tidy(self.rows(0, 3), routes=None)), 0)

    def test_a_short_wait_on_time_is_kept(self):
        self.assertEqual(len(tidy(self.rows(0, 1), routes=None)), 7)

    def test_a_delay_of_most_of_a_day_is_a_date_mix_up(self):
        self.assertEqual(len(tidy(self.rows(1339 * 60, 0), routes=None)), 0)
        self.assertEqual(len(tidy(self.rows(3 * 3600, 0), routes=None)), 1)

class Forecasts(unittest.TestCase):
    def fc(self, *rows):
        return pd.DataFrame(
            [{"hour_start": pd.Timestamp("2026-12-15 08:00", tz="Australia/Sydney"),
              "rain_mm": rain, "temp_c": 20.0, "wind_kmh": 5.0,
              "issued": pd.Timestamp(issued, tz="UTC"),
              "available": pd.Timestamp(issued, tz="UTC") + pd.Timedelta(hours=12)}
             for issued, rain in rows])

    def test_a_later_revision_never_enters_an_earlier_forecast(self):
        # the 15th starts at 13:00 UTC on the 14th, so the run from the 15th comes too late
        both = self.fc(("2026-12-14 00:00", 0.0), ("2026-12-15 00:00", 5.0))
        self.assertEqual(weather.as_of(both).rain_mm.tolist(), [0.0])

    def test_the_latest_run_that_was_out_in_time_is_used(self):
        both = self.fc(("2026-12-13 00:00", 1.0), ("2026-12-14 00:00", 2.0))
        self.assertEqual(weather.as_of(both).rain_mm.tolist(), [2.0])

    def test_the_model_only_sees_forecasts_out_before_the_day(self):
        df = tidy(readings(n_slots=600, trips=("a",), wobble=True), routes=None)
        hour = df.time.iloc[0].floor("h")
        fc = self.fc(("2026-12-14 00:00", 0.0), ("2026-12-15 00:00", 5.0)).assign(hour_start=hour)
        start = hour.normalize()
        fc["available"] = [start - pd.Timedelta(hours=1), start + pd.Timedelta(hours=1)]
        built = build(df, fc)
        self.assertEqual(set(built.rain_mm.dropna()), {0.0})
        self.assertEqual(len(built), len(df))

    def test_a_run_is_stamped_and_cut_to_its_day(self):
        times = [f"2026-12-{d:02d}T{h:02d}:00" for d in (14, 15, 16) for h in range(24)]
        body = {"hourly": {"time": times, "precipitation": [0.0] * 72,
                           "temperature_2m": [20.0] * 72, "wind_speed_10m": [5.0] * 72}}
        got = weather.from_run(body, pd.Timestamp("2026-12-15").date())
        self.assertEqual(len(got), 24)
        self.assertEqual(set(got.hour_start.dt.day), {15})
        self.assertEqual(got.issued.iloc[0], pd.Timestamp("2026-12-14 00:00", tz="UTC"))
        self.assertLessEqual(got.available.iloc[0], got.hour_start.iloc[0])

class Model(unittest.TestCase):
    def test_the_fresh_readings_are_also_scored_on_their_own(self):
        df = build(tidy(readings(n_slots=600, trips=("a", "b", "c"), wobble=True), routes=None), pd.DataFrame())
        age = pd.Series(60, index=df.index).mask(df.trip_id == "b", 1200)
        df["updated_at"] = (df.polled_at - age).mask(df.trip_id == "c")
        r = evaluate(df)
        f = r["freshness"]
        third = r["test_rows"] // 3
        self.assertEqual((f["fresh_rows"], f["old_rows"], f["unknown_rows"]), (third, third, third))
        self.assertEqual(set(f["fresh_scores"]), set(r["scores"]))

    def test_every_guess_is_scored_on_the_same_days(self):
        df = build(tidy(readings(n_slots=600, trips=("a", "b", "c"), wobble=True), routes=None), pd.DataFrame())
        r = evaluate(df)
        self.assertGreater(r["test_rows"], 0)
        self.assertGreater(r["test_days"], 1)
        self.assertEqual(set(r["scores"]), {"on_time", "line_median", "line_mean", "model"})
        for s in r["scores"].values():
            self.assertGreaterEqual(s["rmse"], s["mae"])

    def test_score_counts_late_trains_caught(self):
        from model import score
        s = score(pd.Series([0, 0, 6, 10]), pd.Series([0, 5, 0, 8]))
        self.assertEqual((s["late_caught_pct"], s["late_wrong_pct"]), (50.0, 50.0))
        self.assertIsNone(score(pd.Series([0, 6]), pd.Series([0, 0]))["late_wrong_pct"])


def runs(days=4, trips=60, slots=12):
    """trains that lose one more minute every 10 minutes, plus some that sit still on time"""
    rows = []
    for day in range(days):
        start = 1_800_000_000 + day * 86400
        for i in range(trips + 10):
            for k in range(slots):
                waiting = i >= trips
                rows.append({"trip_id": f"{day}-{i}", "polled_at": start + k * 600, "line_name": "T9 Test",
                             "stop_id": "0" if waiting else str(k), "stop_seq": 0 if waiting else k,
                             "delay_min": 0.0 if waiting else float(i % 7 + k)})
    df = pd.DataFrame(rows)
    df["time"] = pd.to_datetime(df.polled_at, unit="s", utc=True).dt.tz_convert("Australia/Sydney")
    return df.assign(hour=df.time.dt.hour, weekday=df.time.dt.dayofweek)


class Ahead(unittest.TestCase):
    def test_each_reading_is_paired_with_the_same_train_later(self):
        p = ahead_pairs(runs(), 20)
        self.assertGreater(len(p), 0)
        self.assertTrue((p.later - p.delay_min == 2).all())
        self.assertTrue((p.change == 1).all())

    def test_trains_that_have_not_moved_are_left_out(self):
        p = ahead_pairs(runs(), 10)
        self.assertEqual(p.trip_id.str.split("-").str[1].astype(int).max(), 59)

    def test_old_reports_are_not_used_as_what_happened_later(self):
        df = runs().assign(updated_at=lambda d: d.polled_at)
        stale = (df.trip_id == "0-0") & (df.stop_id == "4")
        df.loc[stale, "updated_at"] = df.polled_at - 3600
        p = ahead_pairs(df, 20)
        train = p[p.trip_id == "0-0"]
        # the reading at stop 4 is an hour old, so it is neither a later value nor a starting point
        self.assertNotIn("2", set(train.stop_id))
        self.assertNotIn("4", set(train.stop_id))
        self.assertIn("3", set(train.stop_id))

    def test_neither_model_uses_the_category_split(self):
        import model
        real, got = model.HistGradientBoostingRegressor, []

        def spy(**kw):
            got.append(str(kw.get("categorical_features")))
            return real(**kw)

        df = runs().assign(rain_mm=0.0, temp_c=20.0, wind_kmh=5.0, line_code=0)
        with mock.patch.object(model, "HistGradientBoostingRegressor", spy):
            model.guesses(df, df)
            evaluate_ahead(df)
        self.assertGreater(len(got), 1)
        self.assertEqual(set(got), {"None"})

    def test_current_delay_beats_guessing_on_time_and_a_model_can_beat_that(self):
        r = evaluate_ahead(runs())
        self.assertEqual(list(r), ["10", "20", "30"])
        s = r["20"]["scores"]
        self.assertEqual(s["same_as_now"]["mae"], 2.0)
        self.assertLess(s["model"]["mae"], s["same_as_now"]["mae"])
        self.assertLess(s["same_as_now"]["mae"], s["on_time"]["mae"])

    def test_each_test_day_keeps_a_code_for_what_went_in_and_came_out(self):
        first = evaluate_ahead(runs())["20"]["daily"]
        shuffled = evaluate_ahead(runs().sample(frac=1, random_state=1))["20"]["daily"]
        other = runs()
        other.loc[other.trip_id == "0-1", "delay_min"] += 1
        changed = evaluate_ahead(other)["20"]["daily"]
        self.assertEqual(len(first), 3)
        self.assertEqual(set(first[0]), {"day", "train_rows", "train_code", "prediction_code", "trees"})
        self.assertEqual([d["train_code"] for d in first], [d["train_code"] for d in shuffled])
        self.assertNotEqual(first[0]["train_code"], changed[0]["train_code"])

    def test_the_run_records_versions_and_threads(self):
        e = environment()
        self.assertEqual(e["numpy"], numpy.__version__)
        self.assertEqual(e["scikit-learn"], sklearn.__version__)
        self.assertGreaterEqual(e["openmp_threads"], 1)


def night_shift(parked_until):
    """three days of moving trains, and one that pulls up at 22:50 on the first night and sits there"""
    rows = []

    def add(trip, when, stop, delay):
        rows.append((int(when.timestamp()), trip, "T1", stop, 1, delay, None))

    for day in (12, 13, 14):
        start = pd.Timestamp(f"2026-12-{day} 08:00", tz="Australia/Sydney")
        for i in range(8):
            for k in range(12):
                add(f"{day}-{i}", start + pd.Timedelta(minutes=10 * k), f"s{k}", 60 * (i % 4 + k))
    first = pd.Timestamp("2026-12-12 22:40", tz="Australia/Sydney")
    add("parked", first, "a", 600)
    for when in pd.date_range(first + pd.Timedelta(minutes=10),
                              pd.Timestamp(parked_until, tz="Australia/Sydney"), freq="10min"):
        add("parked", when, "b", 600)
    return pd.DataFrame(rows, columns=logger.HEADER[:7])

class Cutoff(unittest.TestCase):
    # at midnight on the 13th the parked train had only sat for an hour, so it still counts
    def frame(self, parked_until):
        return build(tidy(night_shift(parked_until), routes=None, keep_stuck=True), pd.DataFrame())

    def test_later_readings_cannot_change_an_earlier_training_set(self):
        import model
        real, got = model.guesses, []
        for until in ("2026-12-12 23:50", "2026-12-13 03:00"):
            seen = []
            with mock.patch.object(model, "guesses", lambda train, test: seen.append(train) or real(train, test)):
                evaluate(self.frame(until))
            got.append(seen[0][["trip_id", "polled_at", "stop_id", "delay_min"]].reset_index(drop=True))
        self.assertIn("parked", set(got[0].trip_id))
        pd.testing.assert_frame_equal(got[0], got[1])

    def test_the_minutes_ahead_training_sets_cannot_change_either(self):
        import model
        real, got = model.HistGradientBoostingRegressor.fit, []
        for until in ("2026-12-12 23:50", "2026-12-13 03:00"):
            sizes = []

            def spy(self, x, y):
                sizes.append(len(x))
                return real(self, x, y)

            with mock.patch.object(model.HistGradientBoostingRegressor, "fit", spy):
                evaluate_ahead(self.frame(until))
            got.append(sizes)
        # every other fit is the one for the 13th. by the 14th the longer data really does show
        # a stuck train, so that training set is allowed to differ
        self.assertEqual(got[0][::2], got[1][::2])

    def test_a_train_that_ended_up_stuck_is_still_left_out_of_the_scoring(self):
        import model
        real, got = model.guesses, []
        with mock.patch.object(model, "guesses", lambda train, test: got.append(test) or real(train, test)):
            evaluate(self.frame("2026-12-13 03:00"))
        self.assertNotIn("parked", set(pd.concat(got).trip_id))

class App(unittest.TestCase):
    def test_shows_the_minutes_ahead_table(self):
        from streamlit.testing.v1 import AppTest
        with mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):  # no live calls
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        self.assertTrue(any("same as now" in list(d.value.columns) for d in at.dataframe))

    def test_live_section_survives_its_own_refresh(self):
        # the live part reruns by itself every minute, with the names the full run left behind
        import streamlit
        from streamlit.testing.v1 import AppTest
        kept = []
        now = pd.DataFrame({"trip_id": list("abc"), "line": ["T4"] * 3, "delay_min": [6.0, 4.0, 2.0],
                            "line_name": ["T4 Eastern Suburbs & Illawarra Line"] * 3})
        with mock.patch.object(streamlit, "fragment", lambda **kw: lambda fn: kept.append(fn) or fn), \
                mock.patch.object(live, "snapshot", return_value=now), \
                mock.patch.dict(os.environ, {"TFNSW_API_KEY": "test"}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
            self.assertFalse(at.exception)
            self.assertTrue(any("same as now" in list(d.value.columns) for d in at.dataframe))
            for _ in range(2):
                kept[0]("test")

    def test_both_t1_branches_show_their_own_numbers(self):
        # T1 is one code with two lines, North Shore and Western
        from streamlit.testing.v1 import AppTest
        lh = pd.read_csv("summary/line_hour.csv")
        t1 = lh[(lh.line == "T1") & (lh.day_type == "weekday")]
        names = sorted(t1.line_name.unique())
        self.assertEqual(len(names), 2)
        with mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):  # no live calls
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
            for name in names:
                for hour in (14, 21):
                    at.selectbox[0].select(name).run()
                    at.radio[0].set_value("weekday").run()
                    at.select_slider[0].set_value(hour).run()
                    self.assertFalse(at.exception)
                    row = t1[(t1.line_name == name) & (t1.hour == hour)].iloc[0]
                    shown = {m.label: m.value for m in at.metric}
                    self.assertEqual(shown["Readings"], f"{int(row.readings):,}")
                    self.assertEqual(shown["Average delay"], f"{row.avg_delay_min:.1f} min")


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


class LineLabels(unittest.TestCase):
    def test_t_lines_keep_their_code_and_the_rest_get_a_name(self):
        names = {"T4": "T4 Eastern Suburbs & Illawarra Line", "CCN": "Central Coast & Newcastle Line",
                 "SCO": "South Coast Line", "WST": "NSW TrainLink Western Train Services"}
        self.assertEqual([live.label(*p) for p in names.items()],
                         ["T4", "Central Coast & Newcastle", "South Coast", "NSW TrainLink Western"])

    def test_a_route_with_no_name_keeps_its_code(self):
        self.assertEqual(live.label("APS_1a", "APS_1a"), "APS_1a")


class Ghosts(unittest.TestCase):
    def test_a_trip_frozen_at_one_stop_and_delay_is_dropped(self):
        rows = [(t, "ghost", "R", "S1", 0, 2716, None) for t in range(0, 4 * 3600, 600)]
        rows += [(t, "real", "R", "S1", 0, 120 + t // 60, None) for t in range(0, 4 * 3600, 600)]
        df = tidy(pd.DataFrame(rows, columns=["polled_at", "trip_id", "route_id", "stop_id", "stop_seq",
                                              "arrival_delay", "departure_delay"]), routes=None)
        self.assertEqual(set(df.trip_id), {"real"})


if __name__ == "__main__":
    unittest.main()
