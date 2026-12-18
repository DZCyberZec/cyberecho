"""Meteo dettaglio (PAGES-SPEC §5): GET /api/v1/weather (7 days, the next 24 h, sun, air) and GET /api/v1/radar.

The forecast is server.py's cached Open-Meteo answer (fetch_weather asks for 7 days and the extra fields); air quality
and the RainViewer frame list are cached here. RainViewer's free API is for personal use, with "Weather data by
RainViewer" shown, zoom <= 7 and colour scheme 2 (rainviewer.com/api.html): fine for the kitchen, a lodge needs terms.
"""
import json
import sys
import threading
import time
import urllib.parse
import urllib.request

import server

AIR_TTL, RADAR_TTL, RETRY_S = 3600, 600, 300
CREDIT = "Meteo: Open-Meteo.com (CC BY 4.0)"
RADAR_CREDIT = "Weather data by RainViewer · NASA GIBS"
RAINVIEWER = "https://api.rainviewer.com/public/weather-maps.json"
BASE = ("https://gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_ShadedRelief_Bathymetry/default/"
        "GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpeg")
ZOOM = 7  # RainViewer's free tiles stop at 7
DOW = ("lun", "mar", "mer", "gio", "ven", "sab", "dom")
POLLEN = {"grass_pollen": "graminacee", "olive_pollen": "olivo", "birch_pollen": "betulla", "alder_pollen": "ontano",
          "mugwort_pollen": "artemisia", "ragweed_pollen": "ambrosia"}
AIR_FIELDS = "european_aqi,pm2_5,pm10,ozone," + ",".join(POLLEN)

_cache, _lock = {}, threading.Lock()


def cached(key, ttl, fetch):
    """fetch()'s last good value for key, fetched again once older than ttl. A failure keeps the last good value
    (None if there never was one) and is retried after RETRY_S, so a dead upstream is not asked on every request."""
    with _lock:
        e = _cache.setdefault(key, {"v": None, "at": 0.0, "lock": threading.Lock()})
    with e["lock"]:  # one fetch per key at a time; the others wait for its answer
        if time.time() - e["at"] > ttl:
            try:
                e["v"], e["at"] = fetch(), time.time()
            except Exception as ex:
                print("weather_detail", key[0], type(ex).__name__, ex, file=sys.stderr)
                e["at"] = time.time() - ttl + RETRY_S
        return e["v"]


def _get_json(url, timeout=5):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "CyberTick/1.0"}), timeout=timeout) as r:
        return json.load(r)


def fetch_air(loc):
    q = urllib.parse.urlencode({"latitude": loc["lat"], "longitude": loc["lon"], "timezone": loc.get("tz", "Europe/Rome"),
                                "current": AIR_FIELDS})
    return _get_json("https://air-quality-api.open-meteo.com/v1/air-quality?" + q)["current"]


def fetch_radar():
    return _get_json(RAINVIEWER)


def _r(v, nd=None):
    return None if v is None else round(v, nd) if nd else round(v)


def aqi_label(aqi):
    for top, label in ((20, "Buona"), (40, "Discreta"), (60, "Moderata"), (80, "Scadente"), (100, "Molto scadente")):
        if aqi < top:
            return label
    return "Pessima"


def build_air(cur):
    if not cur or cur.get("european_aqi") is None:
        return None
    aqi = round(cur["european_aqi"])
    return {"aqi": aqi, "label": aqi_label(aqi), "pm25": _r(cur.get("pm2_5")), "pm10": _r(cur.get("pm10")),
            "o3": _r(cur.get("ozone")),
            "pollen": {it: _r(cur[k], 1) for k, it in POLLEN.items() if (cur.get(k) or 0) > 0}}


def build_detail(raw, now, air):
    """The Open-Meteo answer (timeformat=unixtime) -> GET /weather. Days start today; hours at the current one."""
    off = raw.get("utc_offset_seconds", 0)
    d, h = raw["daily"], raw["hourly"]
    n = len(d["time"])
    col = lambda src, k, i: (src.get(k) or [None] * (i + 1))[i]  # older answers (tests, legacy) lack the extra fields
    i0 = next((k for k, t in enumerate(d["time"]) if t <= now < t + 86400), 0)
    days = []
    for i in range(i0, min(n, i0 + 7)):
        g = time.gmtime(d["time"][i] + off)
        code = d["weather_code"][i]
        days.append({"date": time.strftime("%Y-%m-%d", g), "dow": DOW[g.tm_wday], "icon": server.icon_for(code),
                     "desc": server.DESC.get(code, ""), "max": round(d["temperature_2m_max"][i]),
                     "min": round(d["temperature_2m_min"][i]), "pop": col(d, "precipitation_probability_max", i),
                     "rain_mm": _r(col(d, "precipitation_sum", i), 1), "uv": _r(col(d, "uv_index_max", i)),
                     "wind": _r(col(d, "wind_speed_10m_max", i))})

    def night(t):
        j = next((k for k, s in enumerate(d["time"]) if s <= t < s + 86400), i0)
        return not (d["sunrise"][j] <= t < d["sunset"][j])

    hours = [{"t": t, "h": server.hhmm(t, off)[:2], "temp": round(h["temperature_2m"][k]),
              "feels": _r(col(h, "apparent_temperature", k)), "pop": col(h, "precipitation_probability", k),
              "mm": _r(col(h, "precipitation", k), 1), "wind": _r(col(h, "wind_speed_10m", k)),
              "icon": server.icon_for(h["weather_code"][k]), "night": night(t)}
             for k, t in enumerate(h["time"]) if t + 3600 > now][:24]
    return {"days": days, "hours": hours, "sun": {"rise": d["sunrise"][i0], "set": d["sunset"][i0]}, "air": air,
            "credit": CREDIT}


def build_radar(maps, loc):
    r = maps["radar"]
    frames = [{"t": f["time"], "tile": maps["host"] + f["path"] + "/256/{z}/{x}/{y}/2/1_1.png", "nowcast": now}
              for now, fs in ((False, r.get("past", [])[-6:]), (True, r.get("nowcast", []))) for f in fs]
    return {"zoom": ZOOM, "center": {"lat": loc["lat"], "lon": loc["lon"]}, "base": BASE, "frames": frames,
            "credit": RADAR_CREDIT}


def get(handler, path, device, profile):
    if path not in ("/api/v1/weather", "/api/v1/radar"):
        return None
    if not handler.gate(profile, "meteo"):
        return True
    loc = profile["location"]
    if path == "/api/v1/radar":
        maps = cached(("radar",), RADAR_TTL, fetch_radar)
        if not maps:
            return handler.send_json({"error": "radar unreachable"}, 502) or True
        return handler.send_json(build_radar(maps, loc)) or True
    raw = server.weather_raw(loc)
    if not raw:
        return handler.send_json({"error": "weather not ready"}, 503) or True
    air = build_air(cached(("air", loc["lat"], loc["lon"]), AIR_TTL, lambda: fetch_air(loc)))
    return handler.send_json(build_detail(raw, int(time.time()), air)) or True
