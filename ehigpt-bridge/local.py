"""What the bridge answers by itself, with no tool and no model: the date, kitchen conversions and sums,
greetings, "lascia stare", "ripeti" and what it can do. Every answer is for an exact shape; anything else
is None and goes on to the tools or the model.
"""

import ast
import datetime
import operator
import re

_UNITS = {"zero": 0, "un": 1, "uno": 1, "una": 1, "due": 2, "tre": 3, "quattro": 4, "cinque": 5, "sei": 6,
          "sette": 7, "otto": 8, "nove": 9, "dieci": 10, "undici": 11, "dodici": 12, "tredici": 13,
          "quattordici": 14, "quindici": 15, "sedici": 16, "diciassette": 17, "diciotto": 18, "diciannove": 19}
_TENS = {"venti": 20, "trenta": 30, "quaranta": 40, "cinquanta": 50, "sessanta": 60, "settanta": 70,
         "ottanta": 80, "novanta": 90}


def number(word):
    """"10", "dieci", "venticinque", "ventotto" -> int, else None."""
    if word.isdigit():
        return int(word)
    if word in _UNITS:
        return _UNITS[word]
    for t, v in _TENS.items():
        if word == t:
            return v
        if word.startswith(t[:-1]) and word[len(t) - 1:] in ("uno", "otto"):  # ventuno, ventotto
            return v + _UNITS[word[len(t) - 1:]]
        if word.startswith(t) and _UNITS.get(word[len(t):], 0) in range(2, 10) and word[len(t):] not in ("uno", "otto"):
            return v + _UNITS[word[len(t):]]
    return None


def amount(word):
    """"2", "2.5", "due", "mezzo" -> float, else None."""
    if re.fullmatch(r"\d+(?:\.\d+)?", word):
        return float(word)
    if word in ("mezzo", "mezza"):
        return 0.5
    n = number(word)
    return None if n is None else float(n)


def al(n):
    """The article before a percentage: "al 50", but "all'80", "all'8", "all'11", "all'1" (said with a vowel)."""
    s = str(n)
    return "all'" if s.startswith("8") or s in ("1", "11") else "al "


def said(x, decimals=None):
    """3.5 -> "3,5", 12.0 -> "12", as Italian writes it for the voice."""
    if decimals is None:
        decimals = 0 if abs(x) >= 10 else 1 if abs(x) >= 1 else 2
    s = f"{round(x, decimals):.{decimals}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",").replace("-", "meno ")


# ---- date, from the system prompt TECHO5 writes (assistant.go: "Monday, January 2, 2006", "3:04 PM")

_EN_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
              "November", "December")
EN_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio", "agosto", "settembre", "ottobre",
        "novembre", "dicembre")
GIORNI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")


def now(msgs):
    """The device's local date and time from TECHO5's system prompt, or None. Time is 00:00 if absent."""
    for m in msgs:
        if m.get("role") != "system":
            continue
        text = m.get("content", "")
        d = re.search(rf"\b({'|'.join(_EN_MONTHS)}) (\d{{1,2}}), (\d{{4}})\b", text)
        if not d:
            continue
        t = re.search(r"\b(\d{1,2}):(\d{2}) (AM|PM)\b", text)
        h, mi = (int(t[1]) % 12 + (12 if t[3] == "PM" else 0), int(t[2])) if t else (0, 0)
        try:
            return datetime.datetime(int(d[3]), _EN_MONTHS.index(d[1]) + 1, int(d[2]), h, mi)
        except ValueError:
            return None
    return None


def today(msgs):
    n = now(msgs)
    return n.date() if n else None


def giorno(d, year=False):
    """date -> "lunedì 9 novembre" ("primo" for the 1st, as it is said)."""
    day = "primo" if d.day == 1 else str(d.day)
    return f"{GIORNI[d.weekday()]} {day} {MESI[d.month - 1]}" + (f" {d.year}" if year else "")


def en_date(label, ref):
    """"Monday November 9" (TECHO5's calendar and forecast) -> the date within 3 weeks of `ref`, or None."""
    m = re.fullmatch(rf"({'|'.join(EN_DAYS)}) ({'|'.join(_EN_MONTHS)}) (\d{{1,2}})", label)
    if not m or ref is None:
        return None
    for i in range(-7, 15):
        d = ref + datetime.timedelta(days=i)
        if d.month == _EN_MONTHS.index(m[2]) + 1 and d.day == int(m[3]):
            return d
    return None


def quando(d, ref):
    """date -> "oggi", "domani", "dopodomani" or "sabato 14"."""
    gap = (d - ref).days if ref else None
    return {0: "oggi", 1: "domani", 2: "dopodomani"}.get(gap) or f"{GIORNI[d.weekday()]} {d.day}"


def ora(h, mi, prep):
    """(7, 30, "a") -> "alle 7:30"; (1, 5, "di") -> "dell'una e 5"; (12, 0, "per") -> "per mezzogiorno"."""
    base = {0: "mezzanotte", 12: "mezzogiorno", 1: "l'una"}.get(h, f"le {h}")
    base += (f":{mi:02d}" if base.startswith("le ") else f" e {mi}") if mi else ""
    if base.startswith("le "):
        return {"a": "alle ", "di": "delle ", "per": "per le "}[prep] + base[3:]
    if base.startswith("l'"):
        return {"a": "all'", "di": "dell'", "per": "per l'"}[prep] + base[2:]
    return f"{prep} {base}"


_DATE = re.compile(r"(?:oggi )?(?:che|quale) (?:giorno|data)(?: della settimana)? (?:è|e|sarà|sara|era|siamo)"
                   r"(?: (?P<day>oggi|domani|dopodomani|ieri))?"
                   r"|(?P<day2>domani|dopodomani|ieri) (?:che|quale) giorno (?:è|e|sarà|sara|era)"
                   r"|(?:dammi )?la data(?: di oggi| odierna)?|quanti ne abbiamo(?: oggi)?|in che giorno siamo")


def _date(t, msgs):
    m = _DATE.fullmatch(t)
    d = today(msgs) if m else None
    if not d:
        return None
    day = m["day"] or m["day2"] or "oggi"
    when = d + datetime.timedelta(days={"oggi": 0, "domani": 1, "dopodomani": 2, "ieri": -1}[day])
    verb = "era" if day == "ieri" else "è"
    return f"{day.capitalize()} {verb} {giorno(when, year=day == 'oggi')}."


# ---- kitchen conversions. shortcut: a kitchen's approximations, not a converter: US cup 240 ml, spoons
# 15 and 5 ml, densities rounded; anything not in these tables goes to the model.
# unit: (category, factor to grams or ml, singular, plural, feminine)
_UNIT = {
    "g": ("mass", 1, "grammo", "grammi", False), "hg": ("mass", 100, "etto", "etti", False),
    "kg": ("mass", 1000, "chilo", "chili", False), "oz": ("mass", 28.35, "oncia", "once", True),
    "lb": ("mass", 453.6, "libbra", "libbre", True),
    "ml": ("vol", 1, "millilitro", "millilitri", False), "dl": ("vol", 100, "decilitro", "decilitri", False),
    "l": ("vol", 1000, "litro", "litri", False), "cup": ("vol", 240, "tazza", "tazze", True),
    "tbsp": ("vol", 15, "cucchiaio", "cucchiai", False), "tsp": ("vol", 5, "cucchiaino", "cucchiaini", False),
    "C": ("temp", None, "grado Celsius", "gradi Celsius", False),
    "F": ("temp", None, "grado Fahrenheit", "gradi Fahrenheit", False),
}
_UNIT_WORDS = {
    "grammo": "g", "grammi": "g", "gr": "g", "g": "g", "etto": "hg", "etti": "hg", "chilo": "kg", "chili": "kg",
    "chilogrammo": "kg", "chilogrammi": "kg", "kg": "kg", "oncia": "oz", "once": "oz", "libbra": "lb", "libbre": "lb",
    "millilitro": "ml", "millilitri": "ml", "ml": "ml", "decilitro": "dl", "decilitri": "dl", "litro": "l",
    "litri": "l", "tazza": "cup", "tazze": "cup", "cup": "cup", "cucchiaio": "tbsp", "cucchiai": "tbsp",
    "cucchiaino": "tsp", "cucchiaini": "tsp",
    "gradi celsius": "C", "celsius": "C", "gradi centigradi": "C", "centigradi": "C", "gradi c": "C",
    "gradi fahrenheit": "F", "fahrenheit": "F", "gradi f": "F", "gradi": "deg",
}
# grams per ml
_DENSITY = {"acqua": 1.0, "latte": 1.03, "zucchero": 0.85, "farina": 0.53, "olio": 0.92, "burro": 0.95, "sale": 1.2}
_U = "(?:" + "|".join(sorted(map(re.escape, _UNIT_WORDS), key=len, reverse=True)) + ")"
_N = r"(?:\d+(?:\.\d+)?|[a-z]+)"
_I = "(?:" + "|".join(_DENSITY) + ")"
_Q = r"quant[oiae]"
_CONVERT = [
    # "quanti grammi sono 2 once", "quanti grammi è un cucchiaio di zucchero", "quante once fanno 100 grammi"
    re.compile(rf"{_Q} (?P<to>{_U}) (?:sono|fa|fanno|è|e|ci sono in|ha|corrispondono a|equivalgono a|in|pesa|pesano) "
               rf"(?:un |una )?(?P<n>{_N})? ?(?P<frm>{_U})(?: di (?P<what>{_I}))?"),
    # "quanti grammi di farina sono una tazza", "quanti grammi di zucchero in un cucchiaio"
    re.compile(rf"{_Q} (?P<to>{_U}) di (?P<what>{_I}) (?:sono|fa|fanno|è|e|ci sono in|ha|in|stanno in) "
               rf"(?P<n>{_N})? ?(?P<frm>{_U})"),
    # "100 grammi in once", "converti 180 gradi in fahrenheit", "un cucchiaio di zucchero quanti grammi sono"
    re.compile(rf"(?:converti )?(?P<n>{_N}) (?P<frm>{_U})(?: di (?P<what>{_I}))? "
               rf"(?:in|a|quant[oiae]|sono quant[oiae]) (?P<to>{_U})(?: sono| fa| fanno| è)?"),
]


def _convert(t):
    for rx in _CONVERT:
        if m := rx.fullmatch(t):
            break
    else:
        return None
    n = amount(m["n"]) if m["n"] else 1.0
    frm, to, what = _UNIT_WORDS[m["frm"]], _UNIT_WORDS[m["to"]], m["what"]
    if n is None or frm == to:
        return None
    # "quanti gradi fahrenheit sono 180 gradi": a bare "gradi" is the other scale
    other = {"C": "F", "F": "C"}
    if frm == "deg":
        frm = other.get(to)
    elif to == "deg":
        to = other.get(frm)
    if not frm or not to or frm == to:
        return None
    cf, ct = _UNIT[frm][0], _UNIT[to][0]
    if cf == "temp" or ct == "temp":
        if cf != ct:
            return None
        x = n * 9 / 5 + 32 if frm == "C" else (n - 32) * 5 / 9
        approx = abs(x - round(x)) > 1e-9
        x = round(x)
    elif cf == ct:
        x = n * _UNIT[frm][1] / _UNIT[to][1]
        approx = bool({frm, to} & {"oz", "lb", "cup", "tbsp", "tsp"}) or said(x) != said(x, 6)
    elif what:  # volume <-> mass needs what it is
        grams_per_ml = _DENSITY[what]
        x = n * _UNIT[frm][1] * (grams_per_ml if cf == "vol" else 1 / grams_per_ml) / _UNIT[to][1]
        approx = True
    else:
        return None
    _, _, one, many, fem = _UNIT[frm]
    first = ("Una" if fem else "Un") + " " + one if n == 1 else f"{said(n)} {many}"
    if n == 0.5:
        first = ("Mezza " if fem else "Mezzo ") + one
    of = f" di {what}" if what else ""
    verb = "è" if n <= 1 else "sono"
    unit = _UNIT[to][2] if said(x) == "1" else _UNIT[to][3]
    note = " (tazza americana)" if "cup" in (frm, to) else ""
    return f"{first}{of} {verb} {'circa ' if approx else ''}{said(x)} {unit}{note}."


# ---- sums: + - x : only, read from the words and computed through ast, never eval
_OPS = {"più": "+", "piu": "+", "meno": "-", "per": "*", "x": "*", "diviso per": "/", "diviso": "/", "fratto": "/"}
_SAY_OP = {"+": "più", "-": "meno", "*": "per", "/": "diviso"}
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_SUM = re.compile(r"(?:quanto (?:fa|fanno|è|e|sono)|quant'è|calcola|calcolami) (?P<e>.+)")
_PERCENT = re.compile(r"(?:(?:quanto (?:fa|è|e)|quant'è|calcola) )?(?:il )?(?P<p>\d+(?:\.\d+)?) per ?cento di (?P<n>\d+(?:\.\d+)?)")


def _value(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
        return _BIN[type(node.op)](_value(node.left), _value(node.right))
    raise ValueError("not a sum")


def _sum(t):
    if m := _PERCENT.fullmatch(t):
        x = float(m["p"]) * float(m["n"]) / 100
        return f"Il {said(float(m['p']))}% di {said(float(m['n']))} è {said(x, 2)}."
    m = _SUM.fullmatch(t)
    if not m:
        return None
    words = m["e"].replace("diviso per", "diviso").split()
    expr, spoken = [], []
    for i, w in enumerate(words):
        if i % 2:
            if w not in _OPS:
                return None
            expr.append(_OPS[w])
            spoken.append(_SAY_OP[_OPS[w]])
        else:
            n = amount(w)
            if n is None or w in ("mezzo", "mezza"):
                return None
            expr.append(repr(n))
            spoken.append(said(n, 2))
    if len(words) < 3 or len(words) % 2 == 0:
        return None
    try:
        x = _value(ast.parse("".join(expr), mode="eval").body)
    except ZeroDivisionError:
        return "Non si può dividere per zero."
    except (ValueError, SyntaxError):
        return None
    whole = abs(x - round(x)) < 1e-9
    return f"{' '.join(spoken)} fa {'' if whole else 'circa '}{said(x, 0 if whole else 2)}."


# ---- small talk
_THANKS = re.compile(r"(?:ok |okay |va bene |perfetto |ottimo |bene )?(?:grazie(?: mille| tante| di tutto| ancora)?|ti ringrazio)")
_HELLO = {"ciao": "Ciao!", "salve": "Ciao!", "buongiorno": "Buongiorno!", "buon giorno": "Buongiorno!",
          "buonasera": "Buonasera!", "buona sera": "Buonasera!", "buonanotte": "Buonanotte!", "buona notte": "Buonanotte!",
          "come stai": "Bene, grazie! Dimmi pure.", "come va": "Bene, grazie! Dimmi pure."}
# HA's HassNevermind ("lascia stare", "niente", "no"): said here, never a tool, so it never cancels a timer.
_NEVERMIND = re.compile(r"annulla|lascia(?: stare| perdere)?|niente|nulla|non importa|(?:non )?fa niente|no(?: grazie| niente)?"
                        r"|niente niente|non fa nulla|non ti preoccupare|scusa niente")
_REPEAT = re.compile(r"ripeti(?:lo|melo)?|me lo ripeti|(?:puoi )?ripetere|come hai detto|cosa hai detto|che hai detto"
                     r"|non ho capito|non ho sentito|come|cosa|eh|ripeti l'ultima cosa")
_HELP = re.compile(r"(?:che )?cosa (?:sai|puoi) fare|che sai fare|cosa fai|aiuto|come (?:mi )?puoi aiutarmi"
                   r"|in cosa (?:mi )?puoi aiutare|cosa ti posso chiedere|cosa posso chiederti")
HELP = ("Posso gestire timer e sveglie, il volume, la radio e le notizie, il meteo, la lista della spesa e le luci, "
        "fare conversioni e calcoli da cucina, e rispondere alle tue domande.")


def answer(base, t, msgs):
    """An Italian answer that needs nothing but the words and the history, or None. `base` is the cleaned
    text with its fillers, `t` without ("grazie" alone is a thanks, after a command it is a filler)."""
    if _THANKS.fullmatch(base) or _THANKS.fullmatch(t):  # "ok grazie" keeps its thanks only in base
        return "Prego!"
    if t in _HELLO:
        return _HELLO[t]
    if _NEVERMIND.fullmatch(t):
        return "Ok."
    if _REPEAT.fullmatch(t):
        return next((m["content"] for m in reversed(msgs[:-1])
                     if m.get("role") == "assistant" and (m.get("content") or "").strip()), None)
    if _HELP.fullmatch(t):
        return HELP
    return _date(t, msgs) or _convert(t) or _sum(t)
