"""Lights and plugs in Home Assistant (its Tuya / Smart Life integration), switched by the bridge itself:
TECHO5 knows nothing about them. Off unless HA_URL is set and HA_TOKEN_FILE holds a long-lived token.

Every failure becomes an empty list, False or an Italian sentence: a light must never break a turn.
"""

import fnmatch
import http.client
import json
import os
import re
import time
import urllib.parse

import local

# shortcut: a per-socket-operation timeout, so an HA that trickles bytes could take longer; HA runs next to the bridge
TIMEOUT = 3
CACHE_SECONDS = 60
MAX_BODY = 8 << 20           # /api/states of a big house is a few MB at most
DOMAINS = ("light", "switch")
NAMESPACE = "casa"           # apart from TECHO5's: these calls are run here and never sent to TECHO5
_cache = []                  # [(monotonic time, entities)]
DOWN_SECONDS = 10            # a failed fetch is remembered this long: HA off must not cost TIMEOUT on every phrase
_down = [float("-inf")]      # monotonic time of the last failed fetch
# The Echo itself is in HA too (ESPHome): its screen is light.kitchen_cucina_screen, and "spegni tutte le
# luci" must never turn it off. HA_EXCLUDE replaces this list: entity ids and "prefix*" patterns, by commas.
# cucina-app's own entity for the Echo's screen (light.echo_cucina_schermo, packages/cucina_echo.yaml) is the same screen.
EXCLUDE = "light.kitchen_cucina_*,switch.kitchen_cucina_*,switch.cucina_*,light.echo_cucina_*"


def config():
    """(base URL, token) or None when the feature is off. The token is never logged."""
    url, path = os.environ.get("HA_URL", "").strip(), os.environ.get("HA_TOKEN_FILE", "").strip()
    if not url or not path:
        return None
    try:
        with open(path, encoding="utf-8") as f:
            token = f.read().strip()
    except (OSError, ValueError):
        return None
    u = urllib.parse.urlsplit(url)
    return (url.rstrip("/"), token) if token and u.scheme in ("http", "https") and u.netloc else None


def _call(method, path, body=None):
    """Parsed JSON of a 200 answer from HA, else None."""
    cfg = config()
    if not cfg:
        return None
    u = urllib.parse.urlsplit(cfg[0])
    conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.netloc, timeout=TIMEOUT)
    try:
        conn.request(method, u.path + path, body=None if body is None else json.dumps(body).encode(),
                     headers={"Authorization": "Bearer " + cfg[1], "Content-Type": "application/json"})
        r = conn.getresponse()
        data = r.read(MAX_BODY)
        return json.loads(data) if r.status == 200 else None
    except (OSError, ValueError, http.client.HTTPException):
        return None
    finally:
        conn.close()


# Entities HA hides, like the switches a "switch as light" helper took over: not offered twice.
_HIDDEN = ("{{ states | selectattr('domain', 'in', ['light', 'switch']) | map(attribute='entity_id')"
           " | select('is_hidden_entity') | list | tojson }}")


def tidy(name):
    """Tuya's names as HA composes them -> what is said: "Channel 1 cucina" -> "cucina",
    "Camera Dany camera Dany" -> "Camera Dany", "Ospiti Interruttore" -> "Ospiti"."""
    n = re.sub(r"^channel \d+\s+", "", " ".join(name.split()), flags=re.I)
    n = re.sub(r"\s+interruttore$", "", n, flags=re.I)
    w = n.split()
    half = len(w) // 2
    if len(w) % 2 == 0 and half and [x.lower() for x in w[:half]] == [x.lower() for x in w[half:]]:
        n = " ".join(w[:half])
    return n


def _excluded(entity_id):
    return any(fnmatch.fnmatchcase(entity_id, p.strip())
               for p in os.environ.get("HA_EXCLUDE", EXCLUDE).split(",") if p.strip())


def _names():
    """HA_NAMES, "entity_id=Nome" by commas: the names our layer gives, e.g. lights Smart Life switches together
    shown and said as one ("light.anticamera=Camera", the others in HA_EXCLUDE), or plugs named as the app shows
    them. "Nome|Altro|..." also answers to the others. A renamed one answers only to its names."""
    pairs = (p.partition("=") for p in os.environ.get("HA_NAMES", "").split(","))
    return {k.strip(): v.strip() for k, _, v in pairs if k.strip() and v.strip()}


def entities():
    """[{"id", "name", "state", "brightness" (percent or None)}] for light.* and switch.*, but HA's hidden
    ones and HA_EXCLUDE's; [] if HA fails."""
    if _cache and time.monotonic() - _cache[0][0] < CACHE_SECONDS:
        return _cache[0][1]
    if time.monotonic() - _down[0] < DOWN_SECONDS:
        return []
    states = _call("GET", "/api/states")
    if not isinstance(states, list):
        _down[0] = time.monotonic()
        return []
    hidden = _call("POST", "/api/template", {"template": _HIDDEN})
    hidden = set(hidden) if isinstance(hidden, list) else set()
    found, names = [], _names()
    for s in states:
        if not isinstance(s, dict) or not isinstance(s.get("entity_id"), str):
            continue
        domain, _, obj = s["entity_id"].partition(".")
        if domain not in DOMAINS or not obj or s["entity_id"] in hidden or _excluded(s["entity_id"]):
            continue
        a = s["attributes"] if isinstance(s.get("attributes"), dict) else {}
        name, b = a.get("friendly_name"), a.get("brightness")
        label, *aliases = [x.strip() for x in names.get(s["entity_id"], "").split("|")]
        found.append({"id": s["entity_id"], **({"renamed": True, "aliases": aliases} if label else {}),
                      "name": label or (tidy(name) if isinstance(name, str) and name.strip() else obj.replace("_", " ")),
                      "state": str(s.get("state", "")),
                      "brightness": round(b * 100 / 255) if isinstance(b, (int, float)) and not isinstance(b, bool) else None})
    _cache[:] = [(time.monotonic(), found)]
    return found


_FILLER = set("il lo la i gli le l un una di del dello della dei degli delle in nel nello nella nei negli nelle "
              "a al allo alla ai agli alle da dal dallo dalla sul sullo sulla "
              "luce luci lampada lampade lampadina lampadine".split())
_ALL = ("tutte", "tutti", "tutto")
_HOME = {"casa", "tutta"}  # "tutte le luci di (tutta) casa"
# One of these alone says where, not what: it never picks a plug by a partial match ("la luce di sopra").
_WHERE = {"sopra", "sotto", "là", "lì", "qua", "qui", "su", "giù", "fuori", "dentro", "davanti", "dietro"}


def _words(text):
    return [w for w in re.sub(r"\W+", " ", text.lower()).split() if w not in _FILLER]


def _stem(words):
    """"scala", "scale", "scali" -> "scal": a name still matches when the recogniser (or the speaker) swaps
    the final vowel, singular for plural. Words of 3 letters or less ("uno", "due", "sx") stay whole."""
    return " ".join(w[:-1] if len(w) > 3 and w[-1] in "aeio" else w for w in words)


def _keys(e):
    """The name, and the entity id's own words (light.camera_dany -> "camera dany"): either may be said.
    A name from HA_NAMES alone: light.camera renamed "Camera canale 1" must not answer to "camera" any more."""
    if e.get("renamed"):
        return {_stem(_words(n)) for n in [e["name"], *e.get("aliases", [])]}
    return {_stem(_words(e["name"])), _stem(_words(e["id"].partition(".")[2].replace("_", " ")))}


def find(name):
    """(entities a spoken name means, whether it said "tutte"). "tutte le luci [della cucina]" and a bare
    "la luce" only ever mean lights, never a plug; "tutte le luci di casa" is every light. Any other name may be
    a plug too (a lamp on a plug is a light to whoever says it), but a plug answers to "luce"/"luci" or to one
    word of place ("sopra") only by its whole name. Words compare by stem; more than one match is for comanda."""
    said, words = set(re.sub(r"\W+", " ", name.lower()).split()), _words(name)
    every = bool(words) and words[0] in _ALL
    rest = words[1:] if every else words
    if "casa" in rest and set(rest) <= _HOME and (every or "luci" in said):
        every, rest = True, []
    q = _stem(rest)
    pool = [e for e in entities() if e["id"].startswith("light.")] if every or not q else entities()
    if not q:
        return pool, every
    exact = [e for e in pool if q in _keys(e)]
    if exact and not every:
        return exact, every
    # A plug is no partial match for "luce"/"luci" nor for one word of place: it needs its own name.
    plugs = not {"luce", "luci"} & said and not (len(rest) == 1 and rest[0] in _WHERE)
    return [e for e in pool if (plugs or e["id"].startswith("light.")) and any(f" {q} " in f" {k} " for k in _keys(e))], every


def switch(entity_ids, on, brightness=None):
    """turn_on/turn_off per domain; brightness_pct only reaches lights. True if HA accepted every call."""
    ok = bool(entity_ids)
    for domain in sorted({e.partition(".")[0] for e in entity_ids}):
        if domain not in DOMAINS:
            ok = False
            continue
        data = {"entity_id": [e for e in entity_ids if e.startswith(domain + ".")]}
        if on and brightness is not None and domain == "light":
            data["brightness_pct"] = brightness
        ok = _call("POST", f"/api/services/{domain}/{'turn_on' if on else 'turn_off'}", data) is not None and ok
    _cache.clear()  # states changed: the next list is fetched again
    return ok


_NUMBERED = re.compile(r" (?:\d+|uno|due|tre|quattro)$")


def _channels(targets):
    """"presa sopra scale 1" and "presa sopra scale 2", "cucina interna" and "cucina interna 2": numbered
    parts of one thing, meant together when the number was not said. Two things with the same name
    ("Soggiorno", "Lampada del soggiorno") or different names ("cucina", "presa frigo cucina") stay ambiguous."""
    names = [" ".join(_words(e["name"])) for e in targets]
    return len(set(names)) == len(names) and len({_NUMBERED.sub("", n) for n in names}) == 1


def _called(e):
    """"luce cucina", "presa sopra scale 1": one entity as the confirmation says it."""
    said = " ".join(_words(e["name"])) or e["name"].lower()
    if e["id"].startswith("light."):
        return "luce " + said
    return said if said.split()[0] == "presa" else "presa " + said


def comanda(nome, on, brightness=None):
    """Switch what `nome` means -> (kind, Italian sentence); kind is ok, failed, missing, many or down."""
    if not entities():
        return "down", "Non riesco a raggiungere le luci adesso."
    targets, every = find(nome)
    label = " ".join(w for w in _words(nome) if w not in _ALL)
    if not targets:
        return "missing", f"Non trovo una luce chiamata {label}." if label else "Non trovo nessuna luce."
    if len(targets) > 1 and not every and not _channels(targets):
        names = [e["name"] for e in targets]
        return "many", f"Ci sono più luci con questo nome: {', '.join(names[:-1])} e {names[-1]}. Quale?"
    ok = switch([e["id"] for e in targets], on, brightness)
    pct = f" {local.al(brightness)}{brightness}%" if on and brightness and any(e["id"].startswith("light.") for e in targets) else ""
    verb = "accendere" if on else "spegnere"
    if len(targets) == 1:
        said = _called(targets[0])
        return ("ok", f"{said.capitalize()} {'accesa' if on else 'spenta'}{pct}.") if ok else \
            ("failed", f"Non sono riuscito a {verb} la {said}.")
    lights = [e["id"].startswith("light.") for e in targets]
    noun = "luci" if all(lights) else "prese" if not any(lights) else "luci e prese"
    # The words all their names share, "Spente 2 prese sopra scale.": nothing for "tutte le luci" of a house.
    shared = [w for w in _words(targets[0]["name"]) if w != "presa" and all(w in _words(e["name"]) for e in targets)]
    return ("ok", f"{'Accese' if on else 'Spente'} {len(targets)} {' '.join([noun] + shared)}{pct}.") if ok else \
        ("failed", f"Non sono riuscito a {verb} le {noun}.")


def accese():
    """"Sono accese: tavolo e sala." from the cached states: lights only, as for "tutte le luci"; None if HA
    does not answer."""
    found = entities()
    if not found:
        return None
    on = [e["name"] for e in found if e["id"].startswith("light.") and e["state"] == "on"]
    if not on:
        return "Nessuna luce accesa."
    return f"È accesa: {on[0]}." if len(on) == 1 else f"Sono accese: {', '.join(on[:-1])} e {on[-1]}."


def stato(nome, acceso):
    """"No, la luce cucina è spenta." for one light or plug asked about by name (`acceso`: whether it was
    asked if on); None for an unknown or ambiguous name, "tutte", or a state neither on nor off."""
    targets, every = find(nome) if entities() else ([], False)
    if every or len(targets) != 1 or targets[0]["state"] not in ("on", "off"):
        return None
    on = targets[0]["state"] == "on"
    return f"{'Sì' if on == acceso else 'No'}, la {_called(targets[0])} è {'accesa' if on else 'spenta'}."


TOOLS = {"type": "namespace", "name": NAMESPACE, "description": "Luci e prese della casa.", "tools": [
    {"type": "function", "name": "luci_elenco", "strict": False,
     "description": "Elenca luci e prese della casa con nome, stato (on/off) e luminosità in percentuale.",
     "parameters": {"type": "object", "properties": {}}},
    {"type": "function", "name": "luci_comanda", "strict": False,
     "description": "Accende o spegne una luce o presa per nome (\"tutte\" per tutte le luci). "
                    "luminosita in percentuale, solo per accendere.",
     "parameters": {"type": "object", "properties": {
         "nome": {"type": "string", "description": "Il nome della luce come in luci_elenco, o \"tutte\"."},
         "azione": {"type": "string", "enum": ["accendi", "spegni"]},
         "luminosita": {"type": "integer", "minimum": 1, "maximum": 100}},
         "required": ["nome", "azione"]}}]}
NAMES = {t["name"] for t in TOOLS["tools"]}


def run(name, arguments):
    """One call of the bridge's own tools by the model -> the output text it gets back."""
    try:
        args = json.loads(arguments or "{}")
    except ValueError:
        args = None
    if not isinstance(args, dict):
        return "errore: argomenti non validi"
    if name == "luci_elenco":
        found = [{"nome": e["name"], "tipo": "luce" if e["id"].startswith("light.") else "presa", "stato": e["state"]}
                 | ({"luminosita": e["brightness"]} if e["brightness"] is not None else {}) for e in entities()]
        return json.dumps(found, ensure_ascii=False) if found else "Home Assistant non risponde o non ha luci."
    if name == "luci_comanda":
        nome, azione, lum = args.get("nome"), args.get("azione"), args.get("luminosita")
        if not isinstance(nome, str) or azione not in ("accendi", "spegni"):
            return "errore: servono nome e azione (accendi o spegni)"
        if lum is not None and (isinstance(lum, bool) or not isinstance(lum, (int, float)) or not 1 <= lum <= 100):
            return "errore: luminosita va da 1 a 100"
        return comanda(nome, azione == "accendi", None if lum is None else round(lum))[1]
    return "errore: funzione sconosciuta"
