"""Spesa (PAGES-SPEC §2): HA's shopping list (`todo.shopping_list`) for CyberTick devices.

Profile: "shopping": {"entity": "todo.shopping_list"} and "spesa" in "screens". Every write answers with the fresh
list ({"items": [...]}), so the device needs no second round trip. Unknown uids are 404 (an offline queue drops
them instead of retrying forever); adding a name that is already open is a no-op (a replayed add lands once).
"""
import html
import json
import os
import sys
import threading
import time
from pathlib import Path

import server
import telegram

PREFIX = "/api/v1/shopping"
_lock = threading.Lock()  # read-modify-write on the list: two replays of one add must land once
# Lists sent to Telegram (HANDOFF §12v): a rw volume of its own (recipes/ lists every *.json as a recipe)
HISTORY_FILE = Path(os.environ.get("SHOPPING_HISTORY", "/app/history/shopping.json"))
HISTORY_MAX = 30
_hist_lock = threading.Lock()


def entity(profile):
    e = (profile.get("shopping") or {}).get("entity")
    return e if isinstance(e, str) and e.startswith("todo.") else None


def items(ent):
    r = server.ha_service("todo", "get_items", {"entity_id": ent, "status": ["needs_action", "completed"]}, True)
    return [{"uid": i["uid"], "name": i["summary"], "done": i["status"] == "completed"}
            for i in r["service_response"][ent]["items"]]


def _mine(h, path, profile):
    """The list entity when the path is ours and the device may use it; False when we already replied 404."""
    if path != PREFIX and not path.startswith(PREFIX + "/"):
        return None
    if not h.gate(profile, "spesa"):
        return False
    ent = entity(profile)
    if not ent:
        h.send_json({"error": "no shopping list"}, 404)
        return False
    return ent


def get(h, path, dev, profile):
    ent = _mine(h, path, profile)
    if ent is None:
        return None
    if ent and path == PREFIX:
        h.send_json({"items": items(ent)})
    elif ent and path == PREFIX + "/history":
        h.send_json({"history": history()})
    elif ent:
        h.send_json({"error": "not found"}, 404)
    return True


def post(h, path, body, dev, profile):
    if path == PREFIX + "/send_telegram":  # outside _lock: a slow Telegram must not hold up the list's writes
        if ent := _mine(h, path, profile):
            code, obj = send_telegram(ent, dev["id"])
            h.send_json(obj, code)
        return True
    parts = path[len(PREFIX) + 1:].split("/")
    if len(parts) == 3 and parts[0] == "history" and parts[2] == "resend":  # outside _lock, as send_telegram
        if _mine(h, path, profile):
            entry = _entry(parts[1])
            code, obj = send_names([i["name"] for i in entry["items"]], dev["id"]) if entry else (404, {"error": "unknown list"})
            h.send_json(obj, code)
        return True
    with _lock:
        return _post(h, path, body, dev, profile)


def _post(h, path, body, dev, profile):
    ent = _mine(h, path, profile)
    if ent is None:
        return None
    if not ent:
        return True
    if not isinstance(body, dict):
        raise TypeError("body must be an object")
    parts = path[len(PREFIX) + 1:].split("/")
    have = items(ent)
    if parts == ["add"]:
        if not isinstance(body["name"], str):
            raise TypeError("name must be a string")
        name = " ".join(body["name"].split())
        if not 1 <= len(name) <= 60:
            raise ValueError("name must be 1-60 characters")
        if not any(i["name"].casefold() == name.casefold() and not i["done"] for i in have):
            server.ha_service("todo", "add_item", {"entity_id": ent, "item": name})
    elif parts == ["clear_done"]:
        if any(i["done"] for i in have):  # HA errors on an empty clear
            server.ha_service("todo", "remove_completed_items", {"entity_id": ent})
    elif parts == ["clear_all"]:  # everything, open and done; the reply's "removed" is what restore takes back
        if have:
            server.ha_service("todo", "remove_item", {"entity_id": ent, "item": [i["uid"] for i in have]})
        h.send_json({"items": items(ent), "removed": [{"name": i["name"], "done": i["done"]} for i in have]})
        return True
    elif parts == ["restore"]:
        got = body.get("items")
        if not isinstance(got, list) or len(got) > 200 or not all(
                isinstance(i, dict) and isinstance(i.get("name"), str) and 1 <= len(i["name"]) <= 60
                and isinstance(i.get("done", False), bool) for i in got):
            raise ValueError("items must be up to 200 {name, done}")
        _add_missing(ent, have, [i["name"] for i in got if not i.get("done")])
        done = [i["name"] for i in got if i.get("done")]
        for name in done:  # HA adds as open: add, then tick the new row
            server.ha_service("todo", "add_item", {"entity_id": ent, "item": name})
        old = {i["uid"] for i in have}
        new = [i for i in items(ent) if i["uid"] not in old and not i["done"]]
        for name in done:
            if row := next((i for i in reversed(new) if i["name"].casefold() == name.casefold()), None):
                new.remove(row)
                server.ha_service("todo", "update_item", {"entity_id": ent, "item": row["uid"], "status": "completed"})
    elif len(parts) == 3 and parts[0] == "history" and parts[2] == "readd":
        entry = _entry(parts[1])
        if not entry:
            h.send_json({"error": "unknown list"}, 404)
            return True
        n = _add_missing(ent, have, [i["name"] for i in entry["items"]])
        h.send_json({"items": items(ent), "added": n, "count": len(entry["items"])})
        return True
    elif len(parts) == 2 and parts[1] in ("done", "remove"):
        if parts[0] not in {i["uid"] for i in have}:
            h.send_json({"error": "unknown item"}, 404)
            return True
        if parts[1] == "done":
            if not isinstance(body.get("done"), bool):
                raise TypeError("done must be true or false")
            server.ha_service("todo", "update_item", {"entity_id": ent, "item": parts[0],
                                                       "status": "completed" if body["done"] else "needs_action"})
        else:
            server.ha_service("todo", "remove_item", {"entity_id": ent, "item": [parts[0]]})
    else:
        h.send_json({"error": "not found"}, 404)
        return True
    h.send_json({"items": items(ent)})
    return True


def _add_missing(ent, have, names):
    """Add the names not already open (one each); how many were added."""
    open_ = {i["name"].casefold() for i in have if not i["done"]}
    n = 0
    for name in names:
        if name.casefold() not in open_:
            open_.add(name.casefold())
            server.ha_service("todo", "add_item", {"entity_id": ent, "item": name})
            n += 1
    return n


def state_extras(profile):
    ent = entity(profile)
    if not ent or "spesa" not in profile.get("screens", []):
        return {}
    return {"shopping": {"open": sum(not i["done"] for i in items(ent))}}


# ---------------------------------------------------------------- Telegram (HANDOFF §12u): read-only on the list

def send_telegram(ent, key):
    """(status, reply) for sending the open items to the house group; at most one send per GAP s per key."""
    return send_names([i["name"] for i in items(ent) if not i["done"]], key)


def send_names(names, key):
    try:
        n, msg = telegram.send_list(names, key)
    except telegram.Wait as w:
        return 429, {"error": f"sent less than {telegram.GAP} s ago", "retry_after": w.seconds}
    except telegram.TelegramError as e:
        return 502, {"error": f"telegram: {e}"}
    if n:
        record(names, msg)
    return 200, {"ok": True, "count": n}


# ---------------------------------------------------------------- history of the lists sent (HANDOFF §12v)

def history():
    """The last HISTORY_MAX sends, newest first: {id, ts, items: [{name, section}], message_id}."""
    try:
        return json.loads(HISTORY_FILE.read_text())
    except (OSError, ValueError):
        return []


def _entry(hid):
    return next((e for e in history() if e["id"] == hid), None)


def record(names, msg, now=time.time):
    """Save one send; a failure is logged, never the send's (it already reached the group)."""
    ts = now()
    entry = {"id": str(int(ts * 1000)), "ts": int(ts), "message_id": (msg or {}).get("message_id"),
             "items": [{"name": n, "section": telegram.section(n)} for n in names]}
    try:
        with _hist_lock:
            data = json.dumps([entry] + history()[:HISTORY_MAX - 1], ensure_ascii=False).encode()
            tmp = HISTORY_FILE.with_name("." + HISTORY_FILE.name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, HISTORY_FILE)
    except OSError as e:
        print("shopping history:", type(e).__name__, e, file=sys.stderr)


def _any_entity():
    """The list of the first device that has Spesa: what the admin button and the CLI send."""
    return next((e for d in server.devices().values() if "spesa" in d.get("screens", []) and (e := entity(d))), None)


def admin_section():
    return ("<h2>Spesa su Telegram</h2><form method=post action=/admin/shopping/telegram>"
            "<button>Manda la lista della spesa su Telegram</button></form>")


def admin_post(h, path, form):
    if path != "/admin/shopping/telegram":
        return None
    ent = _any_entity()
    code, obj = send_telegram(ent, "admin") if ent else (404, {"error": "no device with a shopping list"})
    body = html.escape("La lista è vuota: non ho mandato niente." if obj.get("count") == 0 else
                       f"Mandata su Telegram ({obj['count']} cose)." if code == 200 else f"Errore {code}: {obj['error']}")
    page = f"<!doctype html><meta charset=utf-8><p>{body}</p><p><a href=/admin>‹ admin</a></p>".encode()
    h.send_response(code)
    h.send_header("Content-Type", "text/html; charset=utf-8")
    h.send_header("Content-Length", str(len(page)))
    h.end_headers()
    h.wfile.write(page)
    return True


def cli(args):
    """`python3 server.py telegram-spesa` (in the container: `docker compose exec cucina-app python3 server.py telegram-spesa`)."""
    ent = args.entity or _any_entity()
    if not ent:
        raise SystemExit("no device with a shopping list")
    code, obj = send_telegram(ent, "cli")
    print(json.dumps(obj, ensure_ascii=False))
    return 0 if code == 200 else 1
