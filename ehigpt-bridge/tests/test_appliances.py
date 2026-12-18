"""«Quanto manca alla lavatrice?» / «la lavatrice ha finito?»: answered from cucina-app's status.json (§12at), no model."""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import intents  # noqa: E402

NONE = dict(program=None, remaining_min=None, ends_at=None, started_at=None, done_at=None, duration_min=None, online=True, door=None,
            problem=None, updated_at="2026-11-13T15:00:00+01:00")
RUN = dict(NONE, id="washer", name="Lavatrice", state="running", remaining_min=72, ends_at="2026-11-13T16:12:00+01:00")
DONE = dict(NONE, id="dryer", name="Asciugatrice", state="done", done_at="2026-11-13T14:35:00+01:00", duration_min=100)


class ApplianceTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        patch = mock.patch.dict(os.environ, {"APPLIANCES_DIR": self.dir.name})
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.dir.cleanup)

    def write(self, washer, dryer, at=None):
        (Path(self.dir.name) / "status.json").write_text(json.dumps({"at": at or time.time(), "appliances": [washer, dryer], "events": []}))

    def ask(self, text):
        return intents.local_intent([{"role": "user", "content": text}], set())

    def test_running_and_done(self):
        self.write(RUN, DONE)
        for q in ("Quanto manca alla lavatrice?", "quanto tempo manca alla lavatrice", "a che punto è la lavatrice", "mi puoi dire quanto manca alla lavatrice per favore",
                  "Alexa, quando finisce la lavatrice?"):
            self.assertEqual(self.ask(q), ("say", "Alla lavatrice mancano 1 ora e 12 minuti, finisce alle 16:12."), q)
        for q in ("La lavatrice ha finito?", "è finita la lavatrice", "ha finito la lavatrice", "lavatrice finita"):
            self.assertEqual(self.ask(q), ("say", "No, la lavatrice è ancora in funzione: mancano 1 ora e 12 minuti, finisce alle 16:12."), q)
        for q in ("L'asciugatrice ha finito?", "è finita l'asciugatrice", "ha finito l'asciugatrice", "l asciugatrice ha finito"):
            self.assertEqual(self.ask(q), ("say", "Sì, l'asciugatrice ha finito alle 14:35."), q)
        self.assertEqual(self.ask("quanto manca all'asciugatrice"), ("say", "L'asciugatrice ha già finito alle 14:35."))

    def test_other_states(self):
        self.write(dict(RUN, state="paused", remaining_min=1, ends_at=None), dict(DONE, state="idle"))
        self.assertEqual(self.ask("quanto manca alla lavatrice")[1], "La lavatrice è in pausa: mancano 1 minuto.")
        self.assertEqual(self.ask("l'asciugatrice ha finito")[1], "L'asciugatrice non è in funzione e non risultano cicli recenti.")
        self.write(dict(RUN, remaining_min=0), dict(DONE, done_at="2026-11-12T23:30:00+01:00"))
        self.assertEqual(self.ask("quanto manca alla lavatrice")[1], "La lavatrice sta per finire.")
        self.assertEqual(self.ask("l'asciugatrice ha finito")[1], "Sì, l'asciugatrice ha finito ieri alle 23:30.")
        self.write(RUN, dict(DONE, state="offline"))
        self.assertEqual(self.ask("l'asciugatrice ha finito")[1], "Non riesco a leggere lo stato dell'asciugatrice.")
        self.write(dict(RUN, remaining_min=120), DONE)
        self.assertEqual(self.ask("quanto manca alla lavatrice")[1], "Alla lavatrice mancano 2 ore, finisce alle 16:12.")

    def test_scheduled(self):
        now = time.time()
        iso = lambda dt: time.strftime("%Y-%m-%dT%H:%M:%S+01:00", time.gmtime(dt + 3600))
        # the file's "today" is the date of updated_at; 5:01 tomorrow, in 7 h 38 min from now
        sched = dict(NONE, id="washer", name="Lavatrice", state="scheduled", starts_at=iso(now + 458 * 60), ends_at=iso(now + 628 * 60),
                     updated_at=iso(now), duration_min=170)
        self.write(sched, dict(DONE, state="idle"))
        a, b = iso(now + 458 * 60), iso(now + 628 * 60)
        day = lambda x, ref: "domani " if x[:10] > ref[:10] else ""
        parte = f"parte {day(a, iso(now))}alle {intents._hm(a)} (tra 7 ore e 38 minuti) e finisce verso le {intents._hm(b)}."
        for q in ("quando parte la lavatrice", "A che ora parte la lavatrice?", "la lavatrice quando parte", "tra quanto parte la lavatrice", "quando inizia la lavatrice"):
            self.assertEqual(self.ask(q), ("say", f"La lavatrice {parte}"), q)
        self.assertEqual(self.ask("quanto manca alla lavatrice")[1], f"Alla lavatrice mancano 7 ore e 38 minuti alla partenza: parte {day(a, iso(now))}alle {intents._hm(a)} e finisce verso le {intents._hm(b)}.")
        self.assertEqual(self.ask("la lavatrice ha finito?")[1], f"No, la lavatrice non è ancora partita: {parte}")
        self.assertEqual(self.ask("la lavatrice è programmata")[1], f"La lavatrice {parte}")
        # about to start
        self.write(dict(sched, starts_at=iso(now + 30)), DONE)
        self.assertEqual(self.ask("quanto manca alla lavatrice")[1], f"La lavatrice sta per partire e finisce verso le {intents._hm(b)}.")

    def test_start_in_other_states(self):
        self.write(RUN, DONE)
        self.assertEqual(self.ask("quando parte la lavatrice")[1], "La lavatrice è già partita: finisce alle 16:12.")
        self.assertEqual(self.ask("quando parte l'asciugatrice")[1], "L'asciugatrice ha già finito alle 14:35.")
        self.write(dict(RUN, state="idle"), dict(DONE, state="idle"))
        self.assertEqual(self.ask("quando parte la lavatrice")[1], "La lavatrice non ha una partenza programmata.")
        self.write(RUN, dict(DONE, state="offline"))
        self.assertEqual(self.ask("quando parte l'asciugatrice")[1], "Non riesco a leggere lo stato dell'asciugatrice.")
        self.assertEqual(self.ask("quanto manca alla lavatrice")[1], "Alla lavatrice mancano 1 ora e 12 minuti, finisce alle 16:12.")  # unchanged

    def test_stale_or_missing_file_says_so_never_the_model(self):
        self.write(RUN, DONE, at=time.time() - 600)
        self.assertEqual(self.ask("la lavatrice ha finito"), ("say", "Non riesco a leggere lo stato della lavatrice."))
        (Path(self.dir.name) / "status.json").unlink()
        self.assertEqual(self.ask("quanto manca all'asciugatrice"), ("say", "Non riesco a leggere lo stato dell'asciugatrice."))
        (Path(self.dir.name) / "status.json").write_text("{not json")
        self.assertEqual(self.ask("quanto manca alla lavatrice")[0], "say")

    def test_not_about_them(self):
        self.write(RUN, DONE)
        for q in ("quanto manca alla pasta", "la lavatrice è rotta", "come si usa la lavatrice", "quanto costa una lavatrice", "accendi la lavatrice",
                  "quanto manca a natale", "l'asciugatrice ha un filtro", "quando parte il treno", "quando parte la lavatrice di Marco"):
            self.assertIsNone(intents.appliance_ask(intents.clean(q)), q)


if __name__ == "__main__":
    unittest.main()
