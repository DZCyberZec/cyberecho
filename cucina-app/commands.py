"""Commands from the server to a device (S2; contract in cybertickos/ACCESSO-DOPO-FLASH.md).

A command is queued by the operator (/admin form, `server.py command`, or POST /api/commands with the HA token) and reaches the
device in the heartbeat reply or on GET /api/v1/commands?wait=N (long poll). The device confirms it with POST .../ack. Only the
names in SPEC exist and their arguments are validated here: the device never receives free text to execute.

shortcut: the queue is in memory, so a restart of the server drops pending commands (they live 5 min by default); persist it if that hurts.
"""
import hmac
import html
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import server

TTL_DEFAULT, TTL_MIN, TTL_MAX = 300, 10, 3600
KEEP, MAX_TRIES, MAX_WAIT = 20, 5, 25  # finished commands kept per device, deliveries before giving up, long poll seconds
QUEUE = {}  # device id -> [command dicts], oldest first
COND = threading.Condition()
PREFIX = "/api/v1/commands"


def _bool(a):
    return set(a) == {"on"} and isinstance(a["on"], bool)


SPEC = {  # name -> args validator (profile -> args -> bool)
    "restart_app": lambda p, a: a == {},
    "reboot": lambda p, a: a == {},
    "screen": lambda p, a: _bool(a),
    "adb": lambda p, a: _bool(a),
    "brightness": lambda p, a: set(a) == {"pct"} and (a["pct"] == "auto" or isinstance(a["pct"], int) and not isinstance(a["pct"], bool) and 1 <= a["pct"] <= 100),
    "open": lambda p, a: set(a) == {"page"} and a["page"] in p.get("screens", []),
    "camera_photo": lambda p, a: set(a) == {"req"} and isinstance(a["req"], str) and re.fullmatch(r"[0-9a-f]{12}", a["req"]) is not None,
    "camera_live": lambda p, a: _bool(a),
    "ring_stop": lambda p, a: a == {},  # silence the alarm/timer that is ringing
    "ring_snooze": lambda p, a: set(a) == {"min"} and isinstance(a["min"], int) and not isinstance(a["min"], bool) and 1 <= a["min"] <= 60,
}


def args_from_text(name, text):
    """CLI / form text -> args: 'on'|'off', '40'|'auto', a page id."""
    text = (text or "").strip()
    if name == "brightness":
        if not (text == "auto" or text.isascii() and text.isdigit()):
            raise ValueError("brightness: 1-100 or auto")
        return {"pct": text if text == "auto" else int(text)}
    if name == "open":
        return {"page": text}
    if name in ("screen", "adb", "camera_live"):
        if text not in ("on", "off"):
            raise ValueError("on or off")
        return {"on": text == "on"}
    return {}


def _expire(dev_id, now):
    for c in QUEUE.get(dev_id, []):
        if c["status"] == "pending" and c["expires"] <= now:
            c["status"] = "expired"


def enqueue(dev, name, args, ttl=TTL_DEFAULT):
    """The pending command for this (device, name, args); a different pending one with the same name is superseded."""
    if name not in SPEC or not isinstance(args, dict) or not SPEC[name](dev, args):
        raise ValueError("bad command")
    if isinstance(ttl, bool) or not isinstance(ttl, int) or not TTL_MIN <= ttl <= TTL_MAX:
        raise ValueError("bad ttl")
    now = time.time()
    with COND:
        q = QUEUE.setdefault(dev["id"], [])
        _expire(dev["id"], now)
        for c in q:
            if c["status"] == "pending" and c["name"] == name:
                if c["args"] == args:
                    c["expires"] = max(c["expires"], now + ttl)
                    return _public(c, now)
                c["status"] = "superseded"
        c = {"id": secrets.token_hex(6), "name": name, "args": args, "at": now, "expires": now + ttl, "status": "pending",
             "tries": 0, "detail": ""}
        q.append(c)
        while len(q) > KEEP:
            q.pop(next(i for i, x in enumerate(q) if x["status"] != "pending"))  # at most one pending per name: never all pending
        COND.notify_all()
        return _public(c, now)


def _public(c, now):
    return {"id": c["id"], "name": c["name"], "args": c["args"], "expires_in": int(c["expires"] - now)}


def _live(dev_id, now):
    _expire(dev_id, now)
    return [c for c in QUEUE.get(dev_id, []) if c["status"] == "pending"]


def deliver(dev_id, wait=0):
    """Pending commands for the device (after waiting up to `wait` s for one). Each delivery counts: 5 unconfirmed = failed."""
    with COND:
        if wait:
            COND.wait_for(lambda: _live(dev_id, time.time()), wait)
        now, out = time.time(), []
        for c in _live(dev_id, now):
            c["tries"] += 1
            if c["tries"] > MAX_TRIES:
                c.update(status="failed", detail="not confirmed")
            else:
                out.append(_public(c, now))
        return out


def ack(dev_id, cid, status, detail=""):
    """Final status of the command, or None if the id is unknown. The first answer wins; repeats change nothing."""
    with COND:
        _expire(dev_id, time.time())
        c = next((c for c in QUEUE.get(dev_id, []) if c["id"] == cid), None)
        if c and c["status"] == "pending":
            c.update(status=status, detail=detail[:200])
        return c and c["status"]


# ---------------------------------------------------------------- device side

def get(h, path, dev, profile):
    if path != PREFIX:
        return None
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query)
    wait = int(q.get("wait", ["0"])[0])
    if not 0 <= wait <= MAX_WAIT:
        raise ValueError("wait")
    h.send_json({"commands": deliver(dev["id"], wait)})
    return True


def post(h, path, body, dev, profile):
    parts = path.split("/")  # '', api, v1, commands, <id>, ack
    if not path.startswith(PREFIX + "/") or len(parts) != 6 or parts[5] != "ack":
        return None
    if not isinstance(body, dict) or body.get("status") not in ("done", "failed") or not isinstance(body.get("detail", ""), str):
        raise ValueError("bad ack")
    st = ack(dev["id"], parts[4], body["status"], body.get("detail", ""))
    h.send_json({"error": "unknown command"}, 404) if st is None else h.send_json({"ok": True, "status": st})
    return True


def heartbeat_extras(profile):
    return {"commands": deliver(profile["id"])}


# ---------------------------------------------------------------- operator side

def lan_post(h, path):
    """POST /api/commands {device, name, args, ttl}, Bearer = the HA token (the one cucina-app itself uses)."""
    if path != "/api/commands":
        return None
    try:
        want = server.Path(server.TOKEN_FILE).read_text().strip()
    except OSError:
        want = ""
    got = h.headers.get("Authorization", "")
    if not want or not hmac.compare_digest(got.encode(), ("Bearer " + want).encode()):
        return h.deny("Bearer") or True
    b = h.read_body()
    dev = server.devices().get(b["device"]) if isinstance(b, dict) and isinstance(b.get("device"), str) else None
    if not dev:
        return h.send_json({"error": "unknown device"}, 404) or True
    c = enqueue(dev, b.get("name"), b.get("args", {}), b.get("ttl", TTL_DEFAULT))
    h.send_json({"ok": True, "id": c["id"], "expires_in": c["expires_in"]})
    return True


def admin_section():
    e = html.escape
    now = time.time()
    names = "".join(f"<option>{n}</option>" for n in SPEC)
    out = ["<h2>Comandi</h2><p>Arrivano al dispositivo entro 60 s (subito col long poll). Valore: on|off (screen, adb), 1-100|auto "
           "(brightness), id pagina (open).</p>"]
    for d in server.devices().values():
        rows = "".join(f"<tr><td>{c['id']}<td>{e(c['name'])} {e(str(c['args']))}<td>{e(c['status'])}<td>{e(c['detail'])}"
                       f"<td>{int(now - c['at'])} s fa</tr>" for c in reversed(QUEUE.get(d["id"], [])))
        out.append(f"<h3>{e(d['id'])}</h3><form method=post action=/admin/command>"
                   f"<input type=hidden name=device value='{e(d['id'])}'><select name=name>{names}</select> "
                   f"<input name=value size=10> <button>Accoda</button></form><table>{rows}</table>")
    return "".join(out)


def admin_post(h, path, form):
    if path != "/admin/command":
        return None
    dev = server.devices().get(form.get("device"))
    if not dev:
        h.send_json({"error": "unknown device"}, 404)
        return True
    name = form.get("name")
    enqueue(dev, name, args_from_text(name, form.get("value")))
    h.redirect("/admin")
    return True


# ---------------------------------------------------------------- CLI

HOST_TOKEN = "/opt/cyberecho/homeassistant/bridge_token"  # where the HA token cucina-app uses lives on cyberhub


def cli(args):
    import json
    try:
        body = {"device": args.device, "name": args.name, "args": args_from_text(args.name, args.value), "ttl": args.ttl}
        path = args.token_file or (server.TOKEN_FILE if server.Path(server.TOKEN_FILE).exists() else HOST_TOKEN)  # /run/ha_token is the container's path
        token = server.Path(path).read_text().strip()
    except (ValueError, OSError) as e:
        raise SystemExit(f"error: {e}")
    req = urllib.request.Request(args.url + "/api/commands", data=json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            print(r.read().decode())
    except urllib.error.HTTPError as ex:
        raise SystemExit(f"{ex.code} {ex.read().decode()}")
    except OSError as ex:
        raise SystemExit(f"error: cannot reach {args.url}: {ex}")
