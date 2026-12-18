#!/usr/bin/env python3
"""Dev/test stand-in for the CyberTick backend API v1, serving the unit-test fixtures.

  python3 tools/mock_backend.py [port]     (emulator reaches the Mac at http://10.0.2.2:<port>)

Times in the fixture are shifted to today so the sun arc and phase follow the real clock.
Toggles flip the light in memory. Token: "dev".
"""
import datetime as dt
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

RES = Path(__file__).resolve().parent.parent / "app/src/test/resources"
STATE = json.loads((RES / "state.json").read_text())
PROFILE = json.loads((RES / "profile.json").read_text())
TOKEN = "dev"
FIXTURE_MIDNIGHT = 1794351600  # 2026-11-11 00:00 Europe/Rome (UTC+1)


def shifted(now):
    tz = dt.timezone(dt.timedelta(hours=1))
    midnight = int(dt.datetime.fromtimestamp(now, tz).replace(hour=0, minute=0, second=0).timestamp())
    d = midnight - FIXTURE_MIDNIGHT
    s = json.loads(json.dumps(STATE))
    s["now"] = int(now)
    for o, k in ((s["weather"], "sunrise"), (s["weather"], "sunset"), (s["sun"], "sunrise"), (s["sun"], "sunset"), (s["energy"], "battery_full_at")):
        o[k] += d
    return s


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def authed(self):
        if self.headers.get("Authorization") != f"Bearer {TOKEN}":
            self.send({"error": "unauthorized"}, 401)
            return False
        return True

    def do_GET(self):
        if not self.authed():
            return
        if self.path.startswith("/api/v1/state"):
            return self.send(shifted(time.time()))
        if self.path == "/api/v1/profile":
            return self.send(PROFILE)
        self.send({"error": "not found"}, 404)

    def do_POST(self):
        if not self.authed():
            return
        p = self.path.strip("/").split("/")
        if len(p) == 5 and p[:3] == ["api", "v1", "lights"] and p[4] == "toggle":
            hit = False
            for group in ("lights", "plugs", "quick"):
                for x in STATE["lights"][group]:
                    if x["id"] == p[3]:
                        x["on"] = not x["on"]
                        hit = True
            return self.send({"ok": True} if hit else {"error": "unknown entity"}, 200 if hit else 404)
        self.send({"error": "not found"}, 404)


# ---------------------------------------------------------------- Spesa + Scene (WP B): cucina-app shopping.py / scenes.py
SHOP = [{"uid": "s1", "name": "latte", "done": False}, {"uid": "s2", "name": "uova", "done": False},
        {"uid": "s3", "name": "pane integrale", "done": True}]
SCENES = [{"id": "script.tutto_spento", "name": "Tutto spento", "icon": "power", "available": True},
          {"id": "scene.cena", "name": "Cena", "icon": "dinner", "available": True},
          {"id": "script.film", "name": "Film", "icon": "tv", "available": False}]
PROFILE.setdefault("scenes", [dict(s, confirm=s["icon"] == "power") for s in SCENES])
_wpb_get, _wpb_post = H.do_GET, H.do_POST
# Lists sent to Telegram (HANDOFF §12v), newest first; resend only records a new entry here (no Telegram)
HIST = [{"id": "2", "ts": 1794480000, "message_id": 12, "items": [{"name": n} for n in ("latte", "pane", "6 uova", "mele", "detersivo piatti", "tonno", "acqua frizzante")]},
        {"id": "1", "ts": 1794210000, "message_id": 9, "items": [{"name": n} for n in ("pasta", "passata di pomodoro", "parmigiano")]}]


def _shop_get(self):
    if self.path.startswith("/api/v1/") and not self.authed():
        return
    if self.path == "/api/v1/shopping":
        return self.send({"items": SHOP})
    if self.path == "/api/v1/shopping/history":
        return self.send({"history": HIST})
    if self.path.startswith("/api/v1/state"):
        s = shifted(time.time())
        s.update(shopping={"open": sum(not i["done"] for i in SHOP)}, scenes=SCENES,
                 alerts=[{"id": "binary_sensor.porta_ingresso", "text": "Porta d'ingresso aperta", "level": "warn", "since": int(time.time()) - 300}])
        return self.send(s)
    return _wpb_get(self)


def _shop_post(self):
    p = self.path.strip("/").split("/")
    if p[:3] not in (["api", "v1", "shopping"], ["api", "v1", "scenes"]):
        return _wpb_post(self)
    if not self.authed():
        return
    body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
    if p[2] == "scenes":
        ok = len(p) == 5 and p[4] == "run" and p[3] in {s["id"] for s in SCENES}
        return self.send({"ok": True} if ok else {"error": "not found"}, 200 if ok else 404)
    rest, hit = p[3:], [i for i in SHOP if p[3:] and i["uid"] == p[3]]
    if rest == ["add"]:
        name = " ".join(str(body.get("name", "")).split())
        if not 1 <= len(name) <= 60:
            return self.send({"error": "bad request"}, 400)
        if not any(i["name"].lower() == name.lower() and not i["done"] for i in SHOP):
            SHOP.append({"uid": "s%d" % (len(SHOP) + 100), "name": name, "done": False})
    elif rest == ["clear_done"]:
        SHOP[:] = [i for i in SHOP if not i["done"]]
    elif rest == ["clear_all"]:
        removed = [{"name": i["name"], "done": i["done"]} for i in SHOP]
        SHOP.clear()
        return self.send({"items": SHOP, "removed": removed})
    elif rest == ["restore"]:
        SHOP.extend({"uid": "s%d" % (len(SHOP) + 200 + n), "name": i["name"], "done": bool(i.get("done"))} for n, i in enumerate(body["items"]))
    elif len(rest) == 3 and rest[0] == "history" and (e := next((h for h in HIST if h["id"] == rest[1]), None)):
        names = [i["name"] for i in e["items"]]
        if rest[2] == "resend":
            HIST.insert(0, dict(e, id=str(int(time.time())), ts=int(time.time())))
            return self.send({"ok": True, "count": len(names)})
        add = [n for n in names if not any(i["name"].lower() == n.lower() and not i["done"] for i in SHOP)]
        SHOP.extend({"uid": "s%d" % (len(SHOP) + 300 + n), "name": x, "done": False} for n, x in enumerate(add))
        return self.send({"items": SHOP, "added": len(add), "count": len(names)})
    elif len(rest) == 2 and hit and rest[1] == "done":
        hit[0]["done"] = bool(body.get("done"))
    elif len(rest) == 2 and hit and rest[1] == "remove":
        SHOP.remove(hit[0])
    else:
        return self.send({"error": "not found"}, 404)
    self.send({"items": SHOP})


H.do_GET, H.do_POST = _shop_get, _shop_post

# ---------------------------------------------------------------- Ricette (WP A): the real cucina-app recipes.py on a temp dir
import tempfile  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "cucina-app"))
import recipes  # noqa: E402

recipes.DIR = Path(tempfile.mkdtemp(prefix="mock-recipes-"))
(recipes.DIR / "ragu.json").write_text(json.dumps({
    "id": "ragu", "title": "Ragù alla bolognese", "servings": 4, "total_min": 150, "image": None, "source_url": "https://example.com/ragu",
    "video": None, "ingredients": [recipes.ingredient(t) for t in ("500 g macinato di manzo", "1 carota", "½ bicchiere di vino rosso", "Sale q.b.")],
    "steps": [{"text": "Trita carota, sedano e cipolla e fai appassire il soffritto per 10 minuti.", "timer_s": 600},
              {"text": "Aggiungi la carne e rosola a fuoco vivo."}, {"text": "Sfuma con il vino e lascia evaporare per 5 minuti.", "timer_s": 300},
              {"text": "Cuoci coperto a fuoco basso per 2 ore.", "timer_s": 7200}]}))
H.send_json, H.gate = H.send, lambda self, profile, screen: True
_wpa_get, _wpa_post = H.do_GET, H.do_POST


def _recipes_get(self):
    if self.path.startswith(recipes.PREFIX) and self.authed():
        return recipes.get(self, self.path.split("?")[0], PROFILE, PROFILE) or None
    return None if self.path.startswith(recipes.PREFIX) else _wpa_get(self)


def _recipes_post(self):
    if not self.path.startswith(recipes.PREFIX):
        return _wpa_post(self)
    if self.authed():
        recipes.post(self, self.path, json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}"), PROFILE, PROFILE)


H.do_GET, H.do_POST = _recipes_get, _recipes_post


# ---------------------------------------------------------------- Meteo (WP C): the real cucina-app weather_detail.py on a made-up week
# MOCK_AIR_DOWN=1 answers "air": null (only the air card hides); the radar frame list is RainViewer's own (needs internet).
import os  # noqa: E402

import weather_detail  # noqa: E402

PROFILE["screens"] = list(dict.fromkeys(PROFILE["screens"] + ["meteo", "timer", "scene"]))


def _week(now):
    tz = dt.timezone(dt.timedelta(hours=1))
    day0 = int(dt.datetime.fromtimestamp(now, tz).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    hrs = [day0 + 3600 * i for i in range(168)]
    temp = [9 + 6 * max(0.0, 1 - abs(i % 24 - 14) / 8) for i in range(168)]
    return {"utc_offset_seconds": 3600, "current": {"temperature_2m": 14, "weather_code": 2},
            "hourly": {"time": hrs, "temperature_2m": temp, "weather_code": [61 if 16 <= i % 24 <= 21 else 2 for i in range(168)],
                       "precipitation_probability": [70 if 16 <= i % 24 <= 21 else 10 for i in range(168)],
                       "precipitation": [0.6 if 16 <= i % 24 <= 21 else 0 for i in range(168)],
                       "apparent_temperature": [t - 2 for t in temp], "wind_speed_10m": [14] * 168},
            "daily": {"time": [day0 + 86400 * i for i in range(7)], "weather_code": [61, 3, 0, 1, 2, 95, 71],
                      "temperature_2m_max": [15, 13, 14, 16, 17, 12, 6], "temperature_2m_min": [9, 6, 5, 7, 8, 6, 1],
                      "sunrise": [day0 + 86400 * i + 25320 for i in range(7)], "sunset": [day0 + 86400 * i + 60360 for i in range(7)],
                      "precipitation_probability_max": [80, 20, 0, 0, 10, 90, 60], "precipitation_sum": [6.2, 0, 0, 0, 0.2, 12, 3],
                      "uv_index_max": [2, 3, 3, 3, 3, 1, 1], "wind_speed_10m_max": [24, 10, 8, 9, 12, 40, 20]}}


weather_detail.server.weather_raw = lambda loc: _week(time.time())
weather_detail.fetch_air = lambda loc: (_ for _ in ()).throw(OSError("mock air down")) if os.environ.get("MOCK_AIR_DOWN") else \
    {"european_aqi": 32, "pm2_5": 8, "pm10": 14, "ozone": 61, "grass_pollen": 3, "olive_pollen": 0, "ragweed_pollen": 12}
PROFILE.setdefault("location", {"name": "Senigallia", "lat": 43.716, "lon": 13.209, "tz": "Europe/Rome"})
_wpc_get = H.do_GET


def _weather_get(self):
    if self.path.split("?")[0] in ("/api/v1/weather", "/api/v1/radar"):
        return self.authed() and weather_detail.get(self, self.path.split("?")[0], PROFILE, PROFILE) and None
    return _wpc_get(self)


H.do_GET = _weather_get


# ---------------------------------------------------------------- Lavatrice/asciugatrice (HANDOFF §12at): state.appliances + appliance_events
# MOCK_APPL=<file> with {"washer": {"state": "running", "remaining_min": 72} or {"state": "scheduled", "starts_in_min": 458, "ends_in_min": 628}, "dryer": {"state": "done", "done_ago_min": 25}, "events": [{"id": ..., "speech": ..., "speak": true}]},
# re-read on every poll (edit it to change the machines); without it the keys are absent, like a profile without "appliances".
# MOCK_NO_SOLIS=1: energy not configured (the Energia slot is free for the machines).
_appl_get = H.do_GET


def _appl_state(self):
    if not self.path.startswith("/api/v1/state") or not (os.environ.get("MOCK_APPL") or os.environ.get("MOCK_NO_SOLIS")):
        return _appl_get(self)
    if not self.authed():
        return
    s = shifted(time.time())
    s.update(shopping={"open": sum(not i["done"] for i in SHOP)}, scenes=SCENES)
    if os.environ.get("MOCK_NO_SOLIS"):
        s["energy"] = {"configured": False}
    if os.environ.get("MOCK_APPL"):
        cfg, now = json.loads(Path(os.environ["MOCK_APPL"]).read_text()), time.time()
        iso = lambda t: dt.datetime.fromtimestamp(t, dt.timezone(dt.timedelta(hours=1))).isoformat()
        s["appliances"] = []
        for id_, name in (("washer", "Lavatrice"), ("dryer", "Asciugatrice")):
            c = cfg.get(id_, {})
            st, rem = c.get("state", "idle"), c.get("remaining_min")
            s["appliances"].append({"id": id_, "name": name, "state": st, "program": c.get("program"), "remaining_min": rem if st in ("running", "paused") else None,
                                    "ends_at": iso(now + c["ends_in_min"] * 60) if st == "scheduled" else iso(now + rem * 60) if st == "running" and rem is not None else None, "started_at": None,
                                    "starts_at": iso(now + c["starts_in_min"] * 60) if st == "scheduled" else None,
                                    "done_at": iso(now - c.get("done_ago_min", 0) * 60) if st == "done" else None, "duration_min": None,
                                    "online": st != "offline", "door": None, "problem": c.get("problem"), "updated_at": iso(now)})
        s["appliance_events"] = [dict({"appliance": "washer", "kind": "done", "text": "", "at": iso(now), "speak": True}, **e) for e in cfg.get("events", [])]
    return self.send(s)


H.do_GET = _appl_state


# ---------------------------------------------------------------- Notifiche (HANDOFF §12aw): the real cucina-app notifications.py on a temp file
# MOCK_NOTIF=<file> with [{"id": "a", "title": "Lavatrice finita", "detail": "cotone 40°", "ago_min": 15, "read": false, "type": "appliance_done", "source": "washer"}, ...];
# the "notifications" screen is added to the profile and state.notifications_unread to the state. Reading marks go to a temp file.
if os.environ.get("MOCK_NOTIF"):
    import notifications  # noqa: E402
    notifications.FILE = Path(tempfile.mkdtemp()) / "notifications.json"
    _t0 = time.time()
    notifications.FILE.write_text(json.dumps([{"id": n["id"], "type": n.get("type", "appliance_done"), "source": n.get("source", "washer"), "title": n["title"],
                                               "detail": n.get("detail"), "ts": int(_t0 - n.get("ago_min", 0) * 60), "read": bool(n.get("read"))}
                                              for n in json.loads(Path(os.environ["MOCK_NOTIF"]).read_text())]))
    PROFILE["screens"] = [x for x in PROFILE.get("screens", []) if x not in ("impostazioni", "scene")] + ["notifications", "impostazioni"]  # 5 + Impostazioni: the six tiles of the real cucina profile
    _n_get, _n_post = H.do_GET, H.do_POST

    def _notif_get(self):
        if self.path == "/api/v1/notifications":
            return self.authed() and self.send(notifications.listing()) and None
        if self.path.startswith("/api/v1/state") and not self.authed():
            return
        sent = []
        orig = self.send
        self.send = lambda obj, code=200: sent.append(obj) or orig(dict(obj, notifications_unread=notifications.listing()["unread"]) if isinstance(obj, dict) and "lights" in obj else obj, code)
        try:
            return _n_get(self)
        finally:
            del self.send

    def _notif_post(self):
        if self.path == "/api/v1/notifications/read":
            if not self.authed():
                return
            b = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            return self.send({"ok": True, "unread": notifications.mark_read(b.get("ids"), b.get("all") is True)})
        return _n_post(self)

    H.do_GET, H.do_POST = _notif_get, _notif_post


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    print(f"mock backend on :{port}, token '{TOKEN}'", file=sys.stderr)
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
