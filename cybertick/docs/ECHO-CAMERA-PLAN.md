# Camera dell'Echo da fuori casa ("Drop In" della cucina) — studio e piano

Data: 14 nov 2026, 08:40–09:00. Fase 1: solo studio, una prova, nessuna installazione.
Legenda: [FATTO] misurato qui · [STIMA] · [DA PROVARE].

## 1. Risultato della prova: la camera funziona?

> **Aggiornamento 15 nov 16:25 (HANDOFF §12bb): FATTO A + B.** Foto con `/cucina` sul bot (solo in privato, cancellata dopo 10 min) e live H.264 nell'app Home Assistant (`camera.cucina_echo`, via MediaMTX solo su richiesta). Scelte dell'utente: niente suono, niente avviso sull'Echo, tutti i membri di CyberHouse; quindi niente banda né «Interrompi» (§5 superato su questo punto), e lo spegnimento è il tasto privacy.

> **Aggiornamento 15 nov 15:40 (HANDOFF §12ba): SÌ.** Dall'app in primo piano (CyberTick 3040, `CameraProbe.kt`, permesso CAMERA concesso da device owner) la camera consegna fotogrammi: 640x480, luminosità 15→33, varianza 674→2060, primo frame 720 ms dal comando, ~28 fps, 0 errori. Il blocco qui sotto era del client nativo: il passo 0 è chiuso, lo 0-bis non serve; si prosegue con A.

**Non ancora confermato.** L'hardware c'è e si accende, ma alla prova nessun fotogramma è arrivato al nostro programma. Quindi **nessuna immagine è stata catturata**: niente è stato salvato, mostrato o cancellato.

Cosa si sa [FATTO, letture + 2 aperture della camera]:
- **Hardware e driver**: LineageOS 18.1 (Android 11), HAL MediaTek `camerahalserver` attivo. Camera2 vede 2 id (`0` e `1`), entrambi frontali e sullo stesso sensore. È l'**OV13855**, 13 MP: array 4224x3136, BGGR, livello `LIMITED`, nessun autofocus e nessun flash.
  - Risoluzioni YUV/privato: 4224x3136, 1920x1080, 1280x720, 720x480, 640x480, 320x240 e altre.
  - Frequenze AE: 10, 15, 24 e 15–30 fps.
- **Sportellino** (`SW_CAMERA_LENS_COVER`, gpio-keys): **aperto** (`SwitchValues: 0`). Privacy (`echo_service status`): **off**. Lo sportellino è solo plastica con un sensore di posizione (techo5 `hardware/lenscover`): il software può leggerlo, non muoverlo. Il tasto privacy toglie corrente alla camera e ai microfoni; solo il tasto fisico la riaccende.
- **Permesso**: oggi CyberTick **non** dichiara `android.permission.CAMERA`. Serve aggiungerlo. Da device owner l'app se lo concede da sola con `DevicePolicyManager.setPermissionGrantState`, senza finestre. `disableCamera=false` nella policy.
- **La prova** (programma nativo NDK di 20 KB, messo in `/data/local/tmp`, fatto girare e cancellato subito; sorgente in `scratchpad/camprobe/camprobe.c`). Leggeva un solo fotogramma 320x240 in memoria, solo per la luminosità media.
  1. Come `shell`: rifiutato ("Access for com.android.shell has been restricted"). Android 11 dà la camera solo ai processi in primo piano.
  2. Come root (`adb root`, poi `adb unroot`: adbd è tornato `shell` come prima): la camera si apre in 0,02 s. L'OV13855 risponde in I2C (id 0xd855) e parte lo streaming a 30 fps. Però l'ISP non consegna nessun fotogramma: `CAMB Lost p1 done` a ogni frame e `P1NodeImp DRV-deque fail` ogni 150 ms, per 20 s. Il programma si è chiuso da solo, la camera è stata rilasciata (`Active Camera Clients: []`) e il HAL è sano.
- **Interpretazione**: il sensore manda i frame, ma la pipeline P1 del HAL non li porta fuori quando il client è un processo nativo senza app. La ROM dice che "Kiosk Satellite" usa la camera, quindi da un'app vera in primo piano dovrebbe funzionare. **Va provato dall'app** (passo 0 del piano). Se fallisce anche lì, il problema è nel kernel/HAL della ROM e ci si ferma.

## 2. Misure utili (fatte senza camera)

- **Encoder H.264 hardware**: `OMX.MTK.VIDEO.ENCODER.AVC` (c'è anche HEVC). Provato su fotogrammi sintetici [FATTO]:
  - 1280x720 a 15 fps, 1,5 Mbit/s CBR: uscita 1539 kbit/s, latenza di codifica 59 ms in media (86 al massimo), `media.codec` al 5% di un core;
  - 640x480 a 15 fps, 0,7 Mbit/s: 715 kbit/s, 51 ms (77 al massimo);
  - il nostro processo stava al 13–16% di un core, ma quasi tutto per disegnare i frame finti. Con la camera collegata via Surface quella copia non c'è.
- **CPU del HAL camera in streaming**: non misurata, perché non sono arrivati frame. [STIMA] 15–30% di un core a 720p.
  - Oggi l'Echo è al ~80% idle su 8 core (CyberTick 50%, audio 47%, surfaceflinger 25%): c'è margine.
- **Banda** [STIMA dalle misure sopra]:
  - live 640x480 a 0,7 Mbit/s ≈ 5 MB/min;
  - live 720p a 1,5 Mbit/s ≈ 11 MB/min;
  - una foto JPEG 1280x720 ≈ 80–150 KB; una ogni 3 s ≈ 0,3 Mbit/s.
- **Latenza** [STIMA]: WebRTC via MediaMTX ~0,3–0,7 s; RTSP ~1 s (le Osaio misurano ~1–1,5 s); HLS 3–5 s. A freddo: apertura della camera <0,1 s + configurazione ~0,2 s + comando via long-poll <1 s. Quindi **primo fotogramma sul telefono in ~2–3 s**.

## 3. Telefono dell'utente

`tailscale status` su cyberhub [FATTO]: nella tailnet ci sono solo `cyberhub`, `cucina` (Echo, tag:echo), `cyberecho-vps` e `cucina-techo5` (offline). **Il telefono non c'è.** Per la strada Tailscale l'utente deve installare l'app Tailscale (iPhone) e collegarla allo stesso account. La strada Telegram non ne ha bisogno.

Attenzione: le ACL non sono applicate (§H2), e su cyberhub ufw apre tutto su `tailscale0`. Un telefono nella tailnet vedrebbe tutto cyberhub: prima del live va applicata almeno una regola "telefono → cyberhub solo 8099/8889/8189".

## 4. Strade valutate

| Strada | Cosa vede l'utente | Serve Tailscale | Esposizione | Lavoro |
|---|---|---|---|---|
| **A. Foto su richiesta via Telegram** (`/cucina`) | una foto subito, pulsanti «Aggiorna» / «Ogni 3 s per 2 min» / «Stop» | no | nessuna porta nuova (bot già in long-poll) | piccolo |
| **B. Live WebRTC su pagina protetta** (MediaMTX su cyberhub) | video fluido ~0,5 s in Safari | sì | solo tailnet | medio |
| C. Link live pubblico da Telegram (Funnel/tunnel) | video da un link | no | **internet**: sconsigliato, escluso | — |
| D. HLS | video con 3–5 s di ritardo | sì | solo tailnet | come B, ma peggio |

**Strada consigliata: A subito, B dopo** (anche nello stesso giro se l'utente installa Tailscale).
- A copre «adesso che sono fuori» senza installare niente sul telefono e senza aprire porte.
- B dà il vero live. Il link al live si chiede dallo stesso bot e funziona solo dentro la tailnet.

### Come funziona (riusa quello che c'è)
1. **Richiesta**: `/cucina` al bot (in privato; nel gruppo risponde in privato) → `telegram._authorised` (membro di CyberHouse) → cucina-app registra la sessione `{chi, canale, inizio, scadenza}`. B: pagina `http://cyberhub:8099/cucina-live` raggiungibile solo dalla tailnet, con un token monouso preso dal bot (validità 5 min) → stessa sessione.
2. **Comando all'Echo**: la coda comandi già esistente (`commands.py` + `RemoteCommands.kt`, long-poll 25 s, ack) riceve `camera_start {viewer:"Daniele", mode:"photo|live", until}` e `camera_stop`. Latenza sotto il secondo, nessun canale nuovo.
3. **Sull'Echo** (CyberTick, nuovo `CameraShare.kt`):
   - foto: Camera2 → ImageReader JPEG 1280x720 → `POST /api/v1/camera/frame` (Bearer del device). Il server la tiene **solo in RAM** e la passa a Telegram con `sendPhoto`;
   - live: Camera2 → MediaCodec H.264 su Surface (640x480 o 720p, 15 fps, ~1 Mbit/s, I-frame ogni 1 s) → **publish RTSP** su MediaMTX `cucina`. Libreria: RootEncoder (Apache-2.0) solo per il client RTSP, oppure un client RTSP/RTP-TCP nostro di ~300 righe. Da decidere misurando dimensione e affidabilità;
   - H.264 e non HEVC: Safari/WebRTC su iPhone lo decodifica ovunque.
4. **cyberhub**: MediaMTX già in produzione (`bombecam/mediamtx.yml`).
   - nuovo path `cucina`: `record: no`, nessun `runOnDemand`; publish solo dall'IP dell'Echo con un utente dedicato (password in `devices-secrets`, 0600); lettura WebRTC (8889, 8189/udp, già aperti su tailscale0) solo con credenziali di sessione;
   - [DA DECIDERE nella fase 2] `authMethod: http` verso cucina-app (decide per token e sessione), oppure una password di lettura rigenerata a ogni sessione via API `config/global/patch`. Con l'auth http, cucina-app deve rispondere anche per gli utenti delle Osaio (`any`, `bombecam`): va fatto con i test.
5. **Fine**: allo scadere (default 3 min, al massimo 10), con «Stop» su Telegram, col tasto sull'Echo, con lo sportellino chiuso o con la privacy accesa. L'Echo chiude la camera e il flusso, il server chiude la sessione e scrive il log.

## 5. Privacy e sicurezza (obbligatorie)

- **Solo su richiesta**: niente è mai acceso di continuo. Nessun `runOnDemand`, nessun motion detection, nessuna camera all'avvio. Senza una sessione valida l'app rifiuta `camera_start`, e la camera si spegne da sola alla scadenza anche se il server sparisce (timer locale sull'Echo).
- **Chi**: solo i membri del gruppo CyberHouse (controllo già esistente), oppure un token monouso preso dal bot e usato dentro la tailnet. Massimo 1 spettatore alla volta (all'inizio). Limite: 10 sessioni al giorno.
- **Mai registrato**: `record: no` su MediaMTX; le foto passano in RAM su cucina-app e non vanno mai su disco né nei backup. L'Echo non scrive niente su `/data`.
  - Telegram però conserva le foto nella chat. Per questo le foto vanno **solo in privato** a chi le ha chieste, mai nel gruppo, e il bot le **cancella dopo 10 minuti** (`deleteMessage`). Va detto all'utente: per quei 10 minuti la foto sta sui server di Telegram.
- **Sull'Echo, mentre qualcuno guarda**: banda rossa in alto su tutte le schermate, sopra il kiosk: «● Daniele sta guardando la cucina · 2:41» (conto alla rovescia), con il pulsante grande **«Interrompi»** che chiude subito per tutti.
  - Per la sola foto: banda di 5 s «📷 Daniele ha scattato una foto della cucina».
  - **Suono breve all'inizio** (come Alexa): proposto **sì** di default, da far scegliere all'utente.
  - Lo schermo resta acceso durante il live.
- **Sportellino / privacy**: se lo sportellino è chiuso o la privacy è accesa, l'Echo risponde «sportellino chiuso» o «privacy attiva» e non accende niente. Se lo chiudono durante il live, il live si chiude. Nessun modo software per aggirarli (il sensore dello sportellino si legge soltanto).
- **Rete**: niente porte nuove su internet. La strada A usa il long-poll Telegram in uscita già esistente; la B solo la tailnet. Prima di aggiungere il telefono alla tailnet si applica una ACL minima (§3).
- **Log**: `history/camera-log.jsonl` su cucina-app (`chi`, `canale`, `modo`, `inizio`, `fine`, `motivo di chiusura`), 90 giorni. Ogni sessione compare anche nella pagina **Notifiche** dell'Echo («Daniele ha guardato la cucina 18:02–18:05»), così chi vive in casa lo vede.
- **Audio: NO per ora**. Solo video, nessun microfono. Più avanti, se serve, un «parla» a due vie con un consenso a parte.
- **Test**: mai la camera vera nei test automatici. Si usano un mock della camera (fotogramma sintetico) e un `telegram.api` finto. La prova dal vivo la fa l'utente, con la famiglia avvisata.

## 6. Ore stimate

| Passo | Ore |
|---|---|
| 0. App: permesso CAMERA (grant da device owner), comando di debug «1 fotogramma → solo luminosità», prova sull'Echo. **Decide se si prosegue** | 1,5–2 |
| 0-bis. Solo se il passo 0 fallisce come la prova nativa: indagine HAL/kernel (P1 deque), forse una segnalazione all'autore della ROM | 3–8, esito incerto |
| A1. App `CameraShare`: foto JPEG su comando, banda/indicatore, «Interrompi», suono, sportellino/privacy, timer locale | 3–4 |
| A2. cucina-app: sessioni, `camera_start/stop` in coda, `/api/v1/camera/frame` (RAM), log, voce in Notifiche | 2–3 |
| A3. Telegram `/cucina`: membri, foto in privato, pulsanti Aggiorna / Ogni 3 s / Stop, cancellazione dopo 10 min, limiti | 2–3 |
| B1. App: H.264 da Surface + publish RTSP, riconnessione, misure di CPU e latenza | 4–6 |
| B2. MediaMTX path `cucina` + auth di sessione + pagina WebRTC con token; ACL Tailscale per il telefono | 3–4 |
| Test (mock), build/OTA, prova con l'utente, HANDOFF | 2–3 |
| **Totale A (foto)** | **~9–12** |
| **Totale A+B (foto + live)** | **~16–22** (più lo 0-bis se serve) |

## 7. Domande per l'utente

1. Va bene partire dalla **foto su richiesta via Telegram** (subito, senza installare niente sul telefono) e fare il **live** dopo?
2. Per il live: installi **Tailscale sull'iPhone** con lo stesso account? (Applico anche una regola che gli fa vedere solo la pagina della camera.)
3. **Suono all'inizio** sull'Echo quando qualcuno guarda: sì o no? E la banda «Daniele sta guardando la cucina» col pulsante «Interrompi» va bene?
4. Chi può guardare: **tutti i membri** del gruppo CyberHouse o solo alcuni (es. solo tu)?
5. Durata massima di una sessione: 3 minuti, rinnovabili? Le foto Telegram si cancellano dopo 10 minuti: va bene?
6. Avvisi la famiglia prima della prova dal vivo (passo 0: un fotogramma letto solo come numero di luminosità, mai salvato)?

Fonti esterne consultate: [techo5 v1.2.24 (camera della Show 8 2ª gen sotto Linux)](https://newreleases.io/project/github/HuskerMinion/techo5/release/v1.2.24), [Kiosk Satellite (HA community)](https://community.home-assistant.io/t/looking-for-feedback-on-kiosk-satellite-my-app-for-home-assistant-dedicated-kiosks/1024478), [lineageos-echo-show-camera](https://github.com/jxlarrea/lineageos-echo-show-camera). Nessuna conferma pubblica trovata della camera della Show 8 2ª gen sotto LineageOS.
