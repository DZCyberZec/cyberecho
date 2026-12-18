# STT: cosa «non capisce» l'Echo (analisi del 16 nov, notte)

Richiesta dell'utente: «risulta sorda spesso, non risponde subito o non capisce». Questa nota guarda solo «non capisce», cioè la trascrizione
dopo l'attivazione. Wake word e latenze le guardano altri agenti (`WAKEWORD-RESEARCH.md`, `LATENCY-ANALYSIS-1116.md`, HANDOFF §12bc).
Solo letture e misure: nessun suono sull'Echo, nessuna iniezione, nessuna luce/scena/interruttore/macchina, nessuna scrittura sulla spesa,
nessuna modifica al server (quindi nessun `.bak-20261116-stt`: non c'è niente da ripristinare). L'audio non è mai uscito da cyberhub;
qui ci sono solo numeri e testi brevi.

## 0. Dati e metodo

- **Dati**: `/opt/cyberecho/voice-capture` il 16 nov 00:20: **215 turni** STT (12-15 nov; i WAV dei giorni prima del 12 non ci sono), 180 righe bridge. L'ultimo turno è del 15 nov 21:20.
- **Turni di prova**: 78 hanno il fondo in silenzio digitale (< −90 dBFS: clip iniettate dagli agenti nei test, 12-15 nov). Le escludo dalle statistiche «vere».
  Restano **137 turni «dal vivo»** (microfono dell'Echo). Su quelli: Parakeet vuoto **71 (52%)**.
- **Riferimento**: Whisper large-v3 (faster-whisper 1.2.1, int8, `it`, beam 5, senza prompt), CPU di cyberhub, in un container temporaneo `python:3.12-slim`
  (`~/sttwork`, nessun venv di sistema: `python3-venv` non è installato, non l'ho aggiunto). Parakeet rilanciato offline in un container a parte (`--network none`,
  modello montato in sola lettura, stesso `lead-in-it.wav`), nessun contatto con i container di produzione.
- **Limite importante**: **large-v3 non è la verità.** Sulle clip senza parlato inventa «Grazie.» / «Grazie a tutti.» (65 volte) e sbaglia anche comandi chiari
  («Imposto un timer di 4 minuti», «Spingi ingresso»). Per questo ho aggiunto una **verità a mano per 38 comandi chiari** (frasi ricostruite da
  Parakeet, large-v3, contesto e ripetizioni: nessuno ha riascoltato l'audio, quindi la verità tende a dare ragione a Parakeet; è una stima dall'alto).
  WER = errori di parola / parole del riferimento, parole in minuscolo senza punteggiatura, numeri a cifre.

## 1. Risultati

### 1.1 Chi «non capisce» davvero

| Turni dal vivo (137) | n | Cosa è |
|---|---|---|
| Vuoti, **senza parlato** (large-v3 dice solo «Grazie» o niente; VAD debole) | 63 | falsi risvegli, TV, rumore: non è un errore STT (è il tema dell'agente wake) |
| Vuoti **con parlato vero** (large-v3 trova parole) | **8** | l'Echo tace: «sorda»: 6 frasi/parole non capite da nessuno dei due + «ok» e «Basta» (large-v3 e small le trovano) |
| Con testo, parlato vero, identico al riferimento | 22 | ok |
| Con testo, parlato vero, parole diverse | 33 | di cui molte differenze innocue (imposta/imposto) |
| Con testo ma **senza parlato** (rumore/TV scritto come frase) | 11 | 4 sono parlato vero che large-v3 ha perso, 7 sono rumore: **6 vanno a ChatGPT** |

- **WER di Parakeet**, tre misure:
  - **comandi chiari (38 clip, verità a mano): 12,0%** (20/167 parole), **26 frasi su 38 esatte**; large-v3 sugli stessi: 17,4% (22/38 esatte), Whisper small 41,9%, large-v3-turbo 26,9%;
  - clip dal vivo con testo di riferimento sensato (55 clip, conversazioni/TV incluse): **39,7%** (110/277) contro large-v3 (cifra gonfiata: i due si contraddicono sulle clip difficili);
  - clip di prova pulite (78, sintetiche): 3,7% (6/162), 24 vuote.
- **Comandi brevi (≤ 3 parole)**: 7 esatti su 11. Parole singole dette piano: «latte» → «che» / vuoto; «no» → vuoto; «latte» → «la te». Sono il caso peggiore (il noto problema di §12av).
- **Livello e rumore** (picco / SNR / fondo, mediane):

  | Categoria | picco dBFS | SNR dB | fondo dBFS |
  |---|---|---|---|
  | ok | −1,4 | 43,7 | −57 |
  | parole sbagliate | −4,1 | 39,7 | −57 |
  | **vuoto ma con parlato** | **−11,2** | **34,0** | −61 |
  | senza parlato | −16,9 | 30,2 | −58 |

  La voce nei turni vuoti è ~10 dB più bassa. **Il fondo sale giorno dopo giorno**: mediana dei turni con parlato −64 dBFS (12 nov) → −61 → −54 → **−49 (15 nov)**; SNR 50 → 44 → 35 → 32 dB.
  Non l'ho spiegato (AGC/APM dell'app 3036-3039? meteo? lavatrice?): da guardare con l'agente del microfono (`ECHO-MIC-RESEARCH.md`).
- **Inizio e fine tagliati (VAD)**:
  - inizio: parlato mediano a 0,44 s dall'inizio della clip (margine ok), ma in **4 dei 6 turni vuoti con parlato (i 6 senza «ok»/«Basta») il parlato è già attivo al primo campione** (clip da 1,1 s del 12 nov 18:30-18:39) contro 36% dei turni ok. Cioè la clip parte a metà parola/sulla coda di «Alexa». È lo stesso difetto che l'agente wake ha trovato in §12bc (turno chiuso in 0,6-1,4 s dopo il sì del secondo stadio).
  - fine: silenzio finale mediano 0,26 s; parlato ancora attivo all'ultimo campione nel 15-18% dei turni, uguale tra ok e sbagliati: **nessuna prova che il fine parlato (600 ms) tagli parole**. Non allungarlo.
  - tetto di 10 s: 3 clip, tutte rumore/TV (ascolto a vuoto 10 s, poi STT).
- **Errori tipici** (12 comandi chiari sbagliati):
  - verbo iniziale: «imposta» → «io passo / io posso / mi passo / si posta» (3), «spegni» → «spingi» (2);
  - nome di cosa: «timer» → «timing» (1), «alla norma» → «da norma» (1), «la carbonara» → «a carbonara / cosa si fa a» (3);
  - perdita delle prime parole: «imposta un timer di sei minuti» → «di sei minuti» (1), «che tempo fa domani» → «che tempo fai, non» (1);
  - parola singola: «latte» → «che» (1);
  - lingua sbagliata: ormai rara sui comandi (restano «I need to get a schedule», «Alex», «ti also know» su rumore/parole brevi);
  - numeri: nessun errore (4, 8, 10, 7 minuti giusti; «sei» ma senza il verbo).
- **Costo dello STT oggi**: mediana 0,50 s, p95 0,84 s (turni con testo); Parakeet rilanciato a 2 thread: 0,66 s mediana (cyberhub era carico).

### 1.2 Conseguenze

Sui 38 comandi chiari (e sui turni dal vivo collegati al bridge):

| Errore | Effetto | Quanti |
|---|---|---|
| Comando sbagliato → **ChatGPT invece del locale** | +2,6…4,2 s (locale 0,0 s) e una chiamata ChatGPT; in 3 casi ha ripreso l'intenzione (timer, annulla timer, meteo) | **4 su 38 (10,5%)**: «rimuovi timing», «io passo un timer di dieci minuti», «di sei minuti», «che tempo fai, non» |
| Domanda ricetta sbagliata → ChatGPT | 6,5 s e risposta inventata («Si cuoce la pasta, si rosola il guanciale…») | 1 (3f67b) |
| Parola singola → **spesa sbagliata** | «che» aggiunto (poi «the» col correttore, già corretto in §12av/3036) | 1 |
| Turno **vuoto con parlato** → silenzio, nessuna risposta | «non capisce» | 8 in 4 giorni (in dettatura l'app 3036 dice ora «Non ho capito, ripeti?») |
| **Rumore scritto come frase** → ChatGPT | risposta senza senso («Più cosa?», «Cosa c'è un po'?»), una **lettura del meteo** («adesso ci sono») e un **`show_on_screen`** («I need to get a schedule») | 6 in 4 giorni (più 1 muta) |
| Comando giusto ma **nome luce inesistente** («sgabuzzino», «ingresso») → ChatGPT `luci_elenco` 6-9 s | nessuna luce comandata | 2: non è STT (Parakeet ha scritto giusto) |

Nessun errore STT ha comandato una luce, una macchina o scritto sulla spesa vera in questi 4 giorni (a parte il «che»→lista, già risolto).

### 1.3 Seconda opinione con altri modelli (stesso set: 99 clip dal vivo con parlato, 2 thread, cyberhub carico)

| Motore | WER 38 comandi | esatte | Mediana / p95 per turno | Testo inventato su 39 clip senza parlato |
|---|---|---|---|---|
| Parakeet fp32 in produzione | **12,0%** | 26/38 | 0,50 / 0,84 s | 9 |
| large-v3 beam 5 | 17,4% | 22/38 | 17,4 s | «Grazie…» su 65 |
| large-v3-turbo beam 1 | 26,9% | 18/38 | 18,8 s | 4 (+35 «Grazie») |
| Whisper small beam 1 | 41,9% | 13/38 | 3,7 / 6,8 s | **26** |
| Whisper small + hotwords (timer, luci, spesa…) | **164%** (inventa le parole) | 16/38 | 3,7 / 7,0 s | **35** |

Sugli 8 vuoti con parlato Whisper small azzecca solo «ok» e «Basta!»; sugli altri 6 sbaglia («Ciao ciao!», «la», «NON! NON!», «che è un bosta timer»).
**Whisper come secondo parere non conviene**: peggiore di Parakeet sui comandi, lento (3,7 s con small, 17-19 s con large) e inventa su rumore. Vale già il giudizio di §12av.
(Mancano: whisper.cpp small con `-ac 256` come in §7 su questo hardware, e Canary-1b-v2, già misurato l'11 nov: 0,94 s p50, WER brevi paragonabile; non rifatti.)

### 1.4 Varianti sull'ingresso di Parakeet (offline, stesso modello, stessi 38 comandi)

| Variante | WER comandi | Vuoti dei 6 «con parlato» recuperati | Testo su 75 senza parlato | Mediana STT |
|---|---|---|---|---|
| produzione (lead-in, +0,5 s sotto 2 s) | **12,0%** | 0/6 | 11 | 0,66 s |
| guadagno di picco a −3 dBFS (max +30 dB) | 14,4% | 4/6 | 12 | 0,66 s |
| +0,5 s di coda su tutte le clip | 16,2% | 1/6 | 8 | 0,71 s |
| guadagno + 1 s di coda | 14,4% | 4/6 | 7 | 0,77 s |
| senza «Allora.» | 21,6% | — | 54 | — |

(Un secondo giro con coda 0,5 s sotto 4 s, guadagno RMS, coda 1 s: 16,2-18,0%, tutte non migliori della produzione.) Differenze di ±2 parole su 167 sono rumore: **nessun guadagno chiaro di WER**.
Il guadagno recupera 4 dei 6 vuoti, ma i testi sono incerti («io solo?», «quattro minuti», «sì»): non provato che siano giusti. Il lead-in «Allora.» resta indispensabile.

### 1.5 Instradamento (bridge)

Pre-normalizzazione di tre slip di Parakeet prima del router (`^(io|mi|si|vi|ti|ci) (passo|posso|posta|pasto|posto)` → `imposta`; `timing|timmer|taimer` → `timer`; `tempo fai` → `tempo fa`),
provata su copia delle fonti del bridge con il corpus di instradamento: **535/535 prima e dopo, 0 regressioni**; sulle clip vere sistema 2 delle 4 sbagliate
(«rimuovi timing» → `cancel_timers`, «io passo un timer di dieci minuti» → `start_timer 600`). «Che tempo fai, non?» e «di sei minuti» restano al modello.

## 2. Piano, in ordine di guadagno (NON applicato)

| # | Correzione | Guadagno misurato su questi turni | Costo / rischio | Dove |
|---|---|---|---|---|
| 1 | **Pre-normalizzatore di slip noti nel router del bridge** (sopra) e allargamento man mano che il report settimanale trova altre coppie | 2/4 delle sbagliate di instradamento → locale: −3,6…4,2 s e −1 chiamata ChatGPT a evento; ≈ 5% dei comandi chiari | 0 ms; rischio: l'elenco deve restare corto e ancorato all'inizio frase (provato sul corpus: 0 regressioni) | `ehigpt-bridge/intents.py` (prima di `_intent`) + test nel corpus |
| 2 | **Non mandare a ChatGPT il testo-rumore**: sul percorso GPT (dopo il router locale) scartare in silenzio le frasi ≤ 3 parole, o con parole inglesi/spagnole, o dell'elenco che Parakeet ripete sul rumore («c'è un po'» ×5, «non si può fare» ×6, «ci vediamo»). Non serve il livello: l'SNR dei falsi (mediana 41 dB) non li distingue | su 6 chiamate ChatGPT a vuoto in 4 giorni ne toglie 4 (la lettura meteo e il `show_on_screen` a vuoto inclusi); restano «Eh, ci vuole più» e «anche alla tiro sono» | 0 ms; rischio: perdere un comando breve vero che oggi arriva a ChatGPT (nei dati: 0 casi; i comandi brevi veri sono già locali) | `ehigpt-bridge/bridge.py` o `capture`/voce per il livello |
| 3 | **Feedback visivo (non parlato) sui vuoti con parlato**: trillo breve o scritta «non capito» quando l'app ha sentito parlato ma il testo è vuoto | il gate «parlato ≥ 0,8 s e picco ≥ −25 dBFS» lascia passare 14 vuoti in 4 giorni, ma solo 2 sono parlato vero (12 rumore): copre poco; col gate largo (≥ 0,3 s) passano 37 vuoti, 6 veri. Toglie la sensazione «sorda» solo in parte | ≈ 0,3 s solo sui turni vuoti; un messaggio parlato qui sarebbe dannoso (la maggior parte è rumore) | app (`runTurn`, `text.isBlank()`), come `NOT_HEARD` ma senza voce fuori dalla dettatura |
| 4 | **Dettatura spesa: abbinamento senza spazi e sul suono** nel correttore («la te» → «latte», «pa sta» → «pasta»), solo mentre la dettatura è aperta | «latte» → «la te» (Whisper small) e «la, la» (large) tornano a una voce di `GROCERIES`; Parakeet dà «che»/vuoto: non si risolve | 0 ms; rischio: falsi abbinamenti su parole vere (già gestito da `_KEEP`) | `intents.fix_item` |
| 5 | **Guadagno di picco in ingresso a Parakeet, con coda di 1 s** (variante «gain+pad1») | 4/6 vuoti con parlato non più vuoti, testo inventato sul rumore 11 → 7, WER comandi 12,0 → 14,4% (rumore statistico) | +0,11 s mediana (0,66 → 0,77), p95 +0,12 s; dubbio sull'utilità dei testi recuperati | `voice.py::transcribe_pcm`; da provare prima su nuove registrazioni, **non adesso** |
| 6 | **Microfono**: capire perché il fondo è salito da −64 a −49 dBFS in 3 giorni e la voce nei turni vuoti è −11 dBFS di picco | SNR 50 → 32 dB: è la causa più plausibile del calo di qualità oltre ai falsi risvegli | solo misure silenziose | agente microfono (`ECHO-MIC-RESEARCH.md`) |
| — | Whisper small/large/turbo come secondo parere | **negativo** (peggio sui comandi, +3,7…19 s, inventa su rumore) | — | scartato |
| — | Hotwords/vocabolario in Whisper | **negativo** (WER 164%) | — | scartato; Parakeet non ha hotwords in onnx-asr (sherpa-onnx per i TDT non verificato) |
| — | VAD: pre-roll più lungo / fine parlato più tollerante | nessuna prova di tagli alla fine; l'inizio tagliato è la coda di «Alexa»: lo risolve la proposta 1 del wake (§12bc), non un pre-roll | — | wake |
| — | Parakeet diverso | non misurato oggi; Canary-1b-v2 (§7j) non meglio e 2× più lento | — | — |

## 3. Cosa non so

- Nessun ascolto umano: la «verità» di 38 comandi è ricostruita dai testi; gli 8 «vuoti con parlato» sono stabiliti da large-v3 e VAD (potrebbero essere parlato troppo debole per chiunque).
- 4 giorni, un solo parlante (più la TV): 12 comandi sbagliati su 38 sono pochi; le percentuali hanno ±8 punti.
- I turni persi prima del 12 nov e quelli dopo il 15 nov 21:20 non ci sono; la app 3039 (dom 08:43) ha cambiato la chiusura dei turni dopo il secondo stadio (§12bc), quindi i turni di oggi vanno ricontati.
- Nessun WER con il microfono «giusto»: se il fondo +15 dB è un artefatto dell'AGC, il WER su turni nuovi potrebbe cambiare da solo.

## 4. Riproduzione (solo su cyberhub, `~/sttwork`, cartella 700; i WAV copiati per l'analisi sono già stati cancellati)

`ref.py` (large-v3), `ref2.py` (small/turbo), `pk.py`/`pk2.py` (varianti Parakeet), `vad.py`, `feat.py`, `rt.py` (router con HA finto), `an*.py` (conti).
I risultati restano in `*.json` (testi brevi, solo lì) e la cache dei modelli in `hf/` (5 GB, cancellabile): `rm -rf ~/sttwork` per togliere tutto.
Per rifarlo: copiare i WAV da `/opt/cyberecho/voice-capture` in `~/sttwork/wav` con `sudo`, lanciare gli script in container `python:3.12-slim` con `-v ~/sttwork:/w`.
