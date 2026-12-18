"""The spoken confirmation after TECHO5 ran one of its tools, from the result text tools.go, radio.go,
news.go, todo.go and screen.go write: the model's second round would only say the same, ~2 s later
(measured). A result in any other shape, or an error, returns None and goes to the model.
"""

import json
import re

import intents
import local

_SKY = {"clear": "sereno", "sunny": "sole", "partly cloudy": "poco nuvoloso", "cloudy": "nuvoloso",
        "rainy": "pioggia", "pouring": "pioggia forte", "thunderstorms": "temporali", "lightning": "temporali",
        "fog": "nebbia", "hail": "grandine", "snowy": "neve", "sleet": "pioggia e neve", "windy": "vento",
        "severe": "maltempo"}
_ART = {"del": "il ", "dello": "lo ", "della": "la ", "dei": "i ", "degli": "gli ", "delle": "le ", "dell": "l'"}  # "della carbonara" -> "la carbonara"
_SCREENS = {"home": "la home", "luci": "le luci", "telecamere": "le telecamere", "ricette": "le ricette", "spesa": "la spesa",
            "meteo": "il meteo", "timer": "i timer", "scene": "le scene", "radio": "la radio", "energia": "l'energia",
            "impostazioni": "le impostazioni"}  # CyberTick's open_screen ids
_DAY_FORECAST = r"([A-Za-z ]+), high (-?\d+), low (-?\d+)(?:, (\d+)% chance of rain or snow)?"


def _sky(words):
    return _SKY.get(words.strip().lower())


def _place(msgs):
    for m in msgs:
        if m.get("role") == "system" and (hit := re.search(r"This device is in ([^.]+)\.", m.get("content", ""))):
            return hit.group(1).split(",")[0].strip()
    return ""


def _forecast(sky, hi, lo, rain):
    return f"{sky}, massima {hi} e minima {lo} gradi" + (f", pioggia {local.al(rain)}{rain}%" if rain and int(rain) >= 20 else "")


def weather_said(result, day, place):
    """TECHO5's weather tool text -> one Italian sentence, or None if it is not the shape tools.go writes."""
    now, days = None, []
    for part in (p.strip() for p in result.split(";")):
        if m := re.fullmatch(r"now: ([A-Za-z ]+), (-?\d+)°", part):
            now = (_sky(m.group(1)), m.group(2))
        elif m := re.fullmatch(rf"(\w+): {_DAY_FORECAST}", part):
            days.append((m.group(1), _sky(m.group(2)), m.group(3), m.group(4), m.group(5)))
        else:
            return None
    where = f" a {place}" if place else ""
    if day in ("", "oggi", "adesso", "ora", "stasera", "stamattina") and now and now[0]:
        tail = ""
        if days and days[0][1]:
            _, sky, hi, lo, rain = days[0]
            tail = f"; oggi {sky}, massima {hi} e minima {lo}" + (f", pioggia {local.al(rain)}{rain}%" if rain and int(rain) >= 20 else "")
        return f"Adesso{where} {now[0]} e {now[1]} gradi{tail}."
    if day in intents.EN_DAY:
        i = next((i for i, d in enumerate(days) if d[0] == intents.EN_DAY[day]), None)
        when = day.capitalize()
    else:
        i = {"domani": 1, "dopodomani": 2}.get(day, 0)
        when = {0: "Oggi", 1: "Domani", 2: "Dopodomani"}[i]
    if i is not None and i < len(days) and days[i][1]:
        return f"{when}{where} {_forecast(*days[i][1:])}."
    return None


def _elsewhere_said(result, place, msgs):
    m = re.fullmatch(r"forecast for (.+?): (.+)", result)
    if not m:
        return None
    ref, days = local.today(msgs), []
    for part in m[2].split("; "):
        d = re.fullmatch(rf"(\w+ \w+ \d+): {_DAY_FORECAST}", part)
        when = d and local.en_date(d[1], ref)
        if not when or not _sky(d[2]):
            return None
        days.append((local.quando(when, ref), _forecast(_sky(d[2]), d[3], d[4], d[5])))
    (when, first), *rest = days[:2]  # no date asked: the first two of TECHO5's four days
    return f"{when.capitalize()} a {place or m[1]} {first}" + "".join(f"; {w} {f}" for w, f in rest) + "."


def durata(seconds):
    """600 -> "10 minuti", 5400 -> "1 ora e 30 minuti", as Italian is spoken."""
    s = int(round(seconds))
    h, m, sec = s // 3600, s % 3600 // 60, s % 60
    parts = [f"{n} {one if n == 1 else many}" for n, one, many in
             ((h, "ora", "ore"), (m, "minuto", "minuti"), (sec, "secondo", "secondi")) if n]
    return " e ".join(parts) if len(parts) < 3 else f"{parts[0]}, {parts[1]} e {parts[2]}"


def _english_duration(words):
    """TECHO5's words(): "1 hour 5 minutes", "40 seconds" -> seconds, or None."""
    if not re.fullmatch(r"\d+ (?:hours?|minutes?|seconds?)(?: \d+ (?:hours?|minutes?|seconds?))*", words):
        return None
    unit = {"hour": 3600, "minute": 60, "second": 1}
    return sum(int(n) * unit[u.rstrip("s")] for n, u in re.findall(r"(\d+) (\w+)", words))


def _timers_said(result):
    if result == "no timers":
        return "Non ci sono timer attivi."
    items = []
    for part in result.split("; "):
        m = re.fullmatch(r'(?:"(.*)"|a timer with no label) with (.+) left', part)
        seconds = m and _english_duration(m[2])
        if seconds is None:
            return None
        items.append((m[1], durata(seconds) or "pochi secondi"))
    if len(items) == 1:
        label, left = items[0]
        verb = "Manca" if left.startswith("1 ") and " e " not in left else "Mancano"
        return f"Timer {label}: {verb.lower()} {left}." if label else f"{verb} {left}."
    return f"Hai {len(items)} timer: " + "; ".join(f"{label or 'senza nome'}, {left}" for label, left in items) + "."


_DAYS_SAID = {"once": "", "every day": " ogni giorno", "weekdays": " nei giorni feriali", "weekends": " nel fine settimana"}
_EN_SHORT = {d[:3]: g for d, g in zip(local.EN_DAYS, local.GIORNI)}


def _days_said(label):
    if label in _DAYS_SAID:
        return _DAYS_SAID[label]
    names = [_EN_SHORT.get(w) for w in label.split()]
    if not names or None in names:
        return None
    return " ogni " + (names[0] if len(names) == 1 else f"{', '.join(names[:-1])} e {names[-1]}")


def _alarm_set_said(result, msgs):
    m = re.fullmatch(r"alarm set for (\d\d):(\d\d) \((.+)\)", result)
    days = m and _days_said(m[3])
    if days is None:
        return None
    h, mi = int(m[1]), int(m[2])
    if days:
        return f"Sveglia impostata {local.ora(h, mi, 'a')}{days}."
    n = local.now(msgs)
    if n is None:
        return f"Sveglia impostata {local.ora(h, mi, 'per')}."
    return f"Sveglia impostata per {'oggi' if (h, mi) > (n.hour, n.minute) else 'domani'} {local.ora(h, mi, 'a')}."


def _alarms_said(result):
    if result == "no alarms or reminders":
        return "Non hai sveglie impostate."
    items = []
    for part in result.split("; "):
        m = re.fullmatch(r'(alarm|reminder) at (\d\d):(\d\d), (.+?), (on|off)(?:, labeled "(.*)")?', part)
        days = m and _days_said(m[4])
        if days is None:
            return None
        kind = "sveglia" if m[1] == "alarm" else "promemoria"
        items.append(f"{kind} {local.ora(int(m[2]), int(m[3]), 'a')}{days}" + (f", {m[6]}" if m[6] else "")
                     + (", spenta" if m[5] == "off" else ""))
    said = items[0] if len(items) == 1 else f"{'; '.join(items[:-1])} e {items[-1]}"
    return said[0].upper() + said[1:] + "."


def _calendar_said(result, msgs):
    ref, out = local.today(msgs), []
    for part in result.split("; "):
        m = re.fullmatch(r"(\w+ \w+ \d+): (.+)", part)
        when = m and local.en_date(m[1], ref)
        if not when:
            return None  # also "(the calendars are still being read...)": the model says that
        if m[2] == "nothing":
            out.append(f"{local.quando(when, ref)} niente")
            continue
        events = []
        for e in re.split(r", (?=(?:\d{1,2}:\d{2} [AP]M|all day) )", m[2]):
            ev = re.fullmatch(r"(?:(\d{1,2}):(\d{2}) ([AP]M)|all day) (.+)", e)
            if not ev:
                return None
            if ev[1]:
                h = int(ev[1]) % 12 + (12 if ev[3] == "PM" else 0)
                events.append(f"{local.ora(h, int(ev[2]), 'a')} {ev[4]}")
            else:
                events.append(f"tutto il giorno {ev[4]}")
        out.append(f"{local.quando(when, ref)}: " + (events[0] if len(events) == 1 else f"{', '.join(events[:-1])} e {events[-1]}"))
    if len(out) == 1 and out[0].endswith(" niente"):
        return f"{out[0][:-7].capitalize()} non hai niente in agenda."
    said = "; ".join(out)
    return said[0].upper() + said[1:] + "."


def _todo_said(name, result, args):
    if name == "add_todo" and (m := re.fullmatch(r"added to the (.+) list", result)):
        return f"Ho aggiunto {args.get('item', '')} alla lista {m[1]}." if args.get("item") else None
    if name == "read_todo":
        if m := re.fullmatch(r"nothing is left on the (.+) list", result):
            return f"La lista {m[1]} è vuota."
        if m := re.fullmatch(r"on the (.+?) list: (.+)", result):
            items = m[2].split("; ")
            return f"Nella lista {m[1]}: " + (items[0] if len(items) == 1 else f"{', '.join(items[:-1])} e {items[-1]}") + "."
    return None


def _and(items):
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} e {items[-1]}"


def _cose(n):
    return f"{n} {'cosa' if n == 1 else 'cose'}"


def _spesa_said(name, result, msgs):
    """CyberTick's Spesa tools (cybertick ui/Shopping.kt), HANDOFF §12u."""
    if name == "send_shopping_list":
        if m := re.fullmatch(r"sent (\d+) items? of the spesa list to Telegram", result):
            return f"Fatto, ti ho mandato la lista su Telegram ({_cose(int(m[1]))})."
        if result == "the spesa list is empty, nothing was sent":
            return "La lista della spesa è vuota: non ho mandato niente."
        if result.startswith("the spesa list was sent less than"):
            return "Te l'ho appena mandata su Telegram."
    if name == "add_shopping_items" and (m := re.fullmatch(r"added (\d+) items? to the spesa list: (.+)", result)):
        items = m[2].split("; ")
        if intents._dictating(msgs):  # one thing at a time: just say it back, quickly
            said = _and(items)
            return said[0].upper() + said[1:] + "."
        return f"Ho aggiunto {items[0]} alla lista spesa." if len(items) == 1 else f"Aggiunte {_cose(len(items))}: {_and(items)}."
    if name == "clear_shopping_list":  # HANDOFF §12v
        if re.fullmatch(r"the spesa list has \d+ items?; asked to confirm", result):
            return intents.CLEAR_ASK
        if result == "the spesa list is already empty":
            return "La lista della spesa è già vuota."
        if m := re.fullmatch(r"cleared (\d+) items? from the spesa list", result):
            return f"Lista svuotata, {_cose(int(m[1]))} {'tolta' if m[1] == '1' else 'tolte'}."
        if result.startswith("nothing was cleared"):
            return "Non ho cancellato niente."
    if name == "last_shopping_list":
        if result == "no list was sent to Telegram yet":
            return "Non hai ancora mandato nessuna lista su Telegram."
        if m := re.fullmatch(r"re-added (\d+) of (\d+) items of the last list sent", result):
            return "Erano già tutte in lista." if m[1] == "0" else f"Ho rimesso in lista {_cose(int(m[1]))} dell'ultima volta."
        if m := re.fullmatch(r"sent (\d+) items? of the last list to Telegram", result):
            return f"Fatto, ti ho rimandato l'ultima lista su Telegram ({_cose(int(m[1]))})."
        if result.startswith("the spesa list was sent less than"):
            return "Te l'ho appena mandata su Telegram."
    if name == "shopping_dictation":
        if result == "dictation started":
            return "Dimmi pure, una cosa alla volta."
        if m := re.fullmatch(r"dictation ended: added (\d+) items?", result):
            return "Ok, non ho aggiunto niente." if m[1] == "0" else f"Ho aggiunto {_cose(int(m[1]))} alla lista."
    return None


def recipe_opening(msgs):
    """§12ak: said with the show_recipe call itself, before the app searches a site (it waits up to 3.5 s to name it):
    "Ecco il tiramisù."; a dish with no sure article is just "Ecco la ricetta."."""
    asked = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), "")
    r = intents.recipe_ask(intents.clean(asked))  # the dish as the user said it, with its article
    art = r and re.match(r"(del|dello|della|dei|degli|delle) |dell'", r[1])
    return f"Ecco {_ART[art[1] or 'dell']}{r[1][art.end():]}." if art else "Ecco la ricetta."


def local_reply(msgs):
    """The spoken confirmation after TECHO5 ran a single tool whose result needs no model: the second
    round would only say the same, ~2 s later (measured). Anything else, or any doubt, returns None."""
    if len(msgs) < 2 or msgs[-1].get("role") != "tool" or msgs[-2].get("role") != "assistant":
        return None
    calls = msgs[-2].get("tool_calls") or []
    if len(calls) != 1 or calls[0]["id"] != msgs[-1]["tool_call_id"]:
        return None
    name, result = calls[0]["function"]["name"], msgs[-1].get("content") or ""
    try:
        args = json.loads(calls[0]["function"].get("arguments") or "{}")
    except ValueError:
        return None
    if not isinstance(args, dict) or result.startswith("error:"):  # an error goes to the model
        return None
    if name == "weather":
        asked = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), "")
        day = intents.weather_day(intents.clean(asked))
        return None if day is None else weather_said(result, day, _place(msgs))
    if name == "weather_elsewhere":
        return _elsewhere_said(result, args.get("place") if isinstance(args.get("place"), str) else "", msgs)
    if name == "stop" and result.startswith("stopped "):
        asked = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), "")
        if result == "stopped anything playing" and re.search(r"\b(?:timer|sveglia|allarme)\b", asked.lower()):
            return None  # nothing was ringing: "Ok." would lie, the model says so
        return "Ok."
    if name == "cancel_timers":
        if result == "canceled one timer":
            return "Timer annullato."
        if m := re.fullmatch(r"canceled (\d+) timers", result):
            return f"Annullati {m.group(1)} timer."
        if result.startswith("no timer matched"):
            return "Non c'era nessun timer da annullare."
        if result.startswith("which timer? there are: "):  # app 3053: asks instead of canceling all
            names = [re.sub(r'^"|"$', "", p).replace("one with no label", "senza nome")
                     for p in result[len("which timer? there are: "):].split("; ask which")[0].split("; ")]
            return "Quale timer? Hai: " + ", ".join(names) + ". Di' annulla il timer e il nome."
        return None
    if name == "list_timers":
        return _timers_said(result)
    if name == "set_volume" and (m := re.fullmatch(r"volume is (\d+) of (\d+)", result)):
        return "Volume a zero." if m[1] == "0" else f"Volume a {m[1]} su {m[2]}."
    if name == "set_alarm":
        return _alarm_set_said(result, msgs)
    if name == "list_alarms":
        return _alarms_said(result)
    if name == "delete_alarm" and (m := re.fullmatch(r"deleted the (\d\d):(\d\d) one", result)):
        return f"Sveglia {local.ora(int(m[1]), int(m[2]), 'di')} cancellata."  # no match or several: the model asks
    if name in ("play_radio", "play_news") and (m := re.fullmatch(r"playing ([^()]+?)(?: \(its first stream did not play\))?", result)):
        return None if " from " in m[1] else f"Ecco {m[1]}."  # "instead", "from", an old episode: the model says it
    if name in ("add_todo", "read_todo"):
        return _todo_said(name, result, args)
    if name in ("send_shopping_list", "add_shopping_items", "shopping_dictation", "clear_shopping_list", "last_shopping_list"):
        return _spesa_said(name, result, msgs)
    if name == "show_on_screen" and (m := re.fullmatch(r"the (weather|radar|calendar) page is going up on the screen.*", result)):
        return {"weather": "Ecco il meteo.", "radar": "Ecco il radar.", "calendar": "Ecco il calendario."}[m[1]]
    if name == "open_screen" and (m := re.fullmatch(r"the (\w+) page is up on the screen", result)) and m[1] in _SCREENS:
        return f"Ecco {_SCREENS[m[1]]}."
    if name == "recipe_step":
        if m := re.fullmatch(r"step (\d+) of \d+: (.+)", result, re.S):
            return f"Passo {m[1]}. {m[2].strip()}"
        if result.startswith("started a "):
            return "Avviato il timer del passo."
        if result.startswith("the recipe is still being written"):
            return "Un attimo, sto ancora scrivendo la ricetta."
        if m := re.match(r"showing the ingredients for (\d+):", result):
            return f"Ecco gli ingredienti per {m[1]} persone." if m[1] != "1" else "Ecco gli ingredienti per 1 persona."
        return None
    if name == "show_recipe" and (m := re.fullmatch(r"showing (?:(?:a new|the saved) recipe .+|the recipe .+ from ([A-Za-z]+)( in place of a saved one)?)", result, re.S)):
        if (msgs[-2].get("content") or "").strip():
            return ""  # §12ak: "Ecco il tiramisù." went with the call; "in place of a saved one" is shown on the screen, not said
        asked = next((m.get("content", "") for m in reversed(msgs) if m.get("role") == "user"), "")
        r = intents.recipe_ask(intents.clean(asked))  # the dish as the user said it, with its article
        if not m[1]:
            return f"Ecco la ricetta {r[1]}." if r else "Ecco la ricetta."
        # §12ae, found on a site: "Ecco la carbonara di GialloZafferano."; "di tiramisù" has no article to turn
        art = r and re.match(r"(del|dello|della|dei|degli|delle) |dell'", r[1])
        said = f"Ecco {_ART[art[1] or 'dell']}{r[1][art.end():]} di {m[1]}." if art else f"Ecco la ricetta di {m[1]}."
        return said
    if name == "show_camera" and (m := re.fullmatch(r"the (.+) camera is live on the screen", result)):
        return f"Ecco la telecamera {m[1]}."
    if name == "calendar":
        return _calendar_said(result, msgs)
    if name == "call_device" and (m := re.fullmatch(r"calling (.+)", result)):
        return f"Chiamo {m[1]}."
    if name != "start_timer" or not result.startswith("started a "):
        return None
    try:
        seconds = float(args["seconds"])
    except (ValueError, KeyError, TypeError):
        return None
    if not 1 <= seconds <= 86400:
        return None
    label = args.get("label")
    label = label.strip() if isinstance(label, str) else ""
    # No article guessed for the label ("per la pasta" vs "per il sugo"): the label is said as a name.
    return f"Avviato il timer {label} di {durata(seconds)}." if label else f"Avviato un timer di {durata(seconds)}."
