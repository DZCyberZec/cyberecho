import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402
import scenes  # noqa: E402
from tests.test_shopping import FakeHandler  # noqa: E402

PROFILE = {"id": "cucina", "screens": ["home", "scene"],
           "scenes": [{"id": "script.tutto_spento", "name": "Tutto spento", "icon": "power", "confirm": True},
                      {"id": "scene.cena", "name": "Cena", "icon": "dinner"},
                      {"id": "light.cucina", "name": "not a scene"}],
           "alerts": [{"id": "binary_sensor.porta_ingresso", "when": "on", "text": "Porta d'ingresso aperta", "after_s": 120, "level": "warn"},
                      {"id": "input_boolean.lavatrice_finita", "when": "on", "text": "Lavatrice finita", "level": "info"},
                      {"id": "binary_sensor.finestra", "when": "on", "text": "Finestra", "level": "warn"}]}


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


class ScenesTest(unittest.TestCase):
    def setUp(self):
        now = time.time()
        self.states = [
            {"entity_id": "script.tutto_spento", "state": "off", "last_changed": iso(now - 9999)},
            {"entity_id": "binary_sensor.porta_ingresso", "state": "on", "last_changed": iso(now - 60)},
            {"entity_id": "input_boolean.lavatrice_finita", "state": "on", "last_changed": iso(now - 5)},
            {"entity_id": "binary_sensor.finestra", "state": "off", "last_changed": iso(now - 999)},
        ]
        self.calls = []
        self.keep = server.ha, server.ha_service
        server.ha = lambda m, p, b=None, timeout=5: self.states if p == "/api/states" else {}
        server.ha_service = lambda d, s, data, rr=False: self.calls.append((d, s, data))
        server._ha_cache["at"] = 0

    def tearDown(self):
        server.ha, server.ha_service = self.keep
        server._ha_cache["at"] = 0

    def run_(self, eid, profile=PROFILE, path=None):
        h = FakeHandler()
        self.assertTrue(scenes.post(h, path or f"/api/v1/scenes/{eid}/run", {}, profile, profile))
        return h.sent[-1][0]

    def test_run_only_listed(self):
        self.assertEqual(self.run_("script.tutto_spento"), 200)
        self.assertEqual(self.run_("scene.cena"), 200)
        self.assertEqual(self.calls, [("script", "turn_on", {"entity_id": "script.tutto_spento"}),
                                      ("scene", "turn_on", {"entity_id": "scene.cena"})])
        for eid in ("scene.altro", "light.cucina", "switch.frigo"):
            self.assertEqual(self.run_(eid), 404, eid)
        self.assertEqual(self.run_("", path="/api/v1/scenes/scene.cena/stop"), 404)
        self.assertEqual(self.run_("scene.cena", {"screens": ["home"], "scenes": PROFILE["scenes"]}), 404)  # gated
        self.assertEqual(len(self.calls), 2)
        self.assertIsNone(scenes.post(FakeHandler(), "/api/v1/shopping/add", {}, PROFILE, PROFILE))

    def test_state_scenes_and_alerts(self):
        x = scenes.state_extras(PROFILE)
        self.assertEqual(x["scenes"], [{"id": "script.tutto_spento", "name": "Tutto spento", "icon": "power", "available": True},
                                       {"id": "scene.cena", "name": "Cena", "icon": "dinner", "available": False}])
        self.assertEqual([a["id"] for a in x["alerts"]], ["input_boolean.lavatrice_finita"])  # door open only 60 s of 120
        self.states[1]["last_changed"] = iso(time.time() - 121)
        server._ha_cache["at"] = 0
        a = scenes.state_extras(PROFILE)["alerts"]
        self.assertEqual([(x["id"], x["level"]) for x in a], [("binary_sensor.porta_ingresso", "warn"), ("input_boolean.lavatrice_finita", "info")])
        self.assertEqual(set(a[0]), {"id", "text", "level", "since"})
        self.assertEqual(a[0]["text"], "Porta d'ingresso aperta")
        self.states[1].update(state="off", last_changed=iso(time.time()))  # door closed: alert gone
        server._ha_cache["at"] = 0
        self.assertEqual([x["id"] for x in scenes.state_extras(PROFILE)["alerts"]], ["input_boolean.lavatrice_finita"])

    def test_off_profile_and_ha_down(self):
        self.assertEqual(scenes.state_extras({"screens": ["home"], "scenes": PROFILE["scenes"]}), {})
        self.assertEqual(scenes.state_extras({"screens": ["scene"]}), {})

        def down(*a, **k):
            raise OSError("off")
        server.ha = down
        self.assertRaises(OSError, scenes.state_extras, PROFILE)  # server.state_extras then skips the module


if __name__ == "__main__":
    unittest.main()
