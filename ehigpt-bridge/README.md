# ehigpt-bridge (prototipo)

Ponte tra la modalità "Speech and a chat model, directly" di TECHO5 e il **tuo account ChatGPT**, tramite il flusso ufficiale *Sign in with ChatGPT* per app open-source self-hosted. Nessuna API key OpenAI e nessuna fatturazione API separata: l'uso viene conteggiato sul piano ChatGPT.

```
TECHO5 (Echo) ──POST /v1/chat/completions──▶ ehigpt-bridge ──POST https://api.openai.com/v1/responses──▶ piano ChatGPT
               ◀── risposta JSON non-stream ──             ◀── SSE fino a response.completed ──
```

**Stato: prototipo, non provato con un account reale.**
- Non verificato dal vivo: che il tuo piano sia idoneo al flusso SIWC, e qualunque chiamata reale (login, modelli, risposte). Lo dirà solo la prima prova vera.
- Il campo `namespace` sui `function_call` rimandati nella cronologia è previsto dall'SDK ufficiale ([`ResponseFunctionToolCallParam.namespace`](https://raw.githubusercontent.com/openai/openai-python/main/src/openai/types/responses/response_function_tool_call_param.py)); non è ancora stato provato con una chiamata vera.
- Fuori da questo pacchetto: STT, TTS e il modello di wake word "Ehi GPT". Senza di loro la voce end-to-end **non** funziona.

## Cosa fa

- `login`: login nel browser su callback `127.0.0.1` con PKCE S256, `state` e `nonce`.
  - Registrazione dinamica (`dynamic_agent_client` → `client_id` emesso), host ID stabile.
  - Verifica firma RS256 dell'ID token sul JWKS di OpenAI, più issuer, audience, scadenza, nonce, subject e scope `chatgpt.tokens.use.direct`.
- `logout`: cancella subito i token locali (tiene account, `client_id` e host ID) e revoca il refresh token sull'endpoint `revocation_endpoint` della discovery OpenAI, solo se è sullo stesso host. Riprova 3 volte sugli errori di rete o 5xx; se la revoca non è confermata lo dice, e allora scollega l'app da ChatGPT → Impostazioni.
- `models`: catalogo dei modelli del tuo account (`GET /v1/models`, solo `visibility == "list"`).
- `serve`: espone `POST /v1/chat/completions` come lo chiama TECHO5 (`echod/internal/lib/llm/llm.go`). Per ogni richiesta:
  - converte `system` in `instructions` e aggiunge "rispondi in italiano, frasi brevi";
  - forza `store:false` e `stream:true`;
  - toglie `temperature`, `reasoning_effort`, `chat_template_kwargs` e il `model` del chiamante;
  - raggruppa le function in un namespace `cyberecho`, con `strict: false`: senza, la Responses API renderebbe stretti gli schemi, e un argomento facoltativo di TECHO5 (l'etichetta del timer) diventerebbe obbligatorio;
  - converte la cronologia dei tool mantenendo i `call_id`;
  - legge l'SSE fino a `response.completed` e restituisce testo o `tool_calls`.
- `failed`, `incomplete`, evento `error` o stream interrotto diventano errori: nessuna risposta parziale, nessuna tool call. Gli errori del piano (non idoneo, limite, account non valido) tornano come messaggi italiani senza i dettagli upstream.
- Credenziali in `~/.config/ehigpt-bridge/` (o `$XDG_CONFIG_HOME/ehigpt-bridge/`), fuori dal repo:
  - cartella `0700`, file `0600`, scritture atomiche;
  - refresh del token rotante serializzato tra processi con `flock`, con rilettura dopo il lock.
- Tempi:
  - una richiesta in arrivo va letta entro 10 s, altrimenti la connessione si chiude;
  - l'intero turno (refresh del token compreso) ha **50 s** in tutto, sotto i 60 s di TECHO5. Allo scadere la connessione con OpenAI viene chiusa e TECHO5 riceve un 504, senza tool call.
- Uso del piano: un access token esce solo se lo scope `chatgpt.tokens.use.direct` è concesso, anche quando il token è ancora valido. Un refresh che lo toglie salva comunque i token nuovi (il vecchio refresh token è già consumato) e disattiva l'uso finché non rifai `login`.
- Non logga mai token, URL di autorizzazione o contenuti delle richieste: solo metodo e stato HTTP.

## Requisiti

- Python 3.10+ (provato con 3.13), macOS o Linux (usa `fcntl`).
- Una sola dipendenza: `PyJWT[crypto]`, per verificare la firma dell'ID token. Il resto è libreria standard.

```sh
cd ehigpt-bridge
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Test (nessuna chiamata esterna)

```sh
.venv/bin/python -m unittest discover -s tests -v
```

104 test. Upstream OpenAI, server di autenticazione e Home Assistant sono finti, su `127.0.0.1`. Coprono:
- traduzione dei messaggi e round trip di un timer;
- SSE frammentato, completato, fallito, interrotto, con limiti di dimensione;
- rifiuti OAuth/JWT: state, nonce, audience, issuer, firma, kid, scope, account diverso;
- credenziali `0600`, scrittura atomica, refresh concorrente (una sola chiamata), errori di refresh, scope tolto o vuoto, risposte malformate, rete assente;
- login paralleli da zero (vince il primo), host ID creato una volta sola, logout riuscito, fallito o verso host estraneo;
- HTTP: auth, metodo, path, content-type, lunghezza, JSON e contenitori malformati (400 senza chiamare OpenAI), client lento, stream che gocciola oltre la scadenza (504);
- lo schema vero di `start_timer` di TECHO5 (etichetta facoltativa);
- luci: nomi, ambiguità, "tutte le luci", luminosità, comando senza modello, domande sullo stato, esclusione delle entità dell'Echo, giro dei tool del bridge, HA lento o spento, funzione spenta;
- comandi senza ChatGPT (sotto): 3–5 frasi per comando, varianti come le sente il riconoscitore, negativi che devono andare al modello, tool non offerti, ogni testo di risultato di TECHO5 compresi gli errori.

## Login (sul Mac, con browser)

```sh
.venv/bin/python ehigpt.py login
```

Si apre il browser di sistema. Dopo il consenso, le credenziali vengono salvate in `~/.config/ehigpt-bridge/credentials.json`.

Su un VPS senza browser la callback `127.0.0.1` non arriva (doc *Self-hosted VMs*). In quel caso:
1. sul VPS, crea l'host ID una volta: `.venv/bin/python -c "import auth; auth.host_id(auth.config_dir())"` dentro `ehigpt-bridge/`;
2. sul Mac, fai `login`;
3. copia **solo** `credentials.json` via `scp` nella stessa cartella sul VPS. Non copiare `host_id`. Da lì i refresh li fa il VPS.

Limite noto della doc: per le sessioni trasferite la revoca per singolo host non esiste ancora. Se le credenziali sono compromesse, scollega l'app da ChatGPT → Impostazioni.

## Modelli

```sh
.venv/bin/python ehigpt.py models
```

Scegli uno slug veloce: la voce aspetta la risposta completa, e TECHO5 rinuncia dopo 60 s.

## Avvio

In locale:

```sh
.venv/bin/python ehigpt.py serve --model gpt-6-luna  # modello scelto: il più veloce misurato
```

`serve` tiene pronta una connessione già aperta verso OpenAI (rinnovata ogni ~40 s): risparmia l'handshake TLS, ~0,5–1 s per turno misurato. Una connessione chiusa da OpenAI prima dell'invio viene ritentata una volta.

Su un indirizzo raggiungibile dall'Echo (es. l'IP Tailscale del VPS) serve un segreto di almeno 32 caratteri. Passalo da variabile d'ambiente, mai da riga di comando:

```sh
export EHIGPT_BRIDGE_SECRET="$(python3 -c 'import secrets;print(secrets.token_urlsafe(32))')"
.venv/bin/python ehigpt.py serve --model <slug> --host 100.x.y.z --port 8088
```

Su TECHO5 (setup page → Sound & Voice → Voice assistant):
- **Chat model endpoint:** `http://100.x.y.z:8088/v1`
- **Key:** il valore di `EHIGPT_BRIDGE_SECRET` (non una chiave OpenAI)

Servono anche i due server Wyoming (STT e TTS), non inclusi qui.

## Comandi senza ChatGPT

ChatGPT serve solo per le domande vere. I comandi comuni li risolve il bridge (~1,3 s invece di 2,5–5 s): o risponde da solo, o manda a TECHO5 la stessa chiamata di tool che avrebbe scritto il modello, e poi dice lui l'esito leggendo il testo del risultato. Solo forme esatte (`fullmatch`): qualunque altra frase, un tool che TECHO5 non offre in quel turno, un risultato di forma diversa o un errore vanno al modello come prima. Frasi prese dalle [frasi italiane di Home Assistant](https://github.com/home-assistant/intents/tree/main/sentences/it) e dagli elenchi di comandi Alexa in italiano.

Senza tool (`local.py`):
- data: "che giorno è [oggi|domani]", "che giorno era ieri", "che data è", "quanti ne abbiamo", dalla data che TECHO5 mette nel suo prompt;
- conversioni da cucina, sempre dette come approssimazioni ("circa"): °C↔°F, grammi/etti/chili↔once/libbre, ml/litri↔tazze (americana, 240 ml)/cucchiai (15 ml)/cucchiaini (5 ml); cucchiai e tazze in grammi solo per acqua, latte, zucchero, farina, olio, burro, sale. Es. "quanti grammi è un cucchiaio di zucchero", "180 gradi in fahrenheit";
- conti: "quanto fa 12 per 123", più/meno/per/diviso/fratto, e "quanto è il 20% di 59" (calcolo con `ast`, mai `eval`);
- "grazie" → "Prego!", "ciao", "buongiorno", "buonanotte"; "annulla", "lascia stare", "niente", "no" → "Ok." (nessun tool: non cancella mai i timer);
- "ripeti", "come?", "non ho capito" → l'ultima risposta data nella conversazione (se non ce n'è: il modello); "cosa sai fare" → testo fisso.

Con un tool di TECHO5 (`intents.py`, frasi di conferma in `replies.py`):
- volume `set_volume`: "volume a 5" (scala Alexa 0–10 ×3 sui 30 passi del dispositivo; 11–30 presi così; oltre: modello), "volume al 50%", "alza/abbassa il volume", "più forte/piano" (±3 dall'ultimo livello visto nella conversazione, altrimenti da 15), "muto", "volume al massimo";
- sveglie `set_alarm`/`list_alarms`/`delete_alarm`: "svegliami domani alle 7", "metti una sveglia alle 7 e mezza di sera", "sveglia alle 18:30", "nei giorni feriali", "ogni giorno", "nel weekend", "ogni lunedì"; mattina/sera passano a TECHO5 come am/pm, altrimenti decide TECHO5 (4–11 mattina, 1–3 pomeriggio). "che sveglie ho"; "cancella la sveglia delle 7" (orario a 24 ore con la stessa regola di TECHO5; nessuna o più sveglie trovate: decide il modello);
- timer `list_timers`: "quanto manca al timer", "che timer ho";
- radio `play_radio` solo con "radio" nel nome o una sigla nota (RTL 102.5, RDS, m2o, R101): "metti Radio Deejay", "ascolta RTL 102.5"; notizie `play_news`: "metti le notizie", "ultime notizie", "giornale radio";
- liste `add_todo`/`read_todo`: "aggiungi il latte alla lista della spesa", "metti il pane nella spesa", "cosa c'è nella lista della spesa"; due cose insieme ("latte e uova") vanno al modello, che fa due chiamate;
- meteo altrove `weather_elsewhere`: "che tempo fa a Roma domani", "meteo Milano sabato" (giorno italiano → inglese come lo vuole il tool); meteo di casa anche per un giorno della settimana; `show_on_screen`: "mostra il meteo/radar/calendario"; `calendar`: "cosa ho in agenda oggi/domani/venerdì", "che impegni ho questa settimana";
- chiamate `call_device`: "chiama la cucina".

Verbi storpiati: tabelle di alias in `intents.py`, più `difflib` solo sulla prima parola (rapporto ≥ 0,8, un solo vincitore), mai su numeri, orari o nomi. Per i comandi distruttivi (`cancel_timers`, `delete_alarm`, `call_device`) un verbo riconosciuto solo così ("cancello la sveglia", "cancela il timer") fa prima la domanda "Intendi cancellare la sveglia delle 7?"; un "sì" subito dopo esegue (il bridge ricava il comando dalla cronologia che TECHO5 manda), "no" → "Ok.".

Lasciati apposta a ChatGPT: due comandi in una frase, etichette delle sveglie, sveglie "di domani"/"di lunedì" una tantum, "tutte le sveglie", spegnere una sveglia senza cancellarla, notizie per argomento, ricerca di stazioni per genere, "metti la radio" senza nome, fine settimana o prossimi giorni altrove, conversioni non da cucina (km, valute), conti con potenze o parentesi.

## Luci (Home Assistant, Smart Life)

TECHO5 non conosce Home Assistant: le luci le comanda il bridge. Attivo solo se ci sono entrambe:
- `HA_URL`, es. `http://127.0.0.1:8123`;
- `HA_TOKEN_FILE`, file con un long-lived token di HA (mai loggato). Vuota, assente o illeggibile: funzione spenta, richieste identiche a prima.

Entità: `light.*` e `switch.*` (prese) da `GET /api/states`, in cache 60 s; timeout 3 s per operazione; HA giù = nessuna entità, mai un errore nel turno.
- Escluse sempre: quelle nascoste in HA e quelle di `HA_EXCLUDE` (id e prefissi `xxx*`, separati da virgole). Senza `HA_EXCLUDE` vale `light.kitchen_cucina_*,switch.kitchen_cucina_*,switch.cucina_*`: le entità ESPHome dell'Echo stesso, così "spegni tutte le luci" non spegne il suo schermo. Se la imposti, sostituisce questo elenco (ripeti i valori se li vuoi tenere).
- Nomi del nostro strato: `HA_NAMES` (`entity_id=Nome`, separati da virgole) sostituisce il nome di HA; un'entità rinominata risponde solo al nuovo nome. Serve per le luci che Smart Life accende insieme: una sola visibile e rinominata (`light.anticamera=Camera`), le altre in `HA_EXCLUDE` (HANDOFF §12z-bis).

Senza modello (risposta detta subito): `accendi|spegni [la|le] [luce|luci] [della|del|in] <nome> [al N per cento]`, es. "spegni la luce della cucina", "accendi la cucina", "spegni tutte le luci", "accendi la luce del soggiorno al 50 per cento".
- Nome: minuscole, senza articoli/preposizioni e senza luce/luci/lampada/lampadina; parole confrontate senza la vocale finale ("scala" = "scale"); prima uguale, poi contenuto a parole intere. Un nome può essere anche una presa, con o senza "luce".
- Più risultati che differiscono solo per il numero finale ("presa sopra scale 1/2", "cucina interna/2"), senza averlo detto: tutti, "Spente 2 prese sopra scale.".
- "tutte/tutto" e "la luce" senza nome valgono solo per le `light.*`, mai per le prese (frigo); "accendi tutto in cucina" = tutte le luci con "cucina" nel nome.
- Verbi e storpiature del riconoscitore ("spine", "spengi", "imposto", "metta", "rimuovi"...): tabelle `_SET_WORDS`, `_CANCEL_WORDS`, `_ON_WORDS`, `_OFF_WORDS` in `intents.py`. "Alexa"/"ehi Alexa" all'inizio viene ignorato.
- Domande sullo stato, dalla cache, senza comandare niente: "quali luci sono accese" / "ci sono luci accese" → "Sono accese: tavolo e sala." o "Nessuna luce accesa." (solo `light.*`); "la luce della cucina è accesa?", "il tavolo è acceso?", "è accesa la presa sopra scale 1?" → "No, la luce cucina è spenta.". Nome sconosciuto o ambiguo, più cose, plurale ("le scale sono accese?"): modello.
- Va al modello: nome ambiguo ("spegni la presa"), due cose insieme ("cucina e soggiorno"), percentuale con "spegni", nessun verbo ("luce cucina"), nome sconosciuto o HA giù se non hai detto luce/lampada ("accendi la radio", "spegni la tv"). "spegni"/"spegni tutto" (e ogni alias di spegni) restano lo `stop` di TECHO5.

Con il modello: due tool del bridge nel namespace `casa` (`luci_elenco`, `luci_comanda {nome, azione, luminosita?}`). Il bridge li esegue e richiama il modello, al massimo 3 giri, dentro i 50 s del turno; a TECHO5 arriva solo la risposta finale. Se nella stessa risposta il modello chiama anche un tool di TECHO5, le luci vengono eseguite prima e la chiamata va a TECHO5 come sempre, ma la cronologia di TECHO5 non conterrà le chiamate luci.

Non verificato: il comportamento reale di HA 2026.11 e di Tuya (nomi delle entità, luminosità su luci solo on/off, comandi via cloud oltre 3 s che risultano "non riuscito" pur andati a buon fine).

## Limiti del prototipo

- **Un solo account.** Un login come altro utente o altro client viene rifiutato, anche se due login partono insieme. Per cambiare account: `logout`, poi cancella `credentials.json`.
- **Scope del piano al login.** Se il login non concede `chatgpt.tokens.use.direct`, non viene salvato nulla (la doc permette invece di tenerlo con l'uso del piano disattivato). Se lo scope sparisce dopo, con un refresh, i token vengono salvati e l'uso resta disattivato.
- **Cancellazione non garantita.** Allo scadere dei 50 s, o se OpenAI non risponde, il bridge chiude la connessione, ma non può fermare il lavoro già partito dalla parte di OpenAI. Se TECHO5 si scollega prima, il bridge se ne accorge solo alla fine del turno o alla scadenza. Anche l'attesa del lock durante un refresh di un altro processo non rientra nella scadenza.
- **`earliest_refresh_at`** viene ignorato; il refresh scatta 120 s prima della scadenza.
- **Errori terminali di refresh** (`refresh_token_reused`, `invalid_grant`…) cancellano i token: serve un nuovo `login`.
- **Nessuno streaming verso TECHO5:** TECHO5 non lo usa.
- Solo tool `function`. Le tool call di funzioni non offerte da TECHO5 vengono rifiutate.
- Il flusso SIWC è in **preview**: endpoint e regole possono cambiare.
