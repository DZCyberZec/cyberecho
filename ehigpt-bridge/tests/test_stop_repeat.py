import unittest
import intents

OFFERED = {"stop", "cancel_timers", "start_timer"}


def call_name(text):
    hit = intents.local_intent([{"role": "user", "content": text}], OFFERED)
    return hit and hit[0] == "call" and hit[1]["function"]["name"]


class StopRepeat(unittest.TestCase):
    def test_stop_said_twice_with_the_wake_word_inside(self):
        for t in ("Alexa, stop. Alexa, stop", "stop stop", "Alexa stop. Alexa stop.", "Alexa, stop"):
            self.assertEqual(call_name(t), "stop", t)

    # The same lists as CyberTick's RingCommandTest.kt, which stops a ring on them without asking here.
    def test_the_words_that_stop_a_ring(self):
        for t in ("Alexa stop", "Alex stop", "Alexa Alexa stop", "Alexa spegni timer", "Alexa spegni il timer", "Ferma timer", "Basta",
                  "Silenzio", "Stop stop", "Stop!", "Spegni il timer.", "STOP TIMER", "Stop, Alexa, stop", "Alexa, stop. Alexa, stop",
                  "Alexa, stop, stop, stop, stop", "Alessia, stop", "spegni la sveglia", "Alexa, ferma la sveglia"):
            self.assertEqual(call_name(t), "stop", t)
        for t in ("", "Alexa", "Alexa. Alexa", "non Alexa stop", "non dire Alexa stop", "non ho detto Alexa, stop", "non fermare il timer", "Alexa, non spegnere il timer", "stop musica",
                  "spegni luce", "ferma la lavatrice", "xa stop"):
            self.assertNotEqual(call_name(t), "stop", t)

    def test_every_spelling_of_the_wake_word(self):
        for w in intents._WAKE_NAMES.split("|"):
            self.assertEqual(call_name(f"{w.title()}, timer dieci minuti"), "start_timer", w)
            self.assertEqual(call_name(f"stop {w} stop"), "stop", w)
            self.assertTrue(intents._WAKE_ONLY.fullmatch(f"{w} {w}"), w)

    def test_remove_timer_said_twice(self):
        for t in ("Alexa, rimuovi timer", "Alexa, rimuovi timer. Alexa, rimuovi timer"):
            self.assertEqual(call_name(t), "cancel_timers", t)

    def test_a_timer_with_a_repeated_word_is_untouched(self):
        self.assertEqual(call_name("imposta un timer di due minuti"), "start_timer")


if __name__ == "__main__":
    unittest.main()
