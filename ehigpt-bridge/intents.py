"""Italian kitchen commands answered without the model: the call TECHO5 would get from it anyway,
~2.5 s sooner (measured), and the spoken confirmation after the tool ran.

Only exact, unambiguous shapes match; anything else returns None and goes to the model as before.
The tool names, arguments and result texts are TECHO5's (echod/internal/feature/assistant/tools.go,
radio.go, news.go, todo.go, screen.go). Phrasings follow Home Assistant's Italian sentences
(github.com/home-assistant/intents, sentences/it) and the commands Italians give Alexa.
"""

import datetime
import difflib
import json
import os
import re
import time
import unicodedata
import uuid
from pathlib import Path

import homeassistant
import local
import replies  # only at call time: replies imports this module too
from local import number

VOLUME_STEPS = 30  # TECHO5's media.VolumeSteps (config/speaker.go)

# ---- normalising

# A leading wake word the recogniser keeps ("Alexa, rimuovi i timer") is never part of the command.
# «Alexa» as the STT writes it, the same list as CyberTick's WAKE_NAMES (VoicePipeline.kt).
_WAKE_NAMES = "alexa|alex|alessa|alessia|alexia|aleksa|alexi"
_WAKE = re.compile(rf"^(?:(?:ehi|hey|ehy|ei|ok|okay) )?(?:{_WAKE_NAMES}) ")
# HA's Italian skip words ("per favore", "puoi", "mi dici"...): politeness around a command, never its meaning.
_LEAD = re.compile(r"^(?:(?:senti|scusa|scusami|allora|ehm|dai|ok|okay|per favore|per piacere) )*"
                   r"(?:(?:mi |ci )?(?:puoi|potresti|riesci a|riusciresti a)(?: dirmi| dire)? |vorrei che (?:tu )?|"
                   r"dimmi |mi dici |ci dici |sai dirmi |mi sai dire |sapresti dirmi |dicci )?")
_TAIL = re.compile(r"(?: (?:per favore|per piacere|grazie(?: mille)?|alexa))+$")


def _clean(text):
    t = text.lower().replace("’", "'").replace("tré", "tre")  # "ventitré", "trentatré" as Parakeet writes them
    t = re.sub(r"(?<=\d)[.,](?=\d)", ".", t)          # "2,5" and "102.5" stay one number, "18:30" one time
    t = re.sub(r"(?<=\d) ?[x*] ?(?=\d)", " per ", t)
    t = re.sub(r"(?<=\d) ?/ ?(?=\d)", " diviso ", t)
    t = re.sub(r"(?<=\d) ?- ?(?=\d)", " meno ", t)
    for sym, word in (("%", " per cento "), ("°", " gradi "), ("×", " per "), ("÷", " diviso "), ("+", " più ")):
        t = t.replace(sym, word)
    t = re.sub(r"(?<!\d)[.:]|[.:](?!\d)", " ", t)
    t = re.sub(r"[^\w'.: ]+", " ", t)
    return _WAKE.sub("", re.sub(r"\s+", " ", t).strip())


def _strip(t):
    """Without HA's skip words: "mi puoi mettere un timer per favore" is "mettere un timer"."""
    t = _TAIL.sub("", _LEAD.sub("", t, count=1)).strip()
    first, _, rest = t.partition(" ")
    return rest if first in ("mi", "ci") and rest.partition(" ")[0] in _VOCAB else t


def clean(text):
    """The words a command is matched on: lowercase, no punctuation, wake word or skip words."""
    return _strip(_clean(text))


def _any(words):
    return "(?:" + "|".join(words) + ")"


# The verbs as said and as the recogniser has heard them ("Imposto un timer", "Spine cucina"). An alias is a
# whole word at the start and the rest must still fullmatch, so a slip never turns a question into an act.
_SET_WORDS = ("metti", "mettimi", "metto", "metta", "mettere", "imposta", "imposto", "imposti", "impostami",
              "impostare", "setta", "setti", "setto", "avvia", "avvio", "fai partire", "parti con", "programma")
# Misheard or infinitive forms of a destructive verb: acted on only after "Intendi ...?" and a "sì".
_UNSURE = {"cancello", "cancellare", "cancellato", "annullo", "annullare", "elimino", "eliminare", "rimuovo",
           "rimuovere", "tolgo", "togliere", "chiamo", "chiamare"}
_CANCEL_WORDS = ("cancella", "cancelli", "annulla", "annulli", "togli", "toglimi", "elimina", "elimini",
                 "rimuovi", "rimuova", "cancello", "cancellare", "cancellato", "annullo", "annullare", "elimino",
                 "eliminare", "rimuovo", "rimuovere", "tolgo", "togliere")
_ON_WORDS = ("accendi", "accende", "accenda", "accenti", "accendo", "acendi", "accendimi", "accendere")
_OFF_WORDS = ("spegni", "spegne", "spenga", "spine", "spegnimi", "spengo", "spenni", "spengi", "spenge", "spegnere")
# Every "spegni" alias stops too: "spengi tutto" is TECHO5's stop, as "spegni tutto", never the house lights.
_STOP_WORDS = ("stop", "ferma", "fermati", "fermalo", "basta", "silenzio", "zitto", "stoppa", "spegnilo") + _OFF_WORDS
_PLAY_WORDS = ("metti", "mettimi", "metta", "metti su", "ascolta", "ascoltare", "riproduci", "suona", "fammi sentire",
               "fammi ascoltare", "voglio ascoltare", "vorrei ascoltare", "voglio sentire", "apri", "accendi",
               "sintonizza", "sintonizzati su", "passa a")
_CALL_WORDS = ("chiama", "chiami", "chiamo", "chiamare", "telefona a", "fai una chiamata a", "chiamata a")
# Every word a command may start with: the first word is never "corrected" into another of these.
_VOCAB = {w for group in (_SET_WORDS, _CANCEL_WORDS, _ON_WORDS, _OFF_WORDS, _STOP_WORDS, _PLAY_WORDS, _CALL_WORDS)
          for phrase in group for w in phrase.split()[:1]} | set(
    "timer sveglia svegliami allarme volume alza aumenta abbassa diminuisci muto silenzia aggiungi aggiungimi segna "
    "segnami scrivi inserisci leggi leggimi mostra mostrami visualizza che cosa quali quale quanto quanti quante "
    "come dove chi quando perché meteo previsioni piove pioverà notizie ultime novità radiogiornale notiziario "
    "ripeti grazie ciao annulla niente porta regola ho ci".split())


def _fix_verb(t):
    """The first word corrected to a known one when exactly one is close (difflib, ratio >= 0.8): "cancela
    il timer" -> "cancella il timer". Numbers, times and names are never corrected."""
    first, _, rest = t.partition(" ")
    if len(first) < 4 or first in _VOCAB or not first.isalpha():
        return None
    scored = sorted(((difflib.SequenceMatcher(None, first, v).ratio(), v) for v in _VOCAB), reverse=True)
    if scored[0][0] >= 0.8 and scored[0][0] > scored[1][0]:
        return f"{scored[0][1]} {rest}".strip()
    return None


def _call(name, args):
    return {"id": "local_" + uuid.uuid4().hex[:12], "type": "function",
            "function": {"name": name, "arguments": json.dumps(args, ensure_ascii=False)}}


def _act(verb, fuzzy, question, name, args):
    """A destructive call, or the question first when its verb was a slip or a guess."""
    if fuzzy or verb in _UNSURE:
        return "ask", question, name, args
    return "call", _call(name, args)


# ---- timers

_SECONDS = {"secondo": 1, "secondi": 1, "minuto": 60, "minuti": 60, "ora": 3600, "ore": 3600}
_NUM = r"(\d+(?:\.\d+)?|[a-z]+)"
_PART = rf"{_NUM}\s+(secondi|secondo|minuti|minuto|ore|ora)"


def _duration(t):
    """Seconds in "10 minuti", "un'ora e mezza", "2 minuti e 30 secondi", "mezz'ora", "un quarto d'ora"."""
    if re.fullmatch(r"(una )?mezz'?ora", t) or t == "mezza ora":
        return 1800
    if re.fullmatch(r"un quarto d'ora", t):
        return 900
    if t == "tre quarti d'ora":
        return 2700
    if t == "un minuto e mezzo":
        return 90
    t = t.replace("un'ora", "un ora")
    t = t.replace(" e un quarto", " e 15 minuti").replace(" e tre quarti", " e 45 minuti")  # after minutes, the unit check below refuses it
    m = re.fullmatch(rf"{_PART}(?: e (mezzo|mezza|{_PART}|(\d+|[a-z]+)))?", t)
    if not m:
        return None
    n = float(m.group(1)) if "." in m.group(1) else number(m.group(1))  # "2.5 minuti"
    if n is None:
        return None
    total = round(n * _SECONDS[m.group(2)])
    if m.group(3) in ("mezzo", "mezza"):
        total += _SECONDS[m.group(2)] // 2
    elif m.group(4):
        n2 = number(m.group(4))
        if n2 is None or _SECONDS[m.group(5)] >= _SECONDS[m.group(2)]:
            return None
        total += n2 * _SECONDS[m.group(5)]
    elif m.group(6):  # "un'ora e venti", "un minuto e trenta": no unit = the next one down (hours > minutes > seconds)
        n2 = number(m.group(6))
        if n2 is None or not (m.group(2) in ("ora", "ore") and 1 <= n2 < 60 or m.group(2) in ("minuto", "minuti") and 10 <= n2 < 60):  # "10 minuti e 5" = two things, not 605 s
            return None
        total += n2 * _SECONDS[m.group(2)] // 60
    return total if 1 <= total <= 86400 else None


# Verbs only for a timer ("aggiungi 5 minuti" alone may mean more time on one), and Parakeet's "il time".
_TIMER_VERB = _any(_SET_WORDS + ("fammi", "fai", "crea", "creami", "aggiungi", "aggiungimi"))
_TIMER_NOUN = r"(?:un |il |un altro |un secondo |l'altro |un nuovo )?(?:timer|time)"
_TIMER = re.compile(rf"(?:{_TIMER_VERB} )?{_TIMER_NOUN} "
                    r"(?:di |da |per |a )?(?P<dur>.+?)(?: per (?:il |la |lo |le |gli |i |l')?(?P<label>[\w' ]+))?")
# "Timer per la pasta di 10 minuti" (label first) and "metti 10 minuti" (a set verb and a duration is a timer).
_TIMER_LABEL_FIRST = re.compile(rf"(?:{_TIMER_VERB} )?{_TIMER_NOUN} per (?:il |la |lo |le |gli |i |l')?"
                                r"(?P<label>[\w' ]+?) (?:di|da) (?P<dur>.+)")
_TIMER_BARE = re.compile(rf"{_any(_SET_WORDS)} (?P<dur>.+)")
# §12bd: "imposta un timer di sei minuti" with its start lost under the wake word: Parakeet wrote "di sei minuti".
# Only "di" and a real number ("di un minuto", "da sei minuti" are no order), and never after a reply (_answered).
# Giro 3: minutes and seconds only, up to an hour (_intent): "di sei ore" from the TV must not set a 6-hour timer.
_TIMER_CUT = re.compile(r"di (?P<dur>(?!(?:un|uno|una|mezz\w*)\b)(?!.*\bor[ae]\b).+)")
_CANCEL = re.compile(rf"(?P<verb>{_any(_CANCEL_WORDS)}) (?P<all>il |i |tutti i |tutti )?(?:timer|time)"
                     r"(?: (?:del|della|dello|dei|delle|degli|per il|per la|per) (?P<label>[\w' ]+))?")
# CyberTick stops a ring itself on the same words (VoicePipeline.kt TIMER_STOP): keep test_stop_repeat.py and RingCommandTest.kt in step.
_STOP = re.compile(rf"{_any(_STOP_WORDS)}(?: (?:(?:il )?timer|(?:la )?sveglia|la musica|la radio|tutto|così|cosi))?")
# Also as Parakeet hears "che ore sono" after the wake word: "che ora sono", "dov'è ore sono", "che ore so".
_TIME = re.compile(r"(?:(?:dimmi |mi dici )?l'ora|che ore sono|che ora è|che ora e|sai che ore sono|mi sai dire che ore sono"
                   r"|(?:che|dove|dov'è|dov'e) or[ae] (?:sono|so|son))(?: adesso| ora)?")
# "Alexa, che ore sono" heard as "dove sono" (12 nov, on the Echo): said alone, the place and the time answer
# both readings, where the model took 6 s; "dove sono le chiavi" and the like still go to it.
_WHERE = re.compile(r"dove sono(?: adesso| ora)?")
_TIMERS = re.compile(r"quanto (?:tempo )?(?:manca|mancano|resta|rimane|è rimasto|e rimasto)"
                     r"(?: (?:al|sul|nel|del|per il|ai|sui|il|i) (?:mio |miei )?(?:timer|time)(?: (?:della|del|dello|per la|per il|per|di) [\w' ]+)?)?"
                     r"|quanti minuti (?:mancano|restano|rimangono)(?: (?:al|sul|del|per il) (?:mio )?(?:timer|time))?"
                     r"|(?:quali sono|dimmi|elenca(?:mi)?|dammi|leggi(?:mi)?) i timer(?: attivi)?|(?:che|quali) timer (?:ho|ci sono|sono attivi|sono impostati|hai messo)|(?:i )?timer attivi|i timer"
                     r"|stato (?:del |dei )?timer|a che punto (?:è|e) il timer(?: (?:della|del|per la|per il) [\w' ]+)?"
                     r"|ci sono (?:dei )?timer(?: attivi)?|ho (?:dei |qualche )?timer(?: attivi)?")

# ---- volume: Alexa's habit of 1-10 is said to a device with VOLUME_STEPS steps

_VOL_UP = re.compile(r"(?:alza|aumenta|alzi|alzare|aumentare)(?: un po'?| un poco)?(?: il| l')? (?:volume|audio)(?: un po'?)?"
                     r"|(?:alza|aumenta)(?: un po'?)?|(?:volume|audio) (?:su|più alto|piu alto)"
                     r"|(?:un po' |parla )?(?:più|piu) forte|(?:più|piu) alto")
_VOL_DOWN = re.compile(r"(?:abbassa|diminuisci|abbassi|abbassare|diminuire)(?: un po'?| un poco)?(?: il| l')? (?:volume|audio)(?: un po'?)?"
                       r"|abbassa(?: un po'?)?|(?:volume|audio) (?:giù|giu|più basso|piu basso)"
                       r"|(?:un po' |parla )?(?:più|piu) piano|(?:più|piu) basso")
_MUTE = re.compile(r"muto|metti (?:in |il )?muto|silenzia(?: tutto| l'audio)?|(?:togli|disattiva) (?:l'|il )?audio"
                   r"|azzera (?:il )?volume")
_VOL_END = re.compile(r"(?:(?:metti|imposta|porta|alza|abbassa) (?:il )?)?volume (?:al )?(?P<x>massimo|minimo)"
                      r"|(?:alza|abbassa)(?: il volume)? al (?P<y>massimo|minimo)")
_VOL_LEVEL = re.compile(r"(?:(?:imposta|metti|porta|regola|setta|alza|abbassa|cambia) (?:il )?)?volume "
                        r"(?:a |al |su |allo )?(?P<n>\d+|[a-z]+)(?P<pct> per ?cento)?")


def _volume_now(msgs):
    """The last level a set_volume result said in this conversation, else the middle."""
    for m in reversed(msgs):
        if m.get("role") == "tool" and (hit := re.fullmatch(r"volume is (\d+) of \d+", m.get("content") or "")):
            return int(hit[1])
    return VOLUME_STEPS // 2


def _volume(t, msgs):
    if _VOL_UP.fullmatch(t):
        return min(VOLUME_STEPS, _volume_now(msgs) + 3)
    if _VOL_DOWN.fullmatch(t):
        return max(0, _volume_now(msgs) - 3)
    if _MUTE.fullmatch(t):
        return 0
    if m := _VOL_END.fullmatch(t):
        return VOLUME_STEPS if (m["x"] or m["y"]) == "massimo" else 3
    if not (m := _VOL_LEVEL.fullmatch(t)) or (n := number(m["n"])) is None:
        return None
    if m["pct"]:
        return round(n * VOLUME_STEPS / 100) if n <= 100 else None
    # 0-10 is Alexa's scale, which people keep using; 11-30 can only be the device's own steps; 50 is neither.
    return n * 3 if n <= 10 else n if n <= VOLUME_STEPS else None


# ---- alarms

_WEEKDAYS = {"lunedì": "mon", "lunedi": "mon", "martedì": "tue", "martedi": "tue", "mercoledì": "wed",
             "mercoledi": "wed", "giovedì": "thu", "giovedi": "thu", "venerdì": "fri", "venerdi": "fri",
             "sabato": "sat", "domenica": "sun"}
_ALARM_DAYS = {"ogni giorno": "daily", "tutti i giorni": "daily", "ogni mattina": "daily", "tutte le mattine": "daily",
               "nei giorni feriali": "weekdays", "i giorni feriali": "weekdays", "tutti i giorni feriali": "weekdays",
               "nei feriali": "weekdays", "nei giorni lavorativi": "weekdays", "dal lunedì al venerdì": "weekdays",
               "dal lunedi al venerdi": "weekdays", "nel weekend": "weekends", "nei weekend": "weekends",
               "nel week end": "weekends", "nel fine settimana": "weekends", "nei fine settimana": "weekends",
               "il sabato e la domenica": "weekends", "oggi": "once", "domani": "once", "domattina": "once",
               "domani mattina": "once", "stamattina": "once", "stasera": "once", "stanotte": "once",
               "domani sera": "once", "domani pomeriggio": "once", "oggi pomeriggio": "once"} | {
    f"ogni {d}": code for d, code in _WEEKDAYS.items()}
_DAY_PART = {"domattina": "mattina", "domani mattina": "mattina", "stamattina": "mattina", "ogni mattina": "mattina",
             "tutte le mattine": "mattina", "stasera": "sera", "domani sera": "sera", "stanotte": "notte",
             "domani pomeriggio": "pomeriggio", "oggi pomeriggio": "pomeriggio"}
_DAYS_RX = "(?:" + "|".join(sorted(map(re.escape, _ALARM_DAYS), key=len, reverse=True)) + ")"
_CLOCK = (r"(?:(?P<noon>mezzogiorno|mezzanotte)|(?P<hh>\d{1,2})[:.](?P<mm>\d{2})"
          r"|(?P<h>\d{1,2}|[a-z]+)(?: e (?P<plus>mezza|mezzo|un quarto|tre quarti|\d{1,2}|[a-z]+)"
          r"| meno (?P<minus>un quarto|\d{1,2}|[a-z]+))?)"
          r"(?: (?:di|del|della|nel|in) (?P<pod>mattina|mattino|pomeriggio|sera|notte)| (?P<ampm>am|pm))?")
_ALARM = re.compile(rf"(?:{_any(_SET_WORDS + ('crea', 'punta'))} (?:una |la |un |l')?(?:sveglia|allarme)|svegliami|sveglia|allarme)"
                    rf"(?: ricorrente| ripetuta)?(?: (?:per )?(?P<d1>{_DAYS_RX}))? (?:alle|per le|per|a|all'|per l'|verso le) ?{_CLOCK}"
                    rf"(?: (?P<d2>{_DAYS_RX}))?")
_ALARMS = re.compile(r"(?:che|quali) (?:sveglie|allarmi) (?:ho|ci sono|sono attive|sono impostate|hai impostato|hai messo)"
                     r"|quali sono le (?:mie )?sveglie|(?:le mie |elenca le )?sveglie(?: attive| impostate)?"
                     r"|ho (?:delle |qualche |una )?sveglie?(?: impostate?| attive?)?"
                     r"|(?:a che ora|quando) (?:è|e|suona) la (?:mia )?(?:prossima )?sveglia|quand'è la (?:mia )?prossima sveglia"
                     r"|c'(?:è|e) (?:una |qualche )?sveglia(?: impostata| attiva)?")
_DELETE_ALARM = re.compile(rf"(?P<verb>{_any(_CANCEL_WORDS)}) (?:la |l'|una )?(?:sveglia|allarme)"
                           rf"(?: (?:delle ore|delle|dell'|di|alle|all'|per le|per l') ?{_CLOCK})?")


def _clock_of(m):
    """(hour, minute, part of day) said in a _CLOCK match, or None."""
    if m["noon"]:
        return (12 if m["noon"] == "mezzogiorno" else 0), 0, None
    if m["hh"]:
        h, mi = int(m["hh"]), int(m["mm"])
    else:
        h = number(m["h"])
        if h is None:
            return None
        plus, minus = m["plus"], m["minus"]
        quarters = {"mezza": 30, "mezzo": 30, "un quarto": 15, "tre quarti": 45}
        mi = quarters.get(plus) if plus in quarters else number(plus) if plus else 0
        if minus:
            less = 15 if minus == "un quarto" else number(minus)
            if less is None or not 1 <= less <= 30:
                return None
            h, mi = h - 1, 60 - less
        if mi is None:
            return None
    pod = m["pod"] or m["ampm"]
    return (h, mi, pod) if 0 <= h <= 23 and 0 <= mi <= 59 else None


def _alarm_time(h, mi, pod):
    """TECHO5's set_alarm "time": "7:30", "7:30 pm", "19:30", am/pm only when the part of day was said."""
    if pod in ("mattina", "mattino", "am"):
        return f"{h}:{mi:02d} am" if 1 <= h <= 12 else None
    if pod in ("pomeriggio", "sera", "pm"):
        return f"{h}:{mi:02d}" if h > 12 else f"{h}:{mi:02d} pm" if h >= 1 else None
    if pod == "notte":
        if 1 <= h <= 5 or h == 12:
            return f"{h}:{mi:02d} am"
        return f"{h}:{mi:02d} pm" if 9 <= h <= 11 else f"{h}:{mi:02d}" if h >= 21 or h == 0 else None
    return f"{h}:{mi:02d}"  # TECHO5 decides: 4 to 11 the morning, 1 to 3 the afternoon (alarmClock)


def as24(time):
    """TECHO5's alarmClock in Python: "7:30" -> (7, 30), "2:00" -> (14, 0), "12:00 am" -> (0, 0)."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?: (am|pm))?", time)
    h, mi, ampm = int(m[1]), int(m[2]), m[3]
    if ampm == "pm" and h < 12:
        h += 12
    elif ampm == "am" and h == 12:
        h = 0
    elif not ampm and 1 <= h <= 3:
        h += 12
    return h, mi


def _alarm(t):
    """set_alarm's arguments for "svegliami domani alle 7 e mezza", "sveglia ogni giorno alle 6.30", or None."""
    m = _ALARM.fullmatch(t)
    got = _clock_of(m) if m else None
    if not got or (m["d1"] and m["d2"]):
        return None
    h, mi, pod = got
    days = m["d1"] or m["d2"]
    time = _alarm_time(h, mi, pod or _DAY_PART.get(days))
    return {"time": time, "days": _ALARM_DAYS.get(days, "once")} if time else None


# ---- radio, news, lists, weather elsewhere, screen, calendar, calls

_NOT_STATION = set("più piu forte piano alta alto bassa basso volume adesso ora per favore in cucina a al di e la il "
                   "un una po' po alla musica".split())
_RADIO = re.compile(rf"{_any(_PLAY_WORDS)} (?:la |il |l' ?)?(?P<st>radio(?: [\w.]+){{1,3}}|(?:[\w.]+ ){{1,2}}radio"
                    r"|rtl(?: 102\.5| 102 5| 1025)?|rds|m2o|r101|isoradio|radio\w+)")
_NEWS = re.compile(r"(?:(?:metti|mettimi|fammi sentire|fammi ascoltare|leggimi|leggi|voglio sentire|riproduci|ascolta"
                   r"|apri|quali sono) )?(?:le |il |l')?(?:ultime notizie|notizie(?: del giorno| di oggi)?|notiziario"
                   r"|radiogiornale|giornale radio|gr|tg|telegiornale|novità)(?: (?:di|da|del|della) (?P<src>[\w ]{2,30}))?")
_LIST = (r"(?P<list>lista (?:della |per la )?spesa|spesa|shopping list|lista (?:delle )?cose da fare|cose da fare"
         r"|to do list|todo list|lista)")
_ADD = re.compile(rf"(?:aggiungi|aggiungimi|aggiungere|metti|mettimi|segna|segnami|scrivi|inserisci) (?P<item>[\w'. ]+?) "
                  rf"(?:alla|nella|sulla|alle|in|nel|sul|a) (?:mia |nostra )?{_LIST}")
_ADD_AFTER = re.compile(rf"(?:aggiungi|aggiungimi|aggiungere|metti|mettimi|segna|segnami|scrivi|inserisci) "
                        rf"(?:alla|nella|sulla) (?:mia |nostra )?{_LIST} (?P<item>[\w'. ]+)")
_READ = re.compile(rf"(?:(?:(?:che )?cosa|che) c'(?:è|e) (?:nella|sulla|in) (?:mia |nostra )?|leggi(?:mi)? (?:la )?(?:mia )?"
                   rf"|cosa manca (?:nella|sulla) ){_LIST}|cosa (?:devo|dobbiamo|c'è da|c'e da) comprare")
_ARTICLE = re.compile(r"^(?:(?:un po' di|il|lo|la|i|gli|le|un|una|uno|del|dello|della|dei|degli|delle) |l'|un')")

# ---- Spesa on CyberTick (HANDOFF §12u): several things at once, dictation, the list sent to Telegram.
# "pane, latte, 6 uova e due pacchi di pasta": one item per piece, quantities kept; these dishes stay one item.
_ONE_ITEM = ("pasta e fagioli", "pasta e ceci", "pasta e patate", "pasta e lenticchie", "sale e pepe", "olio e aceto",
             "riso e piselli", "pane e pomodoro")
_SEPARATOR = re.compile(r" (?:e poi|e anche|ed anche|poi|anche|e|ed) ")
_FEW = re.compile(r"(?:queste|delle|alcune|altre|un po' di|qualche) cos[ea]")
# "Aggiungi queste cose alla lista", "ti dico la spesa", "facciamo la lista": dictation, one thing at a time, no wake word.
_DICTATE = re.compile(rf"(?:aggiungi|aggiungiamo|aggiungere|metti|mettiamo|segna|segniamo|scrivi) {_FEW.pattern} "
                      rf"(?:alla|nella|sulla|in) (?:mia |nostra )?{_LIST}"
                      r"|ti (?:dico|detto) (?:la |cosa (?:serve|manca) (?:per|nella) )?(?:lista )?(?:della |per la )?spesa"
                      r"|(?:ti detto|facciamo|fare|voglio fare|vorrei fare|dettiamo|scriviamo) la lista(?: (?:della |per la )?spesa)?")
DICTATION = "Dettatura della spesa in corso"  # in the system prompt while CyberTick's dictation is on (DeviceTools.context)
_DICTATION_DONE = re.compile(r"(?:(?:no|ok|okay|va bene) )?(?:basta(?: così| cosi)?|fine|finito|ho finito|abbiamo finito|stop|"
                             r"è tutto|e tutto|nient'altro|niente altro|nient altro|grazie|no grazie|annulla|fatto|chiudi)(?: grazie)?|no|niente")
_DICTATION_LEAD = re.compile(r"^(?:(?:e|poi|anche|ancora|e poi|e anche|aggiungi|aggiungimi|metti|mettimi|metto|segna|vorrei|voglio) )+")
_DICTATION_TAIL = re.compile(rf" (?:alla|nella|sulla|in) (?:mia |nostra )?{_LIST.replace('?P<list>', '?:')}$")
# "Mandami la lista della spesa (su Telegram)", "manda lista", "spediscimi la lista", "mandala su telegram".
_SEND = re.compile(r"(?:manda|mandami|mandala|mandamela|mandacela|invia|inviami|inviala|inviamela|spedisci|spediscimi|spediscila"
                   r"|spediscimela)(?: (?:la |una )?(?:mia |nostra )?(?P<what>lista(?: (?:della |per la )?spesa)?|spesa))?"
                   r"(?P<where>(?: (?:su|sulla|via|per|in|con|a|al|sul) (?:telegram|me|telefono|cellulare|gruppo))*)")


# ---- what the recogniser heard as a thing to buy, put right (HANDOFF §12v: «latte» written «Watte» reached the list)
# Common Italian groceries, singular and plural; one word each ("carta igienica" is carta + igienica).
GROCERIES = set("""
latte uova uovo pane pasta mele mela banane banana burro zucchero farina caffè caffe detersivo detersivi carta igienica
acqua olio aceto sale pepe riso tonno pomodori pomodoro pelati passata sugo pesto yogurt mozzarella mozzarelle parmigiano
grana ricotta formaggio formaggi stracchino mascarpone gorgonzola pecorino scamorza provola burrata panna prosciutto cotto
crudo salame mortadella speck bresaola pancetta wurstel salsiccia salsicce pollo petto tacchino manzo maiale vitello
macinato carne pesce salmone merluzzo orata branzino gamberi cozze vongole calamari polpo tonno acciughe alici tonno
insalata lattuga rucola spinaci zucchine zucchina melanzane melanzana peperoni peperone carote carota cipolle cipolla aglio
patate patata sedano finocchi finocchio broccoli cavolfiore cavolo carciofi asparagi funghi basilico prezzemolo rosmarino
salvia origano zucca fagiolini piselli avocado zenzero porri radicchio cetrioli cetriolo ravanelli bietola cicoria verza
menta limoni limone arance arancia mandarini clementine fragole uva kiwi ananas pesche pesca albicocche ciliegie anguria
melone pere pera frutta verdura noci mandorle nocciole pinoli olive capperi legumi fagioli ceci lenticchie
spaghetti penne fusilli rigatoni tagliatelle lasagne gnocchi tortellini ravioli orecchiette farfalle linguine bucatini
polenta couscous orzo farro quinoa avena muesli cereali biscotti fette biscottate crackers cracker grissini taralli
focaccia piadina piadine panini panino pancarrè pancarre brioche brioches cornetti croissant pizza pizze merendine
marmellata confettura nutella miele cacao cioccolato cioccolata lievito dado brodo maionese ketchup senape spezie
curcuma paprika cannella vaniglia noce moscata dadi besciamella
surgelati gelato gelati ghiaccio bastoncini sofficini minestrone
sapone shampoo balsamo bagnoschiuma dentifricio spazzolino deodorante assorbenti pannolini fazzoletti rotoli scottex
sgrassatore candeggina ammorbidente pellicola alluminio stagnola sacchetti sacchi spugne spugna detergente salviette
cotone pile batterie lampadine lavastoviglie lavatrice brillantante anticalcare igienizzante rasoi
birra birre vino vini succo succhi aranciata cola spremuta bibite gassosa limonata prosecco spumante tè the tisane
tisana camomilla latte uht scremato intero integrale integrali bio senza lattosio glutine salsa salse coca oreo
""".split())
# Never corrected: units, quantities, small words, and real words a grocery is one letter away from.
_KEEP = set("""
di da del dello della dei degli delle al allo alla ai agli alle per con in su un una uno il lo la le gli i e o
kg g gr etti etto grammi chili chilo litri litro ml cl mezzo mezza pacchi pacco pacchetti pacchetto bottiglie bottiglia
confezione confezioni scatola scatole scatolette vasetto vasetti barattolo barattoli busta buste lattina lattine rotolo
fresco fresca freschi fresche grande grandi piccolo piccola piccoli medio media bianco bianca bianchi rosso rossa rossi
verde verdi nero nera dolce dolci piccante tipo marca solito solita altro altra altri due tre quattro cinque sei sette
otto nove dieci dodici venti cento qualche po' poco tanto regalo sole casa cane gatto latta pasto carte mare ore
posate colla vela mento note nota pila tazze tazza sedia piatti bicchieri forchette coltelli cucchiai pentola padella
""".split())
# Words that are no thing to buy on their own (13 nov: «latte» heard as «che» was "corrected" into "the" and added).
_NOT_ITEM = set("""che chi cosa come ma non né se sì si no ok okay eh ah oh boh mah ecco allora poi quindi però tipo cioè vabbè dai il lo la le gli i un una uno e o di a""".split())
_ALIASES = {"ova": "uova", "ovo": "uovo"}  # the old plural, and how Parakeet writes «uova» said fast
_SOUNDS = {"w": "wlv", "k": "kc", "j": "jgi", "y": "yi"}  # letters Italian does not use, as the ear may have meant them


def _osa(a, b):
    """Damerau-Levenshtein distance (optimal string alignment): one swap of neighbours costs 1."""
    d = list(range(len(b) + 1))
    prev2 = None
    for i, ca in enumerate(a, 1):
        prev, d = d, [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            d[j] = min(prev[j] + 1, d[j - 1] + 1, prev[j - 1] + (ca != cb))
            if i > 1 and j > 1 and ca == b[j - 2] and a[i - 2] == cb:
                d[j] = min(d[j], prev2[j - 2] + 1)
        prev2 = prev
    return d[-1]


def _sounds(w):
    out = [""]
    for c in w:
        out = [o + r for o in out for r in _SOUNDS.get(c, c)][:64]
    return out


def grocery(word):
    """The one grocery a word unknown to the list was surely meant as; else the word as heard."""
    w = word.lower()
    if w in _ALIASES:
        return _ALIASES[w]
    if len(w) < 3 or not w.isalpha() or w in GROCERIES or w in _KEEP or w in _NOT_ITEM:
        return word
    most = 1 if len(w) <= 5 else 2
    best, hits = most + 1, []
    for v in GROCERIES:
        if abs(len(v) - len(w)) > most:
            continue
        d = min(_osa(s, v) for s in _sounds(w))
        if d > most:
            continue
        if d < best:
            best, hits = d, [v]
        elif d == best:
            hits.append(v)
    return hits[0] if len(hits) == 1 else word  # «panne»: pane or panna? kept as heard


def fix_item(item):
    """A thing to buy with each misheard word put right, quantities kept: "2 litri di watte" -> "2 litri di latte"."""
    return " ".join(grocery(w) for w in item.split())


def fix_call_args(name, raw):
    """The same correction for an add_todo / add_shopping_items the MODEL chose (bridge.to_chat, HANDOFF §12an): the arguments
    JSON back, items put right; anything else, or arguments that do not parse as expected, comes back untouched."""
    try:
        args = json.loads(raw or "{}")
    except ValueError:
        return raw
    if name == "add_todo" and isinstance(args, dict) and isinstance(args.get("item"), str):
        if "cose" in str(args.get("list") or "").lower():
            return raw  # "ritirare la posta" on the to-do list stays as said
        args["item"] = fix_item(args["item"])
    elif name == "add_shopping_items" and isinstance(args, dict) and isinstance(args.get("items"), list):
        args["items"] = [fix_item(i) if isinstance(i, str) else i for i in args["items"]]
    else:
        return raw
    return json.dumps(args, ensure_ascii=False)

# Svuota lista e storico (HANDOFF §12v). "Svuota la lista (della spesa)", "cancella tutta la lista", "cancella la spesa":
# CyberTick asks first (clear_shopping_list confirm false), the next utterance answers it. "Svuota i completati" is not this.
_SPESA = r"(?:la |tutta la |l'intera )?(?:mia |nostra )?(?:lista(?: (?:della |per la )?spesa)?|spesa)(?: intera)?"
_CLEAR = re.compile(rf"(?:svuota|svuotami|cancella|cancellami|elimina|azzera|pulisci|resetta) {_SPESA}"
                    rf"|(?:togli|cancella|elimina|leva) tutto (?:dalla|nella|sulla) (?:mia |nostra )?(?:lista(?: (?:della |per la )?spesa)?|spesa)")
CLEAR_ASK = "Vuoi davvero cancellare tutta la lista? Dimmi sì o no."
CLEAR_KEEP = "Ok, la lascio com'è."
# In the system prompt while CyberTick waits for that yes or no (ui/Shopping.kt ClearAsk.CONTEXT): the question alone in the
# history is not enough, after a silent follow-up the device no longer waits and the next command is a command again.
CLEAR_PENDING = "Domanda in sospeso: svuotare tutta la lista della spesa"
_CLEAR_YES = re.compile(r"(?:sì|si|certo|ok|okay|vai|confermo|esatto)(?: (?:sì|si|svuota|svuotala|cancella|cancellala|pure|grazie"
                        r"|vai|tutto|tutta|confermo|certo))*")
# "Rimetti la lista dell'ultima volta", "rimanda l'ultima lista": the last list sent to Telegram, from the history.
_LAST = r"(?:l'ultima lista|la lista dell'ultima volta|la spesa dell'ultima volta|l'ultima spesa|la lista di prima|la spesa di prima)"
_READD = re.compile(rf"(?:rimetti|rimettimi|ripristina|riaggiungi|rimetti in lista) {_LAST}(?: (?:in|nella) (?:lista|spesa))?")
_RESEND = re.compile(rf"(?:rimanda|rimandami|rimandala|reinvia|reinviami|manda di nuovo|mandami di nuovo|rinvia|rinviami) {_LAST}"
                     r"(?: (?:su|sulla|via|a|al) (?:telegram|me|gruppo|telefono))*")


def split_items(said, fix=True):
    """The things to buy in one phrase: "6 uova e due pacchi di pasta" -> ["6 uova", "due pacchi di pasta"]."""
    for dish in _ONE_ITEM:
        said = said.replace(dish, dish.replace(" e ", "\0"))
    out = []
    for part in _SEPARATOR.split(f" {said} "):
        item = re.sub(r"(?<=\d)\.(?=\d)", ",", _ARTICLE.sub("", part.strip().replace("\0", " e ")).strip())
        item = (fix_item(item) if fix else item)[:60]  # the grocery fix is for the shopping list only: "la posta" is not "pasta"
        if item and item.casefold() not in {i.casefold() for i in out}:
            out.append(item)
    return out[:20]


def _commas(raw, after):
    """A comma between things is an "e" (the cleaning drops commas), from the first add verb on; "2,5" stays a number."""
    m = after and re.search(after, raw, re.IGNORECASE)
    if after and not m:
        return raw
    at = m.end() if m else 0
    return raw[:at] + re.sub(r"(?<!\d),|,(?!\d)", " e ", raw[at:])


def _dictating(msgs):
    return any(m.get("role") == "system" and DICTATION in (m.get("content") or "") for m in msgs)


def _dictation_turn(raw):
    """One utterance while dictating: what it adds, or the end."""
    t = _DICTATION_LEAD.sub("", clean(_commas(raw, None)))  # "Alexa, basta" is "alexa e basta" here
    if not t or _DICTATION_DONE.fullmatch(t):
        return "call", _call("shopping_dictation", {"on": False})
    first = t.split()[0]  # a command or a question is not a thing to buy: "accendi la luce", "che ore sono?"
    if first in _COMMAND_VERBS or re.fullmatch(r"che|chi|cosa|come|quando|dove|quanto|quanti|quante|perch[eé]|qual\w*", first):
        return "say", "Non ho capito, ripeti?"
    items = [i for i in split_items(_DICTATION_TAIL.sub("", t)) if not set(i.casefold().split()) <= _NOT_ITEM]
    return ("call", _call("add_shopping_items", {"items": items})) if items else ("say", "Non ho capito, ripeti?")

# "Che tempo fa domani?" about this device's own place: TECHO5's weather tool, then said here. The
# model took two rounds for it (1.6 s + 2.5 s measured).
# A part of a day is that day: "domani mattina" is tomorrow's forecast, "oggi pomeriggio" today's.
_DAY_PARTS = {"domani mattina": "domani", "domattina": "domani", "domani pomeriggio": "domani", "domani sera": "domani",
              "oggi pomeriggio": "oggi", "questa sera": "stasera", "stanotte": "stasera", "stamani": "stamattina"}
_DAY_WORDS = "|".join(_DAY_PARTS) + "|oggi|domani|dopodomani|stasera|stamattina|adesso|ora|" + "|".join(_WEEKDAYS)
_WEATHER_ASK = (r"(?:che tempo (?:fa|farà|fara|ci sarà|ci sara)|com'è il tempo|come sarà il tempo|com e il tempo|"
                r"meteo|il meteo|le previsioni(?: del tempo| meteo)?|previsioni(?: del tempo| meteo)?|piove|pioverà|piovera)")
# Only about here: "quanti gradi ci sono in forno" must never become the weather of a town called Forno.
_WEATHER_HERE = (r"(?:sta piovendo|sta nevicando|com'è il meteo|com e il meteo|come sarà il meteo|come sara il meteo|nevica|nevicherà|nevichera"
                 r"|(?:fa|farà|fara) (?:bel tempo|brutto tempo|freddo|caldo)|(?:c'è|c'e|ci sarà|ci sara) (?:il )?sole"
                 r"|quanti gradi (?:ci sono|fa|farà|fara|ci saranno)|che temperatura (?:c'è|c'e|fa|farà|fara|ci sarà|ci sara)"
                 r"|(?:mi )?serve l'ombrello|devo (?:prendere|portare) l'ombrello)")
# "Domani piove?" as well as "piove domani?": the day may come first (it went to the model, ~5 s, 11 nov).
WEATHER = re.compile(rf"(?:(?P<day0>{_DAY_WORDS}) )?(?:{_WEATHER_ASK}|{_WEATHER_HERE})"
                     rf"(?: (?:di |per )?(?P<day>{_DAY_WORDS}))?(?: (?:qui|qua|fuori))?")


def weather_day(t):
    """The day word of a question about this device's own weather ("" for none), or None if it is not one."""
    m = WEATHER.fullmatch(t)
    if not m or (m["day0"] and m["day"]):
        return None
    day = m["day0"] or m["day"] or ""
    return _DAY_PARTS.get(day, day)


_WEATHER_AT = re.compile(rf"(?:(?P<d0>{_DAY_WORDS}) )?{_WEATHER_ASK}(?: (?:di |per )?(?P<d1>{_DAY_WORDS}))? (?:a|ad|per|in|su|di) "
                         rf"(?P<place>[a-zàèéìòù' ]+?)(?: (?:di |per )?(?P<d2>{_DAY_WORDS}))?")
_METEO_AT = re.compile(rf"meteo (?P<place>[a-zàèéìòù' ]+?)(?: (?P<d1>{_DAY_WORDS}))?(?P<d2>)")  # Alexa's "meteo Roma"
_NOT_PLACE = set("qui qua fuori casa weekend settimana giorni mattina sera pomeriggio notte stanotte stasera adesso ora "
                 "prossimo prossima prossimi questo questa fine a ad in di da su per brutto bello forte dirotto montagna".split()) | set(_DAY_WORDS.split("|"))
_SCREEN = re.compile(r"(?:mostra|mostrami|fammi vedere|visualizza|apri) (?:sullo schermo )?(?:il |la |le |l')?"
                     r"(?P<p>meteo|previsioni(?: del tempo)?|tempo|radar(?: della pioggia| meteo)?"
                     r"|mappa (?:della pioggia|del meteo|meteo)|calendario|agenda)(?: sullo schermo)?")
_SCREEN_PAGE = {"meteo": "weather", "previsioni": "weather", "tempo": "weather", "radar": "radar", "mappa": "radar",
                "calendario": "calendar", "agenda": "calendar"}
# "Apri le telecamere", "vai alla spesa": CyberTick's open_screen (PAGES-SPEC §8); meteo and radar stay _SCREEN's.
_OPEN = re.compile(r"(?:apri(?:mi)?|mostra(?:mi)?|fammi vedere|(?:vai|portami|torna|passa) (?:a|al|alla|alle|ai|su|sulla|sulle|nella|nelle)) "
                   r"(?:le |la |il |i |l')?(?:(?:pagina|schermata) (?:delle |della |dei |del |di )?)?"
                   r"(?P<x>luci|telecamere|ricette|(?:lista della )?spesa|timer|sveglie|scene|radio|energia|impostazioni|casa|home)")
_OPEN_SCREEN = {"casa": "home", "sveglie": "timer", "lista della spesa": "spesa"}
# "Come si fa il ragù?", "la ricetta della carbonara", "come preparo le lasagne": CyberTick's show_recipe (§12aa), the
# page opens at once and the model writes the ingredients and steps after. "Come si fa a ..." is not a dish.
# STT slips (12 nov: "come si fa la carbonara" heard "cosa si fa a carbonara"): the lead may be cosa/con, the article may be
# a bare "a", "come fare il tiramisù". Those shapes, and any name with no article, are taken only if _is_food(name).
_RECIPE_HOW = re.compile(r"(?:(?:sai|dimmi|vorrei sapere|voglio sapere|mi spieghi|spiegami|mi insegni|insegnami) )?"
                         r"(?:(?P<lead>come|cosa|con|cone|che cosa) (?:s[iì] (?:fa|fanno|prepara|preparano|cucina|cucinano)(?: a (?:fare|preparare|cucinare))?"
                         r"|(?:faccio|posso|devo|dovrei|potrei) (?:a )?(?:fare|preparare|cucinare)|preparo|cucino|faccio)"
                         r"|(?P<inf>come (?:fare|preparare|cucinare))|insegnami a (?:fare|preparare|cucinare))"
                         r"(?: (?P<art>il|lo|la|i|gli|le|dei|degli|delle|del|dello|della) | (?P<el>(?:l|dell)')| (?P<bare>a|ad|al|alla|allo|ai|alle|agli|all') | )(?P<name>.+)")
_RECIPE_OF = re.compile(r"(?:(?:dammi|mostrami|mostra|fammi vedere|fai vedere|apri|leggimi|trovami|cercami|cerca|trova|mi dai|ci dai"
                        r"|dare|darmi|voglio|vorrei) )?(?:la |una )?ricetta (?:(?P<prep>del|dello|della|dei|degli|delle|di|per(?: fare| preparare)?(?: il| lo| la| i| gli| le)?) "
                        r"|(?P<el>dell'|per l')|(?P<bare>))(?P<name>.+)")
# Cooking mode's "passo avanti", "torna indietro", "ripeti il passo": CyberTick's recipe_step, here instead of a ~5 s model
# round (12 nov). Only with recipe_step offered; with no recipe open the device's error goes to the model.
_STEP = {"next": re.compile(r"(?:(?:vai |passa )?(?:al )?(?:passo |step )?(?:avanti|successivo|seguente|dopo)|(?:vai |passa )?al (?:passo|prossimo) (?:successivo|seguente)"
                            r"|(?:il )?prossimo passo|(?:vai |passa )?al prossimo(?: passo)?|passo dopo|next)"),
         "previous": re.compile(r"(?:(?:torna |vai )?(?:al )?(?:passo )?(?:indietro|precedente)|(?:torna |vai )?al passo (?:prima|precedente)|passo prima)"),
         "repeat": re.compile(r"(?:ripeti|rileggi|rileggimi|ripetimi|leggi|leggimi)(?: il| questo| quel)? passo|a che passo (?:sono|siamo)"),
         "start_timer": re.compile(r"(?:avvia|fai partire|parti con|metti) (?:il )?timer (?:del|di questo) passo"),
         "ingredients": re.compile(r"(?:(?:quali|che) (?:sono gli )?ingredienti(?: servono| ci vogliono| ci sono| uso| mi servono)?|(?:mostra|mostrami|fammi vedere|"
                                   r"fai vedere|apri|leggi|leggimi|elenca)(?: gli| la lista degli| l'elenco degli)? ingredienti|(?:gli )?ingredienti)")}
_NOT_DISH = re.compile(r"\b(?:timer|sveglia|allarme|luc[ei]|lampad\w*|lavatrice|lavastoviglie|forno|frigo\w*|tv|televisione|radio"
                       r"|wifi|backup|telefono|cellulare|app|nodo|cravatta|letto|bucato|spesa|lista|soldi|compiti|video|foto|sito|password"
                       r"|medic[ao]|dottore|farmacia)\b")
_DI_BARE = {"al": "del ", "alla": "della ", "allo": "dello ", "ai": "dei ", "alle": "delle ", "agli": "degli "}
_DI = {"il": "del ", "lo": "dello ", "la": "della ", "i": "dei ", "gli": "degli ", "le": "delle "}
# Dishes and ingredients as Parakeet writes them (nouns, singular or plural: _stem folds vowel endings), the words of cooking,
# and the saved cookbook's own titles (_cookbook). Only to confirm an ambiguous "cosa si fa a ...": not a dictionary of food.
_FOOD = set("""pasta pastasciutta spaghetti spaghettata tagliatelle fettuccine pappardelle tagliolini linguine pici strozzapreti maltagliati tortelli culurgiones malloreddus cavatelli pizzoccheri passatelli canederli casoncelli bucatini rigatoni penne
fusilli farfalle orecchiette trofie paccheri gnocchi gnocchetti ravioli tortellini tortelloni cappelletti agnolotti lasagna cannelloni
risotto riso polenta carbonara amatriciana gricia cacio pepe arrabbiata puttanesca norma pesto ragu bolognese sugo salsa passata
pomodoro pomodori besciamella soffritto brodo minestra minestrone zuppa vellutata crema pizza focaccia piadina pane panino panini
tramezzino bruschetta crostini crostata torta tiramisu panna cotta cheesecake budino gelato sorbetto biscotti biscotto cookies muffin
plumcake ciambellone ciambella pancake pancakes crepes frittelle frittella bignè bigne cannoli cassata sfogliatella babà panettone pandoro
colomba tarallini torrone zabaione marmellata confettura nutella cioccolato cacao caffe moka cappuccino te tisana frullato smoothie
spremuta succo limonata aperitivo spritz cocktail frittata omelette uovo uova pollo tacchino manzo vitello maiale agnello coniglio salsiccia
salsicce hamburger bistecca costata cotoletta milanese scaloppine arrosto spezzatino polpette polpettone involtini saltimbocca parmigiana
melanzane zucchine peperoni patate patatine carote cipolle cipolla aglio spinaci broccoli cavolfiore cavolo funghi carciofi asparagi
piselli fagioli ceci lenticchie fave insalata verdure verdura frutta mela mele pere banane arance limone limoni fragole lamponi pesche
albicocche uva ananas noci mandorle nocciole pistacchio pinoli pesce tonno salmone merluzzo baccala acciughe alici sardine gamberi gamberetti
calamari polpo cozze vongole frittura sushi riso sale zucchero farina lievito burro olio latte yogurt formaggio mozzarella parmigiano
pecorino ricotta mascarpone prosciutto speck pancetta guanciale salame mortadella bresaola frittatina arancini supplì supplii panzerotti
calzone calzoni piadine tigelle crescia casatiello pastiera struffoli zeppole castagnaccio panforte ricciarelli cantucci amaretti
bagnacauda fonduta raclette tartare carpaccio vitello tonnato caponata ratatouille hummus falafel kebab burrito tacos guacamole
maionese ketchup senape aceto marinata impasto pastella ripieno glassa ganache caramello meringa lasagne tortino sformato quiche
focaccine pinsa trancio panino toast sandwich hotdog panzanella ossobuco ossibuchi ribollita pappa cecina farinata frico
cassoeula vincisgrassi crescentine caciucco cacciucco brasato peposo trippa lampredotto""".split())
_COOK = set("""ricetta ricette cuocere cuoce cuocio cuociamo cottura cucinare cucina preparare friggere lessare bollire arrostire infornare
impastare soffriggere rosolare marinare stufare grigliare""".split())
_CK_STOP = {"il", "lo", "la", "i", "gli", "le", "un", "uno", "una", "di", "del", "dello", "della", "dei", "degli", "delle", "a", "ad", "al",
         "alla", "allo", "ai", "alle", "agli", "e", "con", "per", "in", "da", "su", "all", "dell", "l"}


def _fold(w):
    return "".join(c for c in unicodedata.normalize("NFD", w.lower()) if unicodedata.category(c) != "Mn")


def _stem(w):
    w = _fold(w)
    return w[:-1] if len(w) > 3 and w[-1] in "aeiou" else w


_FOOD_STEMS = {_stem(w) for w in _FOOD}
_cook_cache = (0.0, frozenset())


def _cookbook():
    """The word stems of the saved recipes' titles (RECIPES_DIR, the cucina-app folder mounted read-only), 60 s cache."""
    global _cook_cache
    if time.monotonic() - _cook_cache[0] < 60:
        return _cook_cache[1]
    stems = set()
    for f in sorted(Path(os.environ.get("RECIPES_DIR", "/recipes")).glob("*.json"))[:200]:
        try:
            title = json.loads(f.read_text(encoding="utf-8")).get("title") or ""
        except (OSError, ValueError, AttributeError):
            continue
        stems |= {_stem(w) for w in re.findall(r"[^\W\d_]{4,}", title) if _fold(w) not in _CK_STOP}
    _cook_cache = (time.monotonic(), frozenset(stems))
    return _cook_cache[1]


def _is_food(name):
    """Is the first content word of `name` a dish, an ingredient or a cooking word, or one of the cookbook's own ("torta di
    mele", "spaghetti alla carbonara"; "cambio dell'olio" is not). A slip such as "carbonera" counts: one close spelling, 6+ letters."""
    w = next((w for w in re.findall(r"[^\W\d_]+", name.lower()) if _fold(w) not in _CK_STOP), None)
    if w is None:
        return False
    s, book = _stem(w), _cookbook()
    return _fold(w) in _COOK or s in _FOOD_STEMS or s in book or (len(s) >= 6 and bool(difflib.get_close_matches(s, _FOOD_STEMS | book, 1, 0.86)))


def recipe_ask(t):
    """(dish, "della carbonara") for a cleaned "come si fa la carbonara" / "ricetta della carbonara", else None."""
    m = _RECIPE_HOW.fullmatch(t) or _RECIPE_OF.fullmatch(t)
    if not m:
        return None
    g = m.groupdict()
    name = re.sub(r" per (?:\d+|due|tre|quattro|cinque|sei|otto|dieci) persone$", "", m["name"]).strip()
    # "come si fa una frittata": un/una/uno is an article too, but not a sure one ("come si fa una domanda")
    one = re.match(r"(un|uno|una) |(un')", name) if not (g.get("art") or g.get("el") or g.get("bare")) else None
    if one:
        name = name[one.end():].strip()
    words = name.split()
    if not 2 <= len(name) <= 60 or len(words) > 6 or (_NOT_DISH.search(name) and not _is_food(name)) or \
            words[0] in ("a", "ad", "per", "con", "se", "che", "quando", "questo", "questa", "così", "cosa", "una", "un"):
        return None
    # only "ricetta ..." and "cucina/cucino/cucinare ..." with an article are sure; "come si fa il nodo" / "come preparo la
    # valigia" and every slip of the recogniser's (other lead, bare "a", infinitive, no article) must also name a food.
    # An unknown dish then goes to the model, which has show_recipe itself.
    said = t[:m.start("name")]
    # "ricetta" alone is not sure either: "la ricetta della felicità / del successo" (review of v26)
    sure = (g.get("lead") or "come") == "come" and not g.get("bare") and not one and bool(g.get("art") or g.get("el") or g.get("prep")) and \
        bool(re.search(r"\bcucin", said))
    if not sure and not _is_food(name):
        return None
    prep = g.get("prep") or ""
    if g.get("el") or (one and one.group(2)):
        di = "dell'"
    elif one:
        di = {"una": "della ", "uno": "dello "}.get(one.group(1), "dello " if re.match(r"(?:s[^aeiou]|z|gn|ps|x|y)", name) else "del ")
    elif g.get("bare") in _DI_BARE:
        di = _DI_BARE[g["bare"]]
    elif g.get("art") or prep.startswith("per "):
        di = _DI.get(g.get("art") or prep.split()[-1], "di ")
    else:
        di = "di " if prep in ("", "di", "per", "per fare", "per preparare") else prep + " "
    return name, di + name


# "Mostra l'ingresso", "fammi vedere la telecamera del retro": CyberTick's show_camera (CAMERAS-PLAN §11). Never "apri":
# "apri la porta/il cancello" are not cameras. The device checks the name against its own cameras.
_CAMERA = re.compile(r"(?:mostra(?:mi)?|fammi vedere|fai vedere|vediamo) (?:la )?(?:(?:(?:tele|video)?camera) (?:dell'|del |della |dello |di |d')?|l'|il |lo |la )?"
                     r"(?P<cam>ingresso|retro|giardino|cortile|garage|terrazzo|balcone|entrata)")
_CALENDAR = re.compile(r"(?:(?:(?:che )?cosa|che) (?:ho|c'è|c'e|abbiamo) (?:in|nel|nella|sul|sulla) (?:mia |mio )?(?:agenda|calendario)"
                       r"|(?:che|quali) (?:impegni|appuntamenti) (?:ho|abbiamo|ci sono)|ho (?:degli |qualche )?(?:impegni|appuntamenti)"
                       r"|quali sono i (?:miei )?(?:impegni|appuntamenti)|(?:il mio |la mia )?(?:agenda|calendario))"
                       rf"(?: (?:di |per |della |nella )?(?P<d>oggi|domani|dopodomani|questa settimana|in settimana|{'|'.join(_WEEKDAYS)}))?")
_CALL_DEVICE = re.compile(rf"(?P<verb>{_any(_CALL_WORDS)}) (?:la |il |lo |l'|in )?(?P<who>[a-zàèéìòù']+(?: [a-zàèéìòù']+){{0,2}})")
# Read-only: the answer lists what is on (homeassistant.accese), nothing is switched.
_LIGHTS_ON = re.compile(r"(?:(?:quali|che|quante) luci (?:sono|ci sono|hai|ho|ho lasciato|abbiamo lasciato|sono rimaste|sono ancora) (?:accese|acceso)"
                        r"|quali sono le luci accese|(?:ci sono|sono) (?:delle |altre |ancora )?(?:le )?luci accese|(?:le )?luci (?:sono )?accese"
                        r"|sono accese (?:delle |le |altre )?luci|c'(?:è|e) (?:qualche |una |ancora )?luce accesa"
                        r"|(?:ho lasciato|è rimasta|e rimasta) (?:accesa )?(?:qualche |una )?luce(?: accesa)?"
                        r"|le luci sono tutte spente|sono tutte spente le luci)(?: in casa| di casa)?")  # not "è tutto spento": plugs, machines
_LIGHT_IS = re.compile(r"(?P<a>[\w' ]+?) (?:è|e) (?:ancora )?(?P<s>accesa|acceso|spenta|spento)"
                       r"|(?:è|e) (?:ancora )?(?P<s2>accesa|acceso|spenta|spento) (?P<a2>[\w' ]+)")


EN_DAY = {it: en for it, en in zip(local.GIORNI, local.EN_DAYS)} | {
    it.replace("ì", "i"): en for it, en in zip(local.GIORNI, local.EN_DAYS)}


def _day(word, d):
    """An Italian day word -> TECHO5's weather_elsewhere date ("", "today", "Saturday", YYYY-MM-DD), or None."""
    if not word:
        return ""
    word = _DAY_PARTS.get(word, word)
    if word in ("oggi", "adesso", "ora", "stasera", "stamattina"):
        return "today"
    if word == "domani":
        return "tomorrow"
    if word == "dopodomani":
        return (d + datetime.timedelta(days=2)).isoformat() if d else None
    return EN_DAY[word]


def _iso(word, d):
    """An Italian day word -> YYYY-MM-DD from the device's date: a weekday is the next one, today included."""
    if d is None:
        return None
    if word in (None, "oggi"):
        return d.isoformat()
    if word in ("domani", "dopodomani"):
        return (d + datetime.timedelta(days=1 if word == "domani" else 2)).isoformat()
    want = local.EN_DAYS.index(EN_DAY[word])
    return (d + datetime.timedelta(days=(want - d.weekday()) % 7)).isoformat()


# ---- lights

# "Accendi la luce della cucina", "spegni tutte le luci", "accendi il soggiorno al 50 per cento": Home
# Assistant lights, which TECHO5 has no tool for, so the bridge switches them and says the outcome.
_LIGHT = re.compile(rf"(?P<verb>{_any(_ON_WORDS + _OFF_WORDS)}) (?P<name>[\w' ]+?)(?: al (?P<pct>\d+|[a-z]+)(?: per ?cento)?)?")


def _light(m):
    """The spoken outcome, or None for the model: an ambiguous name, two things at once, or an unknown or
    unreachable name the user did not call a light ("accendi la radio")."""
    on, name, pct = m.group("verb") in _ON_WORDS, m.group("name"), m.group("pct")
    if not on:  # giro 3: "spegni le luci accese" is every light, not one called "accese"
        name = re.sub(r"^(?:tutte )?le luci (?:ancora |rimaste )?accese\b", "tutte le luci", name)
    if pct is not None:
        pct = number(pct)
        if not on or pct is None or not 1 <= pct <= 100:
            return None
    if re.search(r"\b(?:e|tra|fra|dopo|per|quando|se|appena|alle|anzi|no|non)\b|\d+ (?:minut|second|or)", name):
        return None  # two things, or a delay or condition: "spegni la luce tra 10 minuti"
    kind, said = homeassistant.comanda(name, on, pct)
    if kind == "many" or (kind in ("missing", "down") and not re.search(r"\b(?:luc[ei]|lampad\w*)\b", name)):
        return None
    return said


def _light_state(t):
    if _LIGHTS_ON.fullmatch(t):
        return homeassistant.accese()
    m = _LIGHT_IS.fullmatch(t)
    name = m and (m["a"] or m["a2"])
    if not name or re.search(r"\be\b", name):
        return None
    return homeassistant.stato(name, (m["s"] or m["s2"]).startswith("acces"))


# "Quanto manca alla lavatrice?", "la lavatrice ha finito?": washer and dryer from cucina-app's status.json (§12at), no model.
_APPL = r"(?P<m>lavatrice|asciugatrice)"
_APPL_LEFT = re.compile(r"(?:quanto (?:tempo )?manca(?: ancora)? (?:alla |all'|all )|tra quanto (?:finisce|termina|ha finito) (?:la |l'|l )|"
                        r"quando (?:finisce|termina) (?:la |l'|l )|a che punto (?:è|e) (?:la |l'|l )|quanto (?:ci )?(?:mette|metterà|vuole|vorrà) ancora (?:la |l'|l ))"
                        + _APPL + r"(?: ancora)?")
_APPL_DONE = re.compile(r"(?:(?:la |l'|l )" + _APPL.replace("?P<m>", "?P<a>") + r" (?:ha|è|e) (?:già |ancora )?(?:finito|finita|terminato|terminata)"
                        r"|(?:ha|è|e) (?:già )?(?:finito|finita|terminato|terminata) (?:la |l'|l )" + _APPL.replace("?P<m>", "?P<b>") +
                        r"|(?:la |l'|l )?" + _APPL.replace("?P<m>", "?P<c>") + r" (?:finita|finito|terminata))")


_APPL_START = re.compile(r"(?:(?:a che ora|quando|tra quanto) (?:parte|inizia|comincia|partirà|inizierà|parte ancora) (?:la |l'|l )" + _APPL +
                         r"|(?:a che ora|quando) (?:la |l'|l )" + _APPL.replace("?P<m>", "?P<n>") + r" (?:parte|inizia|comincia|partirà|inizierà)"
                         r"|(?:la |l'|l )" + _APPL.replace("?P<m>", "?P<q>") + r" (?:a che ora|quando) (?:parte|inizia|comincia)"
                         r"|(?:la |l'|l )" + _APPL.replace("?P<m>", "?P<o>") + r" (?:è|e) (?:programmata|programmato|in partenza ritardata)"
                         r"|quanto manca alla partenza (?:della |dell'|dell )" + _APPL.replace("?P<m>", "?P<p>") + r")")


def _hm(iso):
    return f"{iso[11:13].lstrip('0') or '0'}:{iso[14:16]}"


def _dur(m):
    h, mi = divmod(int(m), 60)
    return " e ".join(([f"{h} ora" if h == 1 else f"{h} ore"] if h else []) + ([f"{mi} minuto" if mi == 1 else f"{mi} minuti"] if mi or not h else []))


def _when(iso, ref, pre="alle"):
    """«alle 5:01» / «domani alle 5:01»: the day only when it is not the day of the reading (the end is always «verso le 7:51»)."""
    return ("domani " if pre == "alle" and iso[:10] > ref[:10] else "") + f"{pre} {_hm(iso)}"


def _scheduled(art, name, to, a, left, done):
    """A delayed start: when it starts (and in how long) and when it should end; it asks about the start, the time left or whether it is done."""
    mins = round((datetime.datetime.fromisoformat(a["starts_at"]).timestamp() - time.time()) / 60)
    start = f"parte {_when(a['starts_at'], a['updated_at'])}"
    fine = f" e finisce {_when(a['ends_at'], a['updated_at'], 'verso le')}" if a.get("ends_at") else ""
    if left and not done:
        return f"{to.capitalize()} mancano {_dur(mins)} alla partenza: {start}{fine}." if mins > 1 else f"{art}{name} sta per partire{fine}."
    return (f"No, {art.lower()}{name} non è ancora partita: " if done else f"{art}{name} ") + f"{start}{'' if mins <= 1 else ' (tra ' + _dur(mins) + ')'}{fine}."


def appliance_ask(t):
    """The spoken answer about the washer or dryer ("Quanto manca alla lavatrice?" / "La lavatrice ha finito?"), or None when the text is
    not about them. The numbers are the server's (status.json, refreshed every 30 s); a stale or missing file says so."""
    left, done, start = _APPL_LEFT.fullmatch(t), _APPL_DONE.fullmatch(t), _APPL_START.fullmatch(t)
    if not (left or done or start):
        return None
    dryer = "asciugatrice" in t
    art, name, of, to = ("L'", "asciugatrice", "dell'asciugatrice", "all'asciugatrice") if dryer else ("La ", "lavatrice", "della lavatrice", "alla lavatrice")
    try:
        with open(os.path.join(os.environ.get("APPLIANCES_DIR", "/appliances"), "status.json"), encoding="utf-8") as f:
            view = json.load(f)
        a = next(x for x in view["appliances"] if x["id"] == ("dryer" if dryer else "washer"))
        if time.time() - view["at"] > 300:
            raise ValueError("stale")
    except (OSError, ValueError, KeyError, StopIteration, TypeError):
        return f"Non riesco a leggere lo stato {of}."
    st, rem = a["state"], a["remaining_min"]
    if st == "scheduled" and a.get("starts_at"):
        return _scheduled(art, name, to, a, left, done)
    if start:
        if st in ("running", "paused"):
            return f"{art}{name} è già partita" + (f": finisce alle {_hm(a['ends_at'])}." if a["ends_at"] else ".")
        if st == "done":
            return f"{art}{name} ha già finito alle {_hm(a['done_at'])}."
        return f"Non riesco a leggere lo stato {of}." if st == "offline" else f"{art}{name} non ha una partenza programmata."
    if st in ("running", "paused"):
        mancano = "sta per finire" if rem == 0 else f"mancano {_dur(rem)}" + (f", finisce alle {_hm(a['ends_at'])}" if a["ends_at"] else "")
        if done:
            return f"No, {art.lower()}{name} è {'in pausa' if st == 'paused' else 'ancora in funzione'}: {mancano}."
        return f"{art}{name} è in pausa: {mancano}." if st == "paused" else (
            f"{art}{name} {mancano}." if rem == 0 else f"{to.capitalize()} {mancano}.")
    if st == "done":
        when = ("" if a["done_at"][:10] == a["updated_at"][:10] else "ieri ") + "alle " + _hm(a["done_at"])
        return f"Sì, {art.lower()}{name} ha finito {when}." if done else f"{art}{name} ha già finito {when}."
    if st == "offline":
        return f"Non riesco a leggere lo stato {of}."
    return f"{art}{name} non è in funzione e non risultano cicli recenti."


def _clock(msgs):
    """"Sono le 17:20." from the time TECHO5 puts in its own system prompt (assistant.go)."""
    for m in msgs:
        if m.get("role") == "system":
            hit = re.search(r"\b(\d{1,2}):(\d{2}) (AM|PM)\b", m.get("content", ""))
            if hit:
                h, mi = int(hit.group(1)) % 12 + (12 if hit.group(3) == "PM" else 0), int(hit.group(2))
                said = {0: "È mezzanotte", 12: "È mezzogiorno", 1: "È l'una", 13: "È l'una"}.get(h, f"Sono le {h}")
                return said + ((f":{mi:02d}." if said.startswith("Sono") else f" e {mi}.") if mi else ".")
    return None


# ---- the turn

_YES = {"sì", "si", "certo", "esatto", "confermo", "sì esatto", "si esatto", "sì certo", "si certo", "giusto",
        "proprio così", "va bene", "ok", "okay", "sì sì", "si si", "sì confermo", "si confermo", "sì proprio"}


_COMMAND_VERBS = {w for group in (_SET_WORDS, _CANCEL_WORDS, _ON_WORDS, _OFF_WORDS, _PLAY_WORDS, _CALL_WORDS)
                  for phrase in group for w in phrase.split()[:1]}


def _label_ok(label):
    """A timer's name, not a second duration or command run into it: no number (but "una"), no command verb."""
    words = label.split()
    return not any(w in _COMMAND_VERBS or (number(w) is not None and w not in ("un", "uno", "una")) for w in words)


def _intent(t, msgs, offered, fuzzy=False):
    """("call", tool_call), ("say", text), ("ask", question, name, args) or None for the cleaned text `t`."""
    can = offered.__contains__
    # 6 dec: «Alexa, stop. Alexa, stop» (said over a ring) came out as "stop alexa stop" and got "Non ho capito". The wake word
    # inside the sentence and a repeated word are dropped, only when what is left is a plain stop or cancel.
    d = re.sub(r"\b((?:\w+ ){0,2}?\w+)(?: \1)+\b", r"\1", re.sub(rf"\s*\b(?:{_WAKE_NAMES})\b\s*", " ", t).strip())
    if d != t and (_STOP.fullmatch(d) or _CANCEL.fullmatch(d)):
        t = d
    if can("start_timer"):
        for rx in (_TIMER, _TIMER_LABEL_FIRST, _TIMER_BARE, _TIMER_CUT):
            if (m := rx.fullmatch(t)) and (seconds := _duration(m["dur"])) and not (rx is _TIMER_CUT and (_answered(msgs) or seconds > 3600)):
                label = (m.groupdict().get("label") or "").strip()
                if not _label_ok(label):
                    return None  # "per la pasta e 5 per il sugo": two timers, or a timer and something else
                return "call", _call("start_timer", {"seconds": seconds, "label": label})
    if can("cancel_timers") and (m := _CANCEL.fullmatch(t)):
        label = (m["label"] or "").strip()
        every = not label and (m["all"] or "") in ("i ", "tutti i ", "tutti ")  # plural only; the singular leaves the app to ask
        what = f"il timer {label}" if label else "tutti i timer" if every else "il timer"
        return _act(m["verb"], fuzzy, f"Intendi annullare {what}?", "cancel_timers", {"label": label} | ({"all": True} if every else {}))
    if can("list_timers") and re.fullmatch(rf"{_any(_CANCEL_WORDS)} il (?:timer|time) (?:di|da) (?P<d>.+)", t) and _duration(t.split(" ", 4)[-1]):
        return "call", _call("list_timers", {})  # which one? never cancel them all
    if can("stop") and _STOP.fullmatch(t):
        return "call", _call("stop", {})
    if can("list_timers") and _TIMERS.fullmatch(t):
        return "call", _call("list_timers", {})
    if can("set_volume") and (level := _volume(t, msgs)) is not None:
        return "call", _call("set_volume", {"level": level})
    if can("set_alarm") and (args := _alarm(t)):
        return "call", _call("set_alarm", args)
    if can("list_alarms") and _ALARMS.fullmatch(t):
        return "call", _call("list_alarms", {})
    if can("delete_alarm") and (m := _DELETE_ALARM.fullmatch(t)):
        if not (m["noon"] or m["hh"] or m["h"]):  # "cancella la sveglia": TECHO5 deletes it if it is the only one
            return _act(m["verb"], fuzzy, "Intendi cancellare la sveglia?", "delete_alarm", {})
        got = _clock_of(m)
        time = got and _alarm_time(*got)
        if not time:
            return None
        h, mi = as24(time)
        return _act(m["verb"], fuzzy, f"Intendi cancellare la sveglia {local.ora(h, mi, 'di')}?", "delete_alarm",
                    {"time": f"{h:02d}:{mi:02d}"})
    if can("play_news") and (m := _NEWS.fullmatch(t)):
        return "call", _call("play_news", {"source": (m["src"] or "").strip()})  # before the radio: "giornale radio"
    if can("play_radio") and (m := _RADIO.fullmatch(t)) and not set(m["st"].split()) & _NOT_STATION:
        return "call", _call("play_radio", {"station": m["st"]})
    if can("shopping_dictation") and _DICTATE.fullmatch(t):
        return "call", _call("shopping_dictation", {"on": True})
    if can("clear_shopping_list") and _CLEAR.fullmatch(t):
        return "call", _call("clear_shopping_list", {"confirm": False})
    if can("last_shopping_list") and (_READD.fullmatch(t) or _RESEND.fullmatch(t)):
        return "call", _call("last_shopping_list", {"action": "readd" if _READD.fullmatch(t) else "resend"})
    if (m := _ADD.fullmatch(t) or _ADD_AFTER.fullmatch(t)) and not _FEW.fullmatch(m["item"]):
        items = split_items(m["item"], fix=_list_name(m["list"]) != "cose da fare")
        if len(items) > 1 and can("add_shopping_items") and _list_name(m["list"]) != "cose da fare":
            return "call", _call("add_shopping_items", {"items": items})
        if can("add_todo") and len(items) == 1 and items[0] not in ("sveglia", "timer", "radio"):
            return "call", _call("add_todo", {"item": items[0], "list": _list_name(m["list"])})
    if can("read_todo") and (m := _READ.fullmatch(t)):
        return "call", _call("read_todo", {"list": _list_name(m["list"] or "spesa")})
    if can("send_shopping_list") and (m := _SEND.fullmatch(t)) and (m["what"] or "telegram" in m["where"]):
        return "call", _call("send_shopping_list", {})
    if can("weather") and weather_day(t) is not None:
        return "call", _call("weather", {})
    if can("weather_elsewhere") and (m := _WEATHER_AT.fullmatch(t) or _METEO_AT.fullmatch(t)) and \
            len(days := [d for d in (m.groupdict().get("d0"), m["d1"], m["d2"]) if d]) <= 1:
        place = m["place"].strip()
        date = _day(days[0] if days else None, local.today(msgs))
        if date is not None and len(place.split()) <= 3 and not set(place.split()) & _NOT_PLACE:
            return "call", _call("weather_elsewhere", {"place": place.title(), "date": date})
    if can("show_on_screen") and (m := _SCREEN.fullmatch(t)):
        return "call", _call("show_on_screen", {"page": _SCREEN_PAGE[m["p"].split()[0]]})
    if can("open_screen") and (m := _OPEN.fullmatch(t)):
        return "call", _call("open_screen", {"screen": _OPEN_SCREEN.get(m["x"], m["x"])})
    if can("show_camera") and (m := _CAMERA.fullmatch(t)):
        return "call", _call("show_camera", {"camera": m["cam"]})
    if can("recipe_step") and (step := next((k for k, rx in _STEP.items() if rx.fullmatch(t)), None)):
        return "call", _call("recipe_step", {"action": step})
    if can("show_recipe") and (r := recipe_ask(t)):
        return "call", _call("show_recipe", {"name": r[0]})
    if can("calendar") and (m := _CALENDAR.fullmatch(t)):
        d, word = local.today(msgs), m["d"]
        if word in ("questa settimana", "in settimana"):
            return ("call", _call("calendar", {"date": d.isoformat(), "days": 7})) if d else None
        date = _iso(word, d)
        return ("call", _call("calendar", {"date": date, "days": 1})) if date else None
    if can("call_device") and (m := _CALL_DEVICE.fullmatch(t)):
        who = m["who"]
        return _act(m["verb"], fuzzy, f"Intendi chiamare {who}?", "call_device", {"who": who})
    if said := appliance_ask(t):
        return "say", said
    if homeassistant.config():
        if said := _light_state(t):
            return "say", said
        if not fuzzy and (m := _LIGHT.fullmatch(t)) and (said := _light(m)):  # a misheard verb ("spingi") never switches
            return "say", said
    if _TIME.fullmatch(t) and (said := _clock(msgs)):
        return "say", said
    if _WHERE.fullmatch(t) and (said := _clock(msgs)):
        place = replies._place(msgs)
        return "say", (f"Sei a {place}. " if place else "") + said
    return None


def _list_name(said):
    """TECHO5's add_todo/read_todo "list" (its words must all be in the list's name): "" for any list."""
    if "spesa" in said or said == "shopping list":
        return "spesa"
    return "" if said == "lista" else "cose da fare"


def _confirmed(msgs, offered):
    """The call a "sì" confirms: the command before our own "Intendi ...?", parsed again."""
    if len(msgs) < 3 or msgs[-2].get("role") != "assistant" or msgs[-3].get("role") != "user":
        return None
    asked = msgs[-2].get("content") or ""
    if not asked.startswith("Intendi "):
        return None  # re-parsing a light command would call Home Assistant again
    t = clean(msgs[-3].get("content") or "")
    for text, fuzzy in ((t, False), (_fix_verb(t), True)):
        hit = text and _intent(text, msgs[:-2], offered, fuzzy)
        if hit and hit[0] == "ask" and hit[1] == asked:
            return _call(hit[2], hit[3])
    return None


# §12bd: Parakeet's slips on real commands (cybertick/docs/STT-ANALYSIS-1116.md §1.1), put right before routing only:
# a text that still matches nothing goes to the model as it was heard.
_SLIPS = [(re.compile(r"^(?:io|mi|si|vi|ti|ci) (?:passo|posso|posta|pasto|posto) (?=(?:un |il |una |la |l')?(?:timer|time|sveglia|allarme)\b)"), "imposta "),
          (re.compile(r"\b(?:timing|timmer|taimer|tymer)\b"), "timer"),
          (re.compile(r"\btempo fai\b(?: non?$)?"), "tempo fa"),  # "Che tempo fai, non?"
          # 14 nov: "fai tempo pausa" got a 1-minute timer from the model, cancelled 9 s later for "che tempo fa domani"
          (re.compile(r"^fai tempo(?: \w+)?$"), "che tempo fa"),
          (re.compile(r"\ba carbonara\b"), "la carbonara")]
# Before a set verb, only the user's false start ("mi ascolti? ascolti? imposta timer di 4 minuti"), never a negation or condition.
_SET_AT = re.compile(rf"\b{_any(_SET_WORDS)} ")
# Giro 3: only the words of a false start, so no question ("come si imposta..."), negation ("non mettere..."), condition
# ("se piove..."), other order ("cancella il timer imposta...") nor someone else ("lui imposta...", "la nonna imposta...").
_FALSE_START = set("mi ti gli ci ascolti ascolta ascoltami mi senti senti scusa scusami eh ehm ehi ah oh beh allora ok okay dai "
                   "aspetta ecco ma cioè alexa alex".split())


# Giro 3: switch verbs Parakeet mishears (13-15 nov, and what _fix_verb used to take), put right only before a light's own
# name: homeassistant.find, a read. "spingi scabuzzino", "spingi il carrello" stay as heard.
_LIGHT_SLIPS = {"spingi": "spegni", "sbegni": "spegni", "spenghi": "spegni", "spegli": "spegni", "spegnì": "spegni",
                "accedi": "accendi", "accenni": "accendi", "accendì": "accendi"}


def _slips(t):
    for rx, to in _SLIPS:
        t = rx.sub(to, t)
    verb, _, name = t.partition(" ")
    if verb in _LIGHT_SLIPS and name and homeassistant.config():
        found, every = homeassistant.find(name)
        q = homeassistant._stem(homeassistant._words(name))
        if found and all(e["id"].startswith("light.") for e in found) and (every or all(q in homeassistant._keys(e) for e in found)):
            t = f"{_LIGHT_SLIPS[verb]} {name}"
    return t


def _late_timer(t, msgs, offered):
    """A timer command after a false start; only start_timer, so no other act ever comes out of it."""
    if "start_timer" not in offered:
        return None
    for m in _SET_AT.finditer(t):
        lead = t[:m.start()]
        if m.start() and len(lead.split()) <= 4 and set(lead.split()) <= _FALSE_START and not m.group().endswith("re "):
            return _intent(t[m.start():], msgs, {"start_timer"})
    return None


# 2 dec: 10 of 22 real timer requests went to the model (3-5 s) because Parakeet garbled the verb ("in posta sette minuti",
# "impostano un timer", "ora timer quindici minuti"). Last resort, after every exact rule: the last sentence ends with a
# duration and, before it, a timer word, a set verb as heard, or only fillers. Never a question, a recipe or a reply.
_LOOSE_NOUN = {"timer", "dimer", "time", "tempo", "taimer", "tamer"}
_LOOSE_VERB = {"imposta", "impostano", "impostare", "imposto", "posso", "posta", "post", "passa", "avvi", "avvia", "metti", "fai"}
_LOOSE_FILL = {"alexa", "ora", "eh", "un", "uno", "altro", "di", "il", "a", "ehi", "ok", "adesso", "allora", "dai", "e"}
_LOOSE_HEAD = {"mi", "ci", "si", "vi", "ti", "io", "in", "one", "non", "hai"}
_LOOSE_NO = re.compile(r"\b(?:quant\w*|come|cosa|che|chi|perch\w*|quando|dove|manc\w*|vuole|servono?|tra|fra|dopo|circa|se|"
                       r"cuoc\w*|cott\w*|cuoci\w*|lessa\w*|forno|ricett\w*|pentola|padella|teglia|pasta|riso|carne|pollo|pesce|uova)\b")


# a closing "ok" / "grazie" after the timer is not a retraction
_FILLER = re.compile(r"(?:(?:ok|okay|grazie|va bene|bene|perfetto|per favore|per piacere|subito|alexa) ?)+")


def _loose_timer(raw, msgs, offered):
    if "start_timer" not in offered:
        return None
    segs = [s for s in re.split(r"[!?;]+|(?<!\d)\.|\.(?!\d)", raw) if _clean(s) and not _FILLER.fullmatch(_clean(s))]
    for seg in segs[-1:]:  # only the last sentence: "...dieci minuti. No, lascia stare." starts nothing
        words = _strip(_clean(seg)).split()
        for i in range(len(words)):
            if (seconds := _duration(" ".join(words[i:]))) is None:
                continue
            pre = words[:i]
            if seconds > 3600 or len(pre) > 5 or _LOOSE_NO.search(" ".join(pre)):
                return None
            k = next((j for j, w in enumerate(pre) if w in _LOOSE_NOUN | _LOOSE_VERB), None)
            # 8 dec: after a reply (even our "Non ho capito") the retry needs a timer word or verb, not a duration alone
            if k is None and _answered(msgs):
                return None
            if k is None:  # only the duration: "dieci minuti", "ora quindici minuti" (not "di un minuto": _TIMER_CUT's)
                if not set(pre) <= _LOOSE_FILL | {"anzi", "no"} or words[i].startswith("un"):  # "anzi no, quindici" corrects
                    return None
            elif not set(pre[:k]) <= _LOOSE_FILL | _LOOSE_HEAD or ("non" in pre[:k] and pre[k] != "posso") \
                    or len(pre) - k > 4 or any(w in _COMMAND_VERBS for w in pre[k + 1:]):
                return None  # "lui imposta...", "ieri imposta...", "non mettere...", "anzi metti..."
            return "call", _call("start_timer", {"seconds": seconds, "label": ""})
    return None


# 8 dec (the user): "timer" is enough. The word and a duration start it, with any filler or set verb around them; without a
# duration it asks, and the next turn may be the duration alone. Never an order about an existing timer, a question or a "non".
TIMER_ASK = "Di quanti minuti?"  # the app (3052+) listens again once by itself
_TIMER_WORD = {"timer", "dimer", "taimer", "tamer"}
_TIMER_NOT = re.compile(r"\b(?:non|no|togli\w*|toglie|annulla\w*|cancella\w*|elimina\w*|rimuovi|ferma\w*|stop|basta|spegni\w*|"
                        r"aggiungi\w*|ancora|più|meno|quale|quali|attivi|stato)\b")


# every other word must be one of these: "ieri ho messo un timer...", "lui imposta...", "...e poi accendi la luce" stay out
_TIMER_AROUND = {"hai", "su", "senti", "vorrei", "voglio", "per", "favore", "piacere", "grazie", "da", "mettimi", "impostami",
                 "fammi", "crea", "creami", "camer", "okay", "subito"}


def _any_timer(raw, msgs, offered):
    if "start_timer" not in offered:
        return None
    words = ["posta" if w == "pasta" else w for w in _strip(_clean(raw)).split()]  # 11 dec: "in pasta un timer di 9 minuti" = "imposta"
    asked = len(msgs) > 1 and msgs[-2].get("role") == "assistant" and msgs[-2].get("content") == TIMER_ASK
    if not (asked or _TIMER_WORD & set(words)) or _LOOSE_NO.search(" ".join(words)) or _TIMER_NOT.search(" ".join(words)):
        return None
    if asked and words in (["mezzo"], ["mezzo", "minuto"]):  # "dieci" after "Di quanti minuti?"; "mezzo" = half a minute
        return "call", _call("start_timer", {"seconds": 30, "label": ""})
    if asked and len(words) == 1:
        if (n := number(words[0])) and 1 <= n <= 180:
            return "call", _call("start_timer", {"seconds": n * 60, "label": ""})
    ok = _TIMER_WORD | _LOOSE_FILL | _LOOSE_VERB | _LOOSE_HEAD | _TIMER_AROUND
    for i in range(len(words)):
        for j in range(len(words), i, -1):
            if seconds := _duration(" ".join(words[i:j])):
                if seconds > 3600 or not set(words[:i] + words[j:]) <= ok:
                    return None
                return "call", _call("start_timer", {"seconds": seconds, "label": ""})
    return ("say", TIMER_ASK) if _TIMER_WORD & set(words) and set(words) <= ok else None


# ---- noise: what Parakeet writes over TV and chatter (§12bd), answered with silence instead of ChatGPT

_NOISE = {"c'è un po'", "c'e un po'", "non si può fare", "non si puo fare", "non si può essere", "non si puo essere", "ci vediamo"}
_BYE = {"ci vediamo"}  # giro 3: noise alone, a goodbye after a reply
_WAKE_ONLY = re.compile(rf"(?:(?:ehi|hey|ok|okay) )?(?:{_WAKE_NAMES})(?: (?:{_WAKE_NAMES}))*")
# English words that are not Italian ones too ("a", "i", "me", "no" stay out)
_EN = set("and you your need get got also know what is it this that to of my please schedule yes how why where when who "
          "with for from do does did can could would should have has was were are be been will just like want".split())
# Words that make a short text a request: verbs, question words, things the house knows. Over-inclusion only sends to the model.
_MEANT = set("""è e' sei sono siamo siete ho hai ha abbiamo avete hanno fa fai fanno faccio facciamo va vai vanno vado vada può puoi
posso possiamo possono vuoi voglio vuole vogliamo vorrei serve servono sai so sa c'è c'e piove nevica manca mancano vediamo vedi
guarda senti dici dice deve devo devi bisogna conviene dimmi fammi dammi dacci manda mandala mandami invia traduci cerca trova
apri chiudi spiega racconta continua ricorda svuota rimetti rimanda torna farà sarà più forte piano ciao buongiorno buonasera buonanotte grazie
luce luci lampada lampade passo avanti indietro successivo precedente ricetta ricette barzelletta sì si certo ok okay giusto esatto""".split())
_GLUE = _NOT_ITEM | _CK_STOP | set("suo sua suoi sue mio mia tuo tua oggi adesso ora anche ancora già gia qui qua là la' po' più piu".split())
_VERBISH = re.compile(r"\w+(?:are|ere|ire|ando|endo|ami|imi|emi|ici|aci|ilo|alo|ala|ila)")


def _meant(w):
    return (w in _MEANT or w in _VOCAB or w in _COMMAND_VERBS or w in GROCERIES or _is_food(w)
            or _VERBISH.fullmatch(w) is not None or number(w) is not None
            or (len(w) >= 5 and difflib.get_close_matches(w, _COMMAND_VERBS, 1, 0.75) != []))  # "spingi scabuzzino": a command misheard


def _answered(msgs):
    """Something already said or done in this conversation (the app keeps 5 min of it; a silenced turn's "" is nothing):
    a short text may follow it up, "e domani" after the weather, "la prima" after a list."""
    return any(m.get("role") == "assistant" and ((m.get("content") or "").strip() or m.get("tool_calls")) for m in msgs)


def noise(msgs):
    """True for a turn whose text is the recogniser writing noise: only "Alexa", a phrase it repeats on noise, or - with
    nothing said before (_answered) - one or two English words alone, or up to 3 words with no verb and nothing named.
    Never while the model's question waits for an answer."""
    if not msgs or msgs[-1].get("role") != "user":
        return False
    prev = next((m for m in reversed(msgs[:-1]) if m.get("role") == "assistant"), None)
    if prev and (prev.get("content") or "").rstrip().endswith("?"):
        return False  # "sì", "no", "domani": answers to the model's own question
    raw = " ".join(re.sub(r"[^\w' ]+", " ", (msgs[-1].get("content") or "").lower().replace("’", "'")).split())
    if not raw or _WAKE_ONLY.fullmatch(raw):
        return bool(raw)
    t = _clean(msgs[-1].get("content") or "")
    words = t.split()
    if t in _NOISE and not (t in _BYE and _answered(msgs)):
        return True
    if _answered(msgs):
        return False  # §12bd giro 2: "e domani", "e a Roma", "la prima" follow a reply up
    # Giro 3: whole English sentences reach the model: the only two of 12-15 nov ("ti also know", "I need to get a
    # schedule") were real requests ChatGPT served (weather, show_on_screen), and "what time is it" is one too.
    if len(words) <= 2 and all(w in _EN for w in words):
        return True
    # "poi oggi", "il suo no": nothing named. One named word may be a request whose verb the wake word ate: "visibili"
    # (3.6 s of audio, 15 nov) was about the lights, and "oroscopo", "Roma", "la radio" would be too
    return len(words) <= 3 and not any(map(_meant, words)) and all(_fold(w) in _GLUE for w in words)


def local_intent(msgs, offered):
    """A fresh Italian command TECHO5 can do itself -> ("call", tool_call) or ("say", text); else None."""
    if not msgs or msgs[-1].get("role") != "user":
        return None
    raw = msgs[-1].get("content", "")
    if "add_shopping_items" in offered and _dictating(msgs):
        return _dictation_turn(raw)
    base = _clean(_commas(raw, r"\b(?:aggiungi|aggiungimi|aggiungere|metti|mettimi|segna|segnami|scrivi|inserisci)\b")
                  if re.search(r"\b(?:lista|spesa)\b", raw, re.IGNORECASE) else raw)
    t = _strip(base)  # base keeps "grazie": alone it is a thanks, after a command a filler
    if "clear_shopping_list" in offered and len(msgs) > 1 and msgs[-2].get("role") == "assistant" \
            and msgs[-2].get("content") == CLEAR_ASK and any(  # the answer to our question: only a yes clears
                m.get("role") == "system" and CLEAR_PENDING in (m.get("content") or "") for m in msgs):
        yes = t in _YES or _CLEAR_YES.fullmatch(t)
        return ("call", _call("clear_shopping_list", {"confirm": True})) if yes else ("say", CLEAR_KEEP)
    if said := local.answer(base, t, msgs):
        return "say", said
    if t in _YES:
        return ("call", call) if (call := _confirmed(msgs, offered)) else None
    t = _slips(t)
    hit = _intent(t, msgs, offered) or _late_timer(t, msgs, offered)
    if hit is None and (fixed := _fix_verb(t)):
        hit = _intent(fixed, msgs, offered, fuzzy=True)
    hit = hit or _loose_timer(raw, msgs, offered) or _any_timer(raw, msgs, offered)
    return ("say", hit[1]) if hit and hit[0] == "ask" else hit
