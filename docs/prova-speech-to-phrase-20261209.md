# Prova Speech-to-Phrase contro il riconoscimento attuale (9 dic 2026, 01:03)

**Raccomandazione: non installarlo.** Né al posto di Parakeet, né come riserva.

## Conteggio su 23 comandi veri
| | Oggi (Parakeet + regole) | Speech-to-Phrase |
|---|---|---|
| Comando giusto | **20** | 13 |
| Comando sbagliato eseguito | 0 | 4 (15→11, 10→7, 6→16 minuti; «toglie un minuto» → nuovo timer) |
| Niente | 3 | 6 |
| Azione su rumore o silenzio (11 clip) | 0 | 3 (timer 1 min, stop, sveglia 12:02) + 3 «sì» dal nulla |
| Tempo mediano | 0.60 s | 1.20 s |

Come riserva (solo quando oggi non si agisce): sui comandi veri non recupera nessuna azione; resterebbero le azioni a torto.

## Limiti
- **La trascrizione di riferimento non è verificata a orecchio**: «giusto» è dedotto dal testo di Parakeet e dal contesto, quindi il confronto può favorire Parakeet.
- «Oggi» usa le regole del bridge dell'8 dic, scritte anche guardando alcune di queste frasi (40, 41, 20, 21): su frasi nuove andrà peggio di così.
- Campione piccolo, quasi tutto timer. Le clip 23-25 sono voce sintetica, escluse. Clip 3, 13, 29, 31: intenzione non deducibile (S2P agisce su 3, 13, 31).
- Grammatica di prova ridotta (timer, sveglie, stop, ora, meteo, luci, volume, sì/no), non collegata a Home Assistant. Una grammatica diversa può dare numeri diversi.
- I tempi non sono alla pari: S2P ricarica il modello a ogni clip, in prova su 2 core.

## Come
Immagine `rhasspy/wyoming-speech-to-phrase:latest`, modello `it_IT-rhasspy` (Kaldi), addestrato in 30 s. Trascrizione con `--network none`, registrazioni montate in sola lettura, nessun servizio toccato, Echo non toccato.

## Frase per frase
| # | Quando (UTC) | Parakeet | Azione oggi | Speech-to-Phrase | Azione S2P | Esito |
|---|---|---|---|---|---|---|
| 1 | 12-02T12:20 | Alexa, imposta un timer di dodici minuti. | timer 12m | alexa imposta un timer di 12 minuti | timer 12m | giusti entrambi |
| 2 | 12-02T18:09 | (vuoto) | - | sì | - | nessun comando: S2P scrive «sì» dal nulla |
| 3 | 12-02T18:09 | ci voglio un'occhiana. | - | annulla i timer | cancel_timers | non deducibile |
| 4 | 12-02T18:09 | (vuoto) | - | sì | - | nessun comando: S2P scrive «sì» dal nulla |
| 5 | 12-02T18:09 | Imposta timer, quattro minuti. | timer 4m | imposta timer 4 minuti | timer 4m | giusti entrambi |
| 6 | 12-02T18:10 | (vuoto) | - | alexa sì | - | nessun comando: S2P scrive «sì» dal nulla |
| 7 | 12-02T18:10 | Alexa. No, ma è perché secondo me è questo numero. No, ma comunque l'ha preso. Sì sì no, ma è questo numero qua che fa casino. | - | (vuoto) | - | nessun comando: ok entrambi |
| 8 | 12-04T12:30 | Alexa, imposta un timer di dieci minuti. | timer 10m | alexa imposta un timer di 10 minuti | timer 10m | giusti entrambi |
| 9 | 12-04T13:09 | Alexa, | - | (vuoto) | - | nessun comando: ok entrambi |
| 10 | 12-04T13:09 | (vuoto) | - | un timer 1 minuto | timer 1m | nessun comando: S2P agisce a torto |
| 11 | 12-04T18:52 | Alexa. | - | alexa basta | stop | nessun comando: S2P agisce a torto |
| 12 | 12-04T18:52 | (vuoto) | - | (vuoto) | - | nessun comando: ok entrambi |
| 13 | 12-04T18:52 | taglialo più. | - | alexa metti sveglia alle 8 | set_alarm 8:00 | non deducibile |
| 14 | 12-04T18:52 | (vuoto) | - | (vuoto) | - | nessun comando: ok entrambi |
| 15 | 12-04T18:52 | non ho capito, Alexa. Timer otto minuti. | timer 8m | (vuoto) | - | solo oggi giusto |
| 16 | 12-05T11:36 | time quattro minuti. | timer 4m | (vuoto) | - | solo oggi giusto |
| 17 | 12-05T12:07 | Alexa imposta un timer di quindici minuti. | timer 15m | alexa imposta un timer di 11 minuti | timer 11m | S2P esegue il comando sbagliato |
| 18 | 12-05T12:07 | Alexa, rimuovi timer. | cancel_timers | alexa rimuovi timer | cancel_timers | giusti entrambi |
| 19 | 12-05T12:07 | Alexa, imposta un timer di undici minuti. | timer 11m | alexa imposta un timer di 11 minuti | timer 11m | giusti entrambi |
| 20 | 12-05T18:49 | Alexa, mi passa un timer di quattro minuti. | timer 4m | (vuoto) | - | solo oggi giusto |
| 21 | 12-05T18:49 | un post un timer di quattro minuti. | timer 4m | imposta un timer di 4 minuti | timer 4m | giusti entrambi |
| 22 | 12-05T18:49 | imposta un timer di quattro minuti. | timer 4m | imposta un timer di 4 minuti | timer 4m | giusti entrambi |
| 23 | 12-06T07:18 | cancella la sveglia. | delete_alarm | cancella la sveglia | delete_alarm | voce sintetica (prova mia) |
| 24 | 12-06T07:18 | sì. | - | sì | - | voce sintetica (prova mia) |
| 25 | 12-06T07:19 | cancella la sveglia delle otto. | delete_alarm 08:00 | cancella la sveglia delle 8 | delete_alarm 08:00 | voce sintetica (prova mia) |
| 26 | 12-06T09:51 | Alexa, stop. Alexa, stop. | stop | alexa stop | stop | giusti entrambi |
| 27 | 12-06T11:00 | dieci minuti. Alexa, Alexa, vai a dieci minuti. | - | (vuoto) | - | falliscono entrambi |
| 28 | 12-06T11:01 | Timer dieci minuti. | timer 10m | metti timer di 7 minuti | timer 7m | S2P esegue il comando sbagliato |
| 29 | 12-06T11:11 | Avezza. | - | (vuoto) | - | non deducibile |
| 30 | 12-06T11:11 | (vuoto) | - | (vuoto) | - | nessun comando: ok entrambi |
| 31 | 12-06T15:26 | Alexa speak for the colour. | - | alexa stop | stop | non deducibile |
| 32 | 12-06T18:38 | Timer quattro minuti. | timer 4m | un timer 4 minuti | timer 4m | giusti entrambi |
| 33 | 12-06T19:54 | c'è un po'. | - | metti sveglia alle 12 e 2 | set_alarm 12:02 | nessun comando: S2P agisce a torto |
| 34 | 12-06T19:54 | Timer sei minuti. | timer 6m | metti timer 6 minuti | timer 6m | giusti entrambi |
| 35 | 12-07T18:31 | timer otto minuti. | timer 8m | timer 8 minuti | timer 8m | giusti entrambi |
| 36 | 12-07T18:31 | toglie un minuto al timer. | - | timer 1 minuto | timer 1m | S2P sbagliato, oggi nessuna azione |
| 37 | 12-07T18:32 | togli un minuto al timer. | - | togli 1 minuto al timer | - | nessuno dei due agisce (funzione assente) |
| 38 | 12-07T18:32 | Annulla timer. | cancel_timers | annulla i timer | cancel_timers | giusti entrambi |
| 39 | 12-07T18:32 | Timer sei minuti. | timer 6m | timer 16 minuti | timer 16m | S2P esegue il comando sbagliato |
| 40 | 12-08T18:21 | Alexa hai posta timer quattro minuti. | timer 4m | alexa imposta timer 4 minuti | timer 4m | giusti entrambi |
| 41 | 12-08T18:21 | imposta Camer quattro minuti | timer 4m | (vuoto) | - | solo oggi giusto |
