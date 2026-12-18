"""§12aa: a recipe asked by voice and written by ChatGPT is saved from the device (POST /api/v1/recipes/save)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_recipes  # noqa: E402

R = test_recipes.RecipesApiTest.__dict__  # not the class itself: unittest would collect and run it here too


class VoiceRecipeSaveTest(unittest.TestCase):
    # the server and fake recipe dir of test_recipes, without running its tests twice
    setUpClass, tearDownClass, setUp, tearDown, req = (R[k] for k in ("setUpClass", "tearDownClass", "setUp", "tearDown", "req"))

    def test_save_cleans_stores_under_a_new_id_and_lists(self):
        made = {"id": "voce", "title": "Ragù <b>alla</b> bolognese", "servings": 4, "total_min": 180, "image": "../../etc/passwd",
                "source_url": "file:///etc/passwd", "video": {"kind": "mp4", "url": "http://192.168.1.1/x.mp4"},
                "ingredients": [{"text": "500 g macinato", "qty": 1e300}, {"text": "sale q.b."}, {"text": ""}, "x"],
                "steps": [{"text": "Soffriggi.", "timer_s": 0}, {"text": "Cuoci piano.", "timer_s": 7200}, {"text": "Cuoci 10 minuti."},
                          {"text": "x", "timer_s": 10 ** 9}, {"nope": 1}]}
        code, body = self.req("/api/v1/recipes/save", "cucina", "POST", made)
        self.assertEqual(code, 201)
        r = json.loads(body)
        self.assertEqual((r["id"], r["title"], r["total_min"], r["image"], r["source_url"], r["video"]),
                         ("ragu-alla-bolognese", "Ragù alla bolognese", 180, None, None, None))
        self.assertEqual(r["ingredients"][0] | {}, {"text": "500 g macinato", "qty": 500, "unit": "g", "name": "macinato"})
        self.assertEqual(r["ingredients"][1]["qty"], None)
        self.assertEqual(len(r["ingredients"]), 2)
        self.assertEqual(r["steps"], [{"text": "Soffriggi."}, {"text": "Cuoci piano.", "timer_s": 7200},
                                      {"text": "Cuoci 10 minuti.", "timer_s": 600}, {"text": "x"}])
        # saved twice: a second copy, never a replacement
        self.assertEqual(json.loads(self.req("/api/v1/recipes/save", "cucina", "POST", made)[1])["id"], "ragu-alla-bolognese-2")
        ids = [x["id"] for x in json.loads(self.req("/api/v1/recipes", "cucina")[1])["recipes"]]
        self.assertEqual(sorted(ids), ["ragu-alla-bolognese", "ragu-alla-bolognese-2"])
        self.assertEqual(self.req("/api/v1/recipes/ragu-alla-bolognese-2/delete", "cucina", "POST", {})[0], 200)

    def test_the_apps_amounts_are_kept_even_with_fractions(self):
        made = {"title": "Cipolle", "ingredients": [
            {"text": "1½ cipolle", "qty": 1.5, "unit": "", "name": "cipolle"}, {"text": "¾ cucchiai olio", "qty": 0.75, "unit": "cucchiai", "name": "olio"},
            {"text": "x", "qty": 1e9, "unit": "", "name": "x"}, {"text": "2 uova", "qty": True, "name": "uova"},
            {"text": "sale q.b.", "qty": None, "unit": "", "name": "sale"}], "steps": [{"text": "Fai."}]}
        r = json.loads(self.req("/api/v1/recipes/save", "cucina", "POST", made)[1])
        self.assertEqual([(i["qty"], i["unit"], i["name"]) for i in r["ingredients"]],
                         [(1.5, "", "cipolle"), (0.75, "cucchiai", "olio"), (None, "", "x"), (2, "", "uova"), (None, "", "sale q.b.")])
        self.req("/api/v1/recipes/cipolle/delete", "cucina", "POST", {})

    def test_save_refuses_what_is_not_a_recipe(self):
        for bad in ({}, {"title": "", "ingredients": [], "steps": [{"text": "a"}]}, {"title": "X", "ingredients": [], "steps": []},
                    {"title": "X", "ingredients": "a", "steps": [{"text": "a"}]}, {"title": 3, "ingredients": [], "steps": [{"text": "a"}]}, []):
            self.assertEqual(self.req("/api/v1/recipes/save", "cucina", "POST", bad)[0], 400, bad)
        self.assertEqual(json.loads(self.req("/api/v1/recipes", "cucina")[1])["recipes"], [])

    def test_save_takes_a_long_recipe_but_not_a_huge_body(self):  # 12 nov: >4 KB got 413 and «Salva» failed
        long = {"title": "Lunga", "ingredients": [{"text": f"{i} g di cosa"} for i in range(14)], "steps": [{"text": "Mescola. " * 60}] * 8}
        self.assertGreater(len(json.dumps(long)), 4096)
        code, body = self.req("/api/v1/recipes/save", "cucina", "POST", long)
        self.assertEqual(code, 201)
        self.assertEqual(self.req(f"/api/v1/recipes/{json.loads(body)['id']}/delete", "cucina", "POST", {})[0], 200)
        self.assertEqual(self.req("/api/v1/recipes/save", "cucina", "POST", {**long, "x": "a" * 70000})[0], 413)


if __name__ == "__main__":
    unittest.main()
