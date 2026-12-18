import unittest
import intents
import search


class Review2(unittest.TestCase):
    def test_closing_filler_keeps_the_timer(self):
        for t in ("Imposta un timer di 5 minuti. Ok?", "Dieci minuti. Grazie.", "Metti un timer di 5 minuti. Va bene, grazie."):
            self.assertIsNotNone(intents._loose_timer(t, [], {"start_timer"}), t)

    def test_retraction_still_stops_it(self):
        self.assertIsNone(intents._loose_timer("Imposta un timer di dieci minuti. No, lascia stare.", [], {"start_timer"}))

    def test_news_about_nato_is_searched_history_is_not(self):
        for t in ("ultime notizie sulla Nato", "ultime notizie, chi è morto oggi", "ultime scoperte su Marte"):
            self.assertTrue(search.wanted(t), t)
        for t in ("Quando è stata fondata Roma?", "Quando è nato Sinner?", "chi ha inventato la radio"):
            self.assertFalse(search.wanted(t), t)

    def test_names_that_look_like_the_wake_word_stay_in_the_query(self):
        self.assertEqual(search.query("Alex Zanardi ultime notizie"), "Alex Zanardi ultime notizie")
        self.assertEqual(search.query("Alexa, ultime notizie"), "ultime notizie")
        self.assertEqual(search.query("Alessa, che tempo fa"), "che tempo fa")

    def test_polite_shopping_dictation(self):
        for t in ("vorrei del latte", "mettimi il pane", "voglio le uova"):
            self.assertEqual(intents._dictation_turn(t)[0], "call", t)


if __name__ == "__main__":
    unittest.main()
