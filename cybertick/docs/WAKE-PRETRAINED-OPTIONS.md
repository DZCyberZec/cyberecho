# Modelli «Alexa» già pronti o dataset per italiani: cosa esiste online (22 nov 2026)

Solo ricerca online e letture, nessun file del progetto toccato tranne questo e una riga in fondo a HANDOFF.md. Nessun accesso all'Echo, a cyberhub, a luci o scene; nessun audio registrato o riprodotto. Ho scaricato in `/tmp` solo metadati pubblici (elenchi di file, CSV di MSWC italiano, `alexa.json`) per verificare i fatti; nessun modello è stato installato o provato.

Contesto: oggi usiamo `alexa.tflite` microWakeWord v2 (ESPHome, addestrato con voci sintetiche inglesi), HANDOFF §12ap e `WAKE-FABLE-REVIEW.md`. Nel review 4 «Alexa» vere su 14 stanno a 0,12-0,44 sul grezzo anche con voce forte.

## 1. Risposta breve

- **Un modello «Alexa» già addestrato su voci italiane non esiste online** (cercato in: ESPHome, collezione fwartner, collezione Tater con 979+151+117 modelli, openWakeWord, Porcupine, forum HA). Tutti gli «alexa» pubblici sono inglesi sintetici; quello di ESPHome e quello della collezione Tater (`microWakeWords/alexa.tflite`) sono **lo stesso file** (stesso SHA1, 55 856 byte).
- **Dataset con «Alexa» detta da italiani veri: sì, uno, ed è la scoperta utile (§6.2).** ITALIC contiene **107 registrazioni con «alexa» di 39 parlanti italiani** (101 con «alexa» in testa alla frase, 6 in coda). Verificato sui metadati: MASSIVE it-IT ha 107 frasi con «alexa», ITALIC le ha lette tutte. Invece **MSWC italiano: 0 clip «alexa»** (contate, 28 MB di CSV) e **Common Voice italiano 19.0: solo 4 clip validate** (§7).
- **La strada reale**: addestrarne uno nostro **senza registrare 60-80 clip a testa**, con voci TTS italiane + le **107 «Alexa» di ITALIC** + 15-20 registrazioni vere + i negativi di cucina che abbiamo già. Esiste un addestratore pronto che gira su Mac Apple Silicon (il vostro è un M5, 25,8 GB RAM, 154 GB liberi) e supporta l'italiano.
- **Porcupine** è tecnicamente il candidato migliore (italiano, Android, 32 bit) ma il piano gratuito risulta **chiuso il 30 giugno 2026** (da verificare in 5 minuti nella Console).

## 2. Modelli e motori pronti: tabella

| Opzione | Formato | Android 32 bit | «Alexa» utilizzabile da italiani? | Note e fonte |
|---|---|---|---|---|
| **ESPHome micro-wake-word-models** | tflite streaming (mWW v2) | sì (è il nostro) | no, inglese sintetico | [repo](https://github.com/esphome/micro-wake-word-models): alexa, hey_jarvis, hey_mycroft, okay_nabu, vad, esperimenti |
| **Collezione Tater (microWakeWords retired + Tater-Wake-Words)** | mWW tflite, in V7+ anche openWakeWord onnx e NanoWakeWord | sì per mWW | no: **tutti** `trained_languages: ["en"]` (979 mWW, 151 oWW, 117 nano). Varianti «alexa»: `alexa` V1/V7, `hey_alexa`, `alexandra`, `hey_ah_lex_ah`, `ah_lehks_sah` (spelling fonetici), `lexa_fr`. Cutoff 0,97 | [Tater-Wake-Words](https://github.com/TaterTotterson/Tater-Wake-Words) (catalogo `wake_word_manifest.json`), [microWakeWords](https://github.com/TaterTotterson/microWakeWords) (ritirato). Provabili offline in mezz'ora, ma stesso metodo dell'ESPHome: aspettarsi poco |
| **fwartner/home-assistant-wakewords-collection** | openWakeWord onnx + tflite | onnx richiede onnxruntime | no: cartelle en, dk, fi, ru, zh; **nessun «alexa», nessun italiano**; MIT | [repo](https://github.com/fwartner/home-assistant-wakewords-collection) |
| **openWakeWord (dscripka)** | onnx + tflite | onnx/tflite sì (costo CPU ~7x mWW secondo TECHO5, nei nostri appunti) | `alexa_v0.1` inglese, già confrontato con Porcupine dall'autore | [repo](https://github.com/dscripka/openWakeWord), Apache-2.0. Il «custom verifier» (≥3 positivi per parlante) è il modo ufficiale di adattare a una voce |
| **Picovoice Porcupine** | `.ppn` + `porcupine_params_it.pv` | **sì**: `lib/android/armeabi-v7a/libpv_porcupine.so` nel repo | `alexa_android.ppn` (inglese) esiste; italiani integrati solo **cameriere, espresso, porcospino, silenzio bruno** (+ `ciao computer` su Cortex-M). «Alexa» italiana = parola personalizzata dalla Console, in secondi | [repo Apache-2.0](https://github.com/Picovoice/porcupine); lingue: en, fr, de, it, ja, ko, zh, pt, es. Dichiara 97%+ di rilevamento con <1 falso/10 h. **Piano gratuito: vedi §2.1** |
| **Voicute onnx-wakeword** | onnx ~100 KB | runtime Linux/Android/Web | lingue dichiarate: cinese, inglese, giapponese, francese, tedesco (un post aggiunge spagnolo, hindi); **italiano non citato**. Modello su misura 4,9 USD, addestrato su voce sintetica, ~90-93% di richiamo sintetico, nessun dato sui falsi | [runtime Apache-2.0](https://github.com/voicute/onnx-wakeword), [forum](https://community.home-assistant.io/t/custom-non-english-wake-words-for-home-assistant-93-recall-fully-offline-onnx-100-kb/1021320), [Wyoming](https://community.home-assistant.io/t/multilingual-offline-wake-words-for-home-assistant-via-wyoming/1021719). Servizio commerciale, da evitare come dipendenza |
| **openwakeword.com / microwakeword.com** | oWW / mWW | come sopra | siti di addestramento online con libreria pubblica (login Google/GitHub), «non curata, gli accenti influenzano»; lingue e licenza non dichiarati (pagine non leggibili senza JS) | [thread](https://community.home-assistant.io/t/free-multilingual-wake-word-library-for-home-assistant-openwakeword-microwakeword/1016418) |
| **livekit-wakeword** | onnx (7 MB) e tflite int8 «micro» (451 KB) | onnx sì; runtime Android/Kotlin **non fornito** (Python, Rust, Swift, JS, ESP32) | no modello pronto; si addestra con `--language it` (esempi es, de, vi, ja; italiano non elencato ma «qualsiasi lingua»). Nel loro test il micro ha richiamo 78% a 0,5 falsi/h | [repo Apache-2.0](https://github.com/livekit/livekit-wakeword), [blog](https://livekit.com/blog/livekit-wakeword). Numeri dichiarati dal fornitore |
| **nanowakeword** | onnx/tflite, CNN/GRU | onnx sì | strumento di addestramento, lingue non chiare | [repo Apache-2.0](https://github.com/arcosoph/nanowakeword), [PyPI](https://pypi.org/project/nanowakeword/) |
| **DaVoice** | modelli forniti a richiesta | Android (React Native / Expo) | «50+ lingue» (non verificato); modello custom **via email a info@davoice.io**, non self-service; gratuito solo non commerciale (fonte terza) | [README](https://unpkg.com/react-native-wakeword@1.1.118/README.md), [directory](https://www.voiceaispace.com/tool/davoice) |
| **Sensory TrulyHandsfree** | proprietario | n.d. | commerciale, licenza per dispositivo; non ho verificato prezzi né l'italiano | non valutato a fondo: fuori budget probabile |
| **Snowboy** | `.pmdl/.umdl` | - | no: ultimo push 2021, servizio di addestramento chiuso | [repo](https://github.com/Kitt-AI/snowboy) |
| **Mycroft Precise** | TF1/tflite | - | no modelli italiani; ultimo push nov 2023, Mycroft chiusa | [repo Apache-2.0](https://github.com/MycroftAI/mycroft-precise) |
| **Rhasspy Raven** | template (3 registrazioni, DTW) | - | archiviato (nov 2023), qualità bassa, niente modelli | [repo MIT](https://github.com/rhasspy/rhasspy-wake-raven) |

Altro trovato: un utente italiano ha chiesto un modello «Alfred» in italiano e **nessuno ha risposto con un modello** ([thread](https://community.home-assistant.io/t/request-alfred-wake-word-model-for-italian-tflite/1010106)); nello stesso thread dice che il modello addestrato dalla guida TensorFlow con voce inglese riconosceva male la sua pronuncia italiana. Conferma l'ipotesi della pronuncia, ma è un solo caso.

### 2.1 Porcupine: il punto critico è la chiave, non la tecnica

- Il repo Apache-2.0 contiene i modelli italiani e il `.so` armeabi-v7a, ma **il motore funziona solo con una AccessKey** della Console.
- Un utente del forum HA riporta che Picovoice gli ha scritto che il **Free Tier termina il 30 giugno 2026**, che le AccessKey gratuite saranno disattivate e che «non è previsto un piano non commerciale» ([post del 4 giu 2026](https://community.home-assistant.io/t/fyi-picovoice-confirmed-free-tier-accesskeys-will-stop-working-after-june-30-2026/1012744), [thread alternative](https://community.home-assistant.io/t/porcupine-free-tier-shutdown-alternatives-for-home-assistant-voice-users/1012382)). È di seconda mano: non ho trovato un annuncio ufficiale.
- Segnale contrario: la [pagina prezzi](https://picovoice.ai/pricing) indicizzata mostra ancora un piano da 0 USD «per sempre» (limiti per motore, tre utenti attivi al mese nel lancio del 2021, [hackster](https://www.hackster.io/news/picovoice-launches-completely-free-usage-tier-for-offline-voice-recognition-for-up-to-three-users-e1eafbc97bb0)); le pagine sono renderizzate in JavaScript e non ho potuto leggerle. Un riepilogo terzo del 11 nov 2026 cita solo il piano Foundation a 6 000 USD/anno ([activepieces](https://www.activepieces.com/blog/picovoice-pricing-2026-free-foundation-enterprise)).
- Anche se la chiave funzionasse: licenza «non commerciale/personale», la chiave si convalida online, e un servizio che chiude i piani gratuiti è una dipendenza fragile per un prodotto che si vuole riusare/brandizzare (promemoria «piattaforma riusabile»).
- **Verifica da 5 minuti per l'utente** (non fatta da me): aprire la Console Picovoice, vedere se si può ancora creare una AccessKey gratuita e addestrare «Alexa» con lingua Italiano per Android (armeabi-v7a).

## 3. Dataset e strumenti per addestrarne uno nostro

### Positivi (voci italiane sintetiche)

| Fonte | Voci italiane | Licenza | Note |
|---|---|---|---|
| [Piper](https://huggingface.co/rhasspy/piper-voices/tree/main/it/it_IT) | `paola`, `riccardo`, `serena` (3 voci) | libera | Poche voci. Attenzione: il `piper-sample-generator` ufficiale di openWakeWord/mWW usa un modello multi-voce **inglese** (`en_US-libritts_r-medium.pt`, decine di voci); per l'italiano non c'è un equivalente multi-voce |
| Kokoro-82M ([voci](https://huggingface.co/hexgrad/Kokoro-82M/tree/main/voices)) | `if_sara`, `im_nicola` | Apache-2.0 | Solo 2 voci, ma velocità e prosodia variabili |
| Qwen3-TTS, OmniVoice, MOSS-TTS-Nano | italiano supportato da Qwen3-TTS (18 750 condizioni di voce prima che si ripetano), OmniVoice «centinaia di lingue» | vedi repo | Usati dall'addestratore Tater, §4 |
| Edge TTS it-IT (Elsa, Isabella, Diego, da verificare le multilingua) | poche voci, accento nativo | servizio Microsoft non ufficiale, uso personale | Usato da [openwakeword-train](https://github.com/kinder85/openwakeword-train) (validato solo per il francese) |
| XTTS-v2 | italiano, clonazione di voce | CPML, solo non commerciale | Utile per clonare le voci di casa **se l'utente lo accetta**; non l'ho valutato oltre |

Mancano modelli TTS che pronuncino «Alexa» con vera cadenza italiana /aˈlɛksa/ e accento regionale: si compensa con spelling fonetici («alèksa», «alessa», «a lex a») e con le registrazioni vere.

### Negativi pronti (nessuna registrazione)

- **microWakeWord** ([Hugging Face kahrendt/microwakeword](https://huggingface.co/datasets/kahrendt/microwakeword)): feature già calcolate; `dinner_party` 0,44 GB + `eval` 0,08, `no_speech` 2,0 GB, `speech` 3,18 GB, più i file `*_background` (0,15 + 1,0 + 2,85 GB). Parlato in gran parte **inglese**.
- **openWakeWord**: `openwakeword_features_ACAV100M_2000_hrs_16bit.npy` **17,3 GB** (2 000 h) e `validation_set_features.npy` 0,18 GB ([dati](https://huggingface.co/datasets/davidscripka/openwakeword_features)); AudioSet, FMA, MIT RIR. Nota nel notebook: licenze miste, modelli per **uso personale non commerciale**.
- **Parlato italiano**: [MSWC italiano](https://huggingface.co/datasets/MLCommons/ml_spoken_words) (CC-BY 4.0, da Common Voice): 15 104 parole, 411 mila clip di train, 2,5 GB opus train + 0,37 GB test; **nessun «alexa»**, ma ottimo come negativo italiano e per parole simili («alex»). [Common Voice italiano 25.0](https://datacollective.mozillafoundation.org/datasets/cmn2h0yei01msmm07u8z5vu87) su Mozilla Data Collective (CC0, serve account e accettare i termini, divieto di ridistribuire): 9,7 GB, 425 h (363 validate), 7 335 parlanti.
- **I nostri negativi di cucina**: le clip near miss già etichettate (Parakeet/Whisper nel review: 103 parlato senza «Alexa» + 357 senza parole) sono i negativi migliori in assoluto, perché sono la nostra cucina e il nostro microfono.

### Notebook di addestramento e risorse

- [openWakeWord automatic_model_training.ipynb](https://github.com/dscripka/openWakeWord/blob/main/notebooks/automatic_model_training.ipynb): Colab, **solo Linux** (Piper), demo da 10 000 passi con 1 000 campioni; per qualità servono più campioni e passi. L'ho letto, non eseguito.
- [microWakeWord basic_training_notebook.ipynb](https://github.com/OHF-Voice/micro-wake-word/blob/main/notebooks/basic_training_notebook.ipynb): Python 3.10, GPU consigliata («su Colab è estremamente lento»), 1 000 campioni, `training_steps` 10 000; l'autore avverte che il modello **«probabilmente non è usabile così»** e va tarato (pesi di campionamento, più campioni, ortografie fonetiche, negativi simili).
- **Addestratore Apple Silicon di Tater** ([microWakeWord-Trainer-AppleSilicon](https://github.com/TaterTotterson/microWakeWord-Trainer-AppleSilicon), ultimo rilascio v47.10 del 20 nov 2026, app macOS con interfaccia web): addestra mWW + openWakeWord + NanoWakeWord, sceglie **lingua** e accento, usa più TTS insieme (per l'italiano Qwen3-TTS, OmniVoice, Piper se c'è il modello, MOSS), accetta **registrazioni personali opzionali** (si può partire con zero), accetta **frasi simili da respingere** e negativi rivisti (falsi risvegli reali), calcola un report con falsi/ora e richiamo, produce anche un modello «wake boundary». Tempo di addestramento sul Mac: **non trovato nessun dato pubblico**; il primo giro scarica dataset e modelli TTS (decine di GB). Il repo non ha licenza dichiarata (`license: null`); l'auto-addestramento usa già Parakeet ONNX, come noi. Questo è l'unico strumento che in un colpo solo fa: italiano + registrazioni nostre + negativi nostri + mWW compatibile.
- Ore/hardware: openWakeWord/mWW su GPU in minuti-ore; Colab «estremamente lento» (mWW); livekit-wakeword dichiara 11 min su GPU datacenter e ~1 ora su M4 Pro (6 + 37 + generazione 22 min) ([README](https://github.com/livekit/livekit-wakeword)).

## 4. Raccomandazione per il nostro caso

Prima una premessa onesta: l'ipotesi «la pronuncia italiana è il problema» è plausibile ma non dimostrata. Nel review i punteggi bassi sono mischiati a livello basso, NS/AGC2 e un solo canale. Qualunque modello nuovo va **misurato offline** sulle nostre clip prima di toccare l'app.

### Le 3 opzioni migliori (in ordine)

**A. Addestrare noi mWW con TTS italiane + 15-20 clip vere + negativi di cucina (consigliata)**
- Strumento: addestratore Apple Silicon di Tater sul Mac (M5); lingua Italiano, frase «Alexa» più varianti fonetiche («alèksa», «alessa»), parole simili da respingere («Alessia», «Alex», «Alessandra», «Alexander», «ehi»), come positivi le **107 «Alexa» italiane di ITALIC** (§6.2, ritagliate col timestamp di parola di Parakeet o con MFA, §7), le 15 «Alexa» vere di `WAKE-FABLE-REVIEW.md` e, se serve, 5 nuove registrazioni silenziose a volume 0; come negativi le ~460 clip rivisitate, il parlato italiano di ITALIC (le altre ~16 400 registrazioni) e le parole simili di MSWC/Common Voice (§7).
- Risultato: un `.tflite` mWW v2 con `alexa.json`, **stesso formato che l'app già carica** (da controllare `tensor_arena_size` e `feature_step_size` nel nostro `MicroWakeWord.kt`).
- Tempo stimato: mezza giornata mia + **1-3 ore di calcolo** non presidiato (stima mia, non misurata); +1 ora per il banco offline (confronto con `alexa.tflite` a parità di soglia). Costo: zero.
- Rischi: (1) servono le clip vere sul Mac: finora **nessun audio è uscito da cyberhub**, quindi serve il via libera esplicito dell'utente (promemoria: «voice capture OK solo a casa»; il Mac è in casa); (2) licenze dei dati misti = solo uso personale, ok per CyberEcho domestico ma non per rivendere il modello (CyberGlamp/Mirasena: da rifare con dati puliti); (3) il TTS sintetico può non coprire la cucina: servono 1-2 giri; (4) il repo dell'addestratore non ha licenza e cambia spesso (v47 in pochi mesi), meglio fissare una versione; (5) il rischio falsi accettati resta, quindi tenere il secondo stadio Parakeet.

**B. Controllo di 5 minuti su Porcupine, poi decidere**
- Se la Console emette ancora una AccessKey gratuita: creare «Alexa» in italiano, scaricare `.ppn` per Android; integrazione con l'SDK Android (armeabi-v7a presente) in 0,5-1 giorno; qualità attesa alta (il vendor dichiara 97%+ con <1 falso/10 h, numeri non nostri).
- Se non la emette: scartato. Anche se funziona, è una dipendenza a termine, con chiave da convalidare online e licenza personale. Va tenuta come **soluzione ponte**, non come base della piattaforma riusabile.

**C. Test gratuito dei modelli «alexa» già pronti e poi addestramento con livekit-wakeword/openWakeWord (alternativa ad A)**
- Mezz'ora di banco offline, nessuna registrazione: `alexa` V7 + `hey_alexa` + `ah_lehks_sah` + `hey_ah_lex_ah` + `lexa_fr` della collezione Tater, ciascuno da solo e in OR con il nostro, sulle 15 positive e sulle ~460 negative. Probabilità di un guadagno netto: bassa, stesso metodo del modello ESPHome; costa quasi niente e dice se l'accento è il problema.
- Se serve un secondo stadio più forte: openWakeWord con `custom_verifier` (≥3 positivi per parlante + ≥10 s di parlato negativo), oppure livekit-wakeword con `--language it` (onnx, ~7 MB; **nessun runtime Android**, servirebbe onnxruntime). Più CPU, meglio su cyberhub che sull'Echo.

### Sequenza proposta
1. Oggi: C (30 min) + verifica Porcupine B (5 min, azione dell'utente).
2. Poi: A con via libera sull'uso delle clip; risultato in ~mezza giornata.
3. Messa in produzione solo dopo banco offline + una prova silenziosa (volume 0) su Echo, come da regole.

## 5. Cosa non ho verificato
- Stato reale del piano gratuito Picovoice oggi (fonti discordanti, nessun annuncio ufficiale letto).
- Tempo di addestramento su M5, qualità dei modelli Tater «alexa» V7, voci multilingua Edge TTS, licenze/prezzi Sensory e DaVoice, contenuto delle librerie openwakeword.com / microwakeword.com (siti JavaScript non leggibili).
- Se esiste «alexa» in lingue non italiane che un italiano possa pronunciare meglio: non cercato.
- Nessun modello scaricato è stato eseguito: tutto quanto sopra sulla qualità è dichiarazione dei fornitori o dei forum, non misura nostra.

## 6. Tre dataset segnalati dall'utente: MASSIVE, ITALIC, ITA-Base

Ho scaricato e contato davvero MASSIVE (40 MB) e i metadati di ITALIC (zip da 1,3 GB, ora in `/tmp/italic_dl/italic.zip`, estratti i JSON in `/tmp/italic_x/`). Audio non ascoltato.

| | MASSIVE it-IT | ITALIC | ITA-Base |
|---|---|---|---|
| Che cos'è | testo: frasi da assistente vocale con intento e slot | **audio**: le frasi di MASSIVE it-IT lette ad alta voce | 27 conversazioni testuali (chat, codice, chiamate di funzioni) |
| Licenza | CC BY 4.0 (file LICENSE nel tar e scheda Hugging Face) | CC BY 4.0 (Zenodo); il README di GitHub ha un'etichetta «by-nc-sa» sul link ma l'URL è CC BY 4.0: in dubbio, trattarlo come attribuzione obbligatoria | Apache-2.0 |
| Dimensione | tar da 40 MB per tutte le 52 lingue; it-IT **16 520 righe** (train 11 514, dev 2 033, test 2 974), 15 515 frasi uniche, 60 intenti, 18 scenari, 6,6 parole a frase | **16 521 registrazioni**, 70 parlanti, WAV 16 kHz mono 16 bit, zip 1,3 GB (1,8 GB scompattato), circa 3-4 s a clip, cioè ~15-18 ore (stima mia da dimensione e due clip) | 27 righe, 45 kB |
| Come scaricarlo | `curl https://amazon-massive-nlu-dataset.s3.amazonaws.com/amazon-massive-dataset-1.1.tar.gz` (file `1.1/data/it-IT.jsonl`); [repo](https://github.com/alexa/massive); c'è anche [AmazonScience/massive](https://huggingface.co/datasets/AmazonScience/massive) | [Zenodo 8040649](https://zenodo.org/record/8040649) (`italic.zip`) o [RiTA-nlp/ITALIC](https://huggingface.co/datasets/RiTA-nlp/ITALIC) (script di caricamento); [repo](https://github.com/rita-nlp/italic), [articolo Interspeech 2023](https://arxiv.org/abs/2306.08502) | [pagina](https://huggingface.co/datasets/HuggingFace-Italian-Community/ITA-Base) (jsonl, ramo Parquet automatico) |
| Metadati utili | `partition`, `scenario`, `intent`, `annot_utt` | per clip: `speaker_id`, regione, età, genere, `environment` (silent 8 692, quiet 6 227, noisy 1 253, other 349), `device` (telefono 8 957, computer 4 117, cuffie 3 252), `utt`; tre configurazioni di split (`massive`, `hard_speaker` senza parlanti in comune, `hard_noisy` con test solo molto rumoroso) | `category`, `conversations`, `tools` |

### 6.1 MASSIVE it-IT: a cosa serve a noi

- **Correzione dell'attesa**: le frasi **contengono «alexa»**: 107 su 16 520 (101 all'inizio, 6 in coda, per esempio «alexa abbassa le luci», «alza le luci alexa»). Quindi non sono tutte «pulite».
- **Misurare e allargare gli intent locali del bridge**: è un corpus di 16 mila richieste vere da assistente. Scenari che ci riguardano e quante frasi: sveglia/timer `alarm` 550 (set 254, query 183, remove 113), ora/data `datetime_query` 502, tempo `weather_query` 855, liste/spesa `lists` 793, ricette `cooking_recipe` 320, volume 387, luci `iot_hue_*` 1 107, caffè 174, pulizia 138, barzellette 106, saluto 28. Il resto (calendario 2 370, musica/riproduci ~2 500, domande generali 1 685, email 1 381, social, trasporti, takeaway) andrebbe a ChatGPT o a funzioni che non abbiamo.
- **Uso concreto**: far girare **offline** (senza azioni su casa) la funzione di riconoscimento dei nostri intent su queste 16 520 frasi: percentuale di copertura per scenario, e le frasi non riconosciute dei nostri scenari sono l'elenco delle varianti da aggiungere (meno chiamate a ChatGPT). Non l'ho fatto: richiede di leggere/eseguire il codice del bridge, e non era nel mio perimetro di sola ricerca. Stima: 1-2 ore.
- **Limiti**: è testo tradotto/localizzato dall'inglese e di taglio americano (borsa, Facebook, takeaway): non è il lessico di una cucina italiana. Le frasi di casa sono quelle a cui tenere (timer, luci, spesa, ricette).

### 6.2 ITALIC: positivi «Alexa» e banco prova STT

- **«Alexa» italiana vera: 107 registrazioni, 39 parlanti.** Ambiente: silent 61, quiet 33, noisy 8, other 5. Dispositivo: telefono 58, computer 27, cuffie 20. Regioni (autodichiarate): Marche 44, Sicilia 20, Toscana 12, Liguria 8, Piemonte 8, Puglia 6, altre. Il campo `is_native` è `false` per tutte e 107 (anche per parlanti che scrivono nazionalità «italiana»): non è affidabile, non usarlo.
- **Come trasformarle in esempi positivi**: la parola è quasi sempre la prima (101 su 107): basta ritagliare i primi ~0,5-0,9 s con il **timestamp di parola di Parakeet** (già nel nostro stack su cyberhub) o con MFA (§7), poi controllare a campione. Per 6 clip la parola è in fondo. Le frasi complete «alexa + comando» vanno bene anche così come esempi realistici di wake seguita da comando (il nostro problema di §3 del review: comando detto di fila).
- **Limiti per le positive**: parlato letto (non spontaneo), vicino al microfono (telefono/computer), silenzioso, mix regionale sbilanciato (41% Marche, e quindi accento marchigiano), 107 clip non sono 60-80 a testa ma sono **già «italiani veri»**. Da aumentare con rumore di cucina, riverbero stanza (RIR), livello basso e cambio di velocità.
- **Come negativi per la wake word**: le altre **~16 400 registrazioni** sono parlato italiano da assistente, 70 parlanti: buone come negativi di parlato italiano che non contiene «Alexa». **Togliere** prima le 107 con «alexa» (e le 4 con «alex») dal pool negativo. Contengono 37 frasi con parole simili («allora», «alessandro» ecc.): negativi duri gratis.
- **Banco di prova di Parakeet** (la parte in cui ITALIC vale di più): testo di riferimento e audio coincidono, quindi si calcola il WER su 16 521 comandi, diviso per `environment`, `device`, regione e per la configurazione `hard_noisy`; si misura anche quanto spesso Parakeet scrive «alexa» sulle 107. Stima: ~1 ora di calcolo su cyberhub (non fatto), nessun audio nostro coinvolto. Utile per capire se i «cosa si fa a carbonara» sono rumore nostro o errore del modello.
- **Come scaricarlo senza passare da Hugging Face**: `curl -L 'https://zenodo.org/records/8040649/files/italic.zip?download=1'` (1,3 GB, io ci ho messo circa 8 minuti).

### 6.3 ITA-Base

Poco utile: 27 esempi, 45 kB, «seed» creato a mano per la comunità, chiamate di funzione con nomi in inglese e risultati simulati; gli autori stessi dicono che non basta per un fine-tuning. Può servire al massimo come esempio del formato ShareGPT con `tools`. Nessuna relazione con la wake word.

## 7. Idea dell'utente: «Alexa» da Common Voice italiano + Montreal Forced Aligner

### Quante «Alexa» ci sono davvero (contate, non stimate)

- **Pool di frasi** (repo [common-voice](https://github.com/common-voice/common-voice), `server/data/it/`): su ~1 milione di frasi candidate, **16** contengono «Alexa» (tutte in `wiki.it.txt`; 0 in `frasi.txt` e `sentence-collector.txt`). Sono nomi e marchi: «Alexa Bliss», «Alexa Chung», «Arri Alexa», «Alexa, il nuovo assistente personale di Amazon».
- **Registrazioni** (elenco di clip e testi di Common Voice 19.0 italiano, parte testuale pubblica su [fsicoli/common_voice_19_0](https://huggingface.co/datasets/fsicoli/common_voice_19_0/tree/main/transcript/it), 75 MB di tsv scaricati senza account): **4 clip validate** con «Alexa» (4 parlanti diversi), più 1 in `other` e 1 in `invalidated`. Cioè **4-6 clip**, non centinaia. Il corpus 25.0 (marzo 2026, 425 h, 363 validate, 7 335 parlanti) ne avrà poco di più.
- **Conclusione**: come fonte di positivi «Alexa» non vale la pena (4 clip contro le 107 di ITALIC). In più sono nomi propri dentro frasi lunghe, non una chiamata.
- In MSWC (già allineato da Common Voice) «alexa» non compare: 0 clip.

### MFA per le parole simili come negativi duri

- **MFA** ([Montreal Forced Aligner](https://github.com/MontrealCorpusTools/Montreal-Forced-Aligner) 3.4.4, MIT, installazione con conda-forge) ha per l'italiano solo il modello **`italian_cv` v2.0.0** (acustico CC0, fonemi Epitran, addestrato su Common Voice, marzo 2022) e il dizionario `italian_cv` ([elenco](https://mfa-models.readthedocs.io/en/latest/acoustic/Italian/index.html)); **non c'è un modello G2P italiano** tra le release che ho visto: le parole fuori dizionario («Alexa» ecc.) vanno scritte a mano.
- **Esempi realistici ottenibili da Common Voice 19.0 validato (clip con quella parola nella frase)**: «allora» 971, «alessandro» 156, «alex» 88, «alice» 70, «alexander» 68, «alessandra» 33, «elisa» 32, «alessio» 19, «alessia» 11, **totale ~1 450 clip**, da molti parlanti (per esempio «allora» 467 parlanti, «alessandro» 101).
- **Già pronti senza MFA**: MSWC (già tagliate a 1 s) ha «allora» 333, «alessandro» 39, «alex» 24, «alice» 21, «alexander» 20, «elisa» 17, «alessandra» 12, «alessio» 9 = **475 clip**; «alessia» non c'è. Escludendo «allora»: ~142 (MSWC) contro ~477 (Common Voice+MFA). In ITALIC ci sono altre 37 frasi con quelle parole.
- **Costo di fare MFA da Common Voice** (stime mie, non provate):
  - audio: le clip stanno in tar da 0,7-1,3 GB ciascuno sul mirror Hugging Face (train 6,35 GB in 5 file, dev 0,70, test 0,74): per averle tutte **~7,8 GB**, ~45-50 minuti alla velocità che ho visto qui (2,7 MB/s); in alternativa Common Voice 25.0 su Mozilla Data Collective, 9,7 GB, serve un account e il divieto di ridistribuzione;
  - installare MFA e i modelli: 15-30 minuti;
  - allineare le ~1 450 clip scelte: 10-30 minuti sul Mac M5;
  - script di ritaglio e controllo a campione: 1 ora.
  - **Totale: 2-3 ore di tempo, ~1 ora di lavoro**, per ~1 450 negativi duri veri. Guadagno rispetto a MSWC+ITALIC (~510 senza MFA): circa 3x, e «alessia». Per un modello wake word bastano decine/centinaia di negativi duri se pesati forte: **MFA non è necessario** per partire; se serve più precisione sui confini (±20-30 ms) si usa al secondo giro.
  - Per le 107 «Alexa» di ITALIC **non serve MFA**: parola in testa alla frase, il timestamp di Parakeet basta (minuti).

### Aggiornamento della sequenza (sostituisce il punto 2 di §4)
1. Oggi: C (banco modelli «alexa» pronti, 30 min) + verifica Porcupine (5 min, utente) + scarico ITALIC (8 min, già in `/tmp/italic_dl`).
2. Ritaglio delle 107 «Alexa» di ITALIC con Parakeet e banco dei 107 sul modello attuale (`alexa.tflite`): dice subito se la pronuncia italiana vera è il problema (se il modello inglese le rileva bene, la causa è la catena audio e non l'accento). Stima: 1-2 ore, dati pubblici, nessun audio di casa.
3. Poi A, con i positivi ITALIC + TTS, 15-20 clip nostre se l'utente dà il via libera, negativi nostri + ITALIC + MSWC.

## 8. Cosa non ho verificato (aggiunte)
- Non ho ascoltato nessuna clip di ITALIC né verificato i timestamp: i numeri su «alexa» vengono dal testo letto (metadati), non dall'audio; qualche volontario potrebbe aver letto diversamente.
- Non ho eseguito gli intent del bridge sul testo di MASSIVE, né Parakeet su ITALIC: sono proposte.
- Non ho installato né provato MFA: tempi stimati.
- I conteggi di Common Voice vengono dalla versione 19.0 (mirror Hugging Face) e dal pool di frasi del repo; con la 25.0 cambiano di poco.
