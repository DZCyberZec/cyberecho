"""Echo kitchen camera: a photo on Telegram (/cucina) and the live view in Home Assistant (via MediaMTX).

Photo: camera_photo {"req"} goes to the Echo (commands.py); it answers with POST /api/v1/camera/frame?req=<req> (raw JPEG, 2 MB) or
acks the command failed ("closed": privacy on or lens cover closed, "busy": live running). The photo goes only to the private chat of
whoever asked (a group request is answered in private), carries a "Aggiorna" button, and is deleted after 10 minutes.
Live: MediaMTX runs `wget http://127.0.0.1:8099/api/camera/hold` while Home Assistant reads the cucina RTSP path; this request stays open
and keeps camera_live on (renewed every minute) until wget is killed, then camera_live off.
Privacy: JPEG frames live only in RAM (_frames, dropped as soon as sent), never on disk, never logged (sizes at most).
history/camera-log.jsonl: who asked, when, the result; 90 days.
shortcut: two overlapping live holds (two MediaMTX runs): the first to end switches the camera off, the other renews it within a minute.
"""
import ipaddress
import json
import os
import re
import secrets
import select
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import commands
import server
import telegram

DEVICE = os.environ.get("ECHO_CAMERA_DEVICE", "cucina")
WAIT, POLL = 12.0, 0.2          # seconds to wait for a photo, poll step
RENEW, TICK, CAP = 60.0, 1.0, 2 * 3600  # live: renew camera_live, check the client, hard stop
KEEP_S, DROP_S, LOG_DAYS = 600, 47 * 3600, 90  # delete a photo after 10 min; Telegram refuses after 48 h
MAX_FRAME = 2 * 1024 * 1024
TEXTS = {"closed": "La camera dell'Echo è chiusa", "timeout": "L'Echo non risponde, riprova tra poco", "offline": "L'Echo non risponde, riprova tra poco",
         "busy": "La camera è accesa dal vivo nell'app Home Assistant: guardala lì", "busy_here": "Un attimo, sto già scattando una foto",
         "error": "Non sono riuscito a fare la foto"}
HINT = "Per la foto della cucina scrivimi in privato (apri il bot e premi Avvia), poi /cucina."
clock = time.time  # tests replace it
_frames = {}  # req -> JPEG bytes (None until it arrives): the only place a frame lives
_lock = threading.Lock()  # one capture at a time
_log_lock = threading.Lock()


# ---------------------------------------------------------------- log (no image data, ever)

def _log_file():
    return Path(telegram.OFFSET_FILE).with_name("camera-log.jsonl")


def _stamp(ts):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


def _at(line):
    try:
        return str(json.loads(line)["at"])
    except (ValueError, KeyError, TypeError):
        return ""


def _log(**ev):
    """Append one event; lines older than 90 days go (the file is tiny, so it is rewritten whole)."""
    cut = _stamp(clock() - LOG_DAYS * 86400)
    try:
        with _log_lock:
            f = _log_file()
            old = f.read_text().splitlines() if f.exists() else []
            keep = [l for l in old if _at(l) >= cut]  # a damaged line goes too
            tmp = f.with_name(".camera-log.tmp")
            tmp.write_text("\n".join(keep + [json.dumps({"at": _stamp(clock()), **ev}, ensure_ascii=False)]) + "\n")
            os.replace(tmp, f)
    except (OSError, ValueError, AttributeError) as e:
        print("camera log:", type(e).__name__, file=sys.stderr)


# ---------------------------------------------------------------- one photo

def _capture():
    dev = server.devices().get(DEVICE)
    if not dev:
        return None, "offline"
    req = secrets.token_hex(6)
    _frames[req] = None
    try:
        cid = commands.enqueue(dev, "camera_photo", {"req": req}, 20)["id"]
        end = time.monotonic() + WAIT
        while time.monotonic() < end:
            if _frames[req]:
                return _frames[req], "ok"
            with commands.COND:
                c = next((c for c in commands.QUEUE.get(dev["id"], []) if c["id"] == cid), None)
                st, detail = (c["status"], c["detail"]) if c else ("expired", "")
            if st == "failed":
                return None, detail if detail in ("closed", "busy") else "error"
            if st in ("expired", "superseded"):
                return None, "timeout"
            time.sleep(POLL)
        return None, "timeout"
    finally:
        _frames.pop(req, None)


def photo(viewer):
    """(JPEG bytes or None, reason): ok, closed, busy (Echo live), busy_here, timeout, offline, error. viewer: {"name", "tg_user"}."""
    if _lock.acquire(blocking=False):
        try:
            jpeg, why = _capture()
        except Exception as e:  # the answer must come even when the queue breaks
            print("camera photo:", type(e).__name__, e, file=sys.stderr)
            jpeg, why = None, "error"
        finally:
            _lock.release()
    else:
        jpeg, why = None, "busy_here"
    _log(kind="photo", who=viewer.get("name"), tg_user=viewer.get("tg_user"), result=why)
    return jpeg, why


def frame(h, dev):
    """POST /api/v1/camera/frame?req=<req>: the Echo's JPEG for a photo being awaited."""
    req = urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query).get("req", [""])[0]
    if dev["id"] != DEVICE or _frames.get(req, 1) is not None:  # not the camera, not awaited, or already answered
        return h.send_json({"error": "not found"}, 404)
    jpeg = h.read_raw(MAX_FRAME)
    if not jpeg.startswith(b"\xff\xd8"):
        return h.send_json({"error": "not a jpeg"}, 400)
    if _frames.get(req, 1) is not None:  # answered or given up while the body arrived
        return h.send_json({"error": "not found"}, 404)
    _frames[req] = jpeg
    h.send_json({"ok": True})


# ---------------------------------------------------------------- live hold for MediaMTX

def _loopback(h):
    if any(h.headers.get(x) for x in ("X-Forwarded-For", "Forwarded", "CF-Connecting-IP")):
        return False
    try:
        return ipaddress.ip_address(h.client_address[0]).is_loopback
    except ValueError:
        return False


def _gone(conn, secs):
    """True when the client hung up (wget was killed); waits up to `secs` otherwise."""
    try:
        return bool(select.select([conn], [], [], secs)[0]) and not conn.recv(4096)
    except OSError:
        return True


def hold(h):
    """GET /api/camera/hold (loopback only): camera on while this request stays open."""
    if not _loopback(h):
        return h.send_json({"error": "loopback only"}, 403)
    dev = server.devices().get(DEVICE)
    if not dev:
        return h.send_json({"error": "no camera device"}, 404)
    on = lambda v, ttl: commands.enqueue(dev, "camera_live", {"on": v}, ttl)
    on(True, 30)
    h.send_response(200)
    h.send_header("Content-Type", "text/plain")
    h.send_header("Connection", "close")  # no Content-Length: the answer never ends
    h.end_headers()
    h.close_connection = True
    t0 = time.monotonic()
    nxt = t0 + RENEW
    _log(kind="live", who="Home Assistant", tg_user=None, event="start")
    try:
        while time.monotonic() - t0 < CAP and not _gone(h.connection, TICK):
            if time.monotonic() >= nxt:
                on(True, 30)
                nxt += RENEW
    finally:
        on(False, 60)
        _log(kind="live", who="Home Assistant", tg_user=None, event="end", seconds=int(time.monotonic() - t0))


# ---------------------------------------------------------------- Telegram

_pending = []  # {"chat_id", "message_id", "at"}: photos to delete (ids only), also in history/camera-deletes.json
_plock = threading.RLock()


def _pfile():
    return Path(telegram.OFFSET_FILE).with_name("camera-deletes.json")


def _save():
    try:
        tmp = _pfile().with_name(".camera-deletes.tmp")
        tmp.write_text(json.dumps(_pending))
        os.replace(tmp, _pfile())
    except OSError as e:  # a restart then forgets them: they stay in the chat
        print("camera deletes:", type(e).__name__, file=sys.stderr)


def _load():
    try:
        got = json.loads(_pfile().read_text())
    except (OSError, ValueError):
        got = []
    with _plock:
        _pending[:] = [e for e in got if isinstance(e, dict) and {"chat_id", "message_id", "at"} <= set(e)] if isinstance(got, list) else []


def sweep():
    """Delete the photos older than 10 minutes; one already gone (or past Telegram's 48 h) just leaves the list."""
    now = clock()
    with _plock:
        for e in [e for e in _pending if now - e["at"] >= KEEP_S]:
            if now - e["at"] < DROP_S:
                try:
                    telegram.api("deleteMessage", {"chat_id": e["chat_id"], "message_id": e["message_id"]})
                except telegram.TelegramError as ex:
                    if str(ex).startswith("unreachable"):
                        continue  # Telegram could not be reached: try again in 15 s
            _pending.remove(e)
        _save()


def start():
    """Load the pending deletes and sweep every 15 s (a restart still deletes what was sent before it)."""
    _load()

    def run():
        while True:
            time.sleep(15)
            try:
                sweep()
            except Exception as e:
                print("camera sweep:", type(e).__name__, e, file=sys.stderr)

    threading.Thread(target=run, name="camera-sweep", daemon=True).start()


def _forget(chat_id, message_id):
    with _plock:
        _pending[:] = [e for e in _pending if (e["chat_id"], e["message_id"]) != (chat_id, message_id)]
        _save()


def is_command(msg):
    """/cucina, /cucina@thisbot, with trailing spaces."""
    m = re.fullmatch(r"/cucina(@\w+)?\s*", msg.get("text") or "")
    return bool(m) and (not m[1] or telegram._mentions_bot(msg))


def on_command(msg):
    """The requester must be in the group (or the group itself); the work runs on its own thread. Returns that thread."""
    if not (msg.get("from") or {}).get("id") or not telegram._authorised(msg):
        return None
    t = threading.Thread(target=_answer, args=(msg["from"], str(msg["chat"]["id"]) == telegram.chat() and msg["chat"]["id"]), daemon=True)
    t.start()
    return t


def on_callback(q):
    """The "Aggiorna" button: a new photo (same button), then the old message goes."""
    u = q.get("from") or {}
    ok = bool(u.get("id")) and not u.get("is_bot") and telegram._authorised({"chat": {"type": "private", "id": u["id"]}, "from": u})
    telegram.api("answerCallbackQuery", {"callback_query_id": q["id"]})
    if not ok:
        return None
    t = threading.Thread(target=_answer, args=(u, False, (q.get("message") or {}).get("message_id")), daemon=True)
    t.start()
    return t


def _answer(user, group, old=None):
    """Photo (or the reason) to the user's private chat; if that fails and the request came from the group, a text hint there."""
    uid = user["id"]
    jpeg, why = photo({"name": user.get("first_name") or "?", "tg_user": uid})
    try:
        if jpeg:
            kb = json.dumps({"inline_keyboard": [[{"text": "🔄 Aggiorna", "callback_data": "cam:r"}]]})
            msg = telegram.api_upload("sendPhoto", {"chat_id": uid, "caption": "Cucina · " + time.strftime("%H:%M", time.localtime(clock())),
                                                    "reply_markup": kb}, "photo", "cucina.jpg", jpeg)
            with _plock:
                _pending.append({"chat_id": uid, "message_id": msg["message_id"], "at": clock()})
                _save()
            if old:
                _forget(uid, old)
                try:
                    telegram.api("deleteMessage", {"chat_id": uid, "message_id": old})
                except telegram.TelegramError:
                    pass
        else:
            telegram.api("sendMessage", {"chat_id": uid, "text": TEXTS.get(why, TEXTS["error"])})
    except telegram.TelegramError as e:
        print("camera telegram:", e, file=sys.stderr)
        if group:
            try:
                telegram.api("sendMessage", {"chat_id": group, "text": HINT})
            except telegram.TelegramError:
                pass
