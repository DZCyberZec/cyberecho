import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402
import shopping  # noqa: E402

shopping.HISTORY_FILE = Path(tempfile.mkdtemp(), "shopping.json")  # a test send must never land in the real history

PROFILE = {"id": "cucina", "screens": ["home", "spesa"], "shopping": {"entity": "todo.shopping_list"}}


class FakeHandler:
    def __init__(self):
        self.sent = []

    def send_json(self, obj, code=200):
        self.sent.append((code, obj))

    gate = server.Handler.gate


class FakeList:
    """HA's todo services on one in-memory list."""

    def __init__(self, *items):
        self.items = [{"uid": str(n), "summary": s, "status": st} for n, (s, st) in enumerate(items)]
        self.calls = []

    def __call__(self, domain, service, data, return_response=False):
        self.calls.append(service)
        assert domain == "todo" and data["entity_id"] == "todo.shopping_list"
        if service == "get_items":
            assert return_response and data["status"] == ["needs_action", "completed"]
            return {"changed_states": [], "service_response": {"todo.shopping_list": {"items": [dict(i) for i in self.items]}}}
        if service == "add_item":
            self.items.append({"uid": "n%d" % len(self.items), "summary": data["item"], "status": "needs_action"})
        elif service == "update_item":
            next(i for i in self.items if i["uid"] == data["item"])["status"] = data["status"]
        elif service == "remove_item":
            self.items = [i for i in self.items if i["uid"] not in data["item"]]
        elif service == "remove_completed_items":
            self.items = [i for i in self.items if i["status"] != "completed"]
        return []


class ShoppingTest(unittest.TestCase):
    def setUp(self):
        self.ha = FakeList(("latte", "needs_action"), ("uova", "completed"), ("pane", "needs_action"))
        self.keep, server.ha_service = server.ha_service, self.ha

    def tearDown(self):
        server.ha_service = self.keep

    def post(self, path, body=None, profile=PROFILE):
        h = FakeHandler()
        self.assertTrue(shopping.post(h, "/api/v1/shopping" + path, {} if body is None else body, profile, profile))
        return h.sent[-1]

    def names(self, reply):
        return [(i["name"], i["done"]) for i in reply[1]["items"]]

    def test_get_and_state(self):
        h = FakeHandler()
        self.assertTrue(shopping.get(h, "/api/v1/shopping", PROFILE, PROFILE))
        self.assertEqual(h.sent, [(200, {"items": [{"uid": "0", "name": "latte", "done": False},
                                                   {"uid": "1", "name": "uova", "done": True},
                                                   {"uid": "2", "name": "pane", "done": False}]})])
        self.assertEqual(shopping.state_extras(PROFILE), {"shopping": {"open": 2}})
        self.assertIsNone(shopping.get(h, "/api/v1/recipes", PROFILE, PROFILE))  # not ours
        self.assertIsNone(shopping.post(h, "/api/v1/shoppingx", {}, PROFILE, PROFILE))

    def test_gating(self):
        for p in ({"screens": ["home"], "shopping": PROFILE["shopping"]}, {"screens": ["spesa"]}):
            h = FakeHandler()
            self.assertTrue(shopping.get(h, "/api/v1/shopping", p, p))
            self.assertEqual(h.sent[0][0], 404)
            self.assertEqual(shopping.state_extras(p), {})
        self.assertEqual(self.post("/add", {"name": "x"}, {"screens": ["home"]})[0], 404)
        self.assertNotIn("add_item", self.ha.calls)

    def test_add_trims_validates_and_dedupes(self):
        self.assertEqual(self.names(self.post("/add", {"name": "  burro \n di  arachidi "}))[-1], ("burro di arachidi", False))
        n = len(self.ha.items)
        self.post("/add", {"name": "LATTE"})  # already open: a replayed add lands once
        self.assertEqual(len(self.ha.items), n)
        self.post("/add", {"name": "uova"})  # only done: add it again
        self.assertEqual(len(self.ha.items), n + 1)
        for bad in ({"name": "   "}, {"name": "x" * 61}):
            self.assertRaises(ValueError, self.post, "/add", bad)
        self.assertRaises(KeyError, self.post, "/add", {})
        self.assertRaises(TypeError, self.post, "/add", {"name": 3})
        self.assertRaises(TypeError, self.post, "/add", ["latte"])

    def test_done_remove_clear(self):
        self.assertIn(("latte", True), self.names(self.post("/0/done", {"done": True})))
        self.assertIn(("latte", False), self.names(self.post("/0/done", {"done": False})))
        self.assertRaises(TypeError, self.post, "/0/done", {"done": "yes"})
        self.assertEqual(self.post("/zzz/done", {"done": True})[0], 404)
        self.assertEqual(self.post("/zzz/remove")[0], 404)
        self.assertNotIn(("pane", False), self.names(self.post("/2/remove")))
        self.assertEqual(self.names(self.post("/clear_done")), [("latte", False)])  # only completed ones go
        calls = len(self.ha.calls)
        self.post("/clear_done")  # nothing done: no HA call that would error
        self.assertNotIn("remove_completed_items", self.ha.calls[calls:])
        self.assertEqual(self.post("/0/nope")[0], 404)

    def test_ha_down_raises_for_502(self):
        def down(*a, **k):
            raise urllib.error.URLError("off")
        server.ha_service = down
        self.assertRaises(urllib.error.URLError, self.post, "/add", {"name": "x"})
        self.assertRaises(urllib.error.URLError, shopping.state_extras, PROFILE)


if __name__ == "__main__":
    unittest.main()
