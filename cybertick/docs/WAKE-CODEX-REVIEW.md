# CyberEcho: revisione indipendente del risveglio «Alexa»

Data: 22 novembre 2026. **Solo analisi e proposte**: nessuna modifica applicativa, build, installazione, deploy, registrazione o accesso a Echo, server e luci. Unico artefatto scritto: questo documento. Le verifiche esterne riguardano repository pubblici.

## Parere e cinque raccomandazioni

La catena attuale ha troppe occasioni per rifiutare una chiamata vera e manca un denominatore affidabile per misurare quante ne perde. La priorità non è aggiungere un terzo motore: è rendere corretti e verificabili audio, finestre temporali e decisione. Per questo hardware consiglierei un rilevatore locale microWakeWord adattato alla pronuncia italiana, audio calibrato e conferma sul server soltanto per i candidati ambigui; il percorso con AEC rimane necessario durante la riproduzione.

1. **Misurare le Alexa vere con etichette umane e contare ogni punto di perdita**, incluse quelle sotto 0,40/0,45, i veti sul livello, i cooldown e gli errori. I 70–90 near miss/giorno riportati nella richiesta sono candidati, non 70–90 chiamate vere perse.
2. **Correggere/verificare l'allineamento della clip prima di irrigidire il secondo stadio**: indice campione del candidato, contesto precedente e successivo, confronto con openWakeWord ufficiale e prove di traslazione temporale. Un punteggio zero non dimostra da solo una clip sbagliata.
3. **Superare il veto universale a −51 dBFS**, nell'app e nel bridge, con una decisione basata su parola, rumore locale e qualità del segnale; prima confrontarla in ombra. Aumentare il guadagno del rilevatore non cambia questi veti, che misurano il grezzo.
4. **Calibrare MIC/VOICE_RECOGNITION e +12/+18/+24 dB sul dispositivo reale**, poi verificare se sono disponibili microfoni indipendenti. Il +24 dB di Kiosk Satellite su athena è un precedente concreto, non una taratura trasferibile senza prove.
5. **Allenare un modello Alexa italiano e valutarlo su giornate indipendenti**, con sintetico italiano e registrazioni reali. Il verificatore logistico attuale resta un ponte; Parakeet è un recupero per casi incerti, non la verità per le etichette né un veto obbligatorio su ogni chiamata.

## 1. Base documentale e stato effettivamente verificato

Letti HANDOFF §12ap, §12aq, §12ar, §12av, §12az, §12bc, §12bd-app e §12bd-bridge, e i quattro documenti WAKEWORD-RESEARCH, ECHO-MIC-RESEARCH, STT-ANALYSIS-1116 e LATENCY-ANALYSIS-1116. Il codice voce è in **`cybertick-voice/voice/src/main/java/com/cybertick/voice/`**, libreria usata dall'app `cybertick/`: letti VoicePipeline.kt, audio/AudioIo.kt, audio/Dsp.kt, vad/SileroVad.kt, wake/MicroWakeWord.kt, wake/Wake2.kt e i collegamenti di configurazione; lato server wake2.py, wake2_train.py, handler `_wake2` di bridge.py e impostazioni compose.

Questo è un esame del checkout e delle misure storiche documentate. Non ho verificato che i binari oggi installati coincidano con questi sorgenti; un altro agente sta intervenendo e il presente rapporto non certifica il suo risultato.

Distinguere tre insiemi:

- La richiesta descrive quattro giorni di molti near miss, spesso a −52/−62 dBFS, e casi forti con secondo stadio quasi zero: sintomi da investigare, senza nuove etichette disponibili qui.
- §12bc conta 208 clip in circa 75 ore, con **9 positivi definiti da Parakeet**, picchi grezzi −31,8…−47,5 dBFS; non dimostra che tutte le clip più deboli siano rumore, né che tutte siano Alexa vere.
- §12bd-app dichiara come ultimo stato storico VOICE_RECOGNITION/+12 dB, `weak_gate=false`, `wake_check=false`. Le verifiche in ombra non chiudono i turni; il gate Weak non è attivo per default. Non attribuirgli perdite che non può produrre quando spento.

Il 9/9 recuperato con Parakeet non è una misura indipendente di recall: Parakeet ha anche scelto quelle nove etichette. Le chiamate sotto il primo stadio non entrano affatto in questo campione.

## 2. Revisione della catena e punti di perdita

### Cattura e doppio rilevatore

`AudioIo.Mic` registra mono PCM16 a 16 kHz, frame da 10 ms. Con APM usa VOICE_RECOGNITION oppure MIC secondo configurazione; senza APM ripiega su VOICE_COMMUNICATION e gli effetti Android disponibili. Il grezzo passato alla callback è **prima del nostro APM**, non necessariamente prima dell'HAL: mono non dimostra che arrivi un solo microfono fisico, e l'assenza di effetti Android espliciti non certifica un HAL senza elaborazione.

Il ramo APM sente AEC3, NS e AGC2; quello grezzo sente il guadagno con limitatore di `RawWake`. Entrambi sono **microWakeWord**, non due famiglie indipendenti: l'OR copre condizioni audio diverse, ma conserva errori correlati di pronuncia/modello. §12aq documenta il beneficio dell'OR nel banco e 5/5 attivazioni reali dal ramo grezzo; non lo eliminerei subito. NS forte e AGC possono sia aiutare nel rumore sia danneggiare l'attacco e gonfiare il fondo in silenzio. Separare il percorso idle da quello durante TTS è giustificato; eliminare AEC mentre parla farebbe peggiorare le interruzioni vocali.

**Perdita prima del server:** candidati sotto 0,40 non vengono registrati come near miss; quelli tra 0,40 e 0,45 sono registrati ma non inviati. Busy, speaker attivo, richiesta pendente e gap di 3 secondi possono impedire l'invio. La pausa interna mWW è di 100 inferenze, circa 3 s, e avanza quando il punteggio istantaneo scende sotto cutoff: non è sempre una semplice attesa di tre secondi a orologio.

**Ulteriore effetto nel codice:** `process()` e `holdOff()` entrano in cooldown **prima** di `wakeVerdict()`. Anche una rilevazione poi scartata per livello Quiet può quindi rendere indisponibili entrambi i rilevatori per una chiamata vera immediatamente successiva. Separare il debounce dello stesso evento dall'inibizione di nuove parole; provarlo con rumore che supera soglia seguito da Alexa dopo 0,5/1/2 s. Non togliere indiscriminatamente l'antiripetizione.

### Veto assoluto sul livello: il problema più diretto

Nell'app `wakeVerdict()` rifiuta una wake in quiete sotto `MIN_WORD_PEAK_DB=-51`; misura il massimo grezzo dell'ultimo secondo. Nel bridge `word_peak_db()` misura gli ultimi 1,15 s e `_wake2` non esegue né modelli né STT se sotto `MIN_PEAK=-51`.

La soglia nacque da una separazione fra otto positivi e due falsi (§12az), con circa 3,5 dB fra il positivo più debole e il cutoff. Distanza, direzione, tono, sorgente o stanza possono consumare quel margine. Una Alexa reale a −55 dBFS con fondo −80 può essere discriminabile: la sua bassa ampiezza non basta per dichiararla rumore.

**Il veto è indipendente dal +12/+24 dB:** `rawRing` e misure di livello conservano il segnale non amplificato. Aumentare `raw_gain_db` può far superare la soglia al primo modello, ma la stessa parola resta sotto −51 e viene scartata. Occorre trattare insieme politica del livello e calibrazione, senza confondere i due problemi.

Il campo server `p2=0` per una clip Quiet significa **modello non eseguito**, non «oWW ha dato zero». Separare nei log `not_scored_quiet`, `model_reject`, `stt_no`, `timeout`, `busy` e `cooldown`. Inoltre un picco di pentola può far passare il gate senza essere una parola: il massimo campione non è una misura robusta del parlato.

### Clip e modello inglese: due spiegazioni concorrenti

`askWake2()` fotografa gli ultimi 2,5 s **al momento dell'invio**, non una clip ancorata al campione del massimo. `logWake()` segue il massimo e chiude il candidato quando cala o dopo 300 ms; `sendCheck()` per le wake dirette aspetta invece 300 ms. Non è garantita la stessa posizione della parola per tutti i percorsi. Il gate osserva solo la coda 1,15 s; Parakeet soltanto gli ultimi 1,6 s, perciò entrambi possono perdere una parola comunque presente nella clip completa.

`wake2._embed()` lavora a blocchi da 80 ms con contesto mel e finestre di 16 embedding; non è un semplice classificatore di qualsiasi ritaglio. Una parola troppo vicina al bordo, padding, warm-up, fase dei blocchi o un impulso precedente possono cambiare il risultato. La normalizzazione di picco sull'intera clip può essere dominata da un rumore precedente e lasciare debole proprio Alexa. Aumentare soltanto la durata non garantisce un miglioramento.

**Non considero dimostrato un bug di allineamento.** §12ar riferisce parità con il pacchetto oWW su 30 clip, ma anche «Alexa» italiane sintetiche pulite quasi a zero; §12bc riporta positivi reali da 0,005 a 0,994. Il disadattamento alla pronuncia è quindi già documentato. La parità storica non copre tutti i bordi e percorsi attuali.

Prova discriminante da far eseguire all'agente implementatore: stesso PCM positivo, stessa ampiezza, spostare la parola in passi di 80 ms nella clip, con contesto sufficiente ai due lati; confrontare `_embed()` e streaming ufficiale con identici modelli, guadagno e padding. Annotare l'istante umano della parola e quello della finestra massima. Se entrambe le implementazioni falliscono su tutti gli offset è più probabile il modello; se divergono è il frontend; se recupera cambiando contesto è il ritaglio. Fare anche la prova con un colpo più forte prima della parola. Il livello forte da solo non risolve né pronuncia né contesto.

### Verificatore logistico e Parakeet

`scores()` accetta oWW sopra soglia **oppure** il verificatore personale; soltanto dopo entrambi i no chiede Parakeet. È dunque un classificatore alternativo in OR, non il filtro restrittivo applicato al punteggio base della ricetta upstream.

Criticità del verificatore:

- 9 positivi contro **1536 caratteristiche** (16×96); L2 aiuta, ma non dà robustezza fuori distribuzione. Un output 0,8 non equivale a una probabilità calibrata dell'80%, anche per la pesatura delle classi.
- `window(e,s)` seleziona **solo l'argmax del classificatore inglese**. Se quello preferisce una finestra sbagliata, il verificatore personale non può esaminare quella giusta. È una dipendenza progettuale certa; che abbia causato i casi segnalati resta da misurare.
- Leave-one-positive-out e fold casuali dei negativi possono tenere sessioni simili fra training e test; anche L2 è stata scelta sugli stessi controlli. Lo split per giorno disponibile è migliore, ma minuscolo. Il training finale sugli stessi nove e poi il 9/9 su quei nove sono in-sample.
- Etichette automatiche da Parakeet incorporano le sue omissioni; una Alexa trascritta «Alex», non trascritta o fuori dal tail può diventare un negativo di training. Default dello script: questo rischio è reale.

Miglioramento transitorio: etichette umane e valutazione per evento su finestre vicine al candidato temporale, oppure più finestre plausibili. Allenamento e test devono replicare la medesima selezione; prendere il massimo su più finestre aumenta anche i falsi e richiede una nuova taratura. Non basta sostituire argmax con max senza rivalutare tutto.

`said_alexa()` normalizza la coda e richiede esattamente `\balexa\b`; assenza, errore, timeout e altra trascrizione diventano tutti False. È un recupero utile, con costo storico di circa 0,4–0,5 s di STT, ma non un test infallibile della parola. Non allargherei alla cieca a «Alessia»: è anche un nome italiano reale, già presente fra i negativi difficili. Misurare separatamente «Alex/Alexia/Aleksa/Alessia» prima di consentire varianti, mantenendo evidenza acustica e contesto del candidato.

**Configurazione da non confondere:** wake2.py ha default oWW **0,2**, compose ha **0,8**; MIN_PEAK è −51 salvo override. Il comportamento effettivo va registrato con versione del modello/verificatore, hash build e valori risolti, non dedotto dal solo file Python.

### Dopo il sì: risveglio corretto ma comando perso

§12bc aveva trovato chiusure immediate causate da coda di Alexa + silenzio rigiocati al VAD. §12bd-app ha corretto molti di questi casi: non proporre la stessa correzione come ancora assente. Restano l'assenza di un vero pre-roll per il primo stadio e l'euristica che scarta corse iniziali sotto 608 ms in certe condizioni del secondo stadio: può perdere «stop» o un comando breve. La richiesta «Alexa che ore sono» con «che» perso è già documentata.

Silero attuale è soprattutto **endpointing dopo l'attivazione**, non VAD continuo a monte del wake. Aggiungere un veto VAD stretto prima del KWS può perdere ancora voce lontana, bisbigli e consonanti iniziali. Le correzioni del router (§12bd-bridge) e la frase d'attesa migliorano risposta/tempi percepiti, ma non recuperano una wake rifiutata. `out:words` non è una verità sufficiente: anche la TV produce parole; vuoto non prova un falso risveglio.

## 3. Architettura raccomandata

```text
AudioRecord: sorgente/canali misurati, timeline unica a campioni
  ├─ grezzo in anello + statistiche del rumore prima del guadagno
  ├─ frontend wake calibrato → microWakeWord Alexa italiano
  │    ├─ evidenza alta: risveglio locale
  │    └─ evidenza ambigua: clip ancorata → classificatore italiano server
  │                              └─ zona ancora incerta: Parakeet
  └─ AEC con riferimento riproduzione → VAD/endpoint → STT comando
       └─ durante TTS: wake su audio con eco cancellato
```

**Transizione minima:** conservare inizialmente OR APM/grezzo e buffer esistenti, correggere tracciamento e valutare nuove decisioni in ombra. Ridurre a un ramo idle soltanto quando l'ablazione su nuove registrazioni mostra che non si perdono le voci prima recuperate dall'APM. Non aggiungere streaming continuo verso server o una terza libreria Android per tentativi.

**Frontend:** confrontare sorgente e guadagno con frasi ripetute a distanze/orientamenti identici. Come intervallo iniziale sperimentale, voce circa −30…−20 dBFS RMS dopo il guadagno, con margine sui picchi e limitatore; non confondere RMS di parola con il massimo campione attualmente chiamato `word_peak`. Provare +12/+18/+24 dB fissi, poi eventualmente un livellatore lento e limitato che non insegua il silenzio. Gain invariato durante la parola, clipping contato anche **dopo** il gain/limitatore, non soltanto nel grezzo. Il guadagno digitale non migliora il rapporto voce/rumore.

Kiosk Satellite applica una base **+24 dB ad athena** e impone il percorso raw nelle proprie immagini Echo, con NS disattivato; il codice attuale specifica guadagno dopo cancellazione eco. È evidenza sullo stesso hardware, non prova di recall per la nostra voce. La sua documentazione generale ha un default diverso per altri dispositivi: non estrapolarlo alla build Echo. [Sorgente EchoImageSettings](https://github.com/jxlarrea/kiosk-satellite/blob/main/app/lib/managers/settings/echo_image_settings.dart), [note release](https://github.com/jxlarrea/kiosk-satellite/releases).

Il banco locale di §12bd-app aveva invece vere 3/3/3 e false 0/1/4 a +12/+18/+24: è una ragione concreta per **non imporre +24 in produzione** prima di misurare il nuovo gate e negativi reali. MIC è una candidatura, non una promessa: Android descrive VOICE_RECOGNITION come sorgente per riconoscimento e UNPROCESSED come dipendente dal supporto; MIC non certifica da sola un percorso non elaborato. [API Android AudioSource](https://developer.android.com/reference/android/media/MediaRecorder.AudioSource).

**Livello adattivo:** stimare il fondo con energia robusta a frame su secondi recenti non vocali, congelando l'aggiornamento durante candidato, parlato e riproduzione. Confrontare energia della parola nella stessa banda/unità con fondo vicino; non sottrarre picco della parola e percentile RMS chiamando il risultato SNR. Usare questo dato per decidere quanto verificare, non come nuovo veto universale. VAD permissivo con pre-roll può dare evidenza aggiuntiva; non fermare il flusso/state del KWS nelle pause. Scartare soltanto audio invalido/digitalmente nullo a monte; un candidato debole ma con evidenza di parola deve poter raggiungere il modello.

Le soglie KWS vanno scelte dalla curva recall/falsi per ora, con impostazioni separate idle/playback solo se i dati lo giustificano. Nessuna formula «più rumore = soglia più alta» automatica: rischia di togliere recall proprio quando serve. Se servono due regimi, tararli offline e limitarne l'adattamento; registrare sempre soglia e condizione.

**Tempi e domanda:** identificatore evento e indice campione, snapshot immutabile del segmento che include la parola completa e contesto richiesto dal modello. Partire dall'anello 2,5 s esistente, provando 0,3–0,5 s di contesto dopo la parola; adattare durata/ancoraggio in base al replay. Non ridurre 300→150 ms alla cieca: risparmia attesa, ma può sottrarre contesto al secondo stadio. Tenere in parallelo audio del comando e pre-roll, separando il confine parola/comando dal semplice «run VAD corto». Non resettare/consumare l'endpoint con il silenzio registrato prima dell'apertura. Obiettivo: niente parole perse né con pausa né tutto di fila.

**Conferma:** modello server addestrato per Alexa italiana, poche decisioni documentate (alta/incerta/no) e log delle cause. Verifica tardiva delle wake forti dapprima in ombra; non chiudere un turno per un no di un verificatore non validato. Timeout del candidato ambiguo può restare no per evitare falsi, ma va contato come perdita di disponibilità e mantenuto il tocco per parlare. Il percorso forte resta locale. Dopo calibrazione puntare a invio/risposta entro budget misurato, senza aumentare ciecamente il secondo di attesa attuale.

## 4. Microfoni e modello personale: dove investire

Athena possiede quattro ingressi su TLV320ADC5140; TECHO5 documenta capture a quattro canali/96 kHz e riferimento stereo separato. Questo non dimostra che AudioRecord li esponga tutti né come l'HAL li combini. Primo esperimento: controllare canali disponibili, livelli, correlazione, polarità e indipendenza; stereo duplicato non aggiunge informazione. [Implementazione TECHO5 athena](https://github.com/HuskerMinion/techo5/blob/main/echod/internal/hardware/mic/athena.go).

Con microfoni realmente indipendenti: confronto miglior canale, media e solo dopo delay-and-sum. La media migliora rumore non correlato se la voce si somma coerentemente; ritardi/polarità o rumore direzionale possono peggiorarla. Il limite teorico di quattro canali ideali è +6 dB di SNR rispetto a uno, non un guadagno garantito nella cucina. Beamforming richiede geometria e calibrazione. Accesso ALSA/shim/root è un progetto separato: non lo renderei prerequisito per recuperare le wake già udibili.

FrankenASP sullo stesso modello riporta con musica stereo 22/60 contro 54/60 rilevamenti, cambiando frontend: suggerisce margine nell'elaborazione. Non isola beamforming, non replica il nostro Android, usa voci/test controllati e soglie effettive diverse; non promette lo stesso incremento qui. È un riferimento sperimentale, non una proposta di migrare ROM o integrare subito blob Amazon. [Rapporto acustico dell'autore](https://github.com/dmit2k/frankenasp-v3/blob/main/docs/athena-acoustic-comparison-20261025.md).

**Scelta modello:** preferire microWakeWord italiano sul dispositivo, perché runtime, frontend e integrazione sono già presenti; confrontare in parallelo un piccolo classificatore openWakeWord italiano sul server riusando gli embedding. Nessun presupposto che il pretraining inglese diventi multilingue cambiando nome: serve verifica reale. oWW dichiara i modelli preaddestrati orientati all'inglese e offre addestramento sintetico; microWakeWord offre training ma avverte che un modello buono richiede sperimentazione. [openWakeWord README](https://github.com/dscripka/openWakeWord), [microWakeWord README](https://github.com/OHF-Voice/micro-wake-word).

Dataset iniziale proposto, non soglia minima garantita: **100–200 Alexa reali del parlante**, distribuite su almeno tre sessioni/giorni, da 0,5/1,5/3 m, frontale/laterale, volume normale/piano, con e senza cappa/TV; aggiungere altri parlanti di casa se devono essere supportati. Registrare sia parola sola con pausa sia parola+comando («stop», «timer», «che ore sono»). Generare qualche migliaio di positivi con più voci TTS italiane controllando che pronuncino davvero la parola; aggiungere riverbero, distanze, rumore reale e livelli coerenti col frontend, senza usare tutte le combinazioni come se fossero esempi indipendenti.

Negativi: conversazioni italiane, TV, musica, acqua/cappa/pentole, TTS dell'Echo e parole vicine (Alessia, Alessandra, Alex, «a lei sa»), con etichette coerenti con la parola voluta. Raccogliere negativi difficili dai candidati reali; includere anche ore senza candidato. Sintetico e augmentazioni della stessa voce/frase/sessione rimangono nello stesso split. Nessun addestramento automatico dai no di Parakeet.

Il verificatore upstream è pensato soprattutto per ridurre attivazioni indesiderate su voci/ambienti noti e non è autenticazione del parlante. Questo supporta l'uso transitorio, non una promessa di riconoscere solo il proprietario. [Documentazione custom verifier](https://github.com/dscripka/openWakeWord/blob/main/docs/custom_verifier_models.md).

## 5. Piano eseguibile dall'agente responsabile

Stime di lavoro umano per una persona, esclusi attese di raccolta e training; proposte, nulla eseguito in questa revisione.

| Passo | Lavoro e stima | Rischio / prova che decide |
|---|---|---|
| 0 — Baseline | 2–4 ore: manifest di versioni/hash, parametri effettivi, schema delle cause; definire e annotare una sessione di chiamate vere | Bias da clip già selezionate: includere le chiamate senza alcun evento |
| 1 — Timeline | 0,5–1 giorno: ID evento/indice campione, ancoraggio clip, replay a offset, parità oWW e conservazione comando | Peggiorare contesto/attacco: prove su tutti i percorsi, ring che attraversa lo zero, parola ai bordi, comando corto e pausa 0–6 s |
| 2 — Livello | 0,5–1 giorno: nuovo criterio energia/fondo in ombra; separare veti, inferenze e cooldown | Più falsi: non togliere il −51 su entrambi i lati senza un confronto completo di decisione |
| 3 — Frontend | 0,5–1 giorno tecnico + 2–3 giorni raccolta: MIC vs recognition, +12/+18/+24, APM vs grezzo | Confronto confuso se cambia tutto: prima sorgente a gain fisso, poi gain sulla stessa sorgente; replay e sessioni ripetute equivalenti |
| 4 — Modello italiano | 2–4 giorni di lavoro + 1–3 giorni di calcolo/iterazioni: dataset, training mWW e candidato oWW server, split per giorno e scelta sul validation | Overfit/accento/nuove voci: test finale congelato, non usato per soglie o L2 |
| 5 — Campo | 1–2 ore setup + almeno 72 ore e 200 chiamate vere annotate | Andare in produzione solo dopo replay e confronto in ombra; ripristino della precedente configurazione e modello disponibile |
| 6 — Array, se serve | 0,5 giorno per disponibilità/canali; 3–7+ giorni se occorre accesso nativo e beamforming | HAL, sincronizzazione, incompatibilità e kernel: progetto separato solo se rumore/direzione restano il limite |

Primo risultato utile atteso: **1–3 giorni di lavoro** per attribuire perdite e correggere il percorso temporale/livello, non una garanzia di recall. Una valutazione credibile del modello richiede circa **1–2 settimane di calendario**, anche se il training è breve. Non iniziare array o sostituzione del motore se i primi passi raggiungono gli obiettivi.

### Misure e criteri di accettazione

- **Recall wake per evento** = chiamate intenzionali che aprono l'ascolto / tutte le chiamate intenzionali annotate, comprese quelle senza near miss. Una ripetizione è un'altra prova e va anche misurata come fallimento al primo tentativo; niente credito multiplo da finestre sovrapposte.
- **Recall del comando completo** = richieste con tutte le parole del comando preservate / richieste intenzionali; misurare a parte risveglio riuscito ma domanda tagliata/STT vuoto. Per l'esperienza «sorda» questa misura conta quanto il trillo.
- **Falsi/ora** = attivazioni non intenzionali / ore reali di ascolto. Separare trilli/pannelli, risposte parlate e azioni, idle e playback. Non dividere falsi per numero di near miss e non chiamare 0/197 candidati una garanzia di 0 falsi/ora.
- **Latenza**: fine parola→invio, invio→verdetto, fine parola→trillo, fine comando→prima risposta, con p50/p95 per percorso. Il limite app di 1 s parte dall'invio: omette l'attesa di chiusura near miss. Non sommare soltanto mediane per stimare il p95 end-to-end.
- **Perdite per stadio**, sullo stesso denominatore umano: nessun candidato, basso score, veto livello, cooldown, busy/gap/pending, clip incompleta, modello no, STT no, timeout, comando perso. Anche CPU, frame persi, durata inferenza, clipping e temperatura vanno osservati sul dispositivo quando si cambia frontend.

Obiettivi iniziali proposti da concordare sul campo: almeno **95% recall al primo tentativo** con voce normale nelle posizioni d'uso, almeno **90%** negli scenari difficili dichiarati (cappa/TV/distanza), **≤0,1 falsi risvegli/ora**, **≤0,02 risposte spontanee/ora**; zero azioni indesiderate nel test. Per il trillo, obiettivo p95 ≤0,5 s locale e ≤1,2 s con conferma, da misurare e non promesso dai dati storici. Non valutare il risultato soltanto con una media aggregata che nasconde la cucina rumorosa.

Minimo pratico: 200 chiamate umane distribuite e almeno 72 ore di fondo rappresentativo; estendere a una settimana per TV, cucina e orari diversi. Con zero falsi in 72 ore il limite superiore unilaterale al 95% è circa **3/72=0,042/h**: non basta per attestare ≤0,02/h (servono circa 150 ore senza eventi). Per la recall riportare numeratore/denominatore e intervallo binomiale: 190/200 è una stima del 95%, non prova che il vero valore minimo sia 95%. Sessioni correlate riducono ulteriormente la forza statistica.

Prima test offline con output di comandi disabilitato, poi shadow e infine attivazione controllata da chi gestisce l'impianto. Etichettatura umana in locale e conservazione limitata secondo le regole di cattura esistenti; nessuna necessità di mandare registrazioni personali a servizi TTS o training esterni. Separare nettamente iniezioni (`inj`) da prove acustiche reali: l'iniezione bypassa microfoni, stanza e parte del DSP, quindi non certifica MIC, array o distanza.

## 6. Confini dell'implementazione proposta

Per l'agente che corregge: i punti connessi sono VoicePipeline (`logWake`, `askWake2`, `sendCheck`, `wakeVerdict`, cooldown e replay), RawWake, AudioIo e Api/config del dispositivo; lato bridge `_wake2`, wake2.py, wake2_train.py, whitelist/log capture e compose; test RawWakeTest, WakeWordTest, Wake2Test, EndpointTest, VoicePipelineTest e test_wake2.py. Modelli e relativi manifest/hash devono essere versionati insieme alle soglie. Se si cambia metadata della clip, aggiornare entrambi i lati mantenendo compatibilità con gli APK precedenti. Nessun bisogno di toccare intent, luci o router per migliorare la wake.

In questa revisione non ho eseguito benchmark, test applicativi o ascolto umano, né controllato la salute del dispositivo. I riferimenti pubblici sono esempi verificabili, non risultati ottenuti su CyberEcho; non è ancora possibile quantificare quante delle clip deboli siano Alexa vere. Il rischio dominante di un intervento frettoloso è alternare sordità e falsi risvegli cambiando soglie su etichette automatiche e pochi esempi.
