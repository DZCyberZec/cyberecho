"""§12bj: labels second-stage clips with Parakeet («alexa/alex» in the clip's last 1.6 s), in its own container.
Takes the clips of /wake/wake-2*.jsonl inside /out/window.json's window that /out/labels.json lacks, adds the answers to it {wav: {"alexa": bool, "text": str}}.
Runs as: docker run --cpuset-cpus 2,3 --cpus 2 ... cyberecho-server:1 python /label.py (see voice-48h-report.sh). Text stays on cyberhub."""
import glob, json, os, re, sys, wave
sys.path.insert(0, "/app")
import numpy as np
import voice

ALEXA = re.compile(r"\balex(a)?\b", re.I)
TAIL = 16000 * 16 // 10  # as wake2.said_alexa: the last 1.6 s, normalised
path = "/out/labels.json"
try:
    labels = json.load(open(path))
except (OSError, ValueError):
    labels = {}
win = json.load(open("/out/window.json"))
todo = []
for f in sorted(glob.glob("/wake/wake-2*.jsonl")):
    for line in open(f):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if win["start"] - 5 <= r.get("ts", 0) <= win["end"] + 5 and r.get("wav") not in labels and re.fullmatch(r"[0-9a-f]{10,20}\.wav", r.get("wav") or ""):
            todo.append(r["wav"])
voice.load_parakeet()
for n, name in enumerate(todo, 1):
    try:
        with wave.open(os.path.join("/wake", name)) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)[-TAIL:].astype(np.float32)
        x = np.clip(x * min(100.0, 0.7 * 32767 / max(1.0, float(np.abs(x).max(initial=0)))), -32768, 32767).astype(np.int16)
        text = voice.transcribe_pcm(x.tobytes(), 16000)
    except Exception as e:  # a missing/odd clip: no label, the report counts it as «?»
        print("skip", name, type(e).__name__, file=sys.stderr)
        continue
    labels[name] = {"alexa": bool(ALEXA.search(text)), "text": text}
    if n % 25 == 0:
        print(n, "/", len(todo), file=sys.stderr)
fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(labels, f)
os.replace(path + ".tmp", path)
print("labelled", len(todo))
