import json, os, unittest
from unittest import mock

import pandas as pd

import data_io
import live
import logger


class Tiles(unittest.TestCase):
    def run_app(self):
        import streamlit
        from streamlit.testing.v1 import AppTest

        def snapshot(key, routes):
            row = dict.fromkeys(logger.HEADER[:7], "x") | {"line": "T1", "line_name": "North Shore", "delay_min": 0.0}
            return pd.DataFrame([row]), pd.Timestamp.now(tz="Australia/Sydney")

        def usual(*a):
            return pd.DataFrame([{"line": "T1", "readings": 1000, "avg_delay_min": 0.02, "late_5min_pct": 0.3}])

        streamlit.cache_data.clear()
        self.addCleanup(streamlit.cache_data.clear)
        with mock.patch.object(live, "snapshot", snapshot), mock.patch.object(data_io, "usual_rows", usual), \
                mock.patch.dict(os.environ, {"TFNSW_API_KEY": "made up"}):
            at = AppTest.from_file(os.path.abspath("app.py"), default_timeout=60).run()
        self.assertFalse(at.exception)
        return at

    def test_a_tiny_gap_from_usual_has_no_minus_zero(self):
        # only the top row: a tile further down reuses two of these labels
        deltas = {m.label: m.delta for m in list(self.run_app().metric)[:3]}
        self.assertEqual(deltas["Average delay"], "0.0 min vs usual")
        self.assertEqual(deltas["5+ minutes late"], "0 points vs usual")

    def test_rain_axis_ticks_are_on_the_scale(self):
        specs = [json.loads(c.proto.spec) for c in self.run_app().get("vega_lite_chart")]
        rain = [c["encoding"]["y"] for s in specs for c in s.get("vconcat", [])
                if c.get("encoding", {}).get("y", {}).get("field") == "rain_mm"]
        self.assertEqual(len(rain), 1)
        low, top = rain[0]["scale"]["domain"]
        ticks = rain[0]["axis"]["values"]
        self.assertGreaterEqual(len(ticks), 2)
        self.assertTrue(all(low <= t <= top for t in ticks), ticks)


if __name__ == "__main__":
    unittest.main()
