"""§12bj: 48-hour voice report, hour by hour and in total. Numbers and times only (no transcripts in the output).
Window: ~/voice-48h/window.json {"start": epoch, "end": epoch}, or `report.py START END` (epoch). Needs root (voice-capture is 700).
Sources: the wake log and the second-stage clips (DIR/wake), the clips' Parakeet labels (labels.json, made by label.py in its own
container), the Echo's CyberTickVoice lines (~/echo-turnlog/voice-log.txt) for times and turn outcomes, the turn log (DIR/turns-*)."""
import datetime, glob, json, os, re, statistics, sys, time

HOME = os.environ.get("REPORT_HOME", "/home/cyberzec")
DIR = os.environ.get("CAPTURE_DIR", "/opt/cyberecho/voice-capture")
WORK = os.path.join(HOME, "voice-48h")
LOG = os.path.join(HOME, "echo-turnlog", "voice-log.txt")
COV = os.path.join(HOME, "echo-turnlog", "coverage.txt")
IMMEDIATE = {"turn", "shadow", "barge"}      # a wake that started the turn at once (trillo at the detection)
ASKED = {"first", "ask", "sent", "weak"}     # left to the second stage: a turn only if it said yes
REPEAT_S = 10                                 # lost «Alexa» repeated within this: one attempt

if len(sys.argv) >= 3:
    start, end = float(sys.argv[1]), float(sys.argv[2])
else:
    w = json.load(open(os.path.join(WORK, "window.json")))
    start, end = float(w["start"]), float(w["end"])
end_eff = min(end, time.time())

def fmt(t):
    return datetime.datetime.fromtimestamp(t).strftime("%d/%m %H:%M:%S")

def jsonl(pattern, key="ts"):
    out = []
    for f in sorted(glob.glob(pattern)):
        for line in open(f):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if start - 5 <= r.get(key, 0) <= end + 5 and not r.get("inj"):
                out.append(r)
    return out

wl = sorted((r for r in jsonl(os.path.join(DIR, "wake", "wakelog-*.jsonl")) if r.get("ev") in ("wake", "near", "home", "home_near")), key=lambda r: r["ts"])
clips = sorted(jsonl(os.path.join(DIR, "wake", "wake-2*.jsonl")), key=lambda r: r["ts"])
turns = jsonl(os.path.join(DIR, "turns-*.jsonl"))
try:
    labels = json.load(open(os.path.join(WORK, "labels.json")))
except (OSError, ValueError):
    labels = {}

# ---- the Echo's own lines
LINE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+) +\d+ +\d+ [IWEF] CyberTickVoice: (.*)$")
elog = []
try:
    for line in open(LOG, errors="replace"):
        m = LINE.match(line)
        if m:
            t = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S.%f").timestamp()
            if start - 60 <= t <= end + 60:
                elog.append((t, m.group(2)))
except OSError:
    pass
elog.sort()
DET = re.compile(r"^(wake [\d.]+ (old|home)|wake near miss|home near|home wake)")
detections = [t for t, m in elog if DET.match(m)]
turn_marks = [t for t, m in elog if m.startswith("wake2 turn")]
lat = [(t, int(re.search(r"first audio (\d+) ms", m).group(1))) for t, m in elog if m.startswith("latency:") and re.search(r"first audio (\d+) ms", m)]
empties = [t for t, m in elog if m.startswith("turn empty:")]
noises = [t for t, m in elog if m.startswith("turn noise:")]

# ---- occasions: first-stage / home-model lines within 1.5 s of each other, with their clips
occ = []
for r in wl:
    if occ and r["ts"] - occ[-1]["end"] <= 1.5:
        occ[-1]["lines"].append(r); occ[-1]["end"] = r["ts"]
    else:
        occ.append({"t": r["ts"], "end": r["ts"], "lines": [r], "clips": []})
for c in clips:
    for o in reversed(occ):
        if o["t"] - 0.5 <= c["ts"] <= o["end"] + 2.5:
            o["clips"].append(c)
            break
occ = [o for o in occ if start <= o["t"] < end]
for i, o in enumerate(occ):
    o["next"] = occ[i + 1]["t"] if i + 1 < len(occ) else o["t"] + 30
    ls = [labels.get(c["wav"]) for c in o["clips"]]
    o["label"] = ("alexa" if any(x and x["alexa"] for x in ls) else "?" if any(x is None for x in ls) else "no") if ls else "noclip"
    o["imm"] = any(r["ev"] in ("wake", "home") and r.get("out") in IMMEDIATE for r in o["lines"])
    d = [t for t in detections if o["t"] - 3 <= t <= o["end"] + 1.5]   # Echo clock: both ends of a time come from its own lines
    o["det"] = min(d) if d else None
    tm = [t for t in turn_marks if o["det"] and o["det"] <= t <= o["det"] + 4]
    ok = any(c.get("ok") for c in o["clips"])
    o["conf"] = not o["imm"] and (bool(tm) or ok) and any(r.get("out") in ASKED for r in o["lines"])
    o["woke"] = o["imm"] or o["conf"]
    o["trill"] = 0.0 if o["imm"] and o["det"] else (min(tm) - o["det"] if o["conf"] and tm and o["det"] else None)
    seg = lambda xs: [t for t in xs if o["det"] and o["det"] - 1 <= t < min(o["next"], o["det"] + 30)]
    o["empty"], o["noise"], o["answer"] = bool(seg(empties)), bool(seg(noises)), bool(seg([t for t, _ in lat]))
    o["false"] = o["woke"] and (o["label"] == "no" or (o["label"] in ("noclip", "?") and (o["noise"] or o["empty"]) and not o["answer"]))
    o["unver"] = o["woke"] and o["label"] in ("noclip", "?") and not o["false"]

# lost «Alexa»: no wake; attempts within REPEAT_S are one; recovered = a wake follows within REPEAT_S
lost = [o for o in occ if o["label"] == "alexa" and not o["woke"]]
attempts = []
for o in lost:
    if attempts and o["t"] - attempts[-1]["last"] <= REPEAT_S:
        attempts[-1]["last"] = o["t"]; attempts[-1]["occ"].append(o)
    else:
        attempts.append({"t": o["t"], "last": o["t"], "occ": [o]})
for a in attempts:
    a["rec"] = any(o["woke"] and a["last"] < o["t"] <= a["last"] + REPEAT_S for o in occ)

def hour(t):
    return datetime.datetime.fromtimestamp(t).strftime("%d/%m %H")
hours, t = [], start - start % 3600
while t < end:
    hours.append(hour(t)); t += 3600
H = {h: dict(real=0, imm=0, conf=0, lost=0, rec=0, false=0, unver=0, trill=[], empty=0, noise=0, ans=0, lat=[], nearhome=0) for h in hours}
def row(t):
    return H.get(hour(t))
for o in occ:
    r = row(o["t"])
    if r is None:
        continue
    if o["label"] == "alexa":
        r["real"] += 1; r["imm"] += o["imm"]; r["conf"] += o["conf"]
    r["false"] += o["false"]; r["unver"] += o["unver"]
    if o["woke"] and o["trill"] is not None:
        r["trill"].append(o["trill"])
    if all(x["ev"] == "home_near" for x in o["lines"]) and not o["clips"]:
        r["nearhome"] += 1
for a in attempts:
    r = row(a["t"])
    if r is not None:
        r["lost"] += 1; r["rec"] += a["rec"]
for ts, d in ((empties, "empty"), (noises, "noise")):
    for t in ts:
        if start <= t < end and row(t): row(t)[d] += 1
for t, ms in lat:
    if start <= t < end and row(t):
        row(t)["ans"] += 1; row(t)["lat"].append(ms)

def q(xs, p):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]
def s(x, k=1.0, nd=2):
    return "-" if x is None else ("%.*f" % (nd, x * k))
def tt(xs):
    return "-" if not xs else "%s / %s" % (s(q(xs, .5)), s(q(xs, .9)))

now = datetime.datetime.now()
out = []
P = out.append
P("# Registro 48 ore della voce (CyberEcho, §12bj)")
P("")
P("Finestra: %s - %s (analizzato fino a %s). Generato %s. Solo numeri e orari: nessuna trascrizione." % (fmt(start), fmt(end), fmt(end_eff), now.strftime("%d/%m/%Y %H:%M")))
P("")
P("Come si legge: «Alexa» vera = una clip del secondo stadio in cui Parakeet sente «alexa/alex». *Subito* = trillo senza attesa (modello di casa sopra 0,97 o parola nitida); *dopo conferma* = il secondo stadio ha detto sì (+0,2-0,6 s); *perse* = «Alexa» vera senza wake, ripetizioni entro %d s contate una volta; *false* = wake con clip senza «alexa», o senza clip e turno vuoto/rumore; *tempo* = mediana / 90° percentile in secondi dal rilevamento (≈ fine di «Alexa» + 0,1-0,3 s) al trillo (subito = 0); *vuoti/rumore* = turni finiti senza parole dopo il trillo; *risposte* = n (mediana s dalla fine della domanda al primo audio)." % REPEAT_S)
P("")
P("| Ora | Alexa vere | subito | dopo conferma | perse (poi ripetute) | false | non verificabili | tempo al trillo (s) | turni vuoti | rumore | risposte | casa near 0,5-0,8 senza clip |")
P("|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|")
T = dict(real=0, imm=0, conf=0, lost=0, rec=0, false=0, unver=0, trill=[], empty=0, noise=0, ans=0, lat=[], nearhome=0)
for h in hours:
    r = H[h]
    for k, v in r.items():
        T[k] = T[k] + v
    P("| %s:00 | %d | %d | %d | %d (%d) | %d | %d | %s | %d | %d | %s | %d |" % (h, r["real"], r["imm"], r["conf"], r["lost"], r["rec"], r["false"], r["unver"], tt(r["trill"]),
      r["empty"], r["noise"], "%d (%s)" % (r["ans"], s(q(r["lat"], .5), 0.001)) if r["ans"] else "0", r["nearhome"]))
r = T
P("| **Totale** | **%d** | **%d** | **%d** | **%d (%d)** | **%d** | **%d** | **%s** | **%d** | **%d** | **%s** | **%d** |" % (r["real"], r["imm"], r["conf"], r["lost"], r["rec"], r["false"], r["unver"], tt(r["trill"]),
  r["empty"], r["noise"], "%d (%s)" % (r["ans"], s(q(r["lat"], .5), 0.001)) if r["ans"] else "0", r["nearhome"]))
P("")
real, got = r["real"], r["imm"] + r["conf"]
P("## In breve")
P("- «Alexa» vere sentite dal secondo stadio (clip): %d. Colte: %d (%d subito, %d dopo conferma). Perse: %d tentativi (%d poi colte con una ripetizione entro %d s)." % (real, got, r["imm"], r["conf"], r["lost"], r["rec"], REPEAT_S))
if real or r["lost"]:
    P("- Su %d tentativi (colte + perse, ripetizioni contate una volta): colti al primo tentativo %d%%." % (got + r["lost"], round(100 * got / max(1, got + r["lost"]))))
P("- Attivazioni false: %d (wake con clip senza «alexa» o turno vuoto/rumore senza clip); non verificabili (wake senza clip): %d." % (r["false"], r["unver"]))
P("- Dal rilevamento al trillo: %s s (mediana / 90°), massimo %s s su %d wake." % (tt(r["trill"]), s(max(r["trill"]) if r["trill"] else None), len(r["trill"])))
P("- Turni vuoti dopo il trillo: %d, turni di rumore: %d, risposte: %d." % (r["empty"], r["noise"], r["ans"]))
unlab = sum(1 for o in occ for c in o["clips"] if c["wav"] not in labels)
P("- Clip del secondo stadio nella finestra: %d (senza etichetta Parakeet: %d)." % (sum(len(o["clips"]) for o in occ), unlab))
disc = sum(1 for o in occ for c in o["clips"] if c.get("ok") and labels.get(c["wav"]) and not labels[c["wav"]]["alexa"])
P("- Secondo stadio «sì» ma Parakeet non sente «alexa» nella clip (verificatore/openWakeWord): %d clip." % disc)
P("")

P("## Turni registrati (voice-capture)")
stt = [x for x in turns if x.get("kind") == "stt"]
br = [x for x in turns if x.get("kind") == "bridge"]
P("- Turni con WAV: %d (testo vuoto: %d; mediana STT %s s). Richieste al bridge: %d (%s)." % (
    len(stt), sum(1 for x in stt if not (x.get("text") or "").strip()), s(statistics.median([x["stt_s"] for x in stt if "stt_s" in x]) if stt else None),
    len(br), ", ".join("%s %d" % (k, sum(1 for x in br if x.get("route") == k)) for k in ("local", "search", "gpt"))))
hr = {}
for x in stt:
    k = hour(x["ts"]); a = hr.setdefault(k, [0, 0]); a[0] += 1; a[1] += not (x.get("text") or "").strip()
P("- Per ora (turni / vuoti): " + (", ".join("%s: %d/%d" % (k[6:] + "h", *v) for k, v in sorted(hr.items(), key=lambda kv: kv[0][3:5] + kv[0][:2] + kv[0][6:])) or "nessuno"))
P("")

P("## Registrazione: tutto è arrivato?")
cov = []
try:
    for line in open(COV):
        m = dict(p.split("=", 1) for p in line.split() if "=" in p)
        if start - 7200 <= float(m.get("collected", 0)) <= end + 7200:
            cov.append(m)
except (OSError, ValueError):
    pass
cov.sort(key=lambda m: float(m["collected"]))
P("- Righe CyberTickVoice copiate dal logcat nella finestra: %d. Raccolte in %s: %d." % (len(elog), os.path.basename(COV), len(cov)))
gaps, reboots = [], []
prev = None
for m in cov:
    try:
        oldest = datetime.datetime.strptime(m["oldest"].replace("_", " "), "%Y-%m-%d %H:%M:%S.%f").timestamp()
    except (KeyError, ValueError):
        oldest = None
    if prev:
        if m.get("boot") != prev.get("boot"):
            reboots.append((float(prev["collected"]), float(m["collected"])))
        elif oldest and oldest > float(prev["collected"]) + 1:
            gaps.append((float(prev["collected"]), oldest))
    prev = m
P("- Riavvii dell'Echo rilevati (boot_id diverso tra due raccolte): %d%s." % (len(reboots), "".join("; tra %s e %s (righe perse dopo l'ultima raccolta)" % (fmt(a), fmt(b)) for a, b in reboots)))
P("- Buchi (il buffer da 8 MiB ha perso righe prima della raccolta): %d%s." % (len(gaps), "".join("; %s - %s" % (fmt(a), fmt(b)) for a, b in gaps)))
if cov:
    ivs = [float(b["collected"]) - float(a["collected"]) for a, b in zip(cov, cov[1:])]
    P("- Intervallo tra raccolte: mediana %s min, massimo %s min." % (s(statistics.median(ivs) if ivs else None, 1 / 60, 1), s(max(ivs) if ivs else None, 1 / 60, 1)))
P("- Wakelog: %d righe; clip del secondo stadio: %d (WAV in wake/); turni: %d STT + %d bridge." % (len(wl), len(clips), len(stt), len(br)))
P("")

P("## Perse (da riascoltare/etichettare)")
if not attempts:
    P("Nessuna.")
for a in attempts:
    o = a["occ"][0]
    best = max((max(x.get("apm") or 0, x.get("raw") or 0) for x in o["lines"]), default=0)
    ws = [x.get("word") for x in o["lines"] if x.get("word") is not None]
    P("- %s: punteggio massimo %.2f, parola %s dBFS, %d volte entro %d s%s." % (fmt(a["t"]), best, "%.0f" % ws[0] if ws else "?", len(a["occ"]), REPEAT_S, ", poi colta" if a["rec"] else ", non ripetuta o non colta"))
P("")
P("## Attivazioni false")
fl = [o for o in occ if o["false"]]
if not fl:
    P("Nessuna.")
for o in fl:
    P("- %s: etichetta clip %s, %s, turno %s." % (fmt(o["t"]), o["label"], "subito" if o["imm"] else "dopo conferma", "vuoto" if o["empty"] else "rumore" if o["noise"] else "con risposta" if o["answer"] else "?"))
P("")
P("## Limiti")
P("- «Alexa» non sentite dal modello e senza near miss (punteggio sotto 0,20 del vecchio; sotto 0,5 della casa) non lasciano né riga né clip: non si contano. Il modello di casa non manda clip dei suoi near miss (senza build): la colonna «casa near senza clip» è solo il conteggio, l'etichetta è ignota.")
P("- Le clip sono quelle del secondo stadio; «subito» conta le wake con clip di verifica (300 ms dopo). Wake senza clip: «non verificabili».")
P("- Il tempo al trillo parte dal rilevamento (riga del logcat), non dalla fine esatta della parola. Una wake al barge-in (l'Echo parla) vale 0.")
path = os.path.join(HOME, "voice-48h-report-%s.md" % now.strftime("%Y%m%d"))
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    f.write("\n".join(out) + "\n")
try:
    os.chown(path, 1000, 1000)
except OSError:
    pass
print(path)
print("\n".join(out[:20]))
