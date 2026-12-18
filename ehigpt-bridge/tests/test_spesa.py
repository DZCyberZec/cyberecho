"""CyberTick's Spesa by voice (HANDOFF §12u): several things at once, dictation without the wake word, the list
sent to Telegram. Nothing leaves the process: the device runs the tools."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bridge  # noqa: E402
import intents  # noqa: E402
import replies  # noqa: E402
from test_intents import SYS, ask, reply  # noqa: E402

OFFERED = {"add_todo", "read_todo", "send_shopping_list", "add_shopping_items", "shopping_dictation", "start_timer",
           "clear_shopping_list", "last_shopping_list"}
DICTATING = {"role": "system", "content": SYS["content"] + " " + intents.DICTATION + ": ogni frase è una cosa da comprare."}


def call(text, system=SYS, offered=OFFERED, history=()):
    hit = ask(text, offered, system=system, history=history)
    assert hit and hit[0] == "call", (text, hit)
    f = hit[1]["function"]
    return f["name"], json.loads(f["arguments"])


class SpesaTest(unittest.TestCase):
    def test_split_keeps_quantities_and_dishes(self):
        self.assertEqual(intents.split_items("pane e latte e 6 uova e due pacchi di pasta"),
                         ["pane", "latte", "6 uova", "due pacchi di pasta"])
        self.assertEqual(intents.split_items("pasta e fagioli e sale e pepe"), ["pasta e fagioli", "sale e pepe"])
        self.assertEqual(intents.split_items("il latte poi le uova anche il burro e il latte"), ["latte", "uova", "burro"])
        self.assertEqual(intents.split_items("1.5 kg di farina"), ["1,5 kg di farina"])

    def test_without_the_new_tools_the_old_paths_stay(self):
        old = {"add_todo", "read_todo"}  # TECHO5
        self.assertIsNone(ask("aggiungi latte e uova alla spesa", old))
        self.assertIsNone(ask("mandami la lista della spesa", old))
        self.assertIsNone(ask("ti dico la spesa", old))
        self.assertIsNone(ask("aggiungi queste cose alla lista", old))  # never the item "queste cose"

    def test_dictation_adds_each_utterance_until_basta(self):
        self.assertEqual(call("Pane, latte e 6 uova.", DICTATING), ("add_shopping_items", {"items": ["pane", "latte", "6 uova"]}))
        self.assertEqual(call("e poi il detersivo", DICTATING), ("add_shopping_items", {"items": ["detersivo"]}))
        self.assertEqual(call("aggiungi le mele alla lista", DICTATING), ("add_shopping_items", {"items": ["mele"]}))
        self.assertEqual(call("metti un timer", DICTATING)[0], "add_shopping_items")  # while dictating everything is a thing to buy
        for done in ("basta", "Basta così.", "ho finito", "fine", "stop", "è tutto", "no grazie", "Alexa, basta"):
            self.assertEqual(call(done, DICTATING), ("shopping_dictation", {"on": False}), done)

    def test_replies(self):
        self.assertEqual(reply("send_shopping_list", {}, "sent 7 items of the spesa list to Telegram"),
                         "Fatto, ti ho mandato la lista su Telegram (7 cose).")
        self.assertEqual(reply("send_shopping_list", {}, "sent 1 item of the spesa list to Telegram"),
                         "Fatto, ti ho mandato la lista su Telegram (1 cosa).")
        self.assertEqual(reply("send_shopping_list", {}, "the spesa list is empty, nothing was sent"),
                         "La lista della spesa è vuota: non ho mandato niente.")
        self.assertEqual(reply("send_shopping_list", {}, "the spesa list was sent less than 30 seconds ago, not sent again"),
                         "Te l'ho appena mandata su Telegram.")
        self.assertIsNone(reply("send_shopping_list", {}, "error: HTTP 502"))  # the model says it
        added = "added 4 items to the spesa list: pane; latte; 6 uova; due pacchi di pasta"
        self.assertEqual(reply("add_shopping_items", {}, added), "Aggiunte 4 cose: pane, latte, 6 uova e due pacchi di pasta.")
        self.assertEqual(reply("add_shopping_items", {}, added, system=DICTATING), "Pane, latte, 6 uova e due pacchi di pasta.")
        self.assertEqual(reply("shopping_dictation", {"on": True}, "dictation started"), "Dimmi pure, una cosa alla volta.")
        self.assertEqual(reply("shopping_dictation", {"on": False}, "dictation ended: added 5 items"), "Ho aggiunto 5 cose alla lista.")
        self.assertEqual(reply("shopping_dictation", {"on": False}, "dictation ended: added 0 items"), "Ok, non ho aggiunto niente.")


class SvuotaEStoricoTest(unittest.TestCase):
    """HANDOFF §12v: the whole list cleared only after a yes; the last list sent, again; misheard groceries."""

    ASKED = [{"role": "user", "content": "svuota la lista"},
             {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {
                 "name": "clear_shopping_list", "arguments": '{"confirm": false}'}}]},
             {"role": "tool", "tool_call_id": "c1", "content": "the spesa list has 7 items; asked to confirm"},
             {"role": "assistant", "content": intents.CLEAR_ASK}]

    WAITING = {"role": "system", "content": SYS["content"] + " " + intents.CLEAR_PENDING + ": sì o no."}

    def test_only_a_yes_after_the_question_clears(self):
        for yes in ("sì", "Sì.", "si", "sì svuotala", "certo", "ok", "sì grazie", "Alexa, sì."):
            hit = ask(yes, OFFERED, system=self.WAITING, history=self.ASKED)
            self.assertEqual((hit[0], hit[1]["function"]["name"], json.loads(hit[1]["function"]["arguments"])),
                             ("call", "clear_shopping_list", {"confirm": True}), yes)
        for no in ("no", "No, lascia stare.", "che ore sono", "aspetta", "non lo so"):
            self.assertEqual(ask(no, OFFERED, system=self.WAITING, history=self.ASKED), ("say", "Ok, la lascio com'è."), no)
        self.assertNotEqual((ask("sì", OFFERED) or ("",))[0], "call")  # a yes out of the blue clears nothing
        # the follow-up heard nothing and the device stopped waiting: the next command is a command, a yes clears nothing
        self.assertEqual(call("rimetti la lista dell'ultima volta", history=self.ASKED), ("last_shopping_list", {"action": "readd"}))
        self.assertNotEqual((ask("sì", OFFERED, history=self.ASKED) or ("",))[0], "call")

    def test_replies(self):
        self.assertEqual(reply("clear_shopping_list", {"confirm": False}, "the spesa list has 7 items; asked to confirm"),
                         "Vuoi davvero cancellare tutta la lista? Dimmi sì o no.")
        self.assertEqual(reply("clear_shopping_list", {"confirm": True}, "cleared 7 items from the spesa list"),
                         "Lista svuotata, 7 cose tolte.")
        self.assertEqual(reply("clear_shopping_list", {"confirm": True}, "cleared 1 item from the spesa list"),
                         "Lista svuotata, 1 cosa tolta.")
        self.assertEqual(reply("clear_shopping_list", {}, "the spesa list is already empty"), "La lista della spesa è già vuota.")
        self.assertEqual(reply("last_shopping_list", {"action": "readd"}, "re-added 5 of 7 items of the last list sent"),
                         "Ho rimesso in lista 5 cose dell'ultima volta.")
        self.assertEqual(reply("last_shopping_list", {"action": "readd"}, "re-added 0 of 7 items of the last list sent"),
                         "Erano già tutte in lista.")
        self.assertEqual(reply("last_shopping_list", {"action": "resend"}, "sent 7 items of the last list to Telegram"),
                         "Fatto, ti ho rimandato l'ultima lista su Telegram (7 cose).")
        self.assertEqual(reply("last_shopping_list", {}, "no list was sent to Telegram yet"),
                         "Non hai ancora mandato nessuna lista su Telegram.")

    def test_misheard_groceries_are_put_right_only_when_sure(self):
        fixed = {"Watte": "latte", "watte": "latte", "ova": "uova", "zuchero": "zucchero", "mozarella": "mozzarella",
                 "spagetti": "spaghetti", "kaffe": "caffe", "farona": "farina", "2 litri di watte": "2 litri di latte",
                 "carta igenica": "carta igienica"}
        for heard, want in fixed.items():
            self.assertEqual(intents.fix_item(heard), want, heard)
        for same in ("panne", "latte", "pane", "panna", "regalo per marco", "posate", "colla", "cibo per gatti",
                     "candele", "6 uova", "2,5 kg di patate", "pasta e fagioli"):
            self.assertEqual(intents.fix_item(same), same, same)
        self.assertEqual(call("Pane, watte e 6 ova.", DICTATING), ("add_shopping_items", {"items": ["pane", "latte", "6 uova"]}))
        # 13 nov: «latte» heard as «che» became the item "the"; a word that is no thing to buy is asked again, never added
        self.assertEqual(intents.fix_item("che"), "che")
        self.assertEqual(intents.fix_item("ma che è"), "ma che è")
        for said in ("che", "Che.", "la", "La, la, la.", "eh", "ma che"):
            self.assertEqual(ask(said, OFFERED, system=DICTATING), ("say", "Non ho capito, ripeti?"), said)
        self.assertEqual(call("il tè", DICTATING), ("add_shopping_items", {"items": ["tè"]}))
        self.assertEqual(call("la pasta e il latte", DICTATING), ("add_shopping_items", {"items": ["pasta", "latte"]}))

    def test_what_the_model_adds_is_put_right_too_and_said_so(self):
        """HANDOFF §12an: add_todo / add_shopping_items chosen by ChatGPT pass bridge.to_chat, the one place all of them go through."""
        one = {"Watte": "latte", "watte": "latte", "2 litri di watte": "2 litri di latte", "zuchero": "zucchero",
               "mozarella": "mozzarella", "spagetti": "spaghetti", "ova": "uova", "carta igenica": "carta igienica",
               "6 uova": "6 uova", "latte": "latte", "panne": "panne", "Barilla": "Barilla", "pasta e fagioli": "pasta e fagioli",
               "Mulino Bianco": "Mulino Bianco", "2,5 kg di patate": "2,5 kg di patate", "cibo per gatti": "cibo per gatti"}
        for heard, want in one.items():
            msg = bridge.to_chat({"output": [{"type": "function_call", "name": "add_todo", "call_id": "c1",
                                              "arguments": json.dumps({"item": heard, "list": "spesa"})}]}, OFFERED)["choices"][0]["message"]
            args = json.loads(msg["tool_calls"][0]["function"]["arguments"])
            self.assertEqual(args, {"item": want, "list": "spesa"}, heard)
            # the device runs the corrected call, and what it says back names the corrected thing
            said = replies.local_reply([{"role": "user", "content": "chi era Dante?"}, {"role": "assistant", "content": "", "tool_calls": msg["tool_calls"]},
                                        {"role": "tool", "tool_call_id": "c1", "content": "added to the spesa list"}])
            self.assertEqual(said, f"Ho aggiunto {want} alla lista spesa.", heard)
        many = ["pane", "Watte", "6 ova", "due pacchi di pasta", "zuchero", "Barilla"]
        msg = bridge.to_chat({"output": [{"type": "function_call", "name": "add_shopping_items", "call_id": "c2",
                                          "arguments": json.dumps({"items": many})}]}, OFFERED)["choices"][0]["message"]
        fixed = json.loads(msg["tool_calls"][0]["function"]["arguments"])["items"]
        self.assertEqual(fixed, ["pane", "latte", "6 uova", "due pacchi di pasta", "zucchero", "Barilla"])
        said = replies.local_reply([{"role": "user", "content": "chi era Dante?"}, {"role": "assistant", "content": "", "tool_calls": msg["tool_calls"]},
                                    {"role": "tool", "tool_call_id": "c2", "content": f"added {len(fixed)} items to the spesa list: " + "; ".join(fixed)}])
        self.assertEqual(said, "Aggiunte 6 cose: pane, latte, 6 uova, due pacchi di pasta, zucchero e Barilla.")
        # other tools, odd arguments and arguments that do not parse are never touched
        for name, raw in (("start_timer", '{"item": "watte"}'), ("add_todo", "not json"), ("add_todo", '{"item": 5}'),
                          ("add_shopping_items", '{"items": "watte"}'), ("add_shopping_items", '{"items": [5, "watte"]}')):
            got = intents.fix_call_args(name, raw)
            self.assertEqual(got, raw if name != "add_shopping_items" or "[" not in raw else '{"items": [5, "latte"]}', (name, raw))


if __name__ == "__main__":
    unittest.main()
