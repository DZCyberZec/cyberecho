"""Telecamere (PAGES-SPEC §3, CAMERAS-PLAN §11): the K1 cameras through the osaio bridge on cyberhub.

Profile ("telecamere" in "screens"):
  "cameras": [{"id": "ingresso", "name": "Ingresso", "stream": "ingresso"}, ...]
  "camera_server": {"host": "192.168.1.70", "rtsp_port": 8554, "hls_port": 8890, "user": "bombecam"}  (optional; these are the defaults)
GET /api/v1/cameras                      -> {"cameras": [{id, name, online, rtsp, hls, snapshot, ptz, spotlight}]}
GET /api/v1/cameras/<id>/snapshot.jpg    -> the bridge's JPEG, cached 2 s, 4 s timeout (504); 503 while the camera starts.
The stream URLs carry the read password (CAMERA_PASSWORD_FILE), so only devices with "cameras" in their profile get them.
The bridge (127.0.0.1:8601) starts a camera session only while someone asks for it: snapshots or an RTSP/HLS reader.
"""
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

PREFIX = "/api/v1/cameras"
BRIDGE = os.environ.get("CAMERA_BRIDGE", "http://127.0.0.1:8601")
PASSWORD_FILE = os.environ.get("CAMERA_PASSWORD_FILE", "/run/bombecam_pw")
CACHE_S = 2.0
TIMEOUT_S = 4.0
_cache = {}  # stream -> (time, jpeg)
_lock = threading.Lock()


def _cams(profile):
    return [c for c in profile.get("cameras") or [] if isinstance(c, dict) and c.get("id")]


def _password():
    try:
        with open(PASSWORD_FILE) as f:
            return f.read().strip()
    except OSError:
        return ""


def _status():
    """{stream: online} from the bridge; {} when it is down (every camera then shows offline)."""
    try:
        with urllib.request.urlopen(BRIDGE + "/status", timeout=2) as r:
            return {c["id"]: bool(c.get("online")) for c in json.load(r).get("cameras", [])}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def camera_list(profile, status=None):
    srv = profile.get("camera_server") or {}
    host = srv.get("host", "192.168.1.70")
    user, pw = srv.get("user", "bombecam"), _password()
    cred = f"{urllib.parse.quote(user)}:{urllib.parse.quote(pw, safe='')}@" if pw else ""
    status = _status() if status is None else status
    out = []
    for c in _cams(profile):
        stream = c.get("stream") or c["id"]
        out.append({"id": c["id"], "name": c.get("name") or c["id"], "online": status.get(stream, False),
                    "rtsp": f"rtsp://{cred}{host}:{srv.get('rtsp_port', 8554)}/{stream}",
                    "hls": f"http://{cred}{host}:{srv.get('hls_port', 8890)}/{stream}/index.m3u8",
                    "snapshot": f"api/v1/cameras/{c['id']}/snapshot.jpg",
                    "ptz": False, "spotlight": None})  # shortcut: no PTZ/spotlight until the user OKs them (needs BombeCam controls)
    return out


def snapshot(stream, now=None, fetch=None):
    """(code, jpeg or None) for [stream]: a cached picture younger than CACHE_S, else the bridge's."""
    now = time.monotonic() if now is None else now
    with _lock:
        hit = _cache.get(stream)
        if hit and now - hit[0] < CACHE_S:
            return 200, hit[1]
    try:
        jpeg = (fetch or _fetch)(stream)
    except urllib.error.HTTPError as e:
        return (503 if e.code == 503 else 502), None
    except (TimeoutError, OSError):  # URLError is an OSError; socket.timeout is TimeoutError
        return 504, None
    with _lock:
        _cache[stream] = (now, jpeg)
    return 200, jpeg


def _fetch(stream):
    with urllib.request.urlopen(f"{BRIDGE}/snapshot/{urllib.parse.quote(stream)}.jpg", timeout=TIMEOUT_S) as r:
        data = r.read(4 << 20)
    if data[:2] != b"\xff\xd8":
        raise OSError("not a jpeg")
    return data


def _send_jpeg(h, data):
    h.send_response(200)
    h.send_header("Content-Type", "image/jpeg")
    h.send_header("Cache-Control", "no-store")
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


def get(h, path, dev, profile):
    if path != PREFIX and not path.startswith(PREFIX + "/"):
        return None
    if not h.gate(profile, "telecamere"):
        return True
    if path == PREFIX:
        h.send_json({"cameras": camera_list(profile)})
        return True
    parts = path[len(PREFIX) + 1:].split("/")
    cam = next((c for c in _cams(profile) if c["id"] == parts[0]), None)
    if len(parts) != 2 or parts[1] != "snapshot.jpg" or not cam:
        h.send_json({"error": "not found"}, 404)
        return True
    code, jpeg = snapshot(cam.get("stream") or cam["id"])
    if jpeg is None:
        h.send_json({"error": {503: "camera starting", 504: "camera timeout"}.get(code, "camera bridge error")}, code)
    else:
        _send_jpeg(h, jpeg)
    return True
