import sys
import time
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402
import weather_detail as W  # noqa: E402

PROFILE = {"id": "cucina", "screens": ["home", "meteo"], "location": {"name": "Senigallia", "lat": 43.716, "lon": 13.209}}
NOW = 1794398700  # 2026-11-11 13:05 Europe/Rome, a Wednesday
DAY0 = 1794351600  # its midnight


def forecast():
    """What fetch_weather gets from Open-Meteo: 7 days, 168 hours, the extra fields."""
    hours = [DAY0 + 3600 * i for i in range(168)]
    return {"utc_offset_seconds": 3600,
            "current": {"temperature_2m": 13.4, "weather_code": 61},
            "hourly": {"time": hours, "temperature_2m": [10.0 + i % 24 / 4 for i in range(168)], "weather_code": [61] * 168,
                       "precipitation_probability": [60] * 168, "precipitation": [0.44] * 168,
                       "apparent_temperature": [8.6] * 168, "wind_speed_10m": [12.2] * 168, "uv_index": [1.0] * 168},
            "daily": {"time": [DAY0 + 86400 * i for i in range(7)], "weather_code": [61, 3, 0, 1, 2, 95, 71],
                      "temperature_2m_max": [15.4, 13, 14, 16, 17, 12, 4], "temperature_2m_min": [9.2, 6, 5, 7, 8, 6, -1],
                      "sunrise": [DAY0 + 86400 * i + 25320 for i in range(7)], "sunset": [DAY0 + 86400 * i + 60360 for i in range(7)],
                      "precipitation_probability_max": [80, 20, 0, 0, 10, 90, None], "precipitation_sum": [6.24, 0, 0, 0, 0.2, 12, None],
                      "uv_index_max": [2.1, 3, 3, 3, 3, 1, None], "wind_speed_10m_max": [24.4, 10, 8, 9, 12, 40, None]}}


class FakeHandler:
    def __init__(self):
        self.sent = []

    def send_json(self, obj, code=200):
        self.sent.append((code, obj))

    gate = server.Handler.gate


class WeatherDetailTest(unittest.TestCase):
    def setUp(self):
        W._cache.clear()
        self.old = (W.fetch_air, W.fetch_radar, server.weather_raw)
        server.weather_raw = lambda loc: forecast()

    def tearDown(self):
        W.fetch_air, W.fetch_radar, server.weather_raw = self.old
        W._cache.clear()

    def test_days_hours_sun(self):
        w = W.build_detail(forecast(), NOW, None)
        self.assertEqual(len(w["days"]), 7)
        self.assertEqual(w["days"][0], {"date": "2026-11-11", "dow": "mer", "icon": "rain", "desc": "Pioggia leggera", "max": 15,
                                        "min": 9, "pop": 80, "rain_mm": 6.2, "uv": 2, "wind": 24})
        self.assertEqual(w["days"][6]["pop"], None)  # Open-Meteo's nulls stay null
        self.assertEqual(len(w["hours"]), 24)
        self.assertEqual(w["hours"][0]["h"], "13")  # the current hour first: the chart's "ora"
        self.assertEqual({k: w["hours"][0][k] for k in ("feels", "pop", "mm", "wind", "night")},
                         {"feels": 9, "pop": 60, "mm": 0.4, "wind": 12, "night": False})
        self.assertTrue(w["hours"][5]["night"])  # 18:00, after the 16:46 sunset
        self.assertEqual(w["sun"], {"rise": DAY0 + 25320, "set": DAY0 + 60360})
        self.assertEqual(w["credit"], "Meteo: Open-Meteo.com (CC BY 4.0)")
        # server.py's own state.weather is unchanged by the 7-day answer
        sw = server.build_weather(forecast(), NOW)
        self.assertEqual((len(sw["hourly"]), sw["tomorrow"]["max"]), (6, 13))

    def test_air(self):
        self.assertEqual([W.aqi_label(v) for v in (0, 19, 20, 39, 40, 60, 80, 99, 100, 150)],
                         ["Buona", "Buona", "Discreta", "Discreta", "Moderata", "Scadente", "Molto scadente", "Molto scadente",
                          "Pessima", "Pessima"])
        a = W.build_air({"european_aqi": 32.4, "pm2_5": 8.2, "pm10": 14, "ozone": 61, "grass_pollen": 3.04, "olive_pollen": 0.0,
                         "birch_pollen": None, "ragweed_pollen": 60})
        self.assertEqual(a, {"aqi": 32, "label": "Discreta", "pm25": 8, "pm10": 14, "o3": 61,
                             "pollen": {"graminacee": 3.0, "ambrosia": 60}})
        self.assertIsNone(W.build_air({"european_aqi": None}))

    @mock.patch("time.time", return_value=NOW)  # the fixture's week: on the real clock it ran out a day later (12 nov: 6 days)
    def test_endpoint_air_failure_hides_only_air(self, _):
        def down(loc):
            raise OSError("air down")
        W.fetch_air = down
        h = FakeHandler()
        self.assertTrue(W.get(h, "/api/v1/weather", PROFILE, PROFILE))
        code, body = h.sent[-1]
        self.assertEqual((code, body["air"], len(body["days"]), len(body["hours"])), (200, None, 7, 24))
        self.assertIsNone(W.get(h, "/api/v1/other", PROFILE, PROFILE))  # not mine
        lodge = {**PROFILE, "screens": ["home", "luci"]}
        self.assertTrue(W.get(h, "/api/v1/weather", lodge, lodge))
        self.assertEqual(h.sent[-1][0], 404)  # gated
        server.weather_raw = lambda loc: None
        W.get(h, "/api/v1/weather", PROFILE, PROFILE)
        self.assertEqual(h.sent[-1][0], 503)  # no forecast yet

    def test_cache_keeps_last_good_and_backs_off(self):
        calls = []

        def air(loc):
            calls.append(1)
            if len(calls) > 1:
                raise OSError("down")
            return {"european_aqi": 10}
        W.fetch_air = air
        h = FakeHandler()
        W.get(h, "/api/v1/weather", PROFILE, PROFILE)
        W.get(h, "/api/v1/weather", PROFILE, PROFILE)
        self.assertEqual(len(calls), 1)  # cached for an hour
        W._cache[("air", 43.716, 13.209)]["at"] -= W.AIR_TTL + 1
        W.get(h, "/api/v1/weather", PROFILE, PROFILE)
        W.get(h, "/api/v1/weather", PROFILE, PROFILE)
        self.assertEqual(len(calls), 2)  # failed once, not asked again on the next request
        self.assertEqual(h.sent[-1][1]["air"]["label"], "Buona")  # the last good value stays

    def test_radar(self):
        past = [{"time": NOW - 600 * i, "path": "/v2/radar/p%d" % i} for i in range(13, 0, -1)]
        W.fetch_radar = lambda: {"host": "https://tilecache.rainviewer.com", "radar": {"past": past, "nowcast": [
            {"time": NOW + 600, "path": "/v2/radar/n1"}]}}
        h = FakeHandler()
        self.assertTrue(W.get(h, "/api/v1/radar", PROFILE, PROFILE))
        code, r = h.sent[-1]
        self.assertEqual((code, r["zoom"], r["center"]), (200, 7, {"lat": 43.716, "lon": 13.209}))
        self.assertEqual(len(r["frames"]), 7)
        self.assertEqual(r["frames"][0], {"t": NOW - 3600, "tile": "https://tilecache.rainviewer.com/v2/radar/p6/256/{z}/{x}/{y}/2/1_1.png",
                                          "nowcast": False})
        self.assertTrue(r["frames"][-1]["nowcast"])
        self.assertIn("RainViewer", r["credit"])
        self.assertIn("{z}/{y}/{x}", r["base"])
        W.fetch_radar = lambda: (_ for _ in ()).throw(OSError("down"))
        W._cache.clear()
        W.get(h, "/api/v1/radar", PROFILE, PROFILE)
        self.assertEqual(h.sent[-1][0], 502)


if __name__ == "__main__":
    unittest.main()
