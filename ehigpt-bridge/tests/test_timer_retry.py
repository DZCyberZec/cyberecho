import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import intents

SAID = {"role": "assistant", "content": "Non ho capito."}


def route(text, *before):
    return intents.local_intent([*before, {"role": "user", "content": text}], {"start_timer"})


class TimerRetry(unittest.TestCase):
    def test_garbled_timer_also_after_a_reply(self):
        for text in ("hai posta timer quattro minuti", "imposta Camer quattro minuti",
                     "mi passa un timer di quattro minuti", "un post un timer di quattro minuti"):
            for hit in (route(text), route(text, SAID)):
                self.assertEqual(hit[1]["function"]["name"], "start_timer", text)

    def test_duration_alone_after_a_reply_starts_nothing(self):
        self.assertIsNone(route("quindici minuti", SAID))


class TimerWordIsEnough(unittest.TestCase):
    def test_timer_and_duration_in_any_sentence(self):
        for text in ("allora timer di quattro minuti dai su", "senti vorrei un timer quattro minuti", "quattro minuti timer"):
            self.assertEqual(route(text)[1]["function"]["name"], "start_timer", text)

    def test_timer_alone_asks_then_takes_the_duration(self):
        for text in ("timer", "imposta un timer", "metti timer"):
            self.assertEqual(route(text), ("say", intents.TIMER_ASK), text)
        asked = {"role": "assistant", "content": intents.TIMER_ASK}
        self.assertEqual(route("quattro minuti", asked)[1]["function"]["name"], "start_timer")

    def test_other_timer_sentences_start_nothing(self):
        for text in ("quanto manca al timer di quattro minuti", "non mettere il timer di quattro minuti",
                     "togli un minuto al timer", "il timer del forno è rotto"):
            hit = route(text)
            self.assertFalse(hit and hit[0] == "call", text)



class PastaHeardAsImposta(unittest.TestCase):
    def test_garbled_verb_pasta(self):  # 10 dec 19:11 clip, re-heard as "in pasta un timer di 9 minuti"
        self.assertEqual(route("in pasta un timer di 9 minuti")[1]["function"]["name"], "start_timer")

    def test_real_pasta_talk_stays_out(self):
        for t in ("ho messo la pasta timer 9 minuti", "quanto cuoce la pasta 9 minuti", "scola la pasta fra 9 minuti"):
            self.assertIsNone(route(t), t)


class ReviewFixes(unittest.TestCase):
    def test_one_word_after_the_question(self):
        asked = {"role": "assistant", "content": intents.TIMER_ASK}
        for text, secs in (("dieci", 600), ("10", 600), ("venti", 1200), ("mezzo", 30), ("mezzo minuto", 30)):
            hit = route(text, asked)
            self.assertEqual(hit[1]["function"]["name"], "start_timer", text)
            self.assertIn(f'"seconds": {secs}', hit[1]["function"]["arguments"], text)
        self.assertIsNone(route("dieci", SAID))
        self.assertIsNone(route("dieci"))

    def test_cancel_singular_has_no_all(self):
        def args(text):
            return intents.local_intent([{"role": "user", "content": text}], {"cancel_timers"})[1]["function"]["arguments"]
        self.assertEqual(args("annulla il timer"), '{"label": ""}')
        self.assertEqual(args("annulla i timer"), '{"label": "", "all": true}')
        self.assertEqual(args("cancella tutti i timer"), '{"label": "", "all": true}')

    def test_durations(self):
        for text, secs in (("un'ora e venti", 4800), ("1 ora e 30", 5400), ("un minuto e trenta", 90),
                           ("tre quarti d'ora", 2700), ("un minuto e mezzo", 90), ("2 minuti e 30 secondi", 150)):
            self.assertEqual(intents._duration(text), secs, text)
        self.assertIsNone(intents._duration("ho messo la pasta timer 9 minuti"))
        self.assertIsNone(route("ho messo la pasta timer 9 minuti"))

    def test_list_and_cancel_by_duration(self):
        def name(text):
            return intents.local_intent([{"role": "user", "content": text}], {"cancel_timers", "list_timers"})[1]["function"]["name"]
        for text in ("quali sono i timer", "dimmi i timer", "elenca i timer", "annulla il timer di 10 minuti", "cancella il timer da 5 minuti"):
            self.assertEqual(name(text), "list_timers", text)


class WhichTimerReply(unittest.TestCase):
    def test_app_3053_question_is_spoken_in_italian(self):
        import replies
        r = 'which timer? there are: "pasta"; "sugo"; one with no label; ask which one, nothing was canceled'
        msgs = [{"role": "user", "content": "annulla il timer"},
                {"role": "assistant", "tool_calls": [{"id": "1", "type": "function",
                 "function": {"name": "cancel_timers", "arguments": '{"label": ""}'}}]},
                {"role": "tool", "tool_call_id": "1", "content": r}]
        self.assertEqual(replies.local_reply(msgs), "Quale timer? Hai: pasta, sugo, senza nome. Di' annulla il timer e il nome.")

if __name__ == "__main__":
    unittest.main()
