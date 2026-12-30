import contextlib
import os
import tempfile
import unittest
from unittest import mock

import pandas as pd

import analyze
import model
import weather

TZ = "Australia/Sydney"
# sydney clocks go back at 3 am on 4 april 2027, so 02:10 happens twice
TWICE = pd.Series(pd.to_datetime(["2027-04-03 15:10", "2027-04-03 16:10"], utc=True)).dt.tz_convert(TZ)

def readings():
    return pd.DataFrame({"time": TWICE, "delay_min": [1.0, 3.0], "line": "T1", "line_name": "North Shore",
                         "trip_id": ["a", "b"], "hour": 2, "weekday": 6, "polled_at": [0, 3600]})

class ClocksGoBack(unittest.TestCase):
    def test_each_of_the_two_hours_keeps_its_own_weather(self):
        issued = pd.Timestamp("2027-04-02 00:00", tz="UTC")
        hours = TWICE - pd.Timedelta(minutes=10)
        forecasts = pd.DataFrame({"hour_start": hours, "rain_mm": [0.5, 2.0], "temp_c": 20.0, "wind_kmh": 5.0,
                                  "issued": issued, "available": issued + pd.Timedelta(hours=12)})
        self.assertEqual(list(model.build(readings(), forecasts).rain_mm), [0.5, 2.0])

    def test_the_hourly_summary_keeps_them_apart(self):
        wx = pd.DataFrame({"hour_start": TWICE - pd.Timedelta(minutes=10), "rain_mm": [0.5, 2.0]})
        h = analyze.hourly(readings(), wx)
        self.assertEqual(list(h.rain_mm), [0.5, 2.0])
        self.assertEqual(list(h.avg_delay_min), [1.0, 3.0])

    def test_open_meteo_is_asked_in_utc(self):
        body = {"timezone": "GMT", "hourly": {"time": ["2027-04-03T15:00", "2027-04-03T16:00"],
                "precipitation": [0.5, 2.0], "temperature_2m": [20.0, 21.0], "wind_speed_10m": [5.0, 6.0]}}
        r = mock.Mock(status_code=200)
        r.json.return_value = body
        with mock.patch.object(weather.requests, "get", return_value=r) as get:
            df = weather.fetch()
        self.assertEqual(get.call_args.kwargs["params"]["timezone"], "GMT")
        self.assertEqual([t.isoformat() for t in df.hour_start],
                         ["2027-04-04T02:00:00+11:00", "2027-04-04T02:00:00+10:00"])

    def test_the_weather_script_runs_in_the_repeated_hour(self):
        now = pd.Timestamp("2027-04-03 16:30", tz="UTC")
        with tempfile.TemporaryDirectory() as d, contextlib.chdir(d), \
                mock.patch.object(weather.pd.Timestamp, "now", lambda tz=None: now.tz_convert(tz)), \
                mock.patch.object(weather, "fetch", lambda: weather.load()), \
                mock.patch.object(weather, "update_forecasts", lambda days: None):
            with open("weather.csv", "w") as f:
                f.write("hour_start,rain_mm,temp_c,wind_kmh\n2027-04-04 02:00:00+11:00,0.5,20,5\n")
            weather.main()

    def test_the_app_reads_hours_from_both_sides_of_the_change(self):
        import streamlit
        from streamlit.testing.v1 import AppTest
        real = pd.read_csv

        def read_csv(path, *a, **k):
            if str(path).endswith("hourly.csv"):
                with tempfile.TemporaryDirectory() as d:
                    p = os.path.join(d, "h.csv")
                    df = real(path).tail(2).assign(hour_start=["2027-04-04 02:00:00+11:00", "2027-04-04 02:00:00+10:00"])
                    df.to_csv(p, index=False)
                    return real(p, *a, **k)
            return real(path, *a, **k)

        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        with mock.patch.object(pd, "read_csv", read_csv), mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)

if __name__ == "__main__":
    unittest.main()
