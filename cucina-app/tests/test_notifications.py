import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import notifications  # noqa: E402
import tests.test_server as T  # noqa: E402  (its V1Test fixture: "cucina" has the Notifiche screen, "lodge" has not)

NOW = 1_800_000_000


class LogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        notifications.FILE, notifications.clock = Path(self.tmp.name) / "notifications.json", time.time

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, id, ago_min=0, **kw):
        notifications.add(id, "appliance_done", "washer", kw.get("title", "Lavatrice finita"), kw.get("detail", "cotone 40°"), time.time() - ago_min * 60)

    def test_newest_first_with_unread_and_public_shape(self):
        self.add("a", 60)
        self.add("b", 5)
        out = notifications.listing()
        self.assertEqual([n["id"] for n in out["notifications"]], ["b", "a"])
        self.assertEqual(out["unread"], 2)
        n = out["notifications"][0]
        self.assertEqual(set(n), {"id", "type", "source", "title", "detail", "at", "read"})
        self.assertEqual((n["title"], n["detail"], n["read"], n["source"]), ("Lavatrice finita", "cotone 40°", False, "washer"))
        self.assertRegex(n["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")

    def test_same_id_is_recorded_once(self):
        self.add("a")
        self.add("a", title="again")
        self.assertEqual([n["title"] for n in notifications.listing()["notifications"]], ["Lavatrice finita"])

    def test_mark_read_by_ids_and_all(self):
        for i in "abc":
            self.add(i)
        self.assertEqual(notifications.mark_read(["a", "zzz"]), 2)  # an unknown id is ignored
        self.assertEqual(notifications.mark_read(all_=True), 0)
        self.assertTrue(all(n["read"] for n in notifications.listing()["notifications"]))

    def test_it_survives_a_restart_and_a_corrupt_file(self):
        self.add("a")
        notifications.mark_read(["a"])
        self.assertEqual(json.loads(notifications.FILE.read_text())[0]["read"], True)  # on disk, so a restart keeps it
        notifications.FILE.write_text("{not json")
        self.assertEqual(notifications.listing(), {"notifications": [], "unread": 0})
        self.add("b")  # and a new one starts a clean file
        self.assertEqual([n["id"] for n in notifications.listing()["notifications"]], ["b"])

    def test_at_most_100_and_14_days(self):
        for i in range(105):
            notifications.add(f"n{i}", "x", "y", "t", None, time.time() - i)  # n0 newest
        ids = [n["id"] for n in notifications.listing()["notifications"]]
        self.assertEqual((len(ids), ids[0], ids[-1]), (100, "n0", "n99"))
        notifications.FILE.unlink()
        notifications.add("old", "x", "y", "t", None, time.time() - 15 * 86400)  # too old: never kept
        notifications.add("edge", "x", "y", "t", None, time.time() - 13 * 86400)
        self.assertEqual([n["id"] for n in notifications.listing()["notifications"]], ["edge"])

    def test_an_unwritable_folder_never_raises(self):
        notifications.FILE = Path(self.tmp.name) / "missing" / "n.json"
        notifications.add("a", "x", "y", "t", None, time.time())  # logged, not raised: the alert itself already went out
        self.assertEqual(notifications.mark_read(all_=True), 0)
        self.assertEqual(notifications.listing()["notifications"], [])


class RouteTest(unittest.TestCase):
    setUpClass = classmethod(T.V1Test.setUpClass.__func__)
    tearDownClass = classmethod(T.V1Test.tearDownClass.__func__)
    req = T.V1Test.req

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        notifications.FILE, notifications.clock = Path(self.tmp.name) / "notifications.json", time.time
        for i, (id, ago) in enumerate((("w1", 30), ("d1", 10))):
            notifications.add(id, "appliance_done", ("washer", "dryer")[i], ("Lavatrice", "Asciugatrice")[i] + " finita", "cotone", time.time() - ago * 60)

    def tearDown(self):
        self.tmp.cleanup()

    def test_list_and_state_count(self):
        code, body = self.req("/api/v1/notifications", "cucina")
        self.assertEqual(code, 200)
        out = json.loads(body)
        self.assertEqual([n["id"] for n in out["notifications"]], ["d1", "w1"])
        self.assertEqual(out["unread"], 2)
        self.assertEqual(json.loads(self.req("/api/v1/state", "cucina")[1])["notifications_unread"], 2)

    def test_mark_read_over_http(self):
        code, body = self.req("/api/v1/notifications/read", "cucina", "POST", {"ids": ["d1"]})
        self.assertEqual((code, json.loads(body)), (200, {"ok": True, "unread": 1}))
        self.assertEqual(json.loads(self.req("/api/v1/state", "cucina")[1])["notifications_unread"], 1)
        code, body = self.req("/api/v1/notifications/read", "cucina", "POST", {"all": True})
        self.assertEqual(json.loads(body)["unread"], 0)
        self.assertEqual(json.loads(self.req("/api/v1/state", "cucina")[1])["notifications_unread"], 0)

    def test_bad_bodies_are_400(self):
        for b in ({}, {"ids": "a"}, {"ids": [1]}, {"all": "yes"}):
            self.assertEqual(self.req("/api/v1/notifications/read", "cucina", "POST", b)[0], 400, b)
        self.assertEqual(json.loads(self.req("/api/v1/notifications", "cucina")[1])["unread"], 2)  # nothing was marked

    def test_auth_and_profile_gating(self):
        self.assertEqual(self.req("/api/v1/notifications")[0], 401)
        self.assertEqual(self.req("/api/v1/notifications/read", method="POST")[0], 401)
        self.assertEqual(self.req("/api/v1/notifications", "lodge")[0], 404)  # lodge-demo has no Notifiche screen
        self.assertEqual(self.req("/api/v1/notifications/read", "lodge", "POST", {"all": True})[0], 404)
        self.assertNotIn("notifications_unread", json.loads(self.req("/api/v1/state", "lodge")[1]))
        self.assertEqual(self.req("/api/v1/notifications/other", "cucina")[0], 404)


if __name__ == "__main__":
    unittest.main()
