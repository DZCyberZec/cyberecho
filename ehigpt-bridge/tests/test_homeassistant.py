"""Home Assistant lights: name matching, the fast path without the model, the model's own-tool loop,
HA down or slow, and the feature off. HA and OpenAI are fakes on 127.0.0.1."""

import http.client
import json
import os
import socket
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import auth  # noqa: E402
import bridge  # noqa: E402
import homeassistant as ha  # noqa: E402
import intents  # noqa: E402
import test_bridge as tb  # noqa: E402  (helpers only: importing its TestCases here would run them twice)


def state(entity_id, name, on=False, brightness=None):
    attrs = {"friendly_name": name} | ({"brightness": brightness} if brightness is not None else {})
    return {"entity_id": entity_id, "state": "on" if on else "off", "attributes": attrs}


HOUSE = [state("light.cucina", "Luce Cucina", on=True, brightness=255),
         state("light.soggiorno", "Soggiorno", on=True, brightness=128),
         state("light.camera", "Lampadina Camera"),
         state("switch.lampada_soggiorno", "Lampada del soggiorno"),
         state("switch.frigo", "Presa frigo cucina", on=True),
         state("sensor.temperatura", "Temperatura"),
         # The Echo itself, through ESPHome: never one of the house's lights (HA_EXCLUDE's default).
         state("light.kitchen_cucina_screen", "Cucina Screen", on=True, brightness=200),
         state("switch.kitchen_cucina_mute", "Kitchen Cucina Mute"), state("switch.cucina_relay", "Cucina relay")]


class FakeHA:
    """GET /api/states and POST /api/services/<domain>/<service>, recording what reached it."""

    def __init__(self, states=HOUSE):
        self.states, self.calls, self.auth, self.delay, self.post_status, self.hidden = states, [], [], 0, 200, []
        fake = self

        class H(BaseHTTPRequestHandler):
            def reply(self, status, obj):
                time.sleep(fake.delay)
                data = json.dumps(obj).encode()
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass  # the bridge gave up first

            def do_GET(self):
                fake.auth.append(self.headers.get("Authorization"))
                self.reply(200, fake.states) if self.path == "/api/states" else self.reply(404, {})

            def do_POST(self):
                if self.path == "/api/template":  # the hidden-entities list: not a command
                    self.rfile.read(int(self.headers["Content-Length"]))
                    return self.reply(200, fake.hidden)
                fake.auth.append(self.headers.get("Authorization"))
                fake.calls.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                self.reply(fake.post_status, [])

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class HATest(unittest.TestCase):
    """A fake HA wired in through HA_URL and HA_TOKEN_FILE, as the bridge will run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ha = FakeHA()
        self.addCleanup(self.ha.close)
        tok = Path(self.tmp.name) / "ha_token"
        tok.write_text("HATOKEN\n")
        p = mock.patch.dict(os.environ, {"HA_URL": self.ha.url, "HA_TOKEN_FILE": str(tok)})
        p.start()
        self.addCleanup(p.stop)
        ha._cache.clear()
        self.addCleanup(ha._cache.clear)
        ha._down[0] = float("-inf")  # a failed fetch is remembered (DOWN_SECONDS): not from one test to the next
        self.addCleanup(ha._down.__setitem__, 0, float("-inf"))


class FindTest(HATest):
    def names(self, spoken):
        found, every = ha.find(spoken)
        return sorted(e["id"] for e in found), every

    def test_names_as_spoken(self):
        self.assertEqual(self.names("cucina"), (["light.cucina"], False))  # exact beats "Presa frigo cucina"
        self.assertEqual(self.names("la luce della cucina"), (["light.cucina"], False))
        self.assertEqual(self.names("Lampadina della camera"), (["light.camera"], False))
        self.assertEqual(self.names("frigo"), (["switch.frigo"], False))
        self.assertEqual(self.names("bagno"), ([], False))

    def test_all_means_lights_only(self):
        self.assertEqual(self.names("tutte le luci"), (["light.camera", "light.cucina", "light.soggiorno"], True))
        self.assertEqual(self.names("tutte le luci della cucina"), (["light.cucina"], True))  # not the fridge
        self.assertEqual(self.names("tutto"), (["light.camera", "light.cucina", "light.soggiorno"], True))

    def test_ambiguous(self):
        # "Soggiorno" (light) and "Lampada del soggiorno" (plug) both normalize to "soggiorno": two exact matches.
        self.assertEqual(self.names("lampada del soggiorno"), (["light.soggiorno", "switch.lampada_soggiorno"], False))
        self.assertEqual(ha.comanda("soggiorno", True)[0], "many")
        self.assertEqual(self.names("la luce")[0], ["light.camera", "light.cucina", "light.soggiorno"])
        self.assertEqual(self.ha.calls, [])

    def test_the_echos_own_entities_are_never_house_lights(self):
        ids = [x["id"] for x in ha.entities()]
        self.assertFalse([i for i in ids if "kitchen_cucina" in i or i.startswith("switch.cucina_")], ids)
        self.assertEqual(self.names("cucina"), (["light.cucina"], False))
        self.assertNotIn("light.kitchen_cucina_screen", self.names("tutte le luci")[0])
        self.assertEqual(self.names("screen"), ([], False))

    def test_exclusions_from_the_environment_replace_the_default(self):
        with mock.patch.dict(os.environ, {"HA_EXCLUDE": "light.camera, switch.fri*"}):
            ids = {x["id"] for x in ha.entities()}
        self.assertNotIn("light.camera", ids)
        self.assertNotIn("switch.frigo", ids)
        self.assertIn("light.kitchen_cucina_screen", ids)

    def test_names_from_the_environment_group_linked_lights(self):
        # Three lights Smart Life switches together: one "Camera" (cucina), the rest hidden; the light HA calls
        # "camera" renamed so that "camera" means the group only.
        env = {"HA_NAMES": "light.cucina = Camera, light.camera=Camera canale 1,bad,=x", "HA_EXCLUDE": ha.EXCLUDE + ",light.soggiorno"}
        with mock.patch.dict(os.environ, env):
            self.assertEqual(self.names("la camera"), (["light.cucina"], False))
            self.assertEqual(self.names("camera canale 1"), (["light.camera"], False))
            self.assertEqual(self.names("cucina"), (["switch.frigo"], False))  # renamed: its old words are gone
            self.assertNotIn("light.soggiorno", self.names("tutte le luci")[0])
            self.assertEqual({x["name"] for x in ha.entities() if x["id"].startswith("light.")}, {"Camera", "Camera canale 1"})
        self.assertEqual(self.ha.calls, [])

    # The house as it is (12 nov): names as the Echo's app shows them, Camera also answering to the kids' rooms.
    ROOMS = [state("light.anticamera", "Camera anticamera"), state("light.camera_sx", "Camera Sx"),
             state("light.cameretta", "Cameretta"), state("light.cucina", "Cucina"), state("light.scala", "scala"),
             state("switch.presa_sopra_scale_channel_2_interruttore", "Presa sopra scale 2"),
             state("switch.presa_sala_2_channel_2_interruttore", "Presa sala 2 due"),
             state("switch.frigo", "Presa frigo cucina")]
    ROOMS_ENV = {"HA_NAMES": "light.anticamera=Camera|Camera Dany|Camera Vale,"
                             "switch.presa_sopra_scale_channel_2_interruttore=Presa scale 2,"
                             "switch.presa_sala_2_channel_2_interruttore=Presa sala 2"}

    def rooms(self):
        self.ha.states = self.ROOMS
        p = mock.patch.dict(os.environ, self.ROOMS_ENV)
        p.start()
        self.addCleanup(p.stop)

    def test_all_the_lights_of_the_house(self):
        self.rooms()
        every = self.names("tutte le luci")
        self.assertEqual(len(every[0]), 5)  # lights only: no plug
        for said in ("tutte le luci di casa", "tutte le luci in casa", "tutte le luci della casa", "le luci di casa",
                     "tutte le luci di tutta casa"):
            self.assertEqual(self.names(said), (every[0], True), said)
        self.assertEqual(self.names("la luce di casa"), ([], False))  # one light "di casa": nothing by that name
        self.assertEqual(self.ha.calls, [])

    def test_a_light_phrase_never_takes_a_plug_by_a_partial_match(self):
        self.rooms()
        for said in ("la luce di sopra", "luce sopra", "sopra", "la luce di là", "la luce frigo cucina", "luce sala"):
            self.assertEqual(self.names(said), ([], False), said)
        self.assertEqual(self.names("frigo"), (["switch.frigo"], False))  # no "luce": a plug is fine
        self.assertEqual(self.names("la luce della scala"), (["light.scala"], False))

    def test_plugs_answer_to_the_names_the_app_shows(self):
        self.rooms()
        self.assertEqual({x["name"] for x in ha.entities() if x["id"].startswith("switch.presa")}, {"Presa scale 2", "Presa sala 2"})
        for said in ("presa scale 2", "presa scale", "la presa delle scale"):
            self.assertEqual(self.names(said), (["switch.presa_sopra_scale_channel_2_interruttore"], False), said)
        self.assertEqual(self.names("presa sala 2"), (["switch.presa_sala_2_channel_2_interruttore"], False))
        # the old bridge name was the hidden channel's too: it must not reach this one any more
        self.assertEqual(self.names("presa sopra scale"), ([], False))
        self.assertEqual(self.names("presa sopra scale 2"), ([], False))

    def test_all_the_lights_of_the_camera_are_its_real_lights(self):
        # Camera Sx is a real light (unavailable for now) of the Camera: "tutte" gets both, "la camera" only Camera.
        self.rooms()
        self.assertEqual(self.names("tutte le luci della camera"), (["light.anticamera", "light.camera_sx"], True))
        self.assertEqual(self.names("la camera"), (["light.anticamera"], False))
        self.assertEqual(self.names("camera sx"), (["light.camera_sx"], False))
        self.assertEqual(self.names("tutte le luci della cameretta"), (["light.cameretta"], True))

    def test_the_kids_rooms_are_the_camera_light(self):
        self.rooms()
        for said in ("la luce della camera di Vale", "la luce della camera di Dany", "camera di Dany", "camera vale"):
            self.assertEqual(self.names(said), (["light.anticamera"], False), said)
        self.assertEqual(self.names("camera dei bambini"), ([], False))

    def test_hidden_entities_are_not_offered(self):
        self.ha.hidden = ["light.camera"]
        self.assertNotIn("light.camera", [x["id"] for x in ha.entities()])

    def test_states_cached_and_parsed(self):
        ha.entities()
        e = {x["id"]: x for x in ha.entities()}
        self.assertEqual(len(self.ha.auth), 1)  # second list from the cache
        self.assertEqual(self.ha.auth[0], "Bearer HATOKEN")
        self.assertEqual((e["light.soggiorno"]["brightness"], e["light.camera"]["brightness"]), (50, None))
        self.assertNotIn("sensor.temperatura", e)

    def test_switch_by_domain_with_brightness(self):
        self.assertTrue(ha.switch(["light.cucina", "switch.frigo"], True, 40))
        self.assertEqual(self.ha.calls, [
            ("/api/services/light/turn_on", {"entity_id": ["light.cucina"], "brightness_pct": 40}),
            ("/api/services/switch/turn_on", {"entity_id": ["switch.frigo"]})])
        self.assertFalse(ha.switch(["lock.porta"], False))
        self.assertEqual(len(self.ha.calls), 2)


REAL_HOUSE = [state(f"light.{n.lower().replace(' ', '_')}", raw) for n, raw in (
    ("cucina", "Channel 1 cucina"), ("giardino", "Channel 2 giardino"), ("cucina interna", "Channel 1 cucina interna"),
    ("cucina interna 2", "Channel 2 cucina interna 2"), ("sala", "sala"), ("tavolo", "tavolo"),
    ("soggiorno", "soggiorno"), ("faretti", "faretti"), ("camera", "camera"), ("anticamera", "anticamera"),
    ("cameretta", "cameretta"), ("camera dany", "Camera Dany camera Dany"), ("camera vale", "Camera vale camera Vale"),
    ("ospiti", "Ospiti Interruttore"), ("camera sx", "Camera Sx"))] + [
    state(f"switch.{n.replace(' ', '_')}", n) for n in
    ("presa sopra scale 1", "presa sopra scale 2", "presa sala 2 uno", "presa sala 2 due")]


class RealHouseTest(HATest):
    """The house's own names and the recogniser's real transcripts, through intents.local_intent."""

    def setUp(self):
        super().setUp()
        self.ha.states = REAL_HOUSE

    def said(self, text):
        hit = intents.local_intent([{"role": "user", "content": text}], {"stop", "start_timer", "cancel_timers"})
        return hit and hit[1]

    def test_transcripts_switched_without_the_model(self):
        self.assertEqual(self.said("Spegni scala"), "Spente 2 prese sopra scale.")  # as heard: took 11 s via the model
        self.assertEqual(self.ha.calls[-1], ("/api/services/switch/turn_off",
                                             {"entity_id": ["switch.presa_sopra_scale_1", "switch.presa_sopra_scale_2"]}))
        cases = {"Alexa, spegni le scale": "Spente 2 prese sopra scale.",
                 "accendi la presa sopra scale 1": "Presa sopra scale 1 accesa.",
                 "spegni presa sala 2": "Spente 2 prese sala 2.",
                 "spegni presa sala 2 uno": "Presa sala 2 uno spenta.",
                 "accendi la luce in cucina": "Luce cucina accesa.",  # exact beats "cucina interna"
                 "spegni le luci della sala": "Luce sala spenta.",  # exact beats the "presa sala" plugs
                 "accendi tutto in cucina": "Accese 3 luci cucina.",  # "tutto": lights only
                 "spegni cucina interna": "Luce cucina interna spenta.",
                 "spegni interna": "Spente 2 luci cucina interna.",
                 "Spine cucina": "Luce cucina spenta.",
                 "spengi la cameretta": "Luce cameretta spenta.",
                 "accendi la camera di vale": "Luce camera vale accesa.",
                 "spegni la camera": "Luce camera spenta.",  # not anticamera, cameretta or camera dany
                 "spegni la luce del bagno": "Non trovo una luce chiamata bagno.",
                 "spegni tutte le luci": "Spente 15 luci."}
        for text, said in cases.items():
            self.assertEqual(self.said(text), said, text)

    def test_light_questions_answered_from_the_states(self):
        on = {"light.tavolo", "light.sala"}
        self.ha.states = [x | {"state": "on"} if x["entity_id"] in on else x for x in REAL_HOUSE]
        cases = {"quali luci sono accese?": "Sono accese: sala e tavolo.",
                 "Alexa, ci sono luci accese?": "Sono accese: sala e tavolo.",
                 "c'è qualche luce accesa": "Sono accese: sala e tavolo.",
                 "la luce della cucina è accesa?": "No, la luce cucina è spenta.",
                 "il tavolo è acceso?": "Sì, la luce tavolo è accesa.",
                 "è accesa la presa sopra scale 1?": "No, la presa sopra scale 1 è spenta.",
                 "è spenta la luce del tavolo?": "No, la luce tavolo è accesa.",
                 "la camera di vale è spenta": "Sì, la luce camera vale è spenta."}
        for text, answer in cases.items():
            self.assertEqual(self.said(text), answer, text)
        for text in ("il forno è acceso?", "la presa è accesa?", "le scale sono accese?", "è accesa la luce?",
                     "la cucina e la sala sono accese", "quali luci sono accese in cucina", "tutte le luci sono accese?"):
            self.assertIsNone(self.said(text), text)
        self.ha.states = REAL_HOUSE
        ha._cache.clear()
        self.assertEqual(self.said("quali luci sono accese"), "Nessuna luce accesa.")
        self.assertEqual(self.ha.calls, [])  # only read, never switched

    def test_doubtful_ones_go_to_the_model(self):
        for text in ("spegni la presa",  # four plugs, two different things
                     "spegni la tv", "accendi la radio", "luce cucina", "le luci della cucina sono accese?",
                     "accendi la luce", "come si accende la luce della sala", "accendi la cucina e la sala",
                     "spegni la camera al 50 per cento"):
            self.assertIsNone(self.said(text), text)
        self.assertEqual(self.ha.calls, [])
        stop = intents.local_intent([{"role": "user", "content": "Spegni tutto"}], {"stop"})
        self.assertEqual(stop[1]["function"]["name"], "stop")  # TECHO5's stop, never the lights
        self.assertEqual(self.ha.calls, [])


class BridgeHATest(HATest):
    """The real HTTP entrypoint with fake HA and fake OpenAI."""

    def setUp(self):
        super().setUp()
        cfg = Path(self.tmp.name) / "cfg"
        auth.save(cfg, {"client_id": "oaiapp_x", "access_token": "AT", "refresh_token": "RT",
                        "expires_at": time.time() + 3600, "scopes": [auth.PLAN_SCOPE]})
        self.up = tb.Upstream()
        self.addCleanup(self.up.close)
        p = mock.patch.object(bridge, "API_BASE", self.up.base)
        p.start()
        self.addCleanup(p.stop)
        self.srv = bridge.make_server("127.0.0.1", 0, "gpt-x", cfg)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def post(self, text, tools=()):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port, timeout=10)
        self.req = {"messages": [{"role": "system", "content": "You are CyberEcho."}, {"role": "user", "content": text}],
                    "tools": list(tools)}
        c.request("POST", "/v1/chat/completions", body=json.dumps(self.req).encode(),
                  headers={"Content-Type": "application/json"})
        r = c.getresponse()
        out = (r.status, json.loads(r.read()))
        c.close()
        return out

    def said(self, text):
        status, out = self.post(text)
        self.assertEqual(status, 200, out)
        msg = out["choices"][0]["message"]
        self.assertNotIn("tool_calls", msg)
        return msg["content"]

    def test_fast_path_switches_without_the_model(self):
        self.assertEqual(self.said("Spegni la luce della cucina."), "Luce cucina spenta.")
        self.assertEqual(self.said("Spine cucina."), "Luce cucina spenta.")  # misheard verb, as seen
        self.assertEqual(self.ha.calls[-1], ("/api/services/light/turn_off", {"entity_id": ["light.cucina"]}))
        self.assertEqual(self.said("accendi la camera"), "Luce camera accesa.")
        self.assertEqual(self.said("spegni tutte le luci"), "Spente 3 luci.")
        self.assertEqual(self.ha.calls[-1][1]["entity_id"], ["light.cucina", "light.soggiorno", "light.camera"])
        self.assertEqual(self.said("accendi la luce della camera al 50 per cento"), "Luce camera accesa al 50%.")
        self.assertEqual(self.ha.calls[-1], ("/api/services/light/turn_on",
                                             {"entity_id": ["light.camera"], "brightness_pct": 50}))
        self.assertEqual(self.said("Accendi la cucina al 30%"), "Luce cucina accesa al 30%.")
        self.assertEqual(self.said("accendi la luce del bagno"), "Non trovo una luce chiamata bagno.")
        self.ha.post_status = 500
        self.assertEqual(self.said("spegni la cucina"), "Non sono riuscito a spegnere la luce cucina.")
        self.assertEqual(self.up.bodies, [])  # the model was never asked
        self.assertEqual(set(self.ha.auth), {"Bearer HATOKEN"})

    def test_doubtful_commands_go_to_the_model_with_the_light_tools(self):
        for text in ("accendi la radio", "accendi il soggiorno", "accendi la cucina e il soggiorno",
                     "spegni la cucina al 50 per cento"):
            self.up.replies = [(200, tb.sse(tb.completed(tb.text_item("Ok."))))]
            self.assertEqual(self.said(text), "Ok.")
        self.assertEqual(len(self.up.bodies), 4)
        self.assertEqual([ns["name"] for ns in self.up.bodies[0]["tools"]], [ha.NAMESPACE])
        stop = {"type": "function", "function": {"name": "stop", "parameters": {"type": "object", "properties": {}}}}
        status, out = self.post("spegni tutto", [stop])  # TECHO5's stop, as before: not the lights
        self.assertEqual(out["choices"][0]["message"]["tool_calls"][0]["function"]["name"], "stop")
        self.assertEqual(self.ha.calls, [])

    def test_model_runs_the_light_tools_and_techo5_gets_only_the_text(self):
        call = {"type": "function_call", "namespace": ha.NAMESPACE, "name": "luci_comanda", "call_id": "fc_1",
                "arguments": json.dumps({"nome": "Lampadina Camera", "azione": "accendi", "luminosita": 30})}
        listing = {"type": "function_call", "namespace": ha.NAMESPACE, "name": "luci_elenco", "call_id": "fc_0",
                   "arguments": "{}"}
        self.up.replies = [(200, tb.sse(tb.completed(listing))), (200, tb.sse(tb.completed(call))),
                           (200, tb.sse(tb.completed(tb.text_item("Ho abbassato la luce della camera."))))]
        status, out = self.post("metti la luce della camera più bassa", [tb.TIMER_TOOL])
        self.assertEqual(status, 200, out)
        # the switch's own sentence is the answer: no third round only to say it again
        self.assertEqual(out["choices"][0]["message"], {"role": "assistant", "content": "Luce camera accesa al 30%."})
        self.assertEqual(self.ha.calls, [("/api/services/light/turn_on",
                                          {"entity_id": ["light.camera"], "brightness_pct": 30})])
        self.assertEqual(len(self.up.bodies), 2)
        first, last = self.up.bodies[0], self.up.bodies[1]
        self.assertEqual([ns["name"] for ns in first["tools"]], [bridge.NAMESPACE, ha.NAMESPACE])
        listed = next(i["output"] for i in last["input"] if i.get("call_id") == "fc_0" and "output" in i)
        self.assertIn({"nome": "Soggiorno", "tipo": "luce", "stato": "on", "luminosita": 50}, json.loads(listed))

    def test_a_failed_or_spoken_switch_still_gets_the_models_round(self):
        bad = {"type": "function_call", "namespace": ha.NAMESPACE, "name": "luci_comanda", "call_id": "fc_1",
               "arguments": json.dumps({"nome": "cucina"})}  # no azione: an "errore:" the model must handle
        self.up.replies = [(200, tb.sse(tb.completed(bad))), (200, tb.sse(tb.completed(tb.text_item("Accendo o spengo?"))))]
        self.assertEqual(self.said("fai qualcosa con la cucina"), "Accendo o spengo?")
        self.assertEqual((len(self.up.bodies), self.ha.calls), (2, []))

    def test_mixed_answer_runs_the_light_then_returns_the_techo5_call(self):
        light = {"type": "function_call", "namespace": ha.NAMESPACE, "name": "luci_comanda", "call_id": "fc_1",
                 "arguments": json.dumps({"nome": "cucina", "azione": "spegni"})}
        timer = {"type": "function_call", "namespace": bridge.NAMESPACE, "name": "start_timer", "call_id": "fc_2",
                 "arguments": "{\"seconds\":600}"}
        self.up.replies = [(200, tb.sse(tb.completed(light, timer)))]
        status, out = self.post("spegni la cucina tra poco e metti un timer di dieci minuti", [tb.TIMER_TOOL])
        self.assertEqual(status, 200, out)
        self.assertEqual([c["function"]["name"] for c in out["choices"][0]["message"]["tool_calls"]], ["start_timer"])
        self.assertEqual(self.ha.calls, [("/api/services/light/turn_off", {"entity_id": ["light.cucina"]})])
        self.assertEqual(len(self.up.bodies), 1)

    def test_rounds_are_capped(self):
        loop = {"type": "function_call", "namespace": ha.NAMESPACE, "name": "luci_elenco", "call_id": "fc", "arguments": "{}"}
        self.up.replies = [(200, tb.sse(tb.completed(loop)))] * (bridge.HOME_ROUNDS + 1)
        status, out = self.post("com'è la casa?")
        self.assertEqual(status, 502)  # the last call is dropped, and no text was given
        self.assertNotIn("choices", out)
        self.assertEqual(len(self.up.bodies), bridge.HOME_ROUNDS + 1)

    def test_a_searched_turn_does_not_offer_the_light_tools(self):
        """Web text in the context must not be able to drive the lights."""
        self.up.replies = [(200, tb.sse(tb.completed(tb.text_item("Alle 20:45."))))] * 2
        with mock.patch.object(bridge.search, "SEARCH_URL", "http://searx"), \
                mock.patch.object(bridge.search, "run", return_value="1. Italia <figc.it> stasera alle 20:45"):
            self.post("La nazionale gioca stasera?")
        self.assertNotIn(ha.NAMESPACE, json.dumps(self.up.bodies[-1].get("tools", [])))
        self.post("com'è la casa?")
        self.assertIn(ha.NAMESPACE, json.dumps(self.up.bodies[-1].get("tools", [])))

    def test_slow_or_down_ha_is_said_within_the_deadline(self):
        self.ha.delay = 1
        with mock.patch.object(ha, "TIMEOUT", 0.2):
            start = time.monotonic()
            self.assertEqual(self.said("spegni la luce della cucina"), "Non riesco a raggiungere le luci adesso.")
            self.assertLess(time.monotonic() - start, 1)
        dead = socket.create_server(("127.0.0.1", 0))
        port = dead.getsockname()[1]
        dead.close()
        with mock.patch.dict(os.environ, {"HA_URL": f"http://127.0.0.1:{port}"}):
            self.assertEqual(self.said("accendi tutte le luci"), "Non riesco a raggiungere le luci adesso.")
            # A name not called a light, HA down: the model, whose light tools say HA does not answer.
            call = {"type": "function_call", "namespace": ha.NAMESPACE, "name": "luci_elenco", "call_id": "fc", "arguments": "{}"}
            self.up.replies = [(200, tb.sse(tb.completed(call))),
                               (200, tb.sse(tb.completed(tb.text_item("Home Assistant non risponde."))))]
            self.assertEqual(self.said("accendi la cucina"), "Home Assistant non risponde.")
        self.assertIn({"type": "function_call_output", "call_id": "fc", "output": "Home Assistant non risponde o non ha luci."},
                      self.up.bodies[1]["input"])
        self.assertEqual(self.ha.calls, [])

    def test_feature_off_means_todays_request(self):
        for env in ({"HA_URL": ""}, {"HA_TOKEN_FILE": ""}, {"HA_TOKEN_FILE": "/nonexistent/token"}):
            with mock.patch.dict(os.environ, env):
                self.assertIsNone(ha.config())
                self.up.replies = [(200, tb.sse(tb.completed(tb.text_item("Ok."))))]
                self.post("spegni la luce della cucina", [tb.TIMER_TOOL])
                self.assertEqual(self.up.bodies[-1], bridge.to_responses(self.req, "gpt-x"))
        empty = Path(self.tmp.name) / "empty"
        empty.write_text("\n")
        with mock.patch.dict(os.environ, {"HA_TOKEN_FILE": str(empty)}):
            self.assertIsNone(ha.config())
        self.assertEqual(self.ha.auth, [])  # HA never contacted
        # A model call into the light namespace when it was never offered is refused, as any unknown tool.
        stray = {"type": "function_call", "namespace": ha.NAMESPACE, "name": "luci_elenco", "call_id": "fc", "arguments": "{}"}
        with mock.patch.dict(os.environ, {"HA_URL": ""}):
            self.up.replies = [(200, tb.sse(tb.completed(stray)))]
            self.assertEqual(self.post("chi era Dante?")[0], 502)



class TidyTest(unittest.TestCase):
    def test_tuya_names_as_said(self):
        self.assertEqual(ha.tidy("Channel 1 cucina"), "cucina")
        self.assertEqual(ha.tidy("Channel 2 cucina interna 2"), "cucina interna 2")
        self.assertEqual(ha.tidy("Camera Dany camera Dany"), "Camera Dany")
        self.assertEqual(ha.tidy("Camera vale  camera Vale"), "Camera vale")
        self.assertEqual(ha.tidy("Ospiti Interruttore"), "Ospiti")
        self.assertEqual(ha.tidy("Lampada sala"), "Lampada sala")


if __name__ == "__main__":
    unittest.main()
