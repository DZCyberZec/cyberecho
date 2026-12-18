"""§12ar second stage: wake2.score on a synthetic "Alexa" and on silence, the /v1/wake2 endpoint (auth, limits, off
switch) and the clips it keeps under capture's wake/ with the same modes and retention. Needs numpy and onnxruntime
(in the image); no network."""

import http.client
import json
import os
import sys
import tempfile
import threading
import time
import unittest
import wave

import numpy as np
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import bridge  # noqa: E402
import capture  # noqa: E402
import wake2  # noqa: E402

wake2.MODEL_DIR = str(HERE.parent / "wake2")
with wave.open(str(HERE / "fixtures" / "alexa_say.wav")) as w:
    ALEXA = w.readframes(w.getnframes())  # `say -v Samantha Alexa`, 1.6 s of silence before, 2.34 s


_rng = np.random.default_rng(7)
NOISE = (_rng.standard_normal(40000) * 100).clip(-330, 330).astype(np.int16).tobytes()  # peak -40 dBFS: a real level, no word
QUIET = (_rng.standard_normal(40000) * 20).clip(-60, 60).astype(np.int16).tobytes()  # peak -54.7 dBFS, like 14 nov 06:51


class ScoreTest(unittest.TestCase):
    def test_word_peak_is_the_last_1_15_s_in_dbfs(self):
        x = np.zeros(40000, np.int16)
        x[1000] = 32767  # before the last 1.15 s: not the word
        x[-100] = 328
        self.assertAlmostEqual(wake2.word_peak_db(x.tobytes()), -40.0, places=1)
        self.assertLess(wake2.word_peak_db(QUIET), wake2.MIN_PEAK)
        self.assertGreater(wake2.word_peak_db(NOISE), wake2.MIN_PEAK)
        self.assertGreater(wake2.word_peak_db(ALEXA), wake2.MIN_PEAK)

    def test_alexa_passes_and_silence_or_a_short_clip_does_not(self):
        self.assertGreater(wake2.score(ALEXA), 0.9)
        self.assertLess(wake2.score(bytes(80000)), 0.05)
        self.assertEqual(wake2.score(ALEXA[-32000:]), 0.0)  # 1 s: too short for 16 embeddings

    def test_gain_is_clipped_not_wrapped_and_0_normalizes(self):
        self.assertGreater(wake2.score(ALEXA, gain=8), 0.5)
        quiet = (np.frombuffer(ALEXA, np.int16) // 50).astype(np.int16).tobytes()  # -34 dB
        self.assertGreater(wake2.score(quiet, gain=0), 0.9)


class EndpointTest(unittest.TestCase):
    secret = "s" * 40

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.dict(os.environ, {"CAPTURE": "1", "WAKE2": "1"}), mock.patch.object(capture, "DIR", self.tmp.name)):
            p.start()
            self.addCleanup(p.stop)
        self.srv = bridge.make_server("127.0.0.1", 0, "m", Path(self.tmp.name), self.secret)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def post(self, body, key=None, score="0.55"):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
        c.request("POST", bridge.WAKE2_PATH, body, {"Content-Type": "application/octet-stream", "X-Wake-Score": score,
                                                    "Authorization": "Bearer " + (key or self.secret)})
        r = c.getresponse()
        out = (r.status, json.loads(r.read() or b"{}"))
        c.close()
        return out

    def wake_files(self, suffix):
        d = os.path.join(self.tmp.name, "wake")
        return sorted(f for f in os.listdir(d) if f.endswith(suffix)) if os.path.isdir(d) else []

    def test_confirms_alexa_rejects_silence_and_keeps_both_privately(self):
        status, out = self.post(ALEXA)
        self.assertEqual((status, out["ok"]), (200, True))
        self.assertEqual(self.post(bytes(80000))[1]["ok"], False)
        for _ in range(50):  # kept after the reply
            if len(self.wake_files(".wav")) == 2:
                break
            time.sleep(0.02)
        self.assertEqual(len(self.wake_files(".wav")), 2)
        (day,) = self.wake_files(".jsonl")
        lines = [json.loads(l) for l in Path(self.tmp.name, "wake", day).read_text().splitlines()]
        self.assertEqual(sorted((l["ok"], l["p1"]) for l in lines), [(False, 0.55), (True, 0.55)])
        self.assertEqual(os.stat(os.path.join(self.tmp.name, "wake")).st_mode & 0o777, 0o700)
        for f in os.listdir(os.path.join(self.tmp.name, "wake")):
            self.assertEqual(os.stat(os.path.join(self.tmp.name, "wake", f)).st_mode & 0o777, 0o600, f)

    def test_needs_the_key_and_sane_audio(self):
        self.assertEqual(self.post(ALEXA, key="x" * 40)[0], 401)
        self.assertEqual(self.post(bytes(1000))[0], 413)
        self.assertEqual(self.post(bytes(32001 * 2 + 1))[0], 413)
        self.assertEqual(self.post(ALEXA, score="high")[0], 400)
        self.assertEqual(self.wake_files(".wav"), [])

    def test_the_personal_verifier_can_say_yes_alone_and_is_off_without_its_file(self):
        with mock.patch.object(wake2, "_verifier", {}):  # no verifier.npz (the repo has none; cyberhub's is the user's): off
            self.assertEqual(wake2.scores(NOISE)[1], 0.0)
            self.assertEqual(self.post(NOISE)[1]["ok"], False)
        yes = {"mu": np.zeros(16 * 96), "sd": np.ones(16 * 96), "w": np.zeros(16 * 96), "b": 5.0}
        with mock.patch.object(wake2, "_verifier", yes):
            self.assertGreater(wake2.scores(NOISE)[1], 0.99)
            self.assertEqual(self.post(NOISE)[1]["ok"], True)  # no word for oWW, yes from the user's own model
        for _ in range(50):
            if len(self.wake_files(".jsonl")):
                break
            time.sleep(0.02)
        (day,) = self.wake_files(".jsonl")
        self.assertEqual([json.loads(l)["pv"] for l in Path(self.tmp.name, "wake", day).read_text().splitlines()][-1], 0.993)

    def test_an_anchored_verifier_looks_at_every_window_near_the_clips_end(self):  # §12be
        e, s = wake2._embed(ALEXA)
        seen = []
        v = {"mu": np.zeros(16 * 96), "sd": np.ones(16 * 96), "w": np.zeros(16 * 96), "b": -5.0, "anchored": np.array(1)}
        with mock.patch.object(wake2, "_verifier", v), \
                mock.patch.object(wake2, "verify", side_effect=lambda f, v=None: seen.append(f) or 0.0):
            wake2.scores(ALEXA)
        self.assertEqual(len(seen), wake2.ANCHOR)
        np.testing.assert_array_equal(seen[-1], e[len(s) - 1:len(s) + 15].reshape(-1))  # the clip's last window
        with mock.patch.object(wake2, "_verifier", {k: x for k, x in v.items() if k != "anchored"}), \
                mock.patch.object(wake2, "verify", side_effect=lambda f, v=None: seen.append(f) or 0.0):
            seen.clear()
            wake2.scores(ALEXA)
        self.assertEqual(len(seen), 1)  # an older file: oWW's best window, as before

    def test_the_wake_log_keeps_numbers_and_codes_only(self):  # §12bd
        def log(body, key=None):
            c = http.client.HTTPConnection("127.0.0.1", self.srv.server_address[1], timeout=10)
            c.request("POST", bridge.WAKELOG_PATH, body, {"Content-Type": "application/json", "Authorization": "Bearer " + (key or self.secret)})
            r = c.getresponse(); r.read(); c.close()
            return r.status
        self.assertEqual(log(b'{"ev":"near","apm":0.52,"raw":0.1,"word":-41.5,"floor":null,"out":"sent","x":"Alexa che ore sono"}'), 200)
        self.assertEqual(log(b'{"ev":"wake"}', key="x" * 40), 401)
        self.assertEqual(log(b"[1, 2]"), 400)
        self.assertEqual(log(b"{" + b" " * 600 + b"}"), 400)
        (day,) = self.wake_files(".jsonl")
        self.assertTrue(day.startswith("wakelog-"))
        (line,) = [json.loads(l) for l in Path(self.tmp.name, "wake", day).read_text().splitlines()]
        self.assertEqual({k: line[k] for k in ("kind", "ev", "apm", "raw", "word", "floor", "out")},
                         {"kind": "wakelog", "ev": "near", "apm": 0.52, "raw": 0.1, "word": -41.5, "floor": None, "out": "sent"})
        self.assertNotIn("x", line)  # text is never kept
        self.assertEqual(os.stat(Path(self.tmp.name, "wake", day)).st_mode & 0o777, 0o600)

    def test_off_is_404(self):
        with mock.patch.dict(os.environ, {"WAKE2": "0"}):
            srv = bridge.make_server("127.0.0.1", 0, "m", Path(self.tmp.name), self.secret)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.srv = srv
        self.assertEqual(self.post(ALEXA)[0], 404)


class FakeStt:
    """A Wyoming STT on a free port that answers [text] to every clip (or nothing, [late] s later), and keeps what it got."""

    def __init__(self, text, late=0.0):
        import socket
        self.text, self.late, self.got = text, late, []
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.addr = "127.0.0.1:%d" % self.sock.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                c, _ = self.sock.accept()
            except OSError:
                return
            with c:
                f = c.makefile("rb")
                events = []
                while True:
                    h = json.loads(f.readline())
                    data = json.loads(f.read(h["data_length"]) or b"{}")
                    payload = f.read(h["payload_length"])
                    events.append((h["type"], data, payload))
                    if h["type"] == "audio-stop":
                        break
                self.got.append(events)
                time.sleep(self.late)
                body = json.dumps({"text": self.text}).encode()
                try:
                    c.sendall(json.dumps({"type": "transcript", "data_length": len(body), "payload_length": 0}).encode() + b"\n" + body)
                except OSError:
                    pass


class SaidAlexaTest(unittest.TestCase):
    """§12av: Parakeet's word as the second opinion after an openWakeWord no."""

    def test_yes_only_for_the_word_and_never_when_late_or_off(self):
        quiet = (np.frombuffer(ALEXA, np.int16) // 100).astype(np.int16).tobytes()
        yes = FakeStt("Alexa?")
        self.assertTrue(wake2.said_alexa(quiet, yes.addr, 1))
        (start, chunk, stop), = yes.got
        self.assertEqual((start[0], start[1]["wake2"], chunk[0], stop[0]), ("audio-start", True, "audio-chunk", "audio-stop"))
        tail = np.frombuffer(chunk[2], np.int16)
        self.assertEqual(len(tail), wake2.STT_TAIL)  # the last 1.6 s, peak-normalized
        self.assertGreater(np.abs(tail).max(), 20000)
        for text in ("Alessia, vieni", "ma che fai", "", "alexander"):
            self.assertFalse(wake2.said_alexa(quiet, FakeStt(text).addr, 1), text)
        self.assertFalse(wake2.said_alexa(quiet, FakeStt("Alexa", late=0.5).addr, 0.2))
        self.assertFalse(wake2.said_alexa(quiet, "127.0.0.1:1", 0.2))
        self.assertFalse(wake2.said_alexa(quiet, ""))

    def test_the_endpoint_asks_only_after_an_openwakeword_no(self):
        stt = FakeStt("Alexa.")
        with mock.patch.object(wake2, "STT", stt.addr), tempfile.TemporaryDirectory() as d, \
                mock.patch.dict(os.environ, {"CAPTURE": "1", "WAKE2": "1"}), mock.patch.object(capture, "DIR", d):
            srv = bridge.make_server("127.0.0.1", 0, "m", Path(d), "s" * 40)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                t = EndpointTest()
                t.srv, t.secret = srv, "s" * 40
                self.assertEqual(t.post(ALEXA)[1]["ok"], True)  # openWakeWord yes: Parakeet not asked
                self.assertEqual(len(stt.got), 0)
                self.assertEqual(t.post(NOISE)[1]["ok"], True)  # openWakeWord no, Parakeet "Alexa": yes
                self.assertEqual(len(stt.got), 1)
                with mock.patch.object(stt, "text", "che ore sono"):
                    self.assertEqual(t.post(NOISE)[1]["ok"], False)
                # §12az: under WAKE2_MIN_PEAK (a silent room blown up by the gain) no, and Parakeet not asked
                self.assertEqual(t.post(QUIET)[1], {"ok": False, "p": 0.0})
                self.assertEqual(len(stt.got), 2)
                for _ in range(50):
                    rows = [json.loads(l) for f in Path(d, "wake").glob("*.jsonl") for l in f.read_text().splitlines()]
                    if len(rows) == 4:
                        break
                    time.sleep(0.02)
                self.assertEqual(sorted(str(r["stt"]) for r in rows), ["False", "None", "None", "True"])
                self.assertEqual(sorted(r["word_peak"] for r in rows)[0], round(wake2.word_peak_db(QUIET), 1))
            finally:
                srv.shutdown()
                srv.server_close()


class SweepTest(unittest.TestCase):
    def test_wake_clips_go_after_7_days_like_the_turns(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "wake"))
            for name in ("old.wav", "wake/old.wav", "wake/new.wav"):
                Path(d, name).write_bytes(b"x")
            old = time.time() - 8 * 86400
            os.utime(os.path.join(d, "old.wav"), (old, old))
            os.utime(os.path.join(d, "wake", "old.wav"), (old, old))
            self.assertEqual(capture.sweep(directory=d, max_days=7, max_bytes=1 << 30), 2)
            self.assertEqual(os.listdir(os.path.join(d, "wake")), ["new.wav"])


if __name__ == "__main__":
    unittest.main()
