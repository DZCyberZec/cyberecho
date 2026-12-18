"""Spesa su Telegram (HANDOFF §12u): the open items of the shopping list as a checklist in the house group.

The message is grouped by supermarket section in walking order, one "▫️ item" per line (as written in the list),
with a button per item that ticks it ▫️→✅ in the chat only: nothing is written back to Home Assistant.
The buttons work by long polling getUpdates from cyberhub (no webhook, nothing exposed to the internet);
the message is rebuilt from its own buttons, so a restart does not lose the ticks.
Ricette da Telegram (HANDOFF §12ab, §12ai): a link sent to the authorised group (or privately to the bot by a member of that
group) goes to recipes.import_reply, the existing import with its SSRF checks; messages without a link are ignored.
Before anything is downloaded a link is dropped when it is a platform that never has a recipe or looks like an action
(unsubscribe, confirm, login, token=...: a GET would do it for the user), and each chat may send 6 links in 10 minutes, 30 a day.
In the group any site is tried (RECIPE_HOSTS are only trusted: never on the bad list), hosts that gave no recipe 3 times are
skipped for 7 days, and only a saved recipe is answered; in a private chat, or a group message that mentions the bot, every
outcome is answered. The answer comes once text and ingredients are stored (~1 s); the photos follow, one step at a time, on
the same worker thread (links first), and a restart resumes them (state in history/telegram-recipes.json; logs name the host only).
Secrets: TELEGRAM_TOKEN_FILE and TELEGRAM_CHAT_FILE (mode 600). The token is never printed or logged.
"""
import html
import itertools
import json
import os
import queue
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TOKEN_FILE = os.environ.get("TELEGRAM_TOKEN_FILE", "/run/telegram_token")
CHAT_FILE = os.environ.get("TELEGRAM_CHAT_FILE", "/run/telegram_chat")
OFFSET_FILE = os.environ.get("TELEGRAM_OFFSET_FILE", "/app/history/telegram-offset")  # rw volume of §12v
URL_RE = re.compile(r"https?://[^\s<>]+", re.I)
RECIPE_HOSTS = tuple(h.strip().lower() for h in os.environ.get(
    "TELEGRAM_RECIPE_HOSTS", "giallozafferano.it,cucchiaio.it,cookist.it,misya.info,fattoincasadabenedetta.it,ricettedellanonna.net,"
    "buttalapasta.it,salepepe.it,lacucinaitaliana.it,tavolartegusto.it").split(",") if h.strip())
RATE = ((600, 6), (86400, 30))  # links per chat: at most 6 in 10 minutes and 30 in a day
BAD_TRIES, BAD_S = 3, 7 * 86400  # a host that gave no recipe 3 times is skipped in the group for 7 days
PHOTOS_TOTAL, PHOTO_FAILS = 90, 3  # s and failed photos per recipe, then the rest is left out (as recipes.step_photos)
# Hosts (and their subdomains) that never have a schema.org recipe page: social, video, shops, mail, banks, link shorteners.
PLATFORMS = set("""youtube.com youtu.be instagram.com tiktok.com facebook.com fb.com fb.watch messenger.com x.com twitter.com t.co
threads.net t.me telegram.me telegram.org wa.me whatsapp.com reddit.com redd.it pinterest.com pin.it linkedin.com lnkd.in snapchat.com
twitch.tv vimeo.com dailymotion.com spotify.com netflix.com primevideo.com amzn.to amzn.eu a.co ebay.it subito.it vinted.it
aliexpress.com temu.com shein.com zalando.it etsy.com icloud.com live.com outlook.com office.com hotmail.com gmail.com yahoo.com
libero.it virgilio.it tiscali.it aruba.it pec.it dropbox.com wetransfer.com zoom.us github.com bit.ly tinyurl.com goo.gl ow.ly
buff.ly is.gd cutt.ly rebrand.ly shorturl.at tiny.cc rb.gy poste.it posteitaliane.it postepay.it paypal.com paypal.me satispay.com
revolut.com n26.com intesasanpaolo.com unicredit.it bancobpm.it bper.it fineco.it ing.it bnl.it mps.it credem.it mediolanum.it
isybank.com hype.it bancaditalia.it inps.it agenziaentrate.gov.it gov.it pagopa.it spid.gov.it
forms.gle lnk.to linktr.ee beacons.ai bio.link lnk.bio linkin.bio taplink.cc ffm.to smarturl.it hoo.be mailchi.mp list-manage.com
sendgrid.net mandrillapp.com typeform.com jotform.com surveymonkey.com calendly.com""".split())
PLATFORM_NAMES = {"amazon", "google", "apple", "microsoft", "paypal", "ebay", "bank", "banca", "mail", "webmail", "login", "accounts", "auth"}  # any label: amazon.de, mail.example.com
# Words of the path or query that mean the GET does something (whole words), keys that carry a secret.
ACTION_WORDS = set("""unsubscribe unsub disiscriviti disiscrizione disiscrivi cancellati optout subscribe iscriviti iscrizione
confirm confirmation conferma confermare verify verification verifica activate activation attiva attivazione login logout
signin signout signup register registrati accedi esci password reset recover oauth authorize sso invite invito token session
checkout cart carrello pay pagamento payment delete elimina cancel annulla account approve accept rsvp vote""".split())
ACTION_STEMS = tuple("""unsub disiscri subscri iscriviti iscrizion confirm conferm verif activat deactiv disattiv remov cancel annull delet elimin
login logout signin signout signup reset""".split())  # a word starting so ("ConfirmSubscription", "confirmed", "remove", "cancellati")
ACTION_PARTS = ("unsubscribe", "disiscri", "password", "optout", "opt-out", "magiclink", "magic-link", "oauth", "logout", "login", "signin")  # also inside a word
SECRET_KEYS = set("token key apikey code sig signature auth otp nonce hash session sid ticket email mail user uid jwt secret pass pwd".split())
GAP = 30          # seconds between two sends from the same device
MAX_ITEMS = 50    # 50 lines of <= 60 characters stay under Telegram's 4096
OPEN, TICK = "▫️", "✅"
DAYS = "lun mar mer gio ven sab dom".split()
MONTHS = "gen feb mar apr mag giu lug ago set ott nov dic".split()

# Walking order through an Italian supermarket. A keyword of up to 4 letters must be the whole word ("sale" is not
# "salame"); a longer one is a prefix ("zucchin" for zucchine/zucchini).
SECTIONS = [
    ("🥦", "Frutta e verdura", "frutta verdur mela mele pera pere banan aranc limon lime mandarin clementin fragol uva kiwi ananas "
     "pesca pesche albicocc cilieg anguri melon pomodor insalat lattuga rucola spinac zucchin melanzan peperon carot cipoll aglio "
     "patat sedano finocch broccol cavol carciof asparag fungh basilic prezzemol rosmarin salvia zucca fagiolin piselli avocado "
     "zenzero porri porro radicchi cetriol ravanell bietol cicoria verza menta"),
    ("🥖", "Pane e forno", "pane panin pagnott focacc piadin grissin cracker brioche cornett croissant pizza pancarr panetton "
     "pandoro fette taralli friselle"),
    ("🥩", "Carne e pesce", "carne pollo tacchin manzo maial vitell salsicc macinat prosciutt salame pancett speck bresaola "
     "mortadella wurstel hamburger bistecc fettin cotolett arrost pesce salmone merluzz orata branzin spigola gamber cozze vongole "
     "calamar polpo seppi acciugh alici trota baccal agnello coniglio guanciale petto"),
    ("🧀", "Latticini e uova", "latte uova uovo burro yogurt panna mozzarell parmigian grana ricotta formagg stracchin mascarpon "
     "scamorz gorgonzol pecorin philadelphia emmental fontina provola taleggio kefir burrata"),
    ("🥫", "Dispensa", "pasta spaghett penne fusilli rigaton tagliatell lasagn gnocchi riso farina zucchero sale olio aceto "
     "passata pelati sugo pesto tonno legumi fagioli ceci lenticch biscott cereali marmellat confettur nutella miele caffè caffe "
     "cacao cioccolat lievito dado brodo maionese ketchup senape spezie pepe origano noci mandorl nocciol pinoli olive capperi "
     "polenta couscous orzo quinoa avena muesli patatine snack merendin"),
    ("🧊", "Surgelati", "surgelat gelat ghiaccio ghiaccioli bastoncini"),
    ("🧴", "Casa e igiene", "carta detersiv sapon sacchett spugn candeggin ammorbident dentifric spazzolin shampoo bagnoschiuma "
     "deodorant assorbent pannolin fazzolett rotoli scottex sgrassator pellicol alluminio stagnola lavastovigl lavatric "
     "brillantant anticalcar cotton rasoi detergent igienizzant salviett pile batterie lampadin"),
    ("🍷", "Bevande", "acqua birra vino succo succhi aranciata cola spremut bibit gassos limonata prosecco spumante aperol "
     "gin rum whisky vodka liquor amaro chinotto sprite fanta estathe tè the tisan"),
]
OTHER = ("📦", "Altro")
# The more specific section wins: "pesce surgelato" is frozen, "succo di frutta" a drink, "passata di pomodoro" pantry.
PRIORITY = ["Surgelati", "Casa e igiene", "Bevande", "Latticini e uova", "Dispensa", "Pane e forno", "Carne e pesce",
            "Frutta e verdura"]
_KEYS = {name: words.split() for _, name, words in SECTIONS}


class TelegramError(Exception):
    """Telegram refused or could not be reached; the message never contains the token."""


class Wait(Exception):
    def __init__(self, seconds):
        super().__init__(f"wait {seconds} s")
        self.seconds = seconds


def section(name):
    """The section an item belongs to ("Altro" when no keyword matches)."""
    words = re.findall(r"[a-zàèéìòù]+", name.lower())
    for sec in PRIORITY:
        if any(w == k or (len(k) > 4 and w.startswith(k)) for k in _KEYS[sec] for w in words):
            return sec
    return OTHER[1]


def _day(ts):
    t = time.localtime(ts)
    return f"{DAYS[t.tm_wday]} {t.tm_mday} {MONTHS[t.tm_mon - 1]}"


def render(items, ts, extra=0):
    """(HTML text, inline keyboard) for [(name, ticked)] sent at unix time `ts`; `extra` items did not fit."""
    groups = {}
    for name, done in items:
        groups.setdefault(section(name), []).append((name, done))
    n = len(items) + extra
    ticked = sum(d for _, d in items)
    head = f"🛒 <b>Spesa — {_day(ts)} · {n} {'cosa' if n == 1 else 'cose'}</b>" + (f" · {TICK} {ticked}/{len(items)}" if ticked else "")
    parts, buttons = [head], []
    for emoji, title in [(e, t) for e, t, _ in SECTIONS] + [OTHER]:
        if title not in groups:
            continue
        lines = [f"{emoji} <b>{title}</b>"]
        for name, done in groups[title]:
            lines.append(f"{TICK} <s>{html.escape(name)}</s>" if done else f"{OPEN} {html.escape(name)}")
            buttons.append({"text": f"{TICK if done else OPEN} {name}", "callback_data": f"t:{len(buttons)}"})
        parts.append("\n".join(lines))
    if extra:
        parts.append(f"… e altre {extra} cose (le vedi sull'Echo)")
    parts.append("<i>Inviata da Boxy · CyberTick</i>")
    return "\n\n".join(parts), {"inline_keyboard": [buttons[i:i + 2] for i in range(0, len(buttons), 2)]}


def chat():
    return Path(CHAT_FILE).read_text().strip()


def api(method, params, timeout=10):
    """One Bot API call (HTTPS, stdlib); its result, or TelegramError."""
    return _post(method, json.dumps(params).encode(), "application/json", timeout)


def api_upload(method, params, field, filename, data, timeout=30):
    """A Bot API call that sends one JPEG (multipart/form-data); params values are strings or numbers."""
    b = secrets.token_hex(16)
    head = "".join(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in params.items())
    head += f'--{b}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\nContent-Type: image/jpeg\r\n\r\n'
    return _post(method, head.encode() + data + f"\r\n--{b}--\r\n".encode(), "multipart/form-data; boundary=" + b, timeout)


def _post(method, body, ctype, timeout):
    try:
        token = Path(TOKEN_FILE).read_text().strip()
    except OSError:
        raise TelegramError("not configured (no token file)") from None
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=body, headers={"Content-Type": ctype})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:  # Telegram explains its refusals in the body; e.url would hold the token
        try:
            out = json.load(e)
        except ValueError:
            raise TelegramError(f"HTTP {e.code}") from None
    except (OSError, ValueError) as e:
        raise TelegramError(f"unreachable ({type(e).__name__})") from None
    if not out.get("ok"):
        raise TelegramError(str(out.get("description") or "refused"))
    return out["result"]


_sent = {}  # rate-limit key (device id) -> time of its last send
_send_lock = threading.Lock()  # one send at a time: a double tap waits, then gets Wait


def send_list(names, key, now=time.time):
    """Send the open items as a checklist: (number sent, Telegram's message). (0, None), nothing sent, for an empty list."""
    if not names:
        return 0, None
    with _send_lock:
        left = GAP - (now() - _sent.get(key, -GAP))
        if left > 0:
            raise Wait(int(left) + 1)
        shown = names[:MAX_ITEMS]  # shortcut: past 50 only a count; enough for one kitchen's list
        text, kb = render([(n[:60], False) for n in shown], now(), len(names) - len(shown))
        msg = api("sendMessage", {"chat_id": chat(), "text": text, "parse_mode": "HTML", "reply_markup": kb,
                            "disable_web_page_preview": True})
        _sent[key] = now()
    return len(names), msg


# ---------------------------------------------------------------- ticking in the chat

_ticks = {}  # (chat id, message id) -> [(name, ticked)]: two quick taps must not both start from the old message


def _strip(text):
    for p in (OPEN, TICK):
        if text.startswith(p + " "):
            return text[len(p) + 1:], p == TICK
    return text, False


def on_callback(q):
    """A tap on one of the checklist's buttons: tick or untick that line, in the chat only."""
    if (q.get("data") or "").startswith("cam:"):
        import camera
        return camera.on_callback(q)
    msg, data = q.get("message") or {}, q.get("data") or ""
    if str((msg.get("chat") or {}).get("id")) != chat() or not re.fullmatch(r"t:\d+", data):
        return api("answerCallbackQuery", {"callback_query_id": q["id"]})
    key = (msg["chat"]["id"], msg["message_id"])
    items = _ticks.get(key) or [_strip(b["text"]) for row in msg["reply_markup"]["inline_keyboard"] for b in row]
    n = int(data[2:])
    if n >= len(items):
        return api("answerCallbackQuery", {"callback_query_id": q["id"]})
    name, done = items[n]
    items[n] = (name, not done)
    extra = re.search(r"… e altre (\d+) cose", msg.get("text") or "")
    text, kb = render(items, msg["date"], int(extra[1]) if extra else 0)
    api("editMessageText", {"chat_id": key[0], "message_id": key[1], "text": text, "parse_mode": "HTML", "reply_markup": kb,
                            "disable_web_page_preview": True})
    # render() regroups by section: the order of the buttons may differ from the message's, so keep the new one
    _ticks[key] = [_strip(b["text"]) for row in kb["inline_keyboard"] for b in row]
    while len(_ticks) > 50:
        _ticks.pop(next(iter(_ticks)))
    api("answerCallbackQuery", {"callback_query_id": q["id"], "text": f"{OPEN if done else TICK} {name}"})


def links(msg):
    """Every http(s) link of a message, in order (hidden text links first)."""
    out = [e["url"] for e in msg.get("entities") or msg.get("caption_entities") or [] if e.get("type") == "text_link" and e.get("url")]
    return out + [m.group().rstrip(".,;:!?)]»”'\"") for m in URL_RE.finditer(msg.get("text") or msg.get("caption") or "")]


def link(msg):
    return next(iter(links(msg)), None)


def _host(url):
    return (urllib.parse.urlsplit(url).hostname or "").lower().rstrip(".")


def _recipe_site(url):
    host = _host(url)
    return any(host == d or host.endswith("." + d) for d in RECIPE_HOSTS)


_TOKEN_RE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|(?=[a-z0-9]*\d[a-z0-9]*\d)(?=[a-z0-9]*[a-z][a-z0-9]*[a-z])[a-z0-9]{16,}", re.I)


def _code(v, value=False):
    """A segment (or a parameter `value`) that is a code: dashes split it into short groups that all carry a digit («ab12-cd34-ef56-gh78»), or,
    for a value, 16+ base64/hex characters with a digit, mixed case or padding (an e-mail in base64)."""
    groups = v.split("-")
    if len(groups) > 2 and len(v.replace("-", "")) >= 16 and all(re.fullmatch(r"[a-z0-9]{1,8}", g, re.I) and re.search(r"\d", g) for g in groups):
        return True
    return bool(value and re.fullmatch(r"[A-Za-z0-9+/_]{16,}={0,2}", v) and (re.search(r"\d", v) or v.endswith("=") or (v.lower() != v and v.upper() != v)))


def refused(url):
    """Why a link is not opened (None: it may be); nothing is downloaded to decide. Platforms that never have a recipe, and links
    that look like an action or carry a secret: a GET on «unsubscribe», «confirm» or a magic login link would do it for the user."""
    try:
        u = urllib.parse.urlsplit(url)
        port = u.port
    except ValueError:
        return "link non valido"
    host = _host(url)
    if u.scheme.lower() not in ("http", "https") or not host:
        return "link non valido"
    if u.username or u.password or port not in (None, 80, 443):
        return "link con credenziali o porta insolita"
    labels = host.split(".")
    if any(".".join(labels[i:]) in PLATFORMS for i in range(len(labels))) or PLATFORM_NAMES & set(labels[:-1]):
        return "non è un sito di ricette"
    query = [(urllib.parse.unquote_plus(k), urllib.parse.unquote(v)) for k, _, v in (p.partition("=") for p in u.query.split("&") if p)
             if not k.lower().startswith("utm_")]  # utm_medium=email is a shared newsletter link; no «+» to space, it may be base64
    path = urllib.parse.unquote(u.path)
    rest = (path + "?" + " ".join(f"{k} {v}" for k, v in query)).lower()
    keys = " ".join(k for k, _ in query).lower()
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", path + " " + " ".join(f"{k} {v}" for k, v in query))  # split at capitals, _, - and digits
    words = [w.lower() for w in words]
    if (set(words) & ACTION_WORDS or any(w.startswith(ACTION_STEMS) for w in words) or {a + b for a, b in zip(words, words[1:])} & ACTION_WORDS
            or any(p in rest for p in ACTION_PARTS) or set(re.findall(r"[a-z]+", keys)) & SECRET_KEYS or _TOKEN_RE.search(rest)
            or any(_code(seg) for seg in path.split("/")) or any(_code(v, True) for _, v in query)):
        return "sembra un link che fa un'azione (iscrizione, accesso, conferma…) o contiene un codice"
    return None


_me_cache = {}


def _mentions_bot(msg):
    text = (msg.get("text") or msg.get("caption") or "").lower()
    if "@" not in text:
        return False
    if "u" not in _me_cache:
        try:
            _me_cache["u"] = "@" + str(api("getMe", {})["username"]).lower()
        except (TelegramError, KeyError, TypeError):
            return False
    return _me_cache["u"] in text


def _authorised(msg):
    """The configured group, or a private chat with a member of it (getChatMember); everything else is ignored."""
    if str((msg.get("chat") or {}).get("id")) == chat():
        return True
    if (msg.get("chat") or {}).get("type") == "private" and (msg.get("from") or {}).get("id"):
        try:
            return api("getChatMember", {"chat_id": chat(), "user_id": msg["from"]["id"]}).get("status") in ("creator", "administrator", "member")
        except TelegramError:
            return False
    return False


# ---------------------------------------------------------------- state kept across restarts (history/, rw volume)

_state, _state_lock = [], threading.RLock()  # {"rate": {chat: [unix times]}, "bad": {host: [failures, last]}, "photos": {id: plan}}


def _state_file():
    return Path(OFFSET_FILE).with_name("telegram-recipes.json")


def _st():
    if not _state:
        try:
            got = json.loads(_state_file().read_text())
        except (OSError, ValueError):
            got = {}
        _state.append({k: got.get(k) if isinstance(got.get(k), dict) else {} for k in ("rate", "bad", "photos")})
    return _state[0]


def _save_state():
    try:
        tmp = _state_file().with_name(".telegram-recipes.json.tmp")
        tmp.write_text(json.dumps(_st()))
        os.replace(tmp, _state_file())
    except OSError as e:  # limits and the bad list then last until a restart; photos of a recipe being imported may stay missing
        print("telegram state:", type(e).__name__, file=sys.stderr)


def _allowed(chat_id, now=None):
    """True and counted when this chat is under RATE."""
    now = time.time() if now is None else now
    with _state_lock:
        rate = _st()["rate"]
        seen = [t for t in rate.get(str(chat_id), []) if now - t < RATE[-1][0]]
        if any(sum(now - t < span for t in seen) >= most for span, most in RATE):
            return False
        rate[str(chat_id)] = seen + [now]
        for k in [k for k, v in rate.items() if not v or now - max(v) > RATE[-1][0]]:
            rate.pop(k)
        _save_state()
        return True


def _bad(host, now=None):
    now = time.time() if now is None else now
    with _state_lock:
        n, last = _st()["bad"].get(host, (0, 0))
        return n >= BAD_TRIES and now - last < BAD_S


def _outcome(host, ok, now=None):
    """A recipe clears the host; no recipe counts against it (trusted recipe sites never)."""
    now = time.time() if now is None else now
    if _recipe_site("https://" + host + "/"):
        return
    with _state_lock:
        bad = _st()["bad"]
        if ok:
            bad.pop(host, None)
        else:
            n, last = bad.get(host, (0, 0))
            bad[host] = [(n if now - last < BAD_S else 0) + 1, now]
        for k in [k for k, (_, t) in bad.items() if now - t > BAD_S]:
            bad.pop(k)
        _save_state()


# ---------------------------------------------------------------- the worker: links first, then photos one step at a time

_jobs = queue.PriorityQueue()  # (0, n, "link", (message, url, loud)) before (1, n, "photos", (plan, step)): a link waits one step at most
_seq = itertools.count()
_worker, _worker_lock = [], threading.Lock()
_budget = {}  # recipe id -> [photo failures, time.monotonic() deadline], per run (a restart starts it again)
QUEUE_MAX = 20


def _put(prio, kind, args):
    _jobs.put((prio, next(_seq), kind, args))
    with _worker_lock:
        if not _worker or not _worker[0].is_alive():
            _worker[:] = [threading.Thread(target=_work, name="telegram-recipes", daemon=True)]
            _worker[0].start()


def _say(msg, text):
    api("sendMessage", {"chat_id": msg["chat"]["id"], "text": text, "disable_web_page_preview": True,
                        "reply_parameters": {"message_id": msg["message_id"], "allow_sending_without_reply": True}})


def on_message(msg):
    """A link in an authorised chat becomes a recipe. Private (or a group message that mentions the bot): every outcome is
    answered. Group: any site but the bad list, and only a saved recipe is answered. The import itself runs on the worker thread."""
    if (msg.get("from") or {}).get("is_bot"):
        return
    import camera
    if camera.is_command(msg):  # /cucina: the kitchen photo, answered in private (camera.py)
        return camera.on_command(msg)
    urls = links(msg)
    if not urls or not _authorised(msg):
        return
    loud = str((msg.get("chat") or {}).get("id")) != chat() or _mentions_bot(msg)
    why = None
    for u in urls:
        why = refused(u) or (None if loud or _recipe_site(u) or not _bad(_host(u)) else "sito che non ha dato ricette")
        if not why:
            break
    if why:
        print("telegram recipe: skipped", _host(u) or "?", "-", why, file=sys.stderr)
        return _say(msg, f"Non apro il link: {why}") if loud else None
    if sum(j[0] == 0 for j in list(_jobs.queue)) >= QUEUE_MAX or not _allowed(msg["chat"]["id"]):
        print("telegram recipe: too many links from one chat", file=sys.stderr)
        return _say(msg, "Troppi link: al massimo 6 ogni 10 minuti e 30 al giorno. Riprova più tardi.") if loud else None
    _put(0, "link", (msg, u, loud))


def _work():
    while True:
        _, _, kind, args = _jobs.get()
        try:
            (_import if kind == "link" else _photos)(*args)
        except Exception as e:  # one bad job must not stop the worker
            print("telegram recipe:", type(e).__name__, e, file=sys.stderr)
        finally:
            _jobs.task_done()


def _import(msg, url, loud):
    import recipes
    later = []
    try:
        code, obj = recipes.import_reply(url, later=later, guard=refused)
    except Exception as e:  # the answer must come even when the import breaks
        print("telegram recipe:", type(e).__name__, e, file=sys.stderr)
        code, obj = 500, {"error": "errore interno"}
    print("telegram recipe:", _host(url), code, file=sys.stderr)  # never the whole URL: it may carry a token
    if code in (201, 422):
        _outcome(_host(url), code == 201)
    if code == 201 and later:
        plan = later[0]
        with _state_lock:
            _st()["photos"][plan["id"]] = plan
            _save_state()
        _budget[plan["id"]] = [0, time.monotonic() + PHOTOS_TOTAL]
        _put(1, "photos", (plan, 0))
    if code != 201 and not loud:
        return  # in the group a link that is not a recipe, or a site that failed, is not worth a message
    _say(msg, f"Ricetta salvata: {obj['title']}" + (" · foto in arrivo" if later else "") if code == 201
         else f"Non ho salvato la ricetta: {obj.get('error') or 'errore'}")


def _photos(plan, step):
    """One step of a stored recipe's photos (step 0: the cover), then the next one is queued; at the end the plan is forgotten."""
    import recipes
    fails, end = _budget.setdefault(plan["id"], [0, time.monotonic() + PHOTOS_TOTAL])
    more = False
    try:
        if fails < PHOTO_FAILS and time.monotonic() < end:
            got = recipes.add_photos(plan, step)  # None: the recipe was deleted or replaced meanwhile
            if got is not None:
                _budget[plan["id"]][0] += got
                more = step < len(plan["steps"])
    finally:
        if more:
            _put(1, "photos", (plan, step + 1))
        else:
            recipes.photos_done(plan)
            _budget.pop(plan["id"], None)
            with _state_lock:
                if _st()["photos"].get(plan["id"]) == plan:  # not a newer import of the same recipe
                    _st()["photos"].pop(plan["id"])
                    _save_state()


def resume():
    """After a restart: the photos of the recipes whose import was cut short (their text is already stored)."""
    with _state_lock:
        plans = list(_st()["photos"].values())
    for plan in plans:
        _put(1, "photos", (plan, 0))


def _offset():
    try:
        return int(Path(OFFSET_FILE).read_text()) or None
    except (OSError, ValueError):
        return None


def _save_offset(offset):
    try:
        Path(OFFSET_FILE).write_text(str(offset))
    except OSError as e:  # the poll goes on; a restart may replay one batch (a re-imported page replaces itself)
        print("telegram offset:", type(e).__name__, file=sys.stderr)


def poll_once(offset):
    """One long poll for button taps and messages; the next offset (saved, so a restart does not replay)."""
    for u in api("getUpdates", {"timeout": 50, "allowed_updates": ["callback_query", "message"], **({"offset": offset} if offset else {})},
                 timeout=60):
        offset = u["update_id"] + 1
        _save_offset(offset)  # before handling it: an update that kills the process must not come back at every restart
        try:
            if "callback_query" in u:
                on_callback(u["callback_query"])
            elif "message" in u:
                on_message(u["message"])
        except Exception as e:  # one bad update must not stop the poller
            print("telegram update:", type(e).__name__, e, file=sys.stderr)
    return offset


def start_poller():
    """Background long polling for the checklist's buttons, when Telegram is configured."""
    if not (os.access(TOKEN_FILE, os.R_OK) and os.access(CHAT_FILE, os.R_OK)) or not Path(TOKEN_FILE).stat().st_size:
        return None

    resume()

    def run():
        offset, backoff = _offset(), 5
        while True:
            try:
                offset, backoff = poll_once(offset), 5
            except Exception as e:
                print("telegram poll:", type(e).__name__, e, file=sys.stderr)
                time.sleep(backoff)
                backoff = min(300, backoff * 2)

    t = threading.Thread(target=run, name="telegram-poll", daemon=True)
    t.start()
    return t
