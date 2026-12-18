"""Notifiche (HANDOFF §12aw): a persistent log of the house's alerts (washer/dryer done, problems like filter or tank), for the Echo's page.

Profile: the screen "notifications" in "screens" (also gates the routes). Other modules add entries with `add(...)`: one place for new kinds.
GET  /api/v1/notifications       -> {"notifications": [{id, type, source, title, detail, at, read}], "unread": N}  newest first
POST /api/v1/notifications/read  {"ids": ["..."]} marks those read, {"all": true} marks everything -> {"ok": true, "unread": N}
Kept in history/notifications.json (rw volume, like the other histories): at most MAX entries and MAX_DAYS days. /api/v1/state gets "notifications_unread".
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

PREFIX = "/api/v1/notifications"
FILE = Path(os.environ.get("NOTIFICATIONS_FILE", "/app/history/notifications.json"))
MAX, MAX_DAYS = 100, 14
_lock = threading.Lock()
clock = time.time  # tests set it


def _load():
    try:
        data = json.loads(FILE.read_text())
        return [n for n in data if isinstance(n, dict) and "id" in n] if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items):
    tmp = FILE.with_name("." + FILE.name + ".tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False))
    os.replace(tmp, FILE)


def _trim(items, now):
    items = sorted((n for n in items if now - n.get("ts", 0) <= MAX_DAYS * 86400), key=lambda n: -n.get("ts", 0))
    return items[:MAX]


def add(id, kind, source, title, detail, ts):
    """Record one alert (idempotent by id); a failure is logged, never raised: the alert itself already went out."""
    try:
        with _lock:
            items = _load()
            if any(n["id"] == id for n in items):
                return
            items.append({"id": id, "type": kind, "source": source, "title": title, "detail": detail or None, "ts": int(ts), "read": False})
            _save(_trim(items, clock()))
    except OSError as e:
        print("notifications save:", type(e).__name__, file=sys.stderr)


def _public(n):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    at = datetime.fromtimestamp(n["ts"], ZoneInfo("Europe/Rome")).isoformat(timespec="seconds")
    return {"id": n["id"], "type": n.get("type"), "source": n.get("source"), "title": n.get("title", ""), "detail": n.get("detail"),
            "at": at, "read": bool(n.get("read"))}


def listing(now=None):
    with _lock:
        items = _trim(_load(), now or clock())
    return {"notifications": [_public(n) for n in items], "unread": sum(1 for n in items if not n.get("read"))}


def mark_read(ids=None, all_=False):
    with _lock:
        items = _load()
        for n in items:
            if all_ or n["id"] in (ids or ()):
                n["read"] = True
        try:
            _save(items)
        except OSError as e:
            print("notifications save:", type(e).__name__, file=sys.stderr)
    return listing()["unread"]


def state_extras(profile):
    return {"notifications_unread": listing()["unread"]} if "notifications" in profile.get("screens", []) else {}


def get(h, path, dev, profile):
    if path != PREFIX:
        return None
    if h.gate(profile, "notifications"):
        h.send_json(listing())
    return True


def post(h, path, body, dev, profile):
    if path != PREFIX + "/read":
        return None
    if h.gate(profile, "notifications"):
        ids = body.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            ids = None
        if ids is None and body.get("all") is not True:
            raise ValueError("ids or all")
        h.send_json({"ok": True, "unread": mark_read(ids, body.get("all") is True)})
    return True
