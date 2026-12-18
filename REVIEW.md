# CyberEcho — richiesta di revisione (18 dic 2026)

## Prompt per ChatGPT (copia da qui)

Sei un ingegnere senior di Android, audio in tempo reale e riconoscimento vocale. Ti allego/ti indico il repository privato `DZCyberZec/cyberecho`. Devi fare una **revisione critica** e dirmi la **causa più probabile** di ogni problema qui sotto, con file e riga, e la correzione minima. Non riscrivere l'architettura. Prima le cause, poi le correzioni, ordinate per impatto. Se un'ipotesi non è verificabile dal codice, dimmi quale misura o log serve per confermarla.

### Sistema
- **Dispositivo**: Echo Show 8 (TECHO5, MediaTek MT8163, Android 11, 2 GB RAM, userspace 32-bit) che esegue l'app **CyberTick** (`cybertick/`, versione 3060). Microfono e altoparlante sono quelli dell'Echo, vicini tra loro.
- **Voce sul device**: modulo `cybertick-voice/` (Kotlin): `VoicePipeline.kt` (wake word, VAD/endpointer, turni), `Timers.kt` (timer e suoneria `Ringer`, `USAGE_ALARM`), `App.kt` (ciclo da 250 ms che imposta `pipeline.ringing`).
- **Server a casa** (mini-PC `cyberhub`, Docker): `cyberecho-server/` (STT Parakeet via Wyoming, TTS, wake2 = secondo stadio di conferma della parola «Alexa»), `ehigpt-bridge/` (instradamento: `intents.py` risponde in locale a timer, stop, ora, luci; il resto va a ChatGPT), `cucina-app/` (API, Home Assistant, pagina Energia).
- **Storia completa e tutte le misure**: `HANDOFF.md` (lungo; leggi le sezioni dal 3 dic 2026 in poi: «"Alexa, stop" mentre suona un timer», app 3051, 3059, 3060, collaudi silenziosi 3057/3058).

### Problemi osservati dall'utente (reali, ripetuti)
1. **«Alexa, stop» / «Alexa, spegni timer» non ferma il timer che suona.** Tentati finora senza successo: soglia wake più bassa durante lo squillo (`ringThreshold`), niente wake2 in squillo, suoneria muta mentre ascolta, rete di sicurezza `stopRing()` se il turno finisce vuoto (3059), suoneria a impulsi 1,4 s suono / 1,6 s silenzio (3060). **Nessuno di questi è mai stato provato con una suoneria vera** (il volume ALARM non scende sotto 3 su Android).
2. **La suoneria del timer si interrompe ogni tanto da sola** mentre suona. Cause da valutare: buffer underrun di `AudioTrack` (`audio@2.0-service` usa ~45% CPU, l'app ~42%), l'impulso introdotto in 3060, focus audio, `ringMaxMs`, il ciclo da 250 ms che azzera `ringing`, l'app che si riavvia (KeepAlive).
3. **L'Echo spesso non sente «Alexa» al primo tentativo**, o la sente e poi non capisce.
4. **Da non confondere con il problema 3, ma collegato**: il comando dopo la wake word viene perso o frainteso («timer» corto, «dieci minuti» nudo, «che ore sono»).

### Prova del 18 dic 2026, 16:21 (log reale dell'Echo, tag `CyberTickVoice`)
```
16:21:12.969 wake 0.82 home raw (apm 0.51, raw 0.82; soglia 0.70), peak -56.7 dBFS raw, word peak -36.9 dBFS
16:21:12.970 wake2 sent 0.82
16:21:13.096 wake 0.95 old (apm 0.93, raw 0.95; soglia 0.85)
16:21:13.579 wake2 ok 0.52 in 608 ms
16:21:25.320 turn: no usable wake word in the pre-roll's text, the question alone in 1142 ms
16:21:25.372 turn: listen 9404 ms, stt 2310 ms, llm 50 ms, http [new 3/44], route Local
16:21:25.392 latency: endpoint to first audio 2382 ms (speech ended ~600 ms before the endpoint)
```
- Wake riconosciuta, ma **9,4 s di ascolto** prima di chiudere il turno, poi STT 2,3 s (connessione HTTP nuova) e risposta di 14 caratteri («Non ho capito.»). Nessun timer creato.
- **Nei 3 minuti prima non c'è nessun rilevamento di «Alexa»**, nemmeno quasi riuscito: i primi tentativi dell'utente non hanno prodotto alcun punteggio. Domande: il rilevatore ha una soglia minima di log? Il wake audio è tagliato dall'AEC/APM (raw 0,82 contro apm 0,51)? Il pavimento del microfono è -73 dBFS, picco di voce -57 dBFS: è troppo basso?
- Sull'hub, nello stesso periodo, `wake2 0.47 -> 0.00/0.29, stt no no`, `wake2 0.62 -> ... (quiet -54 dBFS) no in 0 ms`: il secondo stadio scarta voci tenute basse.
- Ogni ~3 minuti l'Echo fa POST che ricevono **401** dal bridge (heartbeat/chiave?): da verificare se sprecano CPU o se indicano una chiave non valida.

### Cosa voglio da te
1. Per ciascun problema (1, 2, 3, 4): **causa più probabile** con riferimento a file:riga, e perché le correzioni già fatte non bastano.
2. **Bug o gare** in `VoicePipeline.kt` (stati `Listening`/`Thinking`/`ringing`/`followUp`), nell'endpointer (perché 9,4 s?) e in `Timers.kt` `Ringer`.
3. Dimmi se la **strada giusta è l'AEC con la suoneria come riferimento** (nota in HANDOFF: «non fatta») o se esiste un'alternativa più semplice, ad esempio fermare la suoneria al primo picco di voce, o far fermare il timer al solo «Alexa» senza altro.
4. Elenca le **3 misure** da aggiungere al log per chiudere i dubbi (es. punteggio wake sempre loggato, livello mic durante lo squillo, underrun di AudioTrack).
5. Un piano in ordine, con cosa provare per primo, **senza** modifiche che peggiorino la latenza (ora la mediana è ~0,24 s da fine frase a primo audio).

Vincoli: l'Echo è uno solo e in casa, i test devono essere silenziosi (volume 0) e non toccare luci o scene reali.

---

## Mappa del codice
| Cartella | Cosa è |
|---|---|
| `cybertick/` | app Android dell'Echo (Compose): pagine, timer, sveglie, OTA, comandi remoti |
| `cybertick-voice/` | libreria voce: wake, VAD, turni, audio |
| `cyberecho-server/` | STT/TTS/wake2 in Docker |
| `ehigpt-bridge/` | instradamento comandi locali e ChatGPT (`intents.py`, `bridge.py`) |
| `cucina-app/` | API, Home Assistant, pagina Energia (qui si collega il Solis) |
| `HANDOFF.md` | diario tecnico completo |

## Solis (fotovoltaico) — stato
Installato dall'utente. Nel codice è già previsto: integrazione Home Assistant `ha-solarman` + id dei sensori in `cucina-app/config.json` (`energy.entities`). **Manca**: IP e numero di serie del datalogger Solis e l'installazione di `ha-solarman` su Home Assistant (oggi non presente in `custom_components`; la porta 8899 non risponde nella rete).
