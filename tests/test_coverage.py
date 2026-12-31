import contextlib
import json
import os
import tempfile
import unittest
from unittest import mock

import pandas as pd
import requests

import weather
from model import build, evaluate
from tests.test_pipeline import runs

def forecast(hours, issued="2027-01-01"):
    """one flat forecast row per hour, out well before any of them"""
    stamp = pd.Timestamp(issued, tz="UTC")
    return pd.DataFrame({"hour_start": pd.DatetimeIndex(hours).tz_convert("Australia/Sydney"), "rain_mm": 0.0,
                         "temp_c": 20.0, "wind_kmh": 5.0, "issued": stamp, "available": stamp})

class Coverage(unittest.TestCase):
    """the test days are the 16th, 17th and 18th of January 2027, two hours each evening"""

    def result(self, keep):
        df = runs()
        hours = pd.Series(df.time.dt.floor("h").unique())
        return evaluate(build(df, forecast(hours[keep(hours)])))

    def check(self, r, short_day):
        days = {d["day"]: d for d in r["coverage"]}
        self.assertEqual(sorted(days), ["2027-01-16", "2027-01-17", "2027-01-18"])
        self.assertLess(days[short_day]["with_forecast"], days[short_day]["rows"])
        self.assertEqual(days["2027-01-16"]["with_forecast"], days["2027-01-16"]["rows"])
        self.assertEqual(r["covered_rows"], sum(d["with_forecast"] for d in days.values()))
        self.assertLess(r["covered_rows"], r["test_rows"])
        # the model and the baselines are scored on the same covered rows
        self.assertEqual(set(r["covered_scores"]), set(r["scores"]))
        self.assertLessEqual(r["covered_late_rows"], r["late_rows"])

    def test_a_day_with_no_forecast_is_counted(self):
        r = self.result(lambda h: h.dt.day != 17)
        self.check(r, "2027-01-17")
        self.assertEqual({d["day"]: d["with_forecast"] for d in r["coverage"]}["2027-01-17"], 0)

    def test_a_half_covered_day_is_counted(self):
        r = self.result(lambda h: ~((h.dt.day == 18) & (h.dt.hour == 20)))
        self.check(r, "2027-01-18")
        self.assertGreater({d["day"]: d["with_forecast"] for d in r["coverage"]}["2027-01-18"], 0)

class Retry(unittest.TestCase):
    def test_missing_and_half_filled_days_are_fetched_again(self):
        def day(d, hours=24):
            return forecast(pd.date_range(f"2027-01-{d}", periods=hours, freq="h", tz="Australia/Sydney"))

        asked = []

        def fetch_run(d):
            asked.append(d.day)
            return day(d.day)

        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder), \
                mock.patch.object(weather, "fetch_run", fetch_run):
            pd.concat([day(10), day(11, hours=1)]).to_csv("forecast.csv", index=False)
            weather.update_forecasts([pd.Timestamp(f"2027-01-{d}").date() for d in (10, 11, 12)])
            got = weather.load_forecasts()
        self.assertEqual(asked, [11, 12])
        self.assertEqual(got.hour_start.dt.day.value_counts().to_dict(), {10: 24, 11: 24, 12: 24})

class MissingRun(unittest.TestCase):
    """the weather service never had the run of 29 December 2026"""

    def ask(self, status):
        asked = []

        def get(url, params):
            asked.append(params["run"][:10])
            if params["run"].startswith("2026-12-29"):
                reply = requests.Response()
                reply.status_code = status
                raise requests.HTTPError(response=reply)
            times = pd.date_range(params["run"], periods=72, freq="h").strftime("%Y-%m-%dT%H:%M")
            hourly = {"time": list(times), **{f: [1.0] * 72 for f in weather.FIELDS}}
            return mock.Mock(json=lambda: {"timezone": "GMT", "hourly": hourly})

        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder), mock.patch.object(weather, "get", get):
            weather.update_forecasts([pd.Timestamp("2026-12-30").date()])
            return asked, weather.load_forecasts()

    def test_the_run_before_fills_a_day_whose_own_run_is_gone(self):
        asked, got = self.ask(400)
        self.assertEqual(asked, ["2026-12-29", "2026-12-28"])
        self.assertEqual(len(got), 24)
        self.assertEqual(set(got.issued), {pd.Timestamp("2026-12-28", tz="UTC")})

    def test_a_busy_service_does_not_settle_for_the_older_run(self):
        asked, got = self.ask(503)
        self.assertEqual(asked, ["2026-12-29"])
        self.assertEqual(len(got), 0)

class AppCoverage(unittest.TestCase):
    def show(self, coverage, covered_rows):
        import streamlit
        from streamlit.testing.v1 import AppTest

        def scores(model_mae):
            return {k: {"mae": model_mae if k == "model" else 0.5, "late_caught_pct": 1.0, "late_wrong_pct": 2.0,
                        "late_calls": 10, "late_right": 1} for k in ("on_time", "line_median", "line_mean", "model")}

        fake = {"test_days": 2, "test_to": "2026-12-24 10:30:01+11:00", "test_rows": 1000, "late_rows": 90,
                "scores": scores(1.11), "covered_rows": covered_rows, "covered_late_rows": 80,
                "covered_scores": scores(2.22), "coverage": coverage}
        real = json.load
        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        with mock.patch.object(json, "load", lambda f, **k: dict(fake) if f.name.endswith("model.json") else real(f)), \
                mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        return at, " ".join(m.value for m in at.markdown)

    def test_app_compares_on_covered_rows_and_shows_all_rows_apart(self):
        at, text = self.show([{"day": "2026-12-23", "rows": 500, "with_forecast": 500},
                              {"day": "2026-12-24", "rows": 500, "with_forecast": 400}], 900)
        self.assertIn("2.22 min", text)
        self.assertIn("all 1,000 readings", text)
        self.assertIn("1.11 min", text)
        self.assertIn("100 with no forecast", text)
        self.assertTrue(any("with a forecast" in list(d.value.columns) for d in at.dataframe))

    def test_app_says_nothing_about_gaps_when_every_reading_had_a_forecast(self):
        _, text = self.show([{"day": "2026-12-24", "rows": 1000, "with_forecast": 1000}], 1000)
        self.assertNotIn("with no forecast", text)

if __name__ == "__main__":
    unittest.main()
