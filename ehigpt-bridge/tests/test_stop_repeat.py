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

    def test_remove_timer_said_twice(self):
        for t in ("Alexa, rimuovi timer", "Alexa, rimuovi timer. Alexa, rimuovi timer"):
            self.assertEqual(call_name(t), "cancel_timers", t)

    def test_a_timer_with_a_repeated_word_is_untouched(self):
        self.assertEqual(call_name("imposta un timer di due minuti"), "start_timer")


if __name__ == "__main__":
    unittest.main()
