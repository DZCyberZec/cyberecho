"""Recipe asks as Parakeet writes them (12 nov: "come si fa la carbonara" heard "cosa si fa a carbonara"): 30+ that must open
show_recipe with the dish, 30+ that must not (they stay with the model or another local intent). Home Assistant is the corpus
fake: nothing is sent. The cookbook is the user's real three titles (RECIPES_DIR is not read here)."""

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import homeassistant  # noqa: E402
import intents  # noqa: E402
import test_corpus as tc  # noqa: E402

COOKBOOK = frozenset(intents._stem(w) for w in ("spaghetti", "carbonara", "ragù", "bolognese", "cheesecake", "fredda"))

YES = [
    ("cosa si fa a carbonara", "carbonara"), ("come si fa la carbonara", "carbonara"), ("con si fa la carbonara", "carbonara"),
    ("cosa si fa la carbonara", "carbonara"), ("cosa si fa alla carbonara", "carbonara"), ("come si fa a carbonara", "carbonara"),
    ("cosa si fa al tiramisù", "tiramisù"), ("cosa si fa il ragù", "ragù"), ("con si fa il ragù", "ragù"),
    ("come si fa a fare la carbonara", "carbonara"), ("come si fa a fare il tiramisù", "tiramisù"), ("come si fa il tiramisù", "tiramisù"),
    ("come faccio la pizza", "pizza"), ("come faccio il tiramisù", "tiramisù"), ("cosa faccio la pizza", "pizza"),
    ("ricetta della carbonara", "carbonara"), ("ricetta di pasta e fagioli", "pasta e fagioli"), ("la ricetta delle lasagne", "lasagne"),
    ("ricetta carbonara", "carbonara"), ("ricetta per fare il tiramisù", "tiramisù"), ("dammi la ricetta del ragù", "ragù"),
    ("come si cucina il pollo", "pollo"), ("come si prepara il tiramisù", "tiramisù"), ("come si prepara la pizza", "pizza"),
    ("come si cucinano le melanzane", "melanzane"), ("mi dici come si fa il ragù", "ragù"), ("mi dici cosa si fa la pizza", "pizza"),
    ("sai come si fa la parmigiana", "parmigiana"), ("come si fanno le lasagne", "lasagne"), ("come si fanno gli gnocchi", "gnocchi"),
    ("come fare il tiramisù", "tiramisù"), ("come preparare la carbonara", "carbonara"), ("come cucinare il pollo", "pollo"),
    ("come preparo le lasagne", "lasagne"), ("come cucino il salmone", "salmone"), ("cosa si fa a cheesecake", "cheesecake"),
    ("come si fa la cheesecake", "cheesecake"), ("cosa si fa a spaghetti alla carbonara", "spaghetti alla carbonara"),
    ("come si fa il ragù alla bolognese", "ragù alla bolognese"), ("con si fa a fare la torta di mele", "torta di mele"),
    ("insegnami a fare la pizza", "pizza"), ("come si fa la pasta alla norma per 4 persone", "pasta alla norma"),
    ("come si fa la carbonera", "carbonera"),  # one letter off: still the cookbook's carbonara
]
NO = [
    "come si fa a spegnere le luci", "cosa si fa a Senigallia stasera", "come si fa il nodo alla cravatta", "come si fa a mettere un timer",
    "cosa si fa a Senigallia", "cosa si fa a Natale", "cosa si fa a Pasqua", "cosa si fa a Ferragosto", "cosa si fa a pranzo",
    "cosa si fa domani sera", "cosa si fa questo weekend", "cosa si fa in città", "cosa si fa con i bambini", "cosa faccio stasera",
    "cosa faccio oggi", "cosa faccio a Roma", "con si fa a Milano", "come si fa a spegnere la televisione", "come si fa a cambiare la password",
    "come si fa a impostare la sveglia", "come si fa il bucato", "come si fa a fare la spesa", "come si fa a fare i soldi",
    "come faccio ad andare a Roma", "come faccio a spegnere il forno", "come faccio a pulire il forno", "come fare la raccolta differenziata",
    "come fare un video", "come si fa a caricare il telefono", "come si fa un video", "come preparo la valigia",
    "come si prepara un esame", "come si fa il cambio dell'olio", "come si fa a spegnere il wifi", "come si fa a collegarsi al wifi",
    "ricetta medica", "ricetta del medico", "come si fa il timer della lavatrice", "cosa si fa a pasquetta", "come si fa a fare il bagno",
    "cosa si fa quando piove", "come si fa a sapere che ore sono", "mostra la ricetta", "come si fa",
    "come fare a dimagrire", "come si fa a imparare l'inglese", "chi ha scritto la divina commedia", "che tempo fa a Senigallia",
]


def route(text):
    home = tc.FakeHome()
    with mock.patch.object(homeassistant, "config", return_value=("http://ha", "t")), \
            mock.patch.object(homeassistant, "_call", home), mock.patch.object(intents, "_cookbook", return_value=COOKBOOK):
        got = tc.route(text, home)
        assert not home.calls, text  # a recipe ask never touches the house
        return got


class RecipeSttTest(unittest.TestCase):
    def test_corpus_size(self):
        self.assertGreaterEqual(len(YES), 30)
        self.assertGreaterEqual(len(NO), 30)

    def test_recipes_open_the_page(self):
        for text, dish in YES:
            self.assertEqual(route(text), ("call", "show_recipe", {"name": dish}), text)

    def test_other_questions_do_not(self):
        for text in NO:
            got = route(text)
            self.assertFalse(got is not None and got[0] == "call" and got[1] == "show_recipe", f"{text!r} -> {got}")

    def test_the_lexicon_alone_is_enough_without_a_cookbook(self):
        with mock.patch.object(intents, "_cookbook", return_value=frozenset()):
            self.assertEqual(intents.recipe_ask("cosa si fa a carbonara")[0], "carbonara")
            self.assertIsNone(intents.recipe_ask("cosa si fa a senigallia stasera"))

    def test_the_answer_names_the_dish_with_its_article(self):
        with mock.patch.object(intents, "_cookbook", return_value=COOKBOOK):
            self.assertEqual(intents.recipe_ask("cosa si fa alla carbonara"), ("carbonara", "della carbonara"))
            self.assertEqual(intents.recipe_ask("come si fa il ragù"), ("ragù", "del ragù"))


if __name__ == "__main__":
    unittest.main()
