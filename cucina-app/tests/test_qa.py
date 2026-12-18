"""QA night 11 Nov: adversarial tests, one regression per bug found (see HANDOFF §12i)."""
import base64
import http.client
import json
import math
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import commands  # noqa: E402
import publish_apk  # noqa: E402
import recipes  # noqa: E402
import server  # noqa: E402
import shopping  # noqa: E402
import tests.test_server as T  # noqa: E402


class Base(unittest.TestCase):
    setUpClass = classmethod(T.V1Test.setUpClass.__func__)
    tearDownClass = classmethod(T.V1Test.tearDownClass.__func__)
    req = T.V1Test.req

    def setUp(self):
        self.mods = server.V1_MODULES
        server._MODS.clear()
        server.ADMIN_SECTIONS[:] = []
        commands.QUEUE.clear()
        server.HEARTBEATS.clear()
        T.CALLS.clear()
        server._ha_cache["at"] = 0

    def tearDown(self):
        server.V1_MODULES = self.mods

    def raw(self, method, path, headers=None, body=b"", dev=None, timeout=5):
        """(status, headers, body) through http.client; status 0 if the server dropped the connection without answering."""
        h = dict(headers or {})
        if dev:
            h["Authorization"] = "Bearer " + self.tok[dev]
        c = http.client.HTTPConnection("127.0.0.1", self.app.server_address[1], timeout=timeout)
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            return r.status, r, r.read()
        except (http.client.HTTPException, OSError):
            return 0, None, b""
        finally:
            c.close()

    def basic(self, pw=b"pw"):
        return {"Authorization": "Basic " + base64.b64encode(b"u:" + pw).decode()}


# ---------------------------------------------------------------- auth / LAN / CSRF

class AuthTest(Base):
    V1_GET = ["/api/v1/profile", "/api/v1/state", "/api/v1/voice-secret", "/api/v1/app/latest", "/api/v1/app/download",
              "/api/v1/commands", "/api/v1/recipes", "/api/v1/recipes/x", "/api/v1/recipes/media/x.mp4", "/api/v1/shopping",
              "/api/v1/weather", "/api/v1/radar", "/api/v1/cameras", "/api/v1/nope"]
    V1_POST = ["/api/v1/heartbeat", "/api/v1/lights/light.sala/toggle", "/api/v1/commands/abc/ack", "/api/v1/recipes/import",
               "/api/v1/recipes/x/delete", "/api/v1/shopping/add", "/api/v1/scenes/script.tutto_spento/run", "/api/v1/nope"]

    def test_every_v1_route_needs_a_token(self):
        for p in self.V1_GET:
            for auth in (None, "Bearer", "Bearer ", "Bearer wrong", "Basic abc", self.tok["cucina"]):  # the bare token, no scheme
                h = {"Authorization": auth} if auth else {}
                self.assertEqual(self.raw("GET", p, h)[0], 401, (p, auth))
        for p in self.V1_POST:
            self.assertEqual(self.raw("POST", p, {}, b"{}")[0], 401, p)
        # the token in the query string or in another header is not a credential
        self.assertEqual(self.raw("GET", "/api/v1/profile?token=" + self.tok["cucina"])[0], 401)
        self.assertEqual(self.raw("GET", "/api/v1/profile", {"X-Api-Key": self.tok["cucina"]})[0], 401)
        # the scheme is case-insensitive, the whitespace tolerated
        self.assertEqual(self.raw("GET", "/api/v1/profile", {"Authorization": "bearer  " + self.tok["cucina"]})[0], 200)

    def test_double_slash_and_encoded_paths_do_not_skip_auth(self):
        for p in ("//api/v1/state", "//x/api/v1/state", "/api//v1/state", "/API/v1/state", "/api/v1/../v1/state", "/%61pi/v1/state"):
            code, _, body = self.raw("GET", p)
            self.assertNotEqual(code, 200, p)
            self.assertNotIn(b'"lights"', body, p)
        for p in ("//x/admin", "/admin/", "/admin/../admin"):
            self.assertNotEqual(self.raw("GET", p)[0], 200, p)

    def test_lan_only_everywhere(self):
        for hdr in ("X-Forwarded-For", "Forwarded", "CF-Connecting-IP"):
            h = {hdr: "8.8.8.8", **self.basic()}
            for method, p in (("GET", "/"), ("GET", "/api/state"), ("GET", "/api/devices"), ("GET", "/admin"), ("GET", "/app.js"),
                              ("POST", "/api/light/light.sala/toggle"), ("POST", "/api/echo/brightness"), ("POST", "/api/timer/stop"),
                              ("POST", "/api/commands"), ("POST", "/admin/command"), ("POST", "/admin/recipes/import")):
                self.assertEqual(self.raw(method, p, h, b"{}" if method == "POST" else b"")[0], 403, (hdr, p))
        self.assertEqual(T.CALLS, [])

    def test_static_does_not_leak_sources(self):
        for p in ("/../server.py", "/%2e%2e/server.py", "/..%2fserver.py", "/fonts/../../config.json", "/devices/cucina.json",
                  "/server.py", "/config.json", "/%2e%2e%2fconfig.json", "/../../../../etc/passwd"):
            code, _, body = self.raw("GET", p)
            self.assertNotIn(b"HA_TOKEN_FILE", body, p)
            self.assertNotIn(b"quick_lights", body, p)
            self.assertNotIn(b"root:", body, p)
            self.assertIn(code, (301, 400, 404), p)


class CsrfTest(Base):
    """The legacy page API has no login (LAN only): a web page opened in a browser on the LAN must not drive it cross-origin."""

    def test_cross_origin_post_is_refused(self):
        host = f"127.0.0.1:{self.app.server_address[1]}"
        for p, body in (("/api/light/light.sala/toggle", b""), ("/api/echo/brightness", b'{"pct":5}'), ("/api/echo/volume", b'{"pct":5}'),
                        ("/api/timer/stop", b"")):
            for origin in ("http://evil.example", "null", "http://127.0.0.1:1"):
                # a simple request: text/plain, no preflight, so the browser sends it with the user's LAN position
                code = self.raw("POST", p, {"Origin": origin, "Content-Type": "text/plain"}, body)[0]
                self.assertEqual(code, 403, (p, origin))
        self.assertEqual(T.CALLS, [])
        self.assertEqual(self.raw("POST", "/api/light/light.sala/toggle", {"Origin": "http://" + host}, b"")[0], 200)  # the page itself
        self.assertEqual(self.raw("POST", "/api/light/light.sala/toggle", {}, b"")[0], 200)  # curl / no Origin

    def test_admin_form_checks_origin_and_auth(self):
        host = f"127.0.0.1:{self.app.server_address[1]}"
        form = b"device=cucina&name=reboot&value="
        self.assertEqual(self.raw("POST", "/admin/command", {}, form)[0], 401)
        self.assertEqual(self.raw("POST", "/admin/command", {**self.basic(b"bad")}, form)[0], 401)
        for origin in ("http://evil.example", "null"):
            self.assertEqual(self.raw("POST", "/admin/command", {**self.basic(), "Origin": origin}, form)[0], 403, origin)
        self.assertEqual(commands.QUEUE, {})
        self.assertEqual(self.raw("POST", "/admin/command", {**self.basic(), "Origin": "http://" + host}, form)[0], 303)
        self.assertEqual(self.raw("POST", "/admin/command", {**self.basic()}, b"device=cucina&name=reboot\xff=1")[0], 400)  # not UTF-8
        self.assertEqual(self.raw("POST", "/admin/unknown", {**self.basic()}, form)[0], 404)


# ---------------------------------------------------------------- body parsing and heartbeat

class BodyTest(Base):
    def test_deeply_nested_json_is_a_400_not_a_dropped_connection(self):
        for dev_path in ("/api/v1/heartbeat", "/api/v1/commands/abc/ack", "/api/v1/shopping/add"):
            self.assertEqual(self.raw("POST", dev_path, {}, b"[" * 3000, dev="cucina")[0], 400, dev_path)
        self.assertEqual(self.raw("POST", "/api/echo/volume", {}, b"[" * 3000)[0], 400)
        self.assertEqual(self.raw("POST", "/api/v1/heartbeat", {}, b"[" * 2000 + b"]" * 2000, dev="cucina")[0], 400)  # valid JSON, but not an object

    def test_non_json_bodies(self):
        for body in (b"\xff\xfe", b"{", b"nul", b"\x00", '{"battery": "é"'.encode()):
            self.assertEqual(self.raw("POST", "/api/v1/heartbeat", {}, body, dev="cucina")[0], 400, body)
        for body in (b"null", b"1", b'"x"', b"true"):
            self.assertEqual(self.raw("POST", "/api/v1/heartbeat", {}, body, dev="cucina")[0], 400, body)

    def test_heartbeat_types(self):
        def beat(**kw):
            server.HEARTBEATS.clear()
            self.assertEqual(self.raw("POST", "/api/v1/heartbeat", {}, json.dumps(kw).encode(), dev="cucina")[0], 200)
            return server.HEARTBEATS["cucina"]
        hb = beat(brightness=True, version_code=True, wifi_rssi=False, free_mem_mb=True, uptime=True, battery=True, screen_on=1,
                  charging="yes", temps=[1], app_version=5, foreground=None, last_crash=["x"])
        self.assertEqual(set(hb) - {"ip", "at"}, set(), "a bool is not a number, 1 is not a bool: %r" % hb)
        hb = beat(brightness=101)
        self.assertNotIn("brightness", hb)  # contract: 0-100
        hb = beat(brightness=-1)
        self.assertNotIn("brightness", hb)
        self.assertEqual(beat(brightness=0)["brightness"], 0)
        self.assertEqual(beat(brightness=100)["brightness"], 100)
        self.assertEqual(beat(uptime=12.5, battery=80)["uptime"], 12.5)
        self.assertEqual(beat(app_version="é" * 500)["app_version"], "é" * 200)

    def test_non_finite_numbers_never_reach_the_json_endpoints(self):
        for body in (b'{"uptime": NaN}', b'{"battery": Infinity}', b'{"uptime": -Infinity}', b'{"uptime": 1e999}',
                     b'{"temps": {"cpu": NaN}}', b'{"temps": {"cpu": 1e999}}'):
            code = self.raw("POST", "/api/v1/heartbeat", {}, body, dev="cucina")[0]
            self.assertEqual(code, 400, body)
        self.assertEqual(self.raw("POST", "/api/v1/heartbeat", {}, b'{"uptime": 5}', dev="cucina")[0], 200)
        code, _, body = self.raw("GET", "/api/devices")
        json.loads(body, parse_constant=lambda c: self.fail("non-JSON constant " + c))
        self.assertEqual(code, 200)

    def test_oversize_and_header_oddities(self):
        self.assertEqual(self.raw("POST", "/api/v1/heartbeat", {}, b"{" + b" " * 5000 + b"}", dev="cucina")[0], 413)
        # Content-Length lies: shorter than the body -> the JSON is cut and rejected, longer -> the read times out (not tested: slow)
        c = http.client.HTTPConnection("127.0.0.1", self.app.server_address[1], timeout=5)
        c.putrequest("POST", "/api/v1/heartbeat")
        c.putheader("Content-Length", "3")
        c.putheader("Authorization", "Bearer " + self.tok["cucina"])
        c.endheaders(b'{"uptime": 5}')
        self.assertEqual(c.getresponse().status, 400)
        c.close()


# ---------------------------------------------------------------- Home Assistant and state

class HaTest(Base):
    def setUp(self):
        super().setUp()
        self.old_url = server.HA_URL
        server.HA_URL = "http://127.0.0.1:1"  # nothing listens: connection refused

    def tearDown(self):
        server.HA_URL = self.old_url
        server._ha_cache.update(at=0, data=None)
        super().tearDown()

    def test_ha_down_is_502_for_every_write_and_state_stays_up(self):
        self.assertEqual(self.raw("GET", "/api/v1/state", dev="cucina")[0], 200)
        self.assertFalse(json.loads(self.raw("GET", "/api/v1/state", dev="cucina")[2])["ha_ok"])
        for p, body in (("/api/v1/lights/light.sala/toggle", b""), ("/api/v1/lights/light.cucina_interna/toggle", b""),
                        ("/api/v1/shopping/add", b'{"name":"latte"}'), ("/api/v1/scenes/script.tutto_spento/run", b""),
                        ("/api/light/light.cucina_interna/toggle", b""), ("/api/light/light.sala/toggle", b""), ("/api/timer/stop", b""),
                        ("/api/echo/brightness", b'{"pct":3}')):
            dev = "cucina" if p.startswith("/api/v1") else None
            self.assertEqual(self.raw("POST", p, {}, body, dev=dev)[0], 502, p)  # never 404: an offline queue drops a 404
        self.assertEqual(self.raw("GET", "/api/v1/shopping", dev="cucina")[0], 502)

    def test_weather_holes_do_not_kill_the_state(self):
        bad = T.fake_weather(int(time.time()))
        bad["current"]["temperature_2m"] = None  # a model with no value for now
        bad["daily"]["temperature_2m_max"][0] = None
        old = server.fetch_weather
        server.fetch_weather = lambda loc: bad
        server._weather.clear()
        try:
            server.weather_raw(server.CFG["location"])
            time.sleep(0.3)
            for p in ("/api/v1/state", "/api/state"):
                code, _, body = self.raw("GET", p, dev="cucina" if "v1" in p else None)
                self.assertEqual(code, 200, p)
                self.assertIsNone(json.loads(body)["weather"])  # the page shows "no weather", not a blank screen
        finally:
            server.fetch_weather = old
            server._weather.clear()


class LightsTest(unittest.TestCase):
    def test_echo_entities_are_hidden_in_every_profile(self):
        states = [{"entity_id": e, "state": "on", "attributes": {}} for e in
                  ("light.echo_cucina_schermo", "light.kitchen_cucina_screen", "light.sala", "light.echo_sala_schermo")]
        emulator = {"quick_lights": [], "lights_include": ["light.*"], "lights_exclude": ["light.kitchen_cucina_*"]}  # live emulatore.json
        ids = [x["id"] for x in server.lights_from(states, emulator)["lights"]]
        self.assertNotIn("light.echo_cucina_schermo", ids)
        self.assertNotIn("light.kitchen_cucina_screen", ids)
        self.assertIn("light.sala", ids)
        self.assertIn("light.echo_sala_schermo", ids)  # only the configured prefixes: other Echos are not guessed

    def test_template_profiles_match_config(self):
        for f in (ROOT / "profiles").glob("*.json"):
            prof = json.loads(f.read_text())
            if "light.*" in prof.get("lights_include", []):
                self.assertIn("light.echo_cucina_*", prof["lights_exclude"], f.name)


# ---------------------------------------------------------------- CLI

class CliTest(Base):
    def run_cli(self, *argv, token_file=None):
        env = {"PATH": "/usr/bin:/bin", "HA_TOKEN_FILE": token_file or server.TOKEN_FILE}
        return subprocess.run([sys.executable, str(ROOT / "server.py"), "command", *argv, "--url", self.base], capture_output=True,
                              text=True, env=env, timeout=30)

    def test_real_main_brightness(self):
        for value, args in (("40", {"pct": 40}), ("auto", {"pct": "auto"}), (" 7 ", {"pct": 7})):
            r = self.run_cli("cucina", "brightness", value)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(json.loads(r.stdout)["ok"], True)
            self.assertEqual(commands.QUEUE["cucina"][-1]["args"], args)
        r = self.run_cli("cucina", "screen", "off", "--ttl", "60")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(commands.QUEUE["cucina"][-1]["args"], {"on": False})

    def test_cli_errors_are_one_line_not_tracebacks(self):
        for argv, text in ((("cucina", "brightness", "40%"), "brightness"), (("cucina", "brightness", "0"), "400"),
                           (("cucina", "brightness"), "brightness"), (("nope", "reboot"), "404"), (("cucina", "shell"), "400"),
                           (("cucina", "screen", "maybe"), "on")):
            r = self.run_cli(*argv)
            self.assertNotEqual(r.returncode, 0, argv)
            self.assertNotIn("Traceback", r.stderr, argv)
            self.assertIn(text, r.stderr, argv)
        r = self.run_cli("cucina", "reboot", token_file="/nonexistent/token")
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotEqual(r.returncode, 0)
        wrong = Path(self.tmp.name) / "wrong"
        wrong.write_text("nope")
        r = self.run_cli("cucina", "reboot", token_file=str(wrong))
        self.assertIn("401", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_add_device_never_loses_the_token(self):
        d, old = Path(self.tmp.name) / "dev2", server.DEVICES_DIR
        server.DEVICES_DIR = d
        try:
            d.mkdir()
            tok = d.parent / "t2.tok"
            tok.write_text("exists")
            with self.assertRaises((SystemExit, OSError)):
                server.add_device("z1", "cucina", token_file=str(tok))
            self.assertFalse((d / "z1.json").exists(), "device created but its token was never written")
            for bad in ("z1\n", "Z1", "../x", "a" * 33, ""):
                with self.assertRaises(SystemExit):
                    server.add_device(bad, "cucina")
            with self.assertRaises(SystemExit):
                server.add_device("z2", "no-such-profile")
            self.assertEqual(list(d.glob("*.json")), [])
        finally:
            server.DEVICES_DIR = old


# ---------------------------------------------------------------- commands queue

class CommandsQaTest(Base):
    def enq(self, **b):
        return self.raw("POST", "/api/commands", {"Authorization": "Bearer " + T.TOKEN}, json.dumps(b).encode())

    def test_validation_edges(self):
        ok = {"device": "cucina", "name": "reboot", "args": {}}
        self.assertEqual(self.enq(**ok)[0], 200)
        for patch in ({"name": ["reboot"]}, {"name": None}, {"args": None}, {"args": []}, {"args": "x"}, {"ttl": 30.5}, {"ttl": "60"},
                      {"ttl": True}, {"ttl": -1}, {"ttl": None}, {"device": ["cucina"]}, {"device": 5}, {"name": "REBOOT"},
                      {"name": "brightness", "args": {"pct": 40.0}}, {"name": "brightness", "args": {"pct": "40"}},
                      {"name": "brightness", "args": {"pct": float("nan")}}, {"name": "screen", "args": {"on": 1}},
                      {"name": "open", "args": {"page": ["home"]}}, {"name": "open", "args": {"page": None}}):
            self.assertIn(self.enq(**{**ok, **patch})[0], (400, 404), patch)
        self.assertEqual(self.raw("POST", "/api/commands", {"Authorization": "Bearer " + T.TOKEN}, b"[]")[0], 404)
        self.assertEqual(self.raw("POST", "/api/commands", {"Authorization": "Bearer " + T.TOKEN}, b"{")[0], 400)
        self.assertEqual(self.raw("POST", "/api/commands", {"Authorization": "Bearer " + T.TOKEN}, b"x" * 5000)[0], 413)
        self.assertEqual(len(commands.QUEUE["cucina"]), 1)

    def test_concurrent_enqueue_and_ack(self):
        ids, errs = [], []

        def go():
            try:
                ids.append(json.loads(self.enq(device="cucina", name="brightness", args={"pct": 30})[2])["id"])
            except Exception as e:  # noqa: BLE001
                errs.append(e)
        ts = [threading.Thread(target=go) for _ in range(20)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        self.assertEqual(len(set(ids)), 1)  # twenty identical requests: one command
        self.assertEqual(len([c for c in commands.QUEUE["cucina"] if c["status"] == "pending"]), 1)
        out = []
        ts = [threading.Thread(target=lambda s=s: out.append(json.loads(self.raw(
            "POST", f"/api/v1/commands/{ids[0]}/ack", {}, json.dumps({"status": s}).encode(), dev="cucina")[2])["status"]))
              for s in ("done", "failed") * 10]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(set(out)), 1, out)  # all see the same winner

    def test_ack_shapes(self):
        cid = json.loads(self.enq(device="cucina", name="reboot", args={})[2])["id"]
        ack = lambda b: self.raw("POST", f"/api/v1/commands/{cid}/ack", {}, json.dumps(b).encode(), dev="cucina")[0]
        for bad in ({}, {"status": "done", "detail": 5}, {"status": "done", "detail": None}, {"status": ["done"]}, {"status": None}):
            self.assertEqual(ack(bad), 400, bad)
        for p in (f"/api/v1/commands/{cid}", f"/api/v1/commands/{cid}/ack/x", "/api/v1/commands//ack", f"/api/v1/commands/{cid}/nack"):
            self.assertEqual(self.raw("POST", p, {}, b'{"status":"done"}', dev="cucina")[0], 404, p)
        self.assertEqual(ack({"status": "done", "detail": "é" * 300}), 200)
        self.assertEqual(commands.QUEUE["cucina"][0]["detail"], "é" * 200)

    def test_expiry_is_per_command_and_status_survives(self):
        a = commands.enqueue(server.devices()["cucina"], "reboot", {}, ttl=10)
        b = commands.enqueue(server.devices()["cucina"], "restart_app", {}, ttl=600)
        for c in commands.QUEUE["cucina"]:
            if c["id"] == a["id"]:
                c["expires"] = time.time() - 1
        got = json.loads(self.raw("GET", "/api/v1/commands", dev="cucina")[2])["commands"]
        self.assertEqual([c["id"] for c in got], [b["id"]])
        self.assertLessEqual(got[0]["expires_in"], 600)
        # re-enqueueing the same pending command extends it but never shortens it
        again = commands.enqueue(server.devices()["cucina"], "restart_app", {}, ttl=10)
        self.assertEqual((again["id"], again["expires_in"] > 500), (b["id"], True))
        # an expired command can be queued again as a new one
        c = commands.enqueue(server.devices()["cucina"], "reboot", {}, ttl=10)
        self.assertNotEqual(c["id"], a["id"])

    def test_long_poll_wakes_on_any_device_command_only(self):
        threading.Timer(0.2, lambda: commands.enqueue(server.devices()["lodge"], "restart_app", {})).start()
        t = time.monotonic()
        got = json.loads(self.raw("GET", "/api/v1/commands?wait=1", dev="cucina", timeout=10)[2])
        self.assertEqual(got, {"commands": []})  # lodge's command is not cucina's
        self.assertGreaterEqual(time.monotonic() - t, 0.9)
        for q in ("wait=-1", "wait=", "wait=1.5", "wait=99999999999999999999", "wait=0x1", "wait=1&wait=x"):
            self.assertIn(self.raw("GET", "/api/v1/commands?" + q, dev="cucina")[0], (200, 400), q)
        self.assertEqual(self.raw("GET", "/api/v1/commands?wait=0", dev="cucina")[0], 200)

    def test_profile_gating(self):
        # lodge-demo has no ricette / spesa / meteo / scene: 404 on every module route, whatever the verb
        for method, p in (("GET", "/api/v1/recipes"), ("GET", "/api/v1/recipes/media/x.mp4"), ("POST", "/api/v1/recipes/import"),
                          ("GET", "/api/v1/shopping"), ("POST", "/api/v1/shopping/add"), ("GET", "/api/v1/weather"),
                          ("GET", "/api/v1/radar"), ("POST", "/api/v1/scenes/script.tutto_spento/run")):
            self.assertEqual(self.raw(method, p, {}, b'{"url":"https://example.com","name":"x"}' if method == "POST" else b"", dev="lodge")[0],
                             404, p)
        self.assertEqual(T.CALLS, [])


# ---------------------------------------------------------------- recipes

class RecipesQaTest(Base):
    def setUp(self):
        super().setUp()
        self.d = tempfile.TemporaryDirectory()
        self.keep = recipes.DIR
        recipes.DIR = Path(self.d.name)
        server.V1_MODULES = ["recipes"]

    def tearDown(self):
        recipes.DIR = self.keep
        self.d.cleanup()
        super().tearDown()

    def test_media_and_image_names_cannot_leave_the_directory(self):
        (recipes.DIR / "media").mkdir()
        (recipes.DIR / "media" / "ok.mp4").write_bytes(b"VIDEO")
        (recipes.DIR / "secret.json").write_text('{"id":"secret","title":"x","servings":1}')
        (recipes.DIR.parent / "outside.mp4").write_bytes(b"OUT")
        for name in ("..", "../outside.mp4", "..%2foutside.mp4", "%2e%2e/outside.mp4", "ok.mp4%00.png", "ok.mp4%0a", ".hidden", "a/b.mp4",
                     "..\\outside.mp4", "ok.mp4/", "%2fetc%2fpasswd", "ok.MP4"):
            code, _, body = self.raw("GET", "/api/v1/recipes/media/" + name, dev="cucina")
            self.assertEqual(code, 404, name)
        for rid in ("..", "../secret", "%2e%2e%2fsecret", "secret%00", "secret%0a", "SECRET", "secret/../secret"):
            for tail in ("", "/image"):
                self.assertEqual(self.raw("GET", "/api/v1/recipes/" + rid + tail, dev="cucina")[0], 404, (rid, tail))
            self.assertEqual(self.raw("POST", "/api/v1/recipes/" + rid + "/delete", {}, b"{}", dev="cucina")[0], 404, rid)
        self.assertTrue((recipes.DIR / "secret.json").exists())
        # a recipe whose stored "image" points elsewhere is not followed out of the directory
        (recipes.DIR / "evil.json").write_text(json.dumps({"id": "evil", "title": "e", "servings": 1, "image": "../outside.mp4"}))
        self.assertNotEqual(self.raw("GET", "/api/v1/recipes/evil/image", dev="cucina")[2], b"OUT")

    def test_range_edges(self):
        (recipes.DIR / "media").mkdir()
        data = bytes(range(200))
        (recipes.DIR / "media" / "a.mp4").write_bytes(data)
        (recipes.DIR / "media" / "empty.mp4").write_bytes(b"")
        get = lambda r, f="a.mp4": self.raw("GET", "/api/v1/recipes/media/" + f, {"Range": r}, dev="cucina")
        for r, want in (("bytes=0-0", data[:1]), ("bytes=199-199", data[199:]), ("bytes=199-", data[199:]), ("bytes=-1", data[-1:]),
                        ("bytes=-200", data), ("bytes=-9999", data), ("bytes=0-99999999999999999999999", data), ("bytes=10-5000", data[10:]),):
            code, resp, body = get(r)
            self.assertEqual((code, body), (206, want), r)
            self.assertEqual(resp.getheader("Content-Length"), str(len(want)), r)
        for r in ("bytes=200-", "bytes=500-600", "bytes=5-2", "bytes=-0", "bytes=-", "bytes=", "bytes=a-b", "items=0-1", "bytes=0-1,5-6", "0-1"):
            code, resp, body = get(r)
            self.assertIn(code, (200, 416), r)
            if code == 416:
                self.assertEqual(resp.getheader("Content-Range"), "bytes */200", r)
        code, resp, body = get("bytes=0-", "empty.mp4")
        self.assertEqual(code, 416)
        self.assertEqual(self.raw("GET", "/api/v1/recipes/media/empty.mp4", dev="cucina")[0:3:2], (200, b""))
        code, resp, body = self.raw("GET", "/api/v1/recipes/media/a.mp4", dev="cucina")
        self.assertEqual((code, resp.getheader("Accept-Ranges"), resp.getheader("Content-Type")), (200, "bytes", "video/mp4"))

    def test_hostile_numbers_do_not_crash_the_import(self):
        big = "9" * 400  # float() of it is inf: round()/int() raise OverflowError
        page = ('<script type="application/ld+json">' + json.dumps({
            "@type": "Recipe", "name": "Bomba", "recipeYield": big, "totalTime": f"P{big}D",
            "recipeIngredient": [f"{big} g farina", f"farina {big} g", f"1/{big} cipolla", f"{big}/1 uova", "2 limoni"],
            "recipeInstructions": [f"Cuocete {big} minuti", f"Riposo {big} ore", f"Attendete {big}.5 secondi"]}) + "</script>").encode()
        r = recipes.to_recipe(recipes.find_recipe(page.decode()), "https://example.com/x")
        self.assertEqual(r["servings"], 100)
        self.assertIsNone(r["total_min"])
        self.assertTrue(all(i["qty"] is None or math.isfinite(i["qty"]) for i in r["ingredients"]))
        self.assertEqual([s.get("timer_s") for s in r["steps"]], [None, None, None])
        self.assertEqual(r["ingredients"][-1]["qty"], 2)
        self.assertIsNone(recipes.step_timer("cuocete 1e999 min"))

    def test_hostile_text_is_bounded_in_time(self):
        t = time.monotonic()
        recipes.step_timer("1" * 200_000)
        recipes.ingredient("1 " * 50_000)
        recipes.ingredient("1" * 200_000 + " g")
        r = recipes.to_recipe({"name": "x", "recipeInstructions": ["1" * 200_000, "2 " * 100_000] * 3, "recipeIngredient": ["3" * 100_000] * 50},
                              "https://example.com")
        self.assertLess(time.monotonic() - t, 5)
        self.assertLessEqual(len(json.dumps(r)), 200_000)  # a 2 MB page does not become a 2 MB recipe

    def test_video_url_must_be_http(self):
        for u in ("javascript:alert(1)//x.mp4", "file:///data/data/x.mp4", "content://x/y.mp4", "ftp://10.0.0.1/a.mp4", "data:video/mp4;base64,AAAA"):
            r = recipes.to_recipe({"name": "x", "video": {"contentUrl": u}}, "https://example.com/p")
            self.assertIsNone(r["video"], u)
        r = recipes.to_recipe({"name": "x", "video": {"contentUrl": "/v/a.mp4"}}, "https://example.com/p")
        self.assertEqual(r["video"]["url"], "https://example.com/v/a.mp4")

    def test_address_filter(self):
        for ip in ("::1", "::ffff:127.0.0.1", "::ffff:192.168.1.70", "64:ff9b::c0a8:146", "64:ff9b::7f00:1", "fe80::1", "fc00::1", "fd12::1",
                   "2002:c0a8:146::1", "100.64.0.1", "100.100.100.100", "169.254.169.254", "0.0.0.0", "255.255.255.255", "224.0.0.1",
                   "10.0.0.1", "172.16.0.1", "192.168.0.1", "192.0.0.1", "198.18.0.1", "203.0.113.1", "240.0.0.1", "::", "2001:db8::1"):
            self.assertFalse(recipes._public(ip), ip)
        for ip in ("8.8.8.8", "93.184.216.34", "2606:4700:4700::1111", "64:ff9b::808:808"):
            self.assertTrue(recipes._public(ip), ip)
        for bad in ("http://2130706433/", "http://0x7f.0.0.1/", "http://127.1/", "http://localhost/",
                    "http://localhost./", "http://[::ffff:7f00:1]/", "http://0/", "http://user:pw@127.0.0.1/",
                    "http:///x", "http://", "ftp://8.8.8.8/", "gopher://8.8.8.8/", "file:///etc/passwd", "//8.8.8.8/", "8.8.8.8", "",
                    "http://℀.example/", "http://8.8.8.8:99999/", "http://[::1", "javascript:alert(1)"):
            with self.assertRaises(ValueError, msg=bad):
                recipes.check_url(bad)


class RedirectServer:
    """A public-looking HTTP server on loopback that answers every request with a redirect to `target`."""

    def __init__(self, target):
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.hits.append(self.path)
                self.send_response(302)
                self.send_header("Location", target if isinstance(target, str) else target())
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass
        self.hits = []
        self.srv = T.serve(H)
        self.port = self.srv.server_address[1]

    def close(self):
        self.srv.shutdown()


class SsrfTest(unittest.TestCase):
    """The real fetch(), with 127.0.0.1 standing in for "public" for the first hop only (check_url) and the guard left on."""

    def setUp(self):
        self.keep, self.allow = recipes.check_url, set()
        recipes.check_url = lambda url: None if url in self.allow else self.keep(url)  # only the first hop is let through

    def tearDown(self):
        recipes.check_url = self.keep

    def listener(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen(5)
        s.settimeout(1.5)
        self.addCleanup(s.close)
        conns = []

        def run():
            try:
                while True:
                    c, _ = s.accept()
                    conns.append(c.recv(100))
                    c.close()
            except OSError:
                pass
        threading.Thread(target=run, daemon=True).start()
        return s.getsockname()[1], conns

    def test_connection_guard_refuses_private_peer(self):
        r = RedirectServer("/x")
        self.addCleanup(r.close)
        self.allow.add(f"http://127.0.0.1:{r.port}/")
        with self.assertRaises(ValueError):
            recipes.fetch(f"http://127.0.0.1:{r.port}/", 1000)
        self.assertEqual(r.hits, [])  # closed before anything was sent

    def test_redirect_to_ftp_or_file_is_never_followed(self):
        port, conns = self.listener()
        for target in (f"ftp://127.0.0.1:{port}/x", f"ftp://user:pw@127.0.0.1:{port}/", "file:///etc/passwd", f"gopher://127.0.0.1:{port}/",
                       "data:text/html,hi", "javascript:alert(1)"):
            r = RedirectServer(target)
            self.addCleanup(r.close)
            keep = recipes._public
            recipes._public = lambda ip: True  # let the first hop connect; only the redirect target matters here
            self.allow.add(f"http://127.0.0.1:{r.port}/")
            try:
                with self.assertRaises((ValueError, OSError, urllib.error.URLError), msg=target):
                    recipes.fetch(f"http://127.0.0.1:{r.port}/", 1000)
            finally:
                recipes._public = keep
        time.sleep(0.2)
        self.assertEqual(conns, [], "a redirect made the server connect to %r" % conns)

    def test_no_non_http_handlers_in_the_opener(self):
        names = {type(h).__name__ for h in recipes._opener.handlers}
        self.assertFalse(names & {"FTPHandler", "FileHandler", "DataHandler"}, names)

    def test_redirect_to_private_http_is_refused_before_connecting(self):
        port, conns = self.listener()
        r = RedirectServer(f"http://127.0.0.1:{port}/internal")
        self.addCleanup(r.close)
        keep = recipes._public
        n = []
        recipes._public = lambda ip: n.append(ip) or len(n) == 1 or keep(ip)  # the first connection passes; the redirect target is judged for real
        self.allow.add(f"http://127.0.0.1:{r.port}/")
        try:
            with self.assertRaises(ValueError):
                recipes.fetch(f"http://127.0.0.1:{r.port}/", 1000)
        finally:
            recipes._public = keep
        time.sleep(0.2)
        self.assertEqual(conns, [])


# ---------------------------------------------------------------- shopping

class ShoppingQaTest(unittest.TestCase):
    def test_concurrent_replays_add_one_item(self):
        profile = {"id": "c", "screens": ["spesa"], "shopping": {"entity": "todo.shopping_list"}}
        items, lock = [], threading.Lock()

        def ha(domain, service, data, return_response=False):
            time.sleep(0.02)  # HA is not instant: the window between "have it?" and "add it"
            if service == "get_items":
                with lock:
                    return {"service_response": {"todo.shopping_list": {"items": [dict(i) for i in items]}}}
            if service == "add_item":
                with lock:
                    items.append({"uid": str(len(items)), "summary": data["item"], "status": "needs_action"})
            return []
        keep, server.ha_service = server.ha_service, ha

        class H:
            def send_json(self, obj, code=200):
                pass
            gate = server.Handler.gate
        try:
            ts = [threading.Thread(target=lambda: shopping.post(H(), "/api/v1/shopping/add", {"name": "Latte"}, profile, profile)) for _ in range(8)]
            [t.start() for t in ts]
            [t.join() for t in ts]
        finally:
            server.ha_service = keep
        self.assertEqual(len(items), 1, items)

    def test_name_edges(self):
        profile = {"id": "c", "screens": ["spesa"], "shopping": {"entity": "todo.shopping_list"}}
        sent = []

        class H:
            def send_json(self, obj, code=200):
                sent.append(code)
            gate = server.Handler.gate
        keep, server.ha_service = server.ha_service, lambda *a, **k: {"service_response": {"todo.shopping_list": {"items": []}}}
        try:
            for bad in ("", "   ", "x" * 61, None, 5, ["a"], {"a": 1}, "\n\t "):
                with self.assertRaises((ValueError, TypeError, KeyError), msg=repr(bad)):
                    shopping.post(H(), "/api/v1/shopping/add", {"name": bad}, profile, profile)
            shopping.post(H(), "/api/v1/shopping/add", {"name": "é" * 60}, profile, profile)
            shopping.post(H(), "/api/v1/shopping/add", {"name": " pane \n  integrale "}, profile, profile)
            with self.assertRaises(KeyError):
                shopping.post(H(), "/api/v1/shopping/add", {}, profile, profile)
        finally:
            server.ha_service = keep


# ---------------------------------------------------------------- modules

class ModulesTest(Base):
    def test_state_extras_failures_are_isolated(self):
        import types
        bad = types.ModuleType("bad_mod")
        bad.state_extras = lambda p: 1 / 0
        none = types.ModuleType("none_mod")
        none.state_extras = lambda p: None
        notdict = types.ModuleType("notdict_mod")
        notdict.state_extras = lambda p: [1, 2]
        good = types.ModuleType("good_mod")
        good.state_extras = lambda p: {"extra": 1, "now": "core wins"}
        good.heartbeat_extras = lambda p: {"ok": False, "hb": 1}
        server._MODS.update(bad_mod=bad, none_mod=none, notdict_mod=notdict, good_mod=good)
        server.V1_MODULES = ["bad_mod", "none_mod", "notdict_mod", "good_mod"]
        s = json.loads(self.raw("GET", "/api/v1/state", dev="cucina")[2])
        self.assertEqual(s["extra"], 1)
        self.assertNotEqual(s["now"], "core wins")  # core keys win
        hb = json.loads(self.raw("POST", "/api/v1/heartbeat", {}, b"{}", dev="cucina")[2])
        self.assertEqual(hb["hb"], 1)
        self.assertTrue(hb["ok"], "a module must not overwrite the heartbeat's own ok")

    def test_admin_sections_not_duplicated_by_concurrent_first_requests(self):
        server._MODS.clear()
        server.ADMIN_SECTIONS[:] = []
        server.V1_MODULES = ["commands"]
        ts = [threading.Thread(target=server.modules) for _ in range(10)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(server.ADMIN_SECTIONS), 1)

    def test_admin_page_escapes_everything(self):
        server.HEARTBEATS["cucina"] = {"at": time.time(), "app_version": "<script>alert(1)</script>", "foreground": "</td><b>x",
                                       "last_crash": "'\"><img src=x onerror=alert(1)>"}
        page = self.raw("GET", "/admin", self.basic())[2]
        self.assertNotIn(b"<script>alert(1)", page)
        self.assertNotIn(b"<img src=x", page)
        self.assertNotIn(b"</td><b>x", page)


# ---------------------------------------------------------------- publish_apk

class PublishQaTest(unittest.TestCase):
    def setUp(self):
        import os
        import stat
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.apps, self.apk = t / "apps", t / "x.apk"
        self.apps.mkdir()
        self.apk.write_bytes(b"APK")
        signer = t / "apksigner"
        signer.write_text('#!/bin/sh\nprintf "%s" "$FAKE_CERTS"\n')
        signer.chmod(signer.stat().st_mode | stat.S_IXUSR)
        self.hex = "ab" * 32
        os.environ.update(APKSIGNER=str(signer), FAKE_CERTS=f"Signer #1 certificate SHA-256 digest: {self.hex}\n")
        self.addCleanup(self.tmp.cleanup)

    def pub(self, **kw):
        kw.setdefault("cert", self.hex)
        return publish_apk.publish(self.apk, self.apps, code=kw.pop("code", 7), name=kw.pop("name", "1.2"), **kw)

    def test_version_code_must_be_positive_and_nothing_is_written_on_refusal(self):
        for code in (0, -5):
            with self.assertRaises(SystemExit):
                self.pub(code=code)
        self.assertEqual(list(self.apps.iterdir()), [])

    def test_certificate_forms(self):
        import os
        self.assertEqual(self.pub(cert=":".join(self.hex[i:i + 2] for i in range(0, 64, 2)).upper())["cert_sha256"], self.hex)  # colons, caps
        with self.assertRaises(SystemExit):
            self.pub(cert="ab" * 31)  # 31 bytes
        with self.assertRaises(SystemExit):
            self.pub(cert="cd" * 32, code=8)  # wrong signer
        os.environ["FAKE_CERTS"] = "Signer #1 certificate SHA-256 digest: " + self.hex + "\nSigner #2 certificate SHA-256 digest: " + "cd" * 32 + "\n"
        with self.assertRaises(SystemExit):
            self.pub(code=9)  # two signers
        os.environ["FAKE_CERTS"] = ""
        with self.assertRaises(SystemExit):
            self.pub(code=9)  # no signer printed
        self.assertEqual(json.loads((self.apps / "latest.json").read_text())["version_code"], 7)  # refusals left the release alone
        self.assertEqual(sorted(p.name for p in self.apps.iterdir()), ["cybertick-7.apk", "latest.json"])  # no .tmp left

    def test_pin_is_not_replaced_by_a_second_pin_cert(self):
        self.pub(cert=None, pin=True)
        pin = (self.apps / "release-cert.sha256").read_text()
        import os
        os.environ["FAKE_CERTS"] = "Signer #1 certificate SHA-256 digest: " + "cd" * 32 + "\n"
        with self.assertRaises(SystemExit):
            self.pub(cert=None, pin=True, code=8)  # --pin-cert must not re-pin over an existing, different pin
        self.assertEqual((self.apps / "release-cert.sha256").read_text(), pin)


if __name__ == "__main__":
    unittest.main()
