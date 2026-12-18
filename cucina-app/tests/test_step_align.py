"""Step photos for any site (HANDOFF §12af): step_align on real pages saved 12 Nov 2026 and on small made-up ones."""
import gzip
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import recipes  # noqa: E402
import step_align  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"


def page(name):
    return gzip.open(FIX / (name + ".html.gz"), "rt", encoding="utf-8", errors="replace").read()


def key(u):  # the photo, whatever its size or query string
    return re.sub(r"-\d+x\d+(?=\.\w+$)", "", u.split("?")[0].rsplit("/", 1)[-1])


def aligned(p):
    steps = recipes.steps_of(recipes.find_recipe(p)["recipeInstructions"])
    return steps, [[key(u) for u in got] for got in step_align.find(p, [t for t, _ in steps])]


class RealPagesTest(unittest.TestCase):
    def test_pages_whose_photos_are_known_get_exactly_those(self):
        """The site says which photo is whose (JSON-LD HowToStep.image, GialloZafferano's blocks): the aligner, which does not
        look at either, finds the same photos for the same steps and nothing else."""
        for name in ("giallozafferano-ragu", "giallozafferano-carbonara", "giallozafferano-norma", "cookist-carbonara",
                     "cucchiaio-cheesecake", "salepepe-risotto-trevisana", "tavolartegusto-torta-zebrata",
                     "justonecookbook-butter-shoyu-wprm"):
            p = page(name)
            steps, got = aligned(p)
            gz = recipes.page_steps(p) if "gz-content-recipe-step" in p else []
            truth = [[key(u) for u in imgs] for _, imgs in (gz if len(gz) == len(steps) else steps)]
            self.assertEqual(got, truth, name)
            self.assertTrue(any(truth), name)

    def test_pages_checked_by_hand(self):
        cases = {
            "misya-zuppa-cipolle": [["affettare-cipolle.jpg"], ["cipolle-in-padella.jpg"], ["zuppa-di-cipolle-prep.jpg"],
                                    ["zuppa-cipolle-in-forno.jpg"], ["zuppa-di-cipolle-1.jpg"]],  # a flat run of <p>, photo after its text
            "benedetta-torta-mele": [[f"TORTA-DI-MELE-SEMPLICE-step-{n}.jpg"] for n in (1, 6, 7, 12, 14, 20, 21)]
                                    + [["torta-di-mele-semplice-SITO-verticale.jpg"]],  # div.step, alt "Step 8"
            "scattidigusto-carbonara-zucchine": [["zucchine.jpg", "zucchine-tagliate.jpg"],
                                                 ["aglio-e-prezzemolo.jpg", "prezzemolo.jpg", "zucchine-saltate.jpg"],
                                                 [],  # "Portate a bollore" is "Mettete a bollire" in the article: not found, no photo
                                                 ["pecorino.jpg", "pecorino-grattugiato.jpg"],
                                                 ["mezze-maniche-carbonara-zucchine.jpg"]],  # the article, not the card without photos
            # no step photo on the site: the dish photo after the list, the photos of the "varianti" and the article that
            # retells the card in other words (budgetbytes) must not become step photos
            "nonna-lasagne": [[]] * 9, "buttalapasta-parmigiana": [[]] * 8, "budgetbytes-cajun-pasta": [[]] * 6,
            "pinchofyum-cookies": [[]] * 5,
        }
        for name, want in cases.items():
            self.assertEqual(aligned(page(name))[1], want, name)

    def test_misya_import_gets_its_photos_and_clean_text(self):
        p = page("misya-zuppa-cipolle")
        found = recipes.find_recipe(p)
        url = "https://www.misya.info/ricetta/zuppa-di-cipolle.htm"
        steps = recipes.recipe_steps(found, url, recipes.site_steps(p, found))
        self.assertEqual([len(i) for _, i in steps], [1, 1, 1, 1, 1])
        self.assertEqual(steps[1][1], ["https://www.misya.info/wp-content/uploads/2010/12/cipolle-in-padella.jpg"])
        self.assertEqual([t for t, _ in steps], [t for t, _ in recipes.steps_of(found["recipeInstructions"])])  # same text

    def test_cheesecake_ragu_carbonara_stay_as_they_were(self):
        """Non-regression: the recipes already imported come out identical (JSON-LD photos, GialloZafferano blocks)."""
        for name, url in (("cucchiaio-cheesecake", "https://www.cucchiaio.it/ricetta/cheesecake-fredda/"),
                          ("giallozafferano-ragu", "https://ricette.giallozafferano.it/Ragu-alla-bolognese.html"),
                          ("giallozafferano-carbonara", "https://ricette.giallozafferano.it/Spaghetti-alla-Carbonara.html"),
                          ("cookist-carbonara", "https://www.cookist.it/spaghetti-alla-carbonara/")):
            p = page(name)
            found = recipes.find_recipe(p)
            before = recipes.page_steps(p) if "gz-content-recipe-step" in p else ()  # the hook as it was
            self.assertEqual(recipes.to_recipe(found, url, recipes.site_steps(p, found)), recipes.to_recipe(found, url, before), name)
            self.assertEqual(recipes.recipe_steps(found, url, recipes.site_steps(p, found)), recipes.recipe_steps(found, url, before), name)


S1 = "Tagliate le cipolle a fette sottili e mettetele da parte in una ciotola."
S2 = "Fate appassire le cipolle nel burro per dieci minuti a fuoco basso."
S3 = "Versate il brodo caldo e cuocete per mezz'ora mescolando ogni tanto."


class MadeUpPagesTest(unittest.TestCase):
    def find(self, body, texts=(S1, S2, S3)):
        return step_align.find(f"<html><body><h1>Zuppa</h1><p>Una zuppa buona e facile da fare.</p>{body}<footer>Altre ricette</footer></body></html>", list(texts))

    def test_wp_recipe_maker_lazy_srcset_picture_noscript(self):
        got = self.find(f"""<ul class="wprm-recipe-instructions">
          <li class="wprm-recipe-instruction"><div class="wprm-recipe-instruction-text">{S1}</div>
            <div class="wprm-recipe-instruction-media"><img src="data:image/gif;base64,R0lGOD" data-lazy-src="/a-150x150.jpg"
              data-lazy-srcset="/a-300x200.jpg 300w, /a-1024x683.jpg 1024w, /a-2048x1365.jpg 2048w" width="1024" height="683"></div></li>
          <li class="wprm-recipe-instruction"><div class="wprm-recipe-instruction-text">{S2}</div>
            <img src="/b.jpg" data-original="/b-full.jpg" width="900"></li>
          <li class="wprm-recipe-instruction"><div class="wprm-recipe-instruction-text">{S3}</div>
            <picture><source data-srcset="/c.webp 900w" type="image/webp"><img src="/lazy-placeholder.png"></picture>
            <noscript><img src="/c.jpg" width="900" height="600"></noscript></li></ul>""")
        self.assertEqual(got, [["/a-1024x683.jpg"], ["/b-full.jpg"], ["/c.webp"]])

    def test_tasty_recipes_and_data_src(self):
        got = self.find(f"""<div class="tasty-recipes-instructions"><ol>
          <li id="instruction-step-1">{S1} <img data-src="/t1.jpg" width="600" height="400"></li>
          <li id="instruction-step-2">{S2}</li><li id="instruction-step-3">{S3} <img data-src="/t3.jpg"></li></ol></div>""")
        self.assertEqual(got, [["/t1.jpg"], [], ["/t3.jpg"]])

    def test_icons_avatars_ads_pixels_small_and_repeated_images_are_dropped(self):
        junk = """<img src="/themes/x/icon-timer.png" width="400"><img src="/u/avatar-mario.jpg" width="400"><img src="/logo.jpg">
          <img src="/a/sprite.png"><img src="/clock.svg"><img src="https://px.example/p.gif?id=1" width="1" height="1">
          <img src="/small.jpg" width="120" height="90"><div class="adv"><img src="/promo.jpg" width="300" height="250"></div>"""
        got = self.find("".join(f'<div class="step"><p>{s}</p>{junk if s == S1 else ""}<img src="/divider.jpg" width="600"></div>' for s in (S1, S2, S3)))
        self.assertEqual(got, [[], [], []])

    def test_flat_paragraphs_take_the_side_the_page_uses(self):
        flat = f'<div class="body"><p>{S1}<br><img src="/1.jpg"></p><p>{S2}</p><p><img src="/2.jpg"></p><p>{S3}<img src="/3.jpg"></p></div>'
        self.assertEqual(self.find(flat), [["/1.jpg"], ["/2.jpg"], ["/3.jpg"]])
        mixed = f'<div class="body"><img src="/0.jpg"><p>{S1}</p><img src="/1.jpg"><p>{S2}</p><img src="/2.jpg"><p>{S3}</p><img src="/3.jpg"></div>'
        self.assertEqual(self.find(mixed), [[], [], []])  # a photo before the first step and one after the last: no side, no photo

    def test_no_head_end_tag_and_an_unclosed_tag_inside_svg_do_not_hide_the_page(self):
        body = f'<svg><foreignObject><p>x</foreignObject></svg><svg/><ol><li>{S1}<img src="/1.jpg"></li><li>{S2}</li><li>{S3}</li></ol>'
        self.assertEqual(step_align.find(f"<html><head><meta charset=utf-8><title>Zuppa</title><body>{body}", [S1, S2, S3]), [["/1.jpg"], [], []])

    def test_a_photo_outside_the_steps_is_nobodys(self):
        got = self.find(f'<ol><li>{S1}</li><li>{S2}</li><li>{S3}</li></ol><p><img src="/dish.jpg" width="800"></p>')
        self.assertEqual(got, [[], [], []])

    def test_numbered_photos_without_text_go_in_order_only_when_the_count_matches(self):
        gallery = '<div class="gallery"><img src="/p/passo-1.jpg"><img src="/p/passo-2.jpg"><img src="/p/passo-3.jpg"></div>'
        self.assertEqual(self.find(gallery, ("Uno due tre quattro", "Cinque sei sette otto", "Nove dieci undici dodici")),
                         [["/p/passo-1.jpg"], ["/p/passo-2.jpg"], ["/p/passo-3.jpg"]])
        self.assertEqual(self.find(gallery, ("Uno due tre", "Quattro cinque sei", "Sette otto nove", "Dieci undici dodici")), [[]] * 4)

    def test_site_steps_leaves_json_ld_photos_alone_and_survives_a_bad_page(self):
        ld = {"recipeInstructions": [{"@type": "HowToStep", "text": S1, "image": "https://x.example/a.jpg"}, {"@type": "HowToStep", "text": S2}]}
        self.assertEqual(recipes.site_steps(f"<p>{S1}<img src='/z.jpg'></p>", ld), ())
        self.assertEqual(recipes.site_steps("<p>nulla", {"recipeInstructions": [S1, S2]}), ())
        refs = {"recipeInstructions": [S1 + " (1)", S2]}
        self.assertEqual(recipes.site_steps(f"<div><div class='s'><p>{S1} (1)</p><img src='/1.jpg'></div><div class='s'><p>{S2}</p></div></div>", refs),
                         [(S1, ["/1.jpg"]), (S2, [])])  # the "(1)" goes once the step has its photo


if __name__ == "__main__":
    unittest.main()
