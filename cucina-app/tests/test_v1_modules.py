import base64
import json
import sys
import types
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402
import tests.test_server as T  # noqa: E402  (its V1Test fixture: two devices, fake HA, admin password "pw")

sample = types.ModuleType("sample_v1")


def get(h, path, dev, profile):
    if path == "/api/v1/sample/meteo":
        return h.gate(profile, "meteo") and h.send_json({"hi": dev["id"]}) or True  # gated: 404 already sent when False
    if path == "/api/v1/sample/down":
        raise urllib.error.URLError("ha off")
    if path == "/api/v1/sample/bad":
        raise KeyError("x")


def post(h, path, body, dev, profile):
    if path == "/api/v1/sample/echo":
        return h.send_json({"got": body})
    if path == "/api/v1/sample/form":
        raise urllib.error.URLError("ha off")


sample.get, sample.post = get, post
sample.state_extras = lambda p: {"sample": p["id"], "now": "must not override core"}
sample.admin_section = lambda: "<h2>SampleSection</h2>"
sample.admin_post = lambda h, path, form: h.send_json({"form": form}) if path == "/admin/sample" else None


class V1ModulesTest(unittest.TestCase):
    setUpClass = classmethod(T.V1Test.setUpClass.__func__)
    req = T.V1Test.req

    @classmethod
    def tearDownClass(cls):
        server.V1_MODULES, server.ADMIN_SECTIONS[:] = cls.mods, []
        server._MODS.clear()
        T.V1Test.tearDownClass.__func__(cls)

    def setUp(self):
        if not hasattr(self.__class__, "mods"):
            self.__class__.mods = server.V1_MODULES
        sys.modules["sample_v1"] = sample
        server._MODS.clear()
        server.ADMIN_SECTIONS[:] = []
        server.V1_MODULES = ["nonexistent_feature", "sample_v1"]  # a missing module is skipped

    def admin(self, path="/admin", method="GET", data=None):
        h = {"Authorization": "Basic " + base64.b64encode(b"u:pw").decode()}
        r = urllib.request.Request(self.base + path, method=method, headers=h, data=data)
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_routing_and_fall_through(self):
        self.assertEqual(self.req("/api/v1/sample/meteo", "cucina")[0], 200)
        self.assertEqual(json.loads(self.req("/api/v1/sample/echo", "cucina", "POST", {"a": 1})[1]), {"got": {"a": 1}})
        self.assertEqual(self.req("/api/v1/sample/other", "cucina")[0], 404)  # nobody claims it
        self.assertEqual(self.req("/api/v1/sample/other", "cucina", "POST")[0], 404)
        self.assertEqual(self.req("/api/v1/profile", "cucina")[0], 200)  # built-ins still win
        self.assertEqual(self.req("/api/v1/sample/meteo")[0], 401)  # auth first
        self.assertEqual(self.req("/api/v1/sample/echo", method="POST")[0], 401)

    def test_gating_404(self):
        self.assertEqual(self.req("/api/v1/sample/meteo", "lodge")[0], 404)  # lodge-demo has no "meteo" screen
        self.assertEqual(self.req("/api/v1/sample/meteo", "cucina")[0], 200)

    def test_errors(self):
        for verb, path, want in (("GET", "/api/v1/sample/down", 502), ("POST", "/api/v1/sample/form", 502),
                                 ("GET", "/api/v1/sample/bad", 400)):
            code, body = self.req(path, "cucina", verb)
            self.assertEqual(code, want, path)
        self.assertEqual(json.loads(body), {"error": "bad request"})
        self.assertEqual(json.loads(self.req("/api/v1/sample/down", "cucina")[1]), {"error": "home assistant unreachable"})
        self.assertEqual(self.req("/api/v1/sample/echo", "cucina", "POST", {"x": "y" * 5000})[0], 413)  # body limit kept

    def test_state_extras(self):
        st = json.loads(self.req("/api/v1/state", "cucina")[1])
        self.assertEqual(st["sample"], "cucina")
        self.assertIsInstance(st["now"], int)  # core keys win
        self.assertIn("weather", st)
        sample.state_extras, keep = lambda p: 1 / 0, sample.state_extras  # a broken module does not break the state
        try:
            self.assertEqual(self.req("/api/v1/state", "cucina")[0], 200)
        finally:
            sample.state_extras = keep

    def test_admin_section_and_post(self):
        self.assertEqual(self.req("/admin")[0], 401)
        code, page = self.admin()
        self.assertEqual(code, 200)
        self.assertIn(b"SampleSection", page)
        self.assertNotIn(b"SampleSection", self.req("/api/v1/profile", "cucina")[1])
        self.assertEqual(self.req("/admin/sample", method="POST")[0], 401)
        code, body = self.admin("/admin/sample", "POST", b"a=1&b=")
        self.assertEqual((code, json.loads(body)), (200, {"form": {"a": "1", "b": ""}}))
        self.assertEqual(self.admin("/admin/nothing", "POST", b"")[0], 404)
        r = urllib.request.Request(self.base + "/admin/sample", method="POST", data=b"a=1", headers={
            "Authorization": "Basic " + base64.b64encode(b"u:pw").decode(), "Origin": "http://evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(r)
        self.assertEqual(cm.exception.code, 403)

    def test_profile_screens(self):
        p = json.loads(self.req("/api/v1/profile", "cucina")[1])
        self.assertTrue({"timer", "meteo", "scene"} <= set(p["screens"]))


if __name__ == "__main__":
    unittest.main()
