"""capture.py (write, off switch, retention) and the voice-capture-report script. No network."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import capture  # noqa: E402

_spec = importlib.util.spec_from_loader("vcr", importlib.machinery.SourceFileLoader("vcr", str(HERE.parent.parent / "cyberecho-server" / "voice-capture-report")))
vcr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vcr)

DAY = 86400


class CaptureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name
        for p in (mock.patch.dict(os.environ, {"CAPTURE": "1"}), mock.patch.object(capture, "DIR", self.d)):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def files(self, suffix=""):
        return sorted(f for f in os.listdir(self.d) if f.endswith(suffix))

    def test_a_turn_is_one_wav_and_one_line_each_side_with_private_modes(self):
        capture.stt(b"\x01\x00" * 8000, 16000, text="metti un timer", raw="Metti un timer.", parakeet="Metti un timer.", whisper=False, stt_s=0.31)
        capture.bridge(route="local", text_in="metti un timer", intent="start_timer", tools=["start_timer"], reply="Ok.")
        (day,) = self.files(".jsonl")
        stt, br = [json.loads(l) for l in (Path(self.d) / day).read_text().splitlines()]
        self.assertEqual((stt["kind"], stt["text"], stt["audio_s"], stt["whisper"]), ("stt", "metti un timer", 0.5, False))
        self.assertEqual((br["kind"], br["route"], br["tools"], br["reply"]), ("bridge", "local", ["start_timer"], "Ok."))
        self.assertEqual(self.files(".wav"), [stt["wav"]])
        for f in os.listdir(self.d):
            self.assertEqual(os.stat(os.path.join(self.d, f)).st_mode & 0o777, 0o600, f)

    def test_other_rates_are_saved_at_16_khz(self):
        import wave
        capture.stt(b"\x01\x00" * 48000, 48000, text="x")
        with wave.open(os.path.join(self.d, self.files(".wav")[0])) as w:
            self.assertEqual((w.getframerate(), w.getnframes()), (16000, 16000))

    def test_off_means_nothing_is_written_and_a_broken_dir_never_raises(self):
        for env in ({"CAPTURE": "0"}, {"CAPTURE": ""}):
            with mock.patch.dict(os.environ, env):
                capture.stt(b"\0\0", 16000, text="x"), capture.bridge(route="gpt")
        self.assertEqual(os.listdir(self.d), [])
        with mock.patch.object(capture, "DIR", self.d + "/missing"):
            capture.stt(b"\0\0", 16000, text="x"), capture.bridge(route="gpt")  # off: the directory is not there
        os.chmod(self.d, 0o500)
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                capture.bridge(route="gpt")  # unwritable: logged by type, not raised (skipped when root can still write)
        finally:
            os.chmod(self.d, 0o700)

    def test_a_week_and_2_gb(self):
        now = time.time()
        for name, age in (("old.wav", 8 * DAY), ("turns-old.jsonl", 7.5 * DAY), ("new.wav", 6 * DAY), ("today.jsonl", 0)):
            p = os.path.join(self.d, name)
            Path(p).write_bytes(b"x" * 1000)
            os.utime(p, (now - age,) * 2)
        self.assertEqual(capture.sweep(now), 2)
        self.assertEqual(self.files(), ["new.wav", "today.jsonl"])
        # over the size cap, the oldest go first, whatever their age
        self.assertEqual(capture.sweep(now, max_bytes=1500), 1)
        self.assertEqual(self.files(), ["today.jsonl"])
        self.assertEqual(capture.sweep(now, max_bytes=0), 1)
        self.assertEqual(self.files(), [])

    def test_the_default_cap_is_2_gb_and_7_days(self):
        self.assertEqual((capture.MAX_BYTES, capture.MAX_DAYS), (2_000_000_000, 7))

    def test_writing_sweeps_at_most_once_an_hour(self):
        old = os.path.join(self.d, "old.wav")
        Path(old).write_bytes(b"x")
        os.utime(old, (time.time() - 9 * DAY,) * 2)
        with mock.patch.object(capture, "_last_sweep", 0.0):
            capture.bridge(route="gpt")
            self.assertFalse(os.path.exists(old))
            Path(old).write_bytes(b"x")
            os.utime(old, (time.time() - 9 * DAY,) * 2)
            capture.bridge(route="gpt")
            self.assertTrue(os.path.exists(old))  # within the hour: no scan


class ReportTest(unittest.TestCase):
    def rows(self):
        t = 1_700_000_000.0
        s = lambda i, dt, text, **k: {"kind": "stt", "id": f"s{i}", "ts": t + dt, "t": f"T{i}", "wav": f"s{i}.wav", "text": text, "whisper": False, "stt_s": 0.4} | k
        b = lambda dt, text, route, tools=(), **k: {"kind": "bridge", "id": f"b{dt}", "ts": t + dt + 1, "text_in": text, "route": route, "tools": list(tools), "reply": "r"} | k
        return [s(1, 0, "Metti un timer di 5 minuti."), b(0, "metti un timer di 5 minuti", "local", ["start_timer"]),
                s(2, 30, ""), s(3, 60, "Que ahora es", whisper=True, parakeet="Que ahora es"), b(60, "Que ahora es", "gpt"),
                s(4, 90, "accendi il ventilatore"), b(90, "accendi il ventilatore", "gpt"),
                s(5, 120, "Chi ha scritto la Divina Commedia?"), b(120, "Chi ha scritto la Divina Commedia?", "gpt"),
                s(6, 150, "я"), s(7, 180, "sì"), b(180, "sì", "local", ["x"]),
                s(8, 210, "Chi ha scritto la Divina Commedia?"), b(210, "chi ha scritto la divina commedia", "search")], t

    def test_counts_and_suspicious_transcripts(self):
        rows, t = self.rows()
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "turns-20231114.jsonl"), "w") as f:
                f.write("".join(json.dumps(r) + "\n" for r in rows) + '{"kind": "stt", "ts": ')  # half-written last line
            out = vcr.report(d, 7, now=t + 300)
        self.assertIn("turns (STT)          8", out)
        self.assertIn("empty transcripts    1", out)
        self.assertIn("Whisper fallbacks    1", out)
        self.assertIn("local 2, search 1, gpt 3", out)
        self.assertIn("Suspicious (4):", out)
        self.assertIn("[non-Italian: ahora es que;", out)  # Spanish heard for Italian
        self.assertIn("[command-like, went to GPT]  'accendi il ventilatore'", out)
        self.assertIn("[empty]", out)
        self.assertIn("non-Italian: я]", out)
        self.assertNotIn("Divina", out)  # a normal question to GPT, a known short word and a local command are not flagged
        self.assertNotIn("'sì'", out)

    def test_each_bridge_line_joins_the_nearest_earlier_stt_once(self):
        rows, _ = self.rows()
        pairs = dict((s["id"], b and b["route"]) for s, b in vcr.join(rows))
        self.assertEqual((pairs["s1"], pairs["s2"], pairs["s5"], pairs["s8"]), ("local", None, "gpt", "search"))  # the 2 equal questions: one each

    def test_old_turns_are_left_out(self):
        rows, t = self.rows()
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "turns-20231114.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            self.assertIn("turns (STT)          0", vcr.report(d, 7, now=t + 8 * DAY))


if __name__ == "__main__":
    unittest.main()
