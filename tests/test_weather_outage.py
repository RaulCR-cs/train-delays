import contextlib
import os
import tempfile
import unittest
from unittest import mock

import pandas as pd
import requests

import weather

def reply(status, body=None):
    r = mock.Mock(status_code=status)
    r.json.return_value = body
    if status >= 400:
        r.raise_for_status.side_effect = requests.HTTPError(response=r)
    return r

BODY = {"hourly": {"time": ["2026-12-12T09:00", "2026-12-12T10:00"], "precipitation": [0.0, 1.2],
                   "temperature_2m": [22.1, 21.0], "wind_speed_10m": [10.0, 12.0]}}

class Outage(unittest.TestCase):
    def test_a_busy_server_is_tried_again(self):
        with mock.patch.object(weather.requests, "get", side_effect=[reply(429), reply(200, BODY)]) as get, \
                mock.patch("time.sleep") as sleep:
            self.assertEqual(len(weather.fetch()), 2)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(sleep.call_count, 1)

    def test_an_outage_keeps_the_old_weather_and_lets_the_summary_run(self):
        old = "hour_start,rain_mm,temp_c,wind_kmh\n2026-12-12 09:00:00+11:00,0.0,22.1,10.0\n"
        with tempfile.TemporaryDirectory() as folder, contextlib.chdir(folder), \
                mock.patch.object(weather.requests, "get", return_value=reply(429)) as get, \
                mock.patch("time.sleep"):
            with open("weather.csv", "w") as f:
                f.write(old)
            weather.main()  # must not raise, or the action stops before analyze.py
            self.assertEqual(len(weather.load()), 1)
        self.assertLessEqual(get.call_count, 8)

class Wording(unittest.TestCase):
    def app(self):
        import streamlit
        from streamlit.testing.v1 import AppTest
        real = pd.read_csv

        def read_csv(path, *a, **k):
            df = real(path, *a, **k)
            if str(path).endswith("hourly.csv"):
                df.loc[df.index[-3:], ["rain_mm", "temp_c", "wind_kmh"]] = float("nan")
            return df

        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        with mock.patch.object(pd, "read_csv", read_csv), mock.patch.dict(os.environ, {"TFNSW_API_KEY": ""}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        return " ".join([m.value for m in at.markdown] + [c.value for c in at.caption])

    def test_missing_weather_is_not_shown_as_dry(self):
        self.assertIn("no weather, which isn't the same as no rain", self.app())

    def test_weather_is_called_an_estimate_and_not_ranked_against_the_live_delay(self):
        text = self.app()
        self.assertIn("estimate for central Sydney", text)
        self.assertNotIn("than the weather does", text)

if __name__ == "__main__":
    unittest.main()
