"""Italian commands answered without the model, and everything that must still reach it.

Phrasings come from Home Assistant's Italian sentences (github.com/home-assistant/intents, sentences/it),
Italian Alexa command lists, and transcripts as the recogniser heard them."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import intents  # noqa: E402
import local  # noqa: E402
import replies  # noqa: E402

ALL = {"start_timer", "cancel_timers", "stop", "list_timers", "set_alarm", "list_alarms", "delete_alarm", "set_volume",
       "play_radio", "play_news", "add_todo", "read_todo", "weather", "weather_elsewhere", "show_on_screen",
       "calendar", "call_device", "open_screen"}
SYS = {"role": "system", "content": "The date and time right now are Monday, November 9, 2026, 5:20 PM, "
                                    "time zone Europe/Rome. This device is in Senigallia, The Marches."}


def ask(text, offered=ALL, system=SYS, history=()):
    return intents.local_intent([system, *history, {"role": "user", "content": text}], offered)


def call(text, offered=ALL, history=()):
    hit = ask(text, offered, history=history)
    assert hit and hit[0] == "call", (text, hit)
    f = hit[1]["function"]
    return f["name"], json.loads(f["arguments"])


def said(text, **kw):
    hit = ask(text, **kw)
    assert hit and hit[0] == "say", (text, hit)
    return hit[1]


def tool_turn(name, args, result, asked="x", system=SYS):
    return [system, {"role": "user", "content": asked},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]},
            {"role": "tool", "tool_call_id": "c1", "name": name, "content": result}]


def reply(name, args, result, **kw):
    return replies.local_reply(tool_turn(name, args, result, **kw))


class IntentTest(unittest.TestCase):
    def test_timers(self):
        cases = {
            "Metti un timer di 10 minuti per la pasta.": (600, "pasta"),
            "metti un timer di dieci minuti": (600, ""),
            "Timer 2 minuti per le uova": (120, "uova"),
            "imposta un timer di un'ora e mezza": (5400, ""),
            "Avvia un timer di 1 minuto e 30 secondi.": (90, ""),
            "metti un timer di venticinque minuti per il sugo": (1500, "sugo"),
            "timer di mezz'ora": (1800, ""),
            "Metti un timer da 45 secondi": (45, ""),
            "metti un timer di un quarto d'ora per l'arrosto": (900, "arrosto"),
            "mi puoi mettere un timer di 5 minuti per favore": (300, ""),  # HA's skip words
            "mi metti un timer di 5 minuti": (300, ""),
            "timer per la pasta di 10 minuti": (600, "pasta"),  # label first
            "metti dieci minuti": (600, ""),                     # a set verb and a duration
            "imposta un'ora e mezza": (5400, ""),
        }
        for text, (seconds, label) in cases.items():
            self.assertEqual(call(text), ("start_timer", {"seconds": seconds, "label": label}), text)

    def test_cancel_and_stop(self):
        self.assertEqual(call("Cancella il timer"), ("cancel_timers", {"label": ""}))
        self.assertEqual(call("annulla il timer della pasta"), ("cancel_timers", {"label": "pasta"}))
        for text in ("Stop", "ferma", "Basta!", "spegni la sveglia", "ferma il timer", "stop per favore", "Spegni."):
            self.assertEqual(call(text), ("stop", {}), text)

    def test_recogniser_slips_and_wake_word(self):
        self.assertEqual(call("Alexa rimuovi i timer"), ("cancel_timers", {"label": "", "all": True}))  # as heard
        self.assertEqual(call("Imposto un timer di 4 minuti"), ("start_timer", {"seconds": 240, "label": ""}))  # as heard
        self.assertEqual(call("Ehi Alexa, metti un timer di 5 minuti per la pasta"),
                         ("start_timer", {"seconds": 300, "label": "pasta"}))
        for text in ("metta un timer di 2 minuti", "setta un timer di 2 minuti", "metto un timer di 2 minuti",
                     "imposti il timer a 2 minuti", "alexa timer 2 minuti", "imposa un timer di 2 minuti"):
            self.assertEqual(call(text), ("start_timer", {"seconds": 120, "label": ""}), text)
        for text in ("togli tutti i timer", "elimina i timer", "annulla tutti i timer", "cancella i timer",
                     "Alexa, togli il timer"):
            self.assertEqual(call(text), ("cancel_timers", {"label": ""} | ({} if "il timer" in text else {"all": True})), text)
        self.assertEqual(call("rimuovi il timer della pasta"), ("cancel_timers", {"label": "pasta"}))
        for text in ("Alexa stop", "alexa spegni tutto", "spengi tutto", "Spine."):
            self.assertEqual(call(text), ("stop", {}), text)
        self.assertEqual(ask("Alexa, che ore sono?"), ("say", "Sono le 17:20."))
        self.assertEqual(call("imposto la sveglia alle 7"), ("set_alarm", {"time": "7:00", "days": "once"}))  # as heard
        for text in ("alexa", "dimmi alexa che ore sono", "mettere un timer è facile?"):
            self.assertIsNone(ask(text), text)

    def test_time_from_the_device_prompt(self):
        self.assertEqual(ask("Che ore sono?"), ("say", "Sono le 17:20."))
        one = {"role": "system", "content": "right now are Monday, November 9, 2026, 1:00 PM"}
        self.assertEqual(ask("che ora è", system=one), ("say", "È l'una."))
        self.assertIsNone(ask("che ore sono", system={"role": "system", "content": "no time here"}))

    def test_time_as_the_recogniser_hears_it_after_the_wake_word(self):
        for text in ("Che ora sono?", "Dov'è ore sono?", "che ore so", "Alexa, che ore son", "dove ore sono"):
            self.assertEqual(ask(text), ("say", "Sono le 17:20."), text)
        self.assertEqual(ask("Dove sono?"), ("say", "Sei a Senigallia. Sono le 17:20."))
        self.assertEqual(ask("dove sono", system={"role": "system", "content": "right now are Monday, November 9, 2026, 1:00 PM"}),
                         ("say", "È l'una."))
        for text in ("dove sono le chiavi", "dove sono i bicchieri", "dove sono le forbici", "dove sono nato"):
            self.assertIsNone(ask(text), text)
        self.assertEqual(ask("alexa metti un timer"), ("say", intents.TIMER_ASK))  # 8 dec: "timer" alone is asked about

    def test_everything_else_goes_to_the_model(self):
        for text in ("metti un timer di tanto tempo", "come si cuoce il riso basmati",
                     "ferma la pasta quando bolle", "stop alla guerra", "timer di 30 ore",
                     "metti un timer di 10 minuti e poi accendi la luce", "che ore sono a New York",
                     "annulla il timer e poi spegni la luce", "alza il prezzo", "metti la sveglia", "volume a 50",
                     "quanto fa", "quanto manca a Natale", "metti la radio", "metti la radio più forte",
                     "accendi la radio", "aggiungi latte e uova alla spesa", "cancella tutte le sveglie",
                     "che tempo fa a Parma questo weekend", "chiama mio fratello tra 5 minuti", "sì", "ok",
                     "perché il cielo è blu", "quanti km sono 5 miglia", "dimmi una barzelletta",
                     "metti la pasta", "metti dieci minuti la pasta in forno", "metti cinque minuti di pubblicità"):
            self.assertIsNone(ask(text), text)
        self.assertIsNone(intents.local_intent([{"role": "assistant", "content": "x"}], ALL))

    def test_not_offered_tools_are_never_called(self):
        for text in ("stop", "metti un timer di 5 minuti", "cancella il timer", "quanto manca al timer", "volume a 5",
                     "svegliami alle 7", "che sveglie ho", "cancella la sveglia delle 7", "metti radio deejay",
                     "metti le notizie", "aggiungi il latte alla lista della spesa", "cosa c'è nella lista della spesa",
                     "che tempo fa", "che tempo fa a Roma", "mostra il meteo", "cosa ho in agenda oggi",
                     "chiama la cucina"):
            self.assertIsNone(ask(text, offered={"web_search"}), text)


class PureTest(unittest.TestCase):
    """No tool and no model: the words, the device's date and the history are enough."""

    def test_date_from_the_device_prompt(self):
        for text in ("Che giorno è oggi?", "che data è", "che giorno è", "quanti ne abbiamo oggi", "dammi la data di oggi",
                     "Alexa, che giorno è oggi?", "mi sai dire che giorno è", "in che giorno siamo"):
            self.assertEqual(said(text), "Oggi è lunedì 9 novembre 2026.", text)
        self.assertEqual(said("che giorno è domani"), "Domani è martedì 10 novembre.")
        self.assertEqual(said("domani che giorno è"), "Domani è martedì 10 novembre.")
        self.assertEqual(said("che giorno era ieri"), "Ieri era domenica 8 novembre.")
        first = {"role": "system", "content": "The date and time right now are Sunday, November 1, 2026, 9:00 AM"}
        self.assertEqual(said("che giorno è", system=first), "Oggi è domenica primo novembre 2026.")
        self.assertIsNone(ask("che giorno è", system={"role": "system", "content": "no date"}))
        self.assertIsNone(ask("che giorno è il 25 dicembre"))

    def test_kitchen_conversions(self):
        cases = {
            "quanti grammi sono 2 once": "2 once sono circa 57 grammi.",
            "quante once sono 100 grammi": "100 grammi sono circa 3,5 once.",
            "100 grammi in once": "100 grammi sono circa 3,5 once.",
            "180 gradi in fahrenheit": "180 gradi Celsius sono 356 gradi Fahrenheit.",
            "350°F in celsius": "350 gradi Fahrenheit sono circa 177 gradi Celsius.",
            "quanti gradi fahrenheit sono 200 gradi": "200 gradi Celsius sono 392 gradi Fahrenheit.",
            "quanti grammi è un cucchiaio di zucchero": "Un cucchiaio di zucchero è circa 13 grammi.",
            "un cucchiaio di farina quanti grammi sono": "Un cucchiaio di farina è circa 8 grammi.",
            "quanti grammi di farina sono una tazza": "Una tazza di farina è circa 127 grammi (tazza americana).",
            "quanti grammi sono 2 cucchiai di olio": "2 cucchiai di olio sono circa 28 grammi.",
            "un cucchiaino di sale quanti grammi sono": "Un cucchiaino di sale è circa 6 grammi.",
            "quanti millilitri sono una tazza": "Una tazza è circa 240 millilitri (tazza americana).",
            "quanti ml sono 3 cucchiai": "3 cucchiai sono circa 45 millilitri.",
            "mezzo chilo in grammi": "Mezzo chilo è 500 grammi.",
            "2,5 litri in millilitri": "2,5 litri sono 2500 millilitri.",
            "quanti grammi sono 3 etti": "3 etti sono 300 grammi.",
            "200 ml di acqua in grammi": "200 millilitri di acqua sono circa 200 grammi.",
        }
        for text, answer in cases.items():
            self.assertEqual(said(text), answer, text)
        for text in ("quanti grammi è un cucchiaio",  # of what: flour and oil differ
                     "quanti grammi sono 2 gradi", "quanti cucchiai di cacao sono 100 grammi", "quanti grammi ci sono"):
            self.assertIsNone(ask(text), text)

    def test_sums(self):
        cases = {"quanto fa 30 più 43": "30 più 43 fa 73.", "quanto fa 12 per 123": "12 per 123 fa 1476.",
                 "quanto fa 100 diviso 3": "100 diviso 3 fa circa 33,33.", "quanto fa 7 meno 10": "7 meno 10 fa meno 3.",
                 "quanto fa 3x4": "3 per 4 fa 12.", "quanto fa 2 più 3 per 4": "2 più 3 per 4 fa 14.",
                 "quant'è 9 diviso per 2": "9 diviso 2 fa circa 4,5.", "calcola 15 fratto 3": "15 diviso 3 fa 5.",
                 "quanto fa tre per quattro": "3 per 4 fa 12.", "quanto è il 20% di 59": "Il 20% di 59 è 11,8.",
                 "quanto fa 5 diviso 0": "Non si può dividere per zero."}
        for text, answer in cases.items():
            self.assertEqual(said(text), answer, text)
        for text in ("quanto fa", "quanto fa 3", "quanto fa 3 per", "quanto fa la pizza", "quanto è alto il monte bianco",
                     "quanto fa 2 alla 3", "quanto costa 3 per 4"):
            self.assertIsNone(ask(text), text)

    def test_small_talk_and_nevermind(self):
        for text in ("Grazie", "grazie mille", "ok grazie", "ti ringrazio", "Alexa, grazie!", "grazie Alexa"):
            self.assertEqual(said(text), "Prego!", text)
        self.assertEqual(said("Ciao"), "Ciao!")
        self.assertEqual(said("ciao Alexa"), "Ciao!")
        self.assertEqual(call("ok, metti un timer di 3 minuti"), ("start_timer", {"seconds": 180, "label": ""}))
        self.assertEqual(said("buonanotte"), "Buonanotte!")
        self.assertEqual(said("buongiorno"), "Buongiorno!")
        for text in ("annulla", "Lascia stare", "lascia perdere", "niente", "non importa", "no", "no grazie", "fa niente"):
            self.assertEqual(said(text), "Ok.", text)  # never cancel_timers, even when offered
        self.assertEqual(said("cosa sai fare?"), local.HELP)
        self.assertEqual(said("che cosa puoi fare"), local.HELP)

    def test_repeat_says_the_last_answer_again(self):
        history = [{"role": "user", "content": "come si fa il ragù"},
                   {"role": "assistant", "content": "", "tool_calls": [
                       {"id": "c", "type": "function", "function": {"name": "web_search", "arguments": "{}"}}]},
                   {"role": "tool", "tool_call_id": "c", "content": "..."},
                   {"role": "assistant", "content": "Soffriggi la cipolla, poi aggiungi la carne."}]
        for text in ("ripeti", "puoi ripetere?", "me lo ripeti", "scusa, non ho capito", "come?", "cosa hai detto"):
            self.assertEqual(said(text, history=history), "Soffriggi la cipolla, poi aggiungi la carne.", text)
        self.assertIsNone(ask("ripeti"))  # nothing said yet: the model


class VolumeTest(unittest.TestCase):
    def test_levels(self):
        cases = {"volume a 5": 15, "imposta il volume a 3": 9, "metti il volume a cinque": 15, "volume 10": 30,
                 "Alexa, volume a 0": 0, "volume al 50%": 15, "imposta il volume al 90 per cento": 27,
                 "volume a 20": 20, "porta il volume a 25": 25, "volume al massimo": 30, "volume al minimo": 3,
                 "muto": 0, "togli l'audio": 0, "metti in muto": 0, "silenzia": 0}
        for text, level in cases.items():
            self.assertEqual(call(text), ("set_volume", {"level": level}), text)

    def test_up_and_down_from_the_last_level_said(self):
        for text in ("alza il volume", "più forte", "alza un po' il volume", "volume su", "aumenta il volume"):
            self.assertEqual(call(text), ("set_volume", {"level": 18}), text)  # nothing seen yet: from 15
        for text in ("abbassa il volume", "più piano", "abbassa un po'", "volume giù", "diminuisci il volume"):
            self.assertEqual(call(text), ("set_volume", {"level": 12}), text)
        seen = tool_turn("set_volume", {"level": 28}, "volume is 28 of 30")[1:]
        self.assertEqual(call("alza il volume", history=seen), ("set_volume", {"level": 30}))  # capped
        self.assertEqual(call("più piano", history=seen), ("set_volume", {"level": 25}))

    def test_not_volume(self):
        for text in ("volume a 50", "volume a 200 per cento", "alza il prezzo", "abbassa la tapparella", "volume a tanto",
                     "alza il volume della tv in salotto"):
            self.assertIsNone(ask(text), text)


class AlarmTest(unittest.TestCase):
    def test_set(self):
        cases = {
            "metti una sveglia alle 7": ("7:00", "once"),
            "imposta la sveglia alle 7 e mezza": ("7:30", "once"),
            "svegliami alle 6 e 45": ("6:45", "once"),
            "metti una sveglia alle 7 di sera": ("7:00 pm", "once"),
            "sveglia alle 18:30": ("18:30", "once"),
            "svegliami domani alle 7": ("7:00", "once"),
            "svegliami domattina alle 7": ("7:00 am", "once"),
            "Alexa, imposta una sveglia ricorrente nei giorni feriali alle 6.30": ("6:30", "weekdays"),
            "sveglia ogni giorno alle sette": ("7:00", "daily"),
            "metti la sveglia alle 8 nel weekend": ("8:00", "weekends"),
            "metti la sveglia per le 7 meno un quarto": ("6:45", "once"),
            "imposta un allarme alle 9 e un quarto": ("9:15", "once"),
            "svegliami a mezzogiorno": ("12:00", "once"),
            "svegliami ogni lunedì alle 6": ("6:00", "mon"),
            "metti una sveglia alle 11 di notte": ("11:00 pm", "once"),
            "metti la sveglia domani sera alle 9": ("9:00 pm", "once"),
        }
        for text, (time, days) in cases.items():
            self.assertEqual(call(text), ("set_alarm", {"time": time, "days": days}), text)
        for text in ("metti la sveglia", "metti la sveglia alle", "sveglia alle 25", "svegliami alle 7 di mattina di sera",
                     "svegliami domani alle 7 ogni giorno", "metti una sveglia alle 7 per la palestra",
                     "sveglia alle 15 di mattina"):
            self.assertIsNone(ask(text), text)

    def test_as24_is_techo5s_alarm_clock(self):
        for time, hm in (("7:30", (7, 30)), ("2:00", (14, 0)), ("12:00", (12, 0)), ("0:00", (0, 0)),
                         ("12:00 am", (0, 0)), ("7:00 pm", (19, 0)), ("11:00 pm", (23, 0)), ("18:30", (18, 30))):
            self.assertEqual(intents.as24(time), hm, time)

    def test_list_and_delete(self):
        for text in ("che sveglie ho", "quali sono le mie sveglie", "sveglie attive", "a che ora suona la sveglia",
                     "quand'è la mia prossima sveglia", "ho delle sveglie"):
            self.assertEqual(call(text), ("list_alarms", {}), text)
        self.assertEqual(call("cancella la sveglia delle 7"), ("delete_alarm", {"time": "07:00"}))
        self.assertEqual(call("elimina la sveglia delle 7 e mezza"), ("delete_alarm", {"time": "07:30"}))
        self.assertEqual(call("togli la sveglia delle 2"), ("delete_alarm", {"time": "14:00"}))  # TECHO5's rule
        self.assertEqual(call("cancella la sveglia delle 18:30"), ("delete_alarm", {"time": "18:30"}))
        self.assertEqual(call("cancella la sveglia dell'una"), ("delete_alarm", {"time": "13:00"}))
        self.assertEqual(call("rimuovi la sveglia"), ("delete_alarm", {}))  # the only one, says TECHO5
        for text in ("cancella tutte le sveglie", "disattiva la sveglia", "cancella la sveglia di domani"):
            self.assertIsNone(ask(text), text)


class ConfirmTest(unittest.TestCase):
    """A destructive verb that was a slip or a guess is asked about first, then done on "sì"."""

    def confirm(self, text, question, then="sì"):
        q = ask(text)
        self.assertEqual(q, ("say", question), text)
        history = [{"role": "user", "content": text}, {"role": "assistant", "content": q[1]}]
        return ask(then, history=history)

    def test_slips_ask_then_act_on_yes(self):
        hit = self.confirm("cancello la sveglia delle 7", "Intendi cancellare la sveglia delle 7?")
        self.assertEqual(json.loads(hit[1]["function"]["arguments"]), {"time": "07:00"})
        self.assertEqual(hit[1]["function"]["name"], "delete_alarm")
        hit = self.confirm("cancela il timer", "Intendi annullare il timer?", then="Sì, grazie")  # difflib
        self.assertEqual(hit[1]["function"]["name"], "cancel_timers")
        hit = self.confirm("annullare tutti i timer", "Intendi annullare tutti i timer?", then="esatto")
        self.assertEqual(hit[1]["function"]["name"], "cancel_timers")
        hit = self.confirm("chiamo la cucina", "Intendi chiamare cucina?", then="certo")
        self.assertEqual((hit[1]["function"]["name"], json.loads(hit[1]["function"]["arguments"])),
                         ("call_device", {"who": "cucina"}))
        self.assertEqual(self.confirm("elimino il timer della pasta", "Intendi annullare il timer pasta?", then="no"),
                         ("say", "Ok."))

    def test_yes_to_anything_else_goes_to_the_model(self):
        model = [{"role": "user", "content": "cancello la sveglia delle 7"},
                 {"role": "assistant", "content": "Vuoi che cancelli anche quella delle 8?"}]
        self.assertIsNone(ask("sì", history=model))
        self.assertIsNone(ask("sì"))
        sure = [{"role": "user", "content": "cancella la sveglia delle 7"},
                {"role": "assistant", "content": "Intendi cancellare la sveglia delle 7?"}]
        self.assertIsNone(ask("sì", history=sure))  # a sure verb is never asked about, so this was not ours

    def test_sure_verbs_act_at_once(self):
        self.assertEqual(call("chiama la cucina"), ("call_device", {"who": "cucina"}))
        self.assertEqual(call("chiama camera di Marco"), ("call_device", {"who": "camera di marco"}))


class TimersRadioListsTest(unittest.TestCase):
    def test_list_timers(self):
        for text in ("quanto manca al timer", "Quanto manca al timer?", "quanto tempo manca al timer della pasta",
                     "che timer ho", "quanto manca", "a che punto è il timer per la torta", "stato dei timer",
                     "quanto tempo resta sul timer", "quanto manca il timer", "quanto manca il time"):  # as heard
            self.assertEqual(call(text), ("list_timers", {}), text)

    def test_radio_and_news(self):
        cases = {"metti radio Deejay": "radio deejay", "ascolta RTL 102.5": "rtl 102.5", "metti RTL 102,5": "rtl 102.5",
                 "metti Virgin Radio": "virgin radio", "fammi sentire radio italia": "radio italia",
                 "Alexa, apri Radio 105": "radio 105", "voglio ascoltare radio capital": "radio capital",
                 "accendi radio kiss kiss": "radio kiss kiss", "metti m2o": "m2o"}
        for text, station in cases.items():
            self.assertEqual(call(text), ("play_radio", {"station": station}), text)
        for text in ("metti le notizie", "ultime notizie", "il radiogiornale", "dimmi le notizie del giorno",
                     "fammi sentire il giornale radio", "quali sono le novità", "notizie"):
            self.assertEqual(call(text), ("play_news", {"source": ""}), text)
        self.assertEqual(call("metti le notizie di npr"), ("play_news", {"source": "npr"}))
        for text in ("metti la radio", "metti la radio in cucina", "come funziona la radio", "spegni la radio"):
            hit = ask(text)
            self.assertNotEqual(hit and hit[0] == "call" and hit[1]["function"]["name"], "play_radio", text)

    def test_shopping_list(self):
        cases = {"aggiungi il latte alla lista della spesa": ("latte", "spesa"),
                 "metti il pane nella spesa": ("pane", "spesa"),
                 "Alexa, aggiungi funghi alla mia lista della spesa": ("funghi", "spesa"),
                 "aggiungi pane bianco alla lista della spesa": ("pane bianco", "spesa"),
                 "segna le uova sulla lista della spesa": ("uova", "spesa"),
                 "aggiungi chiamare Francesco alla lista delle cose da fare": ("chiamare francesco", "cose da fare"),
                 "aggiungi il detersivo alla lista": ("detersivo", "")}
        for text, (item, lst) in cases.items():
            self.assertEqual(call(text), ("add_todo", {"item": item, "list": lst}), text)
        for text in ("cosa c'è nella lista della spesa", "cosa c'è nella mia lista della spesa", "leggimi la lista della spesa",
                     "cosa devo comprare", "che c'è sulla lista della spesa", "cosa c'è da comprare"):
            self.assertEqual(call(text), ("read_todo", {"list": "spesa"}), text)
        self.assertEqual(call("leggimi la mia lista"), ("read_todo", {"list": ""}))
        for text in ("aggiungi latte e uova alla spesa", "aggiungi la sveglia alla lista", "aggiungi il sale"):
            self.assertIsNone(ask(text), text)


class WeatherTest(unittest.TestCase):
    RESULT = ("now: Rainy, 15°; today: Rainy, high 15, low 9, 70% chance of rain or snow; "
              "Tuesday: Partly cloudy, high 17, low 8, 10% chance of rain or snow; Wednesday: Sunny, high 19, low 7")
    SYSW = {"role": "system", "content": "The date and time right now are Monday. This device is in Senigallia, The Marches. Everything"}

    def turn(self, asked, result=RESULT):
        return [self.SYSW, {"role": "user", "content": asked},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function",
                                                                      "function": {"name": "weather", "arguments": "{}"}}]},
                {"role": "tool", "tool_call_id": "c1", "name": "weather", "content": result}]

    def test_own_weather_is_called_and_said_here(self):
        for text in ("Che tempo fa domani?", "che tempo fa", "Il meteo di domani", "Piove domani?", "Com'è il tempo oggi?",
                     "che tempo fa sabato", "che tempo fa fuori"):
            hit = intents.local_intent([SYS, {"role": "user", "content": text}], {"weather"})
            self.assertEqual(hit and hit[1]["function"]["name"], "weather", text)
        self.assertEqual(replies.local_reply(self.turn("Che tempo fa domani?")),
                         "Domani a Senigallia poco nuvoloso, massima 17 e minima 8 gradi.")
        self.assertEqual(replies.local_reply(self.turn("che tempo fa")),
                         "Adesso a Senigallia pioggia e 15 gradi; oggi pioggia, massima 15 e minima 9, pioggia al 70%.")
        self.assertEqual(replies.local_reply(self.turn("che tempo fa", self.RESULT.replace("70%", "82%"))).split("; ")[1],
                         "oggi pioggia, massima 15 e minima 9, pioggia all'82%.")
        self.assertEqual([local.al(n) + str(n) for n in (1, 8, 11, 18, 50, 80, 100)],
                         ["all'1", "all'8", "all'11", "al 18", "al 50", "all'80", "al 100"])
        self.assertEqual(replies.local_reply(self.turn("che tempo fa dopodomani")),
                         "Dopodomani a Senigallia sole, massima 19 e minima 7 gradi.")
        self.assertEqual(replies.local_reply(self.turn("che tempo fa mercoledì")),
                         "Mercoledì a Senigallia sole, massima 19 e minima 7 gradi.")
        self.assertIsNone(replies.local_reply(self.turn("che tempo fa sabato")))  # not in the result: the model

    def test_day_first_and_other_ways_of_asking(self):
        # "Domani piove?" went to the model, two rounds, ~5 s (11 nov).
        for text in ("Domani piove?", "domani che tempo fa", "oggi piove?", "Farà freddo domani?", "quanti gradi ci sono",
                     "che temperatura fa", "domani nevica?", "com'è il meteo domani", "mi serve l'ombrello oggi?", "c'è il sole?"):
            hit = intents.local_intent([SYS, {"role": "user", "content": text}], {"weather"})
            self.assertEqual(hit and hit[1]["function"]["name"], "weather", text)
        self.assertEqual(replies.local_reply(self.turn("Domani piove?")),
                         "Domani a Senigallia poco nuvoloso, massima 17 e minima 8 gradi.")
        self.assertTrue(replies.local_reply(self.turn("quanti gradi ci sono")).startswith("Adesso a Senigallia pioggia e 15 gradi"))
        self.assertIsNone(replies.local_reply(self.turn("oggi piove domani")))
        self.assertEqual(call("domani piove a Roma"), ("weather_elsewhere", {"place": "Roma", "date": "tomorrow"}))
        for text in ("quanti gradi ci sono in forno", "oggi piove domani", "che temperatura ci vuole per il pane"):
            self.assertIsNone(intents.local_intent([SYS, {"role": "user", "content": text}], {"weather", "weather_elsewhere"}), text)

    def test_other_places(self):
        cases = {"che tempo fa a Roma domani": ("Roma", "tomorrow"), "che tempo farà sabato a Milano": ("Milano", "Saturday"),
                 "Alexa, che tempo fa a Manila?": ("Manila", ""), "meteo a Parma": ("Parma", ""),
                 "piove a Milano?": ("Milano", ""), "com'è il tempo a Reggio Emilia oggi": ("Reggio Emilia", "today"),
                 "che tempo fa dopodomani a Bari": ("Bari", "2026-11-11"), "le previsioni per Napoli": ("Napoli", ""),
                 "meteo Roma": ("Roma", ""), "meteo Torino domani": ("Torino", "tomorrow")}
        for text, (place, date) in cases.items():
            self.assertEqual(call(text), ("weather_elsewhere", {"place": place, "date": date}), text)
        for text in ("che tempo fa a Parma questo weekend", "che tempo fa a 60019", "che tempo fa a casa domani mattina", "piove forte",
                     "meteo di oggi a casa"):
            self.assertIsNone(ask(text), text)

    def test_odd_results_go_to_the_model(self):
        self.assertIsNone(replies.local_reply(self.turn("che tempo fa domani", "now: Tornado alert, 15°")))
        self.assertIsNone(replies.local_reply(self.turn("che tempo fa domani", "something else entirely")))

    def test_screen_and_calendar(self):
        for text, page in (("mostra il meteo", "weather"), ("fammi vedere le previsioni", "weather"),
                           ("mostrami il radar", "radar"), ("fammi vedere la mappa della pioggia", "radar"),
                           ("mostra il calendario", "calendar"), ("apri l'agenda", "calendar")):
            self.assertEqual(call(text), ("show_on_screen", {"page": page}), text)
        cases = {"cosa ho in agenda oggi": "2026-11-09", "cosa ho in agenda": "2026-11-09",
                 "che impegni ho domani": "2026-11-10", "cosa c'è nel mio calendario": "2026-11-09",
                 "quali sono i miei appuntamenti di venerdì": "2026-11-13", "ho impegni dopodomani": "2026-11-11",
                 "cosa c'è in agenda lunedì": "2026-11-09"}
        for text, date in cases.items():
            self.assertEqual(call(text), ("calendar", {"date": date, "days": 1}), text)
        self.assertEqual(call("che impegni ho questa settimana"), ("calendar", {"date": "2026-11-09", "days": 7}))
        self.assertIsNone(ask("cosa ho in agenda domani", system={"role": "system", "content": "no date"}))


class ReplyTest(unittest.TestCase):
    def test_timers(self):
        self.assertEqual(reply("stop", {}, "stopped the ringing and anything playing"), "Ok.")
        self.assertEqual(reply("cancel_timers", {}, "canceled one timer"), "Timer annullato.")
        self.assertEqual(reply("cancel_timers", {}, "canceled 3 timers"), "Annullati 3 timer.")
        self.assertEqual(reply("cancel_timers", {}, "no timer matched, and none was canceled"),
                         "Non c'era nessun timer da annullare.")
        self.assertIsNone(reply("cancel_timers", {}, "something new"))
        self.assertEqual(reply("list_timers", {}, "no timers"), "Non ci sono timer attivi.")
        self.assertEqual(reply("list_timers", {}, '"pasta" with 4 minutes 30 seconds left'),
                         "Timer pasta: mancano 4 minuti e 30 secondi.")
        self.assertEqual(reply("list_timers", {}, "a timer with no label with 1 minute left"), "Manca 1 minuto.")
        self.assertEqual(reply("list_timers", {}, '"pasta" with 1 hour 5 minutes left; a timer with no label with 40 seconds left'),
                         "Hai 2 timer: pasta, 1 ora e 5 minuti; senza nome, 40 secondi.")
        self.assertIsNone(reply("list_timers", {}, '"pasta" with ages left'))

    def test_volume_and_alarms(self):
        self.assertEqual(reply("set_volume", {"level": 15}, "volume is 15 of 30"), "Volume a 15 su 30.")
        self.assertEqual(reply("set_volume", {"level": 0}, "volume is 0 of 30"), "Volume a zero.")
        self.assertIsNone(reply("set_volume", {"level": "x"}, "error: level is a number"))
        self.assertEqual(reply("set_alarm", {"time": "7:00"}, "alarm set for 07:00 (once)"),
                         "Sveglia impostata per domani alle 7.")  # it is 17:20
        self.assertEqual(reply("set_alarm", {"time": "19:30"}, "alarm set for 19:30 (once)"),
                         "Sveglia impostata per oggi alle 19:30.")
        self.assertEqual(reply("set_alarm", {"time": "6:30"}, "alarm set for 06:30 (weekdays)"),
                         "Sveglia impostata alle 6:30 nei giorni feriali.")
        self.assertEqual(reply("set_alarm", {"time": "1:00"}, "alarm set for 01:00 (Mon Wed)"),
                         "Sveglia impostata all'una ogni lunedì e mercoledì.")
        self.assertEqual(reply("set_alarm", {"time": "12:00"}, "alarm set for 12:00 (every day)"),
                         "Sveglia impostata a mezzogiorno ogni giorno.")
        self.assertIsNone(reply("set_alarm", {"time": "x"}, 'error: "x" is not a time of day'))
        self.assertEqual(reply("list_alarms", {}, "no alarms or reminders"), "Non hai sveglie impostate.")
        self.assertEqual(reply("list_alarms", {}, 'alarm at 07:00, every day, on; reminder at 09:15, once, off, labeled "medicina"'),
                         "Sveglia alle 7 ogni giorno e promemoria alle 9:15, medicina, spenta.")
        self.assertEqual(reply("list_alarms", {}, "alarm at 06:30, weekends, on"), "Sveglia alle 6:30 nel fine settimana.")
        self.assertIsNone(reply("list_alarms", {}, "alarm at 06:30, someday, on"))
        self.assertEqual(reply("delete_alarm", {"time": "07:00"}, "deleted the 07:00 one"), "Sveglia delle 7 cancellata.")
        self.assertIsNone(reply("delete_alarm", {"time": "07:00"}, "no alarm matched; nothing was deleted"))
        self.assertIsNone(reply("delete_alarm", {}, "2 alarms matched; ask which one, nothing was deleted"))

    def test_media_lists_screen_calendar_calls(self):
        self.assertEqual(reply("play_radio", {"station": "radio deejay"}, "playing Radio Deejay"), "Ecco Radio Deejay.")
        self.assertEqual(reply("play_radio", {"station": "x"}, "playing Radio Deejay (its first stream did not play)"),
                         "Ecco Radio Deejay.")
        for result in ("playing RTL 102.5 instead (RTL did not play)", "playing WGN from Illinois, US",
                       'error: no station called "x" was found', "none of these played: a (b)"):
            self.assertIsNone(reply("play_radio", {"station": "x"}, result), result)
        self.assertEqual(reply("play_news", {"source": ""}, "playing GR1"), "Ecco GR1.")
        self.assertIsNone(reply("play_news", {"source": ""}, "playing GR1 (its newest is from Monday November 9 at 3 PM)"))
        self.assertIsNone(reply("play_news", {"source": ""}, "error: no source was named: ask which of these: A, B"))
        self.assertEqual(reply("add_todo", {"item": "latte", "list": "spesa"}, "added to the Lista della spesa list"),
                         "Ho aggiunto latte alla lista Lista della spesa.")
        self.assertIsNone(reply("add_todo", {"item": "latte"}, "error: this device shows no to-do lists"))
        self.assertEqual(reply("read_todo", {}, "on the Spesa list: latte; pane; uova"), "Nella lista Spesa: latte, pane e uova.")
        self.assertEqual(reply("read_todo", {}, "nothing is left on the Spesa list"), "La lista Spesa è vuota.")
        self.assertIsNone(reply("read_todo", {}, 'error: there is no list called "x"; the lists are: Spesa'))
        self.assertEqual(reply("show_on_screen", {"page": "radar"}, "the radar page is going up on the screen once you have answered"),
                         "Ecco il radar.")
        self.assertIsNone(reply("show_on_screen", {"page": "x"}, "error: that page cannot be shown here"))
        self.assertEqual(reply("calendar", {}, "Monday November 9: 3:00 PM Dentista, all day Compleanno di Marco"),
                         "Oggi: alle 15 Dentista e tutto il giorno Compleanno di Marco.")
        self.assertEqual(reply("calendar", {}, "Tuesday November 10: nothing"), "Domani non hai niente in agenda.")
        self.assertEqual(reply("calendar", {}, "Monday November 9: 9:30 AM Riunione, pausa; Saturday November 14: nothing"),
                         "Oggi: alle 9:30 Riunione, pausa; sabato 14 niente.")
        self.assertIsNone(reply("calendar", {}, "Monday November 9: nothing; (the calendars are still being read; this may be incomplete)"))
        self.assertIsNone(reply("calendar", {}, "error: this device shows no calendars"))
        self.assertEqual(reply("call_device", {"who": "cucina"}, "calling Cucina"), "Chiamo Cucina.")
        self.assertIsNone(reply("call_device", {"who": "x"}, 'error: nobody called "x"; call list_callees'))
        self.assertIsNone(reply("list_callees", {}, "Cucina; Camera"))

    def test_open_screen(self):
        for text, screen in (("apri le telecamere", "telecamere"), ("Alexa, mostrami la lista della spesa", "spesa"),
                             ("vai alla spesa", "spesa"), ("mostra le sveglie", "timer"), ("vai a casa", "home"),
                             ("apri l'energia", "energia"), ("vai alle impostazioni", "impostazioni"), ("apri i timer", "timer"),
                             ("apri la radio", "radio"), ("mostra le scene", "scene"), ("vai su ricette", "ricette"),
                             ("fammi vedere le ricette", "ricette"), ("vai alla pagina delle ricette", "ricette"),
                             ("portami alla spesa", "spesa"), ("torna alla home", "home"), ("aprimi le luci", "luci")):
            self.assertEqual(call(text), ("open_screen", {"screen": screen}), text)
        self.assertEqual(call("mostra il radar"), ("show_on_screen", {"page": "radar"}))  # still _SCREEN's
        self.assertIsNone(ask("apri le telecamere", offered=ALL - {"open_screen"}))  # a device without the tool: the model
        self.assertIsNone(ask("apri il garage"))
        self.assertEqual(call("metti radio deejay"), ("play_radio", {"station": "radio deejay"}))
        self.assertEqual(reply("open_screen", {"screen": "telecamere"}, "the telecamere page is up on the screen"), "Ecco le telecamere.")
        self.assertEqual(reply("open_screen", {"screen": "home"}, "the home page is up on the screen"), "Ecco la home.")
        self.assertIsNone(reply("open_screen", {"screen": "x"}, "error: the x page is not enabled on this device"))
        self.assertIsNone(reply("open_screen", {"screen": "x"}, "the garage page is up on the screen"))
        self.assertEqual(reply("show_camera", {"camera": "ingresso"}, "the Ingresso camera is live on the screen"), "Ecco la telecamera Ingresso.")
        self.assertIsNone(reply("show_camera", {"camera": "garage"}, 'error: no camera called "garage"; the cameras are Ingresso, Retro'))

    def test_weather_elsewhere(self):
        result = ("forecast for Rome: Monday November 9: Rainy, high 15, low 9, 70% chance of rain or snow; "
                  "Tuesday November 10: Sunny, high 18, low 8; Wednesday November 11: Cloudy, high 16, low 9")
        self.assertEqual(reply("weather_elsewhere", {"place": "Roma", "date": ""}, result),
                         "Oggi a Roma pioggia, massima 15 e minima 9 gradi, pioggia al 70%; domani sole, massima 18 e minima 8 gradi.")
        one = "forecast for Milan: Saturday November 14: Snowy, high 2, low -3, 90% chance of rain or snow"
        self.assertEqual(reply("weather_elsewhere", {"place": "Milano", "date": "Saturday"}, one),
                         "Sabato 14 a Milano neve, massima 2 e minima -3 gradi, pioggia al 90%.")
        self.assertIsNone(reply("weather_elsewhere", {"place": "X"}, 'error: no place called "X" was found'))
        self.assertIsNone(reply("weather_elsewhere", {"place": "X"}, "forecast for X: Monday November 9: Tornado, high 1, low 0"))


    def test_show_recipe(self):
        both = ALL | {"show_recipe"}
        for text, name in (("come si fa il ragù?", "ragù"), ("Ricetta della carbonara.", "carbonara"), ("come preparo le lasagne", "lasagne"),
                           ("come si fa l'amatriciana", "amatriciana"), ("dimmi una ricetta per la torta di mele", "torta di mele"),
                           ("mi dai la ricetta dei pici", "pici"), ("come si fanno gli gnocchi per 4 persone", "gnocchi"),
                           ("Alexa, come si fa la pasta alla norma?", "pasta alla norma"), ("come faccio a fare il pane", "pane"),
                           ("ricetta di pasta e fagioli", "pasta e fagioli"), ("come si cucina il pollo", "pollo")):
            self.assertEqual(call(text, offered=both), ("show_recipe", {"name": name}), text)
        for text in ("come si fa il timer della lavatrice", "come si fa a spegnere la luce", "mostra la ricetta", "come si fa",
                     "come si accende il forno"):
            self.assertIsNone(ask(text, offered=both), text)
        self.assertIsNone(ask("come si fa il ragù"))  # not offered (TECHO5): the model, as before
        # review of v26: indefinite articles, a dish with "forno" in it, a "ricetta" that is not food, more dishes
        for text, name, said in (("come si fa una frittata", "frittata", "della frittata"), ("come si fa una torta", "torta", "della torta"), ("come si fa un tiramisù", "tiramisù", "del tiramisù"),
                                 ("come si fa uno zabaione", "zabaione", "dello zabaione"), ("come si fa la pasta al forno", "pasta al forno", "della pasta al forno"),
                                 ("come si fa la panzanella", "panzanella", "della panzanella"), ("ricetta dell'ossobuco", "ossobuco", "dell'ossobuco"),
                                 ("come si fa la ribollita", "ribollita", "della ribollita")):
            self.assertEqual(call(text, offered=both), ("show_recipe", {"name": name}), text)
            self.assertEqual(intents.recipe_ask(intents.clean(text))[1], said, text)
        for text in ("la ricetta della felicità", "ricetta per il successo", "come si fa una domanda", "come si fa il timer del forno"):
            self.assertIsNone(ask(text, offered=both), text)
        self.assertEqual(call("apri le ricette", offered=both), ("open_screen", {"screen": "ricette"}))
        ok = "showing a new recipe for ragù"
        self.assertEqual(reply("show_recipe", {"name": "ragù"}, ok, asked="come si fa il ragù?"), "Ecco la ricetta del ragù.")
        self.assertEqual(reply("show_recipe", {"name": "carbonara"}, "showing the saved recipe Spaghetti alla carbonara",
                               asked="ricetta della carbonara"), "Ecco la ricetta della carbonara.")
        self.assertEqual(reply("show_recipe", {"name": "amatriciana"}, ok, asked="come si fa l'amatriciana"), "Ecco la ricetta dell'amatriciana.")
        self.assertEqual(reply("show_recipe", {"name": "x"}, ok, asked="mi fai vedere qualcosa"), "Ecco la ricetta.")  # the model's own call
        self.assertIsNone(reply("show_recipe", {"name": "x"}, "error: recipes are not enabled on this device"))

    def test_recipe_steps_are_local(self):
        cooking = ALL | {"recipe_step"}
        for text, action in (("passo avanti", "next"), ("Avanti.", "next"), ("vai avanti", "next"), ("passo successivo", "next"),
                             ("prossimo passo", "next"), ("vai al prossimo", "next"), ("Alexa, avanti", "next"), ("indietro", "previous"),
                             ("torna indietro", "previous"), ("passo indietro", "previous"), ("passo precedente", "previous"),
                             ("ripeti il passo", "repeat"), ("rileggi il passo", "repeat"), ("avvia il timer del passo", "start_timer"),
                             ("quali ingredienti?", "ingredients"), ("mostra gli ingredienti", "ingredients"), ("dimmi gli ingredienti", "ingredients"),
                             ("che ingredienti servono", "ingredients"), ("Alexa, ingredienti", "ingredients")):
            self.assertEqual(call(text, offered=cooking), ("recipe_step", {"action": action}), text)
        for text in ("avvia il timer", "ripeti", "vai avanti con la lavatrice", "torna alla home"):
            hit = ask(text, offered=cooking)
            self.assertFalse(hit is not None and hit[0] == "call" and hit[1]["function"]["name"] == "recipe_step", text)
        self.assertIsNone(ask("passo avanti"))  # TECHO5: the model, as before
        self.assertEqual(reply("recipe_step", {"action": "next"}, "step 2 of 6: Friggi le melanzane."), "Passo 2. Friggi le melanzane.")
        self.assertEqual(reply("recipe_step", {"action": "start_timer"}, 'started a fifteen minute timer labeled "Norma · passo 2"'), "Avviato il timer del passo.")
        self.assertIsNone(reply("recipe_step", {"action": "next"}, "error: no recipe is open"))
        self.assertEqual(reply("recipe_step", {"action": "next"}, "the recipe is still being written: no steps yet"), "Un attimo, sto ancora scrivendo la ricetta.")
        self.assertEqual(reply("recipe_step", {"action": "ingredients"}, "showing the ingredients for 6: 600 g macinato; sale q.b."), "Ecco gli ingredienti per 6 persone.")
        self.assertIsNone(ask("quali ingredienti servono per la carbonara", offered=cooking))  # a dish named: the model (or show_recipe)


class NoiseTest(unittest.TestCase):
    """§12bd: texts Parakeet wrote over TV and chatter (cyberhub turns 12-15 nov) get silence, not ChatGPT."""

    def noise(self, text, history=()):
        return intents.noise([SYS, *history, {"role": "user", "content": text}])

    def test_real_noise_is_dropped(self):
        for text in ("il suo no...", "non si può fare.", "ci vediamo.", "c'è un po'.", "non si può essere.",
                     "poi oggi.", "Alex", "Alexa.", "Alexa, Alexa", "what", "you know", "yes"):
            self.assertTrue(self.noise(text), text)

    def test_real_requests_and_every_model_turn_of_the_corpus_still_reach_it(self):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import test_corpus
        for text in ("passo avanti.", "Eh, ci vuole più.", "Cerca cosa fa stazione nazionale.", "adesso ci sono.", "no, vediamo scritto.",
                     "spingi scabuzzino.", "spegni l'ingresso.", "anche alla tiro sono...", "chi sei", "come stai?", "dimmi una barzelletta",
                     "capitale della Francia", "zucchini", "che giorno è", "raccontami una storia", "quanto fa 7 per 8",
                     "Elo and taglio, ma ti hanno tutto morto, te l'ha appena detto.", "cosa vuol dire the end",
                     # giro 2: one named word may be a request whose verb the wake word ate ("visibili", 3.6 s, was about the lights)
                     "visibili.", "Jesucchini.", "delle acque.", "oroscopo", "musica", "la radio", "Dante", "Roma", "a Parigi",
                     "mamma", "Netflix", "film", "canzone", "forno", "termosifone", "traffico", "bollette",
                     # giro 3: English sentences are requests (both of 12-15 nov were served by ChatGPT)
                     "ti also know?", "I need to get a schedule.", "what time is it", "how is the weather", "do you know",
                     "can you help me", "I want to know", "is it going to rain", "stop it"):
            self.assertFalse(self.noise(text), text)
        model = [(t, *h) for t, want, *h in test_corpus.CORPUS if want is None]
        self.assertEqual([t for t, *h in model if self.noise(t, *h)], [])  # the corpus' own noise is test_corpus.N

    def test_after_a_reply_a_short_follow_up_reaches_the_model(self):
        # giro 2 (tester): "e domani" after the weather, "la prima" after a list got silence
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from test_corpus import TECHO5
        for said in ("A Senigallia oggi piove, 13 gradi.", "Ecco la ricetta, la trovi sullo schermo.", "Ho trovato tre ricette: carbonara, amatriciana, gricia."):
            history = [{"role": "user", "content": "che tempo fa oggi"}, {"role": "assistant", "content": said}]
            for text in ("e domani", "e dopodomani", "e a Roma", "e a Milano", "e poi", "e la sera", "e Milano", "e adesso", "e ieri",
                         "e domenica", "a Roma", "e il vento", "e la pioggia", "e lui", "e lei", "la prima", "il secondo", "la seconda",
                         "il terzo", "l'ultimo", "un'altra", "tutto qui", "poi oggi", "il suo no"):
                self.assertFalse(self.noise(text, history), (said, text))
                self.assertIsNone(intents.local_intent([SYS, *history, {"role": "user", "content": text}], TECHO5), text)
        # a device tool's turn counts too; a silenced turn's empty answer does not
        shown = [{"role": "user", "content": "ricetta della carbonara"},
                 {"role": "assistant", "content": "", "tool_calls": [{"id": "a", "type": "function", "function": {"name": "show_recipe", "arguments": "{}"}}]},
                 {"role": "tool", "tool_call_id": "a", "content": "ok"}]
        self.assertFalse(self.noise("e poi", shown))
        silenced = [{"role": "user", "content": "c'è un po'"}, {"role": "assistant", "content": ""}]
        self.assertTrue(self.noise("e poi", silenced))
        # the safe rules hold after a reply too; English and a goodbye do not (giro 3)
        for text in ("Alexa", "c'è un po'", "non si può fare"):
            self.assertTrue(self.noise(text, history), text)
        for text in ("I need to get a schedule", "ti also know", "what", "yes", "ci vediamo", "dai", "su"):
            self.assertFalse(self.noise(text, history), text)

    def test_an_answer_to_the_models_question_is_never_noise(self):
        asked = [{"role": "assistant", "content": "Vuoi che lo cerchi?"}]
        for text in ("no", "poi oggi", "il suo no", "yes"):
            self.assertFalse(self.noise(text, asked), text)
        self.assertTrue(self.noise("poi oggi"))
        self.assertFalse(intents.noise([SYS, {"role": "user", "content": "x"}, {"role": "assistant", "content": "", "tool_calls": []},
                                        {"role": "tool", "tool_call_id": "a", "content": "ok"}]))  # a tool result: no user text

if __name__ == "__main__":
    unittest.main()
