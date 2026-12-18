import gzip
import http.client
import http.server
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recipes  # noqa: E402
import server  # noqa: E402
import tests.test_server as T  # noqa: E402

GRAPH = """<html><head><script type="application/ld+json">{"@context":"https://schema.org","@graph":[
 {"@type":"WebSite","name":"x"},
 {"@type":["Recipe","NewsArticle"],"name":"Ragù alla bolognese","recipeYield":["4","4 persone"],"prepTime":"PT30M","cookTime":"PT2H",
  "image":{"@type":"ImageObject","url":"https://example.com/ragu.jpg"},
  "video":{"@type":"VideoObject","embedUrl":"https://www.youtube.com/embed/abc","contentUrl":"https://cdn.example.com/v/ragu.mp4"},
  "recipeIngredient":["500 g macinato","Guanciale 150 g","½ bicchiere di vino rosso","2 carote","Sale q.b."],
  "recipeInstructions":[{"@type":"HowToSection","name":"Sugo","itemListElement":[
     {"@type":"HowToStep","text":"Rosolate il soffritto per 10-15 minuti."},
     {"@type":"HowToStep","text":"Sfumate con il vino &amp; lasciate evaporare"}]},
   "Cuocete per un'ora e mezza a fuoco basso."]}
]}</script></head><body></body></html>"""
NO_RECIPE = '<html><script type="application/ld+json">{"@type":"Article","name":"x"}</script></html>'
import pyvips  # noqa: E402

JPEG = pyvips.Image.black(650, 433, bands=3).add(90).write_to_buffer(".jpg")  # a real cover (650x433, as GialloZafferano's)
FIX = Path(__file__).resolve().parent / "fixtures"


def fixture(name):
    return gzip.open(FIX / (name + ".html.gz"), "rt", encoding="utf-8").read()


def words(s):
    return re.findall(r"[^\W\d_]+", s.lower())


class StepPhotosTest(unittest.TestCase):
    """Real pages (saved 12 Nov 2026): the steps' text is cleaned without losing words and each step gets its photos."""

    def steps(self, name, url):
        found = recipes.find_recipe(fixture(name))
        html_steps = recipes.page_steps(fixture(name)) if "gz-content-recipe-step" in fixture(name) else ()
        return found, recipes.recipe_steps(found, url, html_steps)

    def test_giallozafferano_blocks(self):
        for name, url, n_steps, per_step in (("giallozafferano-ragu", "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html", 7, 3),
                                             ("giallozafferano-carbonara", "https://ricette.giallozafferano.it/Spaghetti-alla-Carbonara.html", 6, 1)):
            found, steps = self.steps(name, url)
            self.assertEqual(len(steps), n_steps)
            for (text, imgs), ld in zip(steps, recipes.instructions(found["recipeInstructions"])):
                self.assertEqual(len(imgs), per_step)
                self.assertTrue(all(i.startswith("https://ricette.giallozafferano.it/images/") for i in imgs))
                self.assertEqual(words(text), words(ld), text)  # nothing lost, only the photo numbers gone
                self.assertNotRegex(text, r"\s[,.;]|\(\d+\.|\s\d+\s*[,.e]")
        self.assertIn("pepe. Il vostro ragù", self.steps("giallozafferano-ragu", "https://ricette.giallozafferano.it/x")[1][-1][0])  # the site's "(20."

    def test_jsonld_step_images_and_refs(self):
        found, steps = self.steps("cookist-carbonara", "https://www.cookist.it/spaghetti-alla-carbonara/")
        self.assertEqual(len(steps), 10)
        self.assertTrue(all(len(i) == 1 and i[0].startswith("https://staticcookist.akamaized.net/") for _, i in steps))
        self.assertFalse([t for t, _ in steps if re.search(r"\(\d+\)", t)])
        self.assertEqual(steps[0][0][-34:], "tegame antiaderente senza aggiunta di grassi."[-34:])
        found, steps = self.steps("cucchiaio-cheesecake", "https://www.cucchiaio.it/ricetta/cheesecake-fredda/")
        self.assertEqual([len(i) for _, i in steps], [2, 2, 2, 1])
        self.assertTrue(steps[0][0].startswith("Iniziate la preparazione"))

    def test_clean_step(self):
        c = recipes.clean_step
        self.assertEqual(c("Tagliate il guanciale (1). Poi cuocete (2) e (3-4) o (foto 5) [6]."), "Tagliate il guanciale. Poi cuocete e o.")
        self.assertEqual(c("Mescolate come in foto 3, e servite."), "Mescolate, e servite.")
        self.assertEqual(c("Aggiungete (2 cucchiai) di olio e 10 minuti (300 g)."), "Aggiungete (2 cucchiai) di olio e 10 minuti (300 g).")
        self.assertEqual(c("di pepe (20. Il vostro"), "di pepe. Il vostro")

    def test_clean_step_keeps_the_spaces_between_words(self):
        c = recipes.clean_step
        self.assertEqual(c("Mescolate come in foto 3 aggiungete il sale."), "Mescolate aggiungete il sale.")
        self.assertEqual(c("Mescolate (1) aggiungete (2)e servite"), "Mescolate aggiungete e servite")
        self.assertEqual(c("Mescolate(foto 3)aggiungete"), "Mescolate aggiungete")
        self.assertEqual(c("Mescolate [2]aggiungete"), "Mescolate aggiungete")

    def test_numbers_in_parentheses_go_only_with_real_photos_and_without_a_unit(self):
        c = recipes.clean_step
        self.assertEqual(c("Lasciate riposare (12-24) ore in frigo.", True), "Lasciate riposare (12-24) ore in frigo.")
        self.assertEqual(c("Cuocete (10) minuti.", True), "Cuocete (10) minuti.")
        self.assertEqual(c("Aggiungete (200) g di burro e (2) cucchiai di olio.", True), "Aggiungete (200) g di burro e (2) cucchiai di olio.")
        self.assertEqual(c("Tagliate il guanciale (1). Poi (2-3) cuocete.", True), "Tagliate il guanciale. Poi cuocete.")
        self.assertEqual(c("Tagliate il guanciale (1).", False), "Tagliate il guanciale (1).")  # no photos: nothing to refer to
        self.assertEqual(c("Riposo di 12-24 ore.", True), "Riposo di 12-24 ore.")
        steps = recipes.steps_of([{"@type": "HowToStep", "text": "Tagliate (1)."}, {"@type": "HowToStep", "text": "Tagliate (1).", "image": "https://x.example/a.jpg"}])
        self.assertEqual([t for t, _ in steps], ["Tagliate (1).", "Tagliate."])

    def test_step_without_photo_keeps_old_shape(self):
        r = recipes.to_recipe(recipes.find_recipe(GRAPH), "https://example.com/ragu")
        self.assertTrue(all(set(s) <= {"text", "timer_s"} for s in r["steps"]))


class ParseTest(unittest.TestCase):
    def test_graph_mapping(self):
        r = recipes.to_recipe(recipes.find_recipe(GRAPH), "https://example.com/ragu")
        self.assertEqual((r["title"], r["servings"], r["total_min"]), ("Ragù alla bolognese", 4, 150))
        self.assertEqual([s["text"] for s in r["steps"]][1], "Sfumate con il vino & lasciate evaporare")
        self.assertEqual([s.get("timer_s") for s in r["steps"]], [600, None, 3600])
        self.assertEqual(r["video"], {"kind": "mp4", "url": "https://cdn.example.com/v/ragu.mp4"})

    def test_ingredients(self):
        ing = recipes.ingredient
        self.assertEqual(ing("500 g macinato"), {"text": "500 g macinato", "qty": 500, "unit": "g", "name": "macinato"})
        self.assertEqual((ing("Guanciale 150 g")["qty"], ing("Guanciale 150 g")["name"]), (150, "Guanciale"))
        self.assertEqual(ing("½ bicchiere di vino")["qty"], 0.5)
        self.assertEqual(ing("1/2 cipolla")["qty"], 0.5)
        self.assertEqual(ing("1,5 l di brodo")["unit"], "l")
        self.assertEqual(ing("2 limoni")["unit"], "")
        self.assertIsNone(ing("Sale q.b.")["qty"])
        self.assertIsNone(ing("Pepe nero")["qty"])

    def test_timers_and_times(self):
        t = recipes.step_timer
        self.assertEqual([t("cuocete 5 min"), t("per mezz'ora"), t("1,5 ore"), t("30 secondi"), t("una ora"), t("nessuno")],
                         [300, 1800, 5400, 30, 3600, None])
        self.assertIsNone(t("ciascuna ora"))  # "una" inside a word is not a number
        self.assertEqual([recipes.minutes(x) for x in ("PT1H30M", "P0DT20M", "PT45S", "", "20 min")], [90, 20, 1, None, None])
        self.assertEqual([recipes.first_int(x) for x in (["4 persone"], "6", None, "per molti")], [4, 6, 4, 4])
        self.assertEqual(recipes.slug("Ragù alla Bolognese!"), "ragu-alla-bolognese")

    def test_url_check(self):
        for bad in ("http://192.168.1.5/x", "http://127.0.0.1/", "http://[::1]/", "http://169.254.1.1/", "ftp://example.com/",
                    "http://10.0.0.1:8099/", "file:///etc/passwd", "http://100.64.0.1/"):
            with self.assertRaises(ValueError, msg=bad):
                recipes.check_url(bad)
        recipes.check_url("https://8.8.8.8/")  # public literal


def png(w, h, interlace=False, bands=3):
    """A flat PNG of w x h pixels (a few KB however large: the worst case for decoding)."""
    import pyvips
    im = pyvips.Image.black(w, h, bands=bands).copy(interpretation="srgb" if bands == 3 else "b-w").cast("uchar")
    return (im + 128).write_to_buffer(".png", interlace=interlace)


class PhotoTest(unittest.TestCase):
    """_photo: any reasonable photo becomes a small WebP without blowing the 128 MiB container (HANDOFF §12ad)."""

    def test_worst_flat_pngs_stay_under_128_mib(self):
        for w, h in ((5000, 5000), (7000, 8000)):  # 25 and 56 Mpixel, ~100 KB of file: 75 and 168 MB decoded by a plain decoder
            f = Path(tempfile.mkdtemp()) / "flat.png"
            f.write_bytes(png(w, h))
            code = ("import resource, sys, platform; sys.path.insert(0, %r); import recipes; out = recipes._photo(open(%r, 'rb').read()); "
                    "k = 1 if platform.system() == 'Darwin' else 1024; "
                    "print(len(out), resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * k // 2**20)" % (str(Path(recipes.__file__).parent), str(f)))
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stderr[-300:])
            size, peak = map(int, r.stdout.split())
            self.assertLess(size, 5000)
            self.assertLess(peak, 128, f"{w}x{h}: peak {peak} MiB")

    def test_output_is_webp_800_without_metadata(self):
        import pyvips
        for data, size in ((png(3000, 2000), (800, 533)), (png(300, 200), (300, 200)),  # never enlarged
                           (png(2000, 3000, bands=1), (533, 800)),  # grey becomes plain RGB
                           (pyvips.Image.black(900, 600, bands=3).write_to_buffer(".jpg"), (800, 533))):
            out = recipes._photo(data)
            im = pyvips.Image.new_from_buffer(out, "")
            self.assertEqual((out[:4], out[8:12], (im.width, im.height)), (b"RIFF", b"WEBP", size))

    def test_absurd_or_foreign_files_skip_the_photo_not_the_recipe(self):
        for data in (png(12000, 12000), png(5000, 5000, interlace=True),  # 144 Mpixel; interlaced PNGs are decoded whole
                     b"<svg xmlns='http://www.w3.org/2000/svg' width='9' height='9'/>", b"%PDF-1.4 x", b"II*\x00" + b"0" * 50, b"", b"\xff\xd8\xff nope"):
            with self.assertRaises(ValueError, msg=data[:20]):
                recipes._photo(data)


class SafeFetchTest(unittest.TestCase):
    def test_a_trickling_server_is_cut_off_by_the_total_deadline(self):
        class Slow(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                try:
                    for _ in range(40):  # 4 s in total, one byte at a time: every single read is well under the 10 s socket timeout
                        self.wfile.write(b"x")
                        self.wfile.flush()
                        time.sleep(0.1)
                except OSError:  # the client gave up: what we want
                    pass

            log_message = lambda *a: None
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        keep = recipes._public, recipes.GAP, recipes.FETCH_TOTAL
        recipes._public, recipes.GAP, recipes.FETCH_TOTAL = (lambda ip: True), 0, 1
        try:
            t = time.monotonic()
            with self.assertRaises(TimeoutError):
                recipes.fetch(f"http://127.0.0.1:{srv.server_port}/", 1 << 20)
            self.assertLess(time.monotonic() - t, 2.5)
        finally:
            recipes._public, recipes.GAP, recipes.FETCH_TOTAL = keep
            srv.shutdown()

    def lookup(self, *answers):
        """Fake DNS and fake connect: (calls to create_connection, restore function)."""
        got = []

        class Sock:
            def getpeername(self):
                return got[-1]

            def close(self):
                pass

            def setsockopt(self, *a):
                pass
        keep = socket.getaddrinfo, socket.create_connection
        answers = iter(answers)
        socket.getaddrinfo = lambda *a, **k: [(2, 1, 6, "", (next(answers), 80))]
        socket.create_connection = lambda address, *a, **k: (got.append(address), Sock())[1]

        def restore():
            socket.getaddrinfo, socket.create_connection = keep
        return got, restore

    def test_the_connection_goes_to_the_address_that_was_checked(self):
        got, restore = self.lookup("8.8.8.8", "127.0.0.1")  # DNS rebinding: a public answer first, the LAN on a second lookup
        try:
            recipes._Http("rebind.example", 80, timeout=1).connect()
        finally:
            restore()
        self.assertEqual(got, [("8.8.8.8", 80)])  # the name is resolved once: not ("rebind.example", 80), which would be resolved again

    def test_a_name_with_a_private_address_is_refused_before_connecting(self):
        got, restore = self.lookup("10.0.0.5")
        try:
            with self.assertRaises(ValueError):
                recipes._Http("lan.example", 80, timeout=1).connect()
        finally:
            restore()
        self.assertEqual(got, [])


class RequirementsTest(unittest.TestCase):
    def test_the_image_installs_only_hashed_requirements(self):
        root = Path(__file__).resolve().parents[1]
        docker = (root / "Dockerfile").read_text()
        self.assertIn("--require-hashes", docker)
        self.assertIn("requirements.txt", docker)
        req = (root / "requirements.txt").read_text()
        pins = re.findall(r"^[A-Za-z0-9_.-]+==[\w.]+ \\\n(?:\s+--hash=sha256:[0-9a-f]{64}(?: \\)?\n?)+", req, re.M)
        self.assertEqual(len(pins), len(re.findall(r"^[A-Za-z0-9_.-]+==", req, re.M)))
        self.assertGreaterEqual(len(pins), 2)


class RecipesApiTest(unittest.TestCase):
    setUpClass = classmethod(T.V1Test.setUpClass.__func__)
    req = T.V1Test.req

    @classmethod
    def tearDownClass(cls):
        recipes.DIR, recipes.fetch = cls.old_rec
        recipes.GAP = 1.0
        server.V1_MODULES = cls.mods
        server._MODS.clear()
        T.V1Test.tearDownClass.__func__(cls)

    def setUp(self):
        if not hasattr(self.__class__, "old_rec"):
            self.__class__.old_rec, self.__class__.mods = (recipes.DIR, recipes.fetch), server.V1_MODULES
        self.tmp = tempfile.TemporaryDirectory()
        recipes.DIR = Path(self.tmp.name)
        self.pages = {"https://example.com/ragu": GRAPH.encode(), "https://example.com/ragu.jpg": JPEG,
                      "https://example.com/news": NO_RECIPE.encode()}

        def fake_fetch(url, limit, gap=1.0):
            if "192.168." in url:
                raise ValueError("indirizzo privato non ammesso")
            if url.endswith("/gone"):
                raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            if url.endswith("/down"):
                raise urllib.error.URLError("timed out")
            return self.pages[url][:limit + 1], url
        recipes.fetch = fake_fetch
        server.V1_MODULES = ["recipes"]
        server._MODS.clear()

    def tearDown(self):
        self.tmp.cleanup()

    def test_import_list_get_image_delete(self):
        code, body = self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "https://example.com/ragu"})
        self.assertEqual(code, 201)
        r = json.loads(body)
        self.assertRegex(r["image"], r"ragu-alla-bolognese\.[0-9a-f]{8}\.webp")  # cover: WebP, the content hash in the name (§12ah)
        self.assertEqual(r["thumb"], r["image"].replace(".webp", ".t.webp"))
        self.assertEqual(json.loads(self.req("/api/v1/recipes", "cucina")[1])["recipes"], [
            {"id": "ragu-alla-bolognese", "title": "Ragù alla bolognese", "servings": 4, "total_min": 150,
             "image_url": "/api/v1/recipes/ragu-alla-bolognese/image", "thumb": "/api/v1/recipes/media/" + r["thumb"], "has_video": True}])
        self.assertEqual(json.loads(self.req("/api/v1/recipes/ragu-alla-bolognese", "cucina")[1])["steps"][0]["timer_s"], 600)
        code, cover = self.req("/api/v1/recipes/ragu-alla-bolognese/image", "cucina")  # the endpoint the installed app (v27) uses
        code2, thumb = self.req("/api/v1/recipes/media/" + r["thumb"], "cucina")
        sizes = [(pyvips.Image.new_from_buffer(b, "").get("vips-loader"), pyvips.Image.new_from_buffer(b, "").width) for b in (cover, thumb)]
        self.assertEqual((code, code2, sizes), (200, 200, [("webpload_buffer", 650), ("webpload_buffer", 320)]))  # 650 px: never enlarged to 800
        self.assertLess(len(cover) + len(thumb), len(JPEG))
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "https://example.com/ragu"})[0], 201)
        self.assertEqual(len(list(recipes.DIR.glob("*.json"))), 1)  # same page again replaces it
        self.assertEqual(sorted(p.name for p in (recipes.DIR / "media").iterdir()), sorted([r["image"], r["thumb"]]))  # same cover, same names, nothing piled up
        self.assertEqual(self.req("/api/v1/recipes/ragu-alla-bolognese/delete", "cucina", "POST")[0], 200)
        self.assertEqual(list((recipes.DIR / "media").iterdir()), [])
        self.assertEqual(self.req("/api/v1/recipes/ragu-alla-bolognese", "cucina")[0], 404)
        self.assertEqual(self.req("/api/v1/recipes/ragu-alla-bolognese/delete", "cucina", "POST")[0], 404)

    def test_import_errors(self):
        code, body = self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "https://example.com/news"})
        self.assertEqual((code, json.loads(body)), (422, {"error": "nessuna ricetta schema.org trovata"}))
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "http://192.168.1.5/x"})[0], 400)
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", {})[0], 400)
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "https://example.com/gone"})[0], 422)
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "https://example.com/down"})[0], 502)
        recipes.fetch = self.old_rec[1]  # the real fetch refuses the private address before connecting
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "http://192.168.1.5/x"})[0], 400)

    def test_step_photos_end_to_end(self):
        import pyvips
        big = io.BytesIO(pyvips.Image.xyz(1600, 1200).extract_band(0).cast("uchar").bandjoin([0, 0]).copy(interpretation="srgb").write_to_buffer(".jpg", Q=95))

        def fetch(url, limit, gap=1.0):
            if url.endswith("_2.jpg"):
                raise urllib.error.URLError("timed out")  # one photo fails: only that photo is missing
            if url.endswith("_3.jpg"):
                return b"<html>not an image</html>", url
            return (fixture("giallozafferano-ragu").encode() if url.endswith(".html") else big.getvalue())[:limit + 1], url
        recipes.fetch, recipes.GAP = fetch, 0
        code, body = self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html"})
        self.assertEqual(code, 201)
        r = json.loads(body)
        p = "/api/v1/recipes/media/ragu-alla-bolognese."
        nohash = lambda u: re.sub(r"\.[0-9a-f]{8}\.webp$", ".webp", u)  # the name carries the hash of the content (§12ah)
        self.assertEqual([(nohash(s["image"]), [nohash(u) for u in s["images"]], s["image"] == s["images"][0]) for s in r["steps"][:2]],
                         [(p + "s1.1.webp", [p + "s1.1.webp"], True), (p + "s2.1.webp", [p + f"s2.{k}.webp" for k in (1, 2, 3)], True)])  # photos 2 and 3 failed
        self.assertEqual(sum(len(s.get("images", [])) for s in r["steps"]), 19)
        first = r["steps"][0]["image"]
        code, data = self.req(first, "cucina")
        im = pyvips.Image.new_from_buffer(data, "")
        self.assertEqual((code, im.get("vips-loader"), (im.width, im.height)), (200, "webpload_buffer", (800, 600)))  # long side 800, ratio kept
        self.assertLess(len(data), 80_000)
        self.assertEqual(self.req(first, "cucina", headers={"Range": "bytes=0-3"})[1], data[:4])
        self.assertEqual(self.req("/api/v1/recipes/ragu-alla-bolognese", "cucina")[0], 200)
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html"})[0], 201)
        self.assertEqual(len(list((recipes.DIR / "media").glob("*.webp"))), 21)  # 19 step photos + cover + thumbnail: a re-import replaces, never piles up
        (recipes.DIR / "media" / "ragu-alla-bolognese.s9.9.webp").write_bytes(b"old")
        (recipes.DIR / "media" / "ragu-alla-bolognese-2.s1.1.webp").write_bytes(b"other recipe")
        self.assertEqual(self.req("/api/v1/recipes/ragu-alla-bolognese/delete", "cucina", "POST")[0], 200)
        self.assertEqual([p.name for p in (recipes.DIR / "media").iterdir()], ["ragu-alla-bolognese-2.s1.1.webp"])

    def photo_fetch(self, fail=lambda url: None, color=0):
        """Page = the saved GialloZafferano ragu; every photo a flat JPEG of the given grey; fail(url) may return an exception to raise."""
        import pyvips
        img = (pyvips.Image.black(1600, 1200, bands=3) + color).write_to_buffer(".jpg")

        def fetch(url, limit, gap=1.0):
            if fail(url):
                raise fail(url)
            return (fixture("giallozafferano-ragu").encode() if url.endswith(".html") else img)[:limit + 1], url
        return fetch

    def failing_json(self):
        keep = recipes._write
        return keep, lambda path, data: (_ for _ in ()).throw(OSError("disk full")) if path.suffix == ".json" else keep(path, data)

    def test_a_broken_http_answer_skips_that_photo_and_leaves_no_orphans(self):
        url = {"url": "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html"}
        recipes.GAP = 0
        for bad in (http.client.IncompleteRead(b"x"), http.client.BadStatusLine("junk"), http.client.LineTooLong("header line")):
            recipes.fetch = self.photo_fetch(lambda u: bad if u.endswith("_2.jpg") else None)
            code, body = self.req("/api/v1/recipes/import", "cucina", "POST", url)
            self.assertEqual(code, 201, type(bad).__name__)
            self.assertEqual(sum(len(s.get("images", [])) for s in json.loads(body)["steps"]), 20)  # photo 2 of 21 is missing
            self.assertEqual(len(list((recipes.DIR / "media").glob("*.webp"))), 22)  # + cover and thumbnail
        recipes.fetch = self.photo_fetch(lambda u: http.client.BadStatusLine("junk") if u.endswith(".jpg") and "ragu-alla-bolognese_" not in u else None)
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", url)[0], 201)  # a cover that breaks is no cover (here the page has none)

    def test_a_failed_import_leaves_the_old_photos_untouched_and_no_new_ones(self):
        url = {"url": "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html"}
        recipes.GAP, recipes.fetch = 0, self.photo_fetch(color=0)
        self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", url)[0], 201)
        media = recipes.DIR / "media"
        old = {p.name: p.read_bytes() for p in media.glob("*.webp")}
        self.assertEqual(len(old), 23)
        recipes.fetch = self.photo_fetch(color=200)  # a re-import with different pictures...
        keep, recipes._write = self.failing_json()
        try:
            self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", url)[0], 502)  # ...that fails at the very end
        finally:
            recipes._write = keep
        self.assertEqual({p.name: p.read_bytes() for p in media.glob("*.webp")}, old)
        self.assertEqual([p.name for p in media.iterdir() if p.suffix != ".webp"], [])  # no temporary leftovers

    def test_a_first_import_that_fails_leaves_no_photos(self):
        recipes.GAP, recipes.fetch = 0, self.photo_fetch()
        keep, recipes._write = self.failing_json()
        try:
            self.assertEqual(self.req("/api/v1/recipes/import", "cucina", "POST", {"url": "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html"})[0], 502)
        finally:
            recipes._write = keep
        self.assertEqual(list((recipes.DIR / "media").iterdir()), [])

    def test_photo_limits(self):
        urls = [[f"https://example.com/p{i}_{k}.jpg" for k in range(6)] for i in range(10)]  # 60 photos wanted
        seen = []
        recipes.fetch, recipes.GAP = lambda u, limit, gap=1.0: (seen.append(u), (_ for _ in ()).throw(urllib.error.URLError("down")))[1], 0
        self.assertEqual(recipes.step_photos("x", urls), [[]] * 10)
        self.assertEqual(len(seen), 3)  # three failures and it stops asking
        recipes.fetch = lambda u, limit, gap=1.0: (b"x" * (limit + 1), u)
        self.assertEqual(recipes.step_photos("x", urls[:1]), [[]])  # over the size cap: skipped

    def test_media_range(self):
        (recipes.DIR / "media").mkdir()
        data = bytes(range(256)) * 4
        (recipes.DIR / "media" / "ragu.mp4").write_bytes(data)
        code, body = self.req("/api/v1/recipes/media/ragu.mp4", "cucina", headers={"Range": "bytes=0-99"})
        self.assertEqual((code, body), (206, data[:100]))
        self.assertEqual(self.req("/api/v1/recipes/media/ragu.mp4", "cucina", headers={"Range": "bytes=-10"})[1], data[-10:])
        self.assertEqual(self.req("/api/v1/recipes/media/ragu.mp4", "cucina", headers={"Range": "bytes=2000-"})[0], 416)
        self.assertEqual(self.req("/api/v1/recipes/media/ragu.mp4", "cucina"), (200, data))
        self.assertEqual(self.req("/api/v1/recipes/media/..%2Fx.json", "cucina")[0], 404)

    def test_gated_and_auth(self):
        self.assertEqual(self.req("/api/v1/recipes", "lodge")[0], 404)  # lodge-demo has no "ricette"
        self.assertEqual(self.req("/api/v1/recipes")[0], 401)


if __name__ == "__main__":
    unittest.main()


class GenericImportTest(unittest.TestCase):
    """§12ah: Recipes nested in the JSON-LD (mainEntity, ItemList...) and schema.org microdata are read; hand-made pages, the real shapes."""

    def test_a_recipe_nested_in_a_webpage_is_found_and_stubs_of_a_list_page_are_not_taken_for_it(self):
        found = recipes.find_recipe(fixture("nested-mainentity"))  # the first script holds two stub Recipes (name and url only)
        self.assertEqual(found["name"], "Torta di mele della nonna")
        rec = recipes.to_recipe(found, "https://dolci.example/torta")
        self.assertEqual((rec["servings"], rec["total_min"], len(rec["ingredients"]), len(rec["steps"])), (8, 60, 4, 3))
        only_stubs = '<script type="application/ld+json">{"@type":"ItemList","itemListElement":[{"@type":"ListItem","item":{"@type":"Recipe","name":"A"}}]}</script>'
        self.assertEqual(recipes.find_recipe(only_stubs)["name"], "A")  # nothing better on the page: the stub, as before for a top-level one

    def test_json_ld_walk_is_bounded(self):
        deep = '{"a":' * 5000 + "1" + "}" * 5000  # json.loads itself gives up (RecursionError): the block is skipped, not a 500
        self.assertIsNone(recipes.find_recipe(f'<script type="application/ld+json">{deep}</script>'))
        nest = {"@type": "Recipe", "name": "deep"}
        for _ in range(12):
            nest = {"x": nest}
        self.assertIsNone(recipes.find_recipe(f'<script type="application/ld+json">{json.dumps(nest)}</script>'))  # deeper than the walk goes

    def test_microdata_spans_unclosed_li_meta_and_time(self):
        found = recipes.find_recipe(fixture("microdata-torta"))
        rec = recipes.to_recipe(found, "https://dolci.example/torta/")
        self.assertEqual((rec["title"], rec["servings"], rec["total_min"]), ("Torta di mele della nonna", 6, 70))  # "Per 6 persone", PT1H10M
        self.assertEqual([i["text"] for i in rec["ingredients"]], ["300 g di farina", "3 mele", "200 g di zucchero", "q.b. cannella"])
        self.assertEqual([s["text"] for s in rec["steps"]], ["Sbucciate le mele e tagliatele a fettine sottili.", "Mescolate uova e zucchero, poi aggiungete la farina.",
                                                          "Versate nello stampo.", "Infornate a 180 gradi per 40 minuti."])  # <li> and <br> end a step, a source line break does not
        self.assertEqual(rec["steps"][3]["timer_s"], 2400)
        self.assertEqual(recipes._url(found["image"]), "/wp-content/torta-800x600.jpg")

    def test_microdata_howto_steps_keep_their_photos_and_the_video(self):
        found = recipes.find_recipe(fixture("microdata-howto"))
        steps = recipes.recipe_steps(found, "https://x.example/frittata", recipes.site_steps(fixture("microdata-howto"), found))
        self.assertEqual([(t[:20], u) for t, u in steps], [("Tagliate le zucchine", ["https://cdn.example.com/f1.jpg"]), ("Sbattete le uova, un", ["https://cdn.example.com/f2.jpg"])])
        rec = recipes.to_recipe(found, "https://x.example/frittata")
        self.assertEqual((rec["servings"], rec["video"]), (4, {"kind": "mp4", "url": "https://cdn.example.com/f.mp4"}))

    def test_json_ld_wins_and_a_page_with_neither_gives_none(self):
        self.assertEqual(recipes.find_recipe(GRAPH)["name"], "Ragù alla bolognese")
        self.assertIsNone(recipes.find_recipe("<html><div itemscope itemtype='http://schema.org/Product'><span itemprop=name>x</span></div></html>"))
        self.assertIsNone(recipes.find_recipe("<html itemscope itemtype='http://schema.org/Recipe'"))  # a truncated page: no crash

    def test_servings_are_always_the_sites_number_when_it_gives_one(self):
        for v, n in (("6 persone", 6), ("per 4", 4), ("Per 4 persone", 4), (4, 4), (6.0, 6), ("4-6 persone", 4), (["", "8 porzioni"], 8), (["4", "4 persone"], 4),
                     ("per due persone", 2), ("una persona", 1), ({"@type": "QuantityValue", "value": "10"}, 10), ("12 muffin", 12), ("1000 persone", 100)):
            self.assertEqual(recipes.first_int(v), n, v)
        for v, n in (("Per una tortiera da 24 cm", 4), ("teglia 30x40", 4), ("per due persone (teglia 24 cm)", 2), ("teglia 24 cm, 8 porzioni", 8),
                     ("tortiera 24 cm", 4), ("per 4 persone, 30 minuti", 4), ("1 kg", 4), ("200 °C", 4), ("pizza da 6 pezzi", 6), ("per 6 coperti", 6),
                     ("30 x 40 cm", 4), ("12 muffin da 80 g", 12)):
            self.assertEqual(recipes.first_int(v), n, v)
        for v in (None, "", "q.b.", 0, "0 persone", []):
            self.assertEqual(recipes.first_int(v), 4, v)  # no number on the site: the default, still in the json
        self.assertEqual(recipes.to_recipe({"name": "x", "recipeYield": "per 4"}, "https://x.it/")["servings"], 4)
        self.assertEqual(recipes.to_recipe({"name": "x", "recipeYield": "6 persone"}, "https://x.it/")["servings"], 6)

    def test_import_of_a_microdata_page_end_to_end(self):
        page = fixture("microdata-howto").encode()
        pic = pyvips.Image.black(1600, 1200, bands=3).write_to_buffer(".jpg")
        asked = []
        keep_dir, keep_fetch, keep_gap = recipes.DIR, recipes.fetch, recipes.GAP
        tmp = tempfile.TemporaryDirectory()
        recipes.DIR, recipes.GAP = Path(tmp.name), 0
        recipes.fetch = lambda u, limit, gap=1.0: (asked.append(u), (page if u.endswith("/frittata") else pic)[:limit + 1], u)[1:]
        try:
            rec = recipes.import_url("https://x.example/frittata")
        finally:
            recipes.DIR, recipes.fetch, recipes.GAP = keep_dir, keep_fetch, keep_gap
            names = sorted(p.name for p in (Path(tmp.name) / "media").iterdir())
            tmp.cleanup()
        self.assertEqual((rec["id"], rec["servings"], [len(s["images"]) for s in rec["steps"]]), ("frittata-di-zucchine", 4, [1, 1]))
        self.assertEqual(asked, ["https://x.example/frittata", "https://cdn.example.com/f1.jpg", "https://cdn.example.com/f2.jpg"])
        self.assertEqual(len(names), 2)  # no cover on that page: just the two step photos


class FetchGzipTest(unittest.TestCase):
    """§12ah: pages are asked for with Accept-Encoding: gzip and inflated with a cap (gzip bombs)."""

    def serve(self, body, encoding="gzip"):
        seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.headers.get("Accept-Encoding"))
                self.send_response(200)
                if encoding:
                    self.send_header("Content-Encoding", encoding)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            log_message = lambda *a: None
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        keep = recipes._public, recipes.GAP
        recipes._public, recipes.GAP = (lambda ip: True), 0
        self.addCleanup(lambda: setattr(recipes, "_public", keep[0]) or setattr(recipes, "GAP", keep[1]))
        return f"http://127.0.0.1:{srv.server_port}/", seen

    def test_gzip_page_is_asked_for_and_inflated(self):
        page = ("<html>" + "pagina di prova con ricette " * 5000 + "</html>").encode()
        url, seen = self.serve(gzip.compress(page))
        body, final = recipes.fetch(url, 2 << 20)
        self.assertEqual((body, final, seen), (page, url, ["gzip"]))

    def test_a_plain_answer_still_works(self):
        url, _ = self.serve(b"<html>plain</html>", encoding=None)
        self.assertEqual(recipes.fetch(url, 1000)[0], b"<html>plain</html>")

    def test_the_limit_is_on_the_inflated_size_a_gzip_bomb_costs_one_limit(self):
        bomb = gzip.compress(b"\0" * (200 << 20), 9)  # 200 MB of zeros in ~200 KB
        self.assertLess(len(bomb), 400_000)
        url, _ = self.serve(bomb)
        t = time.monotonic()
        body, _ = recipes.fetch(url, 2 << 20)
        self.assertEqual(len(body), (2 << 20) + 1)  # the cap + 1: "bigger than the limit", like a plain over-long answer
        self.assertLess(time.monotonic() - t, 3)

    def test_a_broken_gzip_is_a_refused_page_not_a_crash(self):
        url, _ = self.serve(b"\x1f\x8b\x08\x00" + b"not really gzip" * 10)
        with self.assertRaises(ValueError):
            recipes.fetch(url, 1 << 20)


class CoverAndMigrationTest(unittest.TestCase):
    """§12ah: covers as WebP 800 + thumbnail 320, hash in the names, the one-off migration of the saved recipes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.keep = recipes.DIR
        recipes.DIR = Path(self.tmp.name)
        (recipes.DIR / "media").mkdir()

    def tearDown(self):
        recipes.DIR = self.keep
        self.tmp.cleanup()

    def legacy(self, rid="torta", with_jpg=True):
        """A recipe as saved before §12ah: <id>.jpg, unhashed step photos, plus orphans."""
        media = recipes.DIR / "media"
        img = lambda c, w=1000, h=700: pyvips.Image.black(w, h, bands=3).new_from_image([c, 255 - c, c]).write_to_buffer(".jpg")
        photo = lambda c: recipes._photo(img(c))
        (media / f"{rid}.s1.1.webp").write_bytes(photo(10))
        (media / f"{rid}.s1.2.webp").write_bytes(photo(20))
        (media / f"{rid}.s2.1.webp").write_bytes(photo(30))
        if with_jpg:
            (recipes.DIR / f"{rid}.jpg").write_bytes(img(99, 1024, 682))
        u = lambda n: f"{recipes.PREFIX}/media/{rid}.{n}.webp"
        rec = {"id": rid, "title": "Torta", "servings": 4, "total_min": 30, "source_url": "https://x.it/t", "video": None, "image": f"{rid}.jpg" if with_jpg else None,
               "ingredients": [], "steps": [{"text": "a", "image": u("s1.1"), "images": [u("s1.1"), u("s1.2")]}, {"text": "b", "image": u("s2.1"), "images": [u("s2.1")]}, {"text": "c"}]}
        (recipes.DIR / f"{rid}.json").write_text(json.dumps(rec))
        for orphan in (media / f"{rid}.s9.9.webp", media / "gone-recipe.s1.1.webp", recipes.DIR / "gone-recipe.jpg"):
            orphan.write_bytes(b"orphan")
        for f in (*media.iterdir(), *recipes.DIR.glob("*.jpg")):
            os.utime(f, (time.time() - 7200,) * 2)
        return rec

    def test_migration_hashes_the_names_converts_the_cover_and_removes_orphans(self):
        self.legacy()
        (recipes.DIR / "media" / "web-0123456789ab.s1.1.webp").write_bytes(b"cache of a site's recipe")  # not a saved recipe's: left to its own 24 h cleaning
        (recipes.DIR / "media" / "movie.mp4").write_bytes(b"mp4")
        os.utime(recipes.DIR / "media" / "movie.mp4", (time.time() - 7200,) * 2)
        rep = recipes.migrate()
        r = recipes.load("torta")
        self.assertRegex(r["image"], r"torta\.[0-9a-f]{8}\.webp")
        self.assertEqual(r["thumb"], r["image"].replace(".webp", ".t.webp"))
        media = recipes.DIR / "media"
        self.assertEqual(sorted(p.name for p in media.iterdir() if not p.name.startswith(("web-", "movie"))),
                         sorted([r["image"], r["thumb"], *(Path(u).name for s in r["steps"] for u in s.get("images", []))]))
        self.assertFalse(list(recipes.DIR.glob("*.jpg")))  # the old cover and the orphan one
        self.assertTrue((media / "web-0123456789ab.s1.1.webp").exists() and (media / "movie.mp4").exists())
        self.assertTrue(all(re.search(r"\.s\d+\.\d+\.[0-9a-f]{8}\.webp$", u) for s in r["steps"] for u in s.get("images", [])))
        self.assertEqual([s["image"] for s in r["steps"][:2]], [r["steps"][0]["images"][0], r["steps"][1]["images"][0]])
        self.assertNotIn("image", r["steps"][2])
        cover, thumb = ((pyvips.Image.new_from_file(str(media / n)).width) for n in (r["image"], r["thumb"]))
        self.assertEqual((cover, thumb), (800, 320))
        self.assertEqual((rep["covers"], rep["photos"], rep["failed"]), (1, 3, []))
        self.assertEqual(rep["removed"], 7)  # s1.1, s1.2, s2.1 (the unhashed names), s9.9, gone-recipe's photo; the old torta.jpg and gone-recipe.jpg
        self.assertLess(rep["bytes_after"], rep["bytes_before"])
        again = recipes.migrate()  # idempotent: nothing to do the second time
        self.assertEqual((again["covers"], again["photos"], again["removed"], recipes.load("torta")), (0, 0, 0, r))

    def test_each_round_stages_in_its_own_folder_and_old_stagings_go(self):
        keep_fetch, keep_gap = recipes.fetch, recipes.GAP
        recipes.fetch, recipes.GAP = lambda u, limit, gap=1.0: (JPEG, u), 0
        try:
            a = recipes._stage("x")
            recipes.step_photos("x", [["https://e.com/1.jpg"]], a)
            old = recipes.DIR / "media" / ".x.new-stale"  # left by a crash
            old.mkdir()
            os.utime(old, (time.time() - 7200,) * 2)
            b = recipes._stage("x")  # another round of the same id (photos in the background, an import from the Echo)
            recipes.step_photos("x", [["https://e.com/2.jpg"]], b)
        finally:
            recipes.fetch, recipes.GAP = keep_fetch, keep_gap
        self.assertNotEqual(a, b)
        self.assertTrue(list(a.glob("*.webp")) and list(b.glob("*.webp")))  # the second round did not wipe the first one's files
        self.assertFalse(old.exists())
        recipes._commit_photos(a)
        self.assertFalse(a.exists())
        self.assertTrue(b.exists())

    def test_migration_keeps_a_step_photo_listed_only_as_image(self):
        self.legacy()
        recipes.migrate()  # nothing left to convert: the next run rewrites no json
        r = recipes.load("torta")
        photo = recipes._photo(pyvips.Image.black(900, 600, bands=3).write_to_buffer(".jpg"))
        name = f"torta.s3.1.{recipes._h8(photo)}.webp"
        (recipes.DIR / "media" / name).write_bytes(photo)
        os.utime(recipes.DIR / "media" / name, (time.time() - 7200,) * 2)
        r["steps"][2]["image"] = f"{recipes.PREFIX}/media/{name}"  # a hashed photo with "image" only
        (recipes.DIR / "torta.json").write_text(json.dumps(r))
        recipes.migrate()
        self.assertTrue((recipes.DIR / "media" / name).exists())

    def test_migration_leaves_the_files_of_a_recipe_whose_json_is_unreadable(self):
        self.legacy()
        (recipes.DIR / "rotta.json").write_text("{not json")  # being rewritten, or damaged: not ours to judge
        files = [recipes.DIR / "media" / "rotta.12345678.webp", recipes.DIR / "media" / "rotta.s1.1.12345678.webp", recipes.DIR / "rotta.jpg"]
        for f in files:
            f.write_bytes(b"x")
            os.utime(f, (time.time() - 7200,) * 2)
        recipes.migrate()
        self.assertTrue(all(f.exists() for f in files))

    def test_migration_waits_for_the_lock_the_save_of_a_found_recipe_holds(self):
        import recipe_search
        done = threading.Event()
        with recipe_search._lock:  # save() moves files and writes the json under it
            t = threading.Thread(target=lambda: (recipes.migrate(), done.set()))
            t.start()
            self.assertFalse(done.wait(0.4))
        self.assertTrue(done.wait(5))
        t.join()

    def test_a_cover_that_cannot_be_converted_is_left_and_reported(self):
        self.legacy()
        (recipes.DIR / "torta.jpg").write_bytes(b"\xff\xd8\xff not a jpeg")
        rep = recipes.migrate()
        self.assertEqual((recipes.load("torta")["image"], rep["failed"]), ("torta.jpg", ["torta cover: ValueError"]))
        self.assertTrue((recipes.DIR / "torta.jpg").exists())  # still what the recipe points to: not an orphan

    def test_summary_thumb_follows_the_cover(self):
        base = {"id": "a", "title": "A", "servings": 4}
        self.assertIsNone(recipes.summary(base)["thumb"])  # no cover, no thumbnail
        self.assertEqual(recipes.summary({**base, "image": "a.jpg"})["thumb"], "/api/v1/recipes/a/image")  # not migrated yet: the cover itself
        s = recipes.summary({**base, "image": "a.12345678.webp", "thumb": "a.12345678.t.webp"})
        self.assertEqual((s["thumb"], s["image_url"]), ("/api/v1/recipes/media/a.12345678.t.webp", "/api/v1/recipes/a/image"))

    def test_a_reimport_with_other_pictures_has_other_urls_and_the_old_files_are_gone(self):
        page = GRAPH.encode()
        pic = lambda c: pyvips.Image.black(900, 600, bands=3).new_from_image([c, 255 - c, c]).write_to_buffer(".jpg")
        cover = [pic(10)]
        keep = recipes.fetch, recipes.GAP
        recipes.GAP = 0
        recipes.fetch = lambda u, limit, gap=1.0: (page if u.endswith("/ragu") else cover[0], u)
        try:
            a = recipes.import_url("https://example.com/ragu")
            cover[0] = pic(200)
            b = recipes.import_url("https://example.com/ragu")
            c = recipes.import_url("https://example.com/ragu")
        finally:
            recipes.fetch, recipes.GAP = keep
        self.assertNotEqual((a["image"], a["thumb"]), (b["image"], b["thumb"]))
        self.assertEqual((b["image"], b["thumb"]), (c["image"], c["thumb"]))  # same picture: same names
        self.assertEqual(sorted(p.name for p in (recipes.DIR / "media").iterdir()), sorted([b["image"], b["thumb"]]))


