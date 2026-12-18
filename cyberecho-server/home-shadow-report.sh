#!/bin/sh
# §12bg: the home «Alexa» model in the shadow against the current one, per day, from the wake log and the second-stage clips.
#   ~/home-shadow-report.sh [days=7] [-v]     (-v: also the times of the activations only the home model would have made)
# Occasion = the first stage's wake/near-miss lines and the home model's lines within 1.5 s of each other, with the clips sent
# around them. «Alexa» = a clip the second stage accepted, or Parakeet hears «alexa» in it (its own verdict, or asked here,
# once per clip, cached in DIR/home-labels.json). Only numbers and times are printed; no transcript is kept.
exec sudo python3 - "$@" <<'EOF'
import datetime, glob, json, os, re, socket, sys, time, wave
DIR = os.environ.get("CAPTURE_DIR", "/opt/cyberecho/voice-capture")
CACHE = os.path.join(DIR, "home-labels.json")
STT = ("127.0.0.1", 10300)
WOKE = {"turn", "shadow", "check", "barge"}  # first-stage wakes that started a turn at once
ASKED = {"first", "ask", "weak", "sent"}     # left to the second stage: a turn only if its clip was accepted
args = [a for a in sys.argv[1:] if a != "-v"]
verbose, days = "-v" in sys.argv[1:], int(args[0]) if args else 7
since = time.time() - days * 86400

def load(pattern):
    out = []
    for f in sorted(glob.glob(os.path.join(DIR, "wake", pattern))):
        for line in open(f):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("ts", 0) >= since and not r.get("inj"):
                out.append(r)
    return out

lines = [r for r in load("wakelog-*.jsonl") if r.get("ev") in ("wake", "near", "home", "home_near")]
clips = sorted(load("wake-*.jsonl"), key=lambda r: r["ts"])
try:
    cache = json.load(open(CACHE))
except (OSError, ValueError):
    cache = {}

def event(t, d=None, p=b""):
    b = json.dumps(d).encode() if d is not None else b""
    return json.dumps({"type": t, "data_length": len(b), "payload_length": len(p)}).encode() + b"\n" + b + p

def parakeet(wav):
    """wake2.said_alexa's question (the clip's last 1.6 s, normalised, «wake2»: not a turn), with time to spare: True/False/None."""
    with wave.open(os.path.join(DIR, "wake", wav)) as w:
        raw = w.readframes(w.getnframes())[-16000 * 16 // 10 * 2:]
    x = [int.from_bytes(raw[i:i + 2], "little", signed=True) for i in range(0, len(raw) - 1, 2)]
    g = min(100.0, 0.7 * 32767 / max(1, max((abs(v) for v in x), default=0)))
    pcm = b"".join(max(-32768, min(32767, int(v * g))).to_bytes(2, "little", signed=True) for v in x)
    fmt = {"rate": 16000, "width": 2, "channels": 1}
    try:
        with socket.create_connection(STT, timeout=10) as s:
            s.sendall(event("audio-start", fmt | {"wake2": True}) + event("audio-chunk", fmt, pcm) + event("audio-stop"))
            f = s.makefile("rb")
            while head := f.readline():
                h = json.loads(head)
                data = json.loads(f.read(int(h.get("data_length") or 0)) or b"{}")
                f.read(int(h.get("payload_length") or 0))
                if h.get("type") == "transcript":
                    return bool(re.search(r"\balexa\b", data.get("text") or "", re.I))
                if h.get("type") == "error":
                    return None
    except (OSError, ValueError):
        return None

def alexa(c, ask):
    if c.get("ok"):
        return True
    if c.get("stt") is not None:  # Parakeet already ran in the bridge
        return bool(c["stt"])
    if not ask:
        return False
    if c["wav"] not in cache:
        if not os.path.exists(os.path.join(DIR, "wake", c["wav"])):
            return None
        v = parakeet(c["wav"])
        if v is None:
            return None
        cache[c["wav"]] = v
        time.sleep(0.3)  # Parakeet also serves the Echo
    return cache[c["wav"]]

# occasions: lines within 1.5 s of the first one, with the clips sent from 0.5 s before to 2.5 s after
occ = []
for r in sorted(lines, key=lambda r: r["ts"]):
    if occ and r["ts"] - occ[-1]["t"] <= 1.5:
        occ[-1]["lines"].append(r)
    else:
        occ.append({"t": r["ts"], "lines": [r]})
for o in occ:
    end = max(r["ts"] for r in o["lines"])
    o["clips"] = [c for c in clips if o["t"] - 0.5 <= c["ts"] <= end + 2.5]
    old = [r for r in o["lines"] if r["ev"] in ("wake", "near")]
    o["home"] = [r for r in o["lines"] if r["ev"] == "home"]
    o["old_woke"] = any(r["ev"] == "wake" and r.get("out") in WOKE for r in old) or (
        any(r.get("out") in ASKED for r in old) and any(c.get("ok") for c in o["clips"]))
    o["home_woke"] = bool(o["home"])
    labels = [alexa(c, ask=o["home_woke"] and not o["old_woke"]) for c in o["clips"]]
    o["label"] = "alexa" if True in labels else "?" if None in labels else "no" if labels else "noclip"

def day(t):
    return datetime.datetime.fromtimestamp(t).strftime("%Y-%m-%d")

print("giorno      | «Alexa» vere: attuale / casa / entrambi / nessuno dei due* | solo casa: alexa / no / senza clip / ? | false con trillo: attuale / casa")
for d in sorted({day(o["t"]) for o in occ}):
    os_ = [o for o in occ if day(o["t"]) == d]
    real = [o for o in os_ if o["label"] == "alexa"]
    new = [o for o in os_ if o["home_woke"] and not o["old_woke"]]
    n = lambda xs, f: sum(1 for o in xs if f(o))
    print("%s  | %3d / %3d / %3d / %3d %34s| %3d / %3d / %3d / %3d %15s| %3d / %3d" % (
        d, n(real, lambda o: o["old_woke"]), n(real, lambda o: o["home_woke"]), n(real, lambda o: o["old_woke"] and o["home_woke"]),
        n(real, lambda o: not o["old_woke"] and not o["home_woke"]), "",
        n(new, lambda o: o["label"] == "alexa"), n(new, lambda o: o["label"] == "no"), n(new, lambda o: o["label"] == "noclip"),
        n(new, lambda o: o["label"] == "?"), "",
        n(os_, lambda o: o["old_woke"] and o["label"] == "no"), n(os_, lambda o: o["home_woke"] and o["label"] == "no")))
    if verbose:
        for o in new:
            h = o["home"][0]
            best = max((max(r.get("apm") or 0, r.get("raw") or 0) for r in o["lines"] if r["ev"] in ("wake", "near")), default=0)
            print("   solo casa %s %-6s casa %.2f %s, attuale %.2f, parola %s dBFS" % (
                datetime.datetime.fromtimestamp(h["ts"]).strftime("%H:%M:%S"), o["label"], max(h.get("apm") or 0, h.get("raw") or 0),
                h.get("out"), best, h.get("word")))
print("* «Alexa» viste solo come near miss sotto soglia (una clip c'è); quelle che nessuno dei due ha sentito sopra 0,25/0,5 non si vedono.")
fd = os.open(CACHE + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(cache, f)
os.replace(CACHE + ".tmp", CACHE)
EOF
