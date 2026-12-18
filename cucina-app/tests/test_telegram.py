"""Spesa su Telegram (HANDOFF §12u): Telegram and Home Assistant both mocked; the list is only read."""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # `from test_shopping import`: works with `python3 -m unittest` from the app folder
import server  # noqa: E402
import recipes  # noqa: E402
import shopping  # noqa: E402
import telegram  # noqa: E402
from test_shopping import PROFILE, FakeHandler, FakeList  # noqa: E402

TS = time.mktime((2026, 11, 12, 9, 0, 0, 0, 0, -1))  # a Thursday


class FakeTelegram:
    def __init__(self):
        self.calls, self.fail = [], None

    def __call__(self, method, params, timeout=10):
        self.calls.append((method, params))
        if self.fail:
            raise telegram.TelegramError(self.fail)
        return {"message_id": 7} if method == "sendMessage" else True


class SectionTest(unittest.TestCase):
    def test_items_land_in_their_supermarket_section(self):
        cases = {"mele": "Frutta e verdura", "2 kg patate": "Frutta e verdura", "insalata": "Frutta e verdura",
                 "pane": "Pane e forno", "grissini": "Pane e forno", "petto di pollo": "Carne e pesce",
                 "salmone": "Carne e pesce", "prosciutto cotto": "Carne e pesce", "latte": "Latticini e uova",
                 "6 uova": "Latticini e uova", "parmigiano": "Latticini e uova", "spaghetti": "Dispensa",
                 "sale": "Dispensa", "tonno": "Dispensa", "passata di pomodoro": "Dispensa", "olio": "Dispensa",
                 "piselli surgelati": "Surgelati", "gelato": "Surgelati", "carta igienica": "Casa e igiene",
                 "detersivo piatti": "Casa e igiene", "acqua frizzante": "Bevande", "succo di frutta": "Bevande",
                 "vino rosso": "Bevande", "regalo per Marco": "Altro", "pile": "Casa e igiene", "lattuga": "Frutta e verdura"}
        for item, want in cases.items():
            self.assertEqual(telegram.section(item), want, item)

    def test_short_keywords_are_whole_words(self):
        self.assertEqual(telegram.section("salame"), "Carne e pesce")  # not "sale"
        self.assertEqual(telegram.section("pancetta"), "Carne e pesce")  # not "pane"
        self.assertEqual(telegram.section("pesce"), "Carne e pesce")  # not "pesca"


class RenderTest(unittest.TestCase):
    def test_a_vertical_checklist_by_section_in_walking_order(self):
        text, kb = telegram.render([("latte", False), ("mele", False), ("<b>pane</b> & co", False), ("vino", False)], TS)
        self.assertEqual(text, "🛒 <b>Spesa — gio 12 nov · 4 cose</b>\n\n"
                               "🥦 <b>Frutta e verdura</b>\n▫️ mele\n\n"
                               "🥖 <b>Pane e forno</b>\n▫️ &lt;b&gt;pane&lt;/b&gt; &amp; co\n\n"
                               "🧀 <b>Latticini e uova</b>\n▫️ latte\n\n"
                               "🍷 <b>Bevande</b>\n▫️ vino\n\n"
                               "<i>Inviata da Boxy · CyberTick</i>")
        self.assertEqual([[b["text"] for b in row] for row in kb["inline_keyboard"]],
                         [["▫️ mele", "▫️ <b>pane</b> & co"], ["▫️ latte", "▫️ vino"]])
        self.assertEqual([b["callback_data"] for row in kb["inline_keyboard"] for b in row], ["t:0", "t:1", "t:2", "t:3"])

    def test_ticked_lines_and_one_item(self):
        text, _ = telegram.render([("latte", True)], TS)
        self.assertTrue(text.startswith("🛒 <b>Spesa — gio 12 nov · 1 cosa</b> · ✅ 1/1"))
        self.assertIn("✅ <s>latte</s>", text)


class SendTest(unittest.TestCase):
    def setUp(self):
        self.tg, self.keep_api = FakeTelegram(), telegram.api
        telegram.api = self.tg
        self.ha = FakeList(("latte", "needs_action"), ("uova", "completed"), ("pane", "needs_action"))
        self.keep_ha, server.ha_service = server.ha_service, self.ha
        d = tempfile.mkdtemp()
        Path(d, "chat").write_text("-500\n")
        self.keep_chat, telegram.CHAT_FILE = telegram.CHAT_FILE, os.path.join(d, "chat")
        telegram._sent.clear()

    def tearDown(self):
        telegram.api, server.ha_service, telegram.CHAT_FILE = self.keep_api, self.keep_ha, self.keep_chat

    def post(self, profile=PROFILE):
        h = FakeHandler()
        self.assertTrue(shopping.post(h, "/api/v1/shopping/send_telegram", {}, profile, profile))
        return h.sent[-1]

    def test_sends_the_open_items_and_only_reads_the_list(self):
        self.assertEqual(self.post(), (200, {"ok": True, "count": 2}))
        (method, p), = self.tg.calls
        self.assertEqual((method, p["chat_id"], p["parse_mode"]), ("sendMessage", "-500", "HTML"))
        self.assertIn("▫️ latte", p["text"])
        self.assertNotIn("▫️ uova", p["text"])  # completed
        self.assertEqual(set(self.ha.calls), {"get_items"})  # no write to Home Assistant

    def test_one_send_per_30_s_per_device(self):
        self.post()
        code, obj = self.post()
        self.assertEqual(code, 429)
        self.assertLessEqual(obj["retry_after"], 30)
        self.assertEqual(self.post({**PROFILE, "id": "altro"})[0], 200)  # another device
        self.assertEqual(len(self.tg.calls), 2)
        telegram._sent["cucina"] -= 31
        self.assertEqual(self.post()[0], 200)

    def test_an_empty_list_sends_nothing(self):
        self.ha.items = [i for i in self.ha.items if i["status"] == "completed"]
        self.assertEqual(self.post(), (200, {"ok": True, "count": 0}))
        self.assertEqual(self.tg.calls, [])

    def test_telegram_down_is_a_502_and_does_not_count_as_a_send(self):
        self.tg.fail = "Bad Request: chat not found"
        self.assertEqual(self.post(), (502, {"error": "telegram: Bad Request: chat not found"}))
        self.tg.fail = None
        self.assertEqual(self.post()[0], 200)

    def test_gated_by_spesa(self):
        self.assertEqual(self.post({**PROFILE, "screens": ["home"]})[0], 404)
        self.assertEqual(self.tg.calls, [])

    def test_admin_button(self):
        keep = server.devices
        server.devices = lambda: {"cucina": PROFILE}
        try:
            out = []

            class H:
                wfile = type("W", (), {"write": lambda s, b: out.append(b)})()
                send_response = send_header = end_headers = lambda *a: None
            self.assertTrue(shopping.admin_post(H(), "/admin/shopping/telegram", {}))
        finally:
            server.devices = keep
        self.assertIn("Mandata su Telegram (2 cose)", out[0].decode())
        self.assertIn("/admin/shopping/telegram", shopping.admin_section())

    def test_the_token_never_reaches_an_error(self):
        telegram.api = self.keep_api
        d = tempfile.mkdtemp()
        Path(d, "tok").write_text("123:SECRET")
        keep, telegram.TOKEN_FILE = telegram.TOKEN_FILE, os.path.join(d, "tok")
        keep_open = telegram.urllib.request.urlopen

        def refuse(req, timeout):
            raise telegram.urllib.error.URLError("no route to " + req.full_url)
        telegram.urllib.request.urlopen = refuse
        try:
            with self.assertRaises(telegram.TelegramError) as e:
                telegram.api("sendMessage", {})
        finally:
            telegram.TOKEN_FILE, telegram.urllib.request.urlopen = keep, keep_open
        self.assertNotIn("SECRET", str(e.exception))
        self.assertIsNone(e.exception.__cause__)


class TickTest(unittest.TestCase):
    def setUp(self):
        self.tg, self.keep_api = FakeTelegram(), telegram.api
        telegram.api = self.tg
        d = tempfile.mkdtemp()
        Path(d, "chat").write_text("-500")
        self.keep_chat, telegram.CHAT_FILE = telegram.CHAT_FILE, os.path.join(d, "chat")
        telegram._ticks.clear()
        _, self.kb = telegram.render([("mele", False), ("latte", False)], TS)

    def tearDown(self):
        telegram.api, telegram.CHAT_FILE = self.keep_api, self.keep_chat

    def tap(self, data, chat=-500, kb=None):
        telegram.on_callback({"id": "q", "data": data, "message": {"chat": {"id": chat}, "message_id": 7, "date": TS,
                                                                  "reply_markup": kb or self.kb}})

    def test_a_tap_ticks_its_line_in_the_chat_and_a_second_tap_unticks(self):
        self.tap("t:1")
        (m, p), (a, ans) = self.tg.calls
        self.assertEqual((m, p["chat_id"], p["message_id"], a), ("editMessageText", -500, 7, "answerCallbackQuery"))
        self.assertIn("✅ <s>latte</s>", p["text"])
        self.assertIn("▫️ mele", p["text"])
        self.assertEqual(ans["text"], "✅ latte")
        self.tap("t:1")  # Telegram may still show the old message: the ticks are kept here
        self.assertIn("▫️ latte", self.tg.calls[2][1]["text"])

    def test_after_a_restart_the_ticks_come_from_the_buttons(self):
        _, kb = telegram.render([("mele", True), ("latte", False)], TS)
        self.tap("t:1", kb=kb)
        self.assertIn("· ✅ 2/2", self.tg.calls[0][1]["text"])

    def test_other_chats_and_odd_data_only_get_an_answer(self):
        self.tap("t:0", chat=-999)
        self.tap("x")
        self.tap("t:9")
        self.assertEqual([m for m, _ in self.tg.calls], ["answerCallbackQuery"] * 3)

    def test_the_poller_hands_taps_over_and_moves_the_offset(self):
        seen = []

        def api(method, params, timeout=10):
            seen.append((method, params))
            return [{"update_id": 41, "callback_query": {"id": "q", "data": "x", "message": {}}}] if method == "getUpdates" else True
        telegram.api, telegram.OFFSET_FILE = api, os.path.join(tempfile.mkdtemp(), "off")
        self.assertEqual(telegram.poll_once(None), 42)
        self.assertEqual(seen[0][1]["allowed_updates"], ["callback_query", "message"])
        self.assertEqual(seen[1][0], "answerCallbackQuery")


class RecipeBase(unittest.TestCase):
    """Ricette da Telegram (§12ab, §12ad, §12ai): Telegram and the importer mocked; the SSRF checks of the real importer run."""

    def setUp(self):
        self.tg, self.keep = FakeTelegram(), (telegram.api, recipes.import_reply, telegram.CHAT_FILE, telegram.OFFSET_FILE, telegram.RECIPE_HOSTS)
        d = tempfile.mkdtemp()
        Path(d, "chat").write_text("-500")
        telegram.api, telegram.CHAT_FILE, telegram.OFFSET_FILE = self.tg, os.path.join(d, "chat"), os.path.join(d, "off")
        telegram.RECIPE_HOSTS = ("giallozafferano.it", "cookist.it")
        telegram._me_cache.clear()
        telegram._state.clear()  # rate limits, bad hosts and photo plans: in this test's folder
        self.imported = []
        recipes.import_reply = lambda url, later=None, guard=None: (self.imported.append(url), (201, {"title": "Carbonara"}))[1]

    def tearDown(self):
        telegram._jobs.join()
        telegram.api, recipes.import_reply, telegram.CHAT_FILE, telegram.OFFSET_FILE, telegram.RECIPE_HOSTS = self.keep

    def msg(self, text, chat=-500, kind="group", user=7, **kw):
        return {"message_id": 3, "chat": {"id": chat, "type": kind}, "from": {"id": user}, "text": text, **kw}

    def handle(self, m):
        telegram.on_message(m)
        telegram._jobs.join()  # the import runs on the worker thread

    def member(self):
        """Telegram that knows the bot (getMe) and says user 7 is a member of the group."""
        telegram.api = lambda m, p, timeout=10: self.tg(m, p) and ({"username": "CyberBot"} if m == "getMe" else {"status": "member" if p.get("user_id") == 7 else "left"} if m == "getChatMember" else True)


class RecipeTest(RecipeBase):

    def test_a_link_in_the_group_is_imported_and_answered(self):
        self.handle(self.msg("guarda qua: https://ricette.giallozafferano.it/carbonara, buona!"))
        self.assertEqual(self.imported, ["https://ricette.giallozafferano.it/carbonara"])
        (m, p), = self.tg.calls
        self.assertEqual((m, p["chat_id"], p["text"]), ("sendMessage", -500, "Ricetta salvata: Carbonara"))
        self.assertEqual(p["reply_parameters"]["message_id"], 3)

    def test_hidden_text_links_and_captions_work(self):
        self.handle(self.msg("la mia ricetta", entities=[{"type": "text_link", "url": "https://www.cookist.it/r"}]))
        self.handle(self.msg(None, caption="https://ricette.giallozafferano.it/r"))
        self.assertEqual(self.imported, ["https://www.cookist.it/r", "https://ricette.giallozafferano.it/r"])

    def test_no_link_other_chats_and_bots_are_ignored(self):
        self.handle(self.msg("ciao a tutti"))
        self.handle(self.msg("https://ricette.giallozafferano.it/r", chat=-999))
        self.handle({**self.msg("https://ricette.giallozafferano.it/r"), "from": {"id": 1, "is_bot": True}})
        self.assertEqual((self.imported, self.tg.calls), ([], []))

    def test_in_the_group_any_site_but_platforms_and_actions_silently(self):
        self.member()
        self.handle(self.msg("guardate https://www.youtube.com/watch?v=1 e https://example.com/x"))
        self.assertEqual(self.imported, ["https://example.com/x"])  # the first link that may be a recipe (§12ai: any site)
        self.handle(self.msg("https://www.instagram.com/p/1 https://news.example/unsubscribe?u=1 https://shop.example/login"))
        self.assertEqual((len(self.imported), self.tg.calls[1:]), (1, []))  # dropped before any download, not a word in the group
        self.handle(self.msg("https://evilgiallozafferano.it/r"))
        self.assertEqual(self.imported[-1], "https://evilgiallozafferano.it/r")  # tried like any site, but not trusted (see the bad list)

    def test_a_mention_in_the_group_is_answered_as_in_private(self):
        self.member()
        recipes.import_reply = lambda url, later=None, guard=None: (422, {"error": "nessuna ricetta schema.org trovata"})
        self.handle(self.msg("https://example.com/ricetta", entities=[{"type": "mention", "offset": 0, "length": 3}]))  # "htt": not the bot
        self.handle(self.msg("@CyberBot https://example.com/ricetta"))
        self.assertEqual([p["text"] for m, p in self.tg.calls if m == "sendMessage"], ["Non ho salvato la ricetta: nessuna ricetta schema.org trovata"])
        self.handle(self.msg("@cyberbot https://www.youtube.com/watch?v=1"))
        self.assertEqual(self.tg.calls[-1][1]["text"], "Non apro il link: non è un sito di ricette")

    def test_in_the_group_failures_and_non_recipes_are_silent(self):
        for code, obj in ((422, {"error": "nessuna ricetta schema.org trovata"}), (502, {"error": "sito non raggiungibile"}), (400, {"error": "x"})):
            recipes.import_reply = lambda url, later=None, guard=None, c=code, o=obj: (c, o)
            self.handle(self.msg("https://ricette.giallozafferano.it/r"))
        recipes.import_reply = lambda url, later=None, guard=None: 1 / 0
        self.handle(self.msg("https://ricette.giallozafferano.it/r"))
        self.assertEqual(self.tg.calls, [])

    def test_private_chat_only_for_members_of_the_group_any_link_and_errors_are_said(self):
        self.member()
        self.handle(self.msg("https://x.example/r", chat=7, kind="private", user=8))
        self.assertEqual(self.imported, [])
        self.handle(self.msg("https://x.example/r", chat=7, kind="private", user=7))
        self.assertEqual(self.imported, ["https://x.example/r"])
        self.assertEqual(self.tg.calls[-1][1]["chat_id"], 7)
        recipes.import_reply = lambda url, later=None, guard=None: (422, {"error": "nessuna ricetta schema.org trovata"})
        self.handle(self.msg("https://x.example/r", chat=7, kind="private", user=7))
        self.assertEqual(self.tg.calls[-1][1]["text"], "Non ho salvato la ricetta: nessuna ricetta schema.org trovata")
        recipes.import_reply = lambda url, later=None, guard=None: 1 / 0
        self.handle(self.msg("https://x.example/r", chat=7, kind="private", user=7))
        self.assertEqual(self.tg.calls[-1][1]["text"], "Non ho salvato la ricetta: errore interno")

    def test_the_real_importer_refuses_the_lan(self):
        self.member()
        recipes.import_reply = self.keep[1]
        self.handle(self.msg("http://127.0.0.1/api", chat=7, kind="private", user=7))
        self.assertEqual(self.tg.calls[-1][1]["text"], "Non ho salvato la ricetta: indirizzo privato non ammesso")
        self.handle(self.msg("http://127.0.0.1:8123/api", chat=7, kind="private", user=7))  # an unusual port: not even tried
        self.assertEqual(self.tg.calls[-1][1]["text"], "Non apro il link: link con credenziali o porta insolita")

    def test_the_import_runs_on_one_worker_thread_not_in_the_poller(self):
        release, threads = threading.Event(), []
        recipes.import_reply = lambda url, later=None, guard=None: (threads.append(threading.current_thread()), release.wait(3), (201, {"title": "Carbonara"}))[2]
        t = time.monotonic()
        for n in range(3):  # three links in a row
            telegram.on_message(self.msg(f"https://ricette.giallozafferano.it/r{n}"))
        self.assertLess(time.monotonic() - t, 1.0)  # the poller is free at once
        release.set()
        telegram._jobs.join()
        self.assertEqual(len(threads), 3)
        self.assertEqual(len(set(threads)), 1)
        self.assertNotEqual(threads[0], threading.current_thread())
        self.assertEqual([c[1]["text"] for c in self.tg.calls], ["Ricetta salvata: Carbonara"] * 3)

    def test_the_poller_hands_messages_over_and_keeps_the_offset(self):
        telegram.api = lambda m, p, timeout=10: ([{"update_id": 9, "message": self.msg("https://ricette.giallozafferano.it/r")}] if m == "getUpdates" else self.tg(m, p))
        self.assertEqual(telegram.poll_once(None), 10)
        telegram._jobs.join()
        self.assertEqual((self.imported, telegram._offset()), (["https://ricette.giallozafferano.it/r"], 10))

    def test_the_offset_is_saved_before_the_message_is_handled(self):
        class Crash(BaseException):  # what an OOM kill or a SystemExit looks like: nothing after it runs
            pass
        telegram.api = lambda m, p, timeout=10: [{"update_id": 9, "message": self.msg("https://ricette.giallozafferano.it/r")}]
        keep, telegram.on_message = telegram.on_message, lambda m: (_ for _ in ()).throw(Crash())
        try:
            with self.assertRaises(Crash):
                telegram.poll_once(None)
        finally:
            telegram.on_message = keep
        self.assertEqual(telegram._offset(), 10)  # a restart does not replay the message that killed us


class FilterTest(unittest.TestCase):
    """§12ai: what is never opened, decided from the link alone (nothing is downloaded)."""

    def test_recipe_pages_pass(self):
        for u in ("https://ricette.giallozafferano.it/Spaghetti-alla-Carbonara.html", "https://www.cookist.it/spaghetti-alla-carbonara/",
                  "https://www.misya.info/ricetta/zuppa-di-cipolle.htm", "https://www.fattoincasadabenedetta.it/ricetta/torta-di-mele/",
                  "https://www.justonecookbook.com/butter-shoyu-chicken/?utm_source=newsletter&utm_medium=email",
                  "https://blog.example.it/2024/05/torta-7-vasetti-ricetta-12345.html", "https://www.budgetbytes.com/cajun-pasta/",
                  "http://www.ricettedellanonna.net/lasagne-al-ragu/", "https://example.com/ricetta.php?id=123"):
            self.assertIsNone(telegram.refused(u), u)

    def test_platforms_actions_and_secrets_are_refused(self):
        platform = ("https://www.youtube.com/watch?v=abc", "https://youtu.be/abc", "https://www.instagram.com/p/x/", "https://vm.tiktok.com/x",
                    "https://www.facebook.com/x", "https://x.com/a/status/1", "https://t.me/c/1", "https://www.amazon.it/dp/B0", "https://amzn.eu/d/x",
                    "https://docs.google.com/document/d/1", "https://maps.app.goo.gl/x", "https://bit.ly/abc", "https://www.paypal.com/x",
                    "https://www.intesasanpaolo.com/x", "https://www.poste.it/x", "https://mail.example.com/x", "https://accounts.example.com/x")
        action = ("https://news.example/unsubscribe?u=1", "https://news.example/newsletter/disiscriviti", "https://shop.example/account/confirm",
                  "https://example.com/verify-email", "https://example.com/it/login", "https://example.com/logout",
                  "https://example.com/password/reset", "https://example.com/r?token=abc", "https://example.com/r?api_key=1",
                  "https://example.com/r?code=1", "https://example.com/img?sig=1", "https://example.com/magic-link/x",
                  "https://example.com/u/550e8400-e29b-41d4-a716-446655440000", "https://click.example.com/ls/click?upn=a1b2c3d4e5f6g7h8i9",
                  "https://example.com/conferma-iscrizione", "https://example.com/?action=unsubscribe", "https://example.com/resetPassword")
        odd = ("https://user:pw@example.com/r", "https://example.com:8443/r", "ftp://example.com/r", "javascript:alert(1)", "https://[::1", "https:///x")
        for u in platform:
            self.assertEqual(telegram.refused(u), "non è un sito di ricette", u)
        for u in action:
            self.assertIn("azione", telegram.refused(u) or "", u)
        for u in odd:
            self.assertTrue(telegram.refused(u), u)

    def test_the_reviewers_action_links_and_the_recipe_pages_of_the_fixtures(self):
        for u in ("https://news.example/ConfirmSubscription?id=12", "https://news.example/email/opt_out?id=9", "https://news.example/newsletter/confirmed/abc",
                  "https://news.example/u/remove?list=7", "https://news.example/r?e=ZGFuaWVsZS56ZWNjYUBleGFtcGxlLmNvbQ==", "https://news.example/r?e=ZGFuaWVsZS56ZWNjYUBleGFtcGxlLmNvbQ",
                  "https://news.example/r?x=ab12-cd34-ef56-gh78-ij90", "https://news.example/ab12-cd34-ef56-gh78-ij90",
                  "https://news.example/Account/Deactivate", "https://news.example/user/cancel-subscription", "https://news.example/optOut", "https://news.example/Opt-Out/9",
                  "https://news.example/sign_in", "https://news.example/signUp", "https://news.example/Delete_account", "https://news.example/resetPassword/9",
                  "https://news.example/activate/3", "https://news.example/Verify2Email", "https://news.example/confirm1", "https://news.example/it/CONFIRM"):
            self.assertIn("azione", telegram.refused(u) or "", u)
        for u in ("https://forms.gle/abc", "https://lnk.to/abc", "https://linktr.ee/abc", "https://beacons.ai/abc", "https://www.typeform.com/to/abc"):
            self.assertEqual(telegram.refused(u), "non è un sito di ricette", u)
        for u in ("https://www.fattoincasadabenedetta.it/ricetta/torta-di-mele/", "https://www.budgetbytes.com/one-pot-creamy-cajun-chicken-pasta/",
                  "https://www.buttalapasta.it/ricette/ricetta-melanzane-parmigiana/26465/", "https://www.cookist.it/la-ricetta-carbonara/",
                  "https://www.cucchiaio.it/ricetta/cheesecake-fredda/", "https://ricette.giallozafferano.it/Spaghetti-alla-Carbonara.html",
                  "https://ricette.giallozafferano.it/Spaghetti-alla-Norma.html", "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html",
                  "https://www.justonecookbook.com/butter-shoyu-chicken/", "https://www.misya.info/ricetta/zuppa-di-cipolle.htm",
                  "https://www.ricettedellanonna.net/lasagne-al-ragu/", "https://pinchofyum.com/the-best-soft-chocolate-chip-cookies",
                  "https://www.salepepe.it/ricette/primi/riso/risotto/risotto-trevisana/", "https://www.scattidigusto.it/carbonara-estiva-la-ricetta-con-le-zucchine",
                  "https://www.tavolartegusto.it/ricetta/torta-zebrata/", "https://example.com/ricetta?titolo=Torta-Di-Mele-Della-Nonna&porzioni=8",
                  "https://example.com/r?q=spaghetti+alla+carbonara+classica", "https://example.com/ricette/2024/05/12/torta-7-vasetti-12345"):
            self.assertIsNone(telegram.refused(u), u)


class LimitsTest(unittest.TestCase):
    """§12ai: 6 links in 10 minutes and 30 a day per chat; hosts that gave no recipe; all kept across a restart."""

    def setUp(self):
        d = tempfile.mkdtemp()
        self.keep, telegram.OFFSET_FILE = telegram.OFFSET_FILE, os.path.join(d, "off")
        telegram._state.clear()

    def tearDown(self):
        telegram.OFFSET_FILE = self.keep
        telegram._state.clear()

    def test_rate_per_chat(self):
        t = 1_000_000.0
        self.assertEqual([telegram._allowed(-500, t + i) for i in range(7)], [True] * 6 + [False])
        self.assertTrue(telegram._allowed(7, t + 7))  # another chat has its own count
        self.assertTrue(telegram._allowed(-500, t + 601))  # 10 minutes later
        telegram._state.clear()
        Path(telegram.OFFSET_FILE).with_name("telegram-recipes.json").unlink()
        self.assertEqual([telegram._allowed(-500, t + i * 700) for i in range(31)], [True] * 30 + [False])  # 30 in a day
        self.assertTrue(telegram._allowed(-500, t + 86400 + 1))  # a day after the first one

    def test_bad_hosts_expire_and_a_recipe_clears_them(self):
        t = 1_000_000.0
        for i in range(3):
            self.assertFalse(telegram._bad("news.example", t + i))
            telegram._outcome("news.example", False, t + i)
        self.assertTrue(telegram._bad("news.example", t + 10))
        self.assertFalse(telegram._bad("news.example", t + 2 + 7 * 86400 + 1))  # 7 days later
        telegram._outcome("news.example", True, t + 20)
        self.assertFalse(telegram._bad("news.example", t + 21))
        keep, telegram.RECIPE_HOSTS = telegram.RECIPE_HOSTS, ("giallozafferano.it",)
        try:
            for i in range(5):
                telegram._outcome("www.giallozafferano.it", False, t + i)
            self.assertFalse(telegram._bad("www.giallozafferano.it", t + 6))  # trusted sites never go on the list
        finally:
            telegram.RECIPE_HOSTS = keep

    def test_kept_across_a_restart(self):
        for i in range(3):
            telegram._outcome("news.example", False)
        telegram._allowed(-500)
        telegram._state.clear()  # what a restart forgets
        self.assertTrue(telegram._bad("news.example"))
        self.assertEqual(len(telegram._st()["rate"]["-500"]), 1)


class GroupLimitsTest(RecipeBase):
    """The limits seen from the chat: silent in the group, said in private."""

    def test_seventh_link_in_ten_minutes(self):
        self.member()
        for n in range(7):
            self.handle(self.msg(f"https://example.com/r{n}"))
        self.assertEqual(len(self.imported), 6)
        self.assertEqual(sum(m == "sendMessage" for m, _ in self.tg.calls), 6)  # 6 saved, nothing about the 7th
        for n in range(7):
            self.handle(self.msg(f"https://example.com/p{n}", chat=7, kind="private", user=7))
        self.assertEqual(self.tg.calls[-1][1]["text"], "Troppi link: al massimo 6 ogni 10 minuti e 30 al giorno. Riprova più tardi.")
        self.assertEqual(len(self.imported), 12)

    def test_a_host_without_recipes_is_skipped_in_the_group_only(self):
        self.member()
        recipes.import_reply = lambda url, later=None, guard=None: (self.imported.append(url), (422, {"error": "nessuna ricetta schema.org trovata"}))[1]
        for n in range(4):
            self.handle(self.msg(f"https://news.example/articolo-{n}"))
        self.assertEqual(len(self.imported), 3)  # the 4th is not even downloaded
        self.handle(self.msg("https://news.example/articolo-9", chat=7, kind="private", user=7))
        self.assertEqual(len(self.imported), 4)  # asked in private: tried, and the answer says why
        self.assertEqual(self.tg.calls[-1][1]["text"], "Non ho salvato la ricetta: nessuna ricetta schema.org trovata")

    def test_logs_name_the_host_never_the_url(self):
        import contextlib
        import io
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.handle(self.msg("https://example.com/segreto-123?x=privato"))
            self.handle(self.msg("https://news.example/unsubscribe?u=segreto"))
        self.assertIn("example.com", err.getvalue())
        self.assertNotIn("segreto", err.getvalue())
        self.assertNotIn("privato", err.getvalue())


PAGE = """<html><head><script type="application/ld+json">{"@type":"Recipe","name":"Torta di prova","recipeYield":"4",
"image":"https://cdn.example.com/cover.jpg","recipeIngredient":["200 g farina","2 uova"],
"recipeInstructions":[{"@type":"HowToStep","text":"Mescolate la farina.","image":"https://cdn.example.com/s1.jpg"},
 {"@type":"HowToStep","text":"Aggiungete le uova.","image":["https://cdn.example.com/s2a.jpg","https://cdn.example.com/s2b.jpg"]},
 {"@type":"HowToStep","text":"Infornate per 30 minuti."}]}</script></head><body></body></html>"""


class FastReplyTest(unittest.TestCase):
    """§12ai: the answer comes when text and ingredients are stored; the photos follow on the same worker, and survive a restart.
    The real recipes import with a fake site (no network); Telegram mocked."""

    def setUp(self):
        import pyvips
        self.jpeg = (pyvips.Image.black(400, 300, bands=3) + 90).write_to_buffer(".jpg")
        self.d = tempfile.mkdtemp()
        Path(self.d, "chat").write_text("-500")
        self.keep = (telegram.api, telegram.CHAT_FILE, telegram.OFFSET_FILE, recipes.DIR, recipes.fetch, recipes.GAP)
        self.tg, self.events, self.slow, self.fail = FakeTelegram(), [], 0.0, set()
        telegram.api = lambda m, p, timeout=10: (self.events.append(("say", p.get("text"), self.stored())), self.tg(m, p))[1]
        telegram.CHAT_FILE, telegram.OFFSET_FILE = os.path.join(self.d, "chat"), os.path.join(self.d, "off")
        recipes.DIR, recipes.GAP = Path(self.d, "recipes"), 0
        telegram._state.clear()

        def fetch(url, limit, gap=None, guard=None):
            if guard and (why := guard(url)):
                raise ValueError(why)
            self.events.append(("get", url.rsplit("/", 1)[1]))
            if url.endswith(".html"):
                return PAGE.encode(), url
            if url.rsplit("/", 1)[1] in self.fail:
                raise urllib.error.URLError("down")
            time.sleep(self.slow)
            return self.jpeg, url
        recipes.fetch = fetch

    def tearDown(self):
        telegram._jobs.join()
        telegram.api, telegram.CHAT_FILE, telegram.OFFSET_FILE, recipes.DIR, recipes.fetch, recipes.GAP = self.keep
        telegram._state.clear()

    def stored(self):
        r = recipes.load("torta-di-prova")
        return r and (bool(r.get("image")), [bool(s.get("image")) for s in r["steps"]])

    def files(self):
        return sorted(p.name for p in (recipes.DIR / "media").iterdir()) if (recipes.DIR / "media").is_dir() else []

    def msg(self, url="https://blog.example.it/torta.html"):
        return {"message_id": 3, "chat": {"id": -500, "type": "group"}, "from": {"id": 7}, "text": url}

    def test_answer_first_then_photos_one_step_at_a_time(self):
        self.slow = 0.3  # each photo 0.3 s: 4 photos are 1.2 s after the answer
        t = time.monotonic()
        telegram.on_message(self.msg())
        while not any(e[0] == "say" for e in self.events):
            time.sleep(0.01)
        answered = time.monotonic() - t
        telegram._jobs.join()
        done = time.monotonic() - t
        say = next(e for e in self.events if e[0] == "say")
        self.assertEqual(say[1], "Ricetta salvata: Torta di prova · foto in arrivo")
        self.assertEqual(say[2], (False, [False, False, False]))  # stored, valid, no photo yet
        self.assertLess(answered, 0.5)
        self.assertGreater(done - answered, 1.0)
        self.assertEqual([e[1] for e in self.events if e[0] == "get"], ["torta.html", "cover.jpg", "s1.jpg", "s2a.jpg", "s2b.jpg"])
        self.assertEqual(self.stored(), (True, [True, True, False]))  # step 3 has no photo on the site
        r = recipes.load("torta-di-prova")
        self.assertEqual(len(r["steps"][1]["images"]), 2)
        for p in r["steps"][0]["images"] + r["steps"][1]["images"] + [r["image"], r["thumb"]]:  # the cover and its thumbnail too (§12ah)
            self.assertTrue((recipes.DIR / "media" / Path(p).name).is_file(), p)
        self.assertEqual(telegram._st()["photos"], {})  # nothing left to resume
        self.assertEqual([p.name for p in (recipes.DIR / "media").iterdir() if p.name.startswith(".")], [])

    def test_a_reimport_keeps_the_old_cover_and_photos_until_new_ones_arrive(self):
        telegram.on_message(self.msg())
        telegram._jobs.join()
        old = recipes.load("torta-di-prova")
        self.events.clear()
        self.fail = {"cover.jpg", "s1.jpg", "s2a.jpg", "s2b.jpg"}  # the site's photos do not answer this time
        telegram.on_message(self.msg())
        telegram._jobs.join()
        say = next(e for e in self.events if e[0] == "say")
        self.assertEqual(say[2], (True, [True, True, False]))  # right after the answer nothing was taken away
        new = recipes.load("torta-di-prova")
        self.assertEqual((new["image"], new["thumb"], [s.get("images") for s in new["steps"]]),
                         (old["image"], old["thumb"], [s.get("images") for s in old["steps"]]))
        for p in new["steps"][0]["images"] + new["steps"][1]["images"] + [new["image"], new["thumb"]]:
            self.assertTrue((recipes.DIR / "media" / Path(p).name).is_file(), p)
        self.assertEqual(telegram._st()["photos"], {})

    def test_a_reimport_replaces_the_photos_as_the_new_ones_arrive(self):
        telegram.on_message(self.msg())
        telegram._jobs.join()
        old = recipes.load("torta-di-prova")
        import pyvips
        self.jpeg = (pyvips.Image.black(400, 300, bands=3) + 200).write_to_buffer(".jpg")  # other pictures: other names
        telegram.on_message(self.msg())
        telegram._jobs.join()
        new = recipes.load("torta-di-prova")
        self.assertNotEqual(new["image"], old["image"])
        self.assertNotEqual(new["steps"][0]["images"], old["steps"][0]["images"])
        names = {Path(p).name for p in new["steps"][0]["images"] + new["steps"][1]["images"] + [new["image"], new["thumb"]]}
        self.assertEqual(set(self.files()), names)  # the old files are gone at the end

    def test_a_new_link_waits_one_step_not_all_the_photos(self):
        self.slow = 0.3
        telegram.on_message(self.msg())
        while not any(e[0] == "say" for e in self.events):
            time.sleep(0.01)
        telegram.on_message(self.msg("https://blog.example.it/altra.html"))
        telegram._jobs.join()
        gets = [e[1] for e in self.events if e[0] == "get"]
        self.assertLess(gets.index("altra.html"), gets.index("s2b.jpg"))  # the second page before the first recipe's last photos

    def test_failed_photos_leave_a_valid_recipe(self):
        self.fail = {"cover.jpg", "s1.jpg", "s2a.jpg", "s2b.jpg"}
        telegram.on_message(self.msg())
        telegram._jobs.join()
        self.assertEqual(self.stored(), (False, [False, False, False]))
        self.assertEqual(self.files(), [])
        self.assertEqual(telegram._st()["photos"], {})

    def test_a_restart_in_the_middle_resumes_the_missing_photos(self):
        keep = telegram._photos
        telegram._photos = lambda plan, step: None if step >= 2 else keep(plan, step)  # the process dies after the cover and step 1
        try:
            telegram.on_message(self.msg())
            telegram._jobs.join()
        finally:
            telegram._photos = keep
        self.assertEqual(self.stored(), (True, [True, False, False]))  # valid as it is
        self.assertEqual(list(json.loads(Path(self.d, "telegram-recipes.json").read_text())["photos"]), ["torta-di-prova"])
        telegram._state.clear()  # a new process
        self.events.clear()
        telegram.resume()
        telegram._jobs.join()
        self.assertEqual([e[1] for e in self.events if e[0] == "get"], ["s2a.jpg", "s2b.jpg"])  # only what was missing
        self.assertEqual(self.stored(), (True, [True, True, False]))
        self.assertEqual(telegram._st()["photos"], {})

    def test_a_recipe_deleted_meanwhile_is_not_brought_back(self):
        keep = recipes.add_photos

        def add(plan, step):
            if step == 2:
                recipes.delete(plan["id"])  # deleted from the Echo while its photos come
            return keep(plan, step)
        recipes.add_photos = add
        try:
            telegram.on_message(self.msg())
            telegram._jobs.join()
        finally:
            recipes.add_photos = keep
        self.assertIsNone(recipes.load("torta-di-prova"))
        self.assertEqual(self.files(), [])
        self.assertEqual(telegram._st()["photos"], {})

    def test_the_guard_also_holds_on_redirects_and_the_answer_must_be_html(self):
        import http.server

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/vai":
                    self.send_response(302)
                    self.send_header("Location", "/newsletter/unsubscribe?u=1")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4" if self.path == "/video" else "text/html")
                self.end_headers()
                self.wfile.write(b"x" * 100)

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        keep, recipes._public, recipes.fetch = recipes._public, (lambda ip: True), self.keep[4]
        guard = lambda u: "azione" if "unsubscribe" in u else None  # telegram.refused, without its port rule (the test server has a random port)
        base = f"http://127.0.0.1:{srv.server_port}"
        try:
            self.assertEqual(recipes.import_reply(base + "/vai", later=[], guard=guard), (400, {"error": "azione"}))
            self.assertEqual(recipes.import_reply(base + "/video", later=[], guard=guard)[0], 422)
            self.assertEqual(recipes.fetch(base + "/video", 10)[0], b"x" * 11)  # without a guard (photos, the Echo's import) unchanged
        finally:
            recipes._public = keep
            srv.shutdown()


if __name__ == "__main__":
    unittest.main()
