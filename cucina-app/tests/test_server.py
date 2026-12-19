import json
import sys
import base64
import hashlib
import http.client
import os
import socket
import tempfile
import threading
import time
from datetime import datetime, timezone
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402

RISE, SET = 1_000_000, 1_000_000 + 9 * 3600


class SkyTest(unittest.TestCase):
    def test_phase_boundaries(self):
        p = lambda t: server.sky_phase(t, RISE, SET)
        self.assertEqual(p(RISE - 1801), "night")
        self.assertEqual(p(RISE - 1800), "dawn")
        self.assertEqual(p(RISE + 7199), "dawn")
        self.assertEqual(p(RISE + 7200), "day")
        self.assertEqual(p(SET - 3601), "day")
        self.assertEqual(p(SET - 3600), "dusk")
        self.assertEqual(p(SET + 1799), "dusk")
        self.assertEqual(p(SET + 1800), "night")

    def test_kind(self):
        for code, kind in [(0, "clear"), (2, "clear"), (3, "cloudy"), (45, "cloudy"), (53, "rain"), (65, "rain"),
                           (71, "cloudy"), (81, "rain"), (95, "rain"), (99, "rain"), (None, "cloudy")]:
            self.assertEqual(server.sky_kind(code), kind, code)

    def test_colors(self):
        self.assertEqual(server.sky_colors("day", "rain"), ["#151E2A", "#1E2C3C", "#273A4E"])
        self.assertEqual(server.sky_colors("dusk", "rain"), ["#151E2A", "#1E2C3C", "#273A4E"])
        self.assertEqual(server.sky_colors("night", "rain"), ["#0B1018", "#111A26", "#18243A"])
        self.assertEqual(server.sky_colors("dawn", "clear"), ["#1E3F66", "#3D6C99", "#C88A5E"])


def fake_weather(now):
    day0 = now - now % 86400
    hours = [day0 + 3600 * i for i in range(72)]
    codes = [61] * 72
    codes[(now - day0) // 3600 + 3] = 3  # dry from 3 hours on
    return {"utc_offset_seconds": 3600,
            "current": {"temperature_2m": 9.4, "weather_code": 61},
            "hourly": {"time": hours, "temperature_2m": [10.0] * 72, "weather_code": codes},
            "daily": {"time": [day0, day0 + 86400, day0 + 172800], "weather_code": [61, 3, 0],
                      "temperature_2m_max": [12.6, 13, 14], "temperature_2m_min": [6.2, 6, 5],
                      "sunrise": [day0 + 6 * 3600] * 3, "sunset": [day0 + 16 * 3600] * 3,
                      "precipitation_probability_max": [90, 20, 0]}}


class WeatherTest(unittest.TestCase):
    def test_coherent(self):
        # 11 Nov 2026, Senigallia: current "Rovesci" (80) and a 61 day with 0.1 mm at 13 %; rain with 0.6 mm stays
        t = 1_794_423_600
        raw = {"current": {"time": t + 900, "weather_code": 80, "precipitation": 0.0},
               "hourly": {"time": [t, t + 3600, t + 7200], "weather_code": [80, 61, 61], "precipitation": [0.0, 0.0, 0.6],
                          "precipitation_probability": [13, 0, 23]},
               "daily": {"time": [t, t + 86400], "weather_code": [61, 61], "precipitation_sum": [0.1, 9.2],
                         "precipitation_probability_max": [13, 95]}}
        server.coherent(raw)
        self.assertEqual(raw["current"]["weather_code"], 3)
        self.assertEqual(raw["hourly"]["weather_code"], [3, 3, 61])
        self.assertEqual(raw["daily"]["weather_code"], [3, 61])  # 0.1 mm at 13 %: a trace
        raw["current"].update(weather_code=80, precipitation=0.3)  # raining now: stays, whatever the probability
        self.assertEqual(server.coherent(raw)["current"]["weather_code"], 80)
        old = fake_weather(t)  # no amounts (tests, older answers): untouched
        self.assertEqual(server.coherent(fake_weather(t)), old)

    def test_model_file_and_gaps(self):
        import tempfile
        old = server.WEATHER_MODEL_FILE
        try:
            with tempfile.TemporaryDirectory() as d:
                server.WEATHER_MODEL_FILE = d + "/model"
                self.assertEqual(server.weather_model(), "best_match")  # no file: default, revert = delete the file
                open(d + "/model", "w").write("italia_meteo_arpae_icon_2i\n")
                self.assertEqual(server.weather_model(), "italia_meteo_arpae_icon_2i")
                open(d + "/model", "w").write("x&models=evil")
                self.assertEqual(server.weather_model(), "best_match")
        finally:
            server.WEATHER_MODEL_FILE = old
        raw = {"current": {"temperature_2m": 18.4, "precipitation": None}, "hourly": {"time": [1, 2], "temperature_2m": [10.0, None],
               "precipitation_probability": [None, None]}, "daily": {"time": [1], "temperature_2m_max": [None]}}
        base = {"current": {"temperature_2m": 18.8, "precipitation": 0.0}, "hourly": {"time": [1, 2], "temperature_2m": [11.0, 12.0],
                "precipitation_probability": [5, 6]}, "daily": {"time": [1], "temperature_2m_max": [15]}}
        server.fill_gaps(raw, base)
        self.assertEqual(raw["current"], {"temperature_2m": 18.4, "precipitation": 0.0})
        self.assertEqual(raw["hourly"]["temperature_2m"], [10.0, 12.0])  # the model's own value wins, holes come from best_match
        self.assertEqual(raw["hourly"]["precipitation_probability"], [5, 6])
        self.assertEqual(raw["daily"]["temperature_2m_max"], [15])

    def test_build(self):
        now = 1_800_000_000 - 1_800_000_000 % 86400 + 10 * 3600 + 1500  # 10:25 UTC
        w = server.build_weather(fake_weather(now), now)
        self.assertEqual((w["temp"], w["max"], w["min"], w["desc"]), (9, 13, 6, "Pioggia leggera"))
        self.assertEqual([h["h"] for h in w["hourly"]], ["12", "13", "14", "15", "16", "17"])  # UTC+1
        self.assertEqual(w["rain_until"], "14:00")
        self.assertEqual(w["tomorrow"]["pop"], 20)
        sun, sky = server.sun_and_sky(w, now)
        self.assertEqual((sky["phase"], sky["kind"]), ("day", "rain"))
        self.assertEqual(sun["sunrise_txt"], "07:00")


class TimerTest(unittest.TestCase):
    def test_fmt(self):
        self.assertEqual(server.fmt_timer(452), "07:32")
        self.assertEqual(server.fmt_timer(0), "00:00")
        self.assertEqual(server.fmt_timer(-5), "00:00")
        self.assertEqual(server.fmt_timer(3725), "1:02:05")

    def test_normalize(self):
        resp = {"ringing": None, "timers": [
            {"label": "Sugo", "left_seconds": 760, "total_seconds": 1200, "running": True},
            {"label": "Pane", "left_seconds": 100, "total_seconds": 600, "running": False},
            {"label": "Pasta", "left_seconds": 452, "total_seconds": 600, "running": True},
            {"label": "", "left_seconds": 30, "running": True}]}
        t = server.normalize_timers(resp, 1000)
        self.assertEqual([x["label"] for x in t["items"]], ["", "Pasta", "Sugo", "Pane"])  # running soonest, paused last
        self.assertEqual(t["items"][1]["ends_at"], 1452)
        self.assertEqual(t["items"][0]["total"], 30)
        self.assertIsNone(t["items"][3]["ends_at"])
        self.assertIsNone(t["ringing"])
        self.assertEqual(server.normalize_timers({"ringing": {"label": ""}, "timers": []}, 0)["ringing"], "Timer")
        self.assertEqual(server.normalize_timers(None, 0), {"items": [], "ringing": None})


TOKEN = "secret-test-token-123"
CALLS = []
STATES = [
    {"entity_id": "light.cucina", "state": "on", "attributes": {}},
    {"entity_id": "light.sala", "state": "off", "attributes": {}},
    {"entity_id": "light.tavolo", "state": "unavailable", "attributes": {}},
    {"entity_id": "light.cucina_interna", "state": "off", "attributes": {}},
    {"entity_id": "light.kitchen_cucina_screen", "state": "on", "attributes": {"brightness": 128}},
    {"entity_id": "media_player.kitchen_cucina_speaker", "state": "idle", "attributes": {"volume_level": 0.4}},
    {"entity_id": "switch.presa_sala_2_channel_1_interruttore", "state": "off", "attributes": {}},
    {"entity_id": "light.lodge_demo_soggiorno", "state": "off", "attributes": {}},
    {"entity_id": "light.lodge_demo_letto", "state": "off", "attributes": {}},
]


class FakeHA(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, obj, code=200):
        if self.headers.get("Authorization") != "Bearer " + TOKEN:
            obj, code = {"message": "401"}, 401
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self.reply(STATES if self.path == "/api/states" else {}, 200 if self.path == "/api/states" else 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        CALLS.append((self.path, body))
        if self.path.startswith("/api/services/esphome/cucina_alarms_list?return_response"):
            return self.reply({"changed_states": [], "service_response": {"ringing": None, "timers": [
                {"label": "Pasta", "left_seconds": 452, "total_seconds": 600, "running": True}]}})
        self.reply([])


def serve(handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ha = serve(FakeHA)
        tok = tempfile.NamedTemporaryFile("w", delete=False)
        tok.write(TOKEN + "\n")
        tok.close()
        server.HA_URL = f"http://127.0.0.1:{cls.ha.server_address[1]}"
        server.TOKEN_FILE = tok.name
        server.fetch_weather = lambda loc: fake_weather(int(time.time()))  # no network in tests
        cls.app = serve(server.Handler)
        cls.base = f"http://127.0.0.1:{cls.app.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.ha.shutdown()
        cls.app.shutdown()

    def get(self, path):
        with urllib.request.urlopen(self.base + path) as r:
            return r.status, r.read()

    def post(self, path, body=None):
        req = urllib.request.Request(self.base + path, data=json.dumps(body or {}).encode(), method="POST")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code

    def test_state(self):
        server._ha_cache["at"] = 0
        code, raw = self.get("/api/state")
        self.assertEqual(code, 200)
        self.assertNotIn(TOKEN.encode(), raw)
        s = json.loads(raw)
        self.assertTrue(s["ha_ok"])
        self.assertEqual([(x["id"], x["on"], x["available"]) for x in s["lights"]["quick"]],
                         [("light.cucina", True, True), ("light.sala", False, True), ("light.tavolo", False, False)])
        ids = [x["id"] for x in s["lights"]["lights"]]
        self.assertNotIn("light.kitchen_cucina_screen", ids)  # Echo excluded
        self.assertIn("light.cucina_interna", ids)
        self.assertEqual(s["lights"]["on_count"], 1)
        self.assertEqual(s["timers"]["items"][0]["text"], "07:32")
        self.assertEqual(s["echo"], {"brightness": 50, "volume": 40})
        self.assertEqual(s["energy"], {"configured": False})
        self.assertIn(s["sky"]["phase"], ("dawn", "day", "dusk", "night"))

    def test_pages(self):
        for p in ("/", "/energia", "/luci"):
            code, raw = self.get(p)
            self.assertEqual(code, 200)
            self.assertIn(b"Cielo vivo", raw)

    def test_toggle(self):
        CALLS.clear()
        self.assertEqual(self.post("/api/light/light.sala/toggle"), 200)
        self.assertIn(("/api/services/light/toggle", {"entity_id": "light.sala"}), CALLS)
        self.assertEqual(self.post("/api/light/switch.presa_sala_2_channel_1_interruttore/toggle"), 200)
        self.assertIn(("/api/services/switch/toggle", {"entity_id": "switch.presa_sala_2_channel_1_interruttore"}), CALLS)
        self.assertEqual(self.post("/api/light/lock.porta/toggle"), 404)  # only known lights/plugs
        self.assertEqual(self.post("/api/echo/volume", {"pct": 150}), 200)
        self.assertEqual(CALLS[-1][1]["volume_level"], 1.0)
        self.assertEqual(self.post("/api/echo/volume", {"pct": "x"}), 400)


class EnergyTest(unittest.TestCase):
    def test_units_and_derived(self):
        old = server.CFG["energy"]
        server.CFG["energy"] = {**old, "entities": {"pv_power": "sensor.pv", "load_power": "sensor.load", "grid_power": "sensor.grid",
                                                    "load_today": "sensor.lt", "import_today": "sensor.it",
                                                    "pv_today": "sensor.pt", "export_today": "sensor.et"},
                                "grid_import_positive": False}
        try:
            st = lambda e, v, u: {"entity_id": e, "state": str(v), "attributes": {"unit_of_measurement": u}}
            v = server.energy_from([st("sensor.pv", 2400, "W"), st("sensor.load", 0.9, "kW"), st("sensor.grid", 500, "W"),
                                    st("sensor.lt", 8.6, "kWh"), st("sensor.it", 1.2, "kWh"), st("sensor.pt", 11.3, "kWh"),
                                    st("sensor.et", 2.0, "kWh")])
        finally:
            server.CFG["energy"] = old
        self.assertEqual((v["pv_power"], v["load_power"], v["grid_power"]), (2.4, 0.9, -0.5))
        self.assertEqual(v["self_sufficiency"], 86)
        self.assertAlmostEqual(v["savings"], 2.33, delta=0.011)

    def test_stale_and_autonomy(self):
        old = server.CFG["energy"]
        server.CFG["energy"] = {**old, "battery_capacity_kwh": 10, "entities": {"pv_power": "sensor.pv", "battery_power": "sensor.bat", "battery_soc": "sensor.soc"}}
        try:
            ts = lambda ago: datetime.fromtimestamp(time.time() - ago, timezone.utc).isoformat()
            st = lambda e, v, u, ago: {"entity_id": e, "state": str(v), "last_updated": ts(ago), "attributes": {"unit_of_measurement": u}}
            fresh = server.energy_from([st("sensor.pv", 0, "W", 5), st("sensor.bat", -200, "W", 5), st("sensor.soc", 50, "%", 5)])
            old_ = server.energy_from([st("sensor.pv", 2000, "W", 600), st("sensor.bat", -200, "W", 5), st("sensor.soc", 50, "%", 5)])
            slow = server.energy_from([st("sensor.pv", 0, "W", 5), st("sensor.bat", -50, "W", 5), st("sensor.soc", 50, "%", 5)])
        finally:
            server.CFG["energy"] = old
        self.assertEqual((fresh["stale"], fresh["autonomy_h"], fresh["pv_power"]), (False, 25.0, 0.0))
        self.assertEqual((old_["stale"], old_["pv_power"]), (True, None))  # stale = "—", never the last value
        self.assertIsNone(slow["autonomy_h"])  # discharge under 100 W: not reliable


class V1Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        cls.old = (server.DEVICES_DIR, server.APPS_DIR, server.ADMIN_HASH, server.HA_URL, server.TOKEN_FILE, server.fetch_weather,
                   server.BRIDGE_SECRET_FILE)
        server.BRIDGE_SECRET_FILE = str(tmp / "bridge.secret")
        server.DEVICES_DIR, server.APPS_DIR = tmp / "devices", tmp / "apps"
        server.APPS_DIR.mkdir()
        cls.tok = {}
        for dev, tmpl in (("cucina", "cucina"), ("lodge", "lodge-demo")):  # also exercises the add-device CLI
            server.add_device(dev, tmpl, token_file=str(tmp / (dev + ".tok")))
            cls.tok[dev] = (tmp / (dev + ".tok")).read_text().strip()
        cls.ha = serve(FakeHA)
        hatok = tmp / "ha"
        hatok.write_text(TOKEN)
        server.HA_URL, server.TOKEN_FILE = f"http://127.0.0.1:{cls.ha.server_address[1]}", str(hatok)
        server.fetch_weather = lambda loc: fake_weather(int(time.time()))
        server._weather.clear()
        server._ha_cache["at"] = 0
        salt = b"0123456789abcdef"
        server.ADMIN_HASH = "scrypt:%s:%s" % (salt.hex(), hashlib.scrypt(b"pw", salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex())
        (server.APPS_DIR / "t.apk").write_bytes(b"APKDATA")
        (server.APPS_DIR / "latest.json").write_text(json.dumps({"version_code": 7, "version_name": "1.2", "file": "t.apk"}))
        cls.app = serve(server.Handler)
        cls.base = f"http://127.0.0.1:{cls.app.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.ha.shutdown()
        cls.app.shutdown()
        (server.DEVICES_DIR, server.APPS_DIR, server.ADMIN_HASH, server.HA_URL, server.TOKEN_FILE, server.fetch_weather,
         server.BRIDGE_SECRET_FILE) = cls.old
        cls.tmp.cleanup()

    def req(self, path, dev=None, method="GET", body=None, headers=None):
        h = dict(headers or {})
        if dev:
            h["Authorization"] = "Bearer " + (self.tok.get(dev) or dev)
        r = urllib.request.Request(self.base + path, method=method, headers=h,
                                   data=None if method == "GET" else json.dumps(body or {}).encode())
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_auth(self):
        for p in ("/api/v1/profile", "/api/v1/state", "/api/v1/app/latest", "/api/v1/app/download", "/api/v1/voice-secret"):
            self.assertEqual(self.req(p)[0], 401, p)
            self.assertEqual(self.req(p, "wrong-token")[0], 401, p)
        self.assertEqual(self.req("/api/v1/lights/light.cucina/toggle", method="POST")[0], 401)
        self.assertEqual(self.req("/api/v1/heartbeat", method="POST")[0], 401)
        self.assertEqual(self.req("/api/v1/profile", "cucina")[0], 200)
        stored = (server.DEVICES_DIR / "cucina.json").read_text()
        self.assertNotIn(self.tok["cucina"], stored)  # only the hash is on disk
        self.assertIn(hashlib.sha256(self.tok["cucina"].encode()).hexdigest(), stored)

    def test_profile(self):
        p = json.loads(self.req("/api/v1/profile", "lodge")[1])
        self.assertNotIn("token_sha256", p)
        self.assertEqual((p["id"], p["screens"], p["brand"]["name"]), ("lodge", ["home", "luci", "impostazioni"], "CyberGlamp"))
        self.assertEqual(len(p["profile_version"]), 16)
        self.assertEqual(p["profile_version"], json.loads(self.req("/api/v1/state", "lodge")[1])["profile_version"])
        self.assertNotEqual(p["profile_version"], json.loads(self.req("/api/v1/profile", "cucina")[1])["profile_version"])

    def test_app_schema_and_voice(self):
        p = json.loads(self.req("/api/v1/profile", "cucina")[1])
        self.assertEqual(p["version"], p["profile_version"])
        self.assertEqual((p["logo_text"], p["timezone"], p["colors"]["accent"]), ("CyberTick", "Europe/Rome", "#B6E04B"))
        self.assertEqual(p["quick_lights"][2], {"id": "light.scala", "name": "Scala"})
        v = p["voice"]
        self.assertEqual((v["stt_port"], v["tts_port"], v["place"]), (10300, 10200, "Senigallia, Italy"))
        self.assertNotIn("llm_key", json.dumps(p))
        self.assertNotIn("voice", json.loads(self.req("/api/v1/profile", "lodge")[1]))  # no voice section, none sent

    def test_voice_secret(self):
        Path(server.BRIDGE_SECRET_FILE).unlink(missing_ok=True)
        self.assertEqual(self.req("/api/v1/voice-secret", "cucina")[0], 503)  # not configured on the server
        Path(server.BRIDGE_SECRET_FILE).write_text("s3cr3t-bridge\n")
        code, raw = self.req("/api/v1/voice-secret", "cucina")
        self.assertEqual((code, json.loads(raw)), (200, {"llm_key": "s3cr3t-bridge"}))
        self.assertEqual(self.req("/api/v1/voice-secret", "lodge")[0], 404)  # profile without voice
        self.assertEqual(self.req("/api/v1/voice-secret", "wrong-token")[0], 401)
        self.assertEqual(self.req("/api/v1/voice-secret", method="POST")[0], 401)
        for path in ("/api/v1/profile", "/api/v1/state"):
            self.assertNotIn(b"s3cr3t-bridge", self.req(path, "cucina")[1])
        self.assertNotIn(b"s3cr3t-bridge", (server.DEVICES_DIR / "cucina.json").read_bytes())

    def test_state_per_profile(self):
        server._ha_cache["at"] = 0
        c = json.loads(self.req("/api/v1/state", "cucina")[1])
        legacy = json.loads(urllib.request.urlopen(self.base + "/api/state").read())
        # cucina profile == legacy config, but for the plugs and the quick lights (Cucina, Sala, Scala: Scala is a light, switch_as_x)
        self.assertEqual({k: v for k, v in c["lights"].items() if k not in ("plugs", "quick")}, {k: v for k, v in legacy["lights"].items() if k not in ("plugs", "quick")})
        self.assertEqual([q["id"] for q in c["lights"]["quick"]], ["light.cucina", "light.sala", "light.scala"])
        self.assertEqual([p["name"] for p in c["lights"]["plugs"]], ["Presa scale 2", "Presa sala 2"])
        self.assertNotIn("switch.presa_sala_2_channel_1_interruttore", [p["id"] for p in c["lights"]["plugs"]])
        self.assertEqual(c["timers"], {"items": [], "ringing": None})  # S4: the Echo profile has no esphome alarms service
        self.assertEqual(legacy["timers"]["items"][0]["text"], "07:32")  # TECHO5's page (config.json) still has it
        self.assertEqual(c["weather"]["temp"], 9)
        l = json.loads(self.req("/api/v1/state", "lodge")[1])
        self.assertEqual([x["id"] for x in l["lights"]["quick"]], ["light.lodge_demo_soggiorno", "light.lodge_demo_letto"])
        self.assertEqual(sorted(x["id"] for x in l["lights"]["lights"]), ["light.lodge_demo_letto", "light.lodge_demo_soggiorno"])
        self.assertEqual(l["energy"], {"configured": False})
        self.assertEqual(l["timers"], {"items": [], "ringing": None})
        self.assertEqual(l["echo"], {"brightness": None, "volume": None})
        self.assertEqual(l["location"], "Lodge demo")
        self.assertEqual(len(server._weather), 2)  # one weather entry per lat/lon

    def test_isolation(self):
        CALLS.clear()
        self.assertEqual(self.req("/api/v1/lights/light.cucina/toggle", "lodge", "POST")[0], 404)
        self.assertEqual(self.req("/api/v1/lights/lock.porta/toggle", "cucina", "POST")[0], 404)
        self.assertEqual([c for c in CALLS if "toggle" in c[0]], [])
        self.assertEqual(self.req("/api/v1/lights/light.lodge_demo_letto/toggle", "lodge", "POST")[0], 200)
        self.assertIn(("/api/services/light/toggle", {"entity_id": "light.lodge_demo_letto"}), CALLS)
        self.assertEqual(self.req("/api/v1/lights/light.sala/toggle", "cucina", "POST")[0], 200)

    def test_app(self):
        code, raw = self.req("/api/v1/app/latest", "cucina")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(raw), {"version_code": 7, "version_name": "1.2", "url": "/api/v1/app/download",
                                           "sha256": hashlib.sha256(b"APKDATA").hexdigest()})
        self.assertEqual(self.req("/api/v1/app/download", "cucina"), (200, b"APKDATA"))

    def test_app_per_abi(self):
        (server.APPS_DIR / "a.apk").write_bytes(b"ARM64")
        old = (server.APPS_DIR / "latest.json").read_text()
        try:
            (server.APPS_DIR / "latest.json").write_text(json.dumps({"version_code": 3030, "version_name": "1.2", "file": "t.apk", "abis": {
                "armeabi-v7a": {"version_code": 3030, "file": "t.apk"}, "arm64-v8a": {"version_code": 4030, "file": "a.apk"}}}))
            sha = lambda b: hashlib.sha256(b).hexdigest()
            want = lambda code, b, q="": {"version_code": code, "version_name": "1.2", "url": "/api/v1/app/download" + q, "sha256": sha(b)}
            get = lambda q: json.loads(self.req("/api/v1/app/latest" + q, "cucina")[1])
            self.assertEqual(get(""), want(3030, b"APKDATA"))  # an app that sends no ABI (or an old one): the top level, the v7a APK of the Echo
            self.assertEqual(get("?abi=armeabi-v7a,armeabi"), want(3030, b"APKDATA", "?abi=armeabi-v7a"))  # the Echo
            self.assertEqual(get("?abi=arm64-v8a,armeabi-v7a,armeabi"), want(4030, b"ARM64", "?abi=arm64-v8a"))  # a 64-bit tablet
            self.assertEqual(get("?abi=x86_64"), want(3030, b"APKDATA"))  # an ABI we have no APK for: the default
            self.assertEqual(self.req("/api/v1/app/download?abi=arm64-v8a", "cucina"), (200, b"ARM64"))
            self.assertEqual(self.req("/api/v1/app/download?abi=armeabi-v7a", "cucina"), (200, b"APKDATA"))
            self.assertEqual(self.req("/api/v1/app/download", "cucina"), (200, b"APKDATA"))
        finally:
            (server.APPS_DIR / "latest.json").write_text(old)

    def test_heartbeat_and_admin(self):
        self.assertEqual(self.req("/api/v1/heartbeat", "lodge", "POST", {"app_version": "1.2", "uptime": 99, "battery": 80, "evil": "x"})[0], 200)
        self.assertEqual(self.req("/api/v1/heartbeat", "lodge", "POST", [1])[0], 400)
        hb = server.HEARTBEATS["lodge"]
        self.assertEqual((hb["app_version"], hb["uptime"], "evil" in hb), ("1.2", 99, False))
        basic = lambda pw: {"Authorization": "Basic " + base64.b64encode(b"admin:" + pw).decode()}
        self.assertEqual(self.req("/admin")[0], 401)
        self.assertEqual(self.req("/admin", headers=basic(b"nope"))[0], 401)
        code, page = self.req("/admin", headers=basic(b"pw"))
        self.assertEqual(code, 200)
        self.assertIn(b"lodge", page)
        self.assertIn(b"1.2", page)
        self.assertNotIn(b"token_sha256", page)
        self.assertEqual(self.req("/admin", headers={**basic(b"pw"), "X-Forwarded-For": "8.8.8.8"})[0], 403)  # behind a tunnel
        self.assertEqual(self.req("/api/state", headers={"X-Forwarded-For": "8.8.8.8"})[0], 403)

    def raw_post(self, path, length, body=b"", dev=None):
        c = http.client.HTTPConnection("127.0.0.1", self.app.server_address[1], timeout=5)
        c.putrequest("POST", path)
        c.putheader("Content-Length", length)
        if dev:
            c.putheader("Authorization", "Bearer " + self.tok[dev])
        c.endheaders(body)
        status = c.getresponse().status
        c.close()
        return status

    def test_content_length_checked_before_reading(self):
        for path, dev in (("/api/echo/volume", None), ("/api/v1/heartbeat", "cucina")):
            self.assertEqual(self.raw_post(path, "-1", dev=dev), 400, path)  # would read until EOF
            self.assertEqual(self.raw_post(path, "abc", dev=dev), 400, path)
            self.assertEqual(self.raw_post(path, "5000", dev=dev), 413, path)
        self.assertEqual(self.raw_post("/api/v1/heartbeat", "2", b"{}", "cucina"), 200)

    def test_slow_client_is_dropped(self):
        self.assertEqual(server.Handler.timeout, 10)
        old, server.Handler.timeout = server.Handler.timeout, 0.3
        try:
            s = socket.create_connection(("127.0.0.1", self.app.server_address[1]), timeout=5)
            s.sendall(b"POST /api/echo/volume HTTP/1.1\r\nContent-Length: 50\r\n\r\n{")  # then nothing
            t = time.monotonic()
            while s.recv(4096):  # whatever it answers, it must hang up
                pass
            self.assertLess(time.monotonic() - t, 3)
            s.close()
        finally:
            server.Handler.timeout = old

    def conn(self):
        return http.client.HTTPConnection("127.0.0.1", self.app.server_address[1], timeout=5)

    def test_keep_alive_many_requests_on_one_connection_each_with_a_length(self):
        """§12ah: HTTP/1.1, so the Echo reuses its connection; a reply without Content-Length would hang the client, so every kind is checked."""
        c = self.conn()
        auth = {"Authorization": "Bearer " + self.tok["cucina"]}
        calls = [("GET", "/api/v1/profile", auth, None, 200), ("GET", "/api/v1/profile", {}, None, 401), ("GET", "/api/v1/nope", auth, None, 404),
                 ("POST", "/api/v1/heartbeat", auth, b'{"uptime": 1}', 200), ("GET", "/api/v1/app/download", auth, None, 200),
                 ("GET", "/api/state", {}, None, 200), ("GET", "/api/state", {"X-Forwarded-For": "8.8.8.8"}, None, 403)]
        sock = None
        for method, path, headers, body, code in calls:
            c.request(method, path, body=body, headers=headers)
            r = c.getresponse()
            data = r.read()
            self.assertEqual((r.status, r.version, r.will_close), (code, 11, False), path)
            self.assertEqual(r.getheader("Content-Length"), str(len(data)), path)
            sock = sock or c.sock
            self.assertIs(c.sock, sock, path)  # the same TCP connection all along
        c.close()

    def test_keep_alive_a_body_nobody_read_is_not_taken_for_the_next_request(self):
        c = self.conn()
        c.request("POST", "/api/v1/heartbeat", body=b'{"uptime": 1, "pad": "' + b"x" * 300 + b'"}')  # no token: 401 before the body is read
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 401)
        c.request("GET", "/api/v1/profile", headers={"Authorization": "Bearer " + self.tok["cucina"]})
        r = c.getresponse()
        self.assertEqual((r.status, json.loads(r.read())["id"]), (200, "cucina"))  # the 300 bytes were skipped, not parsed as a request line
        c.putrequest("POST", "/api/echo/volume")  # too long a body: 413 (declared 5000, sent 5000)
        c.putheader("Content-Length", "5000")
        c.endheaders(b"x" * 5000)
        r = c.getresponse()
        r.read()
        self.assertEqual(r.status, 413)
        c.request("GET", "/api/v1/profile", headers={"Authorization": "Bearer " + self.tok["cucina"]})
        self.assertEqual(c.getresponse().status, 200)
        c.close()

    def test_keep_alive_closes_when_the_body_cannot_be_skipped(self):
        for head in (b"Content-Length: 1000000\r\n", b"Transfer-Encoding: chunked\r\n"):
            s = socket.create_connection(("127.0.0.1", self.app.server_address[1]), timeout=5)
            s.sendall(b"POST /api/v1/heartbeat HTTP/1.1\r\nHost: x\r\n" + head + b"\r\n")
            got = b""
            while chunk := s.recv(4096):  # the server answers 401 and hangs up: recv ends
                got += chunk
            self.assertTrue(got.startswith(b"HTTP/1.1 401"), head)
            s.close()

    def test_keep_alive_a_head_with_a_body_gets_one_answer_and_the_body_is_skipped(self):
        s = socket.create_connection(("127.0.0.1", self.app.server_address[1]), timeout=5)
        s.sendall(b"HEAD /index.html HTTP/1.1\r\nHost: x\r\nContent-Length: 30\r\n\r\n" + b"x" * 30
                  + b"GET /index.html HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n")
        got = b""
        while chunk := s.recv(65536):
            got += chunk
        s.close()
        self.assertEqual(got.count(b"HTTP/1.1 200"), 2, got[:300])  # HEAD and GET: the 30 bytes were not taken for a request (a 400)
        self.assertEqual(got.count(b"HTTP/1.1 "), 2, got[:300])

    def test_keep_alive_closes_after_the_answer_when_there_is_a_transfer_encoding(self):
        s = socket.create_connection(("127.0.0.1", self.app.server_address[1]), timeout=2)
        s.sendall(b"POST /api/v1/heartbeat HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer " + self.tok["cucina"].encode()
                  + b"\r\nTransfer-Encoding: chunked\r\nContent-Length: 2\r\n\r\n{}")  # both: the chunked framing is not ours to read, so no next request
        got = b""
        try:
            while chunk := s.recv(65536):  # the server answers and hangs up
                got += chunk
        except socket.timeout:
            self.fail("the connection was kept open: " + repr(got[:80]))
        finally:
            s.close()
        self.assertTrue(got.startswith(b"HTTP/1.1 200"), got[:80])

    def test_keep_alive_an_idle_connection_is_dropped(self):
        old, server.Handler.timeout = server.Handler.timeout, 0.4
        try:
            c = self.conn()
            c.request("GET", "/api/v1/profile", headers={"Authorization": "Bearer " + self.tok["cucina"]})
            c.getresponse().read()
            t = time.monotonic()
            self.assertEqual(c.sock.recv(10), b"")  # the server hangs up after its timeout, it does not keep the thread for ever
            self.assertLess(time.monotonic() - t, 3)
            c.close()
        finally:
            server.Handler.timeout = old

    def test_admin_check_is_serialised(self):
        out = []
        with server._admin_lock:  # another scrypt running
            t = threading.Thread(target=lambda: out.append(server.check_admin("pw")))
            t.start()
            t.join(0.2)
            self.assertTrue(t.is_alive())
        t.join(5)
        self.assertEqual(out, [True])
        self.assertFalse(server.check_admin("nope"))


if __name__ == "__main__":
    unittest.main()
