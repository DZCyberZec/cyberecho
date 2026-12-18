# Video dal telefono all'Echo «come un Chromecast»: studio di fattibilità (13 nov 2026)

Fase: solo ricerca, misure e un prototipo usa e getta. Nulla è stato installato sull'Echo, nessun server o app è stato toccato, nessun suono, niente Telegram vero, niente HA. Prototipo fatto sul Mac e in `/tmp` su cyberhub, poi cancellato.

## 0. In breve

- **Strada consigliata: «Condividi → Telegram» (F1).** Dal telefono si condivide il link nel bot di casa. cucina-app ricava il flusso H.264 con yt-dlp e manda all'Echo un comando `play_video`. L'Echo lo riproduce con Media3 (HLS, già incluso nell'app). Si controlla dai pulsanti della chat e a voce.
  - Funziona uguale da **iPhone e da Android**, anche fuori casa. Servono 3–4 tocchi, che diventano 2 con la F2 (Comando rapido iOS / condivisione Android).
  - Il link conta per tutti i siti supportati da yt-dlp, non solo YouTube.
  - Stima **18–24 h**.
- **«Collega con codice TV» (lounge) come F3 facoltativa.** L'Echo compare come «TV» nell'app YouTube. Il pulsante Cast vero si vede solo sulla stessa rete, il codice TV funziona ovunque. È l'esperienza più simile al Chromecast, ma usa un protocollo privato che si rompe spesso: il plugin Volumio è guasto da ottobre 2025, e ad aprile 2026 YouTube ha cambiato gli ID degli schermi. Stima 12–20 h.
- **No:** Google Cast vero, AirPlay sull'Echo, DLNA per YouTube (§1, §4).
- **Condizione:** yt-dlp va contro i Termini di YouTube. HANDOFF §7g dice: «YouTube via yt-dlp NON senza "accetto il rischio" esplicito». Prima della F1 serve la frase dell'utente. Se non la dà, il piano B è la WebView con l'IFrame API (§3.3): è ufficiale, ma sull'Echo è più pesante e meno controllabile.

## 1. Google Cast vero: no

- I mittenti (Chrome, app YouTube, Android) fanno una **device authentication**: il ricevitore firma una sfida con un certificato emesso da Google al produttore. Openscreen, l'implementazione open source di Google, lo dice chiaramente: senza certificato di produttore registrato i mittenti veri non si collegano. I certificati «developer» di libcast valgono solo per i test ([Openscreen USING.md](https://chromium.googlesource.com/openscreen/+/HEAD/cast/docs/USING.md), [Cast registration](https://developers.google.cn/cast/docs/registration?hl=en)).
- **Shanocast**, l'unico ricevitore «fake» che funziona, usa chiave privata e firme precalcolate **estratte dall'app AirReceiver**. Va solo per il mirroring di una scheda o del desktop da Chrome. Non c'è nessuna prova che funzioni con l'app YouTube ([repo](https://github.com/coder0107git/shanocast), [articolo dell'autore](https://hn.jakechampion.name/reader/https://xakcop.com/post/shanocast)). Usare chiavi altrui è anche un problema legale. Scartato.
- **mkchromecast** è un *mittente* (manda l'audio/video del Mac a un Chromecast), non un ricevitore: non serve qui.
- Nota utile: Google stessa avvisa che le app YouTube e Netflix usano «meccanismi di discovery specializzati» ([Discovery troubleshooting](https://developers.google.cn/cast/docs/discovery?hl=en)). Questi meccanismi sono DIAL più lounge (§2), cioè la porta che resta aperta.
- iPhone: no. Android: no. Lavoro: non stimabile.

## 2. «Collega con codice TV» / lounge (DIAL + protocollo lounge)

**Come funziona.** Il ricevitore si annuncia in SSDP/DIAL come app «YouTube» e si registra sul server lounge di YouTube come «schermo». L'app YouTube del telefono lo vede nel pulsante Cast (stessa rete) oppure lo collega col codice TV (qualunque rete). Poi gli manda `setPlaylist`/`play`/`pause`/`seekTo`/volume con l'**ID del video**. Il ricevitore riproduce per conto suo e rimanda lo stato, così la barra nel telefono si muove.

**Progetti:**
- **yt-cast-receiver** (Node, MIT, v2.1.1): DIAL più il codice TV (il codice si rinnova ogni 5 min). Si estende una classe `Player` (`doPlay(video, position)`, `doPause`, `doSeek`, `doSetVolume`); `video.id` è l'ID. L'autore stesso lo dice «work-in-progress, may not be reliable enough for production». Il DIAL usa un fork di `peer-dial`, gratuito solo per uso non commerciale ([repo](https://github.com/patrickkfkan/yt-cast-receiver), [npm](https://www.npmjs.com/package/yt-cast-receiver)).
- **Volumio YouTube Cast Receiver**, basato sulla stessa libreria: funzionava a metà 2025. **Da ottobre 2025 a marzo 2026 ci sono solo segnalazioni di guasto.** Il 13 gen 2026, su Android, il codice TV si collega ma la riproduzione non parte. A marzo 2026 compare «No playback tracking URL found» ([thread](https://community.volumio.com/t/plugin-youtube-cast-receiver/46522?page=18)). Il guasto sembra stare nella parte che *estrae* il flusso (la loro, non yt-dlp) più che nel lounge, ma non è dimostrato.
- **iSponsorBlockTV** (lato «telecomando», usa il lounge per controllare le TV): mantenuto (v2.11.0, 22 ago 2026). Dal **15 apr 2026 YouTube ha cambiato il formato degli screen ID** e revocato quelli vecchi, quindi bisogna ri-accoppiare ([release](https://releasebot.io/updates/dmunozv04/isponsorblocktv), [repo](https://github.com/dmunozv04/iSponsorBlockTV)). Il lounge è vivo ma cambia senza preavviso.
- **pyytlounge**: anche questo è lato mittente/telecomando, utile come riferimento del protocollo, non come ricevitore.
- **SmartTube** (app Android TV): solo codice TV, **non compare nell'elenco Cast** e deve essere già aperta ([doc](https://www.mintlify.com/yuliskov/SmartTube/configuration/remote-control)). È un'app completa con il blocco della pubblicità, incompatibile col kiosk: scartata.

**Per noi:** il ricevitore gira in un container su cyberhub. Con `network_mode: host` l'SSDP multicast raggiunge la LAN. Quando arriva `doPlay(id)` chiama lo stesso risolutore della F1 e manda `play_video` all'Echo. `pause/seek` diventano comandi per l'Echo, e lo stato dell'Echo torna al telefono.

| | iPhone | Android |
|---|---|---|
| Pulsante Cast (stessa Wi-Fi) | sì, se l'app YouTube ha il permesso «Rete locale» [DA PROVARE] | sì [DA PROVARE] |
| Codice TV (qualunque rete) | sì | sì |

- **Comodità:** è la migliore (2 tocchi dall'app YouTube, con la barra di controllo nel telefono).
- **Latenza:** ~1 s di lounge più la F1 (§5).
- **Rottura:** **alta**. Il protocollo è privato, il formato degli ID è cambiato ad aprile 2026 e Volumio è guasto da ottobre 2025.
- **Termini:** API non documentata e non autorizzata; Google la può bloccare.
- **Ore:** 12–20 (container, Player, mappatura dello stato, prove sui due telefoni). Solo dopo la F1, perché ne riusa tutto il lato Echo.

## 3. Riproduzione sull'Echo

### 3.1 Cosa decodifica l'Echo (misurato il 13 nov, sola lettura via adb, sotto `/tmp/echo-device.lock`)

Android 11, ABI `armeabi-v7a`, RAM 1,9 GB (1,15 GB disponibili), **WebView 156.0.8078.47**. Codec da `/vendor/etc/media_codecs*.xml`:

| Codec | Hardware (MTK) | fps misurati dal produttore a 720p / 1080p | Software |
|---|---|---|---|
| **H.264/AVC** | `OMX.MTK.VIDEO.DECODER.AVC` fino a **2048×1088** | 186–409 / 113–248 | OMX.google fino a 2048² (lento: 11–25 fps a 1080p) |
| HEVC | `OMX.MTK.VIDEO.DECODER.HEVC` fino a 2048×1088 | 206–454 / 125–276 | sì |
| **VP9** | **NO**: il blocco `OMX.MTK.VIDEO.DECODER.VP9` è **commentato** in `media_codecs_mediatek_video.xml` | – | solo `OMX.google.vp9` fino a 1280×1280, 108k blocchi/s ≈ **720p30 al limite** |
| VP8 | sì (`VPX`, 1920×1088) | – | sì |
| AV1 | **nessuno** | – | – |

La conclusione è **H.264 ≤720p** (lo schermo è 1280×800): HW sicuro, anche a 60 fps. VP9 e AV1 vanno evitati. Questo pesa sulla WebView, perché YouTube nel browser preferisce VP9/AV1 (§3.3).

### 3.2 yt-dlp sul server (prototipo fatto e funzionante)

Video pubblico di prova: «Big Buck Bunny 60fps 4K» (Blender Foundation, `aqz-KE-bpKQ`, 635 s). In tutto ~10 richieste verso YouTube.

- **Mac** (yt-dlp 2026.10.26 con deno): estrazione **3,5 s**. Client usato **TVHTML5** (nessun PO token chiesto).
  - Formati H.264: 136 (720p30, 1,1 Mbit/s), 298 (720p60, 1,9), 299 (1080p60, 3,2); audio AAC 140 (128 kbit/s). Muxato progressivo solo il 18 (360p).
  - **HLS** (`manifest.googlevideo.com`): master con 17 varianti, H.264 da 144p a 1080p (`avc1.4D4020` = 720p60, Main) più VP9, audio AAC in gruppi `EXT-X-MEDIA` separati. ffprobe sulla variante 720p: h264 Main 1280×720 60 fps, risposta in 0,97 s.
- **Durata dell'URL:** `expire` = **6,0 h** dall'estrazione (anche il manifest HLS). L'URL contiene **`ip=` (IPv4 pubblico di casa)**.
  - URL estratto sul Mac e scaricato da **cyberhub**: **206 OK** (stessa uscita NAT). Quindi il server può estrarre e l'Echo scaricare.
  - Primo byte 0,16–0,19 s, 1 MB in 0,30 s.
- **cyberhub** (zipapp yt-dlp in `/tmp`, nessun pacchetto installato, poi cancellato): selettore `bv*[vcodec^=avc1][height<=720]+ba[ext=m4a]/b[vcodec^=avc1][height<=720]`. Estrazione **2,1 s**, scelti 298 (avc1 720p60) e 140 (AAC).
  - Avviso: «nessun runtime JavaScript (deno): estrazione deprecata, alcuni formati possono mancare». **In produzione serve deno nel container.**

**Come lo userebbe Media3 1.9.4** (già nell'app con `media3-exoplayer-hls`):
- (a) **HLS master**, con `TrackSelectionParameters` che chiedono `video/avc` e `maxVideoSize(1280,720)`: un solo URL, bitrate adattivo, niente VP9. Scelta consigliata.
- (b) Ripiego: `MergingMediaSource` di due `ProgressiveMediaSource` (video 136/298 più audio 140).
- Oltre le 6 h (pausa lunga) o con un 403, l'app chiede di nuovo al server, che riestrae e riprende dalla posizione.

**Rischi tecnici di yt-dlp:**
- YouTube cambia spesso. Nel 2025–26 ci sono stati PO token, SABR, client che danno 403 e il runtime JS diventato obbligatorio ([PO Token Guide](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide)). Oggi il client TV funziona senza token, ma serve un **aggiornamento automatico di yt-dlp** (pip nel container, settimanale o a errore) e un messaggio chiaro quando smette.
- `ip=` vincola all'IPv4: se l'Echo uscisse in IPv6 si rischia il 403. Si risolve forzando l'IPv4 nell'estrazione e nel `Dns` di OkHttp dell'Echo [DA PROVARE].
- Mai cookie dell'account: così il rischio resta sull'IP di casa (al peggio «conferma di non essere un bot»), non sull'account Google.

### 3.3 WebView con youtube.com/embed o IFrame API (la via «ufficiale»)

- **Pro:**
  - È consentita dai [Termini delle API di YouTube](https://developers.google.com/youtube/terms/api-services-terms-of-service), purché il player sia visibile, non coperto e non modificato.
  - Niente estrazione e niente 6 h; controlli con `playVideo/pauseVideo/seekTo` via `evaluateJavascript`.
- **Contro sull'Echo:**
  - YouTube nel browser sceglie **VP9/AV1**: VP9 sarebbe software in Chromium a 32 bit, AV1 il dav1d software. Su MT8183 non regge oltre 480p, con CPU alta e il microfono che ne soffre. Forzare H.264 (stile «h264ify»: `MediaSource.isTypeSupported` falsato con `WebViewCompat.addDocumentStartJavaScript`) è possibile ma è una modifica del player, quindi zona grigia rispetto ai termini [DA PROVARE].
  - Pubblicità.
  - Molti video musicali hanno **embed disabilitato** (errori 101/150).
  - **Errore 153** nelle WebView senza Referer valido: serve `loadDataWithBaseURL` con un'origine `https://` o l'header Referer ([Iframely](https://iframely.com/help/501993-you-tube-error-153-in-android-web-view)).
  - RAM: una WebView con YouTube su 1,9 GB, insieme a voce e onnxruntime.
- Ore: 6–10 più una prova di carico sull'Echo. È il **piano B** se l'utente non accetta il rischio di yt-dlp.

### 3.4 NewPipe Extractor dentro l'app

Fa la stessa cosa di yt-dlp, ma sul dispositivo. Per aggiornarlo serve **una nuova build OTA dell'app** (con yt-dlp basta un `pip install -U` sul server). NewPipe si rompe come yt-dlp (stessi cambiamenti di YouTube), ha meno client di riserva e aggiunge ~2–3 MB e R8 da verificare. **Scartato**: estrarre sul server è più robusto e si corregge in un minuto.

## 4. Alternative semplici

### (a) Link al bot Telegram di casa → l'Echo riproduce (CONSIGLIATA, F1)

- C'è già quasi tutto:
  - `telegram.py` riceve i link (gruppo CyberHouse o privato ai membri, §12ab);
  - `commands.py` ha la coda server→device con long poll e ack, a cui si aggiunge `play_video` (argomenti validati);
  - Media3 è nell'app.
- **Percorso:** il link (youtube.com, youtu.be, music, shorts, Vimeo…) **non** va più a `recipes.import_reply`, ma a `video.resolve` (yt-dlp, cache per ID 5 h, al massimo 1 estrazione ogni 10 s). Poi `play_video {url_hls|url_v+url_a, title, start_s}` va al device `cucina`. Il bot risponde «▶ Sull'Echo: <titolo>» con pulsanti inline ⏯ / −30 / +30 / ✖ (il `callback_query` è già gestito).
- **Voce:** intent locali nel bridge, «pausa», «riprendi», «avanti/indietro di N secondi», «chiudi il video», «più piano». Nessun ChatGPT.
  - Rischio: **l'Echo non ha AEC** (§13bis), quindi il video copre la wake word. Mitigazione: abbassare il volume del video a ogni near miss o wake, e alzarlo dopo.
- **iPhone:** Condividi → Telegram → CyberHouse → Invia (3–4 tocchi). **Android:** uguale. Funziona da qualunque rete, perché parte cyberhub.
- **Latenza stimata:** poll Telegram <1 s, estrazione 2–3,5 s (misurata), comando long poll ~0 s, avvio Media3 1–2 s, quindi **~4–7 s**. Una seconda volta lo stesso video parte dalla cache, ~2–3 s.
- **Qualità:** 720p H.264 HW, l'audio dalla cassa dell'Echo.
- **Rottura:** media. Dipende solo da yt-dlp, che si aggiorna sul server.

### (b) AirPlay

- **UxPlay** (Linux/GStreamer) dalla v1.71 (dic 2024) con `-hls` riceve il video dell'**app YouTube di iOS** come m3u8. Senza `-hls`, dall'app YouTube arriva solo l'audio ([README](https://raw.githubusercontent.com/FDH2/UxPlay/master/README.md)). Non c'è una versione Android.
- Sull'Echo resterebbero solo app chiuse a pagamento (AirScreen, AirReceiver…). Andrebbero contro il kiosk device owner, sono app di terzi con accesso alla rete, e il mirroring scalda il telefono. Scartato.
- In teoria UxPlay su cyberhub potrebbe girare l'm3u8 all'Echo. Varrebbe **solo per iPhone**, sarebbe sperimentale (12–20 h) e ci sarebbe da modificare UxPlay. Non consigliato.

### (c) DLNA/UPnP renderer

L'app YouTube non usa DLNA, quindi per YouTube non serve. Ha senso solo per file o Jellyfin (BubbleUPnP su Android; su iPhone app di terzi). Rimandato, a meno che l'utente lo chieda per i video di casa.

### (d) Pagina web del server di casa

`http://cyberhub…/video` con un campo «incolla link» e i pulsanti di controllo (stessa API della F1, 2–3 h).
- **Android:** la pagina installata come PWA con **Web Share Target** compare nel menu Condividi (2 tocchi).
- **iPhone:** niente share target per le PWA. Si usa un **Comando rapido** («Manda all'Echo», POST con token) nel foglio di condivisione (2 tocchi).
- Fuori casa serve Tailscale sul telefono, quindi Telegram resta il percorso universale.

## 5. Confronto

| Strada | iPhone | Android | Tocchi | Latenza | Qualità | Rottura con YouTube | Ore | Termini/legale |
|---|---|---|---|---|---|---|---|---|
| Google Cast vero | no | no | – | – | – | – | – | servirebbero chiavi altrui: no |
| **Telegram + yt-dlp + Media3 (F1)** | **sì, ovunque** | **sì, ovunque** | 3–4 | ~4–7 s | 720p H.264 HW | media (si aggiorna yt-dlp) | **18–24** | contro i ToS di YouTube (estrazione) |
| Pagina web / Comando rapido (F2) | sì (Comando) | sì (PWA share) | 2 | ~4–7 s | come F1 | come F1 | 3–5 | come F1 |
| Lounge «codice TV» (F3) | sì | sì | 2 (Cast) | ~5–8 s | come F1 | **alta** | 12–20 | API privata più estrazione |
| WebView IFrame (piano B) | come F1 | come F1 | 3–4 | ~5–8 s | ≤480p probabile (VP9 SW) | bassa | 6–10 | **consentita** (senza h264ify) |
| AirPlay | solo con UxPlay modificato | no | 2 | ~2 s | buona | media | 12–20 | ok, ma fuori dal kiosk |
| DLNA | – | – | – | – | – | non c'entra | – | – |

## 6. Piano a fasi

- **F0 (utente, 0 h):** la frase «accetto il rischio» per yt-dlp (HANDOFF §7g). Senza, si fa il piano B (WebView IFrame).
- **F1 (18–24 h):**
  1. Server, cucina-app (5–7 h): `video.py` con `resolve(link)` (yt-dlp come libreria, selettore H.264 ≤720p, HLS master prima, ripiego v+a, `force_ipv4`, cache per ID, limiti, errori in italiano). Deno e yt-dlp nel Dockerfile, aggiornamento settimanale. Comando `play_video` e `video_ctl {pause|resume|seek_rel|stop|volume}` in `commands.SPEC`. In `telegram.py` i domini video vanno al video, non alle ricette. Test con una risposta di yt-dlp registrata, senza rete.
  2. App (6–8 h): pagina «Video» a schermo intero (Media3 HLS, `preferredVideoMimeType=video/avc`, max 1280×720), tenere lo schermo acceso, chiudere a fine video, riestrarre al 403 o oltre le 6 h, `Dns` OkHttp solo IPv4. Overlay con titolo e pulsanti grandi.
  3. Controlli (4–6 h): pulsanti inline nella chat, intent vocali locali nel bridge (whitelist come `show_camera`), volume del video abbassato durante l'ascolto.
  4. Prova (3 h): sull'Echo con un video pubblico, CPU e temperatura per 10 min, wake word col video acceso. Il suono lo avvia l'utente presente.
- **F2 (3–5 h):** pagina web/PWA con share target (Android) e Comando rapido iOS «Manda all'Echo».
- **F3 (12–20 h, facoltativa):** ricevitore lounge (yt-cast-receiver in un container `host`), solo se F1 regge da 2 settimane e l'utente vuole il pulsante Cast. Accettare che si rompa e tenere la F1 come ripiego.

**Totale consigliato: F1 + F2 = 21–29 h.** Con F3: 33–49 h.

## 7. Rischi

- **Termini di YouTube:** l'estrazione (yt-dlp, NewPipe, lounge con riproduzione propria) non è autorizzata. I Termini consentono l'accesso solo tramite il player di YouTube o i mezzi autorizzati espressamente.
  - Uso domestico, senza account e senza scaricare file: il rischio pratico è un blocco dell'IP, non una causa.
  - In Germania c'è stata una causa delle major contro l'hoster di youtube-dl (Uberspace, tribunale di Amburgo) che ha trattato il cifrario delle firme come misura tecnica di protezione [DA VERIFICARE i dettagli]. In Italia per uso privato non risultano casi.
  - Mai usare cookie di Google, mai condividere o ripubblicare i flussi, mai abilitarlo per CyberGlamp/Mirasena (lì è un servizio a terzi, quindi solo il piano B).
- **Rottura:** yt-dlp si ferma qualche giorno quando YouTube cambia (2025–26: PO token, SABR, runtime JS). Il lounge si rompe di più.
- **Echo:** niente AEC, quindi la voce soffre col video acceso. VP9 HW è disattivato, quindi niente WebView YouTube di qualità. 1,9 GB di RAM.
- **Rete:** URL vincolato all'IPv4 di casa (verificato che funziona tra Mac e cyberhub, non ancora dall'Echo).
- **Non provato in questa fase:** riproduzione vera sull'Echo (vietato installare o riprodurre suoni), lounge e AirPlay dal vivo, WebView YouTube sull'Echo, durata reale dell'URL oltre i 6 h dichiarati.

## 8. Misure grezze (riproducibili)

- Codec: `adb -s 192.168.1.16:5555 shell 'cat /vendor/etc/media_codecs*.xml'`. Il VP9 MTK è a riga ~69 di `media_codecs_mediatek_video.xml`, dentro `<!-- … -->`.
- Nota: dal sandbox del terminale adb e ssh danno «No route to host» mentre `nc` passa (privacy della rete locale di macOS). Fuori dal sandbox vanno.
- Prototipo, ~25 righe, poi cancellato: `yt_dlp.YoutubeDL({"format": FMT, "noplaylist": True}).extract_info(link, download=False)` e `requested_formats[*].url`, con `expire` letto dalla query. Autocontrollo: il primo flusso dev'essere `avc1`.
