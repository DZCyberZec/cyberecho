"""Echo kitchen camera (camera.py): Telegram and the Echo both faked, history files in a temp dir, frames are tiny fake bytes."""
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import camera  # noqa: E402
import commands  # noqa: E402
import server  # noqa: E402
import telegram  # noqa: E402
import tests.test_server as T  # noqa: E402

JPEG = b"\xff\xd8fake\xff\xd9"
GROUP, USER = -500, 42


class FakeTelegram:
    def __init__(self):
        self.calls, self.uploads, self.members, self.fail_private, self.fail_delete, self.next_id = [], [], {USER}, False, None, 100

    def __call__(self, method, params, timeout=10):
        self.calls.append((method, params))
        if method == "getChatMember":
            return {"status": "member" if params["user_id"] in self.members else "left"}
        if method == "getMe":
            return {"username": "CyberBot"}
        if method == "sendMessage" and self.fail_private and params["chat_id"] == USER:
            raise telegram.TelegramError("Forbidden: bot can't initiate conversation with a user")
        if method == "deleteMessage" and self.fail_delete:
            raise telegram.TelegramError(self.fail_delete)
        if method == "sendMessage":
            return {"message_id": 7}
        return True

    def upload(self, method, params, field, filename, data, timeout=30):
        if self.fail_private and params["chat_id"] == USER:
            raise telegram.TelegramError("Forbidden: bot can't initiate conversation with a user")
        self.next_id += 1
        self.uploads.append((method, params, field, data))
        self.calls.append((method, params))
        return {"message_id": self.next_id}

    def sent(self, method=None):
        return [(m, p) for m, p in self.calls if m == (method or m) and m not in ("getChatMember", "getMe")]


class CameraTest(unittest.TestCase):
    setUpClass = classmethod(T.V1Test.setUpClass.__func__)
    tearDownClass = classmethod(T.V1Test.tearDownClass.__func__)

    def setUp(self):
        server._MODS.clear()
        commands.QUEUE.clear()
        self.d = tempfile.mkdtemp()
        Path(self.d, "chat").write_text(f"{GROUP}\n")
        self.keep = (telegram.api, telegram.api_upload, telegram.CHAT_FILE, telegram.OFFSET_FILE, camera.WAIT, camera.POLL, camera.clock,
                     camera.RENEW, camera.TICK, camera.CAP, server.Handler.timeout, camera.DEVICE, commands.enqueue)
        self.tg = FakeTelegram()
        telegram.api, telegram.api_upload = self.tg, self.tg.upload
        telegram.CHAT_FILE, telegram.OFFSET_FILE = os.path.join(self.d, "chat"), os.path.join(self.d, "off")
        camera.WAIT, camera.POLL, camera.DEVICE = 3.0, 0.02, "cucina"
        self.now = time.time()
        camera.clock = lambda: self.now
        camera._frames.clear()
        camera._pending.clear()

    def tearDown(self):
        (telegram.api, telegram.api_upload, telegram.CHAT_FILE, telegram.OFFSET_FILE, camera.WAIT, camera.POLL, camera.clock,
         camera.RENEW, camera.TICK, camera.CAP, server.Handler.timeout, camera.DEVICE, commands.enqueue) = self.keep

    # -- helpers
    def post(self, path, dev, data, ctype="image/jpeg"):
        r = urllib.request.Request(self.base + path, data=data, method="POST", headers={"Authorization": "Bearer " + self.tok[dev], "Content-Type": ctype})
        try:
            with urllib.request.urlopen(r) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def echo(self, mode="ok"):
        """The Echo: takes the pending camera_photo and uploads a frame (or refuses with `mode` as the detail)."""
        def run():
            end = time.time() + 3
            while time.time() < end:
                with commands.COND:
                    c = next((c for c in commands.QUEUE.get("cucina", []) if c["name"] == "camera_photo" and c["status"] == "pending"), None)
                if c and mode == "ok":
                    self.post("/api/v1/camera/frame?req=" + c["args"]["req"], "cucina", JPEG)
                    return commands.ack("cucina", c["id"], "done")
                if c:
                    return commands.ack("cucina", c["id"], "failed", mode)
                time.sleep(0.01)
        t = threading.Thread(target=run, daemon=True)
        t.start()
        return t

    def msg(self, chat=USER, user=USER, text="/cucina", **kw):
        return {"chat": {"id": chat, "type": "private" if chat == user else "supergroup"}, "from": {"id": user, "first_name": "Dani", **kw}, "text": text}

    def ask(self, **kw):
        t = telegram.on_message(self.msg(**kw))  # the hook returns the request's thread (None when ignored)
        if t:
            t.join(10)

    def log(self):
        return [json.loads(l) for l in Path(self.d, "camera-log.jsonl").read_text().splitlines()]

    # -- Telegram
    def test_member_in_private_gets_the_photo_in_private(self):
        self.echo()
        self.ask()
        (m, p, field, data), = self.tg.uploads
        self.assertEqual((m, p["chat_id"], field, data), ("sendPhoto", USER, "photo", JPEG))
        self.assertRegex(p["caption"], r"^Cucina · \d\d:\d\d$")
        self.assertEqual(json.loads(p["reply_markup"])["inline_keyboard"], [[{"text": "🔄 Aggiorna", "callback_data": "cam:r"}]])
        self.assertEqual([(e["chat_id"], e["message_id"]) for e in camera._pending], [(USER, 101)])
        (ev,) = self.log()
        self.assertEqual((ev["kind"], ev["who"], ev["tg_user"], ev["result"]), ("photo", "Dani", USER, "ok"))
        self.assertEqual(camera._frames, {})  # the frame is gone from RAM

    def test_group_request_is_answered_in_private_only(self):
        self.echo()
        self.ask(chat=GROUP)
        self.assertEqual({p["chat_id"] for _, p in self.tg.sent()}, {USER})
        self.assertEqual(len(self.tg.uploads), 1)

    def test_group_request_when_private_fails_gets_a_text_only_hint(self):
        self.tg.fail_private = True
        self.echo()
        self.ask(chat=GROUP)
        self.assertEqual(self.tg.sent(), [("sendMessage", {"chat_id": GROUP, "text": camera.HINT})])
        self.assertEqual(camera._pending, [])
        self.tg.calls.clear()
        self.echo()
        self.ask()  # the same failure in private: nothing to say anywhere else
        self.assertEqual(self.tg.sent(), [])

    def test_non_member_bot_and_other_bots_command_are_ignored(self):
        self.tg.members = set()
        self.ask()
        self.tg.members = {USER}
        self.ask(is_bot=True)
        self.ask(text="/cucina@AltroBot")
        self.ask(text="/cucinare")
        self.assertEqual(self.tg.sent(), [])
        self.assertEqual(commands.QUEUE, {})

    def test_command_forms(self):
        for text in ("/cucina", "/cucina   ", "/cucina@CyberBot"):
            self.assertTrue(camera.is_command({"text": text}), text)
        self.assertFalse(camera.is_command({"text": "/cucina ora"}))

    def test_failures_are_told_in_private(self):
        for mode, text in (("closed", camera.TEXTS["closed"]), ("busy", camera.TEXTS["busy"]), ("boh", camera.TEXTS["error"])):
            self.tg.calls.clear()
            commands.QUEUE.clear()
            self.echo(mode)
            self.ask(chat=GROUP)
            self.assertEqual(self.tg.sent(), [("sendMessage", {"chat_id": USER, "text": text})], mode)
        self.assertEqual([e["result"] for e in self.log()], ["closed", "busy", "error"])

    def test_timeout_and_offline(self):
        camera.WAIT = 0.2
        self.ask()
        self.assertEqual(self.tg.sent(), [("sendMessage", {"chat_id": USER, "text": camera.TEXTS["timeout"]})])
        camera.DEVICE = "nessuno"
        self.tg.calls.clear()
        self.ask()
        self.assertEqual(self.tg.sent(), [("sendMessage", {"chat_id": USER, "text": camera.TEXTS["offline"]})])
        self.assertEqual([e["result"] for e in self.log()], ["timeout", "offline"])

    def test_one_capture_at_a_time(self):
        self.assertTrue(camera._lock.acquire(blocking=False))
        try:
            self.assertEqual(camera.photo({"name": "x", "tg_user": 1}), (None, "busy_here"))
        finally:
            camera._lock.release()

    def test_refresh_sends_a_new_photo_and_deletes_the_old_one(self):
        camera._pending.append({"chat_id": USER, "message_id": 55, "at": self.now})
        self.echo()
        t = telegram.on_callback({"id": "q1", "from": {"id": USER, "first_name": "Dani"}, "data": "cam:r",
                                  "message": {"message_id": 55, "chat": {"id": USER}}})
        t.join(10)
        methods = [m for m, _ in self.tg.calls if m != "getChatMember"]
        self.assertEqual(methods, ["answerCallbackQuery", "sendPhoto", "deleteMessage"])
        self.assertEqual(self.tg.calls[-1][1], {"chat_id": USER, "message_id": 55})
        self.assertEqual([e["message_id"] for e in camera._pending], [101])

    def test_refresh_by_a_non_member_only_answers_the_callback(self):
        self.tg.members = set()
        camera.on_callback({"id": "q1", "from": {"id": USER}, "data": "cam:r", "message": {"message_id": 55, "chat": {"id": USER}}})
        self.assertEqual([m for m, _ in self.tg.calls if m != "getChatMember"], ["answerCallbackQuery"])
        self.assertEqual(commands.QUEUE, {})

    def test_photos_are_deleted_after_10_minutes_and_survive_a_restart(self):
        self.echo()
        self.ask()
        camera.sweep()
        self.assertEqual(self.tg.sent("deleteMessage"), [])
        saved = Path(self.d, "camera-deletes.json").read_text()
        self.assertNotIn("fake", saved)  # ids only
        camera._pending.clear()
        camera._load()  # restart
        self.assertEqual(len(camera._pending), 1)
        self.now += camera.KEEP_S + 1
        camera.sweep()
        self.assertEqual(self.tg.sent("deleteMessage"), [("deleteMessage", {"chat_id": USER, "message_id": 101})])
        self.assertEqual((camera._pending, json.loads(Path(self.d, "camera-deletes.json").read_text())), ([], []))

    def test_delete_errors_drop_the_entry_and_old_ones_are_not_even_tried(self):
        camera._pending[:] = [{"chat_id": USER, "message_id": 1, "at": self.now - 700},
                              {"chat_id": USER, "message_id": 2, "at": self.now - 48 * 3600}]
        self.tg.fail_delete = "Bad Request: message to delete not found"
        camera.sweep()
        self.assertEqual([p["message_id"] for _, p in self.tg.sent("deleteMessage")], [1])  # the 48 h one is only dropped
        self.assertEqual(camera._pending, [])
        camera._pending[:] = [{"chat_id": USER, "message_id": 3, "at": self.now - 700}]
        self.tg.fail_delete = "unreachable (URLError)"
        camera.sweep()
        self.assertEqual(len(camera._pending), 1)  # Telegram down: kept for the next sweep

    def test_log_has_no_image_and_prunes_old_lines(self):
        f = Path(self.d, "camera-log.jsonl")
        old, recent = camera._stamp(self.now - 100 * 86400), camera._stamp(self.now - 80 * 86400)
        f.write_text(json.dumps({"at": old, "kind": "photo"}) + "\n" + json.dumps({"at": recent, "kind": "photo"}) + "\nnot json\n")
        self.echo()
        self.ask()
        lines = f.read_text()
        self.assertNotIn(old, lines)
        self.assertIn(recent, lines)
        self.assertNotIn("fake", lines)
        self.assertEqual(len(lines.splitlines()), 2)

    # -- frame upload
    def test_frame_checks(self):
        camera._frames["aabbccddeeff"] = None
        self.assertEqual(self.post("/api/v1/camera/frame?req=000000000000", "cucina", JPEG)[0], 404)  # nobody waits for it
        self.assertEqual(self.post("/api/v1/camera/frame", "cucina", JPEG)[0], 404)
        self.assertEqual(self.post("/api/v1/camera/frame?req=aabbccddeeff", "lodge", JPEG)[0], 404)  # not the camera device
        self.assertEqual(self.post("/api/v1/camera/frame?req=aabbccddeeff", "cucina", b"GIF89a")[0], 400)
        self.assertIsNone(camera._frames["aabbccddeeff"])
        self.assertEqual(self.post("/api/v1/camera/frame?req=aabbccddeeff", "cucina", JPEG), (200, b'{"ok": true}'))
        self.assertEqual(camera._frames["aabbccddeeff"], JPEG)
        self.assertEqual(self.post("/api/v1/camera/frame?req=aabbccddeeff", "cucina", JPEG + b"x")[0], 404)  # the first one wins
        r = urllib.request.Request(self.base + "/api/v1/camera/frame?req=aabbccddeeff", data=JPEG, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(r)
        self.assertEqual(cm.exception.code, 401)

    def test_command_spec(self):
        dev = server.devices()["cucina"]
        self.assertEqual(commands.enqueue(dev, "camera_photo", {"req": "0123456789ab"})["args"], {"req": "0123456789ab"})
        for a in ({}, {"req": "0123456789AB"}, {"req": "0123456789a"}, {"req": 1}, {"req": "0123456789ab", "x": 1}):
            with self.assertRaises(ValueError, msg=a):
                commands.enqueue(dev, "camera_photo", a)
        commands.enqueue(dev, "camera_live", {"on": True})
        with self.assertRaises(ValueError):
            commands.enqueue(dev, "camera_live", {"on": 1})
        self.assertEqual(commands.args_from_text("camera_live", "off"), {"on": False})

    # -- live hold
    def test_hold_is_loopback_only(self):
        class H:
            def __init__(self, ip, **hd):
                self.client_address, self.headers = (ip, 1), hd
        self.assertTrue(camera._loopback(H("127.0.0.1")) and camera._loopback(H("::1")))
        self.assertFalse(camera._loopback(H("192.168.1.9")))
        for h in ("X-Forwarded-For", "Forwarded", "CF-Connecting-IP"):
            self.assertFalse(camera._loopback(H("127.0.0.1", **{h: "1.2.3.4"})), h)
        r = urllib.request.Request(self.base + "/api/camera/hold", headers={"X-Forwarded-For": "8.8.8.8"})
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(r)
        self.assertEqual(cm.exception.code, 403)
        self.assertEqual(commands.QUEUE, {})

    def hold(self):
        s = socket.create_connection(("127.0.0.1", self.app.server_address[1]))
        s.sendall(b"GET /api/camera/hold HTTP/1.1\r\nHost: x\r\n\r\n")
        head = b""
        while b"\r\n\r\n" not in head:
            head += s.recv(1024)
        return s, head

    def spy(self):
        calls, real = [], commands.enqueue
        commands.enqueue = lambda dev, name, args, ttl=300: (calls.append((name, args["on"], ttl)), real(dev, name, args, ttl))[1]
        return calls

    def wait_for(self, cond, secs=3):
        end = time.time() + secs
        while not cond() and time.time() < end:
            time.sleep(0.02)
        self.assertTrue(cond())

    def test_hold_keeps_the_camera_on_renews_and_switches_off_on_disconnect(self):
        camera.RENEW, camera.TICK = 0.3, 0.05
        server.Handler.timeout = 0.3  # the handler's socket timeout must not end a hold that never reads
        calls = self.spy()
        s, head = self.hold()
        self.assertTrue(head.startswith(b"HTTP/1.1 200") and b"Content-Length" not in head)
        time.sleep(1.0)
        self.assertEqual(calls[0], ("camera_live", True, 30))
        self.assertGreaterEqual(calls.count(("camera_live", True, 30)), 3)  # start + renewals, still running after the socket timeout
        self.assertNotIn(("camera_live", False, 60), calls)
        s.close()
        self.wait_for(lambda: ("camera_live", False, 60) in calls)
        c = [c for c in commands.QUEUE["cucina"] if c["status"] == "pending"]
        self.assertEqual([(x["name"], x["args"]) for x in c], [("camera_live", {"on": False})])
        self.wait_for(lambda: len(self.log()) == 2)
        a, b = self.log()
        self.assertEqual((a["kind"], a["who"], a["event"], b["event"]), ("live", "Home Assistant", "start", "end"))
        self.assertIn("seconds", b)

    def test_hold_stops_at_the_hard_cap(self):
        camera.CAP, camera.TICK = 0.3, 0.05
        calls = self.spy()
        s, _ = self.hold()
        s.settimeout(3)
        self.assertEqual(s.recv(10), b"")  # the server hung up by itself
        s.close()
        self.assertEqual(calls[-1], ("camera_live", False, 60))


if __name__ == "__main__":
    unittest.main()
