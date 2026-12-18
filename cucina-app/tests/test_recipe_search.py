"""§12ae: a dish asked by voice is looked up on the site's own search (pages saved on 12 Nov 2026, never the real sites)."""
import json
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse as urllib_parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import recipe_search as S  # noqa: E402
import recipes  # noqa: E402
import server  # noqa: E402
import test_recipes  # noqa: E402

GZ_SEARCH = "https://www.giallozafferano.it/ricerca-ricette/pasta+alla+norma/"
GZ_NORMA = "https://ricette.giallozafferano.it/Spaghetti-alla-Norma.html"
CK_SEARCH = "https://www.cookist.it/?s=pasta+alla+norma"
PHOTO = recipes._photo
R = test_recipes.RecipesApiTest.__dict__  # not the class itself: unittest would collect and run it here too


class SearchTest(unittest.TestCase):
    setUpClass, req = R["setUpClass"], R["req"]

    @classmethod
    def tearDownClass(cls):
        R["tearDownClass"].__func__(cls)

    def setUp(self):
        if not hasattr(self.__class__, "old_rec"):
            self.__class__.old_rec, self.__class__.mods = (recipes.DIR, recipes.fetch), server.V1_MODULES
        self.tmp = tempfile.TemporaryDirectory()
        recipes.DIR = Path(self.tmp.name)
        self.pages = {GZ_SEARCH: test_recipes.fixture("giallozafferano-search-norma").encode(),
                      GZ_NORMA: test_recipes.fixture("giallozafferano-norma").encode(),
                      CK_SEARCH: test_recipes.fixture("cookist-search-norma").encode()}
        self.asked, self.slow, self.gate, self.gaps = [], set(), threading.Event(), {}

        def fetch(url, limit, gap=1.0):
            self.asked.append(url)
            self.gaps[url] = gap
            if "192.168." in url:
                raise ValueError("indirizzo privato non ammesso")  # as the real fetch (test_recipes checks it for real)
            if any(s in url for s in self.slow):
                self.gate.wait(5)
            if url in self.pages:
                return self.pages[url][:limit + 1], url
            if "/images/" in url or "staticcookist" in url:
                return test_recipes.JPEG, url
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        recipes.fetch, recipes._photo = fetch, lambda data, *a: b"RIFF0000WEBPVP8 " + data[:8]
        S._pending.clear(), S._dest.clear(), S._seen.clear(), S._todo.clear()
        S.SEARX = ""  # never the real SearXNG in tests
        server.V1_MODULES = ["recipe_search", "recipes"]
        server._MODS.clear()

    def tearDown(self):
        self.gate.set()
        time.sleep(0.05)
        self.tmp.cleanup()
        recipes._photo = PHOTO

    def wait_photos(self):
        for e in list(S._pending.values()):
            self.assertTrue(e.wait(5))

    def test_relevant(self):
        self.assertTrue(S.relevant("pasta alla norma", GZ_NORMA))  # "pasta" is generic: the site's own classic is spaghetti
        self.assertTrue(S.relevant("tiramisù", "https://ricette.giallozafferano.it/Tiramisu.html"))
        self.assertTrue(S.relevant("il ragù", "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html"))
        self.assertTrue(S.relevant("pasta e fagioli", "https://ricette.giallozafferano.it/Pasta-e-fagioli.html"))
        self.assertTrue(S.relevant("polpette", "https://ricette.giallozafferano.it/Polpetta-al-sugo.html"))
        self.assertFalse(S.relevant("pasta alla norma", "https://ricette.giallozafferano.it/Pasta-al-pesto.html"))
        self.assertFalse(S.relevant("torta di mele", "https://www.cookist.it/torta-di-pere/"))
        self.assertFalse(S.relevant("pasta", "https://www.cookist.it/news/"))

    def test_every_site_is_https_with_a_query_slot_and_its_own_search_page_is_no_result(self):
        for name, search in S.SITES:
            self.assertTrue(search.startswith("https://") and search.count("{q}") == 1, name)
        self.assertEqual(len({S._site(urllib_parse.urlsplit(q).hostname) for _, q in S.SITES}), len(S.SITES))
        search = "https://www.misya.info/search/{q}/"  # as it came back from the real site (12 Nov 2026): its own link first, then the recipes
        page = '<a href="/search/zuppa+di+cipolle">x</a><a href="/ricetta/zuppa-di-cipolle.htm">y</a><a href="/ricetta/zuppa-di-cipolle.jpg">z</a>'
        self.assertEqual(S.results(page, search, "zuppa di cipolle"), ["https://www.misya.info/ricetta/zuppa-di-cipolle.htm"])

    def test_search_shows_the_text_first_and_the_photos_after(self):
        self.slow.add("/images/")  # the photos hang: the recipe must not wait for them
        t0 = time.monotonic()
        code, body = self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "pasta alla norma"})
        self.assertLess(time.monotonic() - t0, 2)
        self.assertEqual(code, 200)
        r = json.loads(body)
        self.assertEqual(self.asked[:2], [GZ_SEARCH, GZ_NORMA])  # one search, one page: nothing else before the answer
        self.assertEqual((self.gaps[GZ_SEARCH], self.gaps[GZ_NORMA]), (recipes.GAP, S.PAIR_GAP))  # 1 s before the search, 0.5 s before its result page
        self.assertEqual(S.PAIR_GAP, 0.5)
        self.assertEqual((r["site"], r["source_url"], r["title"]), ("GialloZafferano", GZ_NORMA, "Pasta alla Norma"))
        self.assertTrue(r["id"].startswith("web-") and r["ingredients"] and r["steps"])
        self.assertTrue(all(s["images"] and all(p.startswith(f"/api/v1/recipes/media/{r['id']}.s") for p in s["images"]) for s in r["steps"]))
        self.assertEqual(r["image"], f"/api/v1/recipes/media/{r['id']}.cover.webp")
        self.gate.set()
        self.wait_photos()
        photos = [u for u in self.asked[2:]]
        self.assertTrue(len(photos) == len({*photos}) > len(r["steps"]))  # each photo once
        first = [u for u in photos[:len(r["steps"][0]["images"]) + 1]]
        self.assertNotIn("_360x300", "".join(first[:-1]))  # step 1's photos, then the cover, then the other steps
        code, img = self.req(r["steps"][0]["image"], "cucina")
        self.assertEqual((code, img[:4]), (200, b"RIFF"))
        # the same dish again: from the cache, no request to the site
        n = len(self.asked)
        self.assertEqual(json.loads(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "Pasta  alla norma"})[1])["id"], r["id"])
        self.assertEqual(len(self.asked), n)
        self.assertEqual(json.loads(self.req("/api/v1/recipes", "cucina")[1])["recipes"], [])  # not in the book until saved

    def test_a_photo_get_waits_for_its_download(self):
        self.slow.add("/images/")
        r = json.loads(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "pasta alla norma"})[1])
        threading.Timer(0.3, self.gate.set).start()
        t0 = time.monotonic()
        code, img = self.req(r["steps"][0]["image"], "cucina")
        self.assertEqual((code, img[:4]), (200, b"RIFF"))
        self.assertGreater(time.monotonic() - t0, 0.25)

    def test_save_moves_it_with_its_photos_and_replaces_only_a_chatgpt_one(self):
        r = json.loads(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "pasta alla norma"})[1])
        self.wait_photos()
        mine = json.loads(self.req("/api/v1/recipes/save", "cucina", "POST", {"title": "Pasta alla Norma", "ingredients": [{"text": "melanzane"}], "steps": [{"text": "Friggi."}]})[1])
        recipes.DIR.joinpath("kept.json").write_text(json.dumps({"id": "kept", "title": "Importata", "servings": 4, "source_url": "https://x.it/a", "ingredients": [], "steps": []}))
        n = len(self.asked)
        code, body = self.req("/api/v1/recipes/web/save", "cucina", "POST", {"url": r["source_url"], "replaces": mine["id"]})
        self.assertEqual(code, 201)
        s = json.loads(body)
        self.assertEqual(len(self.asked), n)  # nothing asked to the site again
        self.assertEqual((mine["id"], s["id"]), ("pasta-alla-norma", "pasta-alla-norma-2"))  # saved next to it, then the ChatGPT one goes
        self.assertTrue(all(p.startswith("/api/v1/recipes/media/pasta-alla-norma-2.s") for st in s["steps"] for p in st["images"]))
        for p in (p for st in s["steps"] for p in st["images"]):
            self.assertEqual(self.req(p, "cucina")[0], 200)
        self.assertEqual(self.req("/api/v1/recipes/pasta-alla-norma-2/image", "cucina")[0], 200)
        self.assertEqual((s["image"], s["thumb"]), ("pasta-alla-norma-2.cover.webp", "pasta-alla-norma-2.cover.t.webp"))  # a saved web recipe has a thumbnail too
        listed = {x["id"]: x for x in json.loads(self.req("/api/v1/recipes", "cucina")[1])["recipes"]}["pasta-alla-norma-2"]
        self.assertEqual(listed["thumb"], "/api/v1/recipes/media/pasta-alla-norma-2.cover.t.webp")
        self.assertEqual(self.req(listed["thumb"], "cucina")[0], 200)
        ids = [x["id"] for x in json.loads(self.req("/api/v1/recipes", "cucina")[1])["recipes"]]
        self.assertEqual(sorted(ids), ["kept", "pasta-alla-norma-2"])
        self.assertFalse(list((recipes.DIR / "media").glob("web-*")))
        self.assertFalse(list((recipes.DIR / "web").glob("*.json")))
        # an imported recipe is never deleted by «replaces»
        self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "pasta alla norma"})
        S._seen.clear()
        r2 = json.loads(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "pasta alla norma"})[1])
        self.wait_photos()
        self.assertEqual(self.req("/api/v1/recipes/web/save", "cucina", "POST", {"url": r2["source_url"], "replaces": "kept"})[0], 201)
        self.assertTrue(recipes.load("kept"))

    def test_the_photos_come_from_the_generic_finder_not_only_giallozafferano(self):
        """A site the search knows (misya) has no GialloZafferano step blocks: step_align finds the photos, as in an import (§12af)."""
        keep = S.SITES
        S.SITES = (("Misya", "https://www.misya.info/?s={q}"),)
        try:
            page = "https://www.misya.info/ricetta/zuppa-di-cipolle.htm"
            self.pages.update({"https://www.misya.info/?s=zuppa+di+cipolle": f'<a href="{page}">Zuppa di cipolle</a>'.encode(),
                               page: test_recipes.fixture("misya-zuppa-cipolle").encode()})
            code, body = self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "zuppa di cipolle"})
        finally:
            S.SITES = keep
        r = json.loads(body)
        self.assertEqual((code, r["site"]), (200, "Misya"))
        self.assertEqual(sum(bool(s.get("images")) for s in r["steps"]), 5)  # the 5 steps with their own photo, as the import finds them
        self.wait_photos()

    def test_nothing_found_or_site_down_is_404_for_the_fallback(self):
        self.assertEqual(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "nodo alla cravatta"})[0], 404)
        self.assertEqual(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": ""})[0], 400)
        self.assertEqual(self.req("/api/v1/recipes/web/save", "cucina", "POST", {"url": "file:///etc/passwd"})[0], 400)
        self.assertEqual(self.req("/api/v1/recipes/web/save", "cucina", "POST", {"url": "http://192.168.1.1/x"})[0], 400)  # no cache: the import's checks
        del self.pages[GZ_SEARCH]  # GialloZafferano down: Cookist's search is asked, its result has no recipe page here
        self.assertEqual(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "pasta alla norma"})[0], 404)
        self.assertIn(CK_SEARCH, self.asked)
        self.assertIn("https://www.cookist.it/ricetta-pasta-alla-norma/", self.asked)

    def test_searx_is_the_last_resort_once_every_30_s(self):
        import io
        asked, old = [], S.urllib.request.urlopen
        fake = lambda url: asked.append(url) or io.BytesIO(json.dumps({"results": [{"url": "https://www.misya.info/news/norma"}, {"url": GZ_NORMA}]}).encode())
        S.urllib.request.urlopen = lambda url, *a, **k: fake(url) if str(url).startswith("http://searx.test") else old(url, *a, **k)
        try:
            S.SEARX, S._searx_at[0] = "http://searx.test", 0.0
            del self.pages[GZ_SEARCH], self.pages[CK_SEARCH]  # both sites down
            code, body = self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "pasta alla norma"})
            self.assertEqual((code, json.loads(body)["site"]), (200, "GialloZafferano"))
            self.assertEqual(len(asked), 1)
            self.assertIn("q=pasta+alla+norma+ricetta", asked[0])
            S._seen.clear()
            self.assertEqual(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "spaghetti alla norma"})[0], 404)  # within 30 s: not asked
            self.assertEqual(len(asked), 1)
        finally:
            S.urllib.request.urlopen = old

    def test_results_are_pages_of_the_same_site_not_its_search(self):
        page = '<a href="/ricerca-ricette/norma/page2/">2</a><a href="https://www.giallozafferano.it/images/Norma.jpg"></a>' \
               '<a href="https://altro.it/Pasta-alla-Norma.html"></a><a href="https://blog.giallozafferano.it/x/pasta-alla-norma/">b</a>' \
               '<a href="https://ricette.giallozafferano.it/Spaghetti-alla-Norma.html#anchor=x"></a><a href="/?s=norma&amp;p=2"></a>'
        self.assertEqual(S.results(page, S.SITES[0][1], "pasta alla norma"),
                         ["https://blog.giallozafferano.it/x/pasta-alla-norma/", "https://ricette.giallozafferano.it/Spaghetti-alla-Norma.html"])

    def test_old_cache_is_deleted(self):
        r = json.loads(self.req("/api/v1/recipes/web", "cucina", "POST", {"name": "pasta alla norma"})[1])
        self.wait_photos()
        import os
        old = time.time() - S.KEEP_S - 10
        for p in [*(recipes.DIR / "media").glob("web-*"), recipes.DIR / "web" / (r["id"] + ".json")]:
            os.utime(p, (old, old))
        S._clean()
        self.assertFalse(list((recipes.DIR / "media").glob("web-*")) + list((recipes.DIR / "web").glob("*")))


if __name__ == "__main__":
    unittest.main()
