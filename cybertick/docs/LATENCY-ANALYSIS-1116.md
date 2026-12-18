# Latenze del turno vocale, weekend 14-15 nov (analisi del 16 nov, notte)

Richiesta dell'utente: «risulta sorda spesso, non risponde subito o non capisce». Questa nota guarda solo «non risponde subito».
Wake word e STT li guardano altri agenti. Solo letture e misure: nessun suono sull'Echo, nessuna iniezione, nessuna luce/scena/interruttore,
nessuna scrittura sulla spesa. Le uniche chiamate fatte: log di cyberhub, `ping` all'Echo, TTS locale su cyberhub (porta 10200, senza Echo),
22 richieste di prova a ChatGPT dal container del bridge (nessuno strumento eseguito).

## 0. Limite dei dati: i tempi lato Echo del weekend non esistono più

Il logcat dell'Echo tiene ~1 ora (anello da 8 MiB, `chatty` toglie righe). Le righe `turn: listen … stt … llm … first_tok …`, `latency: endpoint to first audio`
e `first_piece` di sabato e domenica sono perse; nel logcat completo di oggi non ce n'è nessuna. Il bridge ha riavviato il 14 nov 22:39, quindi
`turn gpt …` copre solo da lì (11 turni). Ho ricostruito la catena da quello che sopravvive su cyberhub:

- `voice-capture/turns-20261114/15.jsonl` (STT: `audio_s`, `stt_s`; bridge: `route`, `took_s`) e i WAV dei turni (sola analisi dell'inviluppo, mai copiati);
- `voice-capture/wake/wake-*.jsonl` (secondo stadio: `p1`, `p2`, `ok`, `score_ms`);
- log del bridge (`turn gpt/local`, `wake2 …`);
- i tempi lato Echo già misurati nel HANDOFF (§12aa, §12ak, §12ar) per la parte app → audio.

**Rimedio già messo (reversibile):** `cyberecho-echolog.timer` su cyberhub, ogni 20 min, copia in `~/echo-turnlog/voice-log.txt` le righe `CyberTickVoice`
dell'Echo (sola lettura, `adb logcat -d`, sotto `/tmp/echo-device.lock`; solo numeri, l'app release non scrive il testo; esclude `mic floor`).
Così dal prossimo turno si hanno i tempi veri dell'Echo. Per toglierlo: `sudo systemctl disable --now cyberecho-echolog.timer && sudo rm /etc/systemd/system/cyberecho-echolog.{service,timer}`.
(Backup del crontab, che non esiste: `~/echo-turnlog/crontab.bak-20261116-lat`, vuoto; cyberhub non ha cron, si è usato un timer di sistema come gli altri `cyberecho-*.timer`.)

## 1. La catena, da «Alexa» alla prima voce

T0 = fine del parlato dell'utente. Il conteggio sotto vale per un turno normale (wake diretta).

| Passo | Tempo | Fonte |
|---|---|---|
| «Alexa» → trillo/pannello, wake diretta (≥ 0,85) | ~0 (immediato) | codice, §12ar |
| «Alexa» → trillo, passando dal 2° stadio (near miss) | +0,16 s con oWW sì (mediana server 75 ms + ~80 ms di rete); +0,62-0,64 s se serve il controllo STT (score_ms 535-557 + rete); il «no» arriva a 0,5-0,6 s e non succede nulla | wake-*.jsonl, 139 clip |
| inizio ascolto → inizio parlato (silenzio iniziale nei WAV) | mediana ~0,3-0,4 s (0-1,2 s) | inviluppo dei WAV |
| T0 → pausa VAD (≥ 200 ms di silenzio) → parte la STT anticipata | +0,25-0,30 s (l'audio inviato finisce 0,28-0,34 s dopo l'ultima energia, mediana) | WAV |
| STT (anticipata, dal momento della pausa) | ≤ 2 s di audio: **0,41 s** (p90 0,46); 2-4 s: 0,49 (p90 0,57); 4-7 s: 0,67; > 7 s: 1,02 (max 1,48) | 55 righe STT |
| endpoint (600 ms di silenzio) | T0 + ~0,65 s; la STT è pronta a T0 + 0,7-0,8 s (corti) o 0,95-1,3 s (lunghi): la STT è la porta, non l'endpoint | codice + sopra |
| STT pronta → richiesta arrivata al bridge | 20-60 ms (mediana 30) | jsonl, `ts` STT vs `ts - took_s` |
| bridge locale (timer, stop, meteo, ora) | 0-1 ms | `took_s` 9 turni |
| bridge ChatGPT | **2,6-6,3 s**: mediana 4,25, p90 6,2; `first_text` 3,2-6,0 s | 11 turni, `turn gpt` |
| TTS primo pezzo | in cache 1-7 ms; non in cache, socket Microsoft già aperto 0,23-0,80 s (mediana ~0,5); con socket freddo ~1,1 s (ma `handle_stt` lo apre già all'inizio dell'ascolto, quindi nei turni veri non si paga) | prove su 7 frasi |
| Wi-Fi Echo ↔ cyberhub | ping 40 pacchetti: 11-24 ms, media 16 ms, 0% persi (Tailscale 11-34 ms) | misurato |

**Dalla fine del parlato al primo suono (stima, somma dei pezzi misurati):**

| Tipo di turno | n (weekend) | T0 → prima voce |
|---|---|---|
| locale con frase in cache (timer 4/6/7/8/10 min, «Ok.», «Timer annullato.») | 9 | ~0,8-1,0 s (STT + ~0,1 s); già misurato 0,07-0,86 s dall'endpoint |
| locale non in cache (meteo, «Avviato il timer pausa…») | 4 | ~1,3-1,6 s |
| ChatGPT senza strumenti (domanda, o frase non capita) | 6 | bridge 3,7-6,2 s (mediana 4,9) + STT 0,75 + TTS 0,5: **~5-7,5 s**, mediana ~6 s |
| ChatGPT con strumento (timer via modello, luci) | 5 | bridge 2,6-6,3 s (mediana 4,0); poi la conferma locale +0,5 s: **~4-7,6 s** |
| ricerca SearXNG | 0 nel weekend | dal HANDOFF: ricerca ~0,4 s (§12r) fino a 1,3-1,5 s a freddo (§12ak) |

Distribuzione del bridge (weekend): locale mediana 0 ms, p90 1 ms, max 1 ms (9). ChatGPT mediana **4,25 s**, p90 6,19 s, peggiori 6,31 s (spegni l'ingresso, 2 giri
con `luci_elenco`) e 6,19 s (frase non capita, 166 token in uscita). Dei 20 turni che arrivano al bridge, **11 (55%) vanno a ChatGPT**.

## 2. Colli di bottiglia, in ordine di peso

1. **ChatGPT, 2,6-6,3 s su 11 turni su 20.** È più del 70% del tempo perso. Misure da oggi (container del bridge, stesso corpo, 3,3k token): tempo fino ai
   primi byte 1,3-2,6 s, `first_text` 1,4-2,7 s a mezzanotte contro 3,2-6,0 s nei turni di sabato/domenica: la variabilità è del lato server di ChatGPT e peggiora di giorno.
   Leve provate e **che non servono**: `reasoning.effort=low` (token di ragionamento già 0; `first_text` mediana 2,38 contro 2,55, rumore); modello più veloce (già `gpt-6-luna`,
   il più rapido nel confronto del 12 nov: 2,51 s contro 2,72-4,58); connessione preriscaldata (c'è già, `_spare`); cache del prefisso (compare `cached_tokens` 2688 solo a volte, effetto sul tempo < 0,1 s).
   Il giro in più con uno strumento HA (`luci_elenco`) costa ~2 s (6,3 s contro 3,4-4,2).
2. **Il silenzio dopo il parlato quando la STT non capisce.** In 40 turni di ascolto del weekend **17 (43%) finiscono a testo vuoto**: l'Echo torna zitto allo stato Idle senza dire niente
   (il «Non ho capito» c'è solo nel dettato di follow-up, `NOT_HEARD`). 8 sono sbuffi ≤ 0,7 s, 9 sono parlato vero (1,2-5 s, due al tetto di 10 s). Per l'utente è «non risponde»: non è
   latenza, è assenza di risposta, e pesa quanto il collo 1.
3. **STT sulle frasi lunghe e i riavvii della STT anticipata.** ≤ 3 s: 0,41-0,49 s, nascosta dietro i 600 ms di endpoint. Oltre 4 s: 0,67-1,48 s, fuori dall'endpoint di 0,1-0,7 s.
   10 turni su 40 hanno più righe STT (fino a 5 in 8 s: «Elo and taglio…», TV/parlato ambiente): ogni ripresa dopo una pausa riavvia la trascrizione da capo. 5 turni
   arrivano al tetto di 10 s (8,8-10 s di ascolto, STT 1,0-1,5 s). Sono quasi tutti falsi risvegli da voci in sottofondo, ma tengono l'Echo in «ascolto» per 10 s.

Pesi che **non** sono un collo (misurati):
- **Secondo stadio wake2**: ritarda solo il trillo (+0,16 s oWW sì, +0,63 s con controllo STT), mai la risposta, perché i frame del dopo-«Alexa» sono tenuti (1,5 s) e la STT parte dalla fine del parlato. Ha riguardato 11 near miss accettati su 139 inviati.
- **VAD / endpoint 600 ms**: nascosto dietro la STT (pronta a T0 + 0,7-0,8 s, endpoint a T0 + 0,65 s). Accorciarlo da solo vale ≤ 0,05 s.
- **TTS a freddo**: 0,5 s medi solo per frasi non in cache; i timer comuni sono già in `FIXED` (ricalcolati all'avvio).
- **Connessioni**: spare TLS verso ChatGPT già in uso; socket Microsoft aperto all'inizio dell'ascolto; Wi-Fi 16 ms.
- **SearXNG**: 0 ricerche nel weekend.

## 3. Correzioni proposte (nessuna applicata), ordine di guadagno

| # | Correzione | Guadagno stimato | Dove |
|---|---|---|---|
| 1 | **Frase di attesa in cache** se dopo ~1,2 s non è arrivato testo da ChatGPT: «Vediamo.» / «Un attimo.» / «Allora…» (aggiunte a `FIXED`, TTS 1-7 ms) | tempo percepito alla prima voce da ~6 s a ~1,5-2 s sul 55% dei turni con testo; il tempo reale non cambia (la risposta aspetta al più 0,7 s se arriva mentre parla la frase) | `VoicePipeline.runTurn` + `voice.py FIXED` (build app) |
| 2 | **Più turni locali**: timer storpiati dalla STT («di sei minuti», «fai tempo pausa», «…ascolti imposta timer di quattro minut»: regola con `timer di N minuti` cercato in qualsiasi punto) e domande di stato luce in sola lettura («la luce della sala è accesa?») | −2,6/−4,2 s per timer (3 turni su 11 di ChatGPT), −3/−5 s per lo stato luci (2 su 11): circa 5 turni su 11 passano da ~4,5 s a ~1 s | `ehigpt-bridge/intents.py` (+ corpus di test) |
| 3 | **Dire «Non ho capito» (frase in cache) quando c'è parlato ≥ 1 s ma testo vuoto**, in tutti i turni, non solo nel follow-up | toglie il silenzio nel 43% dei turni (9 su 40 con parlato vero); costo 0 ms | `VoicePipeline.runTurn` ramo `text.isBlank()` |
| 4 | Tetto d'ascolto 10 s → 7 s e niente riavvio della STT se l'audio dopo la pausa è rumore di fondo (VAD ≥ 0,5 per ≥ 200 ms prima di riprendere) | −1-2 s sui turni da sottofondo, evita 4 riavvii STT; rischio: frasi lunghe tagliate | `Endpointer`/`EarlyStt` |
| 5 | Aggiungere a `FIXED` tutti i timer 1-60 min e «Sono le HH e MM» per i 2 minuti successivi (task già in coda §13bis punto 4) | −0,5 s sui turni locali non in cache (~20% dei locali) | `voice.py` |
| 6 | Endpointer: `trailingSilence` 600 → 450 ms e `pauseMs` 200 → 150 ms | ≤ 0,1 s sui comandi corti (STT-bound), con rischio di tagliare frasi a pause lunghe: **non consigliato da solo** | `Endpointer` |
| 7 | Secondo stadio: far partire l'ascolto in silenzio al near miss, trillo al «sì» | ~0 sulla risposta; −0,15/−0,6 s sul trillo solo per ~8% dei risvegli: **non vale la complessità** | — |

Non servono: effort di ragionamento basso, altro modello, cache del prefisso, spare di connessione (già fatto).

## 4. Che cosa serve per chiudere i numeri veri

Aspettare qualche turno col registro nuovo: `~/echo-turnlog/voice-log.txt` su cyberhub conterrà `turn: listen … stt … llm … first_tok …`, `first_piece`, `tts: first audio`,
`latency: endpoint to first audio`. Con quelle si tara la stima di §1 (le righe ChatGPT/locale/ricerca del bridge sono già in `docker logs cyberecho-server-bridge-1`;
la chiamata del bridge non ricorda più oltre 3 file da 10 MB: se serve storia lunga, alzare `max-size`).

## 5. Fuori da questa analisi (segnalato)

- Il bridge risponde 401 ogni ~150 s da una macchina della LAN (righe `POST 401` ripetute dal 14 nov 22:39): probabile controllo di salute con chiave sbagliata o un altro dispositivo; non indagato.
- I `turn gpt` del bridge di sabato giorno sono persi (riavvio del 14 nov 22:39, log json da 3x10 MB); restano i `took_s` nei jsonl.
