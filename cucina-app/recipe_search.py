"""Ricette cercate al volo (HANDOFF §12ae): a dish asked by voice and not in the book is looked up on a real recipe site.

POST /api/v1/recipes/web {"name"}: one request to the site's own search page, the first result whose address names every word
asked, one request for that page; its schema.org recipe comes back at once (~1.5 s), with the photos' served paths already in
it. The photos (step 1, the cover, then the other steps) are downloaded after, in a thread, at 1 request/s per site, into
recipes/media/web-<hash>.*.webp; a GET of one still on its way waits for it (WAIT s). recipes/web/<id>.json is the cache: the
same dish within 24 h asks the site nothing, and after 24 h all of it is deleted.
POST /api/v1/recipes/web/save {"url", "replaces"?}: the cached recipe and its photos move into the book (no new request to the
site); with the cache gone, the usual import. `replaces`: a saved recipe written by ChatGPT (no source_url) it takes the place of.
Same fetch as the import: public addresses only, size caps, the generic User-Agent, 1 request/s per site (recipes.fetch).
"""
import hashlib
import http.client
import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request

import recipes as R

# Recipe sites, in order of preference: (the name the voice says, the site's own search page with {q}). The first that gives
# a page with a schema.org Recipe wins. Adding a site is one line here: nothing else is per site (§12ae).
SITES = (("GialloZafferano", "https://www.giallozafferano.it/ricerca-ricette/{q}/"),
         ("Cookist", "https://www.cookist.it/?s={q}"),
         ("Misya", "https://www.misya.info/search/{q}/"),  # §12ah: with {q} in the path, so the search's own link is not taken for a result (?s= redirects there)
         ("Fatto in casa da Benedetta", "https://www.fattoincasadabenedetta.it/search/{q}/"))  # (Salepepe's search took 3.4 s: left out)
SEARX = os.environ.get("SEARCH_URL", "http://127.0.0.1:8888")  # last resort only, at most 1 search every SEARX_GAP s (§12t)
SEARX_GAP = 30
PAIR_GAP = 0.5  # s between a site's search page and the first result page of the same round (the user allowed it, §12ah); every other request to a site keeps 1 s
WEB, KEEP_S, BUDGET, TRIES, WAIT = "web-", 86400, 5.0, 2, 5.0  # id prefix; cache life; s for a search (the device gives up at 8); result pages per site; s a photo GET waits
NOT_FOUND = {"error": "nessuna ricetta trovata"}
_STOP = set("il lo la i gli le l un uno una di del dello della dei degli delle dell d al allo alla ai agli alle all a ad e ed con in per da su".split())
_GENERIC = set("pasta ricetta ricette piatto classica classico tradizionale casa fatta fatto casalinga italiana".split())  # "pasta alla norma" is "Spaghetti alla Norma"
_lock = R.MEDIA_LOCK  # also taken by recipes.migrate
_pending, _dest, _seen, _todo, _cur = {}, {}, {}, {}, [None]  # photo name -> Event; cache id -> saved id; dish -> cache id; cache id -> photos; the one on screen


def _words(s):
    return re.findall(r"[a-z]+", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower())


def _stem(w):
    return w[:-1] if len(w) >= 4 and w[-1] in "aeiou" else w  # polpette = polpetta, fagioli = fagiolo


def relevant(name, url):
    """Every word asked (articles off; "pasta", "ricetta" too when something else is left) is in the result's address."""
    asked = [w for w in _words(name) if w not in _STOP]
    asked = [w for w in asked if w not in _GENERIC] or asked
    have = {_stem(w) for w in _words(urllib.parse.urlsplit(url).path)}
    return bool(asked) and all(_stem(w) in have for w in asked)


def _site(host):
    return ".".join((host or "").split(".")[-2:])


def results(page, search_url, name):
    """The links of a search page that may be the recipe asked: same site as the search, pages (not photos), not the search's
    own pages (same path before {q}, or a query string), naming every word asked; in the page's order (the site's own ranking)."""
    base = urllib.parse.urlsplit(search_url)
    own = base.path.split("{q}")[0] if "{q}" in base.path else None
    out = []
    for href in re.findall(r"""href=["']([^"'#]+)""", page):
        u = urllib.parse.urlsplit(urllib.parse.urljoin(search_url.replace("{q}", "x"), html_unescape(href)))
        if u.scheme in ("http", "https") and _site(u.hostname) == _site(base.hostname) and not u.query and \
                u.path not in ("", "/") and not (own and u.path.startswith(own)) and \
                os.path.splitext(u.path)[1].lower() in ("", ".html", ".htm", ".php", ".aspx") and relevant(name, u.geturl()):  # pages, not photos
            out.append(u.geturl())
    return list(dict.fromkeys(out))


def html_unescape(s):
    return s.replace("&amp;", "&")


def _recipe_at(urls, deadline, gap=R.GAP):
    """(final url, recipe, page) of the first of `urls` (at most TRIES) whose page has a schema.org Recipe. `gap`: the pause before the first
    page, shorter right after the search page of the same round (PAIR_GAP); the next pages keep GAP."""
    for i, u in enumerate(urls[:TRIES]):
        if time.monotonic() > deadline:
            break
        body, final = R.fetch(u, R.PAGE_MAX, gap if i == 0 else R.GAP)
        page = body[:R.PAGE_MAX].decode("utf-8", "replace")
        if found := R.find_recipe(page):
            return final, found, page
    return None


_searx_at = [0.0]


def _searx(name):
    """Recipe page links for `name` from the home SearXNG (a trusted LAN service: not through the public-only fetch)."""
    if not SEARX or time.monotonic() - _searx_at[0] < SEARX_GAP:
        return []
    _searx_at[0] = time.monotonic()
    url = SEARX.rstrip("/") + "/search?" + urllib.parse.urlencode({"format": "json", "language": "it", "q": name + " ricetta"})
    with urllib.request.urlopen(url, timeout=3) as r:
        got = json.loads(r.read(1 << 20))
    return [x["url"] for x in got.get("results", []) if isinstance(x, dict) and isinstance(x.get("url"), str) and relevant(name, x["url"])]


def find(name, deadline):
    """(site, final url, schema.org recipe, page) of the first matching recipe, or None: each site's search page and its first
    matching results (1 request/s per site), then SearXNG's results."""
    for site, search in SITES:
        if time.monotonic() > deadline:
            break
        try:
            body, _ = R.fetch(search.replace("{q}", urllib.parse.quote_plus(name)), R.PAGE_MAX)
            if hit := _recipe_at(results(body.decode("utf-8", "replace"), search, name), deadline, PAIR_GAP):
                return (site, *hit)
        except (ValueError, OSError, http.client.HTTPException) as e:  # this site is down or refuses: the next one
            print("recipe search:", site, type(e).__name__, e, file=sys.stderr)
    try:
        for u in _searx(name) if time.monotonic() < deadline else ():
            try:
                if hit := _recipe_at([u], deadline):
                    host = _site(urllib.parse.urlsplit(hit[0]).hostname)
                    return (next((n for n, q in SITES if _site(urllib.parse.urlsplit(q).hostname) == host), host.split(".")[0].capitalize()), *hit)
            except (ValueError, OSError, http.client.HTTPException) as e:
                print("recipe search: searx result", type(e).__name__, e, file=sys.stderr)
    except (OSError, ValueError) as e:
        print("recipe search: searx", type(e).__name__, e, file=sys.stderr)
    return None


def _wid(url):
    return WEB + hashlib.sha1(url.encode()).hexdigest()[:12]


def _cached(wid):
    p = R.DIR / "web" / (wid + ".json")
    try:
        return json.loads(p.read_text()) if time.time() - p.stat().st_mtime < KEEP_S else None
    except (OSError, ValueError):
        return None


def _clean():
    now = time.time()
    for p in [*(R.DIR / "web").glob(WEB + "*.json"), *(R.DIR / "media").glob(WEB + "*")]:
        try:
            if now - p.stat().st_mtime > KEEP_S:
                p.unlink()
                _pending.pop(p.name, None)
        except OSError:
            pass


def _target(wid, name):
    """Where photo `name` goes: the cache, or (saved meanwhile) the saved recipe's own names. Called under _lock."""
    rid = _dest.get(wid)
    if not rid:
        return R.DIR / "media" / name
    return R.DIR / "media" / name.replace(wid, rid, 1)


def _download(wid, todo):
    fails = 0
    for name, url in todo:
        try:
            if fails < 3 and (_cur[0] == wid or wid in _dest):  # another recipe asked stops it, unless this one was saved
                data, _ = R.fetch(url, R.PHOTO_FILE_MAX)
                if len(data) > R.PHOTO_FILE_MAX:
                    raise ValueError("foto troppo grande")
                cover = name == wid + ".cover.webp"
                webp, *thumb = R._covers(data) if cover else (R._photo(data),)  # a cover also makes the list's thumbnail
                with _lock:
                    R._write(_target(wid, name), webp)
                    if thumb:
                        R._write(_target(wid, wid + ".cover.t.webp"), thumb[0])
        except (ValueError, OSError, http.client.HTTPException) as e:
            fails += 1
            print("recipe search photo:", type(e).__name__, e, file=sys.stderr)
        finally:
            _pending[name].set()


def search(name):
    """The site's recipe for `name` in the stored shape (id web-<hash>, "site", photo paths), or None."""
    _clean()
    key = " ".join(name.lower().split())
    if key in _seen and (rec := _cached(_seen[key])):
        return _start(rec["id"]) or rec
    got = find(name, time.monotonic() + BUDGET)
    if not got:
        return None
    site, final, found, page = got
    wid = _wid(final)
    _seen[key] = wid
    if rec := _cached(wid):
        return _start(wid) or rec
    html_steps = R.site_steps(page, found)  # the same photo finder as an import (§12af): any site, not only GialloZafferano
    rec = {"id": wid, **R.to_recipe(found, final, html_steps), "site": site, "image": None}
    names, first = {}, []  # photo url -> file name; step 1's names (downloaded first)
    for i, (s, (_, urls)) in enumerate(zip(rec["steps"], R.recipe_steps(found, final, html_steps))):
        for k, u in enumerate(urls[:R.PHOTOS_PER_STEP]):
            if u not in names and len(names) < R.PHOTO_MAX:
                names[u] = f"{wid}.s{i + 1}.{k + 1}.webp"
                if i == 0:
                    first.append(u)
        got = [f"{R.PREFIX}/media/{names[u]}" for u in urls[:R.PHOTOS_PER_STEP] if u in names]
        if got:  # same fields as an import (§12ac)
            s["image"], s["images"] = got[0], list(dict.fromkeys(got))
    todo = [(names[u], u) for u in first]
    if cover := R._url(found.get("image")):
        rec["image"] = f"{R.PREFIX}/media/{wid}.cover.webp"
        todo.append((wid + ".cover.webp", urllib.parse.urljoin(final, cover)))
    todo += [(n, u) for u, n in names.items() if u not in first]
    (R.DIR / "web").mkdir(parents=True, exist_ok=True)
    (R.DIR / "media").mkdir(parents=True, exist_ok=True)
    R._write(R.DIR / "web" / (wid + ".json"), json.dumps(rec, ensure_ascii=False, indent=1).encode())
    _todo[wid] = todo
    return _start(wid) or rec


def _start(wid):
    """Downloads the photos of `wid` not on disk yet (a newer search had stopped them), unless that is already going on."""
    with _lock:
        _cur[0] = wid
        todo = [(n, u) for n, u in _todo.get(wid, ()) if not (R.DIR / "media" / n).exists() and not (n in _pending and not _pending[n].is_set())]
        for n, _ in todo:
            _pending[n] = threading.Event()
    if todo:  # shortcut: after a restart _todo is empty, so missing photos of a cached recipe stay missing (until it is saved: the import)
        threading.Thread(target=_download, args=(wid, todo), name="recipe-photos", daemon=True).start()


def save(url, replaces=None):
    """(code, json): the cached recipe into the book under its title's id (a re-save of the same page replaces it), else the import."""
    if not isinstance(url, str) or not url.startswith(("http://", "https://")):
        return 400, {"error": "URL mancante"}
    wid = _wid(url)
    rec = _cached(wid)
    if not rec:  # shortcut: the cache is gone (24 h, or a restart while photos were coming): the import asks the site again (~20 s)
        code, out = R.import_reply(url)
    else:
        rid = base = R.slug(rec["title"])
        n = 2
        while (old := R.load(rid)) and old.get("source_url") != rec["source_url"]:
            rid, n = f"{base}-{n}", n + 1
        with _lock:  # the photo thread writes under the same lock: every photo lands under the saved names, now or later
            _dest[wid] = rid
            R._drop_photos(rid)
            for p in (R.DIR / "media").glob(wid + ".*"):
                os.replace(p, _target(wid, p.name))
            out = json.loads(json.dumps(rec).replace(f"/media/{wid}.", f"/media/{rid}."))
            out.update(id=rid, image=f"{rid}.cover.webp" if rec.get("image") else None, thumb=f"{rid}.cover.t.webp" if rec.get("image") else None)
            out.pop("site", None)
            R._write(R.DIR / (rid + ".json"), json.dumps(out, ensure_ascii=False, indent=1).encode())
            (R.DIR / "web" / (wid + ".json")).unlink(missing_ok=True)
        code = 201
    if code == 201 and isinstance(replaces, str) and replaces != out["id"] and (old := R.load(replaces)) and not old.get("source_url"):
        R.delete(replaces)  # only one written by ChatGPT, and only because the user pressed «Salva» on its replacement
    return code, out


# ---------------------------------------------------------------- HTTP (listed before "recipes" in server.V1_MODULES)

def get(h, path, dev, profile):
    if not path.startswith(f"{R.PREFIX}/media/{WEB}"):
        return None
    if not R._mine(h, path, profile):
        return True
    ev = _pending.get(path.rsplit("/", 1)[1])
    if ev:
        ev.wait(WAIT)  # still downloading: the device's GET waits instead of finding nothing
    return None  # recipes.get serves it (or 404)


def post(h, path, body, dev, profile):
    if path not in (R.PREFIX + "/web", R.PREFIX + "/web/save"):
        return None
    if not R._mine(h, path, profile):
        return True
    if not isinstance(body, dict):
        raise TypeError("body must be an object")
    if path.endswith("/save"):
        code, obj = save(body.get("url"), body.get("replaces"))
        return h.send_json(obj, code) or True
    name = body.get("name")
    if not isinstance(name, str) or not 1 <= len(name := " ".join(name.split())) <= 80:
        return h.send_json({"error": "name must be 1-80 characters"}, 400) or True
    rec = search(name)
    return h.send_json(rec if rec else NOT_FOUND, 200 if rec else 404) or True


if __name__ == "__main__":
    # One-off (§12ae), inside the container: `python3 recipe_search.py` lists, for each saved recipe written by ChatGPT (no
    # source_url), the site's version (2-3 requests each, 1/s); nothing changes. `python3 recipe_search.py <id> <url>` imports
    # that url (with photos) and then deletes <id>: only after the user said yes.
    if len(sys.argv) == 3:
        code, out = R.import_reply(sys.argv[2])
        print(code, out.get("id") or out.get("error"))
        if code == 201 and (old := R.load(sys.argv[1])) and not old.get("source_url") and sys.argv[1] != out["id"]:
            print("deleted", sys.argv[1], R.delete(sys.argv[1]))
    else:
        for r in R.all_recipes():
            if not r.get("source_url"):
                hit = find(r["title"], time.monotonic() + 30)
                print(r["id"], "|", r["title"], "->", f"{hit[0]} {hit[1]} «{R.clean(hit[2].get('name') or '')}»" if hit else "niente")
