"""Svuota lista e storico (HANDOFF §12v): HA and Telegram both mocked; no real list is touched."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # `from test_shopping import`: works with `python3 -m unittest` from the app folder
import server  # noqa: E402
import shopping  # noqa: E402
import telegram  # noqa: E402
from test_shopping import PROFILE, FakeHandler, FakeList  # noqa: E402
from test_telegram import FakeTelegram  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.ha = FakeList(("latte", "needs_action"), ("uova", "completed"), ("2 kg patate", "needs_action"))
        self.keep_ha, server.ha_service = server.ha_service, self.ha
        self.tg, self.keep_api = FakeTelegram(), telegram.api
        telegram.api = self.tg
        d = Path(tempfile.mkdtemp())
        (d / "chat").write_text("-500\n")
        self.keep_chat, telegram.CHAT_FILE = telegram.CHAT_FILE, str(d / "chat")
        self.keep_hist, shopping.HISTORY_FILE = shopping.HISTORY_FILE, d / "shopping.json"
        telegram._sent.clear()

    def tearDown(self):
        server.ha_service, telegram.api, telegram.CHAT_FILE, shopping.HISTORY_FILE = (
            self.keep_ha, self.keep_api, self.keep_chat, self.keep_hist)

    def post(self, path, body=None, profile=PROFILE):
        h = FakeHandler()
        self.assertTrue(shopping.post(h, "/api/v1/shopping" + path, {} if body is None else body, profile, profile))
        return h.sent[-1]

    def get(self, path):
        h = FakeHandler()
        self.assertTrue(shopping.get(h, "/api/v1/shopping" + path, PROFILE, PROFILE))
        return h.sent[-1]

    def rows(self):
        return [(i["summary"], i["status"] == "completed") for i in self.ha.items]


class ClearAllTest(Base):
    def test_clear_all_removes_everything_in_one_call_and_restore_puts_it_back(self):
        before = self.rows()
        code, obj = self.post("/clear_all")
        self.assertEqual((code, obj["items"]), (200, []))
        self.assertEqual(obj["removed"], [{"name": "latte", "done": False}, {"name": "uova", "done": True},
                                          {"name": "2 kg patate", "done": False}])
        self.assertEqual(self.ha.calls.count("remove_item"), 1)
        self.assertEqual(self.post("/restore", {"items": obj["removed"]})[0], 200)
        self.assertEqual(sorted(self.rows()), sorted(before))  # done stays done

    def test_an_empty_list_writes_nothing(self):
        self.ha.items = []
        self.assertEqual(self.post("/clear_all"), (200, {"items": [], "removed": []}))
        self.assertNotIn("remove_item", self.ha.calls)

    def test_restore_skips_open_names_and_validates(self):
        self.post("/restore", {"items": [{"name": "Latte", "done": False}, {"name": "pane"}]})
        self.assertEqual([n for n, _ in self.rows()], ["latte", "uova", "2 kg patate", "pane"])
        for bad in ({"items": "x"}, {"items": [{"name": ""}]}, {"items": [{"name": "a", "done": "no"}]}, {"items": [{}]}):
            with self.assertRaises((ValueError, TypeError, KeyError)):
                self.post("/restore", bad)

    def test_gated_by_spesa(self):
        self.assertEqual(self.post("/clear_all", profile={**PROFILE, "screens": ["home"]})[0], 404)
        self.assertNotIn("remove_item", self.ha.calls)


class HistoryTest(Base):
    def test_every_send_is_saved_newest_first_and_capped(self):
        self.assertEqual(self.get("/history"), (200, {"history": []}))  # no file yet
        self.assertEqual(self.post("/send_telegram")[0], 200)
        (e,) = self.get("/history")[1]["history"]
        self.assertEqual(e["message_id"], 7)
        self.assertEqual(e["items"], [{"name": "latte", "section": "Latticini e uova"},
                                      {"name": "2 kg patate", "section": "Frutta e verdura"}])
        for n in range(40):
            shopping.record([f"x{n}"], {"message_id": n}, now=lambda n=n: 2e9 + n)
        h = json.loads(shopping.HISTORY_FILE.read_text())
        self.assertEqual(len(h), shopping.HISTORY_MAX)
        self.assertEqual(h[0]["items"][0]["name"], "x39")
        self.assertFalse(list(shopping.HISTORY_FILE.parent.glob(".*.tmp")))  # written by rename

    def test_empty_or_failed_sends_are_not_saved_and_an_unwritable_file_does_not_fail_the_send(self):
        self.tg.fail = "Bad Request"
        self.assertEqual(self.post("/send_telegram")[0], 502)
        self.tg.fail = None
        self.ha.items = []
        self.assertEqual(self.post("/send_telegram")[1]["count"], 0)
        self.assertEqual(shopping.history(), [])
        shopping.HISTORY_FILE = Path("/nonexistent/dir/shopping.json")
        self.ha.items = [{"uid": "z", "summary": "pane", "status": "needs_action"}]
        self.assertEqual(self.post("/send_telegram"), (200, {"ok": True, "count": 1}))

    def test_readd_skips_what_is_already_open(self):
        self.post("/send_telegram")
        hid = shopping.history()[0]["id"]
        self.post("/clear_all")
        self.ha.items = [{"uid": "z", "summary": "Latte", "status": "needs_action"}]
        code, obj = self.post(f"/history/{hid}/readd")
        self.assertEqual((code, obj["added"], obj["count"]), (200, 1, 2))
        self.assertEqual([n for n, _ in self.rows()], ["Latte", "2 kg patate"])
        self.assertEqual(self.post("/history/nope/readd")[0], 404)

    def test_resend_respects_the_30_s_gap_and_is_saved_again(self):
        self.post("/send_telegram")
        hid = shopping.history()[0]["id"]
        self.assertEqual(self.post(f"/history/{hid}/resend")[0], 429)
        telegram._sent["cucina"] -= 31
        self.ha.items = []  # resend sends the saved items, not the current list
        self.assertEqual(self.post(f"/history/{hid}/resend"), (200, {"ok": True, "count": 2}))
        self.assertIn("▫️ 2 kg patate", self.tg.calls[-1][1]["text"])
        self.assertEqual(len(shopping.history()), 2)
        self.assertEqual(self.post("/history/nope/resend")[0], 404)
        self.assertEqual(set(self.ha.calls) - {"get_items", "remove_item"}, set())


if __name__ == "__main__":
    unittest.main()
