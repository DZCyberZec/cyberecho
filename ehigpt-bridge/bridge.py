"""OpenAI-style /v1/chat/completions for TECHO5, answered by the Responses API on the user's ChatGPT plan.

The caller is TECHO5's echod/internal/lib/llm/llm.go: string contents, roles system/user/assistant/tool,
function tools, one non-streamed answer back. Upstream is always the public api.openai.com/v1.
"""

import contextlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import sys
import threading
import time
import unicodedata
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import auth
import capture
import homeassistant
import intents
from intents import fix_call_args, local_intent
import local
import search
import wake2
from replies import _place, local_reply, recipe_opening

API_BASE = "https://api.openai.com/v1"
NAMESPACE = "cyberecho"
# Shorter answers are quicker twice: fewer tokens to write and less audio to synthesize.
# The first sentence is spoken while the rest is still being written (CyberTick streams by clause): short, it starts sooner.
ITALIAN = ("Rispondi sempre in italiano. La risposta viene letta ad alta voce in cucina: al massimo 25 parole, salvo "
           "che ti chiedano esplicitamente dettagli o una ricetta passo passo. Comincia con la risposta diretta in una "
           "prima frase di poche parole chiusa da un punto (\"Nel 1960.\", \"Sì, alle 20:45.\"), poi se serve una frase breve. "
           "Niente elenchi, markdown, emoji o simboli. La domanda arriva da un riconoscimento vocale italiano "
           "e può avere parole storpiate (es. \"blocco in cefalico\" = \"tronco encefalico\"): rispondi al "
           "significato più probabile senza farlo notare.")
# The caller's system prompt is never sent (anyone with the bridge key could steer the model with it):
# these replace TECHO5's own rules (assistant.go instructions()), plus the date and place parsed out of it.
DEVICE_RULES = ("Usa gli strumenti per agire su questo dispositivo, poi di' in breve cosa hai fatto. Fai solo ciò che "
                "è chiesto: un timer è un timer, mai anche una sveglia. Una sveglia detta senza mattina o sera è di "
                "mattina dalle 4 alle 11, altrimenti la prossima che arriva: di' quale hai scelto. Se non puoi fare "
                "qualcosa dillo chiaramente, e non dire mai di aver fatto qualcosa che uno strumento non ha fatto. "
                "Una domanda che non nomina un luogo riguarda il luogo del dispositivo. Scrivi i numeri in cifre "
                "(1960, alle 20:30, 3,5 kg, 45%, 17°), ma ordinali e frazioni in lettere (primo, mezza tazza). Cultura generale, storia, scienza, geografia, parole e come funzionano le cose: "
                "rispondi subito dalla tua conoscenza, senza cercare e senza dire che non puoi verificare (se è una "
                "leggenda, di' \"si racconta\"). Solo ciò che cambia (notizie, risultati, orari di apertura, prezzi, "
                "eventi, meteo di altre città) cercalo con web_search se c'è, e non inventare mai date, orari o "
                "prezzi.")
# Replaces the device's description ("anything ... you are not sure of"): with it the model searched for the year
# Fausto Coppi died (12 nov), a 2-round turn of 10 s for what it knows.
WEB_SEARCH_DESCRIPTION = ("Cerca sul web solo ciò che cambia: calendari e risultati sportivi, notizie, orari di apertura, "
                          "prezzi, eventi, meteo di altre città. Mai per cultura generale, storia o date del passato.")
# Every tool TECHO5 v1.6.33 offers (techo5/echod/internal/feature/assistant/*.go); any other is dropped.
TECHO5_TOOLS = frozenset({
    "add_todo", "calendar", "call_device", "cancel_timers", "delete_alarm", "find_radio", "list_alarms",
    "list_callees", "list_stations", "list_timers", "play_music", "play_news", "play_radio", "read_page",
    "read_todo", "save_station", "set_alarm", "set_volume", "show_on_screen", "start_timer", "stop", "weather",
    "weather_elsewhere", "web_search",
    # CyberTick's own (ToolRegistry, cybertick/app/.../ui/*.kt): page switch, cooking mode, Spesa (§12u)
    "open_screen", "open_recipe", "recipe_step", "send_shopping_list", "add_shopping_items", "shopping_dictation",
    "clear_shopping_list", "last_shopping_list",  # §12v
    "show_camera",  # Telecamere (CAMERAS-PLAN §11)
    "show_recipe"})  # a recipe asked by voice, written by RECIPE_PATH (§12aa)
# §12aa: show_recipe opens the page at once; the app then asks RECIPE_PATH, which streams the model's recipe as these
# lines. Lines, not JSON: each ingredient and step can be shown the moment its line ends.
RECIPE_PATH = "/v1/recipe"
# §12ar: the Echo's near misses (its score 0.45 .. its threshold) come here as raw 16 kHz mono PCM, ~2.5 s, for
# openWakeWord to confirm; WAKE2=0 turns it off (404: the Echo then just stays asleep).
WAKE2_PATH = "/v1/wake2"
WAKELOG_PATH = "/v1/wakelog"  # §12bd: CyberTick's numbers for each wake and near miss
WAKE2_MAX = 4 * 32000  # 4 s
RECIPE_RULES = ("Scrivi la ricetta del piatto chiesto, per 4 persone, come la farebbe un buon cuoco di casa italiano. Rispondi "
                "solo con righe in questo formato e in questo ordine, senza nient'altro (niente markdown, numeri dei passi o righe vuote):\n"
                "T <nome del piatto>\nM <minuti totali, solo il numero>\nI <quantità>|<unità>|<ingrediente>\nS <minuti del timer>|<passo>\n"
                "Una riga I per ingrediente: quantità in cifre col punto per i decimali (0.5); unità corta (g, kg, ml, l, cucchiai, "
                "cucchiaini, spicchi, pizzico) o vuota per i pezzi; per il q.b. quantità vuota e unità q.b. Esempi: \"I 320|g|spaghetti\", "
                "\"I 3||uova\", \"I |q.b.|sale\". Una riga S per passo, 1 o 2 frasi pratiche e chiare; i minuti solo se nel passo c'è da "
                "aspettare (cottura, riposo, lievitazione), altrimenti 0. Al massimo 15 ingredienti e 10 passi. La richiesta arriva da un "
                "riconoscimento vocale e può avere parole storpiate: scegli il piatto più probabile. Se non è un piatto né una bevanda, "
                "scrivi solo NO.")
# §12ak: a recipe the model wrote is kept by (model, normalised name): the same dish asked again within RECIPE_TTL costs no model call.
# In memory (a restart empties it); at most RECIPE_CACHE_MAX[0] recipes, RECIPE_CACHE_MAX[1] bytes of text in all, 16 KB each.
RECIPE_TTL = 24 * 3600
RECIPE_CACHE_MAX = (32, 128 * 1024)
_recipes, _recipes_lock = {}, threading.Lock()  # key -> (stored at, text); insertion order = oldest first
MAX_BODY = 256 * 1024        # a TECHO5 turn is a few KB
MAX_MESSAGES = 200
MAX_LINE = 1 << 20           # one SSE line
MAX_EVENTS = 20000           # one answer's events
MAX_STREAM = 16 << 20        # one answer's bytes
TURN_DEADLINE = 50           # whole turn incl. token refresh; TECHO5 gives up at 60 s
HOME_ROUNDS = 3              # rounds of the bridge's own light tools within one turn
REQUEST_TIMEOUT = 10         # reading one incoming request
# Every 200 reply says who answered: "local" (the bridge itself) or "gpt" (the model). A stream also gets
# `event: route` with data {"route": "gpt"} once the model is called, {"route": "search"} instead when the bridge searches
# first (search.py), and {"route": "search"} when the model asks the device for web_search.
ROUTE_HEADER = "X-CyberEcho-Route"
PING_EVERY = 5               # streaming: an SSE comment this often, so CyberTick (no byte for 20 s = hung) waits out a slow turn
# §12bd: no text from ChatGPT this long after the turn became its: a short phrase from the speech server's FIXED cache
# (voice.py), so the first voice comes at ~2 s instead of ~5-6 s. 12+ characters: CyberTick's Clauses cuts no shorter sentence.
# 1.8, not 1.2 (giro 2): ChatGPT's first text comes at 1.4-2.7 s at night, and one that comes while the stand-in still
# speaks waits for its end; with the speech server's trimmed tail the stand-in now ends ~1.3 s after it starts.
WAIT_AFTER = 1.8
WAIT_SAID = "Vediamo subito."  # voiced 1.1 s; "Allora, vediamo." 1.7 s, measured 16 nov

# Plan-usage codes from errors-and-recovery, as (status for TECHO5, what to say).
PLAN_ERRORS = {
    "subscription_sharing_user_not_eligible": (403, "Il piano ChatGPT di questo account non consente questo uso."),
    "subscription_sharing_usage_limit_exceeded": (429, "Limite di utilizzo del piano ChatGPT raggiunto: vedi chatgpt.com/settings/usage."),
    "subscription_sharing_usage_unavailable": (503, "Il servizio ChatGPT non è disponibile ora: riprova tra poco."),
    "subscription_sharing_user_unavailable": (503, "Il servizio ChatGPT non è disponibile ora: riprova tra poco."),
    "subscription_sharing_invalid_user": (401, "Accesso ChatGPT non valido: rifai il login."),
}


class BridgeError(Exception):
    def __init__(self, status, message, code=None):
        super().__init__(message)
        self.status, self.message, self.code = status, message, code


def _by_status(status, code=None):
    if code in PLAN_ERRORS:
        s, m = PLAN_ERRORS[code]
        return BridgeError(s, m, code)
    if status == 401:
        return BridgeError(401, "Accesso ChatGPT non accettato: rifai il login.", code)
    if status == 403:
        return BridgeError(403, "Richiesta non permessa per questo account ChatGPT.", code)
    if status == 429:
        return BridgeError(429, "Troppe richieste o limite raggiunto: riprova più tardi.", code)
    if status >= 500:
        return BridgeError(503, "Il servizio ChatGPT non è disponibile ora: riprova tra poco.", code)
    return BridgeError(502, "Il servizio ChatGPT ha rifiutato la richiesta.", code)


def _bad(msg):
    raise ValueError(msg)


def device_facts(msgs):
    """Date, time and place read out of TECHO5's system prompt: the only part of it the model gets."""
    out = []
    if n := local.now(msgs):
        out.append(f"Adesso è {local.giorno(n.date(), year=True)}, ore {n:%H:%M}.")
    if re.fullmatch(r"[\w' -]{1,60}", place := _place(msgs)):
        out.append(f"Il dispositivo si trova a {place}.")
    return " ".join(out)


def to_responses(req, model):
    """Chat Completions request -> Responses body. Raises ValueError on input TECHO5 never sends."""
    msgs = req.get("messages")
    if not isinstance(msgs, list) or not msgs or len(msgs) > MAX_MESSAGES:
        _bad("messages must be a non-empty list")
    items = []
    for m in msgs:
        if not isinstance(m, dict) or not isinstance(m.get("content", ""), str):
            _bad("each message needs string content")
        role, text = m.get("role"), m.get("content", "")
        if role == "system":
            continue  # only device_facts() reads it
        elif role == "user":
            items.append({"role": "user", "content": text})
        elif role == "assistant":
            text = text.removeprefix(WAIT_SAID).strip()  # the model never hears its stand-in as its own words
            if text:
                items.append({"role": "assistant", "content": text})
            calls = m.get("tool_calls") or []
            if not isinstance(calls, list):
                _bad("tool_calls must be a list")
            for tc in calls:
                f = tc.get("function") if isinstance(tc, dict) else None
                if not isinstance(f, dict) or not all(isinstance(x, str) and x for x in (tc.get("id"), f.get("name"))):
                    _bad("bad tool call in history")
                args = f.get("arguments") or "{}"
                if not isinstance(args, str):
                    _bad("tool call arguments must be a JSON string")
                # namespace on an input function_call: openai-python ResponseFunctionToolCallParam.namespace
                items.append({"type": "function_call", "call_id": tc["id"], "name": f["name"],
                              "namespace": NAMESPACE, "arguments": args})
        elif role == "tool":
            if not isinstance(m.get("tool_call_id"), str) or not m["tool_call_id"]:
                _bad("tool message needs tool_call_id")
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": text})
        else:
            _bad("unknown role")
    body = {"model": model, "instructions": "\n\n".join(x for x in (device_facts(msgs), DEVICE_RULES, ITALIAN) if x), "input": items,
            "store": False, "stream": True}
    # temperature, reasoning_effort, chat_template_kwargs and the caller's model are dropped on purpose.
    tools = req.get("tools") or []
    if not isinstance(tools, list):
        _bad("tools must be a list")
    fns = []
    for t in tools:
        f = t.get("function") if isinstance(t, dict) else None
        if not isinstance(f, dict) or t.get("type") != "function" or not isinstance(f.get("name"), str):
            _bad("only function tools are supported")
        params = f.get("parameters") or {"type": "object", "properties": {}}
        if not isinstance(params, dict) or not isinstance(f.get("description", ""), str):
            _bad("bad function tool")
        if f["name"] not in TECHO5_TOOLS:
            continue
        # strict false: Responses would otherwise make the schema strict, turning TECHO5's optional
        # arguments (a timer's label) into required ones.
        fns.append({"type": "function", "name": f["name"],
                    "description": WEB_SEARCH_DESCRIPTION if f["name"] == "web_search" else f.get("description", ""),
                    "parameters": params, "strict": False})
    if fns:
        body["tools"] = [{"type": "namespace", "name": NAMESPACE,
                          "description": "Funzioni del dispositivo CyberEcho.", "tools": fns}]
    return body


def read_sse(stream, on_delta=None):
    """Read SSE until response.completed; anything else ending the stream is an error. Each piece of
    answer text also goes to `on_delta` as it comes."""
    data, events, total = [], 0, 0
    while True:
        line = stream.readline(MAX_LINE + 1)
        total += len(line)
        if len(line) > MAX_LINE or total > MAX_STREAM:
            raise BridgeError(502, "Risposta di ChatGPT troppo grande.")
        if line == b"":  # EOF; an event not closed by a blank line is dropped, as the SSE spec says
            raise BridgeError(502, "Risposta di ChatGPT interrotta.")
        if line in (b"\n", b"\r\n"):
            if data:
                events += 1
                if events > MAX_EVENTS:
                    raise BridgeError(502, "Risposta di ChatGPT troppo lunga.")
                payload = "\n".join(data)
                data = []
                if payload != "[DONE]":
                    ev = _json_object(payload)
                    if on_delta and ev.get("type") == "response.output_text.delta" and isinstance(ev.get("delta"), str):
                        on_delta(ev["delta"])
                    done = _event(ev)
                    if done is not None:
                        return done
            continue
        try:
            text = line.decode("utf-8").rstrip("\r\n")
        except UnicodeDecodeError:
            raise BridgeError(502, "Risposta di ChatGPT non leggibile.") from None
        if text.startswith("data:"):
            data.append(text[5:].removeprefix(" "))


def _json_object(raw):
    try:
        obj = json.loads(raw)
    except ValueError:
        obj = None
    if not isinstance(obj, dict):
        raise BridgeError(502, "Risposta di ChatGPT non leggibile.")
    return obj


def _dict(x):
    return x if isinstance(x, dict) else {}


def _event(ev):
    kind = ev.get("type")
    if kind == "response.completed":
        if not isinstance(ev.get("response"), dict):
            raise BridgeError(502, "Risposta di ChatGPT non leggibile.")
        return ev["response"]
    if kind == "response.failed":
        raise _by_status(502, _dict(_dict(ev.get("response")).get("error")).get("code"))
    if kind == "response.incomplete":
        raise BridgeError(502, "Risposta di ChatGPT incompleta.")
    if kind == "error":
        raise _by_status(502, ev.get("code") or _dict(ev.get("error")).get("code"))
    return None


def to_chat(resp, allowed):
    """Completed Responses object -> Chat Completions answer. Tool calls only for tools TECHO5 offered."""
    text, calls = [], []
    output = resp.get("output") or []
    if not isinstance(output, list):
        raise BridgeError(502, "Risposta di ChatGPT non leggibile.")
    for item in map(_dict, output):
        if item.get("type") == "message":
            parts = item.get("content") or []
            text += [c["text"] for c in map(_dict, parts if isinstance(parts, list) else [])
                     if c.get("type") == "output_text" and isinstance(c.get("text"), str)]
        elif item.get("type") == "function_call":
            if item.get("name") not in allowed or item.get("namespace") not in (None, NAMESPACE):
                raise BridgeError(502, "ChatGPT ha chiesto una funzione sconosciuta.")
            args = item.get("arguments") or "{}"
            if not isinstance(item.get("call_id"), str) or not item["call_id"] or not isinstance(args, str):
                raise BridgeError(502, "Risposta di ChatGPT non leggibile.")
            # §12an: the one place every model-chosen shopping add passes; the device then runs and says the corrected name
            calls.append({"id": item["call_id"], "type": "function",
                          "function": {"name": item["name"], "arguments": fix_call_args(item["name"], args)}})
    content = "".join(text).strip()
    if not content and not calls:
        raise BridgeError(502, "ChatGPT non ha dato una risposta.")
    message = {"role": "assistant", "content": content}
    if calls:
        message["tool_calls"] = calls
    return {"id": str(resp.get("id", "")), "object": "chat.completion", "created": int(time.time()),
            "model": str(resp.get("model", "")),
            "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if calls else "stop"}]}


def _new_conn(timeout):
    u = urllib.parse.urlsplit(API_BASE)
    return (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.netloc, timeout=timeout)


# One spare connection, already through TCP+TLS, so a turn skips the handshake (0.1–0.8 s measured).
# Each connection carries one request only and is then closed: no response draining, no reuse state.
SPARE_MAX_AGE = 45  # shortcut: idle cut-off guessed below common 60 s server limits; a stale spare is retried once
_spare, _spare_lock, _spare_wanted = [], threading.Lock(), threading.Event()


def _take_spare():
    """A connected spare younger than SPARE_MAX_AGE, or None."""
    with _spare_lock:
        got = _spare.pop() if _spare else None
    _spare_wanted.set()
    if got and time.monotonic() - got[1] < SPARE_MAX_AGE:
        return got[0]
    if got:
        got[0].close()
    return None


def _keep_spare(stop):
    """Background loop: keeps one fresh connected spare until `stop` is set."""
    while not stop.is_set():
        with _spare_lock:
            fresh = _spare and time.monotonic() - _spare[0][1] < SPARE_MAX_AGE - 5
        if not fresh:
            conn = _new_conn(10)
            try:
                conn.connect()
            except OSError:
                conn.close()
            else:
                with _spare_lock:
                    old, _spare[:] = list(_spare), [(conn, time.monotonic())]
                for c, _ in old:
                    c.close()
        _spare_wanted.wait(5)
        _spare_wanted.clear()
    with _spare_lock:
        old, _spare[:] = list(_spare), []
    for c, _ in old:
        c.close()


def start_warm_spare():
    """Start keeping a spare connection; returns the Event that stops it."""
    stop = threading.Event()
    threading.Thread(target=_keep_spare, args=(stop,), daemon=True).start()
    return stop


@contextlib.contextmanager
def _upstream(method, path, token, seconds, body=None):
    """One request to API_BASE that is cut off after `seconds` in all, however slowly it trickles."""
    conn = _take_spare()
    warm = conn is not None
    if warm:
        conn.timeout = seconds
        conn.sock.settimeout(seconds)
    else:
        conn = _new_conn(seconds)
    expired, sock = threading.Event(), []

    def cut():
        expired.set()
        for s in sock:  # conn.sock itself is dropped once a response says it will close
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)  # unblocks the reader; the stream ends here

    timer = threading.Timer(seconds, cut)
    timer.daemon = True
    timer.start()
    try:
        data = None if body is None else json.dumps(body).encode()
        headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json",
                   "Accept": "text/event-stream" if body is not None else "application/json"}
        try:
            if not warm:
                conn.connect()
            sock.append(conn.sock)
            if expired.is_set():  # the deadline passed while connecting
                cut()
            try:
                conn.request(method, urllib.parse.urlsplit(API_BASE).path + path, body=data, headers=headers)
                r = conn.getresponse()
            except (ConnectionError, http.client.RemoteDisconnected, ssl.SSLEOFError):
                if not warm or expired.is_set():
                    raise
                # The server dropped the idle spare before reading anything: safe to send once more.
                conn.close()
                conn = _new_conn(seconds)
                conn.connect()
                sock.append(conn.sock)
                conn.request(method, urllib.parse.urlsplit(API_BASE).path + path, body=data, headers=headers)
                r = conn.getresponse()
            if r.status != 200:
                raise _by_status(r.status, _dict(_dict(_json_or_none(r.read(1 << 16))).get("error")).get("code"))
            yield r
        except OSError:  # includes the read the cut-off interrupts
            raise BridgeError(503, "ChatGPT non raggiungibile o connessione caduta.") from None
    except BridgeError:
        if expired.is_set():
            raise BridgeError(504, "ChatGPT ci mette troppo: riprova.") from None
        raise
    finally:
        timer.cancel()
        conn.close()


def _json_or_none(raw):
    try:
        return json.loads(raw)
    except ValueError:
        return None


# host:port of the Wyoming speech server: an answer is sent there as soon as it is written, so its speech
# is being made during the ~0.8 s the device takes to ask for it (measured). Empty: off.
PREFETCH_TTS = os.environ.get("PREFETCH_TTS", "")


def prefetch(text):
    if not PREFETCH_TTS or not text:
        return

    def send():
        host, _, port = PREFETCH_TTS.rpartition(":")
        body = json.dumps({"text": text}).encode()
        head = json.dumps({"type": "cyberecho-prefetch", "data_length": len(body)}).encode()
        try:
            with socket.create_connection((host, int(port)), timeout=2) as s:
                s.sendall(head + b"\n" + body)
        except OSError:
            pass  # only a head start: the device's own request still gets the speech
    threading.Thread(target=send, daemon=True).start()


def _own(item, allowed):
    """A call to the bridge's own Home Assistant tools: run here, never sent to TECHO5."""
    item = _dict(item)
    ns, name = item.get("namespace"), item.get("name")
    return item.get("type") == "function_call" and (
        ns == homeassistant.NAMESPACE or (ns is None and name in homeassistant.NAMES and name not in allowed))


def _log_turn(kind, started, **kw):
    """One line per turn on stderr, timings and sizes only: never the text."""
    sys.stderr.write("turn %s %.3fs %s\n" % (kind, time.monotonic() - started, " ".join(f"{k}={v}" for k, v in kw.items())))


GPT_OFF = os.environ.get("GPT_OFF", "") == "1"
_ALARM_WORD = re.compile(r"sveglia|svegli|allarm", re.I)


def _drop_blind_alarm(choice, asked):
    """A misheard sentence made the model set a 6:30 alarm (2 dec, "ci voglio un'occhiana"): alarms only on an alarm word."""
    msg = choice["message"]
    if _ALARM_WORD.search(asked or ""):
        return
    keep = [c for c in msg.get("tool_calls", []) if c["function"]["name"] not in ("set_alarm", "delete_alarm")]
    if len(keep) == len(msg.get("tool_calls", [])):
        return
    msg["tool_calls"] = keep
    if not keep:
        del msg["tool_calls"]
        msg["content"] = "Non ho capito."  # shortcut: a streaming client may already have spoken the model's own text
        choice["finish_reason"] = "stop"


def answer(req, model, cfg, on_delta=None, on_route=None):
    """One TECHO5 turn: translate, call the plan, return the Chat Completions answer, within TURN_DEADLINE.
    With `on_delta` (a streaming client), the model's text also goes there as it is written; `on_route("gpt")`
    is called once the turn is the model's, before any wait for it."""
    started = time.monotonic()
    deadline = started + TURN_DEADLINE
    body = to_responses(req, model)  # validates first: a malformed request is a 400 either way
    allowed = {t["name"] for ns in body.get("tools", []) for t in ns["tools"]}
    said, call = local_reply(req["messages"]), None
    last = req["messages"][-1]
    text_in = last.get("content") if last.get("role") == "user" and isinstance(last.get("content"), str) else ""  # for capture.py only
    kind = "reply" if said is not None else "say"  # a confirmation after a device tool ran, or a spoken-only local answer
    if said is None and (hit := local_intent(req["messages"], allowed)):
        # §12ak: a recipe asked by voice is opened with its first words at once; the app's tool then waits for the site (up to 3.5 s)
        said, call = (hit[1], None) if hit[0] == "say" else (recipe_opening(req["messages"]) if hit[1]["function"]["name"] == "show_recipe" else "", hit[1])
    elif said is None and intents.noise(req["messages"]):
        said, kind = "", "noise"  # §12bd: an empty answer, not ChatGPT's "Più cosa?"; stream event route "noise" for the app
    if said is not None:
        prefetch(said)
        _log_turn("local", started, call=call["function"]["name"] if call else "-")
        capture.bridge(route="local", text_in=text_in, intent=call["function"]["name"] if call else kind,
                       tools=[call["function"]["name"]] if call else [], reply=said, took_s=round(time.monotonic() - started, 3))
        message = {"role": "assistant", "content": said} | ({"tool_calls": [call]} if call else {})
        return {"id": "noise" if kind == "noise" else "local", "object": "chat.completion", "created": int(time.time()), "model": "local",
                "choices": [{"index": 0, "message": message, "finish_reason": "tool_calls" if call else "stop"}]}
    msgs = req["messages"]
    asked = msgs[-1].get("content", "") if msgs[-1].get("role") == "user" else ""
    if GPT_OFF:  # test switch: only the local commands answer; the rest gets this, no model call
        said = "Non ho capito."
        if msgs[-1].get("role") == "tool":  # a device tool already ran; a known no-op must not say "Fatto."
            said = "Non sta suonando niente." if str(msgs[-1].get("content", "")).strip() == "stopped anything playing" else "Fatto."
        prefetch(said)
        _log_turn("off", started)
        capture.bridge(route="off", text_in=text_in, reply=said, took_s=round(time.monotonic() - started, 3))
        return {"id": "off", "object": "chat.completion", "created": int(time.time()), "model": "local",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": said}, "finish_reason": "stop"}]}
    searching = bool(search.SEARCH_URL and asked and search.wanted(asked))
    if on_route:
        on_route("search" if searching else "gpt")
    if searching:  # ~0.4 s (§12r), instead of a model round that asks the device for it
        t = time.monotonic()
        q = search.query(asked, _place(msgs))
        found = search.run(q)
        searched = "%.2fs" % (time.monotonic() - t) if found else "failed"
        if found:
            body["input"].append({"role": "developer", "content": f"Risultati di una ricerca web fatta adesso ({q}):\n{found}\n"
                                  "Rispondi da questi risultati; se non dicono la risposta, dillo in breve."})
            # Offered web_search anyway, the model searched again (12 nov, "la nazionale gioca stasera?": +3 s, a second round).
            tools = [ns | {"tools": [t for t in ns["tools"] if t["name"] != "web_search"]} for ns in body.pop("tools", [])]
            if tools := [ns for ns in tools if ns["tools"]]:
                body["tools"] = tools
    try:
        token = auth.access_token(cfg, timeout=min(30, TURN_DEADLINE))
    except auth.AuthError as e:
        raise BridgeError(401, str(e)) from None
    home = homeassistant.config() is not None
    if home and not searching:  # web text in the context must not be able to drive the lights
        body.setdefault("tools", []).append(homeassistant.TOOLS)
    first, ran = [], []  # when the first answer text came, and the light tools run, for the turn log

    def delta(text):
        first or first.append(time.monotonic() - started)
        if on_delta:
            on_delta(text)
    for rounds in range(HOME_ROUNDS + 1):
        left = deadline - time.monotonic()
        if left <= 0:
            raise BridgeError(504, "ChatGPT ci mette troppo: riprova.")
        with _upstream("POST", "/responses", token, left, body) as r:
            resp = read_sse(r, delta)
        output = resp.get("output")
        own = [i for i in output if _own(i, allowed)] if home and isinstance(output, list) else []
        if not own:
            break
        resp = resp | {"output": [i for i in output if i not in own]}
        if rounds == HOME_ROUNDS:
            break  # still asking after HOME_ROUNDS: those calls are dropped, not run
        outs = []
        for i in own:
            call_id, name, args = i.get("call_id"), i.get("name"), i.get("arguments") or "{}"
            if not all(isinstance(x, str) and x for x in (call_id, name, args)):
                raise BridgeError(502, "Risposta di ChatGPT non leggibile.")
            ran.append(name)
            outs.append(homeassistant.run(name, args))
            body["input"] += [{"type": "function_call", "call_id": call_id, "name": name,
                               "namespace": homeassistant.NAMESPACE, "arguments": args},
                              {"type": "function_call_output", "call_id": call_id, "output": outs[-1]}]
        # Only switching, nothing said or asked of the device: comanda's sentence is already the answer, and
        # the model's second round (1.5-3 s) would only say it again.
        if all(i.get("name") == "luci_comanda" for i in own) and not any(o.startswith("errore") for o in outs) \
                and not any(_dict(i).get("type") in ("message", "function_call") for i in resp["output"]):
            resp = resp | {"output": [{"type": "message", "content": [{"type": "output_text", "text": " ".join(outs)}]}]}
            break
        # A TECHO5 call in the same answer goes back to TECHO5 now; the light calls already ran, but
        # TECHO5's history will not carry them into its next request.
        if any(_dict(i).get("type") == "function_call" for i in resp["output"]):
            break
    out = to_chat(resp, allowed)
    # the alarm word may be in an earlier turn ("svegliami" -> "a che ora?" -> "alle sette", or a retry after a tool error)
    users = [m.get("content") for m in msgs if m.get("role") == "user" and isinstance(m.get("content"), str)]
    _drop_blind_alarm(out["choices"][0], " ".join(users[-3:]))
    if not out["choices"][0]["message"].get("tool_calls") and not (on_delta and first):
        prefetch(out["choices"][0]["message"]["content"])  # a streaming client asks for its own pieces
    usage = _dict(resp.get("usage"))
    _log_turn("gpt", started, rounds=rounds + 1, tools=",".join(ran) or "-", search=searched if searching else "-", first_text="%.3fs" % first[0] if first else "-",
              tokens_in=usage.get("input_tokens", "-"), tokens_out=usage.get("output_tokens", "-"))
    msg = out["choices"][0]["message"]
    capture.bridge(route="search" if searching else "gpt", text_in=text_in, searched=bool(searching and found), rounds=rounds + 1,
                   tools=ran + [c["function"]["name"] for c in msg.get("tool_calls", [])], reply=msg.get("content") or "",
                   took_s=round(time.monotonic() - started, 3))
    return out


def _recipe_key(name):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFD", name.casefold()).encode("ascii", "ignore").decode()))


def _recipe_kept(key, text=None):
    """The kept recipe for `key`; with `text`, keep it (only a whole one: title, an ingredient and a step) and make room."""
    now = time.time()
    with _recipes_lock:
        for k in [k for k, (t, _) in _recipes.items() if now - t > RECIPE_TTL]:
            del _recipes[k]
        if text is None:
            return _recipes.get(key, (0, None))[1]
        if len(text) <= 16384 and all(re.search(rf"^{c} ", text, re.M) for c in "TIS"):
            _recipes.pop(key, None)
            _recipes[key] = (now, text)
            while len(_recipes) > RECIPE_CACHE_MAX[0] or sum(len(v[1]) for v in _recipes.values()) > RECIPE_CACHE_MAX[1]:
                del _recipes[next(iter(_recipes))]


def recipe(name, model, cfg, on_delta):
    """The model's recipe for `name` as RECIPE_RULES lines, each piece of text to `on_delta` as it is written."""
    started = time.monotonic()
    key = (model, k) if (k := _recipe_key(name)) else None  # another model writes another recipe: the kept one is the model's own
    if key and (kept := _recipe_kept(key)):
        on_delta(kept)
        return _log_turn("recipe", started, cache="hit")
    # effort low: by default the model thought for ~180 tokens first (first line at 4.9-6.4 s); low, 0 tokens and 1.6 s (12 nov)
    body = {"model": model, "instructions": RECIPE_RULES, "input": [{"role": "user", "content": name}], "store": False, "stream": True,
            "reasoning": {"effort": "low"}}
    try:
        token = auth.access_token(cfg, timeout=30)
    except auth.AuthError as e:
        raise BridgeError(401, str(e)) from None
    first, written = [], []

    def delta(text):
        first or first.append(time.monotonic() - started)
        written.append(text)
        on_delta(text)
    with _upstream("POST", "/responses", token, TURN_DEADLINE, body) as r:
        resp = read_sse(r, delta)
    key and _recipe_kept(key, "".join(written))  # reached only when the model's answer was whole: a cut one raised before
    usage = _dict(resp.get("usage"))
    _log_turn("recipe", started, first_text="%.3fs" % first[0] if first else "-",
              tokens_in=usage.get("input_tokens", "-"), tokens_out=usage.get("output_tokens", "-"))


def list_models(cfg):
    with _upstream("GET", "/models", auth.access_token(cfg), 30) as r:
        models = _dict(_json_or_none(r.read(1 << 20))).get("models")
    if not isinstance(models, list):
        raise BridgeError(502, "Catalogo modelli non leggibile.")
    return [(m.get("slug", ""), m.get("display_name", "")) for m in map(_dict, models) if m.get("visibility") == "list"]


def is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def make_server(host, port, model, cfg, secret=""):
    if not is_loopback(host) and len(secret) < 32:
        raise ValueError("a non-loopback bind needs EHIGPT_BRIDGE_SECRET of at least 32 characters")

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = REQUEST_TIMEOUT  # a client that trickles its request is dropped
        # Headers and body leave in one segment, at once: as two, Nagle held the body for the client's ACK.
        disable_nagle_algorithm = True
        wbufsize = 1 << 16

        def setup(self):
            self.t_conn = time.monotonic()  # the turn log's "since connect": time spent before the request was read
            super().setup()

        def _send(self, status, obj, route=None):
            data = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(status)
            if route:
                self.send_header(ROUTE_HEADER, route)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(data)
            self.close_connection = True

        def _fail(self, status, message, code=None):
            self._send(status, {"error": {"message": message, "code": code}})

        def do_POST(self):
            self.t0 = time.monotonic()
            if self.path not in ("/v1/chat/completions", RECIPE_PATH, WAKELOG_PATH) and not (self.path == WAKE2_PATH and wake2_on):
                return self._fail(404, "not found")
            if secret:
                got = self.headers.get("Authorization", "")
                if not hmac.compare_digest(got.encode(), ("Bearer " + secret).encode()):
                    return self._fail(401, "unauthorized")
            if self.path == WAKE2_PATH:
                return self._wake2()
            if self.path == WAKELOG_PATH:
                return self._wakelog()
            if not self.headers.get("Content-Type", "").split(";")[0].strip() == "application/json":
                return self._fail(415, "Content-Type must be application/json")
            try:
                length = int(self.headers["Content-Length"])
            except (TypeError, ValueError):
                return self._fail(411, "Content-Length required")
            if length <= 0 or length > MAX_BODY:
                return self._fail(413, "request too large")
            try:
                raw = self.rfile.read(length)
            except TimeoutError:
                self.close_connection = True
                return
            try:
                req = json.loads(raw)
                if not isinstance(req, dict):
                    raise ValueError
                if self.path == RECIPE_PATH:
                    return self._recipe(req)
                if req.get("stream") is True:
                    return self._stream(req)
                out = answer(req, model, cfg)
                self._send(200, out, "local" if out["model"] == "local" else "gpt")
            except BridgeError as e:
                if not getattr(self, "streaming", False):  # once a stream has begun, a second response would corrupt it
                    self._fail(e.status, e.message, e.code)
            except (ValueError, RecursionError):  # RecursionError: JSON nested deeper than the parser goes
                if not getattr(self, "streaming", False):
                    self._fail(400, "malformed request")
            except Exception as e:  # a bug must still answer, or TECHO5 waits its full 60 s for nothing
                sys.stderr.write(f"turn failed: {type(e).__name__}\n")  # the type only: a message may quote the text
                if not getattr(self, "streaming", False):
                    self._fail(500, "Errore interno del bridge.")

        def _sse(self, obj):
            if not self.streaming:  # headers not sent yet
                self.streaming = True
                self.send_response(200)
                self.send_header(ROUTE_HEADER, self.route)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
            self.close_connection = True
            self.wfile.write(b": ping\n\n" if obj is None else
                             b"event: route\ndata: " + json.dumps({"route": obj[1]}).encode() + b"\n\n" if isinstance(obj, tuple) else
                             b"data: " + (obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()) + b"\n\n")
            self.wfile.flush()

        def _stream(self, req):
            """Chat Completions streaming (CyberTick): the model's text as it is written, so speech can start
            on its first clause; a local answer comes as one chunk. Every PING_EVERY s a `: ping` comment. Errors
            before any byte are plain HTTP errors; after, an `error` event."""
            self.streaming, self.route = False, "local"
            chunk = lambda delta, finish=None: {"object": "chat.completion.chunk", "created": int(time.time()), "model": "cyberecho",
                                                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            sent, lock, done = [], threading.Lock(), threading.Event()

            def ping():  # a token refresh, light rounds or a slow model can keep the first word away for long
                while not done.wait(PING_EVERY):
                    with lock:
                        if done.is_set():
                            return
                        try:
                            self._sse(None)
                        except OSError:
                            return

            def delta(t):
                with lock:
                    sent.append(t)
                    self._sse(chunk({"content": t}))

            def route(r):  # the app can show that ChatGPT is answering while it waits for the first word
                with lock:
                    self.route = r
                    self._sse(("route", r))
                if req["messages"][-1].get("role") == "user":  # a tool's result back is no new question: no second stand-in
                    wait.start()

            def stand_in():
                with lock:
                    if sent or done.is_set():
                        return  # the answer came first: never two voices
                    try:  # two deltas: Clauses cuts nothing out of the first one alone
                        self._sse(chunk({"content": WAIT_SAID}))
                        self._sse(chunk({"content": " "}))
                    except OSError:
                        pass
            wait = threading.Timer(WAIT_AFTER, stand_in)
            threading.Thread(target=ping, daemon=True).start()
            try:
                try:
                    try:
                        out = answer(req, model, cfg, on_delta=delta, on_route=route)
                    finally:
                        wait.cancel()
                        with lock:
                            done.set()  # from here on only this thread writes
                except BridgeError as e:
                    if not self.streaming:
                        return self._fail(e.status, e.message, e.code)
                    self._sse({"error": {"message": e.message, "code": e.code}})
                    return self._sse(b"[DONE]")
                choice = out["choices"][0]
                msg = choice["message"]
                if out["id"] == "noise":  # §12bd giro 2: the app shows "non ho capito" (older apps ignore an unknown route)
                    self._sse(("route", "noise"))
                if msg["content"] and not sent:
                    self._sse(chunk({"role": "assistant", "content": msg["content"]}))
                    if msg.get("tool_calls"):  # spoken before the tool runs: the app (Clauses) cuts a piece only at punctuation + a following space
                        self._sse(chunk({"content": " "}))
                if any(c["function"]["name"] == "web_search" for c in msg.get("tool_calls", [])):
                    self._sse(("route", "search"))  # the device runs the search; the model's next round reads it
                if msg.get("tool_calls"):
                    self._sse(chunk({"tool_calls": [c | {"index": i} for i, c in enumerate(msg["tool_calls"])]}))
                self._sse(chunk({}, choice["finish_reason"]))
                self._sse(b"[DONE]")
            except OSError:  # the client hung up (barge-in): nothing left to tell it
                self.close_connection = True

        def _recipe(self, req):
            """RECIPE_PATH: plain text as the model writes it, then a line "F" once it is all there (a cut connection has no
            "F": the app then knows the recipe is incomplete). An error before the first byte is an HTTP error; after, "E <message>"."""
            name = req.get("name")
            if not isinstance(name, str) or not 1 <= len(name := " ".join(name.split())) <= 80:
                return self._fail(400, "name must be 1-80 characters")
            self.streaming = False

            def write(text):
                if not self.streaming:
                    self.streaming = True
                    self.send_response(200)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                self.wfile.write(text.encode())
                self.wfile.flush()
            self.close_connection = True
            try:
                try:
                    recipe(name, model, cfg, write)
                    write("\nF\n")
                except BridgeError as e:
                    if not self.streaming:
                        return self._fail(e.status, e.message, e.code)
                    write("\nE " + e.message + "\n")
            except OSError:  # the device hung up: nothing left to tell it
                pass

        def _wake2(self):
            """WAKE2_PATH: application/octet-stream body of int16 PCM, the Echo's own score in X-Wake-Score;
            answers {"ok": bool, "p": score}. The clip is kept afterwards (capture.wake), off the reply's path."""
            try:
                length = int(self.headers["Content-Length"])
                p1 = float(self.headers.get("X-Wake-Score", "0"))
            except (TypeError, ValueError):
                return self._fail(400, "Content-Length and X-Wake-Score must be numbers")
            if not 32000 <= length <= WAKE2_MAX or length % 2:
                return self._fail(413, "1-4 s of 16-bit audio")
            try:
                pcm = self.rfile.read(length)
            except TimeoutError:
                self.close_connection = True
                return
            t = time.monotonic()
            peak = wake2.word_peak_db(pcm)
            quiet = peak < wake2.MIN_PEAK  # §12az: no word that loud in a silent room, only noise the gain would blow up
            try:
                p2, pv = (0.0, 0.0) if quiet else wake2.scores(pcm)
            except Exception as e:
                sys.stderr.write(f"wake2 failed: {type(e).__name__}\n")
                return self._fail(500, "wake2 failed")
            ok = p2 >= wake2.THRESHOLD or pv >= wake2.VERIFIER_T  # §12bc: the user's own verifier, as fast as oWW
            stt = None if ok or quiet or not wake2.STT else wake2.said_alexa(pcm)  # §12av: Parakeet's word when openWakeWord says no
            took, ok = time.monotonic() - t, ok or bool(stt)
            self._send(200, {"ok": ok, "p": round(p2, 3)})
            sys.stderr.write("wake2 %.2f -> %.2f/%.2f%s%s %s in %.0f ms\n" % (p1, p2, pv, " (quiet %.1f dBFS)" % peak if quiet else "",
                                                                         "" if stt is None else ", stt " + ("yes" if stt else "no"),
                                                                         "ok" if ok else "no", took * 1000))
            capture.wake(pcm, p1=round(p1, 3), p2=round(p2, 3), ok=ok, threshold=wake2.THRESHOLD, gain=wake2.GAIN or "peak",
                         score_ms=round(took * 1000), stt=stt, word_peak=round(peak, 1), pv=round(pv, 3))

        def _wakelog(self):
            """WAKELOG_PATH: a small JSON object of numbers (and short codes) about one wake or near miss, kept beside the
            clips (capture.event) so the missed ones can be counted; anything else in it is dropped. Answers {"ok": true}."""
            try:
                length = int(self.headers["Content-Length"])
                if not 0 < length <= 512:
                    raise ValueError
                rec = json.loads(self.rfile.read(length))
                if not isinstance(rec, dict):
                    raise ValueError
            except (TypeError, ValueError, RecursionError, TimeoutError):
                return self._fail(400, "a small JSON object of numbers")
            keep = {k: v for k, v in rec.items() if isinstance(k, str) and re.fullmatch(r"[a-z_]{1,12}", k) and (
                v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)) or (isinstance(v, str) and re.fullmatch(r"[a-z_]{1,12}", v)))}
            self._send(200, {"ok": True})
            capture.event(**keep)

        def _not_allowed(self):
            self._fail(405, "method not allowed")

        do_GET = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _not_allowed

        def log_message(self, fmt, *args):
            # Status line only: never headers, bodies or tokens.
            if not hasattr(self, "command"):
                return  # a connection opened ahead (CyberTick's Assistant.warm) and dropped unused: no request, nothing to log
            now = time.monotonic()
            took, conn = now - getattr(self, "t0", now), now - getattr(self, "t_conn", now)
            # log_request's args are (request line, status, size); log_error's (status, message quoting the line)
            status = args[1] if fmt.startswith('"') and len(args) > 1 else args[0] if args else ""
            sys.stderr.write("%.3f %s %s %.2fs (%.2fs since connect)\n" % (time.time(), self.command, status, took, conn))

    wake2_on = os.environ.get("WAKE2", "1") == "1" and os.path.isdir(wake2.MODEL_DIR)
    if wake2_on:  # loaded now: the first near miss must not wait for onnxruntime
        threading.Thread(target=wake2.score, args=(bytes(64000),), daemon=True).start()

    class Server(ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            # A client that hung up (barge-in) is no error; anything else by type only, never a traceback's text.
            if not isinstance(e := sys.exc_info()[1], ConnectionError):
                sys.stderr.write(f"request failed: {type(e).__name__}\n")

    return Server((host, port), Handler)
