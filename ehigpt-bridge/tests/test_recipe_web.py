"""§12ae: a recipe found on a site says where it comes from."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import replies  # noqa: E402
from test_intents import reply, tool_turn  # noqa: E402


class WebRecipeReplyTest(unittest.TestCase):
    def test_the_site_is_said(self):
        for asked, result, said in (
                ("come si fa la pasta alla norma", "showing the recipe Spaghetti alla Norma from GialloZafferano", "Ecco la pasta alla norma di GialloZafferano."),
                ("ricetta del tiramisù", "showing the recipe Tiramisù from GialloZafferano", "Ecco il tiramisù di GialloZafferano."),
                ("come si fanno gli gnocchi", "showing the recipe Gnocchi di patate from Cookist", "Ecco gli gnocchi di Cookist."),
                ("ricetta dell'amatriciana", "showing the recipe Amatriciana from GialloZafferano in place of a saved one",
                 "Ecco l'amatriciana di GialloZafferano."),  # "in place of" is on the screen, never said (§12ak)
                ("ricetta tiramisù", "showing the recipe Tiramisù from GialloZafferano", "Ecco la ricetta di GialloZafferano."),
                ("come si fa il ragù", "showing a new recipe for ragù", "Ecco la ricetta del ragù.")):
            self.assertEqual(reply("show_recipe", {"name": "x"}, result, asked=asked), said, asked)

    def test_the_opening_goes_with_the_call_and_the_result_adds_nothing(self):
        # §12ak: said before the app's wait for the site, so the first word does not depend on the search
        for asked, said in (("come si fa il tiramisù", "Ecco il tiramisù."), ("come si fa la pasta alla norma", "Ecco la pasta alla norma."),
                            ("ricetta dell'amatriciana", "Ecco l'amatriciana."), ("come si fanno gli gnocchi", "Ecco gli gnocchi."),
                            ("come si fa uno zabaione", "Ecco lo zabaione."), ("ricetta tiramisù", "Ecco la ricetta."),
                            ("mi fai vedere qualcosa", "Ecco la ricetta.")):
            self.assertEqual(replies.recipe_opening([{"role": "user", "content": asked}]), said, asked)
        for result in ("showing the recipe Tiramisù from GialloZafferano in place of a saved one", "showing the saved recipe Tiramisù",
                       "showing a new recipe for tiramisù"):
            turn = tool_turn("show_recipe", {"name": "tiramisù"}, result, asked="come si fa il tiramisù")
            turn[2]["content"] = "Ecco il tiramisù. "
            self.assertEqual(replies.local_reply(turn), "", result)  # "" is said already, not None (None goes to the model)
        turn = tool_turn("show_recipe", {"name": "x"}, "error: no recipes")
        turn[2]["content"] = "Ecco il tiramisù. "
        self.assertIsNone(replies.local_reply(turn))


if __name__ == "__main__":
    unittest.main()
