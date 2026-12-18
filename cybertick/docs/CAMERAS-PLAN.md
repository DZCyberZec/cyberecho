# Telecamere: piano (12 nov 2026)

Pagina Telecamere di PAGES-SPEC §3 per 2 × **Osaio K1** (GNCC, esterne, pan/tilt + faro), **firmware 7.3.77** su tutte e due:
- **Ingresso**: 192.168.1.7, id `ingresso`;
- **Retro**: 192.168.1.14, id `retro`.

I nomi sono già quelli dell'app Osaio.
Stato: **preparato, niente avviato**. Nessuna scrittura su HA, nessun contatto con il cloud Osaio.

## 1. Cosa abbiamo scoperto (verificato)

**Le telecamere** (sondaggio solo lettura da cyberhub, 12 nov):

| IP | MAC | Ping | Porte TCP locali |
|---|---|---|---|
| 192.168.1.7 (Ingresso) | `2c:05:47:28:24:47` | ok, 6–118 ms | tutte **rifiutate** |
| 192.168.1.14 (Retro) | `2c:05:47:26:3b:73` | ok, 12–83 ms | tutte **rifiutate** |

- Porte provate: 80, 88, 443, 554, 6668, 8000, 8080, 8554, 8899, 9527, 10554, 34567. Tutte rispondono con RST: non c'è nessun servizio in ascolto, quindi non è un firewall.
- ONVIF WS-Discovery (3702/udp, multicast e unicast): nessuna risposta.
- Il prefisso MAC `2C:05:47` è di Shenzhen Phaten Tech (modulo Wi-Fi). Entrambe passano dal dongle `wlx…` di cyberhub (il ripetitore AriHome è la stessa rete).
- **Conclusione: le K1 non hanno RTSP né ONVIF locali.** Serve **BombeCam**: il cloud Osaio fa solo da tramite (login, avvio della sessione WebRTC, comandi), mentre il video arriva diretto in LAN.

**BombeCam** (https://github.com/Fever-r/BombeCam, v1.0.0 e 1.0.1-beta.1; letti README, deploy/, `mqtt_discovery.go`, `snapshot.go`, `pkg/bridge`):
- **Autenticazione**:
  - verso Osaio: email, password e prefisso del paese (39), con l'app ID e la chiave server firmati dentro l'immagine pubblicata (non stanno nel sorgente);
  - verso la camera: nessuna credenziale; WebRTC avviato dal cloud;
  - pagina web propria con un amministratore (`BOMBECAM_ADMIN_PASSWORD`).
- **Un solo spettatore per login**: se l'app Osaio guarda in diretta con lo stesso login, il video di BombeCam si ferma. Il README raccomanda un **secondo login Osaio** con le camere condivise.
- **Video**:
  - nessuna ricodifica: il pubblicatore nativo ricostruisce **H.264** e lo pubblica su MediaMTX (RTSP/HLS/WebRTC);
  - l'SDP di Osaio dice sempre "H265", ma sulla WS03 dentro c'è H.264.
- **Rischio K1**: alcune camere GNCC mandano **H.265 vero** e lì BombeCam non produce fotogrammi (issue #5, #6, #10, #12, aperte).
  - Un utente: «stesso errore con GC2 e **K1-PRO**» in 1.0.1-beta; a lui funziona solo il firmware 7.1.76, non 7.3.75/7.1.44.
  - La PR #11 (non unita) aggiunge HEVC→H.264 con libx264.
- **Firmware 7.3.77 (il nostro): segnalato come NON funzionante, nessuna segnalazione positiva.** Fonti, issue di Fever-r/BombeCam lette il 12 nov:
  - **#5**: GNCC GC3 con **firmware 7.3.77**, BombeCam v1.0.0. Connessione Direct LAN, tracce H265/AAC, audio sì, **nessun fotogramma video**.
  - **#5 e #6**, commento di robsonala (v1.0.1-beta, GC2 e **K1-PRO**): «Works: 7.1.76 / Do not work: 7.3.75 / 7.1.44».
  - **#5**, balaji-sunku: GC3 fw 7.3.49, anche con 1.0.1-beta.1 nessun fotogramma; con `BOMBECAM_PUBLISHER=ffmpeg` FFmpeg dà «data partitioning is not implemented». Il firmware non si cambia dall'app.
  - **#6**: T1 Pro fw 7.3.37, stesso sintomo.
  - **PR #11** (robsonala, aperta, «Fix for firmware 7.3.75 and 7.1.44»): transcodifica HEVC→H.264. Non provata su 7.3.77, ma è la stessa serie 7.3.x.
  - **Conclusione**: tutta la serie 7.3.x è guasta in tutte le segnalazioni. **Ci aspettiamo l'esito C**: con l'immagine ufficiale le K1 molto probabilmente non danno video. La prova del §5 resta l'unica certezza (nessuno ha provato una K1 7.3.77, né la beta su 7.3.77).
- **Istantanee**: FFmpeg, un fotogramma dall'RTSP locale, cache di 4 s, porta 8655 (solo `/api/v1/cameras/<id>/snapshot.jpg`).
- **MQTT discovery**: `switch.<cam>_spotlight`, `button.<cam>_pan_left|pan_right|tilt_up|tilt_down` (400 ms), `select.<cam>_night_vision`, `binary_sensor.<cam>_stream_online`, più status light, motion/sound detection e diagnostica. I comandi passano dal cloud (~1 s). La K1 è mappata con pan/tilt e faro. Nessun evento di movimento.
- **Info sul flusso**: `GET 127.0.0.1:8654/api/v1/integrations/frigate` → `video{width,height,fps,profile,level}`.

**cyberhub**:
- i5-4590T 4c/4t, 15,5 GB RAM (12 liberi), carico 0,2, 416 GB liberi. Rete solo Wi-Fi (`eno1` giù).
- **Porte occupate**: 8888 SearXNG, 18554/18555 go2rtc di HA, 8088/8099/8123/9090/9555/10200/10300.
- **Libere**: 8554, 8000/8001, 8889, 8890, 8189, 9997, 8654, 8655, 1883.
- **HA 2026.11.0** in Docker (niente add-on): **nessuna integrazione MQTT**, nessun broker. Sola lettura `/api/config`.
- **ufw**: deny in entrata tranne le regole note; per BombeCam niente è aperto.

**Echo cucina** (lineage_athena, MT8183, Android 11 a 32 bit; `media_codecs_mediatek_video.xml` letto via adb):
- decoder hardware **AVC e HEVC, massimo 2048×1088**;
- quindi H.265 non è il problema, la **risoluzione** sì: se la K1 manda 2304×1296 (tipico "2K/3MP"), si va sul decoder software, troppo lento → serve una copia 720p.

## 2. Porte (decisione)

SearXNG resta su 8888. **L'HLS di BombeCam va su 8890**: 8889 è già il WebRTC di MediaMTX, quindi l'8889 proposto non va bene.

| Servizio | Porta | Chi entra |
|---|---|---|
| RTSP (MediaMTX) | 8554/tcp | LAN (ufw) |
| HLS (MediaMTX) | **8890**/tcp | LAN (ufw) |
| RTP/RTCP RTSP-UDP | 8000/8001 udp | nessuno (l'Echo usa TCP) |
| WebRTC | 8889/tcp, 8189/udp | solo locale |
| API MediaMTX | 127.0.0.1:9997 | locale |
| BombeCam web/API | 127.0.0.1:8654 | locale (tunnel SSH per la pagina) |
| Istantanee | 8655 | locale (le prende cucina-app) |
| Mosquitto | 127.0.0.1:1883 | locale (HA e BombeCam in rete host) |

La lettura dalla LAN richiede l'utente `bombecam` con una password generata: è in `mediamtx.yml` e in `cucina-app/devices-secrets/bombecam.pw`, cioè `/run/bombecam_pw` nel container.

## 3. Preparato su cyberhub (`/opt/cyberecho/bombecam/`, NON avviato)

- `docker-compose.yml`, con immagini fissate per digest e già scaricate:
  - `bombecam-gateway:1.0.1-beta.1@sha256:8683…`, `mediamtx:1.9.3@sha256:e3e9…`, `eclipse-mosquitto:2.0.18@sha256:d12c…`;
  - tutte in rete host, con mem_limit 400/200/64 MB e log a rotazione.
- `mediamtx.yml` (600, root): quello upstream con HLS su `:8890` e l'utente di lettura `bombecam`.
- `mosquitto/mosquitto.conf`: listener solo su `127.0.0.1:1883`, senza anonimi. `mosquitto/passwd` è hashato (utente `cyberecho`).
- File di segreti, tutti 600 e generati sul posto, mai stampati:
  - `admin.env`: admin della pagina BombeCam;
  - `mqtt.txt`: utente e password MQTT per HA e BombeCam;
  - `osaio.env`: **vuoto**, da riempire.
- `set-osaio-login`: chiede email e password con `read -rs` e scrive `osaio.env` (600). Rifiuta l'apice `'`; il `$` resta letterale (provato).
- `cucina-app/devices-secrets/bombecam.pw`: password di stream scritta (backup `.bak-20261112-cams` del file vuoto).
- Copia dei template senza segreti sul Mac: `Amazon-CyberEcho/bombecam/`.

## 4. Cosa serve dall'utente (minimo)

1. **Login Osaio**, consigliato il **secondo login**:
   - nell'app Osaio crea un account `tuonome+cams@…`;
   - da quello principale condividi le 2 K1 (camera → Impostazioni → Condividi);
   - poi dal Mac lancia `ssh -t -i ~/.ssh/cyberecho_home cyberzec@192.168.1.70 /opt/cyberecho/bombecam/set-osaio-login`.
   - Con il login principale funziona lo stesso, ma la diretta dell'app ferma l'Echo. Mai password in chat.
2. ~~Firmware~~ (7.3.77) e ~~nomi~~ (Ingresso/Retro): già ricevuti.
3. **Decidere sul piano C** (§6), visto che 7.3.77 è nella serie guasta. L'opzione realistica è chiedere upstream, commentando la PR #11 o la issue #5, una build ufficiale con l'HEVC; lo può fare l'utente con il suo account GitHub.
4. **Prenotazione IP sul router** (DHCP statico):
   - nel pannello del router (di solito `http://192.168.1.1`) cerca *DHCP / LAN / Prenotazione indirizzi / IP statico*;
   - aggiungi `2c:05:47:28:24:47` → `192.168.1.7` (Ingresso) e `2c:05:47:26:3b:73` → `192.168.1.14` (Retro), poi salva;
   - non serve riavviare le camere. Se il router chiede un nome: `k1-ingresso`, `k1-retro`.
5. **OK** (al momento del test) per muovere le camere e accendere il faro una volta per camera.
6. **Più avanti, OK per l'unica scrittura su HA**: aggiungere l'integrazione MQTT (broker 127.0.0.1:1883, credenziali in `mqtt.txt`).

Già noti, non servono: numero di camere (2), modello (K1), stessa rete (sì).

## 5. Avvio e verifica della K1 (coordinatore, con l'utente presente)

1. **Avvio**:
   - `cd /opt/cyberecho/bombecam && flock /tmp/cyberecho-deploy.lock docker compose up -d`;
   - ufw: `sudo ufw allow from 192.168.1.0/24 to any port 8554,8890 proto tcp comment 'bombecam LAN'`;
   - poi `sudo ufw allow from 192.168.1.7 proto udp comment 'k1 webrtc'` e lo stesso per `.14`. Il WebRTC delle camere arriva su porte UDP casuali; senza queste regole si rischia "Relayed via Osaio".
2. **Iscrizione**:
   - tunnel `ssh -L 8654:127.0.0.1:8654 …`, poi `http://127.0.0.1:8654` (admin da `admin.env`);
   - spunta le 2 camere e controlla che gli stream siano `ingresso` e `retro` (BombeCam li ricava dal nome Osaio; altrimenti rinominali nella scheda Cameras);
   - Integrazioni → Snapshots on, MQTT 127.0.0.1:1883 `cyberecho`.
3. **Stream e codec**:
   - `docker compose logs gateway | grep -E 'track video|publishing|media path'` deve dire *direct on your local network*;
   - `curl -s 127.0.0.1:9997/v3/paths/list` → `ready:true` e i tracks;
   - `curl -s 127.0.0.1:8654/api/v1/integrations/frigate`, campo `video` (L×A, fps, profilo);
   - `docker compose exec gateway ffprobe -v error -rtsp_transport tcp -show_entries stream=codec_name,width,height,avg_frame_rate -of compact rtsp://127.0.0.1:8554/<stream>`.
   - **Esito A**: H.264 ≤2048×1088 → riproduzione diretta. **Esito B**: H.264 più grande → copia 720p (§6). **Esito C**: nessun fotogramma (`ready:false`) = H.265 vero → §6 piano C.
4. **Istantanee**: `time curl -s -o /dev/null -w '%{http_code}' 127.0.0.1:8655/api/v1/cameras/<stream>/snapshot.jpg` (obiettivo ≤3 s).
5. **PTZ e faro** (con l'OK dell'utente): un tasto per direzione e il faro on/off dalla pagina BombeCam; misurare il tempo di risposta (~1 s atteso). Mai da test automatici.
6. **Latenza**: puntare la camera su un telefono con il cronometro e confrontarlo con VLC sul Mac (`rtsp://bombecam:<pw>@192.168.1.70:8554/<stream>`, TCP) e poi con l'Echo. Obiettivo ≤1,5 s su RTSP; HLS (segmenti da 1 s) sarà ~3–4 s.
7. **Echo**: prova in CyberTick (W3) con lo stream reale; con `adb logcat | grep -i -E 'MediaCodec|OMX.MTK'` controllare che usi `OMX.MTK.VIDEO.DECODER.AVC` e non un decoder software.
8. **Carico**: `docker stats --no-stream` e `top` con 2 stream aperti e con la griglia in aggiornamento.

## 6. Piani di riserva e CPU (stime, da misurare al passo 8)

| Caso | Cosa | CPU i5-4590T |
|---|---|---|
| A: H.264 ≤1088p | remux puro (BombeCam → MediaMTX) | ~1–3% per stream; RAM ~150–250 MB in tutto |
| Istantanee | 1 decodifica FFmpeg per camera ogni ≥4 s, solo a pagina aperta | ~5–10% di un core per 2 camere |
| B: H.264 >1088p | percorso MediaMTX `<stream>_720` con `runOnDemand` FFmpeg (scale 1280×720, libx264 ultrafast/zerolatency; immagine `mediamtx:1.9.3-ffmpeg`), solo quando la diretta è aperta | ~0,5–0,8 core per camera; una diretta alla volta |
| C: H.265 vero (**atteso con 7.3.77**) | 1) provare `bombecam-gateway:1.0.0`; 2) chiedere upstream una beta con PR #11 (la build propria non ha app ID e chiave: non le estraiamo noi); non c'è un rimedio solo nostro: se BombeCam non pubblica niente, non c'è un flusso da transcodificare | con la PR #11 (HEVC→H.264 dentro BombeCam): ~0,8–1,2 core per camera, 24/7 finché la sessione è aperta |
| Frigate (dopo) | rilevamento solo sul flusso ridotto 640×360 a 5 fps, con gating sul movimento. HD 4600 (Haswell) non supporta OpenVINO GPU, quindi è CPU | ~1–1,5 core per 2 camere: da misurare prima di decidere |

- La sessione di BombeCam resta aperta 24/7 per ogni camera iscritta: ~1,5–4 Mbit/s ciascuna sul dongle Wi-Fi, che porta anche la voce. Se pesa, si iscrive la camera ma si ferma con **Stop cameras** fuori dalla pagina (da valutare).
- La cache delle istantanee di BombeCam è di 4 s: la griglia "ogni 2 s" della spec in pratica cambia immagine ogni ~4 s. Accettabile; altrimenti FFmpeg in cucina-app (no).

**Profilo** (template `Amazon-CyberEcho/bombecam/profile-cameras.json`, anche in `/opt/cyberecho/bombecam/`; da copiare in `devices/cucina.json` in W1):
```json
"cameras":[{"id":"ingresso","name":"Ingresso","stream":"ingresso","ptz_prefix":"button.ingresso_","spotlight":"switch.ingresso_spotlight","online":"binary_sensor.ingresso_stream_online","motion":"binary_sensor.ingresso_person_occupancy"},
           {"id":"retro","name":"Retro","stream":"retro","ptz_prefix":"button.retro_","spotlight":"switch.retro_spotlight","online":"binary_sensor.retro_stream_online","motion":"binary_sensor.retro_person_occupancy"}]
```
Gli entity_id seguono il nome del dispositivo in MQTT: vanno verificati in W1.

## 7. Ordini di lavoro (pagina Telecamere, §3)

In ordine. S = ≤½ giornata, M = ~1 giornata, L = di più.

| # | Chi | Cosa | Taglia | Dipende da |
|---|---|---|---|---|
| W0 | coord. + utente | Avvio, iscrizione, verifica §5; decidere A/B/C | S | punti 1–5 di §4 |
| W1 | coord. (OK utente) | Integrazione MQTT in HA, controllo degli entity_id e del profilo `cameras` in `devices/cucina.json` (flock, backup) | S | W0 |
| W2 | server | `cucina-app/cameras.py` + test (mock nel `tools/mock_backend.py`) | M | W0 |
| W3 | app | `ui/Cameras.kt` griglia + diretta | M–L | W2 |
| W4 | app | Voce: `open_screen` già c'è («mostra le telecamere»); nient'altro | — | — |
| W5 | server/ops | Solo se esito B/C: percorso `_720` on-demand e `hls`/`rtsp` del profilo che puntano lì | S–M | W0 |
| W6 | dopo | Frigate (config generata da BombeCam) → `binary_sensor.<cam>_person_occupancy`; `ui/MotionPopup.kt` (420×300, 1 istantanea/s, 30 s, ≤1 ogni 2 min) | L | misura CPU |

**W2 `cameras.py`**:
- `GET /cameras`: `{id,name,online,spotlight,ptz,rtsp,hls,snapshot}`, URL con le credenziali lette da `/run/bombecam_pw`, solo per i device con `cameras` nel profilo;
- `GET /cameras/{id}/snapshot.jpg`: proxy di `127.0.0.1:8655`, cache 2 s, timeout 4 s → 504;
- `POST /cameras/{id}/ptz {"dir"}` → `button.press` su `ptz_prefix+pan_left|…`;
- `POST /cameras/{id}/spotlight {"on"}` → `switch.turn_on/off`;
- `online` da `binary_sensor.<cam>_stream_online`;
- nei test HA è finto (regola: niente azioni vere).

**W3 griglia**:
- 2 tile 608×342, nome, pallino online e "Faro" 88 h;
- istantanee ogni 2 s con dissolvenza di 300 ms, senza nero;
- stati "Non in linea" e "Riprova".

**W3 diretta**:
- Media3 1.9.4 `RtspMediaSource.Factory().setForceUseRtpTcp(true)` con l'URL `rtsp://bombecam:<pw>@…:8554/<stream>` (Media3 legge le credenziali dall'URL);
- `DefaultLoadControl` 300/1500/200/300;
- se dopo 5 s non c'è un fotogramma, si passa a HLS `http://…:8890/<stream>/index.m3u8` con l'header `Authorization: Basic` (via `DefaultHttpDataSource.Factory().setDefaultRequestProperties`);
- l'ultima istantanea resta sotto finché arriva il primo fotogramma; cielo in pausa;
- D-pad 104 (tenuto premuto ripete ogni 600 ms), faro, muto; chiusura dopo 3 min; il player viene rilasciato all'uscita.

## 8. Rischi

1. **K1 7.3.77 senza video con BombeCam**: rischio molto alto. Il 7.3.77 è segnalato guasto (issue #5) e tutta la serie 7.3.x lo è (#5, #6, K1-PRO). Il piano C dipende da upstream: una build con la PR #11 e con app ID e chiave ufficiali. Senza di quella, la pagina Telecamere resta bloccata. Conviene fare W2/W3 solo dopo la prova §5.
2. **Risoluzione >2048×1088**: senza transcodifica l'Echo va sul decoder software. Il piano B costa ~0,5–0,8 core durante la diretta.
3. **Dipendenza dal cloud Osaio**: se Osaio cambia app ID o chiave, smettono di funzionare login e nuove sessioni finché BombeCam non si aggiorna. Anche PTZ e faro passano dal cloud (~1 s).
4. **Login condiviso**: con l'account principale, la diretta dall'app interrompe l'Echo.
5. **Wi-Fi**: cyberhub e camere sono tutti su Wi-Fi (ping fino a 118 ms). 2 stream 24/7 più la voce sul dongle.
6. **Progetto giovane**: v1.0.x, 11 issue aperte, un solo modello testato. Immagine fissata per digest; aggiornare solo dopo aver riprovato.

## 9. Prova dal vivo (12 nov, 13:22–13:25): BLOCCATA AL LOGIN

**Cosa è stato fatto:**
- **ufw**: backup in `/root/ufw-backup-20261112-cams/`. Regole aggiunte:
  - [8] `8554,8890/tcp` da 192.168.1.0/24;
  - [9] e [10] UDP da 192.168.1.7 e da 192.168.1.14.
  - Restano attive anche con lo stack fermo; non c'è niente in ascolto.
- **Avvio**: `docker compose up -d`, partiti tutti e tre i container. MediaMTX ascolta su :8554 / :8890 / :8889 / 127.0.0.1:9997, Mosquitto su 127.0.0.1:1883. Il gateway usa la chiave e l'app ID integrati e la regione **eu** (`app-eu.osaio.net`).
- **Bug di BombeCam**:
  - `BOMBECAM_ADMIN_PASSWORD` crea il profilo cifrato *prima* del login da env, quindi `OSAIO_EMAIL/PASSWORD` vengono ignorati («no Osaio login saved; awaiting sign-in»);
  - il login si fa allora con `POST /api/v1/accounts/signin` sull'API locale: prima un `GET /api/v1/auth/csrf` (cookie + `X-CSRF-Token`, `Origin: http://127.0.0.1:8654`), poi email, password e country 39 letti da `osaio.env`;
  - script temporaneo, cancellato.
- **Esito, 1 solo tentativo** (niente di più, per non rischiare un blocco dell'account): **401 `invalid_credentials`**, «Osaio rejected the sign-in».
  - BombeCam lo dà quando Osaio risponde `code≠1000` a `/v2/login/login`, ma il codice non lo registra nei log.
  - Il file ha email (23 caratteri, gmail) e password (11) senza apici né spazi, quindi il formato è a posto.
- **Stack fermato** (`docker compose stop`): nessun altro contatto con Osaio.
- Mai arrivati a camere, video, istantanee, latenza, CPU o Echo. Nessun PTZ, nessun faro, nessuna scrittura HA.

**Cause probabili**, in ordine:
1. password o email del login secondario sbagliate;
2. account creato con «Accedi con Google/Apple», quindi senza password Osaio;
3. account nuovo non ancora confermato o mai entrato nell'app;
4. verifica in due passaggi attiva (homey-osaio dice che con 2FA non funziona);
5. meno probabile: chiave o app ID integrati superati (la beta è del 9 ott; il 7 nov la PR #13 lavorava ancora sulla regione EU).

**Cosa deve fare l'utente**:
- entrare nell'app Osaio *con il login secondario* (email + password, non Google) e controllare che veda le 2 K1 e che non chieda codici;
- poi rifare `set-osaio-login`.
- Attenzione: secondo homey-osaio un login sposta la sessione, quindi entrare sul telefono con il secondario fa uscire il principale da quel telefono.

**Per ripartire (coordinatore)**:
- `docker compose start` e di nuovo `POST /api/v1/accounts/signin` come sopra;
- poi `GET /api/v1/inventory/discover`, `POST /api/v1/inventory/enroll` e i passi §5.3–8;
- se il video non arriva: `docker compose stop` e la bozza qui sotto.

**Bozza di commento per upstream** (PR #11 o issue #5; da completare con il log, togliendo uuid ed email):
```
Hi, thanks for BombeCam and for PR #11. Data point for the 7.3.x firmware line:
two GNCC K1 (outdoor PTZ), firmware 7.3.77 on both, EU region, Docker
ghcr.io/fever-r/bombecam-gateway:1.0.1-beta.1 on Linux amd64, Direct LAN.
Result: <"Waiting for the first video frames", MediaMTX path ready:false, 0 tracks / or: works>.
Relevant gateway.log lines (IDs redacted):
<paste>
Issue #5 reports the same firmware (7.3.77, GC3) without frames. Would it be possible to
publish a test image with PR #11 (or native HEVC publishing) so we can confirm it on K1 7.3.77?
Happy to test and report back. Thanks!
```

## 10. Alternative per video o istantanee dalle K1 7.3.77

| Progetto | Cosa fa | K1 | Note |
|---|---|---|---|
| **Davitekk/osaio-ha** (github.com/Davitekk/osaio-ha, MIT, ultimo push 4 set) | Bridge Go con WebRTC Osaio → **ffmpeg `-c:v copy`** → MediaMTX RTSP `:8600`, **H.265 senza ricodifica**, più l'integrazione HA (camera, sensori, switch motion/sound) | «**Confirmed on K1** and T1 Pro» (firmware non dichiarato) | È la strada più promettente per la serie 7.3.x: pubblica l'HEVC vero, mentre BombeCam lo tratta come H.264. L'Echo decodifica HEVC in HW fino a 2048×1088. PTZ e faro ancora TODO, ma restano possibili via BombeCam (solo i comandi). App ID e segreto stanno nel sorgente pubblico: li usa l'utente, non noi. Solo bridge + RTSP, senza HACS: zero scritture HA. |
| **mxve/osaio-camera-proxy** (Rust, 2 stelle) | Login Osaio, poi `GET /cameras/<id>/stream/video` in MPEG-TS e audio AAC separato | non verificata (solo GC3) | App ID e segreto vanno presi dall'app Android a mano; progetto minimo. |
| **Firmware alternativo** (michelostojski/akost-firmware per GNCC GK2 su Anyka AK39EV330; LarzVader/gncc-gc3-rtsp, gncc-gt1-pro-rtsp) | RTSP/ONVIF locale da microSD, niente cloud | **K1 non supportata** (SoC da verificare) | Solo se il SoC della K1 coincide; rischio di bloccare la camera e perdere la garanzia. Ultima scelta, con OK esplicito. |

**Raccomandazione**:
- Primo passo: sistemare il login e provare BombeCam (§5), perché ha già i comandi e l'MQTT.
- Se non arrivano fotogrammi, è la strada più rapida e senza ricodifica: **osaio-ha bridge** in un container a parte (porta 8600, solo LAN, stesso login secondario; un login per volta, quindi BombeCam va fermato o tenuto solo per i comandi), poi RTSP H.265 → Echo.
- Se la risoluzione supera 2048×1088, transcodifica 720p on-demand (piano B, ~0,8–1,2 core perché la decodifica HEVC è software).

### 9b. Secondo tentativo (12 nov ~14:05): Osaio chiede la VERIFICA (2FA / nuovo dispositivo)
- **Retry unico**, con il traffico HTTPS del gateway fatto passare da un proxy locale di diagnosi:
  - `diag-mitm/` + `docker-compose.diag.yml`, temporanei;
  - stampa solo il codice e i campi non segreti della risposta di login, mai token o richiesta.
- **Risposta di Osaio** a `/v2/login/login`: **http 200, `code=1077`, msg vuoto**. Chiavi in `data`:
  - `api_token, refresh_token, uid` (non stampati);
  - `two_factor_default, two_factor_methods, register_country, residue_degree, can_login_time, expire_time, delete_status, isdebug`.
  - Subito dopo l'utente ha ricevuto **un codice via e-mail** da Osaio.
  - **Significato: password giusta, ma l'account richiede la verifica in due passaggi / del nuovo dispositivo.**
- **BombeCam non gestisce il 1077** (tratta ogni codice ≠1000 come password sbagliata) e non ha un'API per inviare un codice e-mail. Nemmeno osaio-ha, homey-osaio o osaio-camera-proxy la gestiscono: tutti si aspettano `1000`. homey-osaio lo dice: «2FA is not yet supported, so make sure that's disabled for your second account».
- **Soluzione**:
  - l'utente **disattiva la verifica in due passaggi del login secondario** nell'app Osaio (Account/Profilo → Sicurezza → Verifica in due passaggi o Verifica accesso → off);
  - il codice e-mail ricevuto non serve: non va dato a nessuno;
  - poi **un solo** nuovo tentativo, con il proxy di diagnosi (ora stampa anche `two_factor_*`, `residue_degree`, `can_login_time`), e di nuovo lo stack fermo se fallisce.
- **Stato**: stack fermo; container `bc-mitm` rimosso; override di diagnosi e CA mitm in `/opt/cyberecho/bombecam/diag-mitm/` (700). Si cancellano dopo il login riuscito.

### 9c. Login riuscito e prova del video (12 nov ~14:06–14:12): NESSUN FOTOGRAMMA (esito C confermato)
- **Login**:
  - con la 2FA spenta, retry unico tramite proxy: `code=1000`, `residue_degree 0`, `can_login_time 0`, `register_country 39`;
  - proxy e CA **rimossi** (`diag-mitm/`, `docker-compose.diag.yml` cancellati), gateway ricreato senza proxy.
- **Scoperta**:
  - **Ingresso** e **Retro**, modello `K1_A3G1R1`, online;
  - iscritte con `POST /api/v1/inventory/enroll {"camera_ids":[…]}`;
  - stream `ingresso` e `retro`.
- **Sessione**:
  - media **direct on your local network** (camera .7 e .14, candidati host);
  - `track video/H265 pt=127` e `track audio/AAC`, «audio track received» (AAC 16 kHz mono, un pacchetto ogni 61 ms);
  - arrivano i sender report video;
  - **MediaMTX dopo ~2 min: `ready=false`, `tracks=[]`, `bytesReceived=0`** per tutte e due.
- **Con `BOMBECAM_PUBLISHER=ffmpeg`** (70 s): ~1400 «[h264] no frame!» e ~1200 «data partitioning is not implemented».
  - Il flusso è **HEVC vero**, che BombeCam ricostruisce come H.264 (in H.264 i tipi NAL 2–4 sono "data partitioning"; con un header HEVC letto come H.264 escono proprio quelli).
  - Stesso quadro della issue #5 (GC3 7.3.77 / 7.3.49).
- **Falso allarme**: «Osaio app is watching with the same login». L'"altro viewer" ha lo stesso ssrc audio della nostra sessione, quindi è un'eco della nostra SdpAnswer, non l'app.
- **Non misurabili senza video**: risoluzione, fps, bitrate, istantanea, latenza, Echo.
- **Risorse a vuoto, con 2 sessioni aperte**: gateway 3,1% CPU e 10 MB; MediaMTX 7 MB; Mosquitto 0,6 MB.
- **Stack FERMO** (`docker compose stop`): login e iscrizioni restano nel profilo cifrato (volume `gateway_state`).
- **Evidenza** (redatta, senza id, email e session id): `/opt/cyberecho/bombecam/evidence-20261112.log` (600) e una copia in scratchpad `bombecam-evidence-20261112.log`.
- Non fatto: PTZ, faro, scritture su HA.

**Commento per upstream** (pronto; da pubblicare sulla PR #11, con un rimando alla #5):
```
Hi, thanks for BombeCam and for PR #11. Another data point for the 7.3.x line, now on K1:

- 2x GNCC K1 (outdoor PTZ), model code K1_A3G1R1, firmware 7.3.77 on both
- BombeCam 1.0.1-beta.1, Docker (ghcr.io/fever-r/bombecam-gateway, linux/amd64), MediaMTX 1.9.3
- EU region, dedicated second Osaio login with shared cameras, media path: direct on the local network

Native publisher: "track video/H265 pt=127", "track audio/AAC", "audio track received",
"the camera sends sender reports for its video", but after ~2 minutes MediaMTX shows
ready=false, tracks=[], bytesReceived=0 for both paths (viewer stuck on waiting for frames).

With BOMBECAM_PUBLISHER=ffmpeg, in 70 s FFmpeg logs ~1400 "[h264] no frame!" and ~1200
"[h264] data partitioning is not implemented", i.e. the payload looks like real HEVC
parsed as H.264 - same as issue #5 (GC3 on 7.3.77 / 7.3.49).

Would you consider publishing a test image with PR #11 (HEVC -> H.264) or with native HEVC
publishing (copy H.265 to RTSP)? I'm happy to test it on both K1 and report back.
Redacted logs available on request. Thanks!
```

### 9d. Valutazione di Davitekk/osaio-ha (non installato)
- **Perché dovrebbe funzionare dove BombeCam no**: il bridge (`bridge/src`, Go con pion/webrtc v4) manda l'RTP H.265 (pt 127) a FFmpeg con un SDP `H265/90000`. FFmpeg usa il suo depacchettizzatore HEVC (RFC 7798, FU tipo 49) e ripubblica **`-c:v copy`** su RTSP. Niente ricostruzione H.264, quindi l'HEVC vero passa. README: «Confirmed on K1» (firmware non dichiarato).
- **Cosa non va preso così com'è**: `install.sh` installa FFmpeg con apt, scarica *l'ultima* MediaMTX, crea servizi systemd in `/opt/osaio` e mette le credenziali in `/etc/osaio/osaio.env`.
- **Proposta, il minimo**:
  - compilare `bridge/src` da un commit fissato in un container (golang → alpine+ffmpeg, rete host);
  - pubblicarlo sulla **nostra** MediaMTX (`-rtsp-base rtsp://127.0.0.1:8554`; path per uuid, poi alias `ingresso`/`retro` in `mediamtx.yml`);
  - stesso `osaio.env` (**nessuna credenziale nuova**, stesso login secondario).
- **Limiti**:
  - nessun PTZ e nessun faro: TODO nel progetto; restano possibili via BombeCam solo per i comandi, se non si contendono la sessione;
  - un login alla volta: BombeCam va tenuto fermo, o solo controlli, da provare;
  - progetto con 0 stelle, ultimo commit del 4 set; contiene app ID e segreto Osaio nel sorgente;
  - una sessione 24/7 per camera, oppure on-demand da aggiungere.
- **Echo**: l'RTSP sarà H.265 e l'Echo ha HEVC hardware fino a 2048×1088. Se la K1 manda di più, transcodifica 720p on-demand (piano B, ~0,8–1,2 core).
- **Serve l'OK** prima di compilarlo ed eseguirlo: codice di terzi che fa login con l'account secondario.

## 11. Telecamere LIVE con osaio-ha (12 nov, 14:13–14:50) [FATTO, provato sull'Echo vero]

**Architettura:**
- Echo → **MediaMTX** (8554 RTSP / 8890 HLS fmp4, utente `bombecam`) ← **osaio bridge** (`/opt/cyberecho/osaio-bridge/`) ← WebRTC LAN ← K1.
- Snapshot: Echo → cucina-app `GET /api/v1/cameras/<id>/snapshot.jpg` → bridge `127.0.0.1:8601/snapshot/<id>.jpg`.
- **BombeCam spento** (gateway e mosquitto dietro il profilo compose `bombecam`, per non contendere il login). Di BombeCam resta solo il servizio `mediamtx`, nello stesso compose.

**osaio bridge**:
- Sorgente: Davitekk/osaio-ha, tag **v0.2 = `5aeb46d`**, compilato da sorgente (`golang:1.27-alpine` → `alpine:3.22`+ffmpeg), immagine `osaio-bridge:v0.2-cyberecho`.
- Revisione del codice:
  - contatta solo `global.osaio.net`, `app-eu.osaio.net`, `wss://ali-wss-eu.osaio.net`; nessuna telemetria;
  - **app ID e segreto Osaio hard-coded** in `cloud.go`, come nel sorgente pubblico upstream;
  - nei log c'è l'uid dell'account (solo locale);
  - FFmpeg riceve l'RTP H.265 in locale e lo ripubblica `-c:v copy`.
- **`main.go` riscritto da noi** (gli altri file sono upstream, invariati):
  - un solo login (stesso `osaio.env`, nessuna credenziale nuova);
  - sessione per camera **solo su richiesta**: se c'è un lettore su MediaMTX, un `runOnDemand` (`wget …/hold/<id>`) o uno snapshot (lease di 20 s);
  - stop dopo 15 s senza richieste;
  - snapshot con `-skip_frame nokey` (solo IDR, altrimenti grigio), 960 px, cache 3 s;
  - se Osaio rifiuta il login esce e **non riprova** (`restart: on-failure`, exit 0); re-login al massimo ogni 5 min;
  - test `slug`; `go vet` e `go test` girano nel build.
- MediaMTX passato a `1.9.3-ffmpeg` (per `wget`), con:
  - `hlsAlwaysRemux: no`: un muxer sempre acceso conta come lettore e terrebbe le camere accese;
  - `hlsVariant: fmp4`: l'HEVC non va in MPEG-TS;
  - path `ingresso`/`retro` con runOnDemand (start timeout 25 s, chiusura dopo 10 s).
  - Backup: `mediamtx.yml.bak-20261112-cams`, `docker-compose.yml.bak-20261112-cams`.

**Misure:**

| | Ingresso | Retro |
|---|---|---|
| Codec | HEVC Main, 1920×1080, 15 fps, yuv420p | uguale |
| GOP | ~2 s | ~2 s |
| Bitrate | ~490 kbit/s | ~510 kbit/s |
| Audio | non inoltrato (il bridge lo scarta) | — |

- **Echo**:
  - decoder **hardware `OMX.MTK.VIDEO.DECODER.HEVC`** (dumpsys media.resource_manager), dentro il limite di 2048×1088;
  - **nessuna transcodifica** necessaria;
  - `media.codec` ~6% CPU, sistema ~90% idle.
- **cyberhub con 2 sessioni attive**: bridge 4–6% CPU e 52 MB; MediaMTX 0,5% e 11 MB; cucina-app 25 MB.
  - A riposo nessuna sessione e nessun traffico Wi-Fi verso le camere (verificato «nobody watching: stopping» ~20 s dopo la chiusura).
- **Tempi**:
  - snapshot a freddo ~6–8 s (prima 503 «starting»), poi 2–10 ms dalla cache; refresh reale ~3–5 s;
  - RTSP a freddo (ffprobe) 4 s;
  - **live dalla griglia (calda): primo fotogramma ≤2 s**;
  - **a voce, a freddo: video ~7–9 s** dalla fine della frase, sempre in RTSP (fallback HLS dopo 12 s a freddo, 5 s a caldo);
  - HLS fmp4 a freddo 7 s (latenza maggiore).
- **Latenza** (OSD della camera contro l'orologio dell'Echo, NTP, uguale a cyberhub): l'OSD è indietro di ~1–1,6 s, con troncamento al secondo. **Stima ~1–1,5 s**, se l'orologio della camera è giusto (non verificato). Serve un cronometro vero per l'obiettivo di 1,5 s.

**App (versionCode 20, release, installata sull'Echo)**: `ui/Cameras.kt`.
- **Griglia**:
  - 2 tile 608×342 con nome e pallino online;
  - snapshot ogni 2 s solo con la griglia visibile (in pausa sotto la live);
  - dissolvenza di 300 ms sopra l'immagine precedente, mai nero; skeleton finché manca la prima immagine;
  - offline = immagine grigia + «Non in linea»; server giù = «Telecamere non raggiungibili» + Riprova.
- **Live a schermo intero**:
  - cielo in pausa, keepAwake;
  - Media3 RTSP TCP, `setTimeoutMs(20 s)`, buffer 300/1500/200/300;
  - HLS con header Basic (`splitAuth`) se non arriva un fotogramma;
  - l'ultimo snapshot resta finché arriva il primo fotogramma;
  - header «‹ Telecamere», nome, ● LIVE su una sfumatura scura; nascosto dopo 5 s, un tocco lo riporta; resta visibile finché non arriva il video;
  - muto; chiusura automatica dopo 3 min; il player viene rilasciato (MediaMTX: 0 lettori subito dopo).
- **Voce**:
  - tool `show_camera {camera}` (abbina «l'ingresso», «la telecamera del retro» a id o nome del profilo);
  - «apri le telecamere» = `open_screen`, già esistente.
  - Bridge: intent `_CAMERA` (mostra/fammi vedere/fai vedere/vediamo + ingresso|retro|giardino|cortile|garage|terrazzo|balcone|entrata; **mai «apri»**, perché «apri la porta/il cancello» non sono camere); whitelist `show_camera`; risposta «Ecco la telecamera Retro.».
  - Provato con WAV iniettato «Mostra il retro.» → live del Retro.
- Niente PTZ, faro, mosquitto o scritture su HA.

**Server**:
- `cucina-app/cameras.py` + `tests/test_cameras.py` (5).
- Profilo `devices/cucina.json` + `cameras` (ingresso/retro; backup `.bak-20261112-cams`, `flock /tmp/cyberecho-profile.lock`).
- README di cucina-app aggiornato.

**Test**: cucina-app 131 OK (`python3 -m unittest discover -s tests`); cybertick 77 OK (+3 `CamerasTest`); bridge 150 OK (+ corpus e risposta `show_camera`).
- Nota: con `python3 -m unittest` dalla radice, `test_history`/`test_telegram` falliscono all'import (`from test_shopping …`). È un problema preesistente, non toccato.

**Screenshot** (scratchpad `cams/`): `echo-grid.png`, `echo-live-2s.png`, `echo-live.png`, `echo-voice-retro.png` / `-2.png`, `warm-*.png`, `cold-*.png`, `lat-echo-*.png`.

**Rischi e limiti**:
- osaio-ha dipende da app ID e segreto di un'app Osaio del 4 set: se Osaio li cambia, il login fallisce (il bridge resta giù, senza martellare).
- Un solo login: BombeCam e il bridge non vanno mai accesi insieme. Il PTZ futuro richiede di portare i comandi nel bridge (protocollo in osaio-ha `docs/PROTOCOL.md`) oppure BombeCam solo per i comandi (contesa del login da provare).
- Il backup notturno (`/usr/local/sbin/cyberecho-backup`) **non include** `/opt/cyberecho/bombecam` (osaio.env, mediamtx.yml) né `osaio-bridge`. La password di stream è comunque salvata in `cucina-app/devices-secrets`; template sul Mac. Aggiungerli è una riga, non fatto senza OK.
- Le regole ufw [8]–[10] restano (servono).
