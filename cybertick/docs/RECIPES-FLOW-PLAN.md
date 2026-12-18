# Ricette: analisi del flusso e piano di ottimizzazione (12 nov 2026, ~16:30)

Analisi in **sola lettura** della produzione (cyberhub, app versionCode 27 sull'Echo). Non ho modificato codice, non ho fatto deploy.
Richieste fatte: 4 verso GialloZafferano (1 ricerca + 1 pagina con `recipe_search.find`, poi 2 `curl` della stessa pagina, distanziate di 2 s),
0 SearXNG, 0 ChatGPT, 0 HA, 0 spesa. Sull'Echo: solo letture, screencap e `curl` GET verso cucina-app, sotto `/tmp/echo-device.lock`.
Il file temporaneo con il token (`/data/local/tmp/.fp-h`, 0600) è stato cancellato.
Il codice si sta ancora modificando (§12ae ricerca al volo, §12af foto generiche `step_align.py`, §12ag correzioni v27): i numeri di riga sono quelli
delle 16:28, e prima di intervenire vanno ricontrollati.

## 1. Misure (produzione attuale)

### Rete e dispositivo
- **Echo**: Wi-Fi `AriHome_EXT` BSSID `50:3d:d1:6f:32:ac`, **5180 MHz (canale 36, 5 GHz)**, −53 dBm, 702 Mbit/s di collegamento.
  Quindi adesso **non** è sul 2,4 GHz: il 2,4 del ripetitore è il BSSID `…:ad` (§10a). Ping Echo→cyberhub medio 8 ms (max 13);
  cyberhub→Echo medio 16 ms con **picchi di 105 ms** (mdev 24 ms, probabilmente il risparmio energetico del Wi-Fi dell'Echo). RTT TCP 9–11 ms.
- **Schermo**: 1280x800, densità 213, ma l'app disegna in «pixel del mockup» (`MainActivity.kt:281`, `sc = 1`): 1 dp = 1 px.
- **ABI**: `ro.product.cpu.abilist = armeabi-v7a,armeabi`, librerie installate in `lib/arm`. L'Echo usa **solo 32 bit**:
  il commento in `app/build.gradle.kts:18` («MT8183 runs arm64») è sbagliato.
- **Memoria app** (`dumpsys meminfo`, a riposo su Home): PSS 204 MB, RSS 317 MB; Native heap 48 MB (qui stanno i pixel delle Bitmap),
  Graphics 54 MB, **Code 70 MB** (dex mmap 35 MB + apk mmap 36 MB: R8 è spento). Frame: 2% scattosi, p90 11 ms, 0 «slow bitmap uploads».
- **APK release**: **81,5 MB** = librerie arm64 **30,3 MB (inutili sull'Echo)** + armeabi-v7a 21,6 MB + **dex 26,1 MB (R8 spento)** + asset 2,4 MB.

### Tempi delle chiamate viste dall'Echo (`curl` sull'Echo verso 192.168.1.70:8099, 3 prove ciascuna)
| richiesta | byte | connessione | totale |
|---|---|---|---|
| `GET /api/v1/recipes` (lista) | 711 | 7–13 ms | 20–26 ms |
| `GET /api/v1/recipes/ragu-alla-bolognese` | 4.489 | 12–14 ms | 26–28 ms |
| `GET …/ragu-alla-bolognese/image` (copertina) | **507.970** | 13–16 ms | 86–127 ms |
| `GET …/spaghetti-alla-carbonara/image` | **353.312** | 4–6 ms | 61–75 ms |
| `GET …/media/ragu….s7.3.webp` (foto passo) | 39.132 | 9–13 ms | 32–35 ms |
| `GET …/media/ragu….s1.1.webp` | 7.448 | 4–12 ms | 19–24 ms |
| porta chiusa (server spento, host acceso; ufw scarta) | – | – | **4,0 s** (timeout) |
| 3 foto con `curl` in keep-alive | – | 1 connessione | 18–21 ms l'una |

- Lato server (loopback su cyberhub) la risposta è pronta in **1–4 ms**: il server non è il collo di bottiglia, lo sono la rete e i byte.
- cucina-app risponde **HTTP/1.0** e chiude dopo ogni risposta (`server.py:647`, nessun `protocol_version`): **una connessione TCP nuova
  per ogni richiesta**. Nel logcat dell'Echo: `CyberTickCmd poll: IOException unexpected end of stream on http://192.168.1.70:8099/...`
  (16:20:16), il sintomo noto della connessione HTTP/1.0 tenuta nel pool (commento in `Api.kt:44-48`).
- JSON: `Cache-Control: no-store`, nessun ETag, nessuna compressione. Ragù 4.489 B (gzip 1.276, minificato 4.280); lista 711 B (gzip 266).
- Immagini: `Cache-Control: max-age=86400` solo per la copertina; le foto dei passi senza.

### Immagini: pixel e byte
| file | pixel | byte | mostrato a | WebP misurato (libvips, nel container) |
|---|---|---|---|---|
| copertina ragù (JPEG progressivo, **mai convertita**) | 650x433 | **507.970** | card 296x200, cucina 736x568 | 800 q75: **64.540**; 320 q70: **18.054** |
| copertina carbonara (JPEG + ICC) | 650x433 | 353.312 | idem | 36.660 / 10.610 |
| copertina cheesecake | 1024x682 | 63.369 | idem | 27.692 / 8.306 |
| copertina zuppa di cipolle | 810x608 | 68.144 | idem | 28.536 / 7.636 |
| foto passi ragù (21) | 600x450 | 7–41 KB, **628 KB in tutto** | 736x568 (1 foto), 440x568 + 294x284 (3 foto) | a 400 px: 12–16 KB |
| foto passi carbonara (strisce) | 660x170 | 9–18 KB | a tutta larghezza (Fit) | – |
| foto passi cheesecake | 800x533 | 14–39 KB | – | a 400 px: 6–11 KB |

- Copertine in tutto: **993 KB** per 4 ricette; in WebP 800: 157 KB; miniature 320: **44 KB** (−95%). La conversione costa 35–120 ms a foto sul server.
- Le foto dei passi sono già giuste (WebP q75, ≤800 px, §12ac): con 1 foto nel riquadro 736x568 una 600x450 viene già **ingrandita 1,26x**;
  più piccole di 800 non conviene. Nel riquadro a 3 foto la grande (440x568, verticale) taglia il 40% della larghezza di una foto 4:3.
- Decodifica sull'Echo (`RecipeStore.decode`, `RecipeStore.kt:300`): `inSampleSize` a potenze di 2 rispetto a `maxW`; card (maxW 320) di una
  650 px → 325x216 (274 KB di pixel); passi decodificati interi (600x450 ARGB = 1,08 MB). LRU di **24 voci** (non di byte), chiave
  `file@maxW`: al massimo ~26 MB di native heap. Nessun problema di memoria oggi; tempo di decodifica sull'Echo **non misurato** (serve codice
  nell'app), stima 10–25 ms per una WebP 600x450 su Cortex-A53 a 32 bit.

### Cache su disco dell'Echo (`files/recipes/`, letta da root)
- **1,95 MB, 43 file**: 4 copertine originali `*.img` = **0,99 MB (51%)**, 34 foto passi `step-*.webp`, 4 `*.json`, `list.json`.
- Le foto dei passi ci sono solo per i passi **già visti** (ragù tutte e 21 perché qualcuno li ha sfogliati tutti); le foto non si
  riscaricano mai (`picture()`, `RecipeStore.kt:111-124`): se un re-import cambia le foto con lo stesso nome, l'Echo mostra le vecchie per sempre.
- Nessuna pulizia: le foto `step-web-*.webp` delle ricette trovate al volo (§12ae) e non salvate restano per sempre.
- Sessione in `shared_prefs/recipes.xml` (id, passo, persone, ora, aperta): ripresa entro 12 h (`RESUME_MS`).

### Ricerca al volo (§12ae, `recipe_search.find`, misurata nel container di produzione, 1 volta)
- «pasta e fagioli»: **1,35 s** in tutto = pagina di ricerca GialloZafferano **0,47 s (355.566 B)** + attesa del throttle **~0,53 s**
  (stesso «sito» `giallozafferano.it`, `GAP = 1.0`, `recipes.py:38` e `_throttle` `recipes.py:125`) + pagina ricetta ~0,26 s (389.472 B).
  Risultato: 5 passi, 15 foto, 14 ingredienti.
- `fetch` (`recipes.py:133-147`) non chiede gzip: la stessa pagina con `curl` da cyberhub: **389.111 B in 0,32 s; con gzip 63.125 B in 0,17 s** (−84% byte, −0,15 s).
- Parsing: `find_recipe` 3–14 ms, `site_steps` 0–16 ms sulle pagine salvate (Mac): trascurabile.
- Poi il thread `recipe-photos` scarica copertina + 15 foto a 1/s: **~16 s** per averle tutte; il passo 1 arriva per primo (~1–3 s).

### Dai log e da HANDOFF (non rimisurati qui: servono turni vocali veri)
- Voce, ricetta salvata: pagina aperta +0,15–0,21 s dall'endpoint VAD, prima parola +0,61–1,03 s (§12aa).
- Voce, ricetta scritta da ChatGPT: primo ingrediente +2,2 s, primo passo +4,5 s, completa +8 s (§12aa, `effort: low`).
- Telegram: import ragù (pagina + copertina + 21 foto a 1/s) **22–23 s** prima della risposta «Ricetta salvata» (§12ac/§12ad).
- Voce, ricetta trovata sul sito (§12ae, misurata sull'Echo dall'altro agente, dall'endpoint VAD): testo e ingredienti **+1,57–1,73 s**,
  **prima voce +2,51–2,73 s (+1,3 s rispetto a §12aa, perché aspetta il nome del sito)**, prima foto del passo 1 +2,4–2,7 s, passo 1 + copertina
  +3,6–5,8 s, tutte le foto +9,5 s (7 foto) / **+29,7 s** (27 foto).

## 2. I tre flussi: chiamate, byte, tappe

### 2.1 Voce → STT → bridge → ricetta → modalità cucina
1. Audio → voice (STT Wyoming :10200) → testo.
2. Echo → bridge `POST /v1/chat/completions` (stream): `intents.recipe_ask` locale → chiamata `show_recipe` (0 ChatGPT).
3. App `show_recipe` (`ui/Recipes.kt:~500-520`): se `cachedList()` ha una ricetta salvata **con foto** → la apre (2 GET: ricetta + foto passo 1).
   Altrimenti `store.ask()` apre subito la pagina vuota e fa `POST /api/v1/recipes/web` a cucina-app, che chiede al sito 2 pagine
   (**~745 KB non compressi, 1,35 s**). **Lo strumento aspetta fino a 3,5 s la ricerca** (`withTimeoutOrNull(3_500)`, `ui/Recipes.kt:515`) per poter dire il sito:
   la frase «Ecco la carbonara di GialloZafferano» parte quindi più tardi: prima voce misurata +2,5–2,7 s contro +0,6–1,0 s di §12aa.
4. Echo → bridge `POST` con il risultato dello strumento → frase locale (`replies.py:307`) → TTS.
5. Foto: GET per ogni foto del passo mostrato (1–3), che sul server aspetta fino a 5 s se è ancora in arrivo (`WAIT`, `recipe_search.py:266`);
   `StepImage` riprova **4 volte ogni 2 s** (`ui/Recipes.kt:422`).
6. Nessuna ricetta sui siti: GialloZafferano + Cookist **in fila**, poi SearXNG (≤1 ogni 30 s) e le sue pagine (stima **2–3 s**, budget
   server 5 s, ma un singolo `fetch` può durare fino a 15 s: `BUDGET` si controlla solo tra un fetch e l'altro), poi `POST /v1/recipe` al bridge
   → **1 chiamata ChatGPT** in streaming (~8 s). Rispetto a §12aa il primo ingrediente passa da +2,2 s a circa +4,5–5 s.
- Conteggio, ricetta trovata sul sito e cucinata tutta: Echo 2 POST bridge + 1 POST cucina-app + ~16 GET foto; server→sito 2 pagine + 16 foto
  (~1 MB di originali); ChatGPT 0. Non trovata: + 2–4 richieste di ricerca + 1 ChatGPT.

### 2.2 Link da Telegram → import → foto → ricettario → Echo
1. `getUpdates` long poll (già esistente) → `on_message` → coda `_jobs` → thread `telegram-recipes`.
2. `import_url`: pagina (non compressa, ~390 KB) → copertina **salvata così com'è** (fino a 3 MB; oggi 63–508 KB) → foto dei passi a 1/s
   (`step_photos`) → json → copertina → rinomina foto → `sendMessage`. **8–23 s** prima della risposta.
3. L'Echo non viene avvisato: la ricetta compare alla prossima apertura della pagina Ricette (1 GET lista + 1 GET copertina **originale**).
   `show_recipe` usa solo la lista in cache, quindi «come si fa X» subito dopo l'import non la trova (la ritrova poi sul sito).

### 2.3 Aprire una ricetta sull'Echo
- Pagina Ricette: `GET /recipes` **ogni volta, prima la rete** (`cached()`, `RecipeStore.kt:273`), poi 1 GET copertina per card la prima volta (mai più).
- Apertura: `GET /recipes/<id>` **sempre prima la rete**; foto del passo corrente; il passo successivo si scarica solo quando ci arrivi.
- Ragù da zero, tutti i passi: **27 GET e 27 connessioni TCP** (lista, 4 copertine 993 KB, json, 21 foto 628 KB). La seconda volta: 2 GET.
- Dopo l'eliminazione la lista si scarica **2 volte** (`RecipeStore.delete` → `list()` e poi `reload++` in `ui/Recipes.kt:183`).
- **Server spento o irraggiungibile** (misurato: 4,0 s per connessione): lista 4 s di scheletro, poi la cache con il chip «offline»; apertura altri 4 s;
  ogni foto non in cache: 4 tentativi × fino a 4 s; i passi mai visti restano senza foto.
- **Kill del processo**: la sessione riapre la ricetta (prima la rete: 4 s se il server non c'è), `voce_.json` per la ricetta a voce/del sito.
  Dopo 24 h il server cancella la cache `web-*`: le foto non viste di una ricetta del sito non salvata diventano 404 (con 4 tentativi l'una).
- **Wi-Fi debole** (stima: 2,4 GHz via ripetitore, 1–2 Mbit/s utili, RTT 50–200 ms, 2% di perdita): la copertina ragù da 508 KB richiede
  2–4 s; a 0,5 Mbit/s supera il `callTimeout` di 8 s (`Api.kt:59`) e **non si salva mai** (si riparte da zero a ogni visita).
  Ogni connessione nuova rischia la perdita del SYN = +1 s (RTO iniziale): con 4 connessioni per passo, ~8% di probabilità per passo.
- Timeout e retry: app GET connect 4 s / read 6 s / call 8 s con retry di OkHttp; POST senza retry; bridge ricetta read 25 s / call 90 s,
  1 retry su 401; server `fetch` 10 s per operazione e 15 s per download, foto 90 s per ricetta, stop dopo 3 errori; SearXNG 3 s.

## 3. Piano, in ordine di guadagno/costo

Legenda: **G** guadagno misurato o stimato, **C** costo, **R** rischio, **P** parallelizzabile con, **M** modello consigliato.

| # | intervento | dove | prima → dopo | C | R | M |
|---|---|---|---|---|---|---|
| 1 | Copertina in WebP 800 + miniatura 320 per la lista | `recipes.py:526-536` (`import_url`, copertina salvata cruda), `recipes.py:442` (`summary`), `recipes.py:617-640` (`get`: `/thumb`), `RecipeStore.kt:112`, `ui/Recipes.kt:200`; script una tantum per le 4 copertine attuali | copertine 993 KB → 157 KB (800) e lista 44 KB (−95%); ragù card 508 → 18 KB; cache Echo −0,85 MB; a 1 Mbit/s una card da 4 s a 0,15 s | 1 h | basso: `_photo` c'è già; `/image` resta compatibile | Sonnet |
| 2 | «Prima la cache» quando c'è una copia: timeout di connessione corto (1 s) per json e lista se il file esiste, poi aggiornamento | `RecipeStore.kt:273-282` (`cached`), `Api.kt:58-60` | server spento: lista 4,0 → ≤1 s, apertura 4,0 → ≤1 s; online invariato (connessione 4–16 ms) | 30 min | basso | Haiku |
| 3 | Prefetch su disco di **tutte** le foto della ricetta aperta (in sequenza, in background) + decodifica in LRU delle foto del passo successivo | `RecipeStore.kt` (nuova `prefetch(r)` accanto a `stepImage`), chiamata da `CookingMode` in `ui/Recipes.kt` (LaunchedEffect su `r.id`) | cucina offline: da «solo i passi già visti» a tutti (ragù 628 KB, ~0,3–0,6 s sul LAN); swipe senza l'icona forchetta di attesa (oggi 20–35 ms di rete + decodifica) | 1 h | basso; per le ricette `web-*` ancora in arrivo ripetere una volta più tardi | Sonnet |
| 4 | Ricerca al volo più veloce: `Accept-Encoding: gzip` in `fetch` (con decompressione limitata a `PAGE_MAX` contro le gzip-bomb) | `recipes.py:133-147` | pagina 389 → 63 KB, 0,32 → 0,17 s misurati; ricerca 1,35 → ~1,05 s; vale anche per Telegram e import | 1 h | medio (bomba gzip: `zlib.decompressobj().decompress(buf, max_length)`) | Sonnet |
| 5 | La pagina della ricetta subito dopo la ricerca senza i 0,53 s di throttle (gap 0,5 s solo per la coppia ricerca→pagina; foto restano a 1/s) | `recipes.py:125-130` (`_throttle`), `recipe_search.py:79-88` | ricerca ~1,05 → ~0,55 s (con #4); pagina piena +1,6–1,7 s → ~+0,9 s; prima voce −0,5 s se #7 non si fa | 20 min | **politica**: 2 richieste in 0,5 s allo stesso sito; da far decidere all'utente | Haiku |
| 6 | Siti in parallelo (GialloZafferano ‖ Cookist sono siti diversi) e timeout di ogni `fetch` legato alla scadenza (`timeout=min(TIMEOUT, deadline-now)`) | `recipe_search.py:105-127` (`find`), `recipes.py:133` | «non trovata» 2–3 s → ~1–1,5 s prima di ChatGPT; un sito lento non brucia più gli 8 s del device | 1 h | medio (thread; ordine di preferenza da tenere) | Sonnet |
| 7 | Lo strumento `show_recipe` non aspetta più 3,5 s: frase subito («Ecco la ricetta del ragù»), il sito si vede sulla pagina (o si aspetta al massimo 1,5 s) | `ui/Recipes.kt:515`, `replies.py:307-316` | prima voce +2,5–2,7 s → ~+1,2 s (−1,3 s misurati da §12ae), −3,5 s nel caso peggiore (sito lento) | 30 min | basso (cambia la frase che dice il sito) | Sonnet |
| 8 | Telegram: risposta dopo pagina + parsing, foto dopo, con lo stesso scaricatore di `recipe_search` (un solo codice per le foto) | `recipes.py:476-552` (`step_photos`, `import_url`), `recipe_search.py:161-176` (`_download`), `telegram.py:282` | risposta 8–23 s → ~1–1,5 s; −1 copia del codice foto | 3 h | medio: va tenuta la garanzia di §12ad (json prima, niente foto orfane, re-import che fallisce non tocca le vecchie) | **Opus** |
| 9 | HTTP/1.1 keep-alive in cucina-app; poi togliere il pool a 0 dei POST | `server.py:647` (`protocol_version = "HTTP/1.1"`), controllare che **ogni** risposta abbia `Content-Length` (`send_json`, `deny`, `_send_media`, immagini, statici, redirect admin); `Api.kt:44-49`, `RecipeStore.kt:297` | −1 RTT per richiesta (4–16 ms oggi, 50–200 ms con Wi-Fi debole), −8% di rischio «+1 s» per passo; via gli `unexpected end of stream` | 2 h | medio: un thread per connessione inattiva fino a 10 s (`timeout = 10`); una risposta senza lunghezza blocca il client | Sonnet |
| 10 | Nomi delle foto immutabili (hash del contenuto nel nome, `Cache-Control: immutable`) e versione nella `image_url` | `recipes.py:476-505`, `recipe_search.py:195-209`, `recipes.py:442`; l'app non cambia (cache per nome file) | correttezza: oggi un re-import con foto diverse lascia le vecchie sull'Echo per sempre | 1,5 h | basso; le ricette vecchie tengono i nomi vecchi | Sonnet |
| 11 | APK per l'Echo senza arm64; poi R8 (`isMinifyEnabled` + `isShrinkResources`) | `app/build.gradle.kts:18-19,36` (es. `-PechoOnly` → `abiFilters armeabi-v7a`; l'emulatore resta arm64) | APK 81,5 → **51,2 MB** (−30,3 MB, certo); con R8 dex 26 → ~5 MB (stima) → **~30 MB**; Code PSS 70 → ~40 MB (stima); OTA ~2,7x più veloce | 30 min + 3 h (R8) | arm64: basso. R8: medio (regole keep per kotlinx.serialization, JNI onnxruntime, media3) | Sonnet; R8 **Opus** |
| 12 | `StepImage`: ripetere solo per le foto `web-*` ancora in arrivo; ricordare i 404 per qualche minuto | `ui/Recipes.kt:420-423`, `RecipeStore.kt:118-124` | foto mancante: 4 GET → 1; offline: niente 4×4 s di tentativi | 20 min | basso | Haiku |
| 13 | Pulizia della cache dell'Echo: a ogni lista scaricata, via i file di id non più presenti e le `step-web-*` vecchie di 24 h | `RecipeStore.kt:100` (`list`) | cache oggi 1,95 MB ma **senza limite**; ~0,3 MB per ricetta del sito non salvata | 30 min | basso (non toccare `voce_` e la ricetta aperta) | Haiku |
| 14 | Cache nel bridge delle ricette scritte da ChatGPT (nome normalizzato, 48 h, su file) | `bridge.py:545-565` (`recipe`) | stessa domanda ripetuta: 1 chiamata ChatGPT (~8 s) → 0 (~0,1 s) | 1 h | basso (attenzione: una ricetta interrotta senza `F` non va in cache) | Sonnet |
| 15 | Codice doppio o morto | `RecipeStore.delete` + `reload++` (lista 2 volte, `RecipeStore.kt:133` / `ui/Recipes.kt:183`); `recipe_search.html_unescape` (`:75`, usare `html.unescape`); `recipe_search.search` usa ancora `R.page_steps` solo GialloZafferano (`:193`) invece del nuovo `R.site_steps` (§12af); commento ABI sbagliato in `build.gradle.kts:18` | −1 GET per eliminazione; foto generiche anche nella ricerca al volo | 30 min | basso | Haiku |
| 16 | gzip delle risposte JSON e ETag/If-None-Match | `server.py:657` (`send_json`) | ragù 4.489 → 1.276 B, lista 711 → 266: **< 1 ms** sul LAN, ~25 ms a 1 Mbit/s. ETag: utile solo dopo #2 | 1 h | basso | Haiku |

Fuori dalla tabella, da valutare a parte: onnxruntime ridotto ai soli operatori di Silero VAD (libreria v7a da 20,4 MB a pochi MB, lavoro lungo, Opus);
`RGB_565` per le foto (metà memoria, ma oggi la memoria non è un problema); un endpoint unico «ricetta + URL delle foto» esiste già nei fatti
(il json ha i percorsi delle foto; manca solo la miniatura, punto 1).

**Ordine consigliato e parallelismo** (per file, per non pestarsi):
- **Agente server A (Sonnet)**: 1, 10, 4 in `recipes.py` (stesso file: in fila). Dopo, con l'agente §12af che lavora sullo stesso file, rileggere prima di ogni scrittura.
- **Agente server B (Sonnet)**: 5, 6, 15 (parte Python) in `recipe_search.py`; dipende da #4 solo per i numeri.
- **Agente server C (Sonnet)**: 9 e 16 in `server.py` (separato, ma il deploy di cucina-app è uno solo: usare `/tmp/cyberecho-deploy.lock`).
- **Agente app (Sonnet)**: 2, 3, 7, 12, 13, 15 (parte app) in `RecipeStore.kt` e `ui/Recipes.kt` (un solo agente: stessi file). Dopo #1 per la miniatura.
- **Agente build (Sonnet, R8 con Opus)**: 11, indipendente da tutti.
- **Opus**: 8 (Telegram + scaricatore unico), dopo A e B.
- **Bridge (Sonnet)**: 14, indipendente.

**Totale stimato dopo 1–7**: apertura lista a freddo 993 KB → 44 KB; server spento 8 s (lista + ricetta) → ≤2 s; cucina offline completa;
voce «ricetta del sito» prima voce +2,5–2,7 → ~+1,2 s e pagina piena +1,6–1,7 → ~+0,9 s (dall'endpoint VAD); «non trovata» primo ingrediente ~+5 → ~+3,5 s (stima).

## 4. «Tutti i siti» è davvero generico?

- **Import**: solo **JSON-LD** (`find_recipe`, `recipes.py:176`). Cammina liste e `@graph`, **non** gli oggetti annidati (`mainEntity`,
  `mainEntityOfPage`, `hasPart`, `itemListElement` di un `ItemList`): una pagina `WebPage{mainEntity: Recipe}` non viene letta.
  **Microdata (`itemscope itemtype=schema.org/Recipe`) e RDFa non sono letti**: sulle 5 pagine salvate nessuna usa microdata, quindi non so quanti
  siti italiani perdiamo (i grandi usano JSON-LD via Yoast/WP Recipe Maker; blog vecchi spesso microdata).
  Proposta: visita ricorsiva di tutti i valori dict/list (con limite di profondità, 3 righe) e un ripiego microdata con `html.parser` (~50 righe:
  `name`, `recipeIngredient`/`ingredients`, `recipeInstructions`, `image`, `totalTime`, `recipeYield`). Sonnet, rischio basso, test con 2 pagine vere.
  Pagine che costruiscono il JSON-LD in JavaScript o dietro una verifica anti-bot (403/Cloudflare) restano fuori: va bene, si risponde «nessuna ricetta».
- **Foto dei passi**: con §12af (`step_align.py`, in lavorazione) diventano generiche; `recipe_search` usa ancora il solo parser GialloZafferano (punto 15).
- **Ricerca a voce**: 2 siti con la loro pagina di ricerca (`SITES`, `recipe_search.py:28`) + SearXNG come ultima spiaggia (1 ogni 30 s). Generico solo
  tramite SearXNG, e SearXNG è limitato (§12t). Aggiungere un sito resta una riga; un terzo sito in parallelo (#6) non costa tempo.
- **Telegram**: nel gruppo passa solo la whitelist di 10 domini (`telegram.RECIPE_HOSTS`, `telegram.py:31`) o un messaggio con `@bot`.

### Proposta per Telegram: qualsiasi link, risposta solo ai successi
1. Nel gruppo si accetta **qualsiasi** link http(s); `RECIPE_HOSTS` diventa solo la lista dei siti fidati (saltano i controlli 2–3).
2. **Filtro senza scaricare**: niente host di piattaforme che non hanno mai una ricetta schema.org (youtube, youtu.be, instagram, tiktok, facebook,
   x/twitter, t.me, wa.me, amazon, google docs/drive/maps, apple, banche); niente URL con credenziali (`user:pass@`), porte non standard,
   o che sembrano **azioni** o segreti: parametri `token=`, `key=`, `code=`, `sig=`, `auth`, `session`, `password`, percorsi
   `/unsubscribe`, `/confirm`, `/verify`, `/login`, `/reset`, `/oauth`, `/invite`, `/magic`. È il rischio vero: un GET su un link «conferma
   l'iscrizione», «annulla l'abbonamento» o «accedi» fa l'azione al posto dell'utente.
3. **Fetch**: solo GET senza cookie (già così), controlli SSRF e DNS rebinding già presenti (§12ad); in più guardare `Content-Type` prima del corpo
   e fermarsi se non è HTML (oggi un link a un video scarica comunque 2 MB). Foto solo se la Recipe c'è.
4. **Limiti**: 1 import alla volta (c'è già la coda da 20), al massimo 6 link ogni 10 minuti e 30 al giorno per chat; un host che 3 volte non ha
   dato una ricetta va in una lista negativa per 7 giorni (file in `history/`); un host che ne ha data una entra nei fidati (file).
5. **Risposte**: nel gruppo solo «Ricetta salvata: …» (come oggi); in privato ogni esito (come oggi). Nei log solo host ed esito, **mai l'URL intero**
   (può contenere un token).
- **Rischi rimasti**: link con effetti collaterali non riconosciuti dal filtro (basso, ma non zero); l'IP di casa visto da siti qualsiasi (come
  aprire il link dal telefono di casa); pagine ostili: parser lineare, `json.loads` profondo dà `RecursionError` che finisce nell'`except` di
  `_import` (500 → silenzio nel gruppo), immagini già protette da libvips (§12ad). Costo ~2 h, Sonnet; la parte «filtro azioni» la rivede Opus.

## 5. Cosa non ho misurato
- Tempi a voce sull'Echo: presi da §12aa e §12ae (misure degli altri agenti), non rifatti; il caso «non trovata» (sito + ChatGPT) è una stima dal codice.
- Decodifica WebP e memoria durante la modalità cucina sull'Echo (serve una build con log dei tempi); `dumpsys meminfo` è stato preso su Home.
- Wi-Fi debole vero: l'Echo oggi è sul 5 GHz a −53 dBm; i numeri del 2,4 GHz sono una stima. Per misurarli senza toccare il ripetitore:
  `adb shell cmd wifi status` + `curl` sull'Echo durante una giornata, o forzare il BSSID `…:ad` (cambia la rete dell'Echo: chiedere prima).
- Il server spento davvero: simulato con una porta chiusa sullo stesso host (ufw scarta → 4,0 s, come per un host spento senza ARP; con l'host acceso
  e il processo giù la porta di Docker potrebbe rispondere RST e fallire subito).
