# Ricerca: wake word «Alexa» poco sensibile (12 nov 2026)

Solo lettura e ricerca online; nessuna modifica al codice. Contesto: microWakeWord «alexa» v2 (HANDOFF §12ap), audio dopo WebRTC APM (AEC3 + NS kHigh + AGC2), 1 canale, 20 dB analogici, soglia 0,85.

**Il problema è comune?** Sì: sul forum di Home Assistant molti utenti di Voice PE scrivono di dover «quasi gridare» o stare a un piede dal dispositivo ([weak mic](https://community.home-assistant.io/t/home-assistant-voice-preview-edition-weak-mic/814551), [very low detection](https://community.home-assistant.io/t/very-low-wake-word-detection-and-speech-recognition-rate-on-voice-pe/834067)). Quasi mai c'è una cura con numeri: i rimedi citati sono posizione, pronuncia veloce, guadagno, cambio engine.

## Soluzioni in ordine di efficacia attesa / costo

### 1. Dare alla wake word audio senza AGC2 e senza NS forte, con +12 dB digitali (costo basso, efficacia alta)
- microWakeWord ha già un suo front-end con **noise suppression e AGC** ([README](https://github.com/OHF-Voice/micro-wake-word)): il nostro APM li raddoppia.
- Su Voice PE gli sviluppatori hanno escluso l'AGC dell'XMOS dal percorso della wake word perché «interferisce con l'autogain di mWW»; l'AGC lento sul livello ha dato risultati incerti (nessun miglioramento chiaro, nessun peggioramento) ([PR #410](https://github.com/esphome/home-assistant-voice-pe/pull/410)).
- L'esempio ufficiale ESPHome usa `gain_factor: 4` (= +12 dB) sul microfono della wake word ([docs](https://esphome.io/components/micro_wake_word/)).
- Wyoming: NS 0-4 e AGC 0-31 dBFS, esempi con NS 2 (il 4 «può distorcere») ([docs HA Wyoming](https://www.home-assistant.io/integrations/wyoming/), [issue #190](https://github.com/rhasspy/wyoming-satellite/issues/190)). Noi siamo a kHigh.
- **Per noi**: è la proposta 1 di §12ap, e il banco (alice 0,63 -> 0,91; 0,51 -> 0,94) va nella stessa direzione. Fare questa per prima. Nota: non ho trovato nessuna fonte che confronti in modo misurato grezzo e dopo-NS per mWW; l'evidenza è indiretta (design + banco nostro).

### 2. Registrare i punteggi e tarare la soglia sui quasi-riusciti (costo basso)
- TECHO5 (Echo Show/Dot con Android) mostra «Last wake score» e i punteggi in tempo reale per scegliere la soglia; regola: se le wake vere stanno appena sotto, abbassa di un passo; se le false stanno appena sopra, alza ([training-wake-word](https://raw.githubusercontent.com/HuskerMinion/techo5/main/docs/training-wake-word.md), [setup](https://raw.githubusercontent.com/HuskerMinion/techo5/main/docs/setup.md)). Range 0,50-0,99; passi suggeriti 0,90 / 0,93 / 0,95 contro le false; soglia più bassa di 0,10 (min 0,50) mentre l'altoparlante suona.
- ESPHome: «se ignora la voce a volume normale, abbassa `probability_cutoff`»; finestra media tipica 5; il VAD, se stretto, aumenta i falsi rifiuti ([docs](https://esphome.io/components/micro_wake_word/)). Conferma §12ap: il VAD non rende più sensibile.
- Numeri di un modello mWW fatto a mano (cutoff -> mancati / falsi accettati all'ora): 0,98 -> 6,7% / 0; 0,95 -> 5,4% / 0,19; 0,92 -> 4,4% / 0,75; 0,90 -> 4,1% / 0,94 (stessa fonte TECHO5). Quindi scendere da 0,97 a 0,90 costa poco in falsi, ma sotto 0,90 non c'è dato pubblico.
- **Per noi**: proposte 2 e 3 di §12ap (log dei near miss, poi cursore verso 0,75). Nessuna fonte su «patience/refractory» di mWW; i nostri 3 s di pausa sono ragionevoli.

### 3. Conferma a due stadi: soglia bassa sul dispositivo + openWakeWord su cyberhub (costo medio)
- TECHO5 «Confirm wake with Home Assistant»: invia a HA solo i rilevamenti con punteggio tra una soglia di conferma (0,70 di partenza) e la soglia normale, 2-3,5 s di audio; su Raspberry Pi 5 risponde in ~0,5 s; pause minime 5 s tra i controlli ([setup](https://raw.githubusercontent.com/HuskerMinion/techo5/main/docs/setup.md)). Consigliato solo se i modelli del dispositivo non ti sentono bene.
- openWakeWord: obiettivo <5% falsi rifiuti e <0,5 falsi accettati/ora; soglia predefinita 0,5; modello «alexa» incluso, dichiarato più accurato di Porcupine sul loro test (da prendere con cautela) ([README](https://github.com/dscripka/openWakeWord)). Costa ~7 volte la CPU di mWW secondo TECHO5, quindi su cyberhub, non sull'Echo.
- **Per noi**: la voce a casa su cyberhub è già approvata (memoria «Voice capture OK»); la conferma si può fare solo sul clip dei near miss. Dopo il punto 2.

### 4. Modello con la propria voce / voci italiane (costo medio-alto, efficacia plausibile ma non misurata)
- «Alexa» è inglese; gli utenti italiani riportano che la pronuncia non combacia coi modelli inglesi ([thread «Alfred» in italiano](https://community.home-assistant.io/t/request-alfred-wake-word-model-for-italian-tflite/1010106)). Consiglio ricorrente: **~5 registrazioni reali e riaddestrare**, senza numeri di miglioramento ([multilingual](https://community.home-assistant.io/t/multilingual-offline-wake-words-for-home-assistant-via-wyoming/1021719)).
- mWW: da 5-9 registrazioni «recitate» espanse a ~180 campioni (SEED) il mWW dà 1,55% falsi rifiuti e 0,187 falsi accettati/ora, pari o meglio di un modello da 314 registrazioni; è dello stesso autore, non verificato da altri ([SEED](https://community.home-assistant.io/t/seed-train-a-custom-wake-word-from-just-a-handful-of-recordings-not-hundreds/1018736)). Via manuale TECHO5: ~130 registrazioni con peso 2,0; strumento browser wakesmith, ~8-15 min con GPU ([training](https://raw.githubusercontent.com/HuskerMinion/techo5/main/docs/training-wake-word.md)). Il notebook base di mWW «probabilmente non dà un modello utilizzabile» senza sperimentare ([README](https://github.com/OHF-Voice/micro-wake-word)).
- openWakeWord *custom verifier*: ≥3 positivi per parlante + ≥10 s di parlato negativo (+ rumore del posto); nessun numero di miglioramento pubblicato, ~5 min a utente ([doc](https://github.com/dscripka/openWakeWord/blob/main/docs/custom_verifier_models.md)). Vale solo se si aggiunge il punto 3.
- Registrare i clip con **la stessa catena audio** che userà la wake word (TECHO5 livella le prese per farle coincidere con ciò che sente il modello).
- **Per noi**: le registrazioni ci sono già in `/opt/cyberecho/voice-capture`; mancano le etichette e un GPU/Colab. Da fare solo se 1-3 non bastano.

### 5. Guadagno a monte e scelta dei microfoni (costo medio, da root)
- Caso con numeri parziali: su ThirdReality, alzare il volume sorgente a ~500% (400-700% secondo stanza) ha reso affidabile la wake word a ~3 m con voce normale; la sola manopola hardware non cambiava nulla ([fix](https://community.home-assistant.io/t/fix-thirdreality-voice-music-assistant-dev-edition-microphone-too-quiet-for-reliable-speech-recognition/1010244)). Un'unità, nessun dBFS.
- TECHO5 su Show 8 (4 microfoni) offre mixing: tutti in media, centrale, delay-and-sum, beamformer; guadagno, NS ed eco regolabili; la pipeline standard **non** usa l'elaborazione di fabbrica Amazon ([repo](https://github.com/HuskerMinion/techo5)). Posizione: lontano da pareti riflettenti, prova a ruotare il dispositivo ([thread](https://community.home-assistant.io/t/very-low-wake-word-detection-and-speech-recognition-rate-on-voice-pe/834067)).
- **Per noi**: proposta 5 (stereo/più canali, somma o canale più forte) e 4 (modificare `audio_device.xml`). Con il punto 1 il +12 dB digitale fa quasi lo stesso senza root; il guadagno analogico serve solo se il livello è sotto il rumore di quantizzazione (non è il caso a −35…−45 dBFS).

## Cosa non ho trovato
- Nessun livello di ingresso consigliato in dBFS per mWW/oWW (l'unico numero è il target RMS −75 dB arbitrario della PR #410 e il gain_factor 4).
- Nessuna esperienza specifica su Echo Show 8 2ª gen / MT8183 / athena (LineageOS, mixer, ASP): le fonti sono TECHO5 (Show 5/8 1ª gen, Dot) e [LibreEcho](https://community.home-assistant.io/t/libreecho-replacing-amazons-software-on-the-full-size-echo-gen-2-with-linux-6-1/1021372) (Echo Gen 2, microfoni «in lavorazione»).
- Nessun confronto misurato NS/AGC contro grezzo per mWW/oWW; il Speex NS di oWW è opzionale, per rumore costante, e «da provare nel proprio ambiente» ([README](https://github.com/dscripka/openWakeWord)).
- Nessuna soglia pubblicata per «alexa» mWW (ESPHome non lo cita); il nostro 0,90 viene dal JSON del modello.
- Nessun modello «alexa» addestrato su voci italiane; i servizi multilingua trovati non includono l'italiano.
