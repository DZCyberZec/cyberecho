"""Second stage of the wake word (HANDOFF §12ar): openWakeWord "alexa" on a ~2.5 s clip the Echo sends when its own
detector came close (0.45 .. its threshold). Only onnxruntime and numpy, both already in the image: the openwakeword
package itself pulls scipy/sklearn/tqdm for training code we never run. The three ONNX files are openWakeWord v0.5.1
release assets (Apache-2.0), in MODEL_DIR. The pipeline is openWakeWord's streaming one, chunk by chunk, since its
melspectrogram model clips each call's output on its own (a whole-clip run gives other features): the melspectrogram
of every 80 ms chunk with 30 ms before it (/10 + 2), one 96-d embedding per chunk on the last 76 frames, 16 embeddings
into the "alexa" classifier. The score is the best window that holds only the clip's own audio.
"""

import json
import os
import re
import socket
import threading

import numpy as np

MODEL_DIR = os.environ.get("WAKE2_MODELS", "/app/bridge/wake2")
THRESHOLD = float(os.environ.get("WAKE2_THRESHOLD", "0.8"))  # same as docker-compose.yml (§12bc; §12ar had 0.2: 0 of 18 near misses above 0.04, but talk and noise reached 0.73)
# On the raw clip before scoring, clipped at full scale; 0 = peak-normalize to -3 dBFS (best in the §12ar bench: the
# Echo's raw "Alexa" peaks at -31..-41 dBFS, which openWakeWord hears worse), at most +40 dB.
GAIN = float(os.environ.get("WAKE2_GAIN", "0"))
# §12az: the loudest raw sample of the clip's last 1.15 s (the word: the clip ends ~150 ms after it), in dBFS. The user's
# real «Alexa» on 13-14 nov: -31.8..-47.5; the two clips accepted with no word in them (normalized +40 dB, silent rooms):
# -53.7 and -62.4. Below it the clip is refused before any model; -200 = off.
MIN_PEAK = float(os.environ.get("WAKE2_MIN_PEAK", "-51"))
CHUNK = 1280


def word_peak_db(pcm):
    x = np.frombuffer(pcm, dtype=np.int16)[-16000 * 115 // 100:]
    return 20 * np.log10(max(1.0, float(np.abs(x.astype(np.int32)).max(initial=0))) / 32768)
_lock = threading.Lock()  # one clip at a time: the CPU of a 4-core box stays predictable
_models = None


def _load():
    global _models
    if _models is None:
        import onnxruntime as ort
        o = ort.SessionOptions()
        o.intra_op_num_threads, o.inter_op_num_threads = int(os.environ.get("WAKE2_THREADS", "2")), 1
        o.log_severity_level = 3
        o.add_session_config_entry("session.intra_op.allow_spinning", "0")  # cyberhub: 50 ms, 95 ms CPU a clip (spinning: 167)
        _models = [ort.InferenceSession(os.path.join(MODEL_DIR, f), o, providers=["CPUExecutionProvider"])
                   for f in ("melspectrogram.onnx", "embedding_model.onnx", "alexa_v0.1.onnx")]
    return _models


def _embed(pcm, gain=None):
    """openWakeWord's embeddings of the clip (n x 96) and its "alexa" score for each 16-embedding window; no window
    for a clip under ~1.4 s."""
    x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    g = GAIN if gain is None else gain
    if g <= 0:
        g = min(100.0, 0.708 * 32768 / max(1.0, float(np.abs(x).max(initial=0))))
    if g != 1:
        x = np.clip(x * g, -32768, 32767)
    mel, emb, cls = _load()
    m_in, e_in, c_in = (s.get_inputs()[0].name for s in (mel, emb, cls))
    with _lock:
        spec, windows = np.ones((76, 32), np.float32), []  # openWakeWord's initial melspectrogram buffer
        for end in range(CHUNK, len(x) + 1, CHUNK):
            spec = np.vstack((spec, np.squeeze(mel.run(None, {m_in: x[None, max(0, end - CHUNK - 480):end]})[0]) / 10 + 2))
            windows.append(spec[-76:])
        if len(windows) < 16 + 1:
            return None, []
        e = emb.run(None, {e_in: np.stack(windows)[..., None].astype(np.float32)})[0].reshape(len(windows), 96)
        e = e[1:]  # the first chunk's window is mostly the initial buffer
        return e, [float(cls.run(None, {c_in: e[None, i:i + 16]})[0][0, 0]) for i in range(len(e) - 15)]


def score(pcm, gain=None):
    """Best "alexa" probability over the clip (16 kHz mono int16 bytes), 0..1; 0 for a clip under ~1.4 s."""
    return max(_embed(pcm, gain)[1], default=0.0)


# ---- Personal verifier (HANDOFF §12bc): openWakeWord's "alexa" gives the user's Italian «Alexa» 0.005-0.23 in 5 of
# 9 real clips (13-15 nov), so those waited ~450 ms more for Parakeet, and it gave 0.21-0.73 to talk and noise. A
# logistic regression on the 16 embeddings of oWW's best window (its "custom verifier" recipe), trained on the user's
# own clips in voice-capture/wake/ by wake2_train.py. The file holds only weights and stays on cyberhub (not in git).
VERIFIER_T = float(os.environ.get("WAKE2_VERIFIER_T", "0.7"))  # same as docker-compose.yml
_verifier = None


def window(e, s):
    """The verifier's input: the 16 embeddings of the window openWakeWord liked best, flattened."""
    j = int(np.argmax(s))
    return e[j:j + 16].reshape(-1)


def _load_verifier():
    global _verifier
    if _verifier is None:
        path = os.environ.get("WAKE2_VERIFIER") or os.path.join(MODEL_DIR, "verifier.npz")
        _verifier = dict(np.load(path)) if os.path.exists(path) else {}
    return _verifier


def verify(feat, v=None):
    """The verifier's probability for one window(e, s); 0 without a verifier file."""
    v = _load_verifier() if v is None else v
    if not v:
        return 0.0
    z = (feat - v["mu"]) / v["sd"]
    return float(1 / (1 + np.exp(-(z @ v["w"] + v["b"]))))


# §12be: the clip ends 0.3-0.7 s after the word, so the word sits in its last windows; oWW's best window (the English
# model's choice) missed it in the user's clips (22 nov 06:58: 0.08 there, 0.63 two windows on). A verifier trained by
# wake2_train.py on these windows ("anchored" in its file) scores the best of them.
ANCHOR = 9


def anchored(e, s):
    """The verifier's inputs of an anchored file: the last ANCHOR windows of the clip, flattened."""
    return [e[j:j + 16].reshape(-1) for j in range(max(0, len(s) - ANCHOR), len(s))]


def scores(pcm):
    """(openWakeWord, personal verifier) for one clip, from one pass of the feature models."""
    e, s = _embed(pcm)
    if not s:
        return 0.0, 0.0
    v = _load_verifier()
    return max(s), (max(verify(f, v) for f in anchored(e, s)) if v.get("anchored") else verify(window(e, s), v))


# ---- Parakeet as a second opinion (HANDOFF §12av). openWakeWord, trained on English, gave 0.11 and 0.06 to two real
# «Alexa» of the user (13 nov 20:21 and 20:23, first stage 0.82 and 0.85); the voice container's Parakeet wrote "Alexa"
# for all 3 real ones of the day's 53 clips and for none of the other 50 (talk, TV, noise). Only after an openWakeWord no.
STT = os.environ.get("WAKE2_STT", "")  # host:port of the voice container's Wyoming STT; "" = off
STT_S = float(os.environ.get("WAKE2_STT_S", "0.8"))  # the Echo waits 1 s from sending (3036+), 600 ms before
STT_TAIL = 16000 * 16 // 10  # the last 1.6 s: the word ends ~150 ms before the clip, and Parakeet is ~60 ms faster on it
_ALEXA = re.compile(r"\balexa\b", re.IGNORECASE)


def _event(typ, data=None, payload=b""):
    body = json.dumps(data).encode() if data is not None else b""
    return json.dumps({"type": typ, "data_length": len(body), "payload_length": len(payload)}).encode() + b"\n" + body + payload


def said_alexa(pcm, addr=None, timeout=None):
    """Whether Parakeet hears "Alexa" in the clip's tail; False when off or failing, None when late (no wake either
    way, but a timeout is not an answer: the caller logs it apart)."""
    addr = STT if addr is None else addr
    if not addr:
        return False
    x = np.frombuffer(pcm, dtype=np.int16)[-STT_TAIL:].astype(np.float32)
    x = np.clip(x * min(100.0, 0.7 * 32767 / max(1.0, float(np.abs(x).max(initial=0)))), -32768, 32767).astype(np.int16)
    host, _, port = addr.rpartition(":")
    try:
        with socket.create_connection((host, int(port)), timeout=timeout or STT_S) as s:
            s.settimeout(timeout or STT_S)
            s.sendall(_event("audio-start", {"rate": 16000, "width": 2, "channels": 1, "wake2": True})
                      + _event("audio-chunk", {"rate": 16000, "width": 2, "channels": 1}, x.tobytes()) + _event("audio-stop"))
            f = s.makefile("rb")
            while True:
                head = f.readline()
                if not head:
                    return False
                h = json.loads(head)
                data = json.loads(f.read(int(h.get("data_length") or 0)) or b"{}")
                f.read(int(h.get("payload_length") or 0))
                if h.get("type") == "transcript":
                    return bool(_ALEXA.search(data.get("text") or ""))
                if h.get("type") == "error":
                    return False
    except TimeoutError:
        return None
    except (OSError, ValueError):
        return False
