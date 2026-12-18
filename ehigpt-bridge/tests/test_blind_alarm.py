import unittest
import bridge


def choice(*names):
    calls = [{"id": str(i), "type": "function", "function": {"name": n, "arguments": "{}"}} for i, n in enumerate(names)]
    return {"message": {"role": "assistant", "content": "", "tool_calls": calls}, "finish_reason": "tool_calls"}


class BlindAlarm(unittest.TestCase):
    def test_misheard_sentence_sets_no_alarm(self):
        c = choice("set_alarm")
        bridge._drop_blind_alarm(c, "ci voglio un'occhiana")
        self.assertNotIn("tool_calls", c["message"])
        self.assertEqual((c["message"]["content"], c["finish_reason"]), ("Non ho capito.", "stop"))

    def test_other_tools_stay(self):
        c = choice("set_alarm", "start_timer")
        bridge._drop_blind_alarm(c, "boh")
        self.assertEqual([x["function"]["name"] for x in c["message"]["tool_calls"]], ["start_timer"])

    def test_alarm_word_keeps_alarm(self):
        for t in ("metti la sveglia alle sei", "svegliami alle 7", "imposta un allarme"):
            c = choice("set_alarm")
            bridge._drop_blind_alarm(c, t)
            self.assertEqual(len(c["message"]["tool_calls"]), 1)

    def test_model_text_never_confirms_a_dropped_alarm(self):
        c = choice("set_alarm")
        c["message"]["content"] = "Imposto la sveglia alle 6:30."
        bridge._drop_blind_alarm(c, "boh")
        self.assertEqual(c["message"]["content"], "Non ho capito.")


if __name__ == "__main__":
    unittest.main()
