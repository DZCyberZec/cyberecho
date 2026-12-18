import base64
import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import commands  # noqa: E402
import server  # noqa: E402
import tests.test_server as T  # noqa: E402  (V1Test fixture: devices cucina and lodge, fake HA whose token is T.TOKEN, admin password "pw")


class CommandsTest(unittest.TestCase):
    setUpClass = classmethod(T.V1Test.setUpClass.__func__)
    tearDownClass = classmethod(T.V1Test.tearDownClass.__func__)
    req = T.V1Test.req

    def setUp(self):
        server._MODS.clear()
        server.ADMIN_SECTIONS[:] = []
        commands.QUEUE.clear()
        server.HEARTBEATS.clear()

    def enqueue(self, name="screen", args=None, device="cucina", **kw):
        code, raw = self.req("/api/commands", T.TOKEN, "POST", {"device": device, "name": name, "args": {"on": False} if args is None else args, **kw})
        return code, json.loads(raw)

    def test_operator_auth_and_validation(self):
        self.assertEqual(self.req("/api/commands", None, "POST", {})[0], 401)
        self.assertEqual(self.req("/api/commands", "wrong", "POST", {})[0], 401)
        self.assertEqual(self.req("/api/commands", self.tok["cucina"], "POST", {"device": "cucina", "name": "reboot", "args": {}})[0], 401)  # a device token is not enough
        self.assertEqual(self.req("/api/commands", T.TOKEN, "POST", {"device": "cucina", "name": "reboot", "args": {}},
                                  headers={"X-Forwarded-For": "8.8.8.8"})[0], 403)
        self.assertEqual(self.enqueue(device="nope")[0], 404)
        for name, args in (("shell", {}), ("screen", {"on": "yes"}), ("screen", {}), ("screen", {"on": True, "x": 1}), ("reboot", {"now": 1}),
                           ("brightness", {"pct": 0}), ("brightness", {"pct": 101}), ("brightness", {"pct": True}), ("brightness", {"pct": "dark"}),
                           ("open", {"page": "../etc"}), ("open", {"page": "ricette"}), ("screen", [])):
            code = self.enqueue(name, args)[0]
            self.assertEqual(code, 200 if (name, str(args)) == ("open", "{'page': 'ricette'}") else 400, (name, args))
        self.assertEqual(self.enqueue("open", {"page": "ricette"}, device="lodge")[0], 400)  # not in lodge's screens
        self.assertEqual(self.enqueue(ttl=5)[0], 400)
        self.assertEqual(self.enqueue(ttl=99999)[0], 400)

    def test_device_flow(self):
        self.assertEqual(self.req("/api/v1/commands")[0], 401)
        code, c = self.enqueue("brightness", {"pct": 40})
        self.assertEqual((code, c["ok"], c["expires_in"] > 290), (200, True, True))
        # the heartbeat reply and GET carry it; another device sees nothing
        hb = json.loads(self.req("/api/v1/heartbeat", "cucina", "POST", {"screen_on": True})[1])
        self.assertEqual(hb["commands"], [{"id": c["id"], "name": "brightness", "args": {"pct": 40}, "expires_in": hb["commands"][0]["expires_in"]}])
        self.assertEqual(json.loads(self.req("/api/v1/commands", "cucina")[1])["commands"][0]["id"], c["id"])
        self.assertEqual(json.loads(self.req("/api/v1/commands", "lodge")[1]), {"commands": []})
        self.assertEqual(self.req(f"/api/v1/commands/{c['id']}/ack", "lodge", "POST", {"status": "done"})[0], 404)  # not its command
        self.assertEqual(self.req(f"/api/v1/commands/{c['id']}/ack", "cucina", "POST", {"status": "maybe"})[0], 400)
        self.assertEqual(self.req(f"/api/v1/commands/{c['id']}/ack", "cucina", "POST", [1])[0], 400)
        ok = lambda st: json.loads(self.req(f"/api/v1/commands/{c['id']}/ack", "cucina", "POST", {"status": st, "detail": "x" * 500})[1])
        self.assertEqual(ok("done"), {"ok": True, "status": "done"})
        self.assertEqual(ok("done"), {"ok": True, "status": "done"})  # idempotent
        self.assertEqual(ok("failed"), {"ok": True, "status": "done"})  # the first answer wins
        self.assertEqual(len(commands.QUEUE["cucina"][0]["detail"]), 200)
        self.assertEqual(json.loads(self.req("/api/v1/commands", "cucina")[1]), {"commands": []})  # confirmed: gone
        self.assertEqual(self.req("/api/v1/commands/ffffffffffff/ack", "cucina", "POST", {"status": "done"})[0], 404)

    def test_idempotent_supersede_expiry_tries(self):
        a, b = self.enqueue("screen", {"on": False})[1], self.enqueue("screen", {"on": False})[1]
        self.assertEqual(a["id"], b["id"])  # the same request twice is one command
        c = self.enqueue("screen", {"on": True})[1]  # a different screen command replaces the pending one
        self.assertNotEqual(a["id"], c["id"])
        self.assertEqual([x["id"] for x in json.loads(self.req("/api/v1/commands", "cucina")[1])["commands"]], [c["id"]])
        self.assertEqual(self.req(f"/api/v1/commands/{a['id']}/ack", "cucina", "POST", {"status": "done"})[1], b'{"ok": true, "status": "superseded"}')
        commands.QUEUE["cucina"][-1]["expires"] = time.time() - 1  # expired: never delivered, a late ack changes nothing
        self.assertEqual(json.loads(self.req("/api/v1/commands", "cucina")[1]), {"commands": []})
        self.assertEqual(self.req(f"/api/v1/commands/{c['id']}/ack", "cucina", "POST", {"status": "done"})[1], b'{"ok": true, "status": "expired"}')
        d = self.enqueue("reboot", {})[1]  # never confirmed: 5 deliveries, then it is dropped (no reboot loop)
        got = [len(json.loads(self.req("/api/v1/commands", "cucina")[1])["commands"]) for _ in range(7)]
        self.assertEqual(got, [1] * commands.MAX_TRIES + [0, 0])
        self.assertEqual(commands.QUEUE["cucina"][-1]["status"], "failed")
        for i in range(commands.KEEP + 5):  # history is bounded
            self.enqueue("brightness", {"pct": 1 + i % 99})
        self.assertLessEqual(len(commands.QUEUE["cucina"]), commands.KEEP)

    def test_long_poll(self):
        self.assertEqual(self.req("/api/v1/commands?wait=26", "cucina")[0], 400)
        self.assertEqual(self.req("/api/v1/commands?wait=x", "cucina")[0], 400)
        t = time.monotonic()
        self.assertEqual(json.loads(self.req("/api/v1/commands?wait=1", "cucina")[1]), {"commands": []})
        self.assertGreaterEqual(time.monotonic() - t, 0.9)
        threading.Timer(0.3, lambda: commands.enqueue(server.devices()["cucina"], "restart_app", {})).start()
        t = time.monotonic()
        got = json.loads(self.req("/api/v1/commands?wait=10", "cucina")[1])["commands"]
        self.assertEqual([x["name"] for x in got], ["restart_app"])
        self.assertLess(time.monotonic() - t, 3)

    def test_heartbeat_fields_and_status(self):
        hb = {"app_version": "1.0", "version_code": 9, "uptime": 5.5, "screen_on": True, "brightness": 40, "foreground": "x" * 500,
              "ip": "192.168.1.16", "wifi_rssi": -52, "free_mem_mb": 410, "tailscale_ip": "100.1.2.3", "last_crash": "E at A.kt:1",
              "ota": "ok 9", "screen_on_typo": 1}
        self.assertEqual(self.req("/api/v1/heartbeat", "cucina", "POST", {**hb, "wifi_rssi": "strong", "charging": "no"})[0], 200)
        got = server.HEARTBEATS["cucina"]
        self.assertEqual((got["ip"], got["brightness"], len(got["foreground"])), ("192.168.1.16", 40, 200))
        self.assertTrue(all(k not in got for k in ("wifi_rssi", "charging", "screen_on_typo")))  # wrong type or unknown: dropped
        st = json.loads(urllib.request.urlopen(self.base + "/api/devices").read())
        c = st["devices"]["cucina"]
        self.assertEqual((c["online"], c["screen_on"], c["version_code"], c["last_seen"][-1], "ip" in c, "tailscale_ip" in c),
                         (True, True, 9, "Z", False, False))
        self.assertEqual((st["devices"]["lodge"]["online"], st["devices"]["lodge"]["age"], st["devices"]["lodge"]["last_seen"]), (False, None, None))
        server.HEARTBEATS["cucina"]["at"] -= server.ONLINE_S + 1
        self.assertFalse(json.loads(urllib.request.urlopen(self.base + "/api/devices").read())["devices"]["cucina"]["online"])
        basic = {"Authorization": "Basic " + base64.b64encode(b"u:pw").decode()}
        page = urllib.request.urlopen(urllib.request.Request(self.base + "/admin", headers=basic)).read()
        self.assertIn(b"non risponde", page)
        self.assertEqual(self.req("/api/devices", headers={"X-Forwarded-For": "8.8.8.8"})[0], 403)

    def test_admin_form_and_cli(self):
        basic = {"Authorization": "Basic " + base64.b64encode(b"u:pw").decode()}

        def form(data, **h):
            r = urllib.request.Request(self.base + "/admin/command", data=data, headers={**basic, **h})
            try:
                return urllib.request.build_opener(NoRedirect).open(r).status
            except urllib.error.HTTPError as e:
                return e.code
        self.assertEqual(form(b"device=cucina&name=screen&value=off"), 303)
        self.assertEqual(commands.QUEUE["cucina"][-1]["args"], {"on": False})
        self.assertEqual(form(b"device=cucina&name=brightness&value=abc"), 400)
        self.assertEqual(form(b"device=cucina&name=rm&value="), 400)
        self.assertEqual(form(b"device=nope&name=screen&value=on"), 404)
        self.assertEqual(form(b"device=cucina&name=reboot&value=", Origin="http://evil.example"), 403)
        self.assertEqual(len(commands.QUEUE["cucina"]), 1)
        page = urllib.request.urlopen(urllib.request.Request(self.base + "/admin", headers=basic)).read()
        self.assertIn(b"Comandi", page)
        self.assertIn(b"pending", page)
        tok = Path(self.tmp.name) / "ha"
        args = type("A", (), dict(device="lodge", name="open", value="luci", ttl=60, url=self.base, token_file=str(tok)))
        commands.cli(args)
        self.assertEqual(commands.QUEUE["lodge"][-1]["args"], {"page": "luci"})
        self.assertEqual(commands.args_from_text("brightness", "auto"), {"pct": "auto"})
        self.assertRaises(ValueError, commands.args_from_text, "screen", "maybe")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **kw):
        return None


if __name__ == "__main__":
    unittest.main()
