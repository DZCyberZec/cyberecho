"""The bridge's own web search: a question about what changes ("la nazionale gioca stasera?") is searched on the home
SearXNG before the model is asked, and the results go into its first request, so it answers in one round instead
of asking the device for web_search (one more model round, ~4 s measured 12 nov). The device's web_search stays
as the fallback when the model still wants it.
"""

import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

from intents import clean

# Empty: off. On cyberhub the bridge runs in the host network, next to SearXNG's published port.
SEARCH_URL = os.environ.get("SEARCH_URL", "")
TIMEOUT = 3      # SearXNG's own engine timeout is 2 s (HANDOFF §12r): past this the model answers without
RESULTS = 5
# The same question again within 10 min is answered from here: Google CSE and Brave block the home IP after
# bursts (§12t): a question asked again need not reach them again.
CACHE_S = 600
_cache, _lock = {}, threading.Lock()

# A question about what changes = a topic that changes AND a word tying it to now; or a topic that is always news.
_TOPIC = (r"partit[ae]|gioca|giocano|gioco|nazionale|campionato|serie a|champions|coppa|derby|gran premio|formula 1|"
          r"motogp|gara|juve\w*|inter|milan|napoli|roma|lazio|atalanta|fiorentina|torino|sinner|vint[oa]|vince|vincerà|"
          r"segnato|risultat[oi]|chiude|chiudono|chiuso|chiusa|apre|aprono|apert[oaie]|orari[o]?|prezz[oi]|costa|costano|"
          r"film|cinema|tv|televisione|concert[oi]|event[oi]|spettacol[oi]|sagra|mercat[oi]|mostra|programma|"
          r"traffico|treni?|vol[oi]|autostrada|sciopero|elezioni|govern[oi]|succede|successo")
_NOW = (r"oggi|stasera|stanotte|stamattina|stamani|domani|dopodomani|ieri|adesso|ora|in questo momento|attual\w*|"
        r"ancora|questa settimana|questo (?:fine settimana|weekend|mese|anno)|quest'anno|nel weekend|stagione|"
        r"ultim\w+|prossim\w+|recent\w+|quando|lunedì|martedì|mercoledì|giovedì|venerdì|sabato|domenica|"
        r"lunedi|martedi|mercoledi|giovedi|venerdi")
_ALWAYS = (r"notizi[ae]|news|telegiornale|ultime|classifica|quotazion[ei]|spread|borsa|"
           r"(?:prezzo|costa|quanto vale|cambio)(?: \w+){0,3} (?:benzina|gasolio|diesel|metano|gpl|bitcoin|oro|dollaro|sterlina)")
_FRESH = re.compile(rf"\b(?:{_ALWAYS})\b|(?=.*\b(?:{_TOPIC})\b)(?=.*\b(?:{_NOW})\b)")
# Weather has its own tools (and local answers); a year gone by is history, not news.
_NOT = re.compile(r"\b(?:meteo|tempo fa|piove|pioverà|pioggia|nevica|neve|gradi|temperatura|caldo|freddo|vento|"
                  r"1\d{3}|20[01]\d|202[0-5]|timer|sveglia|luce|luci|ricetta|"
                  r"accendi|spegni)\b")
# History, not news: "quando è nato Sinner", "chi ha inventato la radio". "ultime notizie" (_ALWAYS) still wins.
_HISTORY = re.compile(r"\b(?:(?:quando|dove) (?:[eè] |sono |fu )?(?:stat[oa] |nat[oa]|mort[oa]|fondat[oa]|inventat[oa]|scopert[oa]|costruit[oa])|"
                      r"chi ha (?:inventato|scoperto|fondato|costruito))")
# Opening hours and what is on: the place is where the device is, unless the question names one.
_LOCAL = re.compile(r"\b(?:chiude|chiudono|chiuso|chiusa|apre|aprono|apert[oaie]|orari[o]?|cinema|sagra|mercat[oi]|"
                    r"event[oi]|mostra|spettacol[oi]|concert[oi])\b")


def wanted(text):
    """True for a question whose answer changes with time (scores, schedules, opening hours, prices, news)."""
    t = clean(text)
    if not _FRESH.search(t) or _NOT.search(t):
        return False
    return bool(re.search(rf"\b(?:{_ALWAYS})\b", t)) or not _HISTORY.search(t)


def query(text, place=""):
    """What to type into the search engine: the question itself, with the device's place for local things."""
    q = re.sub(r"^(?:(?:ehi|hey|ok) )?(?:alexa\W+|(?:alex|alessa|alexia|alexi)[,.!?:;]\s*)", "", text.strip(), flags=re.I)
    if place and _LOCAL.search(clean(q)) and place.lower() not in q.lower():
        q += " " + place
    return q


def _clip(s, n):
    s = " ".join(str(s or "").split())
    if len(s) <= n:
        return s
    cut = s[:n]
    i = cut.rfind(" ")
    return (cut[:i] if i > n // 2 else cut) + " ..."


def format_results(r):
    """SearXNG JSON -> the lines TECHO5's and CyberTick's web_search give the model (WebSearch.kt format())."""
    out = []
    for a in (r.get("answers") or [])[:2]:
        t = a.get("answer") if isinstance(a, dict) else a
        if isinstance(t, str) and t.strip():
            out.append("answer: " + _clip(t, 300))
    for b in (r.get("infoboxes") or [])[:1]:
        if isinstance(b, dict) and str(b.get("content") or "").strip():
            out.append(f"about {_clip(b.get('infobox'), 60)}: " + _clip(b["content"], 300))
    for i, x in enumerate([x for x in r.get("results") or [] if isinstance(x, dict)][:RESULTS], 1):
        host = (urllib.parse.urlsplit(str(x.get("url") or "")).hostname or "").removeprefix("www.")
        out.append(f"{i}. {_clip(x.get('title'), 90)} <{host}> {_clip(x.get('content'), 200)}".rstrip())
    return "\n".join(out) or "no results"


def run(q):
    """The results as text, or None when the search server is off, slow or broken (the model then answers alone)."""
    if not SEARCH_URL:
        return None
    url = SEARCH_URL.rstrip("/") + "/search?" + urllib.parse.urlencode({"format": "json", "language": "it", "q": q})
    now = time.monotonic()
    with _lock:
        for k in [k for k, (t, _) in _cache.items() if now - t >= CACHE_S]:
            del _cache[k]
        if url in _cache:
            return _cache[url][1]
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
            r = json.loads(resp.read(1 << 20))
    except (OSError, ValueError):
        return None
    if not isinstance(r, dict):
        return None
    text = format_results(r)
    if text != "no results":  # empty is what blocked engines give: asking again later may work
        with _lock:
            _cache[url] = (now, text)
    return text
