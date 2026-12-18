"""The routing corpus: Italian kitchen utterances, as said and as Parakeet writes them, each with the path it must
take: a local tool call (name and exact arguments), a local answer, a light switched here, or the model (None).
Home Assistant is a fake with cyberhub's real entity names (read 11 nov); nothing leaves the process.

`python tests/test_corpus.py` prints the accuracy and every miss; the test requires all of them."""

import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import homeassistant  # noqa: E402
import intents  # noqa: E402

TECHO5 = {"start_timer", "cancel_timers", "stop", "list_timers", "set_alarm", "list_alarms", "delete_alarm",
          "set_volume", "play_radio", "play_news", "add_todo", "read_todo", "weather", "weather_elsewhere",
          "show_on_screen", "calendar", "call_device", "web_search", "open_screen",
          "send_shopping_list", "add_shopping_items", "shopping_dictation", "clear_shopping_list", "last_shopping_list", "show_camera", "show_recipe", "recipe_step"}
SYS = {"role": "system", "content": "The date and time right now are Wednesday, November 11, 2026, 10:41 PM, "
                                    "time zone Europe/Rome. This device is in Senigallia, The Marches."}

# cyberhub's lights and plugs as HA lists them (the Echo's own screen among them: never a house light)
_ON = {"light.sala", "light.tavolo"}
STATES = [{"entity_id": i, "state": "on" if i in _ON else "off", "attributes": {"friendly_name": n}} for i, n in (
    ("light.echo_cucina_schermo", "Echo cucina schermo"), ("light.cucina", "cucina"), ("light.giardino", "giardino"),
    ("light.cucina_interna", "cucina interna"), ("light.cucina_interna_2", "cucina interna 2"), ("light.sala", "sala"),
    ("light.tavolo", "tavolo"), ("light.soggiorno", "soggiorno"), ("light.faretti", "faretti"),
    ("light.camera", "camera"), ("light.anticamera", "anticamera"), ("light.cameretta", "Cameretta"),
    ("light.camera_dany", "Camera Dany"), ("light.camera_vale", "Camera vale"), ("light.ospiti", "Ospiti"),
    ("light.camera_sx", "Camera Sx"), ("light.kitchen_cucina_screen", "Kitchen Cucina Screen"),
    ("switch.presa_sopra_scale_channel_1_interruttore", "presa sopra scale 1"),
    ("switch.presa_sopra_scale_channel_2_interruttore", "presa sopra scale 2"),
    ("switch.presa_sala_2_channel_1_interruttore", "presa sala 2 uno"),
    ("switch.presa_sala_2_channel_2_interruttore", "presa sala 2 due"))]
LIGHTS = {s["entity_id"] for s in STATES if s["entity_id"].startswith("light.")} - {
    "light.echo_cucina_schermo", "light.kitchen_cucina_screen"}


def T(seconds, label=""):
    return "start_timer", {"seconds": seconds, "label": label}


def C(name, **args):
    return name, args


def ON(*ids, pct=None):
    return "light", True, set(ids), pct


def OFF(*ids):
    return "light", False, set(ids), None


SAY = "say"  # any local answer
M = None     # the model
N = "noise"  # silence (intents.noise): no request in it, nothing said before
# giro 2: a conversation before the text, as (text, want, history)
WEATHER = ({"role": "user", "content": "che tempo fa oggi"}, {"role": "assistant", "content": "A Senigallia oggi piove, 13 gradi."})
LIST = ({"role": "user", "content": "che ricette ho"},
        {"role": "assistant", "content": "Hai tre ricette: carbonara, ragù alla bolognese e cheesecake fredda."})

CORPUS = [
    # ---- timers: set
    ("metti un timer di 10 minuti", T(600)), ("timer 5 minuti", T(300)), ("metti un timer di cinque minuti", T(300)),
    ("imposta un timer di 3 minuti per le uova", T(180, "uova")), ("timer di 20 secondi", T(20)),
    ("metti il timer a 7 minuti", T(420)), ("avvia un timer di un minuto", T(60)), ("metti un timer di un'ora", T(3600)),
    ("metti un timer di 2 ore", T(7200)), ("metti un timer di un'ora e un quarto", T(4500)),
    ("metti un timer di 1 minuto e mezzo", T(90)), ("metti un timer di 90 secondi", T(90)),
    ("timer per la pasta di 8 minuti", T(480, "pasta")), ("metti un timer per il riso di 15 minuti", T(900, "riso")),
    ("metti 12 minuti", T(720)), ("metti un timer di dodici minuti per la pizza", T(720, "pizza")),
    ("fammi un timer di 5 minuti", T(300)), ("timer 10 minuti", T(600)), ("un timer di 10 minuti", T(600)),
    ("Alexa timer 3 minuti", T(180)), ("imposta timer 4 minuti", T(240)), ("metti un timer da 10 minuti", T(600)),
    ("puoi impostare un timer di 6 minuti", T(360)), ("mi metti un timer di 10 minuti per favore", T(600)),
    ("metti un timer di 10 minuti grazie", T(600)), ("crea un timer di 5 minuti", T(300)),
    ("aggiungi un timer di 5 minuti", T(300)), ("metti un altro timer di 5 minuti", T(300)),
    ("metti un secondo timer di 3 minuti", T(180)), ("timer di 25 minuti per la torta", T(1500, "torta")),
    ("metti un timer di quaranta minuti", T(2400)), ("metti un timer di trentacinque minuti", T(2100)),
    ("metti un timer di ventuno minuti", T(1260)), ("metti un timer di 1 ora e 30 minuti", T(5400)),
    ("metti un timer di 2 minuti e 30 secondi", T(150)), ("metti un timer di mezz'ora per l'arrosto", T(1800, "arrosto")),
    ("metti un timer di ventitré minuti", T(1380)), ("metti un timer di trentatré secondi", T(33)),
    ("metti un time di 10 minuti", T(600)), ("Metti un timer di 10 minuti per la pasta al forno.", T(600, "pasta al forno")),
    ("setta un timer di 10 minuti", T(600)), ("Imposta un timer di 10 minuti.", T(600)),
    ("Allora, metti un timer di 5 minuti", T(300)), ("ehm metti un timer di 3 minuti", T(180)),
    ("Metti un timer di 3 minuti per le uova.", T(180, "uova")), ("imposta un timer di 15 minuti per il sugo grazie", T(900, "sugo")),
    ("metti un timer di 10 minuti per la pasta per favore", T(600, "pasta")),
    ("aggiungi un timer di 5 minuti per il sugo", T(300, "sugo")), ("metti un timer di un minuto", T(60)),
    ("metti un timer di 45 minuti per il pane", T(2700, "pane")), ("timer di un quarto d'ora", T(900)),
    ("Avvia un timer di 2 minuti.", T(120)), ("metti un timer di sei minuti", T(360)),
    ("timer di 10 minuti per la pasta e 5 per il sugo", M),
    ("imposta un timer di 10 minuti per la pasta e accendi la luce", M), ("timer per le 2 pizze di 10 minuti", M),
    ("metti un timer di 10 minuti per la pasta e fagioli", T(600, "pasta e fagioli")),
    ("metti un timer di 10 minuti per una torta", T(600, "una torta")), ("metti dieci minuti in più", M), ("metti un timer di dieci minuti e uno di cinque", M),
    ("metti un timer alle 10", M), ("metti un timer di 10", M), ("timer 10", M), ("metti il timer", SAY),
    ("metti un timer per ricordarmi di chiamare la mamma", M),
    # ---- timers: how long, cancel
    ("quanto manca al timer", C("list_timers")), ("quanto manca", C("list_timers")), ("quanto tempo manca", C("list_timers")),
    ("quanto manca il time", C("list_timers")), ("quanto manca al timer della pasta", C("list_timers")),
    ("quanto manca al time", C("list_timers")), ("quanti minuti mancano", C("list_timers")),
    ("quanto resta del timer", C("list_timers")), ("che timer ho", C("list_timers")), ("quali timer ci sono", C("list_timers")),
    ("timer attivi", C("list_timers")), ("a che punto è il timer", C("list_timers")), ("ci sono timer attivi", C("list_timers")),
    ("Quanto manca al timer?", C("list_timers")), ("quanto manca per il timer", C("list_timers")),
    ("quanti minuti mancano al timer", C("list_timers")),
    ("quanto manca a natale", M), ("quanto manca alla pasta", M), ("quanto manca a capodanno", M), ("quanto manca all'arrivo", M),
    ("cancella il timer", C("cancel_timers", label="")), ("annulla il timer", C("cancel_timers", label="")),
    ("togli il timer", C("cancel_timers", label="")), ("cancella tutti i timer", C("cancel_timers", label="", all=True)),
    ("annulla il timer della pasta", C("cancel_timers", label="pasta")), ("cancella il timer delle uova", C("cancel_timers", label="uova")),
    ("elimina il timer", C("cancel_timers", label="")), ("cancella il time", C("cancel_timers", label="")),
    ("annulla timer", C("cancel_timers", label="")), ("annulla il timer del sugo", C("cancel_timers", label="sugo")),
    ("cancella il timer per la pasta", C("cancel_timers", label="pasta")), ("ferma il timer", C("stop")),
    ("stoppa il timer", C("stop")), ("spegni il timer", C("stop")),
    # ---- alarms
    ("svegliami alle 7", C("set_alarm", time="7:00", days="once")),
    ("metti la sveglia alle 6 e mezza", C("set_alarm", time="6:30", days="once")),
    ("sveglia domani alle 7 e un quarto", C("set_alarm", time="7:15", days="once")),
    ("imposta una sveglia per le 8", C("set_alarm", time="8:00", days="once")),
    ("svegliami domattina alle 6", C("set_alarm", time="6:00 am", days="once")),
    ("metti una sveglia alle 7:30", C("set_alarm", time="7:30", days="once")),
    ("sveglia ogni giorno alle 6.45", C("set_alarm", time="6:45", days="daily")),
    ("svegliami alle sette", C("set_alarm", time="7:00", days="once")),
    ("svegliami alle 7 di sera", C("set_alarm", time="7:00 pm", days="once")),
    ("metti la sveglia alle 19", C("set_alarm", time="19:00", days="once")),
    ("sveglia alle 7 domani", C("set_alarm", time="7:00", days="once")),
    ("metti la sveglia per domani alle sette e mezza", C("set_alarm", time="7:30", days="once")),
    ("metti la sveglia per domattina alle 6", C("set_alarm", time="6:00 am", days="once")),
    ("svegliami alle ventitré", C("set_alarm", time="23:00", days="once")), ("svegliami alle 7 e spegni la luce", M),
    ("annulla la sveglia di domani", M),
    ("svegliami alle sette e trenta", C("set_alarm", time="7:30", days="once")),
    ("che sveglie ho", C("list_alarms")), ("quali sveglie ci sono", C("list_alarms")),
    ("a che ora suona la sveglia", C("list_alarms")), ("cancella la sveglia", C("delete_alarm")),
    ("cancella la sveglia delle 7", C("delete_alarm", time="07:00")), ("togli la sveglia", C("delete_alarm")),
    ("svegliami tra 10 minuti", M), ("metti una sveglia", M), ("svegliami lunedì alle 7", M),
    # ---- lights (cyberhub's names)
    ("accendi la luce della cucina", ON("light.cucina")), ("spegni la luce in cucina", OFF("light.cucina")),
    ("accendi la cucina", ON("light.cucina")), ("accendi cucina", ON("light.cucina")), ("spegni il soggiorno", OFF("light.soggiorno")),
    ("accendi la sala", ON("light.sala")), ("accendi i faretti", ON("light.faretti")),
    ("spegni tutte le luci", OFF(*LIGHTS)), ("Spegni tutte le luci.", OFF(*LIGHTS)), ("accendi tutte le luci", ON(*LIGHTS)),
    ("spegni tutte le luci della cucina", OFF("light.cucina", "light.cucina_interna", "light.cucina_interna_2")),
    ("accendi la luce del tavolo", ON("light.tavolo")), ("accendi il giardino", ON("light.giardino")),
    ("accendi la luce in camera", ON("light.camera")), ("accendi la camera di dany", ON("light.camera_dany")),
    ("accendi la camera di vale", ON("light.camera_vale")), ("accendi la cameretta", ON("light.cameretta")),
    ("accendi l'anticamera", ON("light.anticamera")), ("accendi la luce degli ospiti", ON("light.ospiti")),
    ("accendi la cucina interna", ON("light.cucina_interna")),
    ("accendi la presa sopra le scale", ON("switch.presa_sopra_scale_channel_1_interruttore",
                                            "switch.presa_sopra_scale_channel_2_interruttore")),
    ("accendi la luce della cucina al 50 per cento", ON("light.cucina", pct=50)),
    ("accendi la luce della cucina al 50%", ON("light.cucina", pct=50)),
    ("accendi la sala al trenta per cento", ON("light.sala", pct=30)),
    ("spegni la luce della cucina per favore", OFF("light.cucina")), ("spegnere la luce della cucina", OFF("light.cucina")),
    ("spengi la cucina", OFF("light.cucina")), ("Spegni la luce della cucina.", OFF("light.cucina")),
    ("accendi la luce della cucine", ON("light.cucina")), ("accendi le luci del giardino", ON("light.giardino")),
    ("accendi la luce nella camera sx", ON("light.camera_sx")), ("accendi la luce della camera", ON("light.camera")),
    ("spegni la cameretta", OFF("light.cameretta")), ("spegni le luci della camera", OFF("light.camera")),
    ("spegni la luce del soggiorno grazie", OFF("light.soggiorno")), ("Alexa, accendi la luce della sala", ON("light.sala")),
    ("spegni la luce tra 10 minuti", M), ("accendi la luce della cucina tra 5 minuti", M),
    ("accendi la luce della cucina per 10 minuti", M), ("spegni la luce quando esco", M),
    ("spegni la luce della cucina no anzi della sala", M), ("non spegnere la luce", M),
    ("spegni le luci della sala", OFF("light.sala")), ("accendi la presa sala 2 uno", ON("switch.presa_sala_2_channel_1_interruttore")),
    ("accendi il soggiorno al 100 per cento", ON("light.soggiorno", pct=100)), ("accendi il soggiorno al 150 per cento", M),
    ("accendi la luce del bagno", SAY),  # "Non trovo una luce chiamata bagno."
    ("quali luci sono accese", SAY), ("ci sono luci accese", SAY), ("la luce della cucina è accesa", SAY),
    ("è accesa la luce in sala", SAY), ("la luce del tavolo è spenta", SAY),
    ("accendi la luce", M), ("spegni la luce", M), ("spegni le luci", M), ("accendi la radio", M),
    ("accendi la creatività", M), ("spegni il forno", M), ("accendi il forno a 180 gradi", M), ("accendi il forno", M),
    ("spegni il gas", M), ("spegni la tv", M), ("spegni il cervello", M), ("spegni il fuoco tra dieci minuti", M),
    ("accendi la luce della cucina e del soggiorno", M), ("accendi la sala e la cucina", M),
    ("metti la luce della cucina al 30 per cento", M), ("abbassa la luce della cucina", M),
    ("accendi la luce della sala al massimo", M), ("accendi lo schermo", M),
    # ---- washer and dryer (§12at): answered from the server's status file, never the model
    ("quanto manca alla lavatrice", SAY), ("la lavatrice ha finito", SAY), ("l'asciugatrice ha finito", SAY),
    ("Alexa, a che punto è l'asciugatrice?", SAY), ("quando finisce la lavatrice", SAY), ("accendi la lavatrice", M),
    ("come si pulisce la lavatrice", M), ("quando parte la lavatrice", SAY), ("a che ora parte l'asciugatrice", SAY), ("tra quanto parte la lavatrice", SAY),
    ("la lavatrice è programmata", SAY), ("quando parte il treno", M), ("programma la lavatrice", M), ("fai partire la lavatrice", M),
    # ---- weather here
    ("che tempo fa", C("weather")), ("che tempo fa domani", C("weather")), ("che tempo farà domani", C("weather")),
    ("domani piove", C("weather")), ("piove domani", C("weather")), ("pioverà domani", C("weather")), ("oggi piove", C("weather")),
    ("com'è il meteo", C("weather")), ("meteo", C("weather")), ("meteo di domani", C("weather")),
    ("previsioni del tempo", C("weather")), ("le previsioni per domani", C("weather")), ("quanti gradi ci sono", C("weather")),
    ("quanti gradi fa fuori", C("weather")), ("che temperatura c'è", C("weather")), ("che temperatura c'è fuori", C("weather")),
    ("fa freddo fuori", C("weather")), ("farà caldo domani", C("weather")), ("mi serve l'ombrello", C("weather")),
    ("devo prendere l'ombrello domani", C("weather")), ("nevica", C("weather")), ("c'è il sole", C("weather")),
    ("che tempo fa sabato", C("weather")), ("Che tempo fa?", C("weather")), ("che tempo fa oggi", C("weather")),
    ("com'è il tempo domani", C("weather")), ("che tempo fa dopodomani", C("weather")), ("domani fa freddo", C("weather")),
    ("ci sarà il sole domani", C("weather")), ("domani nevica", C("weather")), ("che tempo fa fuori", C("weather")),
    ("piove", C("weather")), ("Piove?", C("weather")), ("sta piovendo", C("weather")), ("Domani piove?", C("weather")),
    ("che tempo fa domani mattina", C("weather")), ("pioverà oggi pomeriggio", C("weather")),
    ("che tempo fa stasera", C("weather")), ("che tempo fa domani sera", C("weather")),
    # ---- weather elsewhere, and what only sounds like weather
    ("che tempo fa a Roma", C("weather_elsewhere", place="Roma", date="")),
    ("che tempo fa domani a Milano", C("weather_elsewhere", place="Milano", date="tomorrow")),
    ("meteo Roma", C("weather_elsewhere", place="Roma", date="")),
    ("piove a Roma", C("weather_elsewhere", place="Roma", date="")),
    ("domani piove a Bologna", C("weather_elsewhere", place="Bologna", date="tomorrow")),
    ("che tempo fa ad Ancona sabato", C("weather_elsewhere", place="Ancona", date="Saturday")),
    ("quanti gradi ci sono in forno", M), ("quanti gradi ci vogliono per il pane", M),
    ("quanto tempo ci vuole per cuocere la pasta", M), ("temperatura del forno per la pizza", M),
    ("previsioni della settimana", M), ("che tempo fa questo weekend", M), ("che tempo fanno mani", M),
    ("quanti gradi per la pizza", M), ("a quanti gradi cuocio l'arrosto", M), ("quanti gradi deve avere il forno", M),
    # ---- time and date
    ("che ore sono", SAY), ("che ora è", SAY), ("sai che ore sono", SAY), ("mi dici che ore sono", SAY),
    ("che ore sono adesso", SAY), ("che ora è adesso", SAY), ("Che ore sono?", SAY), ("Alexa che ore sono", SAY),
    ("che giorno è oggi", SAY), ("che giorno è domani", SAY), ("quanti ne abbiamo", SAY), ("che data è oggi", SAY),
    ("in che giorno siamo", SAY), ("che giorno è", SAY),
    ("in che anno siamo", M), ("che ore sono a New York", M), ("che ore sono in Giappone", M), ("che giorno è natale", M),
    # ---- conversions and sums
    ("quanti grammi sono due once", SAY), ("quanti grammi sono 2 once", SAY), ("quante tazze sono 250 ml", SAY),
    ("quanti grammi di farina sono una tazza", SAY), ("quanti cucchiai sono 30 ml", SAY), ("200 gradi in fahrenheit", SAY),
    ("quanti fahrenheit sono 180 gradi", SAY), ("350 fahrenheit in celsius", SAY), ("un etto quanti grammi sono", SAY),
    ("mezzo litro quanti millilitri sono", SAY), ("quanti grammi pesa un cucchiaio di zucchero", SAY),
    ("quanti ml sono 2 cucchiai", SAY), ("quanti grammi sono 100 ml di latte", SAY), ("converti 5 libbre in chili", SAY),
    ("quanti chili sono 3 libbre", SAY), ("quanto fa 7 per 8", SAY), ("quanto fa sette per otto", SAY),
    ("quanto fa 15 più 27", SAY), ("quanto fa 100 diviso 4", SAY), ("quanto fa 15 x 3", SAY),
    ("piove di brutto", M), ("meteo di Roma", C("weather_elsewhere", place="Roma", date="")),
    ("quanti grammi è un uovo", M), ("quante calorie ha una mela", M), ("quanto fa 2 elevato 3", M), ("quanto pesa un uovo", M),
    ("quanto costa un chilo di pane", M),
    # ---- shopping list
    ("aggiungi il latte alla lista della spesa", C("add_todo", item="latte", list="spesa")),
    ("aggiungi latte alla spesa", C("add_todo", item="latte", list="spesa")),
    ("metti le uova nella lista della spesa", C("add_todo", item="uova", list="spesa")),
    ("aggiungi pane alla lista", C("add_todo", item="pane", list="")),
    ("segna il burro sulla lista della spesa", C("add_todo", item="burro", list="spesa")),
    ("aggiungi carta igienica alla spesa", C("add_todo", item="carta igienica", list="spesa")),
    ("aggiungi il parmigiano reggiano alla lista della spesa", C("add_todo", item="parmigiano reggiano", list="spesa")),
    ("aggiungi i pomodori alla lista della spesa per favore", C("add_todo", item="pomodori", list="spesa")),
    ("aggiungi 2 litri di latte alla spesa", C("add_todo", item="2 litri di latte", list="spesa")),
    ("metti la pasta nella lista della spesa", C("add_todo", item="pasta", list="spesa")),
    ("aggiungere zucchero alla lista della spesa", C("add_todo", item="zucchero", list="spesa")),
    ("scrivi farina sulla lista", C("add_todo", item="farina", list="")),
    ("aggiungi alla lista della spesa il latte", C("add_todo", item="latte", list="spesa")),
    ("aggiungi alla spesa le uova", C("add_todo", item="uova", list="spesa")),
    ("cosa c'è nella lista della spesa", C("read_todo", list="spesa")), ("leggimi la lista della spesa", C("read_todo", list="spesa")),
    ("cosa devo comprare", C("read_todo", list="spesa")), ("cosa c'è sulla spesa", C("read_todo", list="spesa")),
    ("che cosa c'è nella lista", C("read_todo", list="")),
    ("aggiungi latte e uova alla spesa", C("add_shopping_items", items=["latte", "uova"])), ("aggiungi il latte", M), ("ricordami di comprare il latte", M),
    ('manda lista', C("send_shopping_list")),
    ('manda la lista', C("send_shopping_list")),
    ('manda spesa', C("send_shopping_list")),
    ('manda la spesa', C("send_shopping_list")),
    ('manda lista spesa', C("send_shopping_list")),
    ('manda la lista della spesa', C("send_shopping_list")),
    ('mandami la lista', C("send_shopping_list")),
    ('mandami la spesa', C("send_shopping_list")),
    ('invia la lista', C("send_shopping_list")),
    ('invia la spesa', C("send_shopping_list")),
    ('inviami la lista della spesa', C("send_shopping_list")),
    ('manda la lista su telegram', C("send_shopping_list")),
    ('spediscimi la lista', C("send_shopping_list")),
    ('Alexa, mandami la lista della spesa.', C("send_shopping_list")),
    ('Alexa mandami la lista della spesa su Telegram', C("send_shopping_list")),
    ('mandala su telegram', C("send_shopping_list")),
    ('mandami la lista sulla telegram', C("send_shopping_list")),
    ('manda la lista a me', C("send_shopping_list")),
    ('manda la spesa su Telegram per favore', C("send_shopping_list")),
    ('invia la lista della spesa su telegram', C("send_shopping_list")),
    ('mandami la lista della spesa', C("send_shopping_list")),
    ('manda la mia lista della spesa', C("send_shopping_list")),
    ('spediscimi la spesa', C("send_shopping_list")),
    ('manda un messaggio a Marco', M),
    ('manda un messaggio a mamma su telegram', M),
    ('manda la musica', M),
    ('manda la musica in cucina', M),
    ('mandami una foto', M),
    ("invia un'email a Luca", M),
    ('manda', M),
    ('mandala', M),
    ("aggiungi pane, latte, 6 uova e due pacchi di pasta alla lista della spesa",
     C("add_shopping_items", items=["pane", "latte", "6 uova", "due pacchi di pasta"])),
    ("Alexa, aggiungi pane, latte, 6 uova e due pacchi di pasta alla lista.",
     C("add_shopping_items", items=["pane", "latte", "6 uova", "due pacchi di pasta"])),
    ("metti nella spesa mele, banane e il detersivo", C("add_shopping_items", items=["mele", "banane", "detersivo"])),
    ("aggiungi 2,5 kg di patate e le cipolle alla spesa", C("add_shopping_items", items=["2,5 kg di patate", "cipolle"])),
    ("aggiungi il latte e poi il pane alla spesa", C("add_shopping_items", items=["latte", "pane"])),
    ("aggiungi pasta e fagioli alla spesa", C("add_todo", item="pasta e fagioli", list="spesa")),
    ("aggiungi sale e pepe e olio alla lista della spesa", C("add_shopping_items", items=["sale e pepe", "olio"])),
    ("aggiungi queste cose alla lista", C("shopping_dictation", on=True)),
    ("aggiungi delle cose alla spesa", C("shopping_dictation", on=True)),
    ("ti dico la spesa", C("shopping_dictation", on=True)), ("facciamo la lista", C("shopping_dictation", on=True)),
    ("facciamo la lista della spesa", C("shopping_dictation", on=True)), ("ti detto la lista", C("shopping_dictation", on=True)),
    ("facciamo la spesa", M), ("aggiungi latte e uova alla lista delle cose da fare", M),
    ("aggiungi lenticchie alla spesa", C("add_todo", item="lenticchie", list="spesa")),
    ("aggiungi insalata alla spesa", C("add_todo", item="insalata", list="spesa")),
    ("aggiungi delle mele alla spesa", C("add_todo", item="mele", list="spesa")),
    ("aggiungi un po' di zucchero alla spesa", C("add_todo", item="zucchero", list="spesa")),
    ("aggiungi lievito alla lista della spesa", C("add_todo", item="lievito", list="spesa")),
    # ---- svuota lista e storico (HANDOFF §12v); the corrector: «latte» heard as «Watte»
    ("svuota la lista", C("clear_shopping_list", confirm=False)),
    ("svuota la lista della spesa", C("clear_shopping_list", confirm=False)),
    ("Alexa, svuota la lista della spesa.", C("clear_shopping_list", confirm=False)),
    ("cancella tutta la lista", C("clear_shopping_list", confirm=False)),
    ("cancella tutta la lista della spesa", C("clear_shopping_list", confirm=False)),
    ("cancella la spesa", C("clear_shopping_list", confirm=False)),
    ("svuota la spesa", C("clear_shopping_list", confirm=False)),
    ("togli tutto dalla lista della spesa", C("clear_shopping_list", confirm=False)),
    ("svuota i completati", M), ("svuota gli spuntati", M), ("cancella le cose spuntate", M),
    ("svuota i completati della lista", M), ("cancella il latte dalla lista", M),
    ("cancella la lista delle cose da fare", M), ("svuota la lavastoviglie", M), ("cancella tutto", M),
    ("rimetti la lista dell'ultima volta", C("last_shopping_list", action="readd")),
    ("rimetti l'ultima lista", C("last_shopping_list", action="readd")),
    ("Alexa, rimetti la spesa dell'ultima volta.", C("last_shopping_list", action="readd")),
    ("rimanda l'ultima lista", C("last_shopping_list", action="resend")),
    ("rimandami l'ultima lista su telegram", C("last_shopping_list", action="resend")),
    ("manda di nuovo la lista dell'ultima volta", C("last_shopping_list", action="resend")),
    ("rimanda la sveglia", M), ("rimetti la musica", M), ("rimanda il messaggio a Marco", M), ("rimetti a posto la cucina", M),
    ("aggiungi Watte alla lista della spesa", C("add_todo", item="latte", list="spesa")),
    ("aggiungi 2 litri di watte e le ova alla spesa", C("add_shopping_items", items=["2 litri di latte", "uova"])),
    ("aggiungi la panne alla spesa", C("add_todo", item="panne", list="spesa")),
    ("aggiungi le posate alla spesa", C("add_todo", item="posate", list="spesa")),
    # ---- pages
    ("apri le ricette", C("open_screen", screen="ricette")), ("apri le luci", C("open_screen", screen="luci")),
    ("mostrami le telecamere", C("open_screen", screen="telecamere")), ("vai alla home", C("open_screen", screen="home")),
    ("torna alla home", C("open_screen", screen="home")), ("apri la radio", C("open_screen", screen="radio")),
    ("apri le impostazioni", C("open_screen", screen="impostazioni")), ("apri la pagina delle luci", C("open_screen", screen="luci")),
    ("vai alle scene", C("open_screen", screen="scene")), ("apri l'energia", C("open_screen", screen="energia")),
    ("apri casa", C("open_screen", screen="home")), ("portami alla spesa", C("open_screen", screen="spesa")),
    ("apri la lista della spesa", C("open_screen", screen="spesa")), ("mostrami i timer", C("open_screen", screen="timer")),
    ("apri il meteo", C("show_on_screen", page="weather")), ("mostra il radar", C("show_on_screen", page="radar")),
    ("apri la porta", M), ("apri il forno", M), ("apri youtube", M), ("apri il frigo", M),
    ("mostra l'ingresso", C("show_camera", camera="ingresso")), ("fammi vedere il retro", C("show_camera", camera="retro")),
    ("mostrami la telecamera dell'ingresso", C("show_camera", camera="ingresso")), ("fammi vedere la camera del retro", C("show_camera", camera="retro")),
    ("apri il cancello", M), ("mostra la ricetta", M),
    ("come si fa la carbonara", ("show_recipe", {"name": "carbonara"})), ("ricetta delle lasagne", ("show_recipe", {"name": "lasagne"})),
    ("come preparo il tiramisù", ("show_recipe", {"name": "tiramisù"})), ("come si fa a pulire il forno", M),
    ("passo avanti", ("recipe_step", {"action": "next"})), ("torna indietro", ("recipe_step", {"action": "previous"})),
    ("ripeti il passo", ("recipe_step", {"action": "repeat"})), ("avvia il timer del passo", ("recipe_step", {"action": "start_timer"})),
    # ---- stop, never mind, yes/no without a question
    ("stop", C("stop")), ("basta", C("stop")), ("ferma", C("stop")), ("zitto", C("stop")), ("silenzio", C("stop")),
    ("fermati", C("stop")), ("spegni", C("stop")), ("stop alexa", C("stop")), ("Stop.", C("stop")), ("Stop!", C("stop")),
    ("ferma la musica", C("stop")), ("spegni la radio", C("stop")), ("basta così", C("stop")), ("spegni tutto", C("stop")),
    ("annulla", SAY), ("lascia stare", SAY), ("niente", SAY), ("no", SAY), ("no grazie", SAY), ("No.", SAY),
    ("stop alla guerra", M), ("ferma la lavatrice", M), ("sì", M), ("si", M), ("Sì.", M), ("certo", M), ("ok", M),
    # ---- volume, radio, news
    ("alza il volume", C("set_volume", level=18)), ("abbassa il volume", C("set_volume", level=12)),
    ("volume a 5", C("set_volume", level=15)), ("volume al massimo", C("set_volume", level=30)),
    ("più forte", C("set_volume", level=18)), ("muto", C("set_volume", level=0)), ("volume 7", C("set_volume", level=21)),
    ("alza il volume a 8", C("set_volume", level=24)), ("abbassa un po'", C("set_volume", level=12)),
    ("alza il volume della tv", M),
    ("metti radio deejay", C("play_radio", station="radio deejay")), ("metti le notizie", C("play_news", source="")),
    ("accendi radio italia", C("play_radio", station="radio italia")), ("metti rtl 102.5", C("play_radio", station="rtl 102.5")),
    ("metti la radio", M),
    # ---- small talk
    ("grazie", SAY), ("ciao", SAY), ("come stai", SAY), ("cosa sai fare", SAY), ("buonanotte", SAY),
    # ---- everything else is the model's
    ("come si fa il timer della lavatrice", M), ("come si fa il ragù", ("show_recipe", {"name": "ragù"})), ("quanti minuti per cuocere le uova sode", M),
    ("quanto deve cuocere il pollo", M), ("metti su l'acqua per la pasta", M), ("cosa posso cucinare con le zucchine", M),
    ("chi ha vinto ieri", M), ("dimmi una ricetta per la torta di mele", ("show_recipe", {"name": "torta di mele"})), ("quante calorie ha la pasta", M),
    ("metti il forno a 200 gradi", M), ("imposta il forno a 180", M), ("quanto è alto il monte bianco", M),
    ("come si dice timer in inglese", M), ("perché il timer non suona", M), ("puoi mettere la musica", M),
    ("metti la canzone di vasco", M), ("traduci grazie in inglese", M), ("sei simpatico", M),
    ("chi è il presidente della repubblica", M), ("metti a bollire l'acqua", M), ("metti 5 minuti di pausa", M),
    ("fra quanto suona la sveglia", M), ("timer della lavatrice", M), ("il timer è scaduto", M), ("ho messo un timer", M),
    ("Allora.", N), ("Allora", N), ("che ore so", SAY), ("dove sono", SAY), ("dove sono le chiavi", M), ("dove sono i bicchieri", M), ("dimmi una barzelletta", M), ("perché il cielo è blu", M),
    ("metti la pasta", M), ("quanto sale nella pasta", M), ("come si accende il forno", M), ("spiegami la relatività", M),
    ("cucina", M), ("pasta", M), ("timer", SAY), ("luce", M), ("meteo a", M),
    # ---- §12bd: Parakeet's slips on real turns (16 nov, cyberhub voice-capture), put right before routing
    ("rimuovi timing", C("cancel_timers", label="")), ("Io passo un timer di dieci minuti", T(600)),
    ("mi posso un timer di 5 minuti", T(300)), ("si posta la sveglia alle 7", C("set_alarm", time="7:00", days="once")),
    ("Che tempo fai, non?", C("weather")), ("che tempo fai domani", C("weather")), ("fai tempo pausa", C("weather")),
    ("cosa si fa a carbonara", ("show_recipe", {"name": "carbonara"})), ("come si fa a carbonara", ("show_recipe", {"name": "carbonara"})),
    # giro 3: a misheard switch verb only before a light's own name (find, a read); anything else as heard
    ("spingi la luce della cucina", OFF("light.cucina")), ("spingi il carrello", M), ("spingi scabuzzino", M),
    ("spingi la sala", OFF("light.sala")), ("spingi tutte le luci", OFF(*LIGHTS)), ("spingi camera", OFF("light.camera")),
    ("spingi i faretti", OFF("light.faretti")), ("spingi il tavolo", OFF("light.tavolo")), ("spingi la cucina", OFF("light.cucina")),
    ("spingi la luce del soggiorno", OFF("light.soggiorno")), ("accedi la sala", ON("light.sala")), ("sbegni la sala", OFF("light.sala")),
    ("spenghi la sala", OFF("light.sala")), ("accedi al sito", M), ("accedi a internet", M), ("spingi la porta", M),
    ("spingi la presa sala 2 uno", M), ("spingi la luce", M), ("spingi la sala tra 10 minuti", M), ("spingi tutto", C("stop")),
    ("spegni le luci accese", OFF(*LIGHTS)), ("spegni tutte le luci accese", OFF(*LIGHTS)),
    ("ti posso chiedere una cosa", M), ("io posso mangiare la pasta", M), ("ti passo il sale", M), ("timing perfetto", M),
    # ...timers whose start the wake word ate, or after a false start
    ("di sei minuti", T(360)), ("di 10 minuti", T(600)), ("da 10 minuti", M), ("da sei minuti", M), ("di un minuto", M),
    ("di più", M), ("da domani", M), ("di sopra", M),
    ("di sei ore", M), ("di 2 ore", M), ("di 90 minuti", M), ("di un'ora", M), ("di 60 minuti", T(3600)), ("di 30 secondi", T(30)),
    ("lui imposta un timer di 5 minuti", M), ("la nonna imposta un timer di 5 minuti", M), ("ieri imposta un timer di 5 minuti", M),
    ("eh ascolta imposta un timer di 5 minuti", T(300)),
    ("come si imposta un timer di 5 minuti", M), ("come si fa a impostare un timer di cinque minuti", M),
    ("vorrei sapere come impostare un timer di dieci minuti", M), ("puoi insegnarmi a impostare un timer di 5 minuti", M),
    ("cancella il timer imposta un timer di 5 minuti", M), ("dimmi come mettere un timer di 3 minuti", M),
    ("gli ascolti ascolti imposta timer di quattro minuti", T(240)), ("mi ascolti? ascolti? imposta timer di 4 minuti", T(240)),
    ("non mettere un timer di 5 minuti", M), ("se piove metti un timer di 5 minuti", M), ("anzi metti un timer di 3 minuti", M),
    # ...and the lights, read only (the fake records any switch: SAY means none)
    ("quante luci sono accese", SAY), ("le luci sono accese?", SAY), ("è tutto spento?", M), ("sono tutte spente?", M),
    ("le luci sono tutte spente?", SAY), ("quali luci sono rimaste accese", SAY),
    ("è rimasta accesa qualche luce", SAY), ("ci sono luci accese in casa", SAY), ("sono tutte spente le luci?", SAY),
    ("quali sono le luci accese", SAY), ("sono accese delle luci?", SAY), ("ci sono luci accese di sopra", M),
    # ---- noise (§12bd): what Parakeet wrote over TV and chatter, 12-15 nov
    ("c'è un po'.", N), ("non si può fare.", N), ("ci vediamo.", N), ("what", N), ("you know", N),
    ("il suo no...", N), ("poi oggi.", N), ("Alexa.", N),
    # giro 3: English sentences reach the model (the two of 12-15 nov were served by ChatGPT: weather, show_on_screen)
    ("I need to get a schedule.", M), ("ti also know?", M), ("what time is it", M), ("how is the weather", M),
    ("can you help me", M), ("I want to know", M), ("is it going to rain", M), ("do you know", M), ("stop it", M),
    ("ti also know", M, WEATHER), ("what", M, WEATHER), ("ci vediamo", M, WEATHER), ("grazie ci vediamo", M, WEATHER),
    ("visibili.", M), ("Jesucchini.", M), ("delle acque.", M), ("oroscopo", M), ("la radio", M), ("Roma", M),
    # ---- giro 2: follow-ups after a reply go to the model, never silence nor a cut timer
    ("e domani", M, WEATHER), ("e a Roma", M, WEATHER), ("e poi", M, WEATHER), ("il suo no", M, WEATHER), ("e adesso", M, WEATHER),
    ("la prima", M, LIST), ("il secondo", M, LIST), ("l'ultimo", M, LIST), ("e poi", M, LIST), ("di sei minuti", M, LIST),
    ("c'è un po'", N, WEATHER), ("metti un timer di 5 minuti", T(300), WEATHER), ("e poi", N), ("e adesso", N), ("la prima", M),  # "prima" is named: maybe a request
    # ---- 2 dec: timers with the verb garbled (loose rule) and what it must leave to the model
    ("mi posso un cambio di quattro minuti", T(240)),
    ("impostano un timer di dieci minuti", T(600)),
    ("non posso perna di 15 minuti", T(900)),
    ("one timer di quattro minuti", T(240)),
    ("alexa in posta sette minuti", T(420)),
    ("ora timer di quindici minuti", T(900)),
    ("avvi altro timer quattro minuti", T(240)),
    ("lascia stare alessandro lì, eh. timer di cinque minuti", T(300)),
    ("alexa in posta quattro minuti", T(240)),
    ("ora timer quattro minuti", T(240)),
    ("imposta un timer di sei minuti", T(360)),
    ("timer dieci minuti", T(600)),
    ("timer 15 minuti", T(900)),
    ("alexa imposta quattro minuti", T(240)),
    ("avvia un timer di quindici minuti", T(900)),
    ("timer due minuti", T(120)),
    ("dimer otto minuti", T(480)),
    ("imposta un timer di undici minuti", T(660)),
    ("timer quaranta minuti", T(2400)),
    ("tra quanti minuti suona", M),
    ("cuoce per quanti minuti", M),
    ("quanto tempo ci vuole per la carbonara, 20 minuti", M),
    ("che tempo fa tra dieci minuti", M),
    ("quanto tempo ci vuole a Roma, tre ore", M),
    ("tra dieci minuti spegni la luce", M),
    ("metti la pasta a cuocere per 10 minuti", M),
    ("lui imposta un timer di dieci minuti", M), ("ieri ho messo un timer di dieci minuti", M), ("cuocere 10 minuti", M),
    ("il forno resta acceso 40 minuti", M),
    ("ci vogliono venti minuti", M),
    ("il film dura 90 minuti", M),
    ("lascia stare, dieci minuti sono troppi", M),
    ("e poi dieci minuti", M),
    ("quanto manca ai dieci minuti", M),
]


class FakeHome:
    """homeassistant._call over STATES; service calls are recorded, never sent."""

    def __init__(self):
        self.calls = []

    def __call__(self, method, path, body=None):
        if path == "/api/states":
            return STATES
        if path == "/api/template":
            return []
        self.calls.append((path, body))
        return []


def route(text, home, history=()):
    """What the turn does with `text`: ("call", name, args), ("say", text), ("light", on, ids, pct), "noise" or None."""
    homeassistant._cache.clear()
    home.calls.clear()
    msgs = [SYS, *history, {"role": "user", "content": text}]
    hit = intents.local_intent(msgs, TECHO5)
    if hit is None:
        return N if intents.noise(msgs) else None  # as bridge.answer: noise only once nothing local matched
    if hit[0] == "call":
        f = hit[1]["function"]
        return "call", f["name"], json.loads(f["arguments"])
    if home.calls:
        ids = {i for _, body in home.calls for i in body["entity_id"]}
        on = home.calls[0][0].endswith("turn_on")
        return "light", on, ids, home.calls[0][1].get("brightness_pct")
    return "say", hit[1]


def ok(got, want):
    if want is None or want == N:
        return got == want
    if want == SAY:
        return got is not None and got[0] == "say"
    if want[0] == "light":
        return got == want
    return got is not None and got[0] == "call" and (got[1], got[2]) == want


def run():
    home = FakeHome()
    with mock.patch.object(homeassistant, "config", return_value=("http://ha", "t")), \
            mock.patch.object(homeassistant, "_call", home):
        return [(text, want, got) for text, want, *h in CORPUS if not ok(got := route(text, home, *h), want)]


class CorpusTest(unittest.TestCase):
    def test_every_utterance_takes_its_path(self):
        self.assertGreaterEqual(len(CORPUS), 300)
        self.assertEqual(len({repr((t, *h)) for t, _, *h in CORPUS}), len(CORPUS), "duplicate utterances")
        self.assertEqual(run(), [])


if __name__ == "__main__":
    misses = run()
    print(f"{len(CORPUS) - len(misses)}/{len(CORPUS)} = {100 * (1 - len(misses) / len(CORPUS)):.1f}%")
    for text, want, got in misses:
        print(f"  {text!r}: want {want} got {got}")
