# Revisione indipendente: perché l'Echo sembra «sorda» (22 nov 2026)

Solo analisi. Nessun file del progetto modificato tranne questo, nessun deploy, Echo, luci e container di produzione non toccati. Su cyberhub ho solo letto: i conti sui log e tre lavori in container miei (`--network none`, volumi in sola lettura, priorità minima, rimossi alla fine). Nessun audio è uscito da cyberhub; al Mac sono arrivati numeri e al massimo le prime 3-4 parole di ogni trascrizione.

Periodo analizzato: **16 nov 06:00 → 22 nov 11:42 (6,2 giorni, app 3042)**. Fonti: `wakelog-*.jsonl` (604 righe), `wake-*.jsonl` + i 475 WAV del secondo stadio, `turns-*.jsonl` (testi dei turni), `~/echo-turnlog/voice-log.txt`.

## 1. Conclusione in breve

1. **I 70-90 near miss al giorno non sono «Alexa» perse.** Ho rietichettato tutte le 475 clip: 15 contengono «Alexa» (2,4 al giorno), 103 sono altro parlato o TV, 357 non contengono parole. Delle 15 con «Alexa», **14 sono state accettate**.
2. **Il secondo stadio non è il colpevole.** Sulle wake del primo stadio, dove la verità si ricava dal testo del turno, ha detto sì a 9 vere su 9 e no a 27 false su 29. I sei «no» seguiti da parole erano conversazione di casa finita a ChatGPT, non comandi.
3. **La sordità misurabile è dopo il trillo.** Di 14 «Alexa» vere riconosciute, **4 (29%) sono finite in un turno vuoto**: l'Echo trilla e poi non fa niente.
4. **Prima del trillo funziona solo la voce forte e vicina.** Le «Alexa» riuscite hanno picco mediano **−22 dBFS**; il 12-14 nov erano a −29…−47. Due primi tentativi falliti sono documentati (0,41 e 0,45 al primo stadio, mai mandati al secondo). Sotto 0,40 l'app non scrive nulla, quindi il numero vero di tentativi persi qui **non è misurabile dai log**.
5. **In parallelo l'Echo è troppo sensibile al rumore**: 29 risvegli falsi con trillo in 6 giorni (4,7 al giorno), 6 dei quali hanno mandato chiacchiere a ChatGPT con risposta parlata.

Il campo `word` dei log trae in inganno: è il picco più forte dell'ultimo secondo, qualunque suono sia, non una parola detta. «Parola a −57 dBFS» vuol dire «rumore a −57 dBFS».

## 2. Metodo

- **Etichette delle clip**: Parakeet (lo stesso modello di produzione) rilanciato offline in 4 varianti per clip (ultimi 1,6 s o clip intera; normalizzazione sul picco o sul livello RMS). Positiva = «alexa» in almeno una variante. Tutte le 15 positive lo sono in almeno 2 varianti.
- **Controllo con Whisper large-v3** su 23 clip scelte (le wake rifiutate dal secondo stadio con punteggio più alto, 2 positive note, rumore notturno): stesso verdetto di Parakeet su 23 su 23. In una ha sentito «Alessandro, allora» (vedi §3, punto 6).
- **Verità indipendente da Parakeet** per le wake del primo stadio: il testo del turno che segue (comando vero, chiacchiera, vuoto).
- **Primo stadio rifatto offline** sulle clip con lo stesso `alexa.tflite` (pymicro-wakeword, grezzo a 0, +12, +24 dB e guadagno adattivo verso −26 dBFS).
- **Limite principale**: le clip esistono solo per punteggi ≥ 0,45 (secondo stadio) o ≥ 0,85 (verifica in ombra). Una «Alexa» che il primo stadio valuta sotto 0,40 non lascia traccia. Il secondo limite: nessun ascolto umano.

## 3. Dove si perdono le «Alexa» vere (e dove no)

### Che cosa c'è nelle 475 clip

| Picco grezzo | «Alexa» | Parlato senza «Alexa» | Nessuna parola | Totale |
|---|---|---|---|---|
| ≥ −36 dBFS | 12 | 13 | 36 | 61 |
| −36…−45 | 1 | 26 | 50 | 77 |
| −45…−51 | 1 | 37 | 88 | 126 |
| < −51 (regola del silenzio) | 1 (dubbia) | 27 | 183 | 211 |

- Metà dei near miss (216 su 433) nasce dal **solo rilevatore APM**: rifatto sul grezzo +12 dB il punteggio è sotto 0,20. È il rumore di cucina gonfiato da AGC2.
- I near miss sono distribuiti su tutte le ore di veglia (5-6 l'ora) e continuano di notte (16 clip tra le 00 e le 06, nessuna con parole).
- Dopo un near miss l'utente ripete entro 20 s solo nel 3% dei casi (17 su 516): se fossero «Alexa» ignorate, le ripetizioni sarebbero molte di più.

### Imbuto dei tentativi veri (ricostruito da clip, wakelog e testi)

| Esito | Numero | Casi |
|---|---|---|
| Comando eseguito | 10 | 16 nov 14:02, 19:50, 20:33; 19 nov 19:07; 20 nov 13:23, 20:16; 21 nov 19:31, 20:21; 22 nov 07:58:44, 11:41 |
| Wake riconosciuta, turno vuoto | 4 | 16 nov 14:07, 17 nov 13:14, 21 nov 13:08, 22 nov 07:58:40 |
| Primo tentativo perso al primo stadio (poi ripetuto) | 2 | 16 nov 14:01:52 (0,45 a −41,7 dBFS), 16 nov 20:33:23 (0,41 a −26,2 dBFS) |
| Comandi partiti senza wake word (tocco) | 2 | 18 nov 13:41 e 19:38: nessun evento wake nei 150 s prima |

Quindi su 16 tentativi a voce documentati: 62% riusciti, 25% persi dopo il trillo, 12% persi prima (limite inferiore).

### I punti della catena, uno per uno

1. **Dopo la wake: il turno si chiude o resta vuoto (4 vere su 14, 29%).** Tre meccanismi, tutti visibili nei dati:
   - *Chiusura su un «blip».* `Endpointer.push` chiude dopo 600 ms di silenzio appena ha visto **un solo pezzo** di parlato (32 ms sopra 0,5), senza durata minima. 14 turni su 37 aperti dal primo stadio sono finiti così in 1,2-6 s («speech 64-384 ms, sure 0»).
   - *Il trillo entra nell'audio del turno.* Nei WAV dei turni il tratto più forte è a 0,45-0,55 s dall'inizio, con il 90-100% dell'energia tra 0,8 e 1,7 kHz: è il trillo (140 ms, 880→1540 Hz) che passa l'AEC a −8…−20 dBFS. Nei turni vuoti da 0,4-1,0 s è l'unico contenuto.
   - *Comando detto di fila: si perde l'inizio.* 22 nov 07:58:40: la clip contiene «Alexa accendi tu…», il turno ha solo 1,0 s e STT vuoto. Stesso effetto nei testi «Costa quattro minuti», «Imposto un timer», «Inposta dodici minuti». Chi fa la pausa rischia la chiusura, chi parla di fila perde le prime sillabe.
   - Le prove silenziose a volume 0 **non possono riprodurre** il problema del trillo: a volume 0 il trillo non c'è. Il giro 3 di §12bd («Alexa» + 4-6 s di attesa: aperto) è passato per questo.
2. **Turno che non finisce mai quando in cucina si parla.** 20 nov 13:23: «imposta un timer di sei minuti» era già trascritto dopo 3,1 s; il turno è rimasto aperto 8,3 s sulle voci di fondo, poi è andato a ChatGPT. L'utente ha ripetuto il comando dentro lo stesso turno. Per chi parla è «non risponde».
3. **Primo stadio sotto 0,45: nessun secondo stadio, nessuna clip.** 2 casi certi su 16 tentativi. In 6 giorni ci sono 92 near miss tra 0,40 e 0,45 mai mandati (5 con picco ≥ −36 dBFS, 17 tra −36 e −45). Sotto 0,40: invisibile.
4. **Il modello inglese sulla pronuncia di casa è instabile anche a voce forte.** Rifatto offline sul grezzo +12 dB, 4 «Alexa» vere su 14 stanno a 0,12 / 0,14 / 0,41 / 0,44 pur avendo picco −20…−29 dBFS. Le ha salvate il rilevatore APM (0,50-0,85) più il secondo stadio. Punteggi dal vivo delle 15 positive: 0,46 0,50 0,55 0,59 0,67 0,85 0,85 0,86 0,86 0,87 0,91 0,92 0,95 0,96 0,96: un terzo sta sotto la soglia e la coda continua verosimilmente sotto 0,45.
5. **Rumore di cucina.** Le «Alexa» riuscite arrivano con fondo −53…−63 dBFS (cappa, cottura) e picco −19…−25: l'utente alza la voce o si avvicina. A stanza zitta (22 nov 07:58, fondo −81) sono bastati −40 e −45 dBFS.
6. **Risvegli falsi del primo stadio: 29 in 6 giorni.** 38 wake hanno aperto un turno, 9 erano vere. La verifica in ombra ha detto sì a tutte e 9 le vere e avrebbe fermato 27 delle 29 false (1 sì sbagliato di openWakeWord il 18 nov 12:14, 1 senza verdetto). Sei hanno risposto a voce a frasi di casa (17 nov 19:32, 18 nov 08:41, 19 nov 07:17, 20 nov 09:34 con ricerca web, 21 nov 10:41, 22 nov 10:54). Una è scattata su «Alessandro, allora».
7. **Secondo stadio: 14 vere accettate su 15 clip con «Alexa», 0 falsi sul percorso near miss.** Chi ha detto sì: verificatore personale 11, openWakeWord ≥ 0,8 in 6 (sempre insieme al verificatore), Parakeet 3. Parakeet è stato interpellato 249 volte: 3 sì, tutti veri. L'unica clip «persa» è quella dubbia sotto −51 (Parakeet scrive «allezione» solo nella coda).
8. **Regola −51 dBFS: non è una perdita misurabile.** Su 211 clip sotto −51: 1 dubbia, 27 con parlato lontano, 183 senza parole. Delle 37 wake del primo stadio ignorate per questa regola non esiste la clip: per analogia ne conterrebbero al più una, ma non è verificato.

### Le ipotesi di partenza, verificate

| Ipotesi | Verdetto sui dati |
|---|---|
| Il secondo stadio rifiuta quasi tutte le «Alexa» | No: rifiuta quasi tutto perché quasi nulla è «Alexa» (15 su 475) |
| Molte parole a −52/−62 dBFS scartate | Sono rumori e voci lontane: 0-1 «Alexa» su 211 |
| «Alexa» forti a −25/−30 con punteggio ~0 | 49 clip forti rifiutate: 13 altro parlato, 36 rumori forti senza parole; le 12 «Alexa» forti sono passate tutte |
| Togliere il secondo stadio per le parole forti | Aggiungerebbe ~8 risvegli falsi al giorno e 0 «Alexa» recuperate |
| Più guadagno (+24 dB come Kiosk Satellite) | Sulle 16 positive del 15-22 nov: 10 sopra 0,85 sia a +12 sia a +24 dB; false sopra 0,85 da 18 a 24. Guadagno adattivo verso −26 dBFS: 10 su 16, false 31. Nessun guadagno |
| Riallenare il verificatore con le clip di questa settimana | Tenuto fuori un esempio alla volta: 11 su 16 a soglia 0,5 (quello in produzione 12 su 16). Servono più esempi, non un riallenamento |

## 4. Soluzione proposta

Principio: **l'Echo propone, cyberhub decide, e dopo il trillo l'Echo ascolta davvero.** Il secondo stadio è il pezzo che funziona: va esteso verso il basso e messo davanti al trillo. Il primo stadio va sostituito con un modello allenato sulle voci di casa. Il dopo-trillo va corretto subito.

### Passo 1: correggere il dopo-trillo (app, ~1 giorno)

- `Endpointer`: non chiudere finché il parlato visto non è «vero»: almeno ~250 ms, oppure un pezzo con VAD ≥ 0,9. Un blip più corto azzera `speechSeen` e l'attesa normale di 10 s continua.
- Ignorare il VAD mentre il trillo suona, più ~150 ms (la durata è nota: 140 ms).
- Pre-roll: far partire l'audio del turno ~1,2 s prima della decisione di wake (l'anello esiste già) e togliere «Alexa» in testa alla trascrizione con la regex `WAKE_WORDS` che c'è già.
- Chiudere il turno appena la trascrizione anticipata (`EarlyStt`) è un comando locale completo (timer, luci, stop), senza aspettare il silenzio.
- **Prova silenziosa e fedele**: rigiocare nell'`EndpointTest` i WAV dei turni veri già su cyberhub, che contengono il trillo. Sull'Echo a volume 0 questo difetto non si vede.
- Rischio: microfono aperto più a lungo sui risvegli falsi. Lo copre il passo 2.

### Passo 2: verifica prima del trillo per le wake non nette (app, ~0,5 giorni)

- Oggi la verifica è in ombra. Proposta: per ogni wake non netta chiedere a cyberhub **prima** del trillo, come fa già il ramo `Weak`. Nette (trillo immediato): grezzo ≥ 0,95, APM sopra soglia, picco ≥ −36 dBFS.
- Costo misurato sulle vere (7 con il tempo lato app): verdetto in 144-198 ms in 6 casi, 636 ms in 1 (Parakeet). Errore o ritardo: si sveglia come oggi.
- Effetto atteso: risvegli falsi con trillo da 4,7 al giorno a circa 0,5; risposte di ChatGPT alle chiacchiere da 1 al giorno a 0.
- Rischio: un «no» sbagliato su un'«Alexa» vera. Sui dati 0 su 9, ma sono 9 casi quasi tutti a voce forte: tenere l'interruttore `wake_check` e contare.

### Passo 3: allargare la presa del secondo stadio e rendere visibili i persi (app + bridge, ~0,5 giorni)

- `WAKE2_MIN` 0,45 → 0,25 e `NEAR_MISS` 0,40 → 0,20, solo con picco ≥ −51 dBFS. Recupera i due casi certi (0,41 e 0,45) e la fascia oggi invisibile.
- Costo: stimo 150-300 clip al giorno invece di 77 (non misurabile oggi); su cyberhub sono ~80 ms l'una, più ~0,5 s di Parakeet quando il verificatore dice no.
- Mandare in ombra anche la clip delle wake ignorate sotto −51 (37 in 6 giorni, oggi senza audio) per chiudere il dubbio del punto 8.
- Allargare la regex del bridge a `alexa|alex` (wake2.py:121): il turno del 16 nov 14:02 è stato trascritto «Alex, imposta…».
- Rischio: più clip vuol dire più occasioni di falso sì. Sul percorso near miss oggi sono 0 su 424; ricontare dopo 3 giorni.

### Passo 4: modello personale per il primo stadio (2-3 giorni, il guadagno strutturale)

- **Sessione di registrazione guidata** (10 minuti, in silenzio, nessun comando di casa): ogni persona dice «Alexa» 60-80 volte da 3 posizioni, a voce normale e bassa, con cappa accesa e spenta, registrate dalla catena dell'Echo su cyberhub. Un quarto resta fuori dall'allenamento come prova.
- **Negativi veri già disponibili**: ~460 clip a settimana di questa cucina che hanno ingannato il modello, compreso «Alessandro». Si rinnovano da sole.
- Allenare un microWakeWord «alexa» di casa: voci Piper italiane + registrazioni vere ripetute e pesate + i negativi della cucina, con la ricetta di [TECHO5](https://raw.githubusercontent.com/HuskerMinion/techo5/main/docs/training-wake-word.md) (~130 prese vere, peso 2,0, clip dei falsi come negativi) o di [SEED](https://github.com/3fxh/seed-wakewords) (5-9 prese espanse a ~180). Stesso costo CPU sull'Echo di oggi.
- Con le stesse registrazioni riallenare anche il verificatore del secondo stadio: oggi ha 9 esempi quasi tutti forti.
- Prima di sostituire: 3 giorni con i due modelli in parallelo sull'Echo, il nuovo solo nei log.
- Rischi: per l'italiano Piper ha poche voci e nessun generatore multi-voce (quelli pronti sono inglese, francese, tedesco, olandese: [piper-sample-generator](https://pypi.org/project/piper-sample-generator/)); i risultati pubblicati sono di singoli autori e in inglese o spagnolo; il notebook ufficiale richiede aggiustamenti ([Colab 2026](https://community.home-assistant.io/t/colab-notebooks-to-train-your-custom-openwakeword-or-microwakeword/1026635)). Serve una GPU o Colab; i dataset negativi pubblici sono in parte solo per uso non commerciale.
- Alternativa da provare solo se il modello di casa delude: [LiveKit WakeWord](https://pypi.org/project/livekit-wakeword/) (dichiara 89% di richiamo a 0,5 falsi l'ora contro 46% di openWakeWord, misura loro; client Android non dichiarato) o [Porcupine](https://picovoice.ai/docs/quick-start/porcupine-android/) con parola in italiano (chiuso, gratuito solo per uso personale).

### Passo 5: microfono, solo dopo (prova da 1 ora, poi si decide)

- Guadagno fisso o adattivo: scartato dai numeri di §3.
- L'unica leva rimasta è lo spazio: provare in sola lettura se `AudioRecord` dà 2 o 4 canali distinti. Se sì, la media in app vale +1…+2,5 dB di rapporto voce/rumore (misura su Echo Dot). L'ASP di fabbrica fa molto meglio sullo stesso hardware (da 45/60 a 59/60 con musica: [FrankenASP](https://github.com/dmit2k/frankenasp-v3/blob/main/docs/athena-acoustic-comparison-20261025.md)) ma non è portabile in un'app e usa file Amazon.
- La regola −51 dBFS resta finché il passo 3 non mostra «Alexa» vere là sotto.

### Stime d'insieme

| Passo | Costo | Guadagno atteso | Certezza |
|---|---|---|---|
| 1. Dopo-trillo | ~1 giorno, solo app | Recupera fino a 4 wake vere su 14 (29%); risposta più rapida | Alta: casi misurati |
| 2. Verifica prima del trillo | ~0,5 giorni, solo app | Risvegli falsi da 4,7 a ~0,5 al giorno | Alta sui falsi; 9 soli casi veri |
| 3. Presa a 0,25 + log | ~0,5 giorni | Almeno i 2 tentativi su 16 persi prima; il resto diventa misurabile | Media |
| 4. Modello di casa | 2-3 giorni + 10 min dell'utente | Voce normale senza avvicinarsi; meno falsi | Da misurare sulla prova tenuta fuori |
| 5. Più microfoni | 1 ora di prova | +1…+2,5 dB se l'HAL dà i canali | Bassa |

## 5. Metriche di accettazione

Sui log di 7 giorni dopo i passi 1-3, confrontate con questa settimana:

| Metrica | Oggi | Obiettivo |
|---|---|---|
| Wake vere che finiscono in un comando eseguito | 10 su 14 (71%) | ≥ 90% |
| Turni vuoti dopo una wake verificata | 4 in 6 giorni | ≤ 1 a settimana |
| Risvegli falsi con trillo | 4,7 al giorno | ≤ 0,5 al giorno |
| Risposte di ChatGPT a frasi non rivolte all'Echo | 6 in 6 giorni | 0 |
| Falsi sì del secondo stadio sul percorso near miss | 0 | ≤ 1 a settimana |
| Trillo dopo fine parola (wake non netta) | — | mediana ≤ 0,35 s |
| Picco mediano delle «Alexa» riuscite | −22 dBFS | ≤ −32 dBFS (non serve più alzare la voce) |

Per il passo 4, sulla prova tenuta fuori dalla sessione guidata: richiamo ≥ 95% a voce normale, ≥ 85% a voce bassa con cappa accesa, con al più 0,5 falsi al giorno sui negativi della settimana.

Prove di regressione prima di ogni build: i 4 turni veri persi restano aperti e vengono trascritti; nessuno dei turni veri con testo già su cyberhub peggiora.

## 6. Fonti online

- Verifica a due stadi (dispositivo permissivo, secondo passo che conferma): [Amazon, Cloud-Based Wake Word Verification](https://developer.amazon.com/blogs/alexa/post/b136b3e7-0ba8-4589-aaf9-2a037fc4e9c9/cloud-based-wake-word-verification-improves-alexa-wake-word-accuracy-on-your-avs-products); [architettura a due stadi, arXiv 2010.15446](https://arxiv.org/pdf/2010.15446v2.pdf).
- Modelli personali: [TECHO5, training-wake-word](https://raw.githubusercontent.com/HuskerMinion/techo5/main/docs/training-wake-word.md); [SEED](https://community.home-assistant.io/t/seed-train-a-custom-wake-word-from-just-a-handful-of-recordings-not-hundreds/1018736) e [repo](https://github.com/3fxh/seed-wakewords); [notebook Colab 2026](https://community.home-assistant.io/t/colab-notebooks-to-train-your-custom-openwakeword-or-microwakeword/1026635); [verificatore personale di openWakeWord](https://github.com/dscripka/openWakeWord/blob/main/docs/custom_verifier_models.md) (pensato per ridurre i falsi, non per recuperare i persi).
- Alternative di motore: [LiveKit WakeWord](https://pypi.org/project/livekit-wakeword/); [Porcupine](https://github.com/Picovoice/porcupine).
- Microfono e livello: [Kiosk Satellite, microphone.md](https://github.com/jxlarrea/kiosk-satellite/blob/main/docs/microphone.md) (obiettivo RMS 0,05; il guadagno non compensa un segnale debole); [FrankenASP su athena](https://github.com/dmit2k/frankenasp-v3/blob/main/docs/athena-acoustic-comparison-20261025.md).

## 7. Che cosa non è verificato

- **Quante «Alexa» il primo stadio valuta sotto 0,40.** È il buco più grande: i log non lo vedono. Lo chiudono il passo 3 e la sessione guidata.
- Nessuno ha ascoltato l'audio: le etichette vengono da Parakeet e Whisper. Concordano sui 23 controlli, ma un'«Alexa» lontana incomprensibile per entrambi resterebbe contata come rumore.
- Che il blip che chiude il turno sia sempre il trillo: il trillo è nell'audio (spettro), ma in alcuni turni il VAD può essere scattato sulla coda della parola. La correzione proposta copre entrambi i casi.
- Il turno vuoto del 16 nov 14:07 potrebbe essere «Alexa stop» detto mentre suonava il timer partito alle 14:02: plausibile dagli orari, non verificato.
- Quante persone parlano: i punteggi bassi a voce forte fanno pensare a due pronunce diverse, ma non c'è un'etichetta del parlante.
- I due comandi del 18 nov senza wake word: li attribuisco al tocco perché non c'è nessun evento wake prima; non c'è un log del tocco.
- Le 37 wake ignorate sotto −51 dBFS non hanno clip.
- HANDOFF.md non aggiornato, come da consegna (solo questo report).
