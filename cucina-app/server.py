#!/usr/bin/env python3
"""Kitchen home screen ("Cielo vivo") backend: static files + JSON state from Home Assistant and Open-Meteo.

stdlib only. The HA token is read from HA_TOKEN_FILE on each call and never sent to the page or logged.
"""
import argparse
import base64
import fnmatch
import hashlib
import hmac
import html
import importlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

if __name__ == "__main__":
    sys.modules["server"] = sys.modules[__name__]  # feature modules `import server` and get these very helpers, not a second copy

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
CFG = json.loads(Path(os.environ.get("CUCINA_CONFIG", ROOT / "config.json")).read_text())
HA_URL = os.environ.get("HA_URL", "http://127.0.0.1:8123").rstrip("/")
TOKEN_FILE = os.environ.get("HA_TOKEN_FILE", "/run/ha_token")
PAGES = {"/", "/energia", "/luci", "/telecamere", "/ricette", "/spesa", "/impostazioni"}
WEATHER_TTL = 900
DEVICES_DIR = Path(os.environ.get("CUCINA_DEVICES", ROOT / "devices"))
PROFILES_DIR = ROOT / "profiles"  # templates for `add-device`
APPS_DIR = Path(os.environ.get("CUCINA_APPS", ROOT / "apps"))
# The voice bridge's bearer secret: only /api/v1/voice-secret sends it, to devices whose profile has "voice". Never in profiles or logs.
BRIDGE_SECRET_FILE = os.environ.get("BRIDGE_SECRET_FILE", "/run/bridge_secret")
ADMIN_HASH = os.environ.get("ADMIN_PASSWORD_HASH") or CFG.get("admin_password_hash") or ""  # "scrypt:<salt hex>:<hash hex>"
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_NUM = (int, float)
# What a heartbeat may carry (contract: ACCESSO-DOPO-FLASH.md). Anything else, or the wrong type, is dropped.
HB_TYPES = {"app_version": str, "version_code": int, "uptime": _NUM, "battery": _NUM, "charging": bool, "temps": dict,
            "screen_on": bool, "brightness": int, "foreground": str, "ip": str, "wifi_rssi": int, "free_mem_mb": int,
            "tailscale_ip": str, "last_crash": str, "ota": str}
HB_KEYS = tuple(HB_TYPES)
HEARTBEATS = {}  # device id -> last heartbeat, in memory only
ONLINE_S = 300  # no heartbeat for 5 min = "non risponde"
STARTED = time.time()

# Feature modules (cucina-app/<name>.py), all optional; a missing file is skipped. Each may define:
#   get(handler, path, device, profile)         GET  /api/v1/...  -> None = not mine (fall through), else it has replied
#   post(handler, path, body, device, profile)  POST /api/v1/...  -> same; body is the parsed JSON (<= 4096 bytes)
#   state_extras(profile) -> dict               merged into /api/v1/state (core keys win; an error skips the module)
#   admin_section() -> html str                 appended to /admin (escape it yourself)
#   admin_post(handler, path, form) -> None|True  POST /admin/... (Basic auth + same-origin checked), form = dict of fields
#   heartbeat_extras(profile) -> dict           merged into the reply of POST /api/v1/heartbeat
#   lan_post(handler, path) -> None|True        POST /api/... from the LAN, no device token: the module authenticates and reads the body
# `device` and `profile` are the same dict (the device file is the profile). Helpers: Handler.send_json/read_body/gate/
# ha_down/redirect, ha(), ha_service(), HA_ERRORS. Errors a module raises become 413 / 400 / 502 (see Handler.fail).
V1_MODULES = ["recipe_search", "recipes", "shopping", "scenes", "cameras", "weather_detail", "radio", "commands", "appliances", "notifications"]
ADMIN_SECTIONS = []  # callables () -> html str; filled from the modules' admin_section
HA_ERRORS = (urllib.error.URLError, OSError)
_MODS = {}  # name -> module or None

# ---------------------------------------------------------------- sky

PALETTES = {
    ("dawn", "clear"): ("#1E3F66", "#3D6C99", "#C88A5E"),
    ("dawn", "cloudy"): ("#2A3646", "#465468", "#7A6A62"),
    ("day", "clear"): ("#0E3F6E", "#1F67A0", "#4B92C4"),
    ("day", "cloudy"): ("#2A3A4A", "#3E5163", "#5B6C7C"),
    ("dusk", "clear"): ("#1A1B38", "#3A2440", "#6A3328"),
    ("dusk", "cloudy"): ("#22233A", "#3A3046", "#5A3A38"),
    ("night", "clear"): ("#05080F", "#0A1022", "#121A30"),
    ("night", "cloudy"): ("#0A0E18", "#121828", "#1A2234"),
    ("night", "rain"): ("#0B1018", "#111A26", "#18243A"),
}
DAY_RAIN = ("#151E2A", "#1E2C3C", "#273A4E")  # dawn, day and dusk share it


def sky_phase(now, sunrise, sunset):
    if sunrise - 1800 <= now < sunrise + 7200:
        return "dawn"
    if sunset - 3600 <= now < sunset + 1800:
        return "dusk"
    if sunrise + 7200 <= now < sunset - 3600:
        return "day"
    return "night"


def sky_kind(code):
    if code is None:
        return "cloudy"
    if code <= 2:
        return "clear"
    if 51 <= code <= 67 or 80 <= code <= 82 or code >= 95:  # drizzle, rain, showers, thunderstorm
        return "rain"
    return "cloudy"


def sky_colors(phase, kind):
    return list(PALETTES.get((phase, kind), DAY_RAIN))


# ---------------------------------------------------------------- weather

DESC = {0: "Sereno", 1: "Poco nuvoloso", 2: "Parzialmente nuvoloso", 3: "Coperto", 45: "Nebbia", 48: "Nebbia",
        51: "Pioviggine", 53: "Pioviggine", 55: "Pioviggine fitta", 56: "Pioviggine gelata", 57: "Pioviggine gelata",
        61: "Pioggia leggera", 63: "Pioggia", 65: "Pioggia forte", 66: "Pioggia gelata", 67: "Pioggia gelata",
        71: "Neve debole", 73: "Neve", 75: "Neve forte", 77: "Nevischio", 80: "Rovesci", 81: "Rovesci",
        82: "Rovesci forti", 85: "Rovesci di neve", 86: "Rovesci di neve", 95: "Temporale",
        96: "Temporale con grandine", 99: "Temporale con grandine"}


def icon_for(code):
    if code is None:
        return "cloud"
    if code <= 1:
        return "sun"
    if code == 2:
        return "partly"
    if code in (45, 48):
        return "fog"
    if 71 <= code <= 77 or code in (85, 86):
        return "snow"
    if code >= 95:
        return "storm"
    return "rain" if sky_kind(code) == "rain" else "cloud"


def hhmm(ts, off):
    return time.strftime("%H:%M", time.gmtime(ts + off))


def build_weather(raw, now):
    """Open-Meteo answer (timeformat=unixtime) -> what the page shows. Hours and 'today' move with `now`."""
    off = raw.get("utc_offset_seconds", 0)
    d, h, cur = raw["daily"], raw["hourly"], raw["current"]
    i = next((k for k, t in enumerate(d["time"]) if t <= now < t + 86400), 0)
    code = cur.get("weather_code")
    hours = [k for k, t in enumerate(h["time"]) if t > now][:6]
    rain_until = None
    if sky_kind(code) == "rain":
        dry = next((h["time"][k] for k, t in enumerate(h["time"]) if now < t <= now + 12 * 3600
                    and sky_kind(h["weather_code"][k]) != "rain"), None)
        rain_until = hhmm(dry, off) if dry else None
    tom = i + 1 if i + 1 < len(d["time"]) else None
    return {
        "temp": round(cur["temperature_2m"]), "code": code, "desc": DESC.get(code, ""), "icon": icon_for(code),
        "max": round(d["temperature_2m_max"][i]), "min": round(d["temperature_2m_min"][i]),
        "rain_until": rain_until,
        "hourly": [{"h": hhmm(h["time"][k], off)[:2], "temp": round(h["temperature_2m"][k]),
                    "icon": icon_for(h["weather_code"][k]), "rain": sky_kind(h["weather_code"][k]) == "rain",
                    "night": not (d["sunrise"][i] <= h["time"][k] < d["sunset"][i])} for k in hours],
        "tomorrow": None if tom is None else {
            "desc": DESC.get(d["weather_code"][tom], ""), "icon": icon_for(d["weather_code"][tom]),
            "max": round(d["temperature_2m_max"][tom]), "min": round(d["temperature_2m_min"][tom]),
            "pop": d.get("precipitation_probability_max", [None] * len(d["time"]))[tom]},
        "sunrise": d["sunrise"][i], "sunset": d["sunset"][i], "utc_offset": off,
    }


def coherent(raw):
    """Precipitation codes that the amount and the probability both deny become overcast, in place. best_match takes
    weather_code from ICON-D2, which says "Rovesci" for a trace, but the probability from the ensemble (13 %): Home,
    Meteo and the voice must not say rain over a dry hour. A trace is <= 0.1 mm; a missing amount leaves the code alone."""
    def dry(code, mm, pop):
        return code is not None and code >= 51 and mm is not None and mm <= 0.1 and (pop is None or pop < 30)

    h, d, cur = raw["hourly"], raw["daily"], raw["current"]
    hp = h.get("precipitation_probability") or [None] * len(h["time"])
    for codes, mms, pops in ((h["weather_code"], h.get("precipitation"), hp),
                             (d["weather_code"], d.get("precipitation_sum"),
                              d.get("precipitation_probability_max") or [None] * len(d["time"]))):
        for k, code in enumerate(codes):
            if mms and dry(code, mms[k], pops[k]):
                codes[k] = 3
    k = next((k for k, t in enumerate(h["time"]) if t <= cur.get("time", -1) < t + 3600), None)
    if k is not None and dry(cur.get("weather_code"), cur.get("precipitation"), hp[k]):
        cur["weather_code"] = 3
    return raw


_weather, _wlock = {}, threading.Lock()  # one entry per (lat, lon)


WEATHER_MODEL_FILE = os.environ.get("WEATHER_MODEL_FILE", "/app/weather/model")


def weather_model():
    """Open-Meteo model picked by cyberecho-wxscore (one word in a file; delete the file to go back to best_match)."""
    try:
        m = open(WEATHER_MODEL_FILE).read().strip()
    except OSError:
        return "best_match"
    return m if re.fullmatch(r"[a-z0-9_]{1,40}", m) else "best_match"


def _open_meteo(loc, model):
    q = urllib.parse.urlencode({
        "latitude": loc["lat"], "longitude": loc["lon"], "timezone": loc.get("tz", "Europe/Rome"), "timeformat": "unixtime",
        "forecast_days": 7, "current": "temperature_2m,weather_code,precipitation",  # 7 days and the extras: weather_detail.py's Meteo page
        "hourly": "temperature_2m,weather_code,precipitation_probability,precipitation,apparent_temperature,wind_speed_10m,uv_index",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_probability_max,"
                 "precipitation_sum,uv_index_max,wind_speed_10m_max", "models": model})
    with urllib.request.urlopen("https://api.open-meteo.com/v1/forecast?" + q, timeout=15) as r:
        return json.load(r)


def fill_gaps(raw, base):
    """Holes (null) in `raw` come from `base`: a short-range model (ICON-2I: 3 days, no probability) keeps the Meteo page complete."""
    for sec in ("current", "hourly", "daily"):
        for k, v in raw[sec].items():
            b = base[sec].get(k)
            if isinstance(v, list) and isinstance(b, list) and len(b) == len(v):
                raw[sec][k] = [x if x is not None else b[i] for i, x in enumerate(v)]
            elif v is None and not isinstance(b, list):
                raw[sec][k] = b
    return raw


def fetch_weather(loc):
    model = weather_model()
    if model == "best_match":
        return _open_meteo(loc, model)
    base = _open_meteo(loc, "best_match")
    try:
        return fill_gaps(_open_meteo(loc, model), base)
    except Exception as ex:  # a model Open-Meteo dropped must not blank the page
        print("weather model", model, type(ex).__name__, ex, file=sys.stderr)
        return base


def _refresh_weather(loc, e):
    try:
        e.update(raw=coherent(fetch_weather(loc)), at=time.time())
    except Exception as ex:  # keep the last good forecast, retry in a minute
        print("weather:", type(ex).__name__, ex, file=sys.stderr)
        e["at"] = time.time() - WEATHER_TTL + 60
    finally:
        e["busy"] = False


def weather_raw(loc):
    """Cached forecast for this location; a stale entry is refreshed in the background (never blocks a request)."""
    with _wlock:
        e = _weather.setdefault((loc["lat"], loc["lon"]), {"raw": None, "at": 0, "busy": False})
        if time.time() - e["at"] > WEATHER_TTL and not e["busy"]:
            e["busy"] = True
            threading.Thread(target=_refresh_weather, args=(loc, e), daemon=True).start()
        return e["raw"]


def sun_and_sky(weather, now):
    if weather:
        rise, sset, off = weather["sunrise"], weather["sunset"], weather["utc_offset"]
    else:
        # shortcut: fixed 07:00/17:00 Rome (UTC+1) until the first forecast arrives; fine for minutes after boot.
        off = 3600
        midnight = (now + off) // 86400 * 86400 - off
        rise, sset = midnight + 7 * 3600, midnight + 17 * 3600
    phase = sky_phase(now, rise, sset)
    kind = sky_kind(weather["code"] if weather else None)
    return ({"sunrise": rise, "sunset": sset, "sunrise_txt": hhmm(rise, off), "sunset_txt": hhmm(sset, off)},
            {"phase": phase, "kind": kind, "colors": sky_colors(phase, kind)})


# ---------------------------------------------------------------- timers

def fmt_timer(seconds):
    s = max(0, int(seconds))
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def normalize_timers(resp, now):
    """alarms_list answer -> running timers first, soonest first, with an absolute end time for the countdown."""
    items = []
    for t in (resp or {}).get("timers") or []:
        left = max(0, int(t.get("left_seconds") or 0))
        running = bool(t.get("running", True))
        items.append({"label": (t.get("label") or "").strip(), "left": left,
                      "total": max(int(t.get("total_seconds") or 0), left), "running": running,
                      "ends_at": now + left if running else None, "text": fmt_timer(left)})
    items.sort(key=lambda x: (not x["running"], x["left"]))
    ringing = (resp or {}).get("ringing")
    return {"items": items, "ringing": (ringing.get("label") or "Timer") if isinstance(ringing, dict) else None}


# ---------------------------------------------------------------- Home Assistant

def ha(method, path, body=None, timeout=5):
    token = Path(TOKEN_FILE).read_text().strip()
    req = urllib.request.Request(HA_URL + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def call_service(domain, service, data):
    return ha("POST", f"/api/services/{domain}/{service}", data)


def ha_service(domain, service, data, return_response=False):
    """HA service call; with return_response the answer is {"service_response": ...}."""
    return ha("POST", f"/api/services/{domain}/{service}" + ("?return_response" if return_response else ""), data)


def nice_name(eid, cfg=None):
    return (cfg or CFG).get("names", {}).get(eid) or eid.split(".", 1)[1].replace("_", " ").capitalize()


def lights_from(states, cfg=None):
    cfg = cfg or CFG
    by = {s["entity_id"]: s for s in states}
    # the global exclusions (the Echo's own entities) apply to every profile: a device file written by hand cannot forget them
    excl = tuple(CFG.get("exclude_prefixes", [])) + tuple(cfg.get("exclude_prefixes", []))
    inc, exc = cfg.get("lights_include") or ["light.*"], cfg.get("lights_exclude") or []
    listed = lambda e: (e.startswith("light.") and not e.startswith(excl) and any(fnmatch.fnmatch(e, p) for p in inc)
                        and not any(fnmatch.fnmatch(e, p) for p in exc))

    def item(eid, name=None):
        s = by.get(eid, {})
        return {"id": eid, "name": name or nice_name(eid, cfg), "on": s.get("state") == "on",
                "available": s.get("state") not in (None, "unavailable", "unknown")}

    lights = sorted((item(e) for e in by if listed(e)), key=lambda x: x["name"])
    plugs = [item(p["id"], p.get("name")) for p in cfg.get("plugs", [])]
    quick = [item(e) for e in cfg.get("quick_lights", [])]
    return {"quick": quick, "lights": lights, "plugs": plugs, "on_count": sum(x["on"] for x in lights)}


ENERGY_STALE_S = 120


def _age(s, now):
    """Seconds since HA last heard from the entity (last_reported if HA gives it); None when the state carries no time."""
    for k in ("last_reported", "last_updated"):
        try:
            return now - datetime.fromisoformat(s[k]).timestamp()
        except (KeyError, TypeError, ValueError):
            continue
    return None


def to_k(s, now=None):
    """HA state -> kW / kWh float (W and Wh are divided by 1000), None when missing or older than ENERGY_STALE_S."""
    age = _age(s, now) if s and now else None
    if age is not None and age > ENERGY_STALE_S:
        return None
    try:
        v = float(s["state"])
    except (TypeError, ValueError, KeyError):
        return None
    unit = (s.get("attributes") or {}).get("unit_of_measurement", "")
    return v / 1000 if unit in ("W", "Wh") else v


def energy_from(states, cfg=None):
    e = (cfg or CFG).get("energy", {})
    ids = e.get("entities", {})
    by = {s["entity_id"]: s for s in states}
    if not any(ids.values()):
        return {"configured": False}
    now = time.time()
    v = {k: to_k(by.get(eid), now) if eid else None for k, eid in ids.items()}
    # stale = a mapped entity answers but too old (datalogger offline): the page shows "—", never the last value as if current
    v["stale"] = any(eid and by.get(eid) and (_age(by[eid], now) or 0) > ENERGY_STALE_S for eid in ids.values())
    if v.get("grid_power") is not None and not e.get("grid_import_positive", True):
        v["grid_power"] = -v["grid_power"]
    if v.get("battery_power") is not None and not e.get("battery_charge_positive", True):
        v["battery_power"] = -v["battery_power"]
    load, imp, pv, exp = v.get("load_today"), v.get("import_today"), v.get("pv_today"), v.get("export_today")
    v["self_sufficiency"] = round(100 * (1 - imp / load)) if load and imp is not None else None
    v["savings"] = round((pv - exp) * e.get("price_eur_kwh", 0.25), 2) if pv is not None and exp is not None else None
    cap, soc, bat = e.get("battery_capacity_kwh"), v.get("battery_soc"), v.get("battery_power")
    v["battery_full_at"] = (time.time() + (100 - soc) / 100 * cap / bat * 3600) if cap and soc is not None and bat and bat > 0 else None
    v["autonomy_h"] = round(soc / 100 * cap / -bat, 1) if cap and soc is not None and bat is not None and bat < -0.1 else None
    v["self_consumption"] = round(100 * (pv - exp) / pv) if pv and pv > 0.1 and exp is not None else None
    v["configured"] = True
    return v


_ha_cache = {"at": 0, "data": None}
_ha_lock = threading.Lock()


def ha_snapshot(now, cfg=None):
    """HA state for one profile. The raw HA answers are cached 2 s and shared by all devices, so several viewers
    do not multiply calls to HA and the Echo."""
    cfg = cfg or CFG
    echo = cfg.get("echo", {})
    with _ha_lock:
        if not (_ha_cache["data"] and now - _ha_cache["at"] < 2):
            ok = True
            try:
                states = ha("GET", "/api/states")
            except Exception as e:
                print("ha states:", type(e).__name__, e, file=sys.stderr)
                states, ok = [], False
            _ha_cache.update(at=now, data={"states": states, "ok": ok, "timers": {}})
        raw = _ha_cache["data"]
        states, svc = raw["states"], echo.get("alarms_list_service")
        if svc and svc not in raw["timers"]:
            try:
                d, s = svc.split("/")
                resp = ha("POST", f"/api/services/{d}/{s}?return_response", {})
                raw["timers"][svc] = normalize_timers(resp.get("service_response"), now)
            except Exception as e:
                print("alarms_list:", type(e).__name__, e, file=sys.stderr)
                raw["timers"][svc] = {"items": [], "ringing": None, "error": True}
        timers = raw["timers"].get(svc) or {"items": [], "ringing": None}
    by = {s["entity_id"]: s for s in states}
    scr, spk = by.get(echo.get("screen_light"), {}), by.get(echo.get("speaker"), {})
    b, vol = (scr.get("attributes") or {}).get("brightness"), (spk.get("attributes") or {}).get("volume_level")
    return {"ha_ok": raw["ok"], "lights": lights_from(states, cfg), "energy": energy_from(states, cfg), "timers": timers,
            "echo": {"brightness": None if b is None else round(b / 2.55), "volume": None if vol is None else round(vol * 100)}}


def toggleable(cfg=None):
    """Entity ids a toggle may touch. HA unreachable raises OSError (-> 502): an empty list would turn into a 404, which an offline queue drops."""
    snap = ha_snapshot(int(time.time()), cfg)
    if not snap["ha_ok"]:
        raise OSError("home assistant unreachable")
    lights = snap["lights"]
    return {x["id"] for x in lights["lights"] + lights["plugs"] + lights["quick"]}


def build_state(now=None, cfg=None):
    cfg = cfg or CFG
    now = int(now or time.time())
    raw = weather_raw(cfg["location"])
    try:
        w = build_weather(raw, now) if raw else None
    except (KeyError, IndexError, TypeError, ValueError) as e:  # a forecast with holes must not blank the whole state
        print("weather build:", type(e).__name__, e, file=sys.stderr)
        w = None
    sun, sky = sun_and_sky(w, now)
    return {"now": now, "location": cfg["location"]["name"], "night": cfg.get("night"),
            "weather": w, "sun": sun, "sky": sky, **ha_snapshot(now, cfg)}


# ---------------------------------------------------------------- devices (API v1)

_dev = {"stamp": None, "d": {}}


def devices():
    """id -> profile, re-read when a file in DEVICES_DIR changes (add-device runs in another process)."""
    files = sorted(DEVICES_DIR.glob("*.json")) if DEVICES_DIR.is_dir() else []
    stamp = (str(DEVICES_DIR), [(p.name, p.stat().st_mtime_ns) for p in files])
    if stamp != _dev["stamp"]:
        out = {}
        for p in files:
            try:
                d = json.loads(p.read_text())
                if d["id"] != p.stem or not ID_RE.fullmatch(d["id"]) or not re.fullmatch(r"[0-9a-f]{64}", d["token_sha256"]):
                    raise ValueError("bad id or token_sha256")
                d["location"]["lat"], d["location"]["name"]
                out[d["id"]] = d
            except (OSError, ValueError, KeyError, TypeError) as e:
                print("device profile", p.name, "skipped:", type(e).__name__, e, file=sys.stderr)
        _dev.update(stamp=stamp, d=out)
    return _dev["d"]


def public(dev):
    return {k: v for k, v in dev.items() if k != "token_sha256"}


def app_profile(dev):
    """GET /api/v1/profile: the device file plus the keys the CyberTick app reads (its DeviceProfile schema)."""
    brand, loc = dev.get("brand") or {}, dev["location"]
    out = {**public(dev), "version": profile_version(dev), "profile_version": profile_version(dev),
           "logo_text": brand.get("logo_text") or brand.get("name") or "CyberTick", "colors": brand.get("colors") or {},
           "timezone": loc.get("tz") or "Europe/Rome",
           "quick_lights": [q if isinstance(q, dict) else {"id": q, "name": nice_name(q, dev)} for q in dev.get("quick_lights", [])]}
    if isinstance(dev.get("voice"), dict):
        out["voice"] = {"place": loc.get("name", ""), **dev["voice"]}
    return out


def bridge_secret():
    try:
        return Path(BRIDGE_SECRET_FILE).read_text().strip() or None
    except OSError:
        return None


def modules():
    for name in V1_MODULES:
        if name not in _MODS:
            try:
                m = _MODS[name] = importlib.import_module(name)
            except ModuleNotFoundError as e:
                if e.name != name:
                    raise  # the module exists but is broken
                _MODS[name] = None
                continue
            if hasattr(m, "admin_section") and m.admin_section not in ADMIN_SECTIONS:  # not twice if two first requests race
                ADMIN_SECTIONS.append(m.admin_section)
    return [m for m in map(_MODS.get, V1_MODULES) if m]


def state_extras(dev, hook="state_extras"):
    out = {}
    for m in modules():
        try:
            out.update(getattr(m, hook, lambda p: {})(dev))
        except Exception as e:  # one broken feature must not take the whole state down
            print(hook, m.__name__, type(e).__name__, e, file=sys.stderr)
    return out


def _hb_ok(k, v):
    # bool is an int in Python: True must not pass for brightness or uptime, and 1 must not pass for screen_on
    return isinstance(v, bool) == (HB_TYPES[k] is bool) and isinstance(v, HB_TYPES[k]) and (k != "brightness" or 0 <= v <= 100)


def clean_heartbeat(body):
    return {k: v[:200] if isinstance(v, str) else v for k, v in body.items() if k in HB_TYPES and _hb_ok(k, v)}


def device_status(now=None):
    """GET /api/devices: online flag and last heartbeat per device (no IPs; the page is LAN-only and has no login)."""
    now = now or time.time()
    out = {}
    for d in devices().values():
        hb = HEARTBEATS.get(d["id"])
        age = None if not hb else int(now - hb["at"])
        out[d["id"]] = {"name": d.get("name", ""), "online": age is not None and age < ONLINE_S, "age": age,
                        "last_seen": hb and time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(hb["at"])),
                        **{k: v for k, v in (hb or {}).items() if k not in ("at", "ip", "tailscale_ip")}}
    return {"server_uptime": int(now - STARTED), "devices": out}


def profile_version(dev):
    return hashlib.sha256(json.dumps(public(dev), sort_keys=True).encode()).hexdigest()[:16]


def app_latest(abis=""):
    """(meta, apk path) from apps/latest.json {version_code, version_name, file[, abis: {abi: {version_code, file}}]}; sha256 of the apk
    is cached. [abis]: the device's ABIs in preference order ("arm64-v8a,armeabi-v7a,armeabi"); the first one in latest.json "abis" picks its
    APK, none (or an old app that sends nothing): the top-level one, the armeabi-v7a APK the Echo runs."""
    try:
        meta = json.loads((APPS_DIR / "latest.json").read_text())
        pick = next((a for a in abis.split(",") if a in meta.get("abis", {})), None)
        e = meta["abis"][pick] if pick else meta
        apk = APPS_DIR / Path(e["file"]).name
        st = apk.stat()
        key = (apk.name, st.st_mtime_ns, st.st_size)
        sha = _apk_sha.get(key)  # by key: two requests racing on a new apk cannot mix up file and hash
        if sha is None:
            h = hashlib.sha256()
            with apk.open("rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            sha = h.hexdigest()
            for k in [k for k in _apk_sha if k[0] == apk.name]:  # the older copy of this file; the other ABI's stays
                del _apk_sha[k]
            _apk_sha[key] = sha
        return {"version_code": int(e["version_code"]), "version_name": str(meta["version_name"]),
                "sha256": sha, "url": "/api/v1/app/download" + (f"?abi={pick}" if pick else "")}, apk
    except (OSError, KeyError, ValueError, TypeError, AttributeError):
        return None, None


_apk_sha = {}
# One scrypt (16 MB, ~50 ms) at a time: parallel guesses cannot pile up memory or CPU, and are serialised.
_admin_lock = threading.Lock()


def check_admin(password):
    try:
        _, salt, want = ADMIN_HASH.split(":")
        with _admin_lock:
            got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32).hex()
        return hmac.compare_digest(got, want)
    except ValueError:
        return False


def admin_page():
    modules()  # registers ADMIN_SECTIONS
    e = html.escape
    now = time.time()
    meta, _ = app_latest()
    rows = []
    for d in devices().values():
        hb = HEARTBEATS.get(d["id"])
        age = "mai" if not hb else f"{int(now - hb['at'])} s fa" + ("" if now - hb["at"] < ONLINE_S else " (non risponde)")
        info = "" if not hb else e(json.dumps({k: v for k, v in hb.items() if k not in ("at", "ip")}))
        rows.append(f"<tr><td>{e(d['id'])}</td><td>{e(d.get('name', ''))}</td><td>{age}</td>"
                    f"<td>{e(str((hb or {}).get('app_version', '-')))}</td><td>{info}</td>"
                    f"<td><details><summary>{profile_version(d)}</summary><pre>{e(json.dumps(public(d), indent=1))}</pre></details></td></tr>")
    latest = e(f"{meta['version_name']} ({meta['version_code']})") if meta else "nessuna"
    extra = []
    for sec in ADMIN_SECTIONS:
        try:
            extra.append(sec())
        except Exception as ex:
            print("admin section", getattr(sec, "__module__", "?"), type(ex).__name__, ex, file=sys.stderr)
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'><title>CyberTick admin</title>"
            "<style>body{font:14px system-ui;margin:2em}td,th{padding:4px 10px;border-bottom:1px solid #ccc;vertical-align:top;text-align:left}"
            "pre{font-size:12px}</style><h1>CyberTick</h1><p>App pubblicata: " + latest + "</p>"
            "<table><tr><th>ID<th>Nome<th>Ultimo heartbeat<th>App<th>Dati<th>Profilo</tr>" + "".join(rows) + "</table>" + "".join(extra)).encode()


# ---------------------------------------------------------------- CLI

def add_device(dev_id, template, name=None, token_file=None):
    if not ID_RE.fullmatch(dev_id) or not ID_RE.fullmatch(template):  # match() lets "a\n" through: $ matches before a trailing newline
        sys.exit("id and profile must match [a-z0-9][a-z0-9-]{0,31}")
    dest = DEVICES_DIR / f"{dev_id}.json"
    if dest.exists():
        sys.exit(f"{dest} already exists")
    try:
        prof = json.loads((PROFILES_DIR / f"{template}.json").read_text())
    except OSError:
        sys.exit(f"no profile template {template}")
    token = secrets.token_urlsafe(32)
    prof.update(id=dev_id, token_sha256=hashlib.sha256(token.encode()).hexdigest())
    if name:
        prof["name"] = name
    DEVICES_DIR.mkdir(exist_ok=True)
    if token_file:  # first: if this fails (file exists) no device is left behind whose token nobody has
        try:
            fd = os.open(token_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError as e:
            sys.exit(f"cannot create {token_file}: {e.strerror}")
        with os.fdopen(fd, "w") as f:
            f.write(token + "\n")
    dest.write_text(json.dumps(prof, indent=2, ensure_ascii=False) + "\n")
    dest.chmod(0o644)  # the container (uid 10001) reads it; it only holds the hash
    if token_file:
        print(f"device {dev_id} created, token written to {token_file}")
    else:
        print(f"device {dev_id} created. Token (shown once): {token}")


def hash_password():
    import getpass
    salt = secrets.token_bytes(16)
    pw = getpass.getpass("Admin password: ")
    print("ADMIN_PASSWORD_HASH=scrypt:%s:%s" % (salt.hex(), hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32).hex()))


# ---------------------------------------------------------------- HTTP

class TooLarge(ValueError):
    pass


SERVE_ERRORS = (TooLarge, KeyError, ValueError, TypeError, RecursionError) + HA_ERRORS  # RecursionError: a deeply nested JSON body


def _finite(s):
    v = float(s)
    if v - v:  # inf (1e999) or nan: json.dumps would later emit invalid JSON (Infinity/NaN) on /api/devices
        raise ValueError("non-finite number")
    return v


def _no_constant(c):
    raise ValueError("non-finite number " + c)


class Handler(SimpleHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # keep-alive (§12ah): every reply carries Content-Length (send_json, deny, redirect, files, media, send_error), so the client can reuse the connection
    timeout = 10  # a client that trickles its request, or sits idle on a kept-alive connection, is dropped instead of holding a thread
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".woff2": "font/woff2"}

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(STATIC), **kw)

    def log_message(self, fmt, *args):  # quiet: the page polls every 5 s; errors go to stderr explicitly
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def deny(self, challenge):
        self.send_response(401)
        self.send_header("WWW-Authenticate", challenge)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def lan_ok(self):
        """LAN only: private/loopback/Tailscale peer and no proxy headers (a tunnel in front would add them)."""
        if any(self.headers.get(h) for h in ("X-Forwarded-For", "Forwarded", "CF-Connecting-IP")):
            return False
        try:
            ip = ipaddress.ip_address(self.client_address[0])
        except ValueError:
            return False
        return ip.is_private or ip.is_loopback or ip in ipaddress.ip_network("100.64.0.0/10")

    def device(self):
        """Profile of the bearer token's device, or None. Compares against every device without stopping early."""
        h = self.headers.get("Authorization", "")
        digest = hashlib.sha256((h[7:].strip() if h[:7].lower() == "bearer " else "").encode()).hexdigest()
        found = None
        for d in devices().values():
            if hmac.compare_digest(digest, d["token_sha256"]):
                found = d
        return found

    def read_raw(self, limit=4096):
        """Raw body. Content-Length is checked before reading: a negative one would read until the client hangs up."""
        n = int(self.headers.get("Content-Length") or 0)  # not a number: ValueError -> 400
        if n < 0:
            raise ValueError("negative Content-Length")
        if n > limit:
            raise TooLarge
        raw = self.rfile.read(n)
        self._body_read = True
        return raw

    def _serve(self, method):
        """Keep-alive: the next request starts right after this one's body, so a body the handler never read (a 401 or 413 sent first)
        is read off here, or (chunked, huge, unreadable) the connection is closed, instead of being taken for the next request."""
        self._body_read = False
        try:
            return method()
        finally:
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if self.headers.get("Transfer-Encoding"):  # we never read chunked framing (and a Content-Length beside it is a smuggling trick): one answer, then hang up
                self.close_connection = True
            elif not self._body_read and n:
                try:
                    if not 0 < n <= 65536:
                        raise OSError("body not read")
                    self.rfile.read(n)
                except OSError:
                    self.close_connection = True

    def read_body(self, limit=4096):
        return json.loads(self.read_raw(limit) or b"{}", parse_float=_finite, parse_constant=_no_constant)

    def gate(self, profile, screen):
        """Profile gating for modules: True if the device's profile lists this screen, else replies 404 and returns False."""
        if screen in profile.get("screens", []):
            return True
        self.send_json({"error": "not found"}, 404)
        return False

    def ha_down(self, e):
        print("ha call:", type(e).__name__, e, file=sys.stderr)
        return self.send_json({"error": "home assistant unreachable"}, 502)

    def fail(self, e):
        """The JSON reply for an error raised while serving: 413, 400 or (HA unreachable) 502."""
        if isinstance(e, TooLarge):
            return self.send_json({"error": "body too large"}, 413)
        if isinstance(e, (KeyError, ValueError, TypeError, RecursionError)):
            return self.send_json({"error": "bad request"}, 400)
        return self.ha_down(e)

    def redirect(self, to):
        self.send_response(303)
        self.send_header("Location", to)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def cross_origin(self):
        """True (and a 403 sent) when a browser page from another origin is posting: the page API has no login, only the LAN,
        so a web page opened on any LAN browser could otherwise drive the lights. No Origin header = not a browser (curl, tools)."""
        origin = self.headers.get("Origin")
        if origin and urllib.parse.urlsplit(origin).netloc != self.headers.get("Host"):
            self.send_json({"error": "cross-origin"}, 403)
            return True
        return False

    def admin_ok(self):
        """Admin Basic auth; replies 503/401 and returns False when it fails."""
        if not ADMIN_HASH:
            self.send_json({"error": "admin disabled: set ADMIN_PASSWORD_HASH"}, 503)
            return False
        auth = self.headers.get("Authorization", "")
        try:
            pw = base64.b64decode(auth[6:]).decode().split(":", 1)[1] if auth[:6] == "Basic " else None
        except (ValueError, IndexError):
            pw = None
        if pw is None or not check_admin(pw):
            self.deny('Basic realm="CyberTick admin"')
            return False
        return True

    def v1_module(self, verb, path, dev, body=None):
        """Offer the request to V1_MODULES in order; True when one handled it (it has replied)."""
        for m in modules():
            f = getattr(m, verb, None)
            if f and (f(self, path, dev, dev) if verb == "get" else f(self, path, body, dev, dev)) is not None:
                return True
        return False

    def v1_get(self, path, dev):
        if path == "/api/v1/profile":
            return self.send_json(app_profile(dev))
        if path == "/api/v1/voice-secret":
            if not isinstance(dev.get("voice"), dict):
                return self.send_json({"error": "voice not enabled for this device"}, 404)
            key = bridge_secret()
            return self.send_json({"llm_key": key} if key else {"error": "voice secret not configured"}, 200 if key else 503)
        if path == "/api/v1/state":
            return self.send_json({**state_extras(dev), **build_state(None, dev), "profile_version": profile_version(dev)})
        if path in ("/api/v1/app/latest", "/api/v1/app/download"):
            meta, apk = app_latest(urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("abi", [""])[0])
            if not meta:
                return self.send_json({"error": "no app published"}, 404)
            if path.endswith("latest"):
                return self.send_json(meta)
            self.send_response(200)
            self.send_header("Content-Type", "application/vnd.android.package-archive")
            self.send_header("Content-Length", str(apk.stat().st_size))
            self.end_headers()
            with apk.open("rb") as f:
                shutil.copyfileobj(f, self.wfile)
            return
        try:
            if self.v1_module("get", path, dev):
                return
        except SERVE_ERRORS as e:
            return self.fail(e)
        return self.send_json({"error": "not found"}, 404)

    def v1_post(self, parts, dev):
        try:
            if parts[2:] == ["camera", "frame"]:  # a raw JPEG of up to 2 MB, not JSON (camera.py)
                import camera
                return camera.frame(self, dev)
            body = self.read_body(65536 if parts[2:] == ["recipes", "save"] else 4096)  # a recipe written by ChatGPT is 3-8 KB (§12aa)
            if len(parts) == 5 and parts[2] == "lights" and parts[4] == "toggle":
                if parts[3] not in toggleable(dev):
                    return self.send_json({"error": "unknown entity"}, 404)
                call_service(parts[3].split(".")[0], "toggle", {"entity_id": parts[3]})
                _ha_cache["at"] = 0
            elif parts[2:] == ["heartbeat"]:
                if not isinstance(body, dict):
                    raise ValueError
                HEARTBEATS[dev["id"]] = {"ip": self.client_address[0], **clean_heartbeat(body), "at": time.time()}
                return self.send_json({**state_extras(dev, "heartbeat_extras"), "ok": True})
            elif self.v1_module("post", "/" + "/".join(parts), dev, body):
                return
            else:
                return self.send_json({"error": "not found"}, 404)
        except SERVE_ERRORS as e:
            return self.fail(e)
        return self.send_json({"ok": True})

    def do_GET(self):
        return self._serve(self._get)

    def _get(self):
        path = urllib.parse.urlsplit(self.path).path
        if path.startswith("/api/v1/"):
            dev = self.device()
            if not dev:
                return self.deny("Bearer")
            return self.v1_get(path, dev)
        if path == "/api/camera/hold":  # MediaMTX only: stricter than lan_ok, checked inside
            import camera
            return camera.hold(self)
        if not self.lan_ok():
            return self.send_json({"error": "lan only"}, 403)
        if path == "/admin":
            if not self.admin_ok():
                return
            body = admin_page()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/state":
            return self.send_json(build_state())
        if path == "/api/devices":
            return self.send_json(device_status())
        if path in PAGES:
            self.path = "/index.html"
        return super().do_GET()

    def do_HEAD(self):  # static files only; inside _serve so that a body sent with it is skipped, not read as the next request
        return self._serve(lambda: super(Handler, self).do_HEAD() if self.lan_ok() else self.send_error(403))

    def do_POST(self):
        return self._serve(self._post)

    def _post(self):
        parts = urllib.parse.urlsplit(self.path).path.strip("/").split("/")
        if parts[:2] == ["api", "v1"]:
            dev = self.device()
            if not dev:
                return self.deny("Bearer")
            return self.v1_post(parts, dev)
        if not self.lan_ok():
            return self.send_json({"error": "lan only"}, 403)
        if parts[0] == "admin" and len(parts) > 1:  # module forms; Basic auth is sent by the browser on its own, so also require same origin
            if self.cross_origin() or not self.admin_ok():
                return
            try:
                form = dict(urllib.parse.parse_qsl(self.read_raw().decode(), keep_blank_values=True))
                if any((f := getattr(m, "admin_post", None)) and f(self, "/" + "/".join(parts), form) is not None for m in modules()):
                    return
            except SERVE_ERRORS as e:
                return self.fail(e)
            return self.send_json({"error": "not found"}, 404)
        if self.cross_origin():
            return
        try:
            if any((f := getattr(m, "lan_post", None)) and f(self, "/" + "/".join(parts)) is not None for m in modules()):
                return
            body = self.read_body()
            if len(parts) == 4 and parts[:2] == ["api", "light"] and parts[3] == "toggle":
                eid = parts[2]
                if eid not in toggleable():
                    return self.send_json({"error": "unknown entity"}, 404)
                call_service(eid.split(".")[0], "toggle", {"entity_id": eid})
            elif parts == ["api", "timer", "stop"]:
                call_service("button", "press", {"entity_id": CFG["echo"]["stop_button"]})
            elif parts == ["api", "echo", "brightness"]:
                pct = max(1, min(100, int(body["pct"])))
                call_service("light", "turn_on", {"entity_id": CFG["echo"]["screen_light"], "brightness_pct": pct})
            elif parts == ["api", "echo", "volume"]:
                pct = max(0, min(100, int(body["pct"])))
                call_service("media_player", "volume_set", {"entity_id": CFG["echo"]["speaker"], "volume_level": pct / 100})
            else:
                return self.send_json({"error": "not found"}, 404)
        except SERVE_ERRORS as e:
            return self.fail(e)
        _ha_cache["at"] = 0  # next /api/state reads fresh
        return self.send_json({"ok": True})


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("add-device", help="create devices/<id>.json from profiles/<template>.json and print the token once")
    p.add_argument("id")
    p.add_argument("--profile", required=True)
    p.add_argument("--name")
    p.add_argument("--token-file", help="write the token here (mode 600) instead of printing it")
    p = sub.add_parser("command", help="queue a command for a device (needs the server running); e.g. command cucina screen off")
    p.add_argument("device")
    p.add_argument("name")
    p.add_argument("value", nargs="?", help="on|off (screen, adb), 1-100|auto (brightness), a page id (open)")
    p.add_argument("--ttl", type=int, default=300)
    p.add_argument("--url", default="http://127.0.0.1:" + os.environ.get("PORT", "8099"))
    p.add_argument("--token-file", help="the Home Assistant token cucina-app uses (default: HA_TOKEN_FILE, else cyberhub's bridge_token)")
    sub.add_parser("hash-password", help="print the ADMIN_PASSWORD_HASH line for a password")
    p = sub.add_parser("telegram-spesa", help="send the open items of the shopping list to the Telegram group")
    p.add_argument("--entity", help="todo entity (default: the first device with Spesa)")
    args = ap.parse_args()
    if args.cmd == "add-device":
        return add_device(args.id, args.profile, args.name, args.token_file)
    if args.cmd == "command":
        import commands
        return commands.cli(args)
    if args.cmd == "hash-password":
        return hash_password()
    if args.cmd == "telegram-spesa":
        import shopping
        sys.exit(shopping.cli(args))
    for loc in [CFG["location"]] + [d["location"] for d in devices().values()]:
        weather_raw(loc)  # warm the cache; one entry per lat/lon
    import telegram
    telegram.start_poller()  # the checklist's buttons (no-op without the token files)
    import camera
    camera.start()  # deletes the kitchen photos sent on Telegram after 10 minutes
    import appliances
    appliances.start()  # washer and dryer end-of-cycle alerts (no-op without the APPLIANCES_DIR folder)
    port = int(os.environ.get("PORT", 8099))
    srv = ThreadingHTTPServer((os.environ.get("BIND", "0.0.0.0"), port), Handler)
    print(f"cucina-app on :{port}", file=sys.stderr)
    srv.serve_forever()


if __name__ == "__main__":
    main()
