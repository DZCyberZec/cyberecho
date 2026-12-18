"""Scene e casa (PAGES-SPEC §6): run the profile's HA scenes/scripts, and the alerts shown on Home.

Profile ("scene" in "screens"):
  "scenes": [{"id": "script.tutto_spento", "name": "Tutto spento", "icon": "power", "confirm": true}, ...]
  "alerts": [{"id": "binary_sensor.porta_ingresso", "when": "on", "text": "...", "after_s": 120, "level": "warn"}, ...]
Only ids listed in the profile can be run (else 404). States come from server.ha_snapshot's shared 2 s cache.
"""
import time
from datetime import datetime

import server

PREFIX = "/api/v1/scenes/"
LEVELS = {"warn": 0, "info": 1}  # most severe first


def _scenes(profile):
    return [s for s in profile.get("scenes") or [] if isinstance(s, dict) and str(s.get("id", "")).split(".")[0] in ("scene", "script")]


def post(h, path, body, dev, profile):
    if not path.startswith(PREFIX):
        return None
    if not h.gate(profile, "scene"):
        return True
    parts = path[len(PREFIX):].split("/")
    if len(parts) != 2 or parts[1] != "run" or parts[0] not in {s["id"] for s in _scenes(profile)}:
        h.send_json({"error": "not found"}, 404)
        return True
    server.ha_service(parts[0].split(".")[0], "turn_on", {"entity_id": parts[0]})
    server._ha_cache["at"] = 0  # the lights it changed show on the next state
    h.send_json({"ok": True})
    return True


def _states(profile):
    now = int(time.time())
    server.ha_snapshot(now, profile)  # fills the shared cache that build_state reads right after
    data = server._ha_cache["data"]
    if not data["ok"]:
        raise OSError("home assistant unreachable")  # skip our keys rather than report everything unavailable
    return {s["entity_id"]: s for s in data["states"]}, now


def _since(s):
    return int(datetime.fromisoformat(s["last_changed"]).timestamp())


def alerts(profile, by, now):
    out = []
    for a in profile.get("alerts") or []:
        s = by.get(a.get("id"))
        if not s or s["state"] != str(a.get("when", "on")):
            continue
        since = _since(s)
        if now - since >= int(a.get("after_s") or 0):
            out.append({"id": a["id"], "text": a.get("text") or a["id"], "level": a.get("level") or "info", "since": since})
    return sorted(out, key=lambda x: (LEVELS.get(x["level"], 2), x["since"]))


def state_extras(profile):
    if "scene" not in profile.get("screens", []) or not (profile.get("scenes") or profile.get("alerts")):
        return {}
    by, now = _states(profile)
    return {"scenes": [{"id": s["id"], "name": s.get("name") or s["id"], "icon": s.get("icon") or "scene",
                        "available": by.get(s["id"], {}).get("state", "unavailable") != "unavailable"} for s in _scenes(profile)],
            "alerts": alerts(profile, by, now)}
