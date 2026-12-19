# CyberTick 3063 e 3064: suoneria, voce e diagnostica (fasi 1-3)

> **Fine lavori 3064: 19/12/2026, 02:38:42. Ultima modifica ai sorgenti di work4: 02:36:56. Versione congelata.** L'APK arm64 giusto ha SHA-256 che inizia con `173279da`.
> **La versione più recente è la 3064/4064: vedi la sezione 9, «Revisione 2».** Le sezioni 1-8 descrivono la 3063. Dove differiscono, vale la sezione 9.

**La 3063 è pronta per una prova sull'Echo, ma sull'Echo non è mai stata provata.** Test ed emulatore confermano il comportamento richiesto. Le voci di prova sono sintetiche e l'emulatore non ha eco acustica: quanto la suoneria vera copra la voce resta da misurare in cucina.

## 1. Consegna

| Cosa | Dove |
|---|---|
| APK arm64 4063 | `/private/tmp/claude-501/s/851022584792/scratchpad/apk-3063/app-arm64-v8a-release.apk` |
| APK v7a 3063 | `/private/tmp/claude-501/s/851022584792/scratchpad/apk-3063/app-armeabi-v7a-release.apk` |
| SHA-256 | `/private/tmp/claude-501/s/851022584792/scratchpad/apk-3063/SHA256SUMS` |
| Diff dalla 3062 | `/private/tmp/claude-501/s/851022584792/scratchpad/diff-3063.diff` (21 file, 1192 righe) |

- SHA-256 arm64: `814a683cda9e9aba062d4f019084b2cd7c9b29fc6a5f836e57e220611ab27864`
- SHA-256 v7a: `bff7cd6b73b474da7c079e3db702178faca04e5106926c8d1a1749bb54a174a4`
- Certificato (apksigner), identico alla 3062: `186a344991548d8bbaf10e9ec3498d162ed1723cddf98125dbcb6ef5c02db8e2`
- Il diff, applicato con `patch` alla 3062, ricostruisce esattamente l'albero consegnato.
- **Il bridge va distribuito a parte:** le modifiche a `ehigpt-bridge/intents.py` non sono nell'APK. Lo stop sulla suoneria funziona anche senza, perché è deciso dall'app.

## 2. Comportamento ora

1. «Alexa» ammutolisce la suoneria. Da sola non chiude mai un timer o una sveglia.
2. Silenzio o rumore: la suoneria riprende alla fine dell'ascolto, dopo 6 s.
3. Uno stop esplicito è deciso nell'app dopo la trascrizione, senza passare dal bridge né da ChatGPT. Vale per timer e sveglie.
4. Lo stop chiude solo ciò che suonava al momento di «Alexa». Se nel frattempo è cambiato, non tocca nulla. Se suonavano insieme un timer e una sveglia, li chiude entrambi.
5. Un'altra frase («che ore sono») fa tornare la suoneria appena le parole sono note; tace di nuovo mentre l'Echo risponde.

- **Alias riconosciuti:** tutti quelli richiesti, più «zitto», «sveglia» e le ripetizioni. App e bridge hanno liste di test coerenti.
- **Non fermano la suoneria:** «non Alexa stop», «non fermare il timer», «stop musica», «ferma la musica».
- **«Alexa» detta da sola e trascritta:** c'è un solo riascolto di altri 6 s. Il muto può quindi arrivare a circa 12 s, più le trascrizioni.
- **Limite di sicurezza:** dopo 30 s di muto continuo la suoneria torna comunque, anche se microfono o server si bloccano.

## 3. Prove

### Test automatici

| Suite | 3062 | 3063 |
|---|---|---|
| voice | 91, 0 falliti, 1 saltato | 100, 0 falliti, 1 saltato (`endToEnd`, lo stesso tipo di salto) |
| app | 131, 0 falliti | 135, 0 falliti |
| bridge, tutta la suite | 226 superati | 227 superati |
| bridge: intents + corpus + stop_repeat | non contati a parte | 45 superati |

```
cd work3/cybertick
JAVA_HOME=/opt/homebrew/opt/openjdk@17 ./gradlew --continue :voice:testDebugUnitTest :app:testDebugUnitTest
JAVA_HOME=/opt/homebrew/opt/openjdk@17 ./gradlew :app:assembleRelease -PversionCode=63
cd ehigpt-bridge && python -m pytest -q tests
```

Alcuni test del bridge leggono file di `cyberecho-server`, che manca in work3. Li ho eseguiti in una copia temporanea con quella cartella accanto.

### Emulatore (senza audio, volume 0, server finti sul Mac, modello Parakeet locale)

Lo stop con audio iniettato è vietato dall'app per scelta della 3062. Per vedere la chiusura vera ho usato una **variante di collaudo** che toglie solo quel controllo (una riga). Non è consegnata. Una prova per voce, tre voci sintetiche.

| Caso | 3062 | 3063 |
|---|---|---|
| «Alexa» + silenzio | muta per 10,03 s di ascolto (3/3) | riprende dopo 6,1-6,4 s (3/3) |
| «Alexa» + 3 s di rumore | non provato | riprende dopo 6,1-6,3 s (3/3) |
| «Alexa, stop» con pause 0 / 0,3 / 1 / 2 / 4 / 5 s | riconosciuto 8/10 (provate 0, 2, 4, 5 s) | timer chiuso 18/18 |
| «Alexa, spegni il timer» | non provato | **1/3** |
| TV, «che ore sono», «ferma la musica» | non provato | nessuna chiusura (9/9), suoneria tornata |
| «Non Alexa stop» | nessuna wake (2/2) | nessuna chiusura (3/3) |

- **I due «spegni il timer» falliti** sono errori di trascrizione: «say you see this?» e «Spaniel Teamberg». L'app ha ricevuto parole sbagliate; la suoneria è tornata, ma il comando è andato perso. Non ho aggiunto alias per inseguire questi testi.
- **APK consegnato:** installato in emulatore, nessun crash, diagnostica spenta di default. Con audio iniettato riconosce lo stop e, come previsto, non lo esegue.

## 4. Risposte A-F

**A. VAD fermo tra 0,35 e 0,50: confermato e corretto.**
- Riprodotto con sequenze sintetiche: la 3062 resta aperta fino a 10 s.
- Ora, se il silenzio è già iniziato, quei valori contano come silenzio (chiusura a 600 ms). Senza un valore sopra 0,50 il turno chiude dopo 1,2 s.
- Su 54 clip sintetiche con il VAD vero il tratto più lungo senza valori sopra 0,50, dentro il parlato, è 512 ms. Nessuna clip è stata tagliata prima.
- Nei log reali 11 turni su 84 hanno ascoltato più di 8 s. Non si può dire quanti dipendano da questo.

**B. Coda della wake word: contaminazione «xa stop» non riprodotta; trovato un altro difetto.**
- Con una pausa di almeno 300 ms, le trascrizioni con e senza coda sono identiche in 31 casi su 31.
- Difetto reale: dicendo «Alexa stop» d'un fiato, «stop» veniva scartato come coda e la 3062 aspettava altri 3,5 s.
- Ora coda e pre-roll sono letti subito, a parte, e contano solo se contengono la parola di attivazione e non segue altro parlato.
- Corretto anche un caso visto in emulatore: se «Alexa» è trascritta male («Алейпса stop»), si rilegge la sola domanda.
- Contaminazione dalla voce dell'Echo: non misurata.

**C. `forget()` e 3500 ms: confermato in test e corretto.**
- Quando la coda veniva scartata, pause di 4 s o più perdevano il comando.
- Con una suoneria la finestra è ora di 6 s e non riparte. Pause da 0,3 a 5 s accettate, nei test e in emulatore.
- I turni normali conservano i 3,5 s.

**D. Suoneria muta troppo a lungo: confermato e corretto.** Misurati 10,03 s di ascolto muto nella 3062, contro 6,1-6,4 s ora. La suoneria non segue più `voice.busy`, quindi non tace mentre il bridge elabora.

**E. Suoneria come riferimento AEC: possibile, ma sconsigliata. Nessuna variante inserita.**
- Le suonerie sono WAV mono a 22,05 kHz: si potrebbero riprodurre con AudioTrack e passare all'AEC.
- In simulazione (180 casi) le wake totali salgono solo da 80 a 88. Quelle del modello di casa sul segnale ripulito scendono, per esempio da 16 a 11 su 30.
- Servirebbero anche due sorgenti nello stesso riferimento (voce e suoneria) e un allineamento da tarare sull'Echo.
- È una simulazione: sul MT8163 non ho verificato nulla.

**F. wake2 e i 3 s: penalizza poco, corretto solo dove serve.**
- Log di 12,7 giorni: 2081 richieste inviate, 31 quasi-wake rifiutate per l'intervallo.
- Di queste, 21 entro 0,52 s (stessa parola) e 10 tra 1 e 2,9 s (possibili ripetizioni).
- L'intervallo scende a 1 s solo per le quasi-wake, anche fuori dalla suoneria. Per le wake dubbie resta 3 s. Richieste in più stimate: circa 0,5%.
- 187 risposte su 2081 (9%) sono arrivate oltre 1 s, soprattutto il 6-8 dicembre. Non corretto.

## 5. I 401 osservati

Sul bridge ce ne sono 4223 in 8 giorni, esattamente 2 ogni 5 minuti. Gli orari coincidono con il controllo di salute Docker e con `cyberecho-health.timer`. È una corrispondenza di orari: non ho letto lo script del secondo. Nessuno nei log di cucina-app. Non risultano venire dall'Echo. La diagnostica ora registra metodo e percorso dei 401 ricevuti dall'app.

## 6. Altri punti rivisti

- **Corretto:** nella 3062 «non Alexa stop» poteva fermare il timer.
- **Revisione indipendente:** 10 difetti segnalati nella prima stesura, tutti corretti prima della build. Non c'è stata una seconda revisione dopo le correzioni.
- **Lasciati com'erano:** sorgente microfono, guadagno, APM, e audio focus (la suoneria non lo chiede).
- **Thread audio:** a ogni wake copia circa 80 KB e chiude le connessioni. Succede solo in quel momento; non l'ho cambiato.
- **Dipendenza:** lo stop a voce richiede il server di trascrizione. Se è giù, resta il tocco sullo schermo.

## 7. Diagnostica

```
adb shell am start -n it.cyberzec.cybertick/.Provision --ez diag true    # accende
adb logcat -s CyberTickDiag CyberTickVoice App Ringer                     # legge
adb shell am start -n it.cyberzec.cybertick/.Provision --ez diag false   # spegne
```

- Spenta di default; la scelta resta dopo il riavvio. Verificato sull'APK consegnato: accensione, spegnimento, riavvio.
- Non salva audio né parole. Il thread audio mette solo in coda; scrive un thread separato.
- **Ogni secondo:** wake massima RAW e APM, livello microfono, rumore di fondo, frame più lento.
- **Per turno:** id, motivo della wake, inizio e fine parlato, distribuzione VAD, durata di ogni trascrizione.
- **Suoneria e rete:** motivo e durata di ogni muto, underrun AudioTrack, 401.
- **Sempre attivi, anche a diagnostica spenta:** motivo esatto di chiusura e silenzio accumulato (riga `endpoint:`), id di timer e sveglia, errori MediaPlayer, motivo dell'ultimo riavvio.
- Il testo fisso «speech ended ~600 ms before the endpoint» è stato tolto.

## 8. Non verificato

1. Tutto ciò che riguarda l'Echo vero: wake sopra la suoneria, eco, carico della CPU, voci reali.
2. Lo stop reale sull'APK consegnato: provato solo con la variante di collaudo.
3. Sveglie in emulatore: ho provato solo timer. Per le sveglie ci sono i test unitari.
4. Il riascolto dopo «Alexa» ripetuta: nessuna prova in emulatore.
5. Underrun ed errori MediaPlayer reali: le righe esistono, ma non li ho provocati.

Nessuna installazione sull'Echo, nessuna OTA, nessun merge, nessuna scrittura sull'hub, nessuna azione su luci o scene. HANDOFF non toccato, come richiesto.

## 9. Revisione 2 (3064/4064)

**Sono corretti gli 11 difetti di rev3 e i 7 di rev4. Dove manca un test proprio è scritto nella tabella. La 3064 non è stata avviata né in emulatore né sull'Echo.** La porta 5560 era occupata dal collaudo, quindi ho saltato la verifica come da istruzioni. I risultati in emulatore della sezione 3 valgono per la 3063, non per questa build.

### Consegna

| Cosa | Dove |
|---|---|
| APK arm64 4064 | `/private/tmp/claude-501/s/851022584792/scratchpad/apk-3064/app-arm64-v8a-release.apk` |
| APK v7a 3064 | `/private/tmp/claude-501/s/851022584792/scratchpad/apk-3064/app-armeabi-v7a-release.apk` |
| Diff dalla 3062 | `/private/tmp/claude-501/s/851022584792/scratchpad/diff-3064.diff` (23 file, 1588 righe) |
| Sorgenti | `/private/tmp/claude-501/s/851022584792/scratchpad/work4` |
| Testo della revisione | `/private/tmp/claude-501/s/851022584792/scratchpad/revisione-3063.md` |

- SHA-256 arm64: `173279da9cc5a25f3771ed69681da9eff9d1e8be03dd23c0ebdde09a042e476e`
- SHA-256 v7a: `307dedda836279db4edfc7c39985662c18a1396b6adcb969e35815f4efa03469`
- Certificato uguale alla 3062: `186a344991548d8bbaf10e9ec3498d162ed1723cddf98125dbcb6ef5c02db8e2`
- **`ehigpt-bridge/intents.py` va distribuito a parte sul bridge:** non è nell'APK. Non l'ho distribuito.
- Il diff applicato alla 3062 ricostruisce work4. work3 e apk-3063 sono intatti (verificato).

### Correzioni

| Difetto | Ora | Test |
|---|---|---|
| HIGH1 | Il tool `stop` del bridge chiude, sul Main, solo ciò che suonava all'apertura del turno. Lo stop globale in `Voice.kt` non c'è più. | `theStopToolSeesItsTurnsRing`, `theModelsStopGetsTheTurnsRing`, `whatBeganAfterTheWakeWordGoesOn` |
| HIGH2 | «Ferma il timer» non chiude la sveglia, e viceversa. Se ciò che nomini non suona, non si chiude nulla. «Stop» e «basta» chiudono tutto ciò che suonava alla wake. | `whatTheStopIsAbout`, `onlyWhatIsNamed`, `everythingThatRangTogether` |
| MED1 | `Ringer.stop()` azzera il limite del muto. | `theNextRingStartsItsOwnLimit` (verificato: senza la correzione fallisce) |
| MED2 | Limite separato mentre l'Echo parla: 120 s. La risposta più lunga nel log è 11,9 s (78 risposte). | `anAnswerIsNotCoveredByTheRing` |
| MED3 | Vedi «Stop senza Alexa nel testo» più sotto. | `withoutTheWakeWordOnlyAPlainStop`, `aWakeIsStrongOnItsOwn300Ms` |
| MED4 | Intervallo di 1 s anche per il ramo Ask. | valori: `aRefusedTryThatIsLostWaitsLess` |
| MED5 | Se una suoneria è attiva e interrompi l'Echo che parla, il turno riceve anche il pre-roll. | `overARingABargeInHasItsPreRoll` (la regola; il collegamento al microfono non è provato) |
| LOW1 negazioni | Un «non» prima di «Alexa», nella stessa frase, blocca lo stop: «non dire Alexa stop», «non ho detto Alexa, stop». | `explicitOnly`, anche nel bridge |
| LOW2 parola prima della wake | Nella coda contano solo le parole dopo «Alexa»: «basta, Alexa» non ferma. | `onlyTheWordsAfterTheWakeWord` |
| LOW3 | Un turno interrotto non può più scrivere `notAStop` né l'ultima trascrizione: il controllo del turno e la scrittura sono nello stesso blocco sincronizzato con l'inizio di un turno nuovo. | nessun test proprio: la race è dedotta dal codice, mai riprodotta |
| LOW4 | Un'unica lista di grafie di «Alexa» per tutte le regole dell'app; «Alessa» e «Alexi» da sole riaprono l'ascolto. | `everySpellingOfTheWakeWordCountsEverywhere` |

Due effetti collegati: se suonano più timer insieme, «stop» li chiude tutti. Se una sveglia parte dopo la wake, «stop» chiude il timer che suonava prima e lascia suonare la sveglia; nella 3063 non chiudeva nessuno dei due.

### Stop senza «Alexa» nel testo

Regola decisa dal team-lead, solo per turni nati sopra una suoneria. Riguarda gli stop semplici: «stop», «basta», «silenzio», «ferma», «fermati», «zitto».

| Wake | Cosa chiude |
|---|---|
| Forte: il modello di casa arriva a 0,97 (`SURE`, già esistente) nei 300 ms dopo lo scatto | timer e sveglie che suonavano |
| Debole | solo timer, mai sveglie |

- **Con «timer» o «sveglia» nel testo:** si chiude solo ciò che è nominato, con qualsiasi wake.
- **Limite di 3 parole:** ripetizioni e «Alexa» non contano. Tolte quelle, le forme accettate hanno già al massimo 3 parole.
- **Frasi più lunghe** («basta così», «e poi basta»): non fermano senza «Alexa» nel testo.

### Correzioni dalla revisione di rev4

Testo completo: `/private/tmp/claude-501/s/851022584792/scratchpad/revisione-3064.md`

| Punto | Ora | Test |
|---|---|---|
| HIGH1 | Wake forte ripristinata, con la regola qui sopra. | `withoutTheWakeWordOnlyAPlainStop` |
| MED2 | «Alexa, stop. Alexa, stop» e «stop stop stop stop» fermano. «Alexa» vale anche se compare solo nella rilettura della domanda. | `withoutTheWakeWordOnlyAPlainStop` |
| MED3 | Se dopo lo stop qualcosa suona ancora, il risultato non inizia con «stopped » e il bridge non dice «Ok.»: risponde il modello. | `noOkWhileSomethingRings`, `test_review_fixes.py` |
| MED4 | La negazione vale solo dentro la sua frase, e «non si ferma» non è una negazione. «Non lo so. Alexa, stop» ora ferma. | `explicitOnly`, `whatIsNotAboutTheRingKeepsIt` |
| MED5 | «Ferma il timer» mentre suona solo la sveglia va al bridge, che risponde, invece di finire in silenzio. | nessun test proprio: è nel turno, che richiede Android |
| LOW6 | «Ferma la sveglia ma lascia il timer» chiude solo la sveglia. Se non è chiaro quale, non chiude nulla. | `whatTheStopIsAbout` |
| LOW7 | Una sola lista di grafie di «Alexa» nel bridge, con «Alessia» e «Aleksa». | `test_every_spelling_of_the_wake_word` |

**Aggiunta legata a MED5:** anche il tool `stop` ora rifiuta l'audio iniettato. Altrimenti lo stop rifiutato in locale sarebbe passato dal bridge e avrebbe chiuso un timer vero durante un test.

### Rischi da conoscere

1. **Una wake falsa può ancora fermare una suoneria, sveglia compresa.** Serve una wake falsa forte seguita da un «basta!» semplice. Nelle prove sono forti 71 «Alexa» vere su 77, ma anche 31 wake false su 41. 27 di quelle 41 vengono da una frase scelta perché simile («Al lesso, basta!»); senza quella sono forti 4 su 14. Su 162 clip di parlato normale non c'è stata nessuna wake. Le voci sono sintetiche.
2. **Una sveglia può ignorare «Alexa, stop».** Succede se «Alexa» è trascritta male e la wake è debole (6 wake vere su 77 lo erano). La suoneria riprende: basta ripetere o dire «ferma la sveglia».
3. **Le frasi dipendono dalla punteggiatura della trascrizione.** Se il testo arriva senza punto («non lo so Alexa stop»), il «non» blocca ancora lo stop.
4. **Quando la suoneria continua, la risposta è del modello** ed è più lenta dell'«Ok.» locale.

**Come misurarlo sull'Echo:** la riga `timer: explicit=true` riporta `via=stop-bare` quando manca «Alexa» nel testo, con `strong=` e `stopped=`. Con la diagnostica accesa, gli stop accettati così escono anche come `stop-bare` in `CyberTickDiag`. Il log conta i casi, non dice se erano errori.

### Test

| Suite | 3063 | 3064 |
|---|---|---|
| voice | 100, 0 falliti, 1 saltato | 109, 0 falliti, 1 saltato |
| app | 135, 0 falliti | 139, 0 falliti |
| bridge | 227 superati | 228 superati |

### Non verificato

1. **La 3064 non è mai stata avviata**, né in emulatore né sull'Echo: la porta 5560 era in uso al collaudo a ogni controllo.
2. **Il turno completo:** i test coprono le regole con i testi del turno, non la pipeline Android. Vale per MED5, per la rilettura della domanda e per il collegamento tra modello di wake e `WakePeak`.
3. **Le risposte del modello** quando la suoneria continua: ho verificato solo che il bridge non dica «Ok.».
4. **Wake forte con il modello vecchio** (soglia 0,92): mai misurata.
5. **Queste ultime correzioni** non sono state rilette da un altro agente.
