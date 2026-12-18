"""The bridge's own web search (search.py): which questions it searches, the query, the result text, a dead server."""

import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import search  # noqa: E402

# Questions whose answer changes: searched before the model is asked.
FRESH = ["la nazionale gioca stasera?", "Alexa, la nazionale gioca stasera?", "a che ora chiude oggi l'Ipercoop di Senigallia?",
         "chi ha vinto ieri sera la partita dell'Inter?", "quando gioca la Juve?", "stasera c'è la partita?",
         "a che ora apre la farmacia domani?", "è aperto il supermercato oggi?", "che orari fa la posta sabato?",
         "ultime notizie", "dimmi le notizie di oggi", "prezzo della benzina oggi", "quanto costa il bitcoin?",
         "cosa danno stasera in tv?", "che film ci sono al cinema questo fine settimana?", "com'è finita la partita ieri?",
         "chi ha vinto l'ultimo gran premio?", "c'è sciopero dei treni domani?", "a che ora inizia la partita del Milan?",
         "classifica della serie A", "cosa è successo oggi in Italia?", "ci sono eventi a Senigallia questo weekend?"]
# Answered from memory, by the house or by the weather tools: never searched.
KNOWN = ["in che anno è morto Fausto Coppi?", "chi ha scritto la Divina Commedia?", "chi ha inventato la pizza margherita?",
         "chi ha vinto i mondiali del 2006?", "chi ha vinto Sanremo nel 1990?", "come si fa il ragù?",
         "quanto tempo cuoce la pasta?", "stasera cosa preparo per cena?", "oggi cosa cucino?", "che ore sono?",
         "che tempo fa domani a Roma?", "domani piove?", "piove stasera a Milano?", "quanti gradi ci sono fuori oggi?",
         "metti un timer per la partita", "accendi la luce stasera", "che film mi consigli?", "come si apre una cozza?",
         "come si chiude un barattolo?", "quanto costa un chilo di farina?", "che giorno è oggi?",
         "quando è nato Leonardo da Vinci?", "chi era Napoleone?", "ricordami domani di comprare il latte",
         "domani sveglia alle 7", "qual è la capitale dell'Australia?",
         "Quando è stata fondata Roma?", "Quando è nato Sinner?", "Accendi la tv adesso"]


class WantedTest(unittest.TestCase):
    def test_corpus(self):
        self.assertEqual([q for q in FRESH if not search.wanted(q)], [])
        self.assertEqual([q for q in KNOWN if search.wanted(q)], [])

    def test_query_adds_the_place_only_for_local_things(self):
        self.assertEqual(search.query("Alexa, a che ora chiude oggi l'Ipercoop?", "Senigallia"), "a che ora chiude oggi l'Ipercoop? Senigallia")
        self.assertEqual(search.query("a che ora chiude l'Ipercoop di Senigallia?", "Senigallia"), "a che ora chiude l'Ipercoop di Senigallia?")
        self.assertEqual(search.query("la nazionale gioca stasera?", "Senigallia"), "la nazionale gioca stasera?")
        self.assertEqual(search.query("è aperto il museo oggi?", ""), "è aperto il museo oggi?")


class FormatTest(unittest.TestCase):
    def test_like_the_devices_web_search(self):
        r = {"answers": [{"answer": "  42  "}, "old style", "third"], "infoboxes": [{"infobox": "Italia", "content": "Nazionale " * 60}],
             "results": [{"title": f"T{i}", "url": f"https://www.site{i}.it/a/b?c", "content": "x " * 150} for i in range(7)]}
        lines = search.format_results(r).split("\n")
        self.assertEqual(lines[:2], ["answer: 42", "answer: old style"])
        self.assertTrue(lines[2].startswith("about Italia: Nazionale") and lines[2].endswith(" ...") and len(lines[2]) < 330)
        self.assertEqual(len(lines), 8)  # 2 answers, 1 infobox, 5 results
        self.assertTrue(lines[3].startswith("1. T0 <site0.it> x x") and lines[3].endswith(" ..."))
        self.assertEqual(search.format_results({"results": []}), "no results")


class RunTest(unittest.TestCase):
    def serve(self, status, body, seen):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append(self.path)
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}"

    def test_results_or_none(self):
        seen = []
        url = self.serve(200, json.dumps({"results": [{"title": "Calendario", "url": "https://figc.it/x", "content": "alle 20:45"}]}).encode(), seen)
        with mock.patch.object(search, "SEARCH_URL", url + "/"):
            self.assertEqual(search.run("gioca l'Italia stasera"), "1. Calendario <figc.it> alle 20:45")
        self.assertEqual(seen, ["/search?format=json&language=it&q=gioca+l%27Italia+stasera"])
        for status, body in ((403, b"no"), (200, b"<html>"), (200, b"[]")):
            with mock.patch.object(search, "SEARCH_URL", self.serve(status, body, [])):
                self.assertIsNone(search.run("x"), (status, body))
        with mock.patch.object(search, "SEARCH_URL", "http://127.0.0.1:9"):  # nothing listens
            self.assertIsNone(search.run("x"))
        with mock.patch.object(search, "SEARCH_URL", ""):
            self.assertIsNone(search.run("x"))

    def test_the_same_question_within_10_min_is_searched_once(self):
        seen, empty = [], []
        url = self.serve(200, json.dumps({"results": [{"title": "T", "url": "https://a.it", "content": "c"}]}).encode(), seen)
        none = self.serve(200, b'{"results": [], "unresponsive_engines": [["brave", "troppe richieste"]]}', empty)
        with mock.patch.object(search, "SEARCH_URL", url), mock.patch.object(search, "_cache", {}), \
                mock.patch.object(search.time, "monotonic", side_effect=[0, 300, 599, 600, 1000]):
            for _ in range(4):
                self.assertEqual(search.run("chi gioca stasera"), "1. T <a.it> c")
            search.run("altra domanda")
            self.assertEqual(len(seen), 3)  # at 0, at 600 (expired) and the other question; 300 and 599 from the cache
            with mock.patch.object(search, "SEARCH_URL", none), mock.patch.object(search.time, "monotonic", return_value=0):
                self.assertEqual([search.run("chi gioca stasera") for _ in range(2)], ["no results"] * 2)
            self.assertEqual(len(empty), 2)  # no results (engines blocked) is not kept


if __name__ == "__main__":
    unittest.main()
