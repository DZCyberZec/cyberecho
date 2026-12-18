"""Wyoming speech servers for TECHO5: speech to text (whisper.cpp) and text to speech (Microsoft
Diego via edge-tts, Piper when Microsoft is slow or down).

Speaks exactly what techo5/echod/internal/lib/wyoming/wyoming.go sends and reads: a JSON header line
{type, data_length, payload_length}, then the data JSON, then the raw payload.
"""

import asyncio
import collections
import contextlib
import io
import ipaddress
import json
import logging
import os
import re
import time
import urllib.request
import uuid
import wave

import capture

log = logging.getLogger("voice")
tlog = logging.getLogger("voice.tts")  # one line of numbers per piece spoken (§12bd giro 3: when the stand-in delays the answer)
tlog.setLevel(logging.INFO)

WHISPER_URL = os.environ.get("WHISPER_URL", "http://127.0.0.1:8090/inference")
LANGUAGE = "it"
# Words, not sentences: with whole sentences Whisper said them back on silence ("metti un timer di
# farina"); with words it fixed every real test clip ("che tempo fado mani" -> "Che tempo fa domani?").
PROMPT = os.environ.get("WHISPER_PROMPT", "Assistente di cucina in italiano: timer, minuti, grammi, farina, "
                        "meteo, domani, ricetta, pasta.")
EDGE_VOICE = os.environ.get("EDGE_VOICE", "it-IT-DiegoNeural")
EDGE_TIMEOUT = float(os.environ.get("EDGE_TIMEOUT", "3"))  # no first audio from Microsoft by then: Piper
EDGE_TOTAL = float(os.environ.get("EDGE_TOTAL", "20"))     # a long answer may take a while once it flows
PIPER_MODEL = os.environ.get("PIPER_MODEL", "/models/it_IT-paola-medium.onnx")
VOICE_NAME = "it_IT-diego"     # what TECHO5's voice list shows
# shortcut: tuning aid, off unless set; saves each utterance, its text and timings here, delete after use
# (capture.py, CAPTURE=1, is the permanent version: 16 kHz WAV + JSONL, retention, no tsv)
DEBUG_DIR = os.environ.get("DEBUG_DIR", "")
MAX_EVENT = 8 << 20            # same bound as the device's client
MAX_SECONDS = 30               # of 16-bit mono at any rate: longer is not a kitchen question
MAX_TEXT = 4000
CHUNK = 4096


async def read_event(r):
    line = await r.readline()
    if not line:
        return None
    if len(line) > MAX_EVENT or not line.endswith(b"\n"):
        raise ValueError("bad header")
    h = json.loads(line)
    dl, pl = int(h.get("data_length") or 0), int(h.get("payload_length") or 0)
    if not 0 <= dl <= MAX_EVENT or not 0 <= pl <= MAX_EVENT:
        raise ValueError("event too large")
    data = dict(h.get("data") or {})
    if dl:
        data.update(json.loads(await r.readexactly(dl)))
    payload = await r.readexactly(pl) if pl else b""
    return h.get("type"), data, payload


def frame(typ, data=None, payload=b""):
    body = json.dumps(data).encode() if data is not None else b""
    head = {"type": typ, "data_length": len(body), "payload_length": len(payload)}
    return json.dumps(head).encode() + b"\n" + body + payload


def _info():
    attr = {"name": "CyberEcho", "description": "CyberEcho", "installed": True,
            "attribution": {"name": "", "url": ""}, "version": "1"}
    return {
        "asr": [attr | {"models": [attr | {"name": "whisper.cpp base", "languages": [LANGUAGE]}]}],
        "tts": [attr | {"voices": [attr | {"name": VOICE_NAME, "languages": ["it_IT"]}]}],
    }


def _wav(pcm, rate):
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(rate)
        w.writeframes(pcm)
    return b.getvalue()


# What Whisper makes up from noise or silence, said as if heard: dropped, so a clatter starts nothing
# (seen: "[Musica]" from a noise started the radio).
_MADE_UP = re.compile(r"\[[^\]]*\]|\([^)]*\)|\*[^*]*\*|amara\.org|sottotitoli.*$|grazie per la visione|"
                      r"iscriviti al canale|a cura di [^.]*", re.I)


def clean_transcript(text):
    t = _MADE_UP.sub(" ", text)
    t = " ".join(t.split()).strip(" .,!?-")
    return t if any(ch.isalpha() for ch in t) else ""


PARAKEET_DIR = os.environ.get("PARAKEET_DIR", "/models/parakeet-fp32")  # a read-only volume (docker-compose.yml)
_parakeet = None
# Parakeet has no language setting and picks one per utterance: on short Italian commands it often
# picked English, Spanish or Russian ("Cuatro", "I can" for "accendi"). Hearing "Allora." in Italian
# first makes it stay in Italian (measured 11 nov, short commands: 20% -> 2% wrong language, WER 24% -> 8%,
# +0.06 s). Its words end before LEAD_CUT and are dropped by their timestamps.
LEAD_IN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lead-in-it.wav")
LEAD_GAP, LEAD_CUT = 0.3, 0.1  # s of silence after it; tokens from 0.1 s before its end on are the user's
# A short take ("sì", "basta", "stop") gets 0.5 s more silence after it: 240 short words, 4 voices, clean and noisy
# (12 nov): 214 -> 220 right, 10 -> 4 empty, sentences unchanged; a shorter LEAD_GAP made it worse.
SHORT_TAKE, SHORT_PAD = 2.0, 0.5
RETRY_PAD = 1.0  # tail of the one retry after an empty Parakeet text on a loud clip
_lead_in = None


def load_parakeet():
    """NVIDIA Parakeet TDT 0.6B v3 fp32 (onnx-asr), loaded once. fp32, not sherpa-onnx's int8: about as
    fast here (0.43 s vs 0.38 s a short command with the lead-in) and half the errors (WER 11% -> 8% on
    commands, 8% -> 4% on sentences, 11 nov)."""
    global _parakeet, _lead_in
    if _parakeet is None and os.path.exists(os.path.join(PARAKEET_DIR, "vocab.txt")):
        try:  # a broken model must not loop the container in restarts: the server stays up on Whisper
            import numpy as np
            import onnx_asr
            import onnxruntime
            o = onnxruntime.SessionOptions()
            o.intra_op_num_threads = int(os.environ.get("THREADS", "2"))
            with wave.open(LEAD_IN) as w:  # 16 kHz 16-bit mono
                _lead_in = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768
            _parakeet = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", path=PARAKEET_DIR, sess_options=o).with_timestamps()
        except Exception as e:
            _parakeet = None
            log.warning("parakeet load failed (%s): whisper only", type(e).__name__)
    return _parakeet


# Parakeet once wrote "dieci minuti" as "1 minuti": a singular number before a plural unit is a word it
# got wrong, and a timer must not run for one minute instead of ten. Such a take goes to Whisper.
_ODD_NUMBER = re.compile(r"\b1 (minuti|secondi|ore|grammi|litri)\b", re.I)


def transcribe_pcm(pcm, rate, info=None):
    """16-bit mono PCM -> text: Parakeet, or Whisper when Parakeet is missing, fails or looks wrong.
    `info`, if given, gets what capture.py records: `parakeet` (its raw text, if it ran) and `whisper` (it ran)."""
    info = {} if info is None else info
    rec = _parakeet
    if rec is not None:
        try:
            import numpy as np
            lead = np.interp(np.arange(0, len(_lead_in), 16000 / rate), np.arange(len(_lead_in)), _lead_in)
            samples = np.frombuffer(pcm, dtype=np.int16)

            def listen(pad_s):
                r = rec.recognize(np.concatenate([lead, np.zeros(int(rate * LEAD_GAP)), samples / 32768,
                                                  np.zeros(int(rate * pad_s))]).astype(np.float32), sample_rate=rate)
                cut = len(lead) / rate - LEAD_CUT
                return "".join(t for t, s in zip(r.tokens, r.timestamps) if s >= cut).strip().lstrip(".,;:!? ")
            text = listen(SHORT_PAD if len(pcm) < 2 * rate * SHORT_TAKE else 0)
            # empty on a clip with a real signal (peak above -40 dBFS): once more with a longer tail
            if not text and len(samples) and np.abs(samples.astype(np.int32)).max() > 328:
                log.warning("parakeet empty on a loud clip: retry")
                text = listen(RETRY_PAD)
            # Parakeet picks the language itself and once wrote a short Italian command in Cyrillic
            # ("Спени кучи"); Whisper is held to Italian.
            foreign = any(ch.isalpha() and not ("a" <= ch.lower() <= "z" or "\u00c0" <= ch <= "\u024f") for ch in text)
            info["parakeet"] = text
            if not _ODD_NUMBER.search(text) and not foreign:
                return text
            log.warning("parakeet odd number or foreign script, asking whisper")
        except Exception as e:
            log.warning("parakeet failed (%s): whisper", type(e).__name__)
    info["whisper"] = True
    return whisper_pcm(pcm, rate)


def whisper_pcm(pcm, rate):
    """16-bit mono PCM -> text, via the local whisper.cpp server."""
    boundary = "cyberecho"
    parts = []
    for k, v in (("response_format", "text"), ("temperature", "0"), ("language", LANGUAGE), ("prompt", PROMPT)):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="a.wav"\r\n'
                 f'Content-Type: audio/wav\r\n\r\n'.encode() + _wav(pcm, rate) + b"\r\n")
    body = b"".join(parts) + f"--{boundary}--\r\n".encode()
    req = urllib.request.Request(WHISPER_URL, data=body,
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    with urllib.request.urlopen(req, timeout=8) as r:  # the app gives up after 15 s
        return r.read(1 << 16).decode("utf-8", "replace").strip()


async def handle_stt(r, w):
    pcm, rate, wake2 = bytearray(), 16000, False
    mark("stt_open")
    try:
        while (ev := await read_event(r)) is not None:
            typ, data, payload = ev
            if typ == "describe":
                w.write(frame("info", _info()))
            elif typ == "audio-start":
                rate = int(data.get("rate") or 16000)
                wake2 = bool(data.get("wake2"))  # the bridge asking whether a wake clip says "Alexa" (§12av): not a turn, not kept
                if not wake2:
                    prewarm()  # the reply is ~1-3 s away: the socket opens while the user speaks, not after (not for probes)
                if data.get("width", 2) != 2 or data.get("channels", 1) != 1 or not 8000 <= rate <= 48000:
                    w.write(frame("error", {"text": "only 16-bit mono, 8 to 48 kHz"}))
                    break
            elif typ == "audio-chunk":
                if len(pcm) + len(payload) > MAX_SECONDS * rate * 2:
                    w.write(frame("error", {"text": "audio too long"}))
                    break
                if not pcm:
                    mark("stt_first_audio")
                pcm += payload
            elif typ == "audio-stop":
                mark("stt_stop", f"{len(pcm) / 2 / rate:.2f}s audio")
                if r.at_eof():  # the app closed already (EarlyStt reopens after 200 ms): nobody waits for this one
                    mark("stt_abandoned")
                    break
                started, info = time.monotonic(), {}
                try:
                    raw = await asyncio.to_thread(transcribe_pcm, bytes(pcm[:len(pcm) // 2 * 2]), rate, info)  # whole samples
                    text = clean_transcript(raw)
                except OSError as e:
                    log.warning("whisper failed: %s", type(e).__name__)
                    w.write(frame("error", {"text": "speech to text unavailable"}))
                    break
                abandoned = r.at_eof()  # closed while it was being transcribed: not a turn, not kept
                w.write(frame("transcript", {"text": text}))
                mark("stt_done", text)
                if wake2 or abandoned:
                    break
                _debug("stt", bytes(pcm), rate, text if text == raw else f"{text} <- {raw}", time.monotonic() - started)
                await asyncio.to_thread(capture.stt, bytes(pcm[:len(pcm) // 2 * 2]), rate, text=text, raw=raw, parakeet=info.get("parakeet"),
                                        whisper=bool(info.get("whisper")), stt_s=round(time.monotonic() - started, 3))
                break
            await w.drain()
        await w.drain()
    except (ValueError, asyncio.IncompleteReadError, ConnectionError):
        pass
    finally:
        w.close()


def _private_open(path, mode):
    """open() with the file at 0600 (the clips are the user's voice), the folder at 0700."""
    os.makedirs(DEBUG_DIR, mode=0o700, exist_ok=True)
    os.chmod(DEBUG_DIR, 0o700)  # a folder from before this fix
    if os.path.exists(path):
        os.chmod(path, 0o600)
    return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | (os.O_APPEND if "a" in mode else os.O_TRUNC), 0o600), mode)


def mark(event, detail=""):
    """One timestamped line per step of a turn (DEBUG_DIR only): connection, first audio, end, answer."""
    if DEBUG_DIR:
        with _private_open(os.path.join(DEBUG_DIR, "events.tsv"), "a") as f:
            f.write(f"{time.time():.3f}\t{event}\t{detail}\n")


def _debug(kind, pcm, rate, text, seconds):
    if not DEBUG_DIR:
        return
    stamp = time.strftime("%Y%m%d-%H%M%S")
    if pcm is not None:
        with _private_open(os.path.join(DEBUG_DIR, f"{stamp}.wav"), "wb") as f:
            f.write(_wav(pcm, rate))
    with _private_open(os.path.join(DEBUG_DIR, "log.tsv"), "a") as f:
        f.write(f"{stamp}\t{kind}\t{seconds:.2f}\t{len(pcm) / 2 / rate if pcm else 0:.1f}\t{text}\n")


async def edge_pcm(text):
    """Diego from Microsoft as 24 kHz 16-bit mono: over the shared socket, else over one of its own."""
    try:
        mp3 = await warm_mp3(text)
    except TimeoutError:
        raise  # no first audio in time: Piper, not a second wait
    except Exception as e:
        log.warning("warm socket failed (%s): own socket", type(e).__name__)
        mp3 = await edge_mp3(text)
    import miniaudio  # 2-11 ms where an ffmpeg process took 140-175 ms (measured), same samples
    pcm = miniaudio.decode(mp3, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1,
                           sample_rate=24000).samples.tobytes()
    if not pcm:
        raise OSError("mp3 decode failed")
    return pcm, 24000


async def edge_mp3(text):
    """edge_tts's own path: a new socket for this text."""
    import edge_tts
    mp3 = bytearray()
    chunks = edge_tts.Communicate(text, EDGE_VOICE).stream().__aiter__()
    while True:
        try:  # the first audio must come fast; after that only EDGE_TOTAL (in synthesize) bounds it
            c = await (asyncio.wait_for(chunks.__anext__(), EDGE_TIMEOUT) if not mp3 else chunks.__anext__())
        except StopAsyncIteration:
            break
        if c["type"] == "audio":
            mp3 += c["data"]
    if not mp3:
        raise OSError("no audio from Microsoft")
    return bytes(mp3)


# shortcut: reaches into edge_tts 7.3.1 internals (pinned in the Dockerfile), re-check them on an edge-tts upgrade
async def _ws_open():
    """A websocket to Microsoft opened as edge_tts opens its own, mp3 asked for once."""
    import aiohttp
    from edge_tts.communicate import DRM, SEC_MS_GEC_VERSION, WSS_HEADERS, WSS_URL, _SSL_CTX, connect_id, date_to_string
    sess = aiohttp.ClientSession(trust_env=True)
    try:
        ws = await sess.ws_connect(f"{WSS_URL}&ConnectionId={connect_id()}&Sec-MS-GEC={DRM.generate_sec_ms_gec()}"
                                   f"&Sec-MS-GEC-Version={SEC_MS_GEC_VERSION}", compress=15,
                                   headers=DRM.headers_with_muid(WSS_HEADERS), ssl=_SSL_CTX)
        await ws.send_str(f"X-Timestamp:{date_to_string()}\r\nContent-Type:application/json; charset=utf-8\r\n"
                          "Path:speech.config\r\n\r\n"
                          '{"context":{"synthesis":{"audio":{"metadataoptions":{"sentenceBoundaryEnabled":"true",'
                          '"wordBoundaryEnabled":"false"},"outputFormat":"audio-24khz-48kbitrate-mono-mp3"}}}}\r\n')
        return sess, ws
    except BaseException:
        await sess.close()
        raise


def _headers(head):
    return dict(line.split(":", 1) for line in head.split("\r\n") if ":" in line)


WARM_IDLE = 25  # s; Microsoft drops a socket idle for 30-60 s (measured)


class Warm:
    """One Microsoft socket for every piece: opening one took ~420 ms of the ~1.1 s a reply took (measured),
    and one socket takes several requests at once, its frames told apart by X-RequestId."""

    def __init__(self, sess, ws):
        self.sess, self.ws, self.used, self.closed, self.waiting = sess, ws, time.monotonic(), False, {}
        self.reader = _quiet(asyncio.ensure_future(self._read()))

    def fresh(self):
        return not self.closed and time.monotonic() - self.used < WARM_IDLE

    def close(self):
        self.closed = True
        self.reader.cancel()

    async def mp3(self, text, deadline):
        import edge_tts
        from edge_tts.communicate import date_to_string, mkssml, ssml_headers_plus_data
        c = edge_tts.Communicate(text, EDGE_VOICE)
        (escaped,) = c.texts  # over 4 KB is more than one request: ValueError, and edge_tts's own path splits it
        if self.closed:
            raise ConnectionError("socket closed")
        rid, loop = uuid.uuid4().hex, asyncio.get_running_loop()
        buf, end = self.waiting[rid] = bytearray(), loop.create_future()
        try:
            await self.ws.send_str(ssml_headers_plus_data(rid, date_to_string(), mkssml(c.tts_config, escaped)))
            self.used = time.monotonic()
            try:
                await asyncio.wait_for(asyncio.shield(end), deadline - loop.time())
            except TimeoutError:
                if not buf:
                    raise  # no first audio in time
                await end  # audio flows: only EDGE_TOTAL (in synthesize) bounds the rest
            return bytes(buf)
        finally:
            del self.waiting[rid]

    async def _read(self):
        import aiohttp
        try:
            while (m := await self.ws.receive()).type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                self.used = time.monotonic()
                if m.type == aiohttp.WSMsgType.TEXT:
                    h = _headers(m.data.split("\r\n\r\n", 1)[0])
                    r = self.waiting.get(h.get("X-RequestId"))
                    if r and h.get("Path") == "turn.end" and not r[1].done():
                        r[1].set_result(None)
                elif len(m.data) > 2:  # 2-byte header length, text headers, then audio
                    n = 2 + int.from_bytes(m.data[:2], "big")
                    h = _headers(m.data[2:n].decode("utf-8", "replace"))
                    r = self.waiting.get(h.get("X-RequestId"))
                    if r and h.get("Path") == "audio":
                        r[0].extend(m.data[n:])
        finally:  # closed, failed or replaced: what was asked on it goes again on a fresh one
            self.closed = True
            for _, end in self.waiting.values():
                if not end.done():
                    end.set_exception(ConnectionError("Microsoft closed the socket"))
            await self.ws.close()
            await self.sess.close()


_warm = None     # the shared socket (a Warm)
_opening = None  # the task opening the next one


async def warm_socket():
    """The shared socket; a new one when there is none, it closed, or it sat idle long enough to be dropped."""
    global _opening
    if _warm and _warm.fresh():
        return _warm
    if _opening is None or _opening.done():
        _opening = _quiet(asyncio.ensure_future(_open()))
    return await asyncio.shield(_opening)


async def _open():
    global _warm
    old, _warm = _warm, Warm(*await _ws_open())
    if old:
        old.close()
    return _warm


def prewarm():
    _quiet(asyncio.ensure_future(warm_socket()))


async def warm_mp3(text):
    """mp3 over the shared socket; a request on a socket found dead goes once more, on a fresh one."""
    for again in (True, False):
        deadline = asyncio.get_running_loop().time() + EDGE_TIMEOUT
        conn = await asyncio.wait_for(warm_socket(), EDGE_TIMEOUT)
        try:
            return await conn.mp3(text, deadline)
        except ConnectionError:
            conn.close()
            if not again:
                raise


_piper = None


def piper_pcm(text):
    global _piper
    if _piper is None:
        from piper import PiperVoice
        _piper = PiperVoice.load(PIPER_MODEL)
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        _piper.synthesize_wav(text, w)
    with wave.open(io.BytesIO(b.getvalue())) as w:
        return w.readframes(w.getnframes()), w.getframerate()


def pieces(text, least=30, longest=90, most=6):
    """The text cut where a speaker pauses - sentence ends, then commas and semicolons inside a long
    sentence - into at most `most` pieces of `least` characters or more. Each goes to Microsoft at
    once: it makes speech only ~2-3x faster than it is spoken (measured 4.5 s for 10 s in one go), so
    a long answer takes about as long as its longest piece."""
    import re
    out = []
    for sentence in (p.strip() for p in re.split(r"(?<=[.!?;:])\s+", text.strip()) if p.strip()):
        parts = [sentence] if len(sentence) <= longest else [q for q in re.split(r"(?<=,)\s+", sentence) if q]
        for q in parts:
            if out and len(out[-1]) < least:
                out[-1] += " " + q
            else:
                out.append(q)
    while len(out) > most:  # join the shortest neighbours until it fits
        i = min(range(len(out) - 1), key=lambda k: len(out[k]) + len(out[k + 1]))
        out[i:i + 2] = [out[i] + " " + out[i + 1]]
    return out or [text]


# TECHO5 tidies a reply before it asks for speech (assistant.go spoken()): the same here, so a text the
# bridge prefetched and the text the device asks for cut into the same pieces.
_SPOKEN = [("**", ""), ("__", ""), ("`", ""), ("#", ""), ("\u2011", "-"), ("\u2010", "-"), ("\u2013", "-"),
           ("\u2014", ", "), ("\u2018", "'"), ("\u2019", "'"), ("\u201c", '"'), ("\u201d", '"'),
           ("\u00a0", " "), ("\u202f", " ")]


def spoken(text):
    for a, b in _SPOKEN:
        text = text.replace(a, b)
    return said(re.sub(r"\s+([,.;:!?])", r"\1", " ".join(text.split())))  # "piove , porta" = "piove, porta"


# The answers show numbers in digits (bridge DEVICE_RULES); speech only gets the few forms the voices read badly
# (measured 12 nov, Edge Diego and Piper read back by Parakeet and Whisper, HANDOFF §12r). Never the shown text.
MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
        "novembre", "dicembre")
_DAY_BEFORE = (r"il|al|dal|del|nel|sul|entro il|fino al|giorno|lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica")
_SAID = [
    (re.compile(r"\b(\d{1,2}):00\b"), lambda m: m[1]),                                    # "21:00": Piper "21 zero zero"
    (re.compile(r"\b(\d{1,2}):(\d{2})\b"), lambda m: f"{m[1]} e {int(m[2])}"),              # "8:30": Piper "8, 80"
    # "il 12/11": Edge and Piper "12 barra 11"; with a year Edge says the month itself; "1/2 tazza" is no date
    (re.compile(rf"\b({_DAY_BEFORE}) (\d{{1,2}})/(\d{{1,2}})\b(?!/)", re.I),
     lambda m: f"{m[1]} {int(m[2])} {MESI[int(m[3]) - 1]}" if 1 <= int(m[2]) <= 31 and 1 <= int(m[3]) <= 12 else m[0]),
    (re.compile(r"(\d) ?°C\b"), lambda m: f"{m[1]} gradi"),                                # "17 °C": Edge garbled
    (re.compile(rf"\b1° ({'|'.join(MESI)})\b", re.I), lambda m: f"primo {m[1]}"),          # Piper "1 grado di gennaio"
    (re.compile(r"\b(\d+(?:,\d+)?) ?kg\b"), lambda m: f"{m[1]} {'chilo' if m[1] == '1' else 'chili'}"),  # Piper spells "kg"
]


def said(text):
    """The speech form of a shown answer: "alle 20:30" -> "alle 20 e 30", "il 12/11" -> "il 12 novembre"."""
    for pattern, sub in _SAID:
        text = pattern.sub(sub, text)
    return text


# Pieces being made ahead, by text: the bridge sends the answer here as soon as the model has written
# it, ~0.8 s before the device asks (measured), so speech is under way when it does.
_ahead = {}
AHEAD_TTL = 60

# Pieces already made, kept: Microsoft takes 0.35-0.5 s even for "Ok." (measured 11 nov), and the same short
# confirmations come back all day. Short pieces only; the oldest go first.
_made = collections.OrderedDict()
MADE_MAX, MADE_LONGEST = 300, 80
# Made at start-up, so even their first time is instant: the bridge's fixed replies (replies.py, local.py).
FIXED = ["Ok.", "Prego!", "Ciao!", "Buongiorno!", "Buonasera!", "Buonanotte!", "Bene, grazie! Dimmi pure.",
         "Timer annullato.", "Non c'era nessun timer da annullare.", "Non ci sono timer attivi.",
         "Non hai sveglie impostate.", "Volume a zero.", "Nessuna luce accesa.", "Scusa, non ci sono riuscito.",
         "Ecco il meteo.", "Ecco il radar.", "Ecco il calendario.", "Ecco la home.", "Ecco le luci.", "Ecco le telecamere.",
         "Ecco le ricette.", "Ecco la spesa.", "Ecco i timer.", "Ecco le scene.", "Ecco la radio.", "Ecco l'energia.",
         "Ecco le impostazioni.", "Avviato un timer di 1 minuto.",
         "Vediamo subito."] + [  # the bridge's stand-in while ChatGPT has not written yet (bridge.WAIT_SAID, §12bd)
    f"Avviato un timer di {n} minuti." for n in (2, 3, 4, 5, 6, 7, 8, 10, 12, 15, 20, 25, 30, 40, 45)]


# Never evicted: a day of "Sono le 22 e 5." alone is 1440 pieces, and the fixed replies must stay instant.
_PINNED = {piece for text in FIXED for piece in pieces(spoken(text))}


def _trimmed(pcm, rate, keep=0.15):
    """Without Microsoft's trailing digital silence (0.88-0.90 s on every piece, measured 16 nov) but `keep` s of it.
    Mono 16-bit, as edge_pcm and piper_pcm give it; any failure keeps the piece whole (never uncached)."""
    try:
        import numpy as np
        loud = np.flatnonzero(np.abs(np.frombuffer(pcm, dtype=np.int16)) > 100)
        return pcm[:2 * min(len(pcm) // 2, int(loud[-1]) + 1 + int(rate * keep))] if len(loud) else pcm
    except Exception as e:
        log.warning("trim failed (%s): piece kept whole", type(e).__name__)
        return pcm


def _keep(piece, task):
    if not task.cancelled() and task.exception() is None and len(piece) <= MADE_LONGEST:
        # §12bd giro 2: a fixed piece ends when its words do ("Vediamo subito." 2.18 -> 1.46 s), so an answer queued behind
        # the bridge's stand-in waits less; other pieces keep the tail as the pause between sentences
        _made[piece] = (_trimmed(*task.result()), task.result()[1]) if piece in _PINNED else task.result()
        _made.move_to_end(piece)
        for old in [k for k in _made if k not in _PINNED][:max(0, len(_made) - MADE_MAX)]:
            del _made[old]


def _start(piece):
    now = time.monotonic()
    for k in [k for k, (t, _) in _ahead.items() if now - t > AHEAD_TTL]:
        _ahead.pop(k)[1].cancel()
    task = _quiet(asyncio.ensure_future(edge_pcm(piece)))
    task.add_done_callback(lambda t: _keep(piece, t))
    _ahead[piece] = (now, task)
    return task


def _piece(piece):
    """The speech of one piece: kept, under way (prefetched), or asked for now."""
    if piece in _made:
        _made.move_to_end(piece)
        done = asyncio.get_running_loop().create_future()
        done.set_result(_made[piece])
        return done
    hit = _ahead.pop(piece, None)
    task = hit[1] if hit else _start(piece)
    _ahead.pop(piece, None)
    return task


async def make_fixed():
    """FIXED into _made, one at a time in the background: start-up must not flood Microsoft."""
    for text in FIXED:
        for piece in pieces(spoken(text)):
            if piece not in _made:
                with contextlib.suppress(Exception):
                    await asyncio.wait_for(asyncio.shield(_start(piece)), EDGE_TOTAL)  # _keep stores it


def _quiet(task):
    task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)  # no "never retrieved" noise
    return task


def prefetch(text):
    for piece in pieces(spoken(text)):
        if piece not in _ahead:
            _start(piece)


GAP = b"\0\0" * int(24000 * 0.12)  # a breath between pieces, as one take has


def _to_24k(pcm, rate):
    import numpy as np
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    n = int(len(x) * 24000 / rate)
    return np.interp(np.arange(n) * rate / 24000, np.arange(len(x)), x).astype(np.int16).tobytes()


async def speech(text):
    """(pcm, rate) piece by piece, in order, each as soon as it and those before it are made: a client that
    plays as it receives (CyberTick) starts on the first piece while the others are still being made; TECHO5,
    which waits for all of it, is no slower. Microsoft failing on the first piece: Piper says all of it;
    failing later: Piper says that piece, at Diego's rate."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + EDGE_TOTAL
    parts = pieces(spoken(text))
    tasks = [_piece(p) for p in parts]
    try:
        for i, (piece, task) in enumerate(zip(parts, tasks)):
            try:
                yield await asyncio.wait_for(asyncio.shield(task), max(0.01, deadline - loop.time()))
            except Exception as e:  # any Microsoft failure: the answer must still be spoken
                log.warning("edge-tts failed (%s): Piper", type(e).__name__)
                if i == 0:
                    yield await asyncio.to_thread(piper_pcm, " ".join(parts))
                    return
                pcm, rate = await asyncio.to_thread(piper_pcm, piece)
                yield _to_24k(pcm, rate), 24000
    finally:
        for t in tasks:  # the client hung up or Piper took over: nothing more to make
            if not t.done():
                t.cancel()


async def synthesize(text):
    """All of `text` as one (pcm, rate)."""
    got = [x async for x in speech(text)]
    return GAP.join(pcm for pcm, _ in got), got[0][1]


def _same_host(w):
    """The bridge runs on this host (network_mode host): its prefetch comes from loopback, or from this
    host's own address when BIND is one. Anyone else on the LAN must not queue speech."""
    peer, here = w.get_extra_info("peername"), w.get_extra_info("sockname")
    try:
        return ipaddress.ip_address(peer[0]).is_loopback or peer[0] == here[0]
    except (TypeError, ValueError, IndexError):
        return False


async def handle_tts(r, w):
    try:
        while (ev := await read_event(r)) is not None:
            typ, data, _ = ev
            if typ == "describe":
                w.write(frame("info", _info()))
            elif typ == "cyberecho-prefetch":  # from the bridge: start speaking this before it is asked
                text = data.get("text")
                if not _same_host(w):
                    log.warning("prefetch refused from %s", (w.get_extra_info("peername") or ["?"])[0])
                elif isinstance(text, str) and 0 < len(text) <= MAX_TEXT:
                    prefetch(text)
                    mark("tts_prefetch", text[:60])
                break
            elif typ == "synthesize":
                text = data.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT:
                    w.write(frame("error", {"text": "bad text"}))
                    break
                started = time.monotonic()
                mark("tts_request", text[:60])
                fmt, seconds, first = None, 0.0, 0.0
                async for pcm, rate in speech(text):
                    if fmt is None:
                        fmt = {"rate": rate, "width": 2, "channels": 1}
                        w.write(frame("audio-start", fmt))
                        first = time.monotonic() - started
                    else:
                        pcm = GAP + pcm
                    for i in range(0, len(pcm), CHUNK):
                        w.write(frame("audio-chunk", fmt, pcm[i:i + CHUNK]))
                    await w.drain()
                    seconds += len(pcm) / 2 / rate
                w.write(frame("audio-stop", {}))
                await w.drain()
                _debug("tts", None, fmt["rate"], text, time.monotonic() - started)
                tlog.info("tts %d chars%s: first audio %.3f s, %.3f s of audio, sent in %.3f s", len(text),
                          " fixed" if text in _PINNED else "", first, seconds, time.monotonic() - started)
                mark("tts_sent", f"{seconds:.1f}s audio")
                break
            await w.drain()
    except (ValueError, asyncio.IncompleteReadError, ConnectionError):
        pass
    except Exception:
        log.exception("tts failed")
        w.write(frame("error", {"text": "text to speech unavailable"}))
    finally:
        w.close()


async def sweep_capture():
    """Retention (7 days, 2 GB) also when nobody speaks: at start, then hourly."""
    while True:
        if capture.enabled():
            with contextlib.suppress(Exception):
                await asyncio.to_thread(capture.sweep)
        await asyncio.sleep(3600)


async def main():
    await asyncio.to_thread(load_parakeet)  # before the ports open: the first question is not the slow one
    # Piper loaded now (+95 MB, 2.6 s measured), not on Microsoft's first failure, which would wait for it
    _quiet(asyncio.ensure_future(asyncio.to_thread(piper_pcm, "Ok.")))
    host = os.environ.get("BIND") or "127.0.0.1"
    stt = await asyncio.start_server(handle_stt, host, int(os.environ.get("STT_PORT", "10300")))
    tts = await asyncio.start_server(handle_tts, host, int(os.environ.get("TTS_PORT", "10200")))
    log.warning("voice: STT %s, TTS %s", stt.sockets[0].getsockname(), tts.sockets[0].getsockname())
    prewarm()
    _quiet(asyncio.ensure_future(make_fixed()))
    _quiet(asyncio.ensure_future(sweep_capture()))
    async with stt, tts:
        await asyncio.gather(stt.serve_forever(), tts.serve_forever())


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(name)s %(message)s")
    asyncio.run(main())
