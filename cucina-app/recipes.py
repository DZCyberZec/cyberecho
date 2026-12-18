"""Ricette (PAGES-SPEC §1): recipes imported from schema.org pages, stored as recipes/<id>.json for CyberTick.

`recipes/` is a rw volume (uid 10001): <id>.json and media/ (MP4/HLS files served with Range; the cover <id>.<hash8>.webp, 800 px, and its
thumbnail <id>.<hash8>.t.webp, 320 px; the step photos <id>.s<step>.<n>.<hash8>.webp, 800 px; all WebP made with libvips, the hash is of the content,
so a re-import with other photos has other URLs, §12ah). Writes are atomic. The import is a trust boundary: http(s) only, public addresses
only (the name is resolved once, checked, and that address is the one connected to, so redirects and DNS rebinding cannot reach the LAN), 10 s per
socket operation and 15 s per download, 2 MB page, 3 MB cover, 12 MB per step photo.
"""
import hashlib
import html
import html.parser
import io
import http.client
import ipaddress
import json
import math
import os
import re
import shutil
import socket
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib
from pathlib import Path

import step_align

DIR = Path(os.environ.get("CUCINA_RECIPES", "/app/recipes"))
PREFIX = "/api/v1/recipes"
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")  # used with fullmatch: "$" would let a trailing newline through
MEDIA_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,127}")
STEP_MAX, ING_MAX, LIST_MAX = 2000, 200, 100  # a 2 MB page must not become a 2 MB recipe
PAGE_MAX, IMAGE_MAX, TIMEOUT = 2 << 20, 3 << 20, 10
UA = "Mozilla/5.0 (Linux; Android 11) CyberTick-recipes/1"
NO_RECIPE = {"error": "nessuna ricetta schema.org trovata"}
PHOTO_MAX, PHOTOS_PER_STEP, PHOTO_SIDE, PHOTO_Q, GAP = 40, 4, 800, 75, 1.0  # step photos: per recipe, per step, long side px, WebP quality; GAP = s between requests to one site
FETCH_TOTAL, PHOTOS_TOTAL, PHOTO_FILE_MAX = 15, 90, 12 << 20  # s for one download, s for all the photos of a recipe, bytes of one photo
PHOTO_PX, PHOTO_PX_WHOLE = 64_000_000, 6_000_000  # pixels: JPEG/WebP/plain PNG are shrunk while decoding (a few MB of RAM), interlaced PNG and GIF are decoded whole
COVER_SIDE, THUMB_SIDE, THUMB_Q = 800, 320, 70  # cover and list thumbnail: long side px (never enlarged), thumbnail WebP quality
HASHED = re.compile(r"\.[0-9a-f]{8}(?:\.t)?\.webp")  # a media name with the content hash in it (immutable)
MEDIA_TYPES = {".webp": "image/webp", ".mp4": "video/mp4", ".m3u8": "application/vnd.apple.mpegurl", ".ts": "video/mp2t", ".m4s": "video/iso.segment"}


# ---------------------------------------------------------------- safe fetch

_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _public(ip):
    a = ipaddress.ip_address(ip)
    a = getattr(a, "ipv4_mapped", None) or a
    if a.version == 6 and a in _NAT64:  # 64:ff9b::/96 carries an IPv4 address: judge that one
        a = ipaddress.ip_address(int(a) & 0xFFFFFFFF)
    return a.is_global and not a.is_multicast


def check_url(url):
    """ValueError unless url is http(s) to a host whose every address is public."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("URL non valido")
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise ValueError("host sconosciuto")
    if not infos or not all(_public(i[4][0]) for i in infos):
        raise ValueError("indirizzo privato non ammesso")


def _connect(address, timeout, source_address=None):
    """socket.create_connection, but the name is resolved once, every answer must be public, and the first one is what we connect to."""
    host, port = address
    ips = [i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)]
    if not ips or not all(_public(ip) for ip in ips):
        raise ValueError("indirizzo privato non ammesso")
    return socket.create_connection((ips[0], port), timeout, source_address)  # HTTPS still verifies the certificate against the host name (SNI untouched)


class _Guard:
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._create_connection = _connect

    def connect(self):
        super().connect()
        if not _public(self.sock.getpeername()[0]):  # the address actually connected: redirects and rebinding included
            self.sock.close()
            raise ValueError("indirizzo privato non ammesso")


class _Http(_Guard, http.client.HTTPConnection):
    pass


class _Https(_Guard, http.client.HTTPSConnection):
    pass


class _HttpHandler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_Http, req)


class _HttpsHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_Https, req, context=self._context)


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)  # every hop: http(s) only and a public name, before anything connects (urllib would also follow ftp://)
        if (guard := getattr(req, "guard", None)) and (why := guard(newurl)):
            raise ValueError(why)
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new is not None:
            new.guard = guard
        return new


# Only these handlers: build_opener() would add FTPHandler, FileHandler and DataHandler, and a redirect to ftp://lan-host:port/ reached the LAN.
_opener = urllib.request.OpenerDirector()
for _h in (urllib.request.ProxyHandler({}), _HttpHandler(), _HttpsHandler(), _Redirect(), urllib.request.HTTPErrorProcessor(),
           urllib.request.HTTPDefaultErrorHandler(), urllib.request.UnknownHandler()):
    _opener.add_handler(_h)


_last, _gap_lock = {}, threading.Lock()


def _throttle(url, gap=GAP):
    """At most one request per `gap` seconds (GAP, unless the caller was allowed less) to the same site (last two labels of the host), whatever the thread."""
    site = ".".join((urllib.parse.urlsplit(url).hostname or "").split(".")[-2:])
    with _gap_lock:
        time.sleep(max(0.0, _last.get(site, 0) + gap - time.monotonic()))
        _last[site] = time.monotonic()


def fetch(url, limit, gap=GAP, guard=None):
    """(body bytes, final url): at most `limit` bytes of the (gzip-decompressed) body, the rest is dropped. ValueError for a refused URL.
    gzip is asked for (a page of 389 KB is 63 KB on the wire) and inflated with a cap, so a gzip bomb costs `limit` bytes, not gigabytes."""
    # guard(url) (links from Telegram, §12ai): why a page link must not be opened, asked for it and every redirect; the answer must say HTML
    check_url(url)
    if guard and (why := guard(url)):
        raise ValueError(why)
    _throttle(url, gap)
    end = time.monotonic() + FETCH_TOTAL  # TIMEOUT is per socket operation: a server trickling bytes would hold us for ever without this
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "it", "Accept-Encoding": "gzip"})
    req.guard = guard
    with _opener.open(req, timeout=TIMEOUT) as r:
        if guard and "html" not in (r.headers.get("Content-Type") or "text/html").lower():
            raise LookupError("not html")  # before the body: a video or a file is not read
        inflate = zlib.decompressobj(16 + zlib.MAX_WBITS) if (r.headers.get("Content-Encoding") or "").strip().lower() in ("gzip", "x-gzip") else None
        body, wire = bytearray(), 0
        while len(body) <= limit and wire <= limit:
            if time.monotonic() > end:
                raise TimeoutError("download troppo lento")
            chunk = r.read1(1 << 16)
            if not chunk:
                break
            wire += len(chunk)
            if not inflate:
                body += chunk[:limit + 1 - len(body)]
                continue
            try:
                body += inflate.decompress(chunk, limit + 1 - len(body))  # max_length: never more than `limit` + 1 bytes come out, whatever went in
            except zlib.error:
                raise ValueError("risposta compressa non valida")
            if inflate.eof:
                break
        return bytes(body), r.geturl()


# ---------------------------------------------------------------- schema.org parsing

class _LdJson(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocks, self._buf = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "script" and (dict(attrs).get("type") or "").strip().lower() == "application/ld+json":
            self._buf = []

    def handle_data(self, data):
        if self._buf is not None:
            self._buf.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self._buf is not None:
            self.blocks.append("".join(self._buf))
            self._buf = None


def _types(o):
    t = o.get("@type")
    return t if isinstance(t, list) else [t]


class _Micro(html.parser.HTMLParser):
    """schema.org microdata (itemscope / itemtype / itemprop) as JSON-LD-shaped dicts: `scopes`, every item in document order.
    A property's value is its attribute (content, src, href, datetime) or its text; the text keeps line breaks at <br>, <p>, <li>, <div>
    (a step per line, as recipeInstructions strings are read). A scope inside a property is that property's value (a HowToStep)."""
    BLOCK = {"p", "br", "li", "ul", "ol", "div", "tr", "section", "h1", "h2", "h3", "h4", "h5", "h6"}
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr", "param"}

    def __init__(self):
        super().__init__()
        self.scopes, self._stack = [], []  # stack entries: [tag, scope or None, [itemprop names] or None, text parts or None]

    def _scope(self):
        return next((e[1] for e in reversed(self._stack) if e[1] is not None), None)

    @staticmethod
    def _put(scope, names, val):
        for n in names:
            cur = scope.get(n)
            scope[n] = val if cur is None else [*cur, val] if isinstance(cur, list) else [cur, val]

    def _text(self, parts):
        return "\n".join(l for l in (" ".join(x.split()) for x in "".join(parts).split("\n")) if l)

    def handle_starttag(self, tag, attrs):
        a = {k: v or "" for k, v in attrs}
        if tag in ("li", "p"):  # an unclosed <li> or <p> ends where the next one starts
            for k in range(len(self._stack) - 1, -1, -1):
                if self._stack[k][0] == tag:
                    while len(self._stack) > k:
                        self._close(self._stack.pop())
                    break
                if self._stack[k][0] in ("ul", "ol", "div", "section", "article", "table", "form", "body"):
                    break
        if tag in self.BLOCK:
            for e in self._stack:
                if e[3] is not None:
                    e[3].append("\n")
        parent = self._scope()
        names = [n.rsplit("/", 1)[-1] for n in a.get("itemprop", "").split()] if parent is not None else []
        entry = [tag, None, None, None]
        if "itemscope" in a:
            entry[1] = {"@type": [t.rstrip("/").rsplit("/", 1)[-1] for t in a.get("itemtype", "").split()]}
            self.scopes.append(entry[1])
            if names:
                self._put(parent, names, entry[1])
                entry[3] = []  # a scope with no property of its own (<li itemprop=recipeInstructions itemscope>text</li>): its text
        elif names:
            val = a.get("content") or (a.get("src") or a.get("data-src") if tag in ("img", "source", "video", "audio", "embed", "iframe") else
                                       a.get("href") if tag in ("a", "link", "area") else a.get("datetime") if tag == "time" else None)
            if val and val.strip():
                self._put(parent, names, val.strip())
            elif tag not in self.VOID:
                entry[2], entry[3] = names, []
        if tag not in self.VOID:
            self._stack.append(entry)

    def handle_data(self, data):
        data = re.sub(r"\s+", " ", data)  # a source line break is a space: only <br>, <p>, <li>... break a line
        for e in self._stack:
            if e[3] is not None:
                e[3].append(data)

    def _close(self, entry):
        if entry[1] is not None and entry[3] is not None and len(entry[1]) == 1 and self._text(entry[3]):
            entry[1]["text"] = self._text(entry[3])  # only "@type" in it
        elif entry[2] and entry[3] is not None and (parent := self._scope()) is not None and self._text(entry[3]):
            self._put(parent, entry[2], self._text(entry[3]))

    def handle_endtag(self, tag):
        i = next((k for k in range(len(self._stack) - 1, -1, -1) if self._stack[k][0] == tag), None)
        if i is None:
            return
        while len(self._stack) > i:  # an unclosed <li> or <p> inside it ends here too
            entry = self._stack.pop()
            self._close(entry)
        if tag in self.BLOCK:
            for e in self._stack:
                if e[3] is not None:
                    e[3].append("\n")


def _is_recipe(o):
    return any(isinstance(t, str) and "Recipe" in t for t in _types(o))


def _filled(r):
    return bool(r.get("recipeIngredient") or r.get("ingredients") or r.get("recipeInstructions"))


def find_recipe(page):
    """The first schema.org Recipe in the page, or None: in the ld+json (lists, @graph and any nested object walked: WebPage.mainEntity,
    an ItemList's item...), else in the microdata. One that has ingredients or steps is preferred to a stub (a list page's name and link)."""
    p = _LdJson()
    p.feed(page)
    stack, found, seen = [], [], 0
    for b in reversed(p.blocks):
        try:
            stack.append((json.loads(b, strict=False), 0))
        except (ValueError, RecursionError):
            continue
    while stack and seen < 50000:  # document order; a depth and node cap: the page is not trusted
        o, depth = stack.pop()
        seen += 1
        if isinstance(o, dict) and _is_recipe(o):
            found.append(o)
        elif depth < 8 and isinstance(o, (dict, list)):
            kids = o if isinstance(o, list) else list(o.values())
            stack.extend((k, depth + 1) for k in reversed(kids) if isinstance(k, (dict, list)))
    if not any(map(_filled, found)) and re.search(r"itemscope", page, re.I) and re.search(r"schema\.org/\w*Recipe", page, re.I):
        m = _Micro()
        try:
            m.feed(page)
            m.close()
        except Exception as e:  # a page the parser chokes on: no microdata
            print("recipe microdata:", type(e).__name__, e, file=sys.stderr)
        found += [sc for sc in m.scopes if _is_recipe(sc)]
    return next((r for r in found if _filled(r)), found[0] if found else None)


def clean(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", str(s))).split())


def minutes(iso):
    m = re.fullmatch(r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?", str(iso or "").strip().upper())
    if not m or not any(m.groups()):
        return None
    d, h, mi, s = (float(x or 0) for x in m.groups())
    total = d * 1440 + h * 60 + mi + s / 60
    return round(total) if math.isfinite(total) else None


_NUM_WORDS = {"un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6, "sette": 7, "otto": 8, "nove": 9, "dieci": 10, "dodici": 12}


_W = "|".join(_NUM_WORDS)
_SERV = r"(?:person\w*|porzion\w*|pezz\w*|copert\w*|servings?|people|pieces?|portions?)\b"
_NOT_COUNT = re.compile(r"\s*(?:[x×°]|(?:cm|mm|kg|gr?|ml|dl|cl|l|min\w*|or[ae]|h)\b)")  # a size, a weight, a time: not a number of people


def first_int(v, default=4):
    """The number of servings in a value ("6 persone", "per 4", 4, ["4", "4 servings"], "per due persone"); `default` if none.
    The number next to persone/porzioni/pezzi/coperti wins; else the first one that is not a size, weight, temperature or time
    ("Per una tortiera da 24 cm", "teglia 30x40" give nothing)."""
    for x in v if isinstance(v, list) else [v]:
        t = str(x).lower()
        cands = [m.group(1) or m.group(2) for m in re.finditer(rf"(?<!\w)(\d+|{_W})(?:\s*[-–]\s*\d+)?\s*{_SERV}|{_SERV}\s*[:=]?\s*(\d+)", t)]
        cands += [m.group() for m in re.finditer(r"\d+", t) if not _NOT_COUNT.match(t, m.end()) and not re.search(r"\d\s*[x×]\s*$", t[:m.start()])]
        cands += re.findall(rf"\bper\s+({_W})\s*(?:$|[,;.)])", t)
        for c in cands:
            n = int(c) if c.isdigit() else _NUM_WORDS[c]
            if n > 0:
                return min(n, 100)
    return default


TIMER_RE = re.compile(r"\b(\d+(?:[.,]\d+)?|una?|mezz)['’\s]*(?:-\s*\d+\s*)?(ore|ora|h|minuti|minuto|min|secondi|sec)\b", re.I)
_UNIT_S = {"ore": 3600, "ora": 3600, "h": 3600, "minuti": 60, "minuto": 60, "min": 60, "secondi": 1, "sec": 1}


def step_timer(text):
    m = TIMER_RE.search(text)
    if not m:
        return None
    n = m.group(1).lower()
    v = 0.5 if n == "mezz" else 1 if n in ("un", "una") else float(n.replace(",", "."))
    s = v * _UNIT_S[m.group(2).lower()]
    return round(s) if 0 < s <= 86400 else None  # inf (400 digits) fails the bound too


UNITS = (r"kg|g|gr|mg|l|dl|cl|ml|cucchiai|cucchiaio|cucchiaini|cucchiaino|tazze|tazza|bicchieri|bicchiere|spicchi|spicchio"
         r"|pizzico|pizzichi|fette|fetta|foglie|foglia|rametti|rametto|pz|pezzi|pezzo|bustine|bustina|vasetti|vasetto|lattine|lattina")
_FRAC = {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3}
_QTY = r"(\d+\s*/\s*\d+|\d+(?:[.,]\d+)?|[½¼¾⅓⅔])"
LEAD_RE = re.compile(rf"^{_QTY}\s*(?:({UNITS})\.?\b)?\s*(.*)$", re.I)
TRAIL_RE = re.compile(rf"^(.*?)\s+{_QTY}\s*(?:({UNITS})\.?)?$", re.I)


def _num(q):
    q = q.replace(" ", "")
    if q in _FRAC:
        return _FRAC[q]
    if "/" in q:
        a, b = q.split("/")
        return int(a) / int(b) if int(b) else None
    return float(q.replace(",", "."))


def ingredient(text):
    """{"text", "qty", "unit", "name"}: qty from a leading (or, as on Italian sites, trailing) amount; q.b. gives null."""
    t = clean(text)[:ING_MAX]
    out = {"text": t, "qty": None, "unit": "", "name": t}
    if re.search(r"\bq\.?\s?b\.?(\s|$)", t, re.I):
        return out
    m = LEAD_RE.match(t)
    if m and m.group(3):
        q, unit, name = m.groups()
    else:
        m = TRAIL_RE.match(t)
        if not m:
            return out
        name, q, unit = m.groups()
    try:
        v = _num(q)
    except (ArithmeticError, ValueError):  # "1/" + 400 digits: int / int overflows
        return out
    if v and math.isfinite(v):
        out.update(qty=int(v) if v == int(v) else round(v, 3), unit=(unit or "").lower(), name=name.strip(" ,:-") or t)
    return out


# What the sites leave in the text for their photos: "(1)", "[2]", "(foto 3)", "come in foto 3", an orphan "(20." (GialloZafferano).
# A "(12-24) ore" or "(2) cucchiai" is a quantity, not a photo number: a unit right after keeps the figure.
_UNIT_AFTER = r"(?!\s*(?:°|(?:ore|ora|h|minuti|minuto|min|secondi|sec|s|g|gr|kg|mg|ml|cl|dl|l|cm|mm|m|pezzi|pezzo|pz|gradi|volte|giorni|giorno|persone|porzioni|cucchiai\w*|spicchi\w*|fette|fetta|uova|uovo)\b))"
_PHOTO_REF = re.compile(r"(?:\(\s*(?:(?:foto|fig\.?|immagine)\s*)?\d{1,2}(?:\s*(?:,|-|–|e)\s*\d{1,2})*\s*\)|\[\s*\d{1,2}\s*\]"
                        r"|\(?\s*(?:come\s+)?(?:in|nella|vedi)\s+foto\s+\d{1,2}(?:\s*(?:,|-|–|e)\s*\d{1,2})*\s*\)?)" + _UNIT_AFTER, re.I)
_ORPHAN_REF = re.compile(r"\s*\(\d{1,2}\.(?=\s|$)")


def clean_step(s, photos=True):
    """The step's text without the numbers that point at its photos; `photos`: the step really has some (else a "(1)" is left alone)."""
    if photos:
        s = _ORPHAN_REF.sub(".", _PHOTO_REF.sub(" ", s))  # a space, not nothing: "Mescolate come in foto 3 aggiungete"
    return re.sub(r"\s+([,.;:!?])", r"\1", clean(s))


def _urls(v):
    """Every image URL in a schema.org image value (string, ImageObject, or a list of them)."""
    if isinstance(v, list):
        return [u for x in v for u in _urls(x)]
    u = _url(v)
    return [u] if u else []


def steps_of(v, photos=False):
    """recipeInstructions (a string, strings, HowToStep, HowToSection) -> [(text, [image urls])], in page order."""
    if isinstance(v, str):
        return [(s, []) for s in (clean_step(x, photos)[:STEP_MAX] for x in re.split(r"\n+|<br\s*/?>|</p>", v)) if s]
    if isinstance(v, dict):
        if "itemListElement" in v:
            return steps_of(v["itemListElement"])
        imgs = _urls(v.get("image"))
        out = steps_of(v.get("text") or v.get("name") or "", bool(imgs))
        return [(out[0][0], imgs), *out[1:]] if out else []  # the step's photo goes with its first piece
    if isinstance(v, list):
        return [s for x in v for s in steps_of(x)]
    return []


def instructions(v):
    return [t for t, _ in steps_of(v)]


class _GzSteps(html.parser.HTMLParser):
    """GialloZafferano-style step blocks: <div class="gz-content-recipe-step"> with <img> photos and the text, whose
    photo numbers sit in <span class="num-step">. Result: [(text, [img src])]."""

    def __init__(self):
        super().__init__()
        self.steps, self._depth, self._skip = [], 0, False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "div":
            if self._depth:
                self._depth += 1
            elif "gz-content-recipe-step" in (a.get("class") or "").split():
                self._depth = 1
                self.steps.append(["", []])
        elif self._depth and tag == "img" and (a.get("data-src") or a.get("src")):
            self.steps[-1][1].append(a.get("data-src") or a["src"])
        elif self._depth and tag == "span" and "num-step" in (a.get("class") or "").split():
            self._skip = True

    def handle_endtag(self, tag):
        if tag == "div" and self._depth:
            self._depth -= 1
        elif tag == "span":
            self._skip = False

    def handle_data(self, data):
        if self._depth and not self._skip:
            self.steps[-1][0] += data

    def result(self):
        return [(clean_step(t, bool(imgs))[:STEP_MAX], imgs) for t, imgs in self.steps]


def page_steps(page):
    p = _GzSteps()
    p.feed(page)
    return p.result()


def site_steps(page, found):
    """The page's own steps with their photos, for recipe_steps: GialloZafferano's blocks; else, when the JSON-LD steps have
    no photo, the JSON-LD text with the photos step_align finds next to it on any site (§12af); () = the JSON-LD as it is."""
    if "gz-content-recipe-step" in page:
        return page_steps(page)
    steps = steps_of(found.get("recipeInstructions"))[:LIST_MAX]
    if any(imgs for _, imgs in steps):
        return ()
    try:
        photos = step_align.find(page, [t for t, _ in steps])
    except Exception as e:  # a page the aligner chokes on: the recipe without step photos, as before
        print("recipe step align:", type(e).__name__, e, file=sys.stderr)
        return ()
    return [(clean_step(t, True) if u else t, u) for (t, _), u in zip(steps, photos)] if any(photos) else ()


def _url(v):
    if isinstance(v, list):
        return next((u for u in map(_url, v) if u), None)
    if isinstance(v, dict):
        return _url(v.get("url") or v.get("contentUrl"))
    return v if isinstance(v, str) and v.strip() else None


def slug(title):
    s = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:48].strip("-") or "ricetta"


def recipe_steps(r, source_url, html_steps=()):
    """[(text, [absolute photo urls])]: the schema.org steps; when the page's own step blocks match them one to one
    (GialloZafferano: the JSON-LD has no photos and keeps their numbers in the text), the page's text and photos win."""
    steps = steps_of(r.get("recipeInstructions"))[:LIST_MAX]
    if html_steps and len(html_steps) == len(steps) and all(t for t, _ in html_steps):
        steps = list(html_steps)
    return [(t, [urllib.parse.urljoin(source_url, u) for u in imgs]) for t, imgs in steps]


def to_recipe(r, source_url, html_steps=()):
    """The stored shape from a schema.org Recipe (no id/image yet; step photos are added by import_url)."""
    total = minutes(r.get("totalTime"))
    if total is None:
        parts = [minutes(r.get(k)) for k in ("prepTime", "cookTime")]
        total = sum(p for p in parts if p) or None
    steps = [{"text": s, "timer_s": step_timer(s)} for s, _ in recipe_steps(r, source_url, html_steps)]
    video = None
    for v in r.get("video") if isinstance(r.get("video"), list) else [r.get("video")]:
        u = v.get("contentUrl") if isinstance(v, dict) else None
        path = urllib.parse.urlsplit(u).path.lower() if isinstance(u, str) else ""
        if path.endswith((".mp4", ".m3u8")) and urllib.parse.urljoin(source_url, u).lower().startswith(("http://", "https://")):  # embedUrl (YouTube & co.) is dropped: the device plays only mp4/hls
            video = {"kind": "mp4" if path.endswith(".mp4") else "hls", "url": urllib.parse.urljoin(source_url, u)}
            break
    ings = r.get("recipeIngredient") or r.get("ingredients") or []
    return {"title": clean(r.get("name") or "Ricetta")[:120], "servings": first_int(r.get("recipeYield")), "total_min": total,
            "source_url": source_url, "video": video,
            "ingredients": [ingredient(i) for i in (ings if isinstance(ings, list) else [ings])[:LIST_MAX] if clean(i)],
            "steps": [{k: v for k, v in s.items() if v is not None} for s in steps]}


# ---------------------------------------------------------------- storage

def _write(path, data):
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def load(rid):
    if not ID_RE.fullmatch(rid):
        return None
    try:
        return json.loads((DIR / (rid + ".json")).read_text())
    except (OSError, ValueError):
        return None


def all_recipes():
    out = []
    for p in sorted(DIR.glob("*.json")):
        r = load(p.stem)
        if r:
            out.append(r)
    return sorted(out, key=lambda r: r.get("title", "").lower())


def summary(r):
    """One entry of the list. "thumb" (§12ah, fixed contract): the 320 px WebP of the cover, a served media path whose name carries the content
    hash; a recipe with a cover but no thumbnail yet gets the cover's own URL there; null without a cover. "image_url" is unchanged (v27)."""
    cover = f"{PREFIX}/{r['id']}/image" if r.get("image") else None
    return {"id": r["id"], "title": r["title"], "servings": r["servings"], "total_min": r.get("total_min"),
            "image_url": cover, "thumb": f"{PREFIX}/media/{Path(r['thumb']).name}" if cover and r.get("thumb") else cover, "has_video": bool(r.get("video"))}


_vips = []


def _photo(data, side=PHOTO_SIDE, q=PHOTO_Q):
    """WebP bytes of an image, long side at most `side` (never enlarged), no metadata: ~35-60% lighter than JPEG q80, decoded natively by Android.
    libvips shrinks while it decodes (a 7000x8000 PNG needs ~60 MB, Pillow 660), so a big photo is converted, not refused."""
    try:
        import pyvips
        if not _vips:  # once: no operation cache, one thread (the container has 128 MiB), only the loaders for the formats checked below
            pyvips.cache_set_max(0)
            pyvips.cache_set_max_mem(0)
            pyvips.concurrency_set(1)
            pyvips.block_untrusted_set(True)
            _vips.append(1)
        if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[:4] == b"GIF8" or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")):
            raise ValueError("formato non ammesso")
        head = pyvips.Image.new_from_buffer(data, "")  # the header only
        loader = head.get("vips-loader")
        whole = not (loader.startswith(("jpegload", "webpload")) or (loader.startswith("pngload") and not head.get_typeof("interlaced")))
        if head.width * head.height > (PHOTO_PX_WHOLE if whole else PHOTO_PX):
            raise ValueError(f"foto troppo grande ({head.width}x{head.height})")
        im = pyvips.Image.thumbnail_buffer(data, side, height=side, size="down").colourspace("srgb")  # rotated by EXIF; grey/CMYK/16-bit become sRGB
        if im.hasalpha():
            im = im.flatten(background=[255, 255, 255])
        return im.write_to_buffer(".webp", Q=q, strip=True)
    except Exception as e:  # pyvips missing, not an image, too big, truncated: the step simply has no photo
        raise ValueError(f"foto non utilizzabile ({type(e).__name__})")


def _h8(data):
    return hashlib.sha1(data).hexdigest()[:8]


def _covers(data):
    """(cover, thumbnail) WebP bytes of the cover image: 800 px and 320 px long side, never enlarged. ValueError if it is not a usable image."""
    return _photo(data, COVER_SIDE), _photo(data, THUMB_SIDE, THUMB_Q)


MEDIA_LOCK = threading.RLock()  # shared with recipe_search (save and its photo thread): whoever moves media files and the json that names them holds it
STAGE_TTL = 3600  # a staging folder older than this is the leftover of a crash


def _sweep(rid="*"):
    """Removes the old staging folders (of this id, or of all)."""
    for d in (DIR / "media").glob(f".{rid}.new*"):
        if d.is_dir() and time.time() - d.stat().st_mtime > STAGE_TTL:
            shutil.rmtree(d, ignore_errors=True)


def _stage(rid):
    """A new staging folder for one round of photos: the background photos and an import from the Echo of the same id never share one."""
    (DIR / "media").mkdir(parents=True, exist_ok=True)
    _sweep(rid)
    return Path(tempfile.mkdtemp(prefix=f".{rid}.new-", dir=DIR / "media"))


def step_photos(rid, step_urls, stage=None):
    """Downloads the steps' photos with the same fetch as the cover (public hosts only, size cap, 1 request/s per site) and
    makes <stage>/<rid>.s<step>.<n>.<hash8>.webp (the hash of the WebP: other photos, other name); returns, per step, the served paths. A failed photo is skipped.
    `stage` is the round's folder (_stage); the caller moves the files into media/ (_commit_photos) only once the whole import has worked.
    Without `stage` nothing is kept (a dry run)."""
    seen, out, fails, end = {}, [], 0, time.monotonic() + PHOTOS_TOTAL
    tmp = stage or _stage(rid)
    for i, urls in enumerate(step_urls):
        got = []
        for k, u in enumerate(urls[:PHOTOS_PER_STEP]):
            if u not in seen and len(seen) < PHOTO_MAX and fails < 3 and time.monotonic() < end:  # 3 failures: the site is down or hostile, stop asking
                try:
                    data, _ = fetch(u, PHOTO_FILE_MAX)
                    if len(data) > PHOTO_FILE_MAX:
                        raise ValueError("foto troppo grande")
                    webp = _photo(data)
                    name = f"{rid}.s{i + 1}.{k + 1}.{_h8(webp)}.webp"
                    _write(tmp / name, webp)
                    seen[u] = f"{PREFIX}/media/{name}"
                except (ValueError, OSError, http.client.HTTPException) as e:
                    fails += 1
                    seen[u] = None
                    print("recipe step photo:", type(e).__name__, e, file=sys.stderr)
            if seen.get(u):
                got.append(seen[u])
        out.append(got)
    if not stage:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def _commit_photos(stage):
    for p in stage.glob("*.webp"):
        os.replace(p, DIR / "media" / p.name)
    shutil.rmtree(stage, ignore_errors=True)


def import_url(url, later=None, guard=None):
    """Fetches, parses and stores one recipe; returns it. ValueError (bad/private URL), LookupError (no recipe).
    Nothing of the old recipe (json, cover, photos) is touched until everything is downloaded and converted.
    `later` (a list, Telegram §12ai): stored at once with its text only; the photos' plan for add_photos is appended to it."""
    body, final = fetch(url.strip(), PAGE_MAX, guard=guard) if guard else fetch(url.strip(), PAGE_MAX)
    page = body[:PAGE_MAX].decode("utf-8", "replace")
    found = find_recipe(page)
    if not found:
        raise LookupError("no recipe")
    html_steps = site_steps(page, found)
    rec = to_recipe(found, final, html_steps)
    rid = slug(rec["title"])
    base, n = rid, 2
    while (old := load(rid)) and old.get("source_url") != final:  # a re-import of the same page replaces it
        rid, n = f"{base}-{n}", n + 1
    rec = {"id": rid, **rec, "image": None, "thumb": None}
    cover = None
    img = _url(found.get("image"))
    if later is not None:
        DIR.mkdir(parents=True, exist_ok=True)
        keep = []  # a re-import: the old cover and photos stay in the json until a new one replaces them (add_photos), so a failed round takes nothing away
        if old:
            rec["image"], rec["thumb"] = old.get("image"), old.get("thumb")
            if len(old.get("steps", [])) == len(rec["steps"]):  # same steps: the photos still fit; another layout: they would not
                for s, o in zip(rec["steps"], old["steps"]):
                    if o.get("images") or o.get("image"):
                        s["image"], s["images"] = o.get("image"), o.get("images") or [o["image"]]
            keep = [Path(p).name for p in [rec["image"], rec["thumb"], *(q for s in rec["steps"] for q in s.get("images") or [])] if p]
        _write(DIR / (rid + ".json"), json.dumps(rec, ensure_ascii=False, indent=1).encode())  # valid as it is
        plan = {"id": rid, "source_url": final, "cover": urllib.parse.urljoin(final, img) if img else None, "keep": keep,
                "steps": [u[:PHOTOS_PER_STEP] for _, u in recipe_steps(found, final, html_steps)]}
        if plan["cover"] or any(plan["steps"]):
            later.append(plan)
        else:
            photos_done(plan)  # nothing to download: what the json names stays, the rest goes
        return rec
    if img:
        try:
            data, _ = fetch(urllib.parse.urljoin(final, img), IMAGE_MAX)
            if len(data) <= IMAGE_MAX:
                cover = _covers(data)  # ValueError: not an image we accept
                h = _h8(cover[0])
                rec["image"], rec["thumb"] = f"{rid}.{h}.webp", f"{rid}.{h}.t.webp"
        except (ValueError, OSError, http.client.HTTPException) as e:  # no image is fine
            print("recipe image:", type(e).__name__, e, file=sys.stderr)
    DIR.mkdir(parents=True, exist_ok=True)
    stage = _stage(rid)
    try:
        photos = step_photos(rid, [u for _, u in recipe_steps(found, final, html_steps)], stage)
        for s, got in zip(rec["steps"], photos):
            if got:  # optional per-step fields: "image" (the first) and "images" (all, in order); old apps ignore both
                s["image"], s["images"] = got[0], got
        if cover:  # staged with the photos: they all land together
            _write(stage / rec["image"], cover[0])
            _write(stage / rec["thumb"], cover[1])
        _write(DIR / (rid + ".json"), json.dumps(rec, ensure_ascii=False, indent=1).encode())  # the one write that can fail on a full disk: first
        _commit_photos(stage)  # renames
    finally:
        shutil.rmtree(stage, ignore_errors=True)  # a failed import leaves nothing behind
    _drop_photos(rid, {Path(g).name for got in photos for g in got} | {rec["image"], rec["thumb"]})
    return rec


def add_photos(plan, step):
    """One part of the photos of a recipe stored by import_url(later=...): step 0 is the cover, then each step. Written to disk
    first, then named in the json, so the recipe is valid at every moment (a step without "image" is fine for the app). A part
    already there (a resumed plan) is skipped. Photos that failed (a count), or None when the recipe was deleted or replaced."""
    def same():
        r = load(plan["id"])
        return r if r and r.get("source_url") == plan["source_url"] and len(r["steps"]) == len(plan["steps"]) else None
    rid, r, keep = plan["id"], same(), set(plan.get("keep") or ())  # keep: names of the old files still in the json
    if not r:
        return None
    (DIR / "media").mkdir(parents=True, exist_ok=True)
    if step == 0:
        if (r.get("image") and r["image"] not in keep) or not plan["cover"]:  # already new (a resumed plan), or nothing to fetch
            return 0
        try:
            data, _ = fetch(plan["cover"], IMAGE_MAX)
            if len(data) > IMAGE_MAX:
                raise ValueError("copertina troppo grande")
            cover = _covers(data)
        except (ValueError, OSError, http.client.HTTPException) as e:  # no cover is fine
            print("recipe image:", type(e).__name__, e, file=sys.stderr)
            return 1
        h = _h8(cover[0])
        names = f"{rid}.{h}.webp", f"{rid}.{h}.t.webp"
        for name, data in zip(names, cover):
            _write(DIR / "media" / name, data)
        if not (r := same()):
            return None
        r["image"], r["thumb"] = names
        fails = 0
    else:
        urls = plan["steps"][step - 1]
        have = r["steps"][step - 1].get("images") or []
        if (have and not keep.intersection(map(os.path.basename, have))) or not urls:
            return 0
        stage = _stage(rid)
        try:
            got = step_photos(rid, [[]] * (step - 1) + [urls], stage)[-1]
            _commit_photos(stage)  # the files first: the json never names a photo that is not there
        finally:
            shutil.rmtree(stage, ignore_errors=True)
        if not (r := same()):
            return None
        if not got or len(got) < len(have):  # failed, or fewer than the old ones: the old stay
            return len(urls) - len(got)
        r["steps"][step - 1]["image"], r["steps"][step - 1]["images"] = got[0], got
        fails = len(urls) - len(got)
    # shortcut: no lock against a delete from the Echo in the milliseconds between same() and this write (it would bring the recipe back)
    _write(DIR / (rid + ".json"), json.dumps(r, ensure_ascii=False, indent=1).encode())
    return fails


def photos_done(plan):
    """The end of a plan (done, given up, or the recipe gone): this id's files that its json does not name are removed."""
    _sweep(plan["id"])
    r = load(plan["id"]) or {}
    _drop_photos(plan["id"], {Path(p).name for s in r.get("steps", []) for p in s.get("images") or [s.get("image")] if p} | {r.get("image"), r.get("thumb")})


def _drop_photos(rid, keep=()):
    """Removes the recipe's media files (step photos, cover, thumbnail: every "<id>.<something>.webp", ids have no dot, so the prefix is this recipe's alone)
    that are not in `keep`, and the old "<id>.jpg" cover."""
    for p in (DIR / "media").glob(rid + ".*.webp"):
        if p.name not in keep:
            p.unlink(missing_ok=True)
    (DIR / (rid + ".jpg")).unlink(missing_ok=True)


def delete(rid):
    if not load(rid):
        return False
    (DIR / (rid + ".json")).unlink(missing_ok=True)
    _drop_photos(rid)
    return True


def migrate():
    """One-off and idempotent (HANDOFF §12ah): every saved recipe gets its cover as media/<id>.<hash8>.webp (800 px) + media/<id>.<hash8>.t.webp
    (320 px) and "thumb" in its json, and the content hash in the name of every step photo; then the files no recipe points to are removed
    (old "<id>.jpg" covers, photos of a replaced import, stale staging). The new files and the json are written before the old files go, so a
    device reading meanwhile always finds what the json says. Returns {"covers", "photos", "removed", "bytes_before", "bytes_after", "failed"}."""
    media = DIR / "media"
    out = {"covers": 0, "photos": 0, "removed": 0, "failed": [], "bytes_before": 0, "bytes_after": 0}
    size = lambda: sum(f.stat().st_size for d in (DIR, media) for f in d.glob("*") if f.is_file() and f.suffix in (".jpg", ".webp"))
    out["bytes_before"] = size()
    for jp in sorted(DIR.glob("*.json")):
        r = load(jp.stem)
        if not r:
            continue
        rid, changed = r["id"], False
        if r.get("image") and not (HASHED.search(r["image"]) and r.get("thumb")):
            name = Path(r["image"]).name
            src = next((f for f in (DIR / name, media / name) if f.is_file()), None)
            try:
                cover = _covers(src.read_bytes())
                h = _h8(cover[0])
                r["image"], r["thumb"] = f"{rid}.{h}.webp", f"{rid}.{h}.t.webp"
                media.mkdir(exist_ok=True)
                _write(media / r["image"], cover[0])
                _write(media / r["thumb"], cover[1])
                out["covers"] += 1
                changed = True
            except (ValueError, OSError, AttributeError) as e:  # no file, not an image: the cover stays as it was
                out["failed"].append(f"{rid} cover: {type(e).__name__}")
        for st in r.get("steps", []):
            new = []
            for path in st.get("images") or ([st["image"]] if st.get("image") else []):
                name = Path(path).name
                f = media / name
                if not HASHED.search(name) and f.is_file():
                    data = f.read_bytes()
                    name = re.sub(r"\.webp$", f".{_h8(data)}.webp", name)
                    _write(media / name, data)
                    out["photos"] += 1
                    changed = True
                new.append(f"{PREFIX}/media/{name}")
            if new:
                st["image"], st["images"] = new[0], new
        if changed:
            _write(jp, json.dumps(r, ensure_ascii=False, indent=1).encode())
    with MEDIA_LOCK:  # recipe_search.save moves files (os.replace keeps their date) and then writes the json: never look in between
        keep, unread = set(), {jp.stem for jp in DIR.glob("*.json") if not load(jp.stem)}  # a json that exists but does not read: its files stay
        for r in all_recipes():
            keep |= {Path(r[k]).name for k in ("image", "thumb") if r.get(k)}
            keep |= {Path(u).name for st in r.get("steps", []) for u in st.get("images") or [st.get("image")] if u}
        old = time.time() - 120  # not a file that just landed
        for f in [*DIR.glob("*.jpg"), *media.glob("*.webp")]:
            if f.name not in keep and f.name.split(".")[0] not in unread and not f.name.startswith(("web-", ".")) and f.stat().st_mtime < old:
                f.unlink(missing_ok=True)
                out["removed"] += 1
        _sweep()
    out["bytes_after"] = size()
    return out


# ---------------------------------------------------------------- HTTP

def _image_type(b):
    return "image/png" if b[:3] == b"\x89PN" else "image/webp" if b[:4] == b"RIFF" else "image/gif" if b[:3] == b"GIF" else "image/jpeg"


def _send_media(h, path):
    """A file with single-range support (206), so the player can seek."""
    size = path.stat().st_size
    start, end, code = 0, size - 1, 200
    rng = h.headers.get("Range")
    if rng:
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", rng.strip())
        if not m or not (m.group(1) or m.group(2)):
            start = None
        elif m.group(1):
            start, end = int(m.group(1)), min(int(m.group(2) or size - 1), size - 1)
        else:
            start = max(0, size - int(m.group(2)))
        if start is None or start > end or start >= size:
            h.send_response(416)
            h.send_header("Content-Range", f"bytes */{size}")
            h.send_header("Content-Length", "0")
            h.end_headers()
            return
        code = 206
    h.send_response(code)
    h.send_header("Content-Type", MEDIA_TYPES.get(path.suffix, "application/octet-stream"))
    h.send_header("Accept-Ranges", "bytes")
    if HASHED.search(path.name):  # the name is the content's hash: never changes
        h.send_header("Cache-Control", "public, max-age=31536000, immutable")
    h.send_header("Content-Length", str(end - start + 1))
    if code == 206:
        h.send_header("Content-Range", f"bytes {start}-{end}/{size}")
    h.end_headers()
    with path.open("rb") as f:
        f.seek(start)
        left = end - start + 1
        while left > 0:
            chunk = f.read(min(left, 1 << 16))
            if not chunk:
                break
            h.wfile.write(chunk)
            left -= len(chunk)


def _mine(h, path, profile):
    if path != PREFIX and not path.startswith(PREFIX + "/"):
        return None
    return h.gate(profile, "ricette")


def get(h, path, dev, profile):
    ok = _mine(h, path, profile)
    if ok is None or not ok:
        return ok if ok is None else True
    parts = path[len(PREFIX) + 1:].split("/") if path != PREFIX else []
    if not parts:
        return h.send_json({"recipes": [summary(r) for r in all_recipes()]}) or True
    if len(parts) == 2 and parts[0] == "media" and MEDIA_RE.fullmatch(parts[1]) and (DIR / "media" / parts[1]).is_file():
        return _send_media(h, DIR / "media" / parts[1]) or True
    r = load(parts[0])
    if r and len(parts) == 1:
        return h.send_json(r) or True
    img = DIR / Path(str(r.get("image") or "x")).name if r else None  # .name: a hand-edited "image": "../x" stays inside DIR
    if img and not img.is_file():
        img = DIR / "media" / img.name  # covers live in media/ since §12ah; "<id>.jpg" in DIR is a recipe not migrated yet
    if r and parts[1:] == ["image"] and r.get("image") and img.is_file():
        data = img.read_bytes()
        h.send_response(200)
        h.send_header("Content-Type", _image_type(data))
        h.send_header("Cache-Control", "max-age=86400")
        h.send_header("Content-Length", str(len(data)))
        h.end_headers()
        h.wfile.write(data)
        return True
    return h.send_json({"error": "not found"}, 404) or True


def import_reply(url, later=None, guard=None):
    """(code, json) for an import: 201 recipe · 400 bad/private URL · 422 no recipe · 502 site unreachable. later, guard: import_url."""
    if not isinstance(url, str) or not url.strip():
        return 400, {"error": "URL mancante"}
    try:
        return 201, import_url(url, later, guard)
    except ValueError as e:
        return 400, {"error": str(e) or "URL non valido"}
    except LookupError:
        return 422, NO_RECIPE
    except urllib.error.HTTPError as e:
        if 400 <= e.code < 500:  # the site answered: there is no such page
            return 422, {"error": f"pagina non trovata (HTTP {e.code})"}
        return 502, {"error": "sito non raggiungibile"}
    except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
        print("recipe import:", type(e).__name__, e, file=sys.stderr)
        return 502, {"error": "sito non raggiungibile"}


def save_reply(body):
    """(code, json) for a recipe the device made (asked by voice, written by ChatGPT, §12aa): 201 stored under a new id ·
    400 not a recipe. Only text goes in, through the same cleaning and limits as an import; never a path or a URL."""
    ings, steps = (body.get(k) if isinstance(body, dict) else None for k in ("ingredients", "steps"))
    title = clean(body.get("title") or "")[:120] if isinstance(body, dict) and isinstance(body.get("title"), str) else ""
    if not title or not isinstance(ings, list) or not isinstance(steps, list):
        return 400, {"error": "ricetta non valida"}
    text = lambda x: clean(x["text"]) if isinstance(x, dict) and isinstance(x.get("text"), str) else ""
    timer = lambda x: x.get("timer_s") if type(x.get("timer_s")) is int and 0 < x["timer_s"] <= 86400 else step_timer(text(x))

    def ing(x):
        """The app's own qty/unit/name when they are sane ("1½ cipolle" read back from the text would be 1 of "½ cipolle"),
        else the text parsed as on an import."""
        t, q = text(x)[:ING_MAX], x.get("qty") if isinstance(x, dict) else None
        name, unit = (clean(x.get(k)) if isinstance(x.get(k), str) else "" for k in ("name", "unit")) if isinstance(x, dict) else ("", "")
        if type(q) in (int, float) and math.isfinite(q) and 0 < q <= 100000 and name and len(unit) <= 20:
            return {"text": t, "qty": int(q) if q == int(q) else round(q, 3), "unit": unit.lower(), "name": name[:ING_MAX]}
        return ingredient(t)
    total = body.get("total_min")
    rec = {"title": title, "servings": first_int(body.get("servings")), "total_min": total if type(total) is int and 0 < total <= 10000 else None,
           "source_url": None, "video": None, "image": None,
           "ingredients": [ing(x) for x in ings[:LIST_MAX] if text(x)],
           "steps": [{k: v for k, v in (("text", text(x)[:STEP_MAX]), ("timer_s", timer(x))) if v} for x in steps[:LIST_MAX] if text(x)]}
    if not rec["steps"]:
        return 400, {"error": "ricetta senza passi"}
    rid = base = slug(title)
    n = 2
    while load(rid):  # never replaces: an imported recipe of the same name stays
        rid, n = f"{base}-{n}", n + 1
    DIR.mkdir(parents=True, exist_ok=True)
    rec = {"id": rid, **rec}
    _write(DIR / (rid + ".json"), json.dumps(rec, ensure_ascii=False, indent=1).encode())
    return 201, rec


def post(h, path, body, dev, profile):
    ok = _mine(h, path, profile)
    if ok is None or not ok:
        return ok if ok is None else True
    parts = path[len(PREFIX) + 1:].split("/")
    if parts == ["import"]:
        if not isinstance(body, dict):
            raise TypeError("body must be an object")
        code, obj = import_reply(body.get("url"))
        return h.send_json(obj, code) or True
    if parts == ["save"]:
        code, obj = save_reply(body)
        return h.send_json(obj, code) or True
    if len(parts) == 2 and parts[1] == "delete":
        return (h.send_json({"ok": True}) if delete(parts[0]) else h.send_json({"error": "not found"}, 404)) or True
    return h.send_json({"error": "not found"}, 404) or True


def admin_section():
    e = html.escape
    rows = "".join(
        f"<tr><td>{e(r['title'])}</td><td>{r['servings']} pers · {r.get('total_min') or '?'} min</td>"
        f"<td><a href='{e(r.get('source_url') or '')}' rel=noreferrer>fonte</a></td>"
        f"<td><form method=post action=/admin/recipes/delete><input type=hidden name=id value='{e(r['id'])}'>"
        f"<button>Elimina</button></form></td></tr>" for r in all_recipes())
    return ("<h2>Ricette</h2><form method=post action=/admin/recipes/import><input name=url size=60 placeholder='https://…'> "
            "<button>Importa</button></form>" + (f"<table>{rows}</table>" if rows else "<p>Nessuna ricetta.</p>"))


def admin_post(h, path, form):
    if path == "/admin/recipes/import":
        code, obj = import_reply(form.get("url"))
        return (h.redirect("/admin") if code == 201 else h.send_json(obj, code)) or True
    if path == "/admin/recipes/delete":
        delete(form.get("id", ""))
        return h.redirect("/admin") or True
    return None
