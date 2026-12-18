"""voice.py against a client that frames events the way TECHO5's wyoming.go does. No network."""

import asyncio
import base64
import json
import os
import tempfile
import time
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import aiohttp

import capture
import voice


def tframe(typ, data=None, payload=b""):  # wyoming.go send(): data always after the header
    body = json.dumps(data).encode() if data is not None else b""
    return json.dumps({"type": typ, "data_length": len(body), "payload_length": len(payload)}).encode() + b"\n" + body + payload


# 0.05 s of 440 Hz, 24 kHz mono 48 kbps mp3 like Microsoft's (ffmpeg sine | lame -t -b 48 -m m), 720 bytes
TONE = base64.b64decode(
    "//NkxAAccI5oF1kYADqSbhcsuWWzLLmCCAg0r03DKQOek66TnlOF02UzNFLXrrd9yH8fx2H8fyMSywLDgYGBgYtw8CAIAg6XP8EHQxy/hjgN+kMc"
    "Bv0hjl38MdPu6ZcHw+CAIAgCADB8HwfD4IAhpb3dP8oAwfB8H4ABAENYfYAYOiEYiitMswuMLMi22PWk//NkxBEfcgJYA52YADDAxFT4keDEFEj3"
    "pETPUlDE0RCILXzKwXeQDBUDk0DZFJ24WTA2yBsCD9f8MshgEY4SkILf+OSLlFakOHOGW//JkipASkRYixj//l0mTIvF4xLpdS///LxeMS6XVF5I"
    "ShL/8Girmf///rsXPFUCQBQBABBhAigAbC6wi4z8CAOYXhuY//NkxBYg8dpZN52YANSFnsbHGSKAHnz+mQyAnn8tEQiNuPBG/BigDxgiBqr8BgIH"
    "GIWl2/A6lD9gxgKQ/8NUEgF1A/jJ//itxZbiPx0Ds//xzCcWRAplci///59A3MDQuMa/08Ph8yGDj///Pn3HDj3jv/ZZ/vxpe9GlAZqS7/huKQqY"
    "LLY4pkXCAIDGw0TO//NkxBUimSKAX9gYAdk8XOTzMFH2Qw01prLkw7ZrSqNS61sBAQExqAgQE2oCAiV1CgICuwEAiV2Zm9mZjqhQpsFBegoLwKFc"
    "ChuQUNxBRuIKbBBRUIKNhBR0YKeCgrwUFcEgrgoK8KCvBgrwUV0FFcCRXAo7gUd0GOxBXYgrsgl2QUpMQU1FNC4wqqqqqqqq//NkxA0AAANIAAAA"
    "AKqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq"
    "qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqq")


class FakeMicrosoft:
    """Microsoft's end of the shared socket, frames as measured: text "headers\r\n\r\nbody"; binary 2-byte
    header length, headers, audio. By default it answers each SSML with "audio <text>" then turn.end."""

    def __init__(self, answer=True):
        self.inbox, self.sent, self.asked, self.closed = asyncio.Queue(), [], {}, False
        self.on_ask = self.answer if answer else (lambda rid: None)

    async def send_str(self, s):
        if self.closed:
            raise ConnectionResetError("Cannot write to closing transport")
        self.sent.append(s)
        rid = s.split("X-RequestId:", 1)[1].split("\r\n", 1)[0]
        text = s.split("<prosody", 1)[1].split(">", 1)[1].split("<", 1)[0]
        self.asked[text] = rid
        self.on_ask(rid)

    def answer(self, rid):
        text = next(t for t, r in self.asked.items() if r == rid)
        self.audio(rid, b"audio " + text.encode()), self.text(rid, "turn.end")

    async def receive(self):
        return await self.inbox.get()

    def text(self, rid, path):
        self.inbox.put_nowait(SimpleNamespace(type=aiohttp.WSMsgType.TEXT, data=f"X-RequestId:{rid}\r\nPath:{path}\r\n\r\n{{}}"))

    def audio(self, rid, data):
        h = f"X-RequestId:{rid}\r\nContent-Type:audio/mpeg\r\nPath:audio\r\n".encode()
        self.inbox.put_nowait(SimpleNamespace(type=aiohttp.WSMsgType.BINARY, data=len(h).to_bytes(2, "big") + h + data))

    def close_now(self):
        self.inbox.put_nowait(SimpleNamespace(type=aiohttp.WSMsgType.CLOSED, data=None))

    async def close(self):
        self.closed = True


class VoiceTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        voice._warm = voice._opening = None
        voice._made.clear(), voice._ahead.clear()
        p = mock.patch.object(voice, "_ws_open", side_effect=OSError("no network in tests"))  # handle_stt prewarms
        p.start()
        self.addCleanup(p.stop)
        self.stt = await asyncio.start_server(voice.handle_stt, "127.0.0.1", 0)
        self.tts = await asyncio.start_server(voice.handle_tts, "127.0.0.1", 0)

    async def asyncTearDown(self):
        for s in (self.stt, self.tts):
            s.close()
            await s.wait_closed()

    async def talk(self, srv, *events):
        r, w = await asyncio.open_connection(*srv.sockets[0].getsockname()[:2])
        w.write(b"".join(events))
        await w.drain()
        out = []
        # Like wyoming.go: read until the event that ends the exchange, or until the server hangs up.
        while (ev := await asyncio.wait_for(voice.read_event(r), 5)) is not None:
            out.append(ev)
            if ev[0] in ("info", "transcript", "error", "audio-stop"):
                break
        w.close()
        await w.wait_closed()
        return out

    async def test_describe_lists_diego_in_italian(self):
        (typ, data, _), = await self.talk(self.tts, tframe("describe"))
        self.assertEqual(typ, "info")
        self.assertEqual(data["tts"][0]["voices"][0]["name"], voice.VOICE_NAME)
        self.assertEqual(data["tts"][0]["voices"][0]["languages"], ["it_IT"])

    async def test_transcribe_round_trip(self):
        mic = {"rate": 16000, "width": 2, "channels": 1}
        with mock.patch.object(voice, "transcribe_pcm", return_value="metti un timer") as t:
            out = await self.talk(self.stt, tframe("transcribe", {"language": "it"}), tframe("audio-start", mic),
                                  tframe("audio-chunk", mic, b"\x01\x00" * 800), tframe("audio-chunk", mic, b"\x02\x00" * 800),
                                  tframe("audio-stop"))
        self.assertEqual(out, [("transcript", {"text": "metti un timer"}, b"")])
        self.assertEqual(t.call_args.args, (b"\x01\x00" * 800 + b"\x02\x00" * 800, 16000, {}))

    async def test_a_wake2_check_is_transcribed_but_never_kept(self):
        mic = {"rate": 16000, "width": 2, "channels": 1}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CAPTURE": "1"}), mock.patch.object(capture, "DIR", d), \
                mock.patch.object(voice, "transcribe_pcm", return_value="Alexa."):
            out = await self.talk(self.stt, tframe("audio-start", mic | {"wake2": True}), tframe("audio-chunk", mic, b"\x01\x00" * 1600),
                                  tframe("audio-stop"))
            await asyncio.sleep(0.2)
            self.assertEqual(out, [("transcript", {"text": "Alexa"}, b"")])
            self.assertEqual(os.listdir(d), [])

    async def test_capture_keeps_the_audio_and_what_the_recogniser_did(self):
        def fake(pcm, rate, info):
            info.update(parakeet="1 minuti", whisper=True)
            return "dieci minuti [Musica]"
        mic = {"rate": 16000, "width": 2, "channels": 1}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CAPTURE": "1"}), mock.patch.object(capture, "DIR", d), \
                mock.patch.object(voice, "transcribe_pcm", side_effect=fake):
            await self.talk(self.stt, tframe("audio-start", mic), tframe("audio-chunk", mic, b"\x01\x00" * 1600), tframe("audio-stop"))
            await asyncio.sleep(0.2)  # the write runs in a thread, after the transcript is sent
            (day,) = [f for f in os.listdir(d) if f.endswith(".jsonl")]
            (rec,) = [json.loads(line) for line in Path(d, day).read_text().splitlines()]
            self.assertEqual((rec["kind"], rec["text"], rec["raw"], rec["parakeet"], rec["whisper"], rec["rate"], rec["audio_s"]),
                             ("stt", "dieci minuti", "dieci minuti [Musica]", "1 minuti", True, 16000, 0.1))
            with wave.open(os.path.join(d, rec["wav"])) as w:
                self.assertEqual((w.getframerate(), w.getnchannels(), w.getnframes()), (16000, 1, 1600))
            self.assertEqual(oct(os.stat(os.path.join(d, rec["wav"])).st_mode & 0o777), "0o600")
        with mock.patch.dict(os.environ, {"CAPTURE": "0"}), mock.patch.object(capture, "DIR", "/nonexistent"), \
                mock.patch.object(voice, "transcribe_pcm", return_value="x"):
            out = await self.talk(self.stt, tframe("audio-start", mic), tframe("audio-chunk", mic, b"\x01\x00" * 16), tframe("audio-stop"))
            self.assertEqual(out[0][0], "transcript")  # off, or failing: the turn is unaffected

    async def test_rates_odd_bytes_and_a_rate_aware_limit(self):
        async def stt(rate, n, odd=False):
            with mock.patch.object(voice, "transcribe_pcm", return_value="ok") as t:
                out = await self.talk(self.stt, tframe("audio-start", {"rate": rate, "width": 2, "channels": 1})
                                      + tframe("audio-chunk", {"rate": rate}, b"\x01\x00" * n + (b"\x02" if odd else b""))
                                      + tframe("audio-stop"))
            return out[0], t.call_args
        (typ, data, _), args = await stt(48000, 48000 * 20)  # 20 s at 48 kHz is under 30 s
        self.assertEqual((typ, data["text"], args[0][1], len(args[0][0])), ("transcript", "ok", 48000, 48000 * 20 * 2))
        (typ, data, _), _ = await stt(8000, 8000 * 31)       # 31 s at 8 kHz is not
        self.assertEqual((typ, data["text"]), ("error", "audio too long"))
        (typ, _, _), args = await stt(16000, 100, odd=True)  # a stray byte: whole samples only, never a crash
        self.assertEqual((typ, len(args[0][0])), ("transcript", 200))
        for rate in (-1, 4000, 96000):  # 0 or none is 16 kHz
            out = await self.talk(self.stt, tframe("audio-start", {"rate": rate, "width": 2, "channels": 1}))
            self.assertEqual(out[0][0], "error", rate)
        out = await self.talk(self.stt, tframe("audio-start", {"rate": 16000, "width": 2, "channels": 2}))
        self.assertEqual(out[0][0], "error")

    async def test_an_abandoned_turn_is_not_kept_and_a_wake2_probe_does_not_prewarm(self):
        mic = {"rate": 16000, "width": 2, "channels": 1}
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {"CAPTURE": "1"}), mock.patch.object(capture, "DIR", d), \
                mock.patch.object(voice, "prewarm") as pw, \
                mock.patch.object(voice, "transcribe_pcm", side_effect=lambda *a: time.sleep(0.3) or "") as t:
            r, w = await asyncio.open_connection(*self.stt.sockets[0].getsockname()[:2])
            w.write(tframe("audio-start", mic) + tframe("audio-chunk", mic, b"\x01\x00" * 1600) + tframe("audio-stop"))
            await w.drain()
            await asyncio.sleep(0.1)
            w.close()  # EarlyStt: the app closes while the answer is still being made
            await asyncio.sleep(0.5)
            self.assertEqual((os.listdir(d), t.call_count, pw.call_count), ([], 1, 1))
            await self.talk(self.stt, tframe("audio-start", mic | {"wake2": True}), tframe("audio-stop"))
            self.assertEqual(pw.call_count, 1)

    async def test_empty_audio_is_an_empty_transcript(self):
        with mock.patch.object(voice, "transcribe_pcm", return_value="") as t:
            out = await self.talk(self.stt, tframe("audio-start", {"rate": 16000, "width": 2, "channels": 1}) + tframe("audio-stop"))
        self.assertEqual((out[0][0], out[0][1]["text"], t.call_args[0][0]), ("transcript", "", b""))

    def test_fixed_replies_outlive_a_day_of_clock_phrases(self):
        voice._made.clear()
        done = lambda pcm: SimpleNamespace(cancelled=lambda: False, exception=lambda: None, result=lambda: pcm)
        voice._keep("Ok.", done((b"ok", 24000)))
        for h in range(24):
            for m in range(0, 60, 2):
                voice._keep(f"Sono le {h} e {m}.", done((b"t", 24000)))
        self.assertEqual(voice._made["Ok."], (b"ok", 24000))
        self.assertLessEqual(len(voice._made), voice.MADE_MAX + len(voice._PINNED))
        self.assertIn("Sono le 23 e 58.", voice._made)
        self.assertNotIn("Sono le 0 e 0.", voice._made)
        voice._made.clear()

    async def test_too_much_audio_is_refused(self):
        mic = {"rate": 16000, "width": 2, "channels": 1}
        with mock.patch.object(voice, "MAX_SECONDS", 100 / 32000):
            out = await self.talk(self.stt, tframe("audio-start", mic), tframe("audio-chunk", mic, b"\0" * 200))
        self.assertEqual(out[0][0], "error")

    async def test_whisper_down_is_an_error_event(self):
        with mock.patch.object(voice, "transcribe_pcm", side_effect=ConnectionRefusedError):
            out = await self.talk(self.stt, tframe("audio-start", {"rate": 16000, "width": 2, "channels": 1}),
                                  tframe("audio-stop"))
        self.assertEqual(out[0][0], "error")

    async def synth(self):
        return await self.synth_text("Ciao")

    async def synth_text(self, text):
        out = await self.talk(self.tts, tframe("synthesize", {"text": text, "voice": {"name": voice.VOICE_NAME}}))
        types = [e[0] for e in out]
        self.assertEqual((types[0], types[-1]), ("audio-start", "audio-stop"))
        return out[0][1], b"".join(e[2] for e in out if e[0] == "audio-chunk")

    async def test_diego_speaks(self):
        async def edge(text):
            return b"\x05\x00" * 10000, 24000  # "Ciao": one piece
        with mock.patch.object(voice, "edge_pcm", edge), mock.patch.object(voice, "piper_pcm", side_effect=AssertionError):
            fmt, pcm = await self.synth()
        self.assertEqual((fmt, pcm), ({"rate": 24000, "width": 2, "channels": 1}, b"\x05\x00" * 10000))

    async def test_piper_answers_when_microsoft_fails_or_stalls(self):
        async def broken(text):
            raise OSError("blocked")

        async def stalled(text):
            await asyncio.sleep(10)

        for edge in (broken, stalled):
            with mock.patch.object(voice, "edge_pcm", edge), mock.patch.object(voice, "EDGE_TOTAL", 0.2), \
                    mock.patch.object(voice, "piper_pcm", return_value=(b"\x07\x00" * 50, 22050)):
                fmt, pcm = await self.synth()
            self.assertEqual((fmt["rate"], pcm), (22050, b"\x07\x00" * 50))

    async def test_edge_first_audio_must_be_quick_but_the_rest_may_take_longer(self):
        import sys, types

        def fake(delays):
            class Communicate:
                def __init__(self, text, voice):
                    pass

                async def stream(self):
                    for d in delays:
                        await asyncio.sleep(d)
                        yield {"type": "audio", "data": b"mp3"}
            return types.SimpleNamespace(Communicate=Communicate)

        with mock.patch.object(voice, "EDGE_TIMEOUT", 0.2):
            with mock.patch.dict(sys.modules, {"edge_tts": fake([0.5])}):
                with self.assertRaises(TimeoutError):  # slow first audio
                    await voice.edge_mp3("x")
            with mock.patch.dict(sys.modules, {"edge_tts": fake([0.05, 0.3, 0.3])}):
                self.assertEqual(await voice.edge_mp3("x"), b"mp3" * 3)  # 0.65 s in all, past 0.2: read to the end

    async def test_shared_socket_carries_pieces_at_once_told_apart_by_request_id(self):
        ws = FakeMicrosoft(answer=False)  # the test plays Microsoft's frames
        with mock.patch.object(voice, "_ws_open", return_value=(ws, ws)) as opened:
            tasks = [asyncio.ensure_future(voice.warm_mp3(t)) for t in ("uno", "due", "tre")]
            while len(ws.asked) < 3:
                await asyncio.sleep(0)
            a, b, c = (ws.asked[t] for t in ("uno", "due", "tre"))
            ws.audio(c, b"C1"), ws.audio(a, b"A1"), ws.text("someone-else", "turn.end"), ws.audio(b, b"B1")
            ws.text(b, "turn.end"), ws.audio(a, b"A2"), ws.text(c, "audio.metadata")
            await asyncio.sleep(0.01)
            self.assertEqual([t.done() for t in tasks], [False, True, False])  # done at its own turn.end only
            ws.text(a, "turn.end"), ws.audio(c, b"C2"), ws.text(c, "turn.end")
            self.assertEqual(await asyncio.gather(*tasks), [b"A1A2", b"B1", b"C1C2"])
        self.assertEqual(opened.await_count, 1)

    async def test_dead_or_idle_socket_is_replaced_and_the_request_goes_again(self):
        stale, dropped, good = FakeMicrosoft(), FakeMicrosoft(answer=False), [FakeMicrosoft() for _ in range(3)]
        stale.closed = True                       # send fails: ConnectionResetError
        dropped.on_ask = lambda rid: dropped.close_now()  # Microsoft hangs up mid-request
        socks = [stale, good[0], dropped, good[1], good[2]]
        with mock.patch.object(voice, "_ws_open", side_effect=[(s, s) for s in socks]) as opened:
            self.assertEqual(await voice.warm_mp3("uno"), b"audio uno")
            voice._warm.close()                   # next one: dropped
            self.assertEqual(await voice.warm_mp3("due"), b"audio due")
            first = voice._warm
            first.used -= voice.WARM_IDLE + 1     # idle long enough for Microsoft to have dropped it
            self.assertEqual(await voice.warm_mp3("tre"), b"audio tre")
            self.assertIsNot(voice._warm, first)
            self.assertTrue(first.closed)
        self.assertEqual(opened.await_count, 5)

    async def test_no_first_audio_in_time_is_piper_other_failures_are_edge_tts_own_socket(self):
        slow = FakeMicrosoft(answer=False)  # first audio at once, the rest past EDGE_TIMEOUT: read to the end
        slow.on_ask = lambda rid: (slow.audio(rid, b"A"), asyncio.get_running_loop().call_later(0.2, slow.text, rid, "turn.end"))
        with mock.patch.object(voice, "_ws_open", return_value=(slow, slow)), mock.patch.object(voice, "EDGE_TIMEOUT", 0.1):
            self.assertEqual(await voice.warm_mp3("x"), b"A")
        voice._warm = voice._opening = None
        silent = FakeMicrosoft(answer=False)
        with mock.patch.object(voice, "_ws_open", return_value=(silent, silent)), \
                mock.patch.object(voice, "EDGE_TIMEOUT", 0.1), \
                mock.patch.object(voice, "edge_mp3", side_effect=AssertionError("Piper, not a second wait")), \
                mock.patch.object(voice, "piper_pcm", return_value=(b"\x07\x00", 22050)):
            self.assertEqual(await voice.synthesize("Ciao"), (b"\x07\x00", 22050))
        voice._warm = voice._opening = None
        with mock.patch.object(voice, "edge_mp3", return_value=TONE) as own:  # _ws_open fails (asyncSetUp)
            pcm, rate = await voice.synthesize("Ciao")
        own.assert_awaited_once_with("Ciao")
        self.assertEqual((len(pcm), rate), (5760, 24000))

    async def test_mp3_is_decoded_by_miniaudio(self):
        with mock.patch.object(voice, "warm_mp3", return_value=TONE):
            pcm, rate = await voice.edge_pcm("x")
        self.assertEqual((len(pcm), rate), (5760, 24000))  # 0.06 s, as ffmpeg decodes it too
        self.assertGreater(max(abs(s) for s in memoryview(pcm).cast("h")), 3000)  # the tone, not silence

    def test_numbers_are_said_the_way_the_voices_read_well(self):
        for shown, heard in (("La partita è alle 20:30.", "La partita è alle 20 e 30."), ("Dalle 8:30 alle 21:00.", "Dalle 8 e 30 alle 21."),
                             ("Sono le 22:05.", "Sono le 22 e 5."), ("Il 12/11 c'è il mercato.", "Il 12 novembre c'è il mercato."),
                             ("Fino al 3/4, poi chiude.", "Fino al 3 aprile, poi chiude."), ("È nato il 15/9/1919.", "È nato il 15/9/1919."),
                             ("Aggiungi 1/2 tazza.", "Aggiungi 1/2 tazza."), ("il 32/13", "il 32/13"), ("Fuori 17 °C.", "Fuori 17 gradi."),
                             ("Fuori 17°.", "Fuori 17°."), ("Il 1° gennaio.", "Il primo gennaio."), ("Servono 3,5 kg.", "Servono 3,5 chili."), ("1 kg e 11 kg", "1 chilo e 11 chili"),
                             ("Nel 1960.", "Nel 1960."), ("Il 45% costa 2,49 €.", "Il 45% costa 2,49 €."), ("Alle 20.30.", "Alle 20.30.")):
            self.assertEqual(voice.spoken(shown), heard)

    def test_pieces(self):
        self.assertEqual(voice.pieces("Ciao."), ["Ciao."])
        long = "Rosola cipolla, carota e sedano tritati con olio. Aggiungi la carne e falla dorare bene. Sfuma con vino. Unisci il pomodoro e cuoci per due ore. Alla fine regola di sale."
        got = voice.pieces(long)
        self.assertLessEqual(len(got), 4)
        self.assertEqual(" ".join(got), long)
        self.assertTrue(all(len(p) >= 20 for p in got))
        one_long = ("La teoria delle code studia l'attesa quando persone o richieste arrivano per un servizio, come clienti "
                    "alla cassa, chiamate a un centralino o pacchetti in una rete, e stima tempi e code.")
        got = voice.pieces(one_long)
        self.assertGreater(len(got), 1)  # a long sentence is cut at its commas
        self.assertEqual(" ".join(got), one_long)

    async def test_long_answer_is_spoken_in_parallel_pieces_in_order(self):
        async def edge(text):
            await asyncio.sleep(0.2)
            return text.encode()[:2].ljust(2, b"x"), 24000
        with mock.patch.object(voice, "edge_pcm", edge):
            t = asyncio.get_running_loop().time()
            pcm, rate = await voice.synthesize("Prima frase abbastanza lunga da stare da sola, con qualche parola in più qui. Seconda frase anche lei lunga abbastanza da stare per conto suo. Terza.")
            self.assertLess(asyncio.get_running_loop().time() - t, 0.35)  # parallel, not 3 x 0.2 s
        self.assertTrue(pcm.startswith(b"Pr") and b"Se" in pcm)

    async def test_first_piece_is_sent_while_the_rest_is_still_being_made(self):
        async def edge(text):
            await asyncio.sleep(0.05 if text.startswith("Prima") else 0.6)
            return text.encode()[:2], 24000
        text = "Prima frase abbastanza lunga da stare da sola, con qualche parola. Seconda frase anche lei lunga abbastanza da sola."
        with mock.patch.object(voice, "edge_pcm", edge):
            r, w = await asyncio.open_connection(*self.tts.sockets[0].getsockname()[:2])
            w.write(tframe("synthesize", {"text": text}))
            t = asyncio.get_running_loop().time()
            got = []
            while (ev := await asyncio.wait_for(voice.read_event(r), 5))[0] != "audio-stop":
                got.append((ev[0], ev[2], asyncio.get_running_loop().time() - t))
            w.close()
        first = next(g for g in got if g[0] == "audio-chunk")
        self.assertEqual(first[1], b"Pr")
        self.assertLess(first[2], 0.4)  # did not wait for the slow second piece
        self.assertTrue(b"".join(g[1] for g in got).endswith(b"Se"))

    async def test_short_pieces_are_kept_and_fixed_replies_made_at_start(self):
        calls = []

        async def edge(text):
            calls.append(text)
            return b"\x01\x00", 24000
        with mock.patch.object(voice, "edge_pcm", edge), mock.patch.object(voice, "FIXED", ["Ecco le ricette."]):
            await voice.make_fixed()
            self.assertEqual(await voice.synthesize("Ecco le ricette."), (b"\x01\x00", 24000))
            await voice.synthesize("Ok.")
            await voice.synthesize("Ok.")
        self.assertEqual(calls, ["Ecco le ricette.", "Ok."])  # each made once

    async def test_a_fixed_piece_loses_microsofts_trailing_silence_and_others_keep_it(self):
        voiced, tail = b"\x00\x10" * 12000, b"\x00\x00" * 21360  # 0.5 s of speech, Edge's 0.89 s of zeros

        async def edge(text):
            return voiced + tail, 24000
        voice._made.clear()
        with mock.patch.object(voice, "edge_pcm", edge), mock.patch.object(voice, "FIXED", ["Vediamo subito."]):
            await voice.make_fixed()  # at start-up, as in production
            self.assertEqual(len((await voice.synthesize("Vediamo subito."))[0]), len(voiced) + 2 * 3600)  # + 0.15 s
            self.assertEqual(len((await voice.synthesize("Questa frase non è fissa."))[0]), len(voiced + tail))
        with self.assertLogs("voice", "WARNING"):  # giro 3: a trim that fails keeps the piece whole, never uncached
            self.assertEqual(voice._trimmed(b"\x01\x02\x03", 24000), b"\x01\x02\x03")  # odd length: numpy refuses it

    async def test_a_later_piece_failing_is_said_by_piper_at_diegos_rate(self):
        async def edge(text):
            if text.startswith("Seconda"):
                raise OSError("blocked")
            return b"\x05\x00" * 4, 24000
        text = "Prima frase abbastanza lunga da stare da sola, con qualche parola. Seconda frase anche lei lunga abbastanza da sola."
        with mock.patch.object(voice, "edge_pcm", edge), \
                mock.patch.object(voice, "piper_pcm", return_value=(b"\x10\x00" * 2205, 22050)) as piper:
            pcm, rate = await voice.synthesize(text)
        piper.assert_called_once_with("Seconda frase anche lei lunga abbastanza da sola.")
        self.assertEqual(rate, 24000)
        self.assertEqual(len(pcm), 8 + len(voice.GAP) + 4800)  # 0.1 s of Piper resampled to 24 kHz

    def test_made_up_words_are_dropped(self):
        for noise in ("[Musica]", "(musica)", " [MUSICA] ", "Sottotitoli creati dalla comunità Amara.org", "...", "*applausi*"):
            self.assertEqual(voice.clean_transcript(noise), "", noise)
        self.assertEqual(voice.clean_transcript("che tempo fa domani? [Musica]"), "che tempo fa domani")
        self.assertEqual(voice.clean_transcript("Metti un timer di 10 minuti."), "Metti un timer di 10 minuti")

    async def test_prefetched_answer_is_not_made_twice(self):
        calls = []

        async def edge(text):
            calls.append(text)
            await asyncio.sleep(0.2)
            return b"\x01\x00", 24000
        voice._ahead.clear()
        with mock.patch.object(voice, "edge_pcm", edge):
            await self.talk(self.tts, tframe("cyberecho-prefetch", {"text": "Domani a Senigallia piove \u2014 porta l\u2019ombrello."}))
            await asyncio.sleep(0.15)  # the device asks ~0.8 s later; here 0.15
            t = asyncio.get_running_loop().time()
            fmt, pcm = await self.synth_text("Domani a Senigallia piove, porta l'ombrello.")  # as TECHO5 tidied it
            waited = asyncio.get_running_loop().time() - t
        self.assertEqual(len(calls), 1)      # made once
        self.assertLess(waited, 0.15)        # already under way when asked
        self.assertEqual(voice._ahead, {})

    async def test_prefetch_only_from_this_host(self):
        w = lambda peer, here: SimpleNamespace(get_extra_info={"peername": peer, "sockname": here}.get)
        self.assertTrue(voice._same_host(w(("127.0.0.1", 5), ("127.0.0.1", 10200))))       # bridge via 0.0.0.0
        self.assertTrue(voice._same_host(w(("192.168.1.70", 5), ("192.168.1.70", 10200))))  # bridge via BIND ip
        self.assertFalse(voice._same_host(w(("192.168.1.50", 5), ("192.168.1.70", 10200))))  # someone on the LAN
        self.assertFalse(voice._same_host(w(None, None)))
        with mock.patch.object(voice, "_same_host", return_value=False), mock.patch.object(voice, "prefetch") as pf:
            await self.talk(self.tts, tframe("cyberecho-prefetch", {"text": "Ciao"}))
        pf.assert_not_called()

    def test_parakeet_first_whisper_when_missing_failing_or_odd(self):
        class Rec:
            def __init__(self, text=None, boom=False):
                self.text, self.boom = text, boom

            def recognize(self, samples, sample_rate):  # the lead-in's own words come before the cut, the user's after
                if self.boom:
                    raise RuntimeError("x")
                return type("R", (), {"tokens": [" Allora", ".", self.text or ""], "timestamps": [0.0, 0.4, 0.9]})
        pcm = b"\x00\x00" * 1600
        with mock.patch.object(voice, "whisper_pcm", return_value="da whisper"):
            for rec, want in ((None, "da whisper"), (Rec("Che tempo fa domani?"), "Che tempo fa domani?"),
                              (Rec(boom=True), "da whisper"), (Rec("Metti un timer di 1 minuti."), "da whisper"),
                              (Rec("Metti un timer di 1 minuto."), "Metti un timer di 1 minuto."),
                              (Rec("Спени кучи."), "da whisper"), (Rec("Perché è già lì?"), "Perché è già lì?")):
                info = {}
                with mock.patch.object(voice, "_parakeet", rec), mock.patch.object(voice, "_lead_in", [0.0] * 8000):
                    self.assertEqual(voice.transcribe_pcm(pcm, 16000, info), want)
                self.assertEqual(info.get("whisper", False), want == "da whisper")
                self.assertEqual("parakeet" in info, rec is not None and not rec.boom)

    def test_an_empty_text_on_a_loud_clip_is_tried_once_more(self):
        seen = []

        class Rec:
            def recognize(self, samples, sample_rate):
                seen.append(len(samples))
                return type("R", (), {"tokens": [" sì" if len(seen) > 1 else ""], "timestamps": [9.0]})
        loud, quiet = b"\x00\x40" * 16000, b"\x10\x00" * 16000  # 0.5 of full scale; -66 dBFS
        with mock.patch.object(voice, "_parakeet", Rec()), mock.patch.object(voice, "_lead_in", [0.0] * 8000):
            self.assertEqual(voice.transcribe_pcm(loud, 16000), "sì")
            self.assertEqual(len(seen), 2)
            seen.clear()
            self.assertEqual(voice.transcribe_pcm(quiet, 16000), "")  # nothing there: no second try
            self.assertEqual(len(seen), 1)

    def test_a_broken_parakeet_leaves_whisper(self):
        with mock.patch.object(voice, "_parakeet", None), mock.patch.object(voice.os.path, "exists", return_value=True), \
                mock.patch.object(voice.wave, "open", side_effect=OSError("broken")):
            self.assertIsNone(voice.load_parakeet())

    def test_a_short_take_gets_more_silence_after_it(self):
        seen = []

        class Rec:
            def recognize(self, samples, sample_rate):
                seen.append(len(samples))
                return type("R", (), {"tokens": [" sì"], "timestamps": [9.0]})
        with mock.patch.object(voice, "_parakeet", Rec()), mock.patch.object(voice, "_lead_in", [0.0] * 8000):
            for seconds in (1, 3):
                voice.transcribe_pcm(b"\x00\x00" * 16000 * seconds, 16000)
        lead = 8000 + int(16000 * voice.LEAD_GAP)
        self.assertEqual(seen, [lead + 16000 + 8000, lead + 48000])  # 1 s + 0.5 s of pad; 3 s as it is

    @unittest.skipUnless(os.path.exists(os.path.join(voice.PARAKEET_DIR, "vocab.txt")), "Parakeet volume mounted")
    def test_parakeet_drops_the_italian_lead_in_and_keeps_the_user(self):
        with wave.open(voice.LEAD_IN) as w:
            allora = w.readframes(w.getnframes())
        with mock.patch.object(voice, "_parakeet", None), \
                mock.patch.object(voice, "whisper_pcm", side_effect=AssertionError("no fallback")):
            voice.load_parakeet()  # loaded for this test only: the others go to their fake Whisper
            self.assertEqual(voice.transcribe_pcm(b"\x00\x00" * 16000, 16000), "")  # silence: not "Allora"
            self.assertEqual(voice.clean_transcript(voice.transcribe_pcm(allora, 16000)).lower(), "allora")  # said by the user
            half = b"".join(allora[i:i + 2] for i in range(0, len(allora), 4))  # the same at 8 kHz
            self.assertEqual(voice.clean_transcript(voice.transcribe_pcm(half, 8000)).lower(), "allora")

    async def test_bad_text_and_garbage(self):
        out = await self.talk(self.tts, tframe("synthesize", {"text": ""}))
        self.assertEqual(out[0][0], "error")
        self.assertEqual(await self.talk(self.tts, b"not json\n"), [])


if __name__ == "__main__":
    unittest.main()
