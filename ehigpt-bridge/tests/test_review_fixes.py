"""Defects found in review (3 dec): each pinned by a test. Helpers come from test_intents (its TestCases are not rerun here)."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import homeassistant  # noqa: E402
import intents  # noqa: E402
import test_intents as ti  # noqa: E402
import test_spesa as ts  # noqa: E402


class ReviewFixesTest(unittest.TestCase):
    def test_yes_after_a_light_command_does_not_call_home_assistant_again(self):
        history = [{"role": "user", "content": "spegni la luce cucina"}, {"role": "assistant", "content": "Luce cucina spenta."}]
        with mock.patch.object(intents.homeassistant, "config", return_value=("http://x", "t")), \
                mock.patch.object(intents.homeassistant, "comanda", return_value=("ok", "Luce cucina spenta.")) as comanda:
            self.assertIsNone(ti.ask("ok", history=history))
        comanda.assert_not_called()

    def test_loose_timer_looks_at_the_last_sentence_only(self):
        self.assertIsNone(ti.ask("Imposta un timer di dieci minuti. No, lascia stare."))
        self.assertEqual(ti.call("Metti dieci minuti. Anzi no, quindici minuti."), ("start_timer", {"seconds": 900, "label": ""}))
        self.assertEqual(ti.call("ora 2.5 minuti"), ("start_timer", {"seconds": 150, "label": ""}))

    def test_stop_a_timer_that_is_not_ringing_is_not_an_ok(self):
        ok = "stopped anything playing"
        self.assertIsNone(ti.reply("stop", {}, ok, asked="ferma il timer"))
        self.assertIsNone(ti.reply("stop", {}, ok, asked="Spegni la sveglia"))
        self.assertEqual(ti.reply("stop", {}, ok, asked="basta"), "Ok.")
        for ringing in ("nothing was stopped: the timer or alarm is still ringing", "one ring ended, but another timer or alarm is still ringing"):
            self.assertIsNone(ti.reply("stop", {}, ringing, asked="basta così"))  # CyberTick 3064: the model says it, never "Ok."
        self.assertEqual(ti.reply("stop", {}, "stopped the ringing timer", asked="ferma il timer"), "Ok.")

    def test_grocery_fix_is_for_the_shopping_list_only(self):
        self.assertEqual(ti.call("aggiungi ritirare la posta alla lista delle cose da fare"),
                         ("add_todo", {"item": "ritirare la posta", "list": "cose da fare"}))
        raw = json.dumps({"item": "ritirare la posta", "list": "cose da fare"})
        self.assertEqual(intents.fix_call_args("add_todo", raw), raw)
        self.assertEqual(json.loads(intents.fix_call_args("add_todo", json.dumps({"item": "watte", "list": "spesa"})))["item"], "latte")

    def test_dictation_refuses_commands_and_questions(self):
        for text in ("accendi la luce", "che ore sono?", "spegni tutto"):
            self.assertEqual(ti.ask(text, ts.OFFERED, system=ts.DICTATING), ("say", "Non ho capito, ripeti?"), text)
        self.assertEqual(ts.call("niente", ts.DICTATING), ("shopping_dictation", {"on": False}))

    def test_wake_word_variants(self):
        for wake in ("alexa", "alex", "alessa", "alexia", "alexi"):
            self.assertEqual(ti.call(f"{wake} metti un timer di 3 minuti"), ("start_timer", {"seconds": 180, "label": ""}), wake)

    def test_missing_commands(self):
        self.assertEqual(ti.call("aggiungi pagare la bolletta alle cose da fare"),
                         ("add_todo", {"item": "pagare la bolletta", "list": "cose da fare"}))
        self.assertEqual(ti.call("alza")[0], "set_volume")
        self.assertEqual(ti.call("abbassa")[0], "set_volume")
        for text in ("dimmi l'ora", "mi dici l'ora"):
            self.assertIsNotNone(ti.ask(text), text)
        for text in ("piove a dirotto", "che tempo fa in montagna", "metti la musica alla radio"):
            hit = ti.ask(text)  # no weather or radio call: the model answers
            self.assertTrue(hit is None or hit[0] != "call" or hit[1]["function"]["name"] not in ("weather_elsewhere", "play_radio"), text)


class HADownCacheTest(unittest.TestCase):
    def test_a_failed_fetch_is_remembered_for_a_few_seconds(self):
        homeassistant._down[0] = float("-inf")
        homeassistant._cache.clear()
        self.addCleanup(homeassistant._cache.clear)
        self.addCleanup(homeassistant._down.__setitem__, 0, float("-inf"))
        with mock.patch.object(homeassistant, "_call", return_value=None) as c:
            self.assertEqual(homeassistant.entities(), [])
            self.assertEqual(homeassistant.entities(), [])
        self.assertEqual(c.call_count, 1)


if __name__ == "__main__":
    unittest.main()
