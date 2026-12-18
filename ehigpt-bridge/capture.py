"""Turn capture, to learn from real Italian speech (approved by the user 12 nov; HANDOFF §12w).

Both services write here: the voice service one `stt` line plus the 16 kHz WAV per utterance, the bridge one
`bridge` line per request (route, intent/tools, reply). The report joins them by time and transcript.
This directory is the ONLY place user text is kept: container logs never get it.
Off unless CAPTURE=1 and the directory exists (compose: CAPTURE=${CAPTURE:-1} from .env; CAPTURE=0 turns it off).
Everything older than MAX_DAYS goes, then the oldest files until the total is under MAX_BYTES.
"""

import json
import os
import secrets
import sys
import threading
import time

DIR = os.environ.get("CAPTURE_DIR", "/capture")
MAX_DAYS = float(os.environ.get("CAPTURE_DAYS", "7"))
MAX_BYTES = int(float(os.environ.get("CAPTURE_MAX_GB", "2")) * 1e9)
SWEEP_EVERY = 3600
_last_sweep = 0.0
_lock = threading.Lock()


def enabled():
    return os.environ.get("CAPTURE") == "1" and os.path.isdir(DIR)


def _fail(e):
    sys.stderr.write(f"capture failed: {type(e).__name__}\n")  # the type only: never text


def _append(name, line):
    # one write() on an O_APPEND file: two processes can share a day file without mixing lines
    fd = os.open(os.path.join(DIR, name), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, line.encode())
    finally:
        os.close(fd)


def _rec(kind, now, fields):
    return {"id": f"{int(now * 1000):x}{secrets.token_hex(2)}", "ts": round(now, 3),
            "t": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now)), "kind": kind} | fields


def _day(now):
    return time.strftime("turns-%Y%m%d.jsonl", time.localtime(now))


def _wav16(pcm, rate):
    import io
    import wave
    if rate != 16000:  # the training-set format; the Echo already sends 16 kHz
        import numpy as np
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
        pcm = np.interp(np.arange(0, len(x), rate / 16000), np.arange(len(x)), x).astype(np.int16).tobytes()
    b = io.BytesIO()
    with wave.open(b, "wb") as w:
        w.setnchannels(1), w.setsampwidth(2), w.setframerate(16000)
        w.writeframes(pcm)
    return b.getvalue()


def stt(pcm, rate, **fields):
    """The utterance as received (before the lead-in) and what the recogniser made of it. Never raises."""
    if not enabled():
        return
    try:
        now = time.time()
        rec = _rec("stt", now, {"audio_s": round(len(pcm) / 2 / rate, 2), "rate": rate} | fields)
        wav = rec["wav"] = rec["id"] + ".wav"
        fd = os.open(os.path.join(DIR, wav), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, _wav16(pcm, rate))
        finally:
            os.close(fd)
        _append(_day(now), json.dumps(rec, ensure_ascii=False) + "\n")
        _maybe_sweep()
    except Exception as e:
        _fail(e)


def wake(pcm, **fields):
    """A second-stage wake clip (§12ar), confirmed or not, with its scores: DIR/wake/<id>.wav and a line in
    DIR/wake/wake-YYYYMMDD.jsonl, to train a model on the user's own voice later. Never raises."""
    if not enabled():
        return
    try:
        d = os.path.join(DIR, "wake")
        os.makedirs(d, mode=0o700, exist_ok=True)
        now = time.time()
        rec = _rec("wake", now, {"audio_s": round(len(pcm) / 32000, 2)} | fields)
        wav = rec["wav"] = rec["id"] + ".wav"
        fd = os.open(os.path.join(d, wav), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(fd, _wav16(pcm, 16000))
        finally:
            os.close(fd)
        _append(os.path.join("wake", _day(now).replace("turns-", "wake-")), json.dumps(rec) + "\n")
        _maybe_sweep()
    except Exception as e:
        _fail(e)


def event(**fields):
    """§12bd: CyberTick's line of numbers for one wake or near miss, DIR/wake/wakelog-YYYYMMDD.jsonl (swept with the clips). Never raises."""
    if not enabled():
        return
    try:
        os.makedirs(os.path.join(DIR, "wake"), mode=0o700, exist_ok=True)
        now = time.time()
        _append(os.path.join("wake", _day(now).replace("turns-", "wakelog-")), json.dumps(_rec("wakelog", now, fields)) + "\n")
    except Exception as e:
        _fail(e)


def bridge(**fields):
    """One bridge request: text_in, route, intent/tools, reply. Never raises."""
    if not enabled():
        return
    try:
        now = time.time()
        _append(_day(now), json.dumps(_rec("bridge", now, fields), ensure_ascii=False) + "\n")
        _maybe_sweep()
    except Exception as e:
        _fail(e)


def _maybe_sweep():
    global _last_sweep
    with _lock:
        if time.time() - _last_sweep < SWEEP_EVERY:
            return
        _last_sweep = time.time()
    sweep()


def sweep(now=None, directory=None, max_days=None, max_bytes=None):
    """Delete files older than max_days, then the oldest until the total fits max_bytes. Returns the count deleted."""
    d, now = directory or DIR, now or time.time()
    days, cap = MAX_DAYS if max_days is None else max_days, MAX_BYTES if max_bytes is None else max_bytes
    files = []
    for e in [*os.scandir(d), *(os.scandir(w) if os.path.isdir(w := os.path.join(d, "wake")) else [])]:  # wake/: §12ar
        if e.is_file(follow_symlinks=False):
            s = e.stat()
            files.append((s.st_mtime, s.st_size, e.path))
    files.sort()
    gone, total = 0, sum(s for _, s, _ in files)
    for mtime, size, path in files:
        if now - mtime <= days * 86400 and total <= cap:
            break  # sorted by age: nothing older is left, and the size fits
        try:
            os.unlink(path)
            gone, total = gone + 1, total - size
        except OSError as e:
            _fail(e)
    return gone
