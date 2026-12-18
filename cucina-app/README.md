# cucina-app: "Cielo vivo" kitchen home screen

A fixed 1280×800 page for the Echo Show 8 in the kitchen. dashcast (headless Chrome) shows it on the device and relays touches. The backend is Python stdlib only (`server.py`). The frontend is `static/` (no build step, fonts self-hosted).

## Run

```sh
python3 -m unittest            # tests (sky phase/kind, weather, timers, API with a fake HA, energy units)
docker compose up -d --build   # on the home server, from /opt/cyberecho/cucina-app
```

It listens on `0.0.0.0:8099` with host networking, because HA is at `127.0.0.1:8123`. The container runs as uid 10001, the owner of `/opt/cyberecho/homeassistant/bridge_token`, which is mounted read-only at `/run/ha_token`. The token is read on every HA call. It is never sent to the page and never logged, and request logging is off.

## Pages

`/` (home), `/energia`, `/luci`, `/telecamere`, `/ricette`, `/spesa` and `/impostazioni` are one page with a JS router. Sub-pages return home after 2 minutes without a touch. Between `night.start` and `night.end` (23:00–06:00) the screen shows only a dim clock, and a tap brings everything back for 60 s.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/api/state` | All state: `weather` (Open-Meteo, refreshed every 15 min), `sun`, `sky` {phase, kind, colors}, `timers`, `lights` {quick, lights, plugs, on_count}, `energy`, `echo` {brightness, volume}, `ha_ok`. The HA part is cached for 2 s. |
| POST | `/api/light/<entity>/toggle` | `light.toggle` or `switch.toggle`. It accepts only the lights and plugs listed in the state and returns 404 for anything else. |
| POST | `/api/timer/stop` | Presses `button.kitchen_cucina_stop_alarm_or_timer`. The timer tile turns lime while a timer rings, and a tap on it calls this. |
| POST | `/api/echo/brightness` `{pct}` | `light.turn_on` on `light.kitchen_cucina_screen`. |
| POST | `/api/echo/volume` `{pct}` | `media_player.volume_set` on `media_player.kitchen_cucina_speaker`. |

## Where the timers come from

(The CyberTick app on the flashed Echo has its own timers: `devices/cucina.json` and `profiles/cucina.json` no longer have `echo.alarms_list_service`, so the app profile never calls the service. TECHO5's page reads this file's `config.json`, which keeps it until the flash; remove it from there afterwards.)

HA has `sensor.kitchen_cucina_timers`, but it is only a text summary with no totals. The app calls TECHO5's **List alarms and timers** action through HA REST instead:

`POST /api/services/esphome/cucina_alarms_list?return_response` with body `{}`

The ESPHome node is `cucina`, so the action is `esphome.cucina_alarms_list`. The answer's `service_response.timers[]` has `label`, `left_seconds`, `total_seconds` and `running`, and `ringing` is set while something rings. The answer includes the device's own timers and voice timers set through Assist. The call takes about 30 ms. It runs at most every 2 s, and the page counts down locally from `ends_at`. The service name is in `config.json` under `echo.alarms_list_service`.

## Sky

The phase comes from today's sunrise and sunset in Open-Meteo `daily`, for Senigallia:
- dawn: sunrise −30 min to +2 h
- dusk: sunset −1 h to +30 min
- day: between the two
- night: the rest

The kind comes from `weather_code`: 0–2 is clear; drizzle, rain, showers and thunderstorm are rain; anything else is cloudy. The palette table is in `server.py` (`PALETTES`). Two gradient layers cross-fade over 60 s. Every animation uses CSS `steps()` (clouds drift at 1 step/s, the 3 pre-rendered rain layers swap every 3 s, stars twinkle every 3 s), so the streamer redraws at most about once a second.

## Config (`config.json`, mounted read-only; restart the container after editing)

- `quick_lights`: the 3 home toggles.
- `exclude_prefixes`: Echo entities left out of `/luci`.
- `plugs`: the 4 plugs, listed by hand. HA REST does not show which switches are hidden, and the hidden Tuya switches behind each `switch_as_x` light would otherwise show up twice.
- `names`: display names. Without one, the name comes from the entity id.
- `energy.entities`: **the one place to plug in Solis (ha-solarman)**. Fill in the entity ids, and the home tile and `/energia` switch from "in attesa" to live values. W/Wh and kW/kWh are converted from the HA unit. Grid power > 0 means importing and battery power > 0 means charging. Flip `grid_import_positive` / `battery_charge_positive` if the inverter uses the opposite signs. `battery_capacity_kwh` enables "piena alle HH:MM", and `price_eur_kwh` drives "risparmio oggi".

## API v1 per dispositivi CyberTick

Backend multi-dispositivo per l'app launcher Android (Echo Show, tablet, futuri dispositivi lodge CyberGlamp/Mirasena). Le pagine e gli endpoint `/api/*` di sopra restano invariati.

**Profili.** I modelli sono in `profiles/` (`cucina`, `lodge-demo`). Ogni dispositivo ha un file `devices/<id>.json` con: `name`, `brand` (name, logo_text, colors bg/accent/accent2/text), `quick_lights`, `lights_include`/`lights_exclude` (pattern glob sugli entity id, default `light.*`), `plugs`, `names`, `energy` (stessa forma di `config.json`, anche vuota), `echo` (opzionale), `screens` (home, energia, luci, telecamere, ricette, spesa, impostazioni), `location` (name, lat, lon, tz), `locale`, `night`, e `token_sha256`. Il server rilegge `devices/` quando un file cambia. Meteo e sole sono in cache (15 min) una volta per coppia lat/lon.

**Creare un dispositivo** (sul server, dalla cartella dell'app; il token compare una sola volta, nel file il token e salvato solo come hash sha256):

```sh
python3 server.py add-device lodge-01 --profile lodge-demo [--name "Lodge 1"] [--token-file devices-secrets/lodge-01.token]
```

Poi `docker compose up -d` non serve: i profili sono montati in sola lettura e riletti al volo. Per cambiare un profilo si modifica il file (non il campo `token_sha256`). Per ruotare il token si cancella il file e si ricrea il dispositivo.

**Voce.** Un profilo con `"voice": {"stt_host", "stt_port", "tts_host", "tts_port", "llm_url", "wake_threshold", "voice", "place", "search_url"}` accende l'assistente sul dispositivo (`cucina` lo ha). Facoltativo `"settings": {...}`: i valori di partenza di Audio e Schermo nell'app (stesse chiavi di `Settings.kt`, es. `vol_voice`, `night_start`). Il segreto del bridge, una volta:

```sh
v=$(grep '^EHIGPT_BRIDGE_SECRET=' /opt/cyberecho/cyberecho-server/.env | cut -d= -f2-); printf '%s\n' "$v" | sudo tee devices-secrets/bridge.secret >/dev/null
sudo chown 10001:10001 devices-secrets/bridge.secret; sudo chmod 600 devices-secrets/bridge.secret   # prima di `docker compose up`
```

Dispositivi: `devices/` è montata in sola lettura nel container, quindi `add-device` si lancia sull'host con `sudo python3 server.py add-device …`.

**Auth.** Tutte le richieste a `/api/v1/*` richiedono `Authorization: Bearer <token>` (confronto a tempo costante); senza token o con token errato la risposta e 401. Il dispositivo vede e comanda solo le entita ammesse dal proprio profilo (altrimenti 404). Gli endpoint non v1 e `/admin` rispondono solo da rete locale: 403 se il peer non e privato/loopback/Tailscale o se la richiesta porta `X-Forwarded-For`, `Forwarded` o `CF-Connecting-IP` (cioe passa da un tunnel).

| Metodo | Percorso | Risposta |
|---|---|---|
| GET | `/api/v1/profile` | profilo senza segreti + `profile_version` (sha256 del profilo, 16 caratteri), più le chiavi dello schema dell'app (`version`, `logo_text`, `colors`, `timezone`, `quick_lights` come `{id, name}`) e `voice` con `place` dal luogo se manca |
| GET | `/api/v1/state` | come `/api/state` ma calcolato sul profilo del dispositivo (luogo/meteo, luci, energia) + `profile_version` |
| POST | `/api/v1/lights/{entity_id}/toggle` | `{"ok": true}`; 404 se l'entita non e del profilo |
| GET | `/api/v1/app/latest` | `{"version_code", "version_name", "sha256", "url"}`; `url` e relativo (`/api/v1/app/download`), l'app lo risolve sul proprio base URL |
| GET | `/api/v1/app/download` | l'APK (`application/vnd.android.package-archive`), stessa auth |
| GET | `/api/v1/voice-secret` | `{"llm_key": …}`: la chiave del bridge vocale, solo se il profilo ha `voice` (altrimenti 404; 503 se il file manca). Letta da `BRIDGE_SECRET_FILE` (default `/run/bridge_secret`, montato da `devices-secrets/bridge.secret`, uid 10001, mode 600, copia di `EHIGPT_BRIDGE_SECRET`); mai nei profili né nei log |
| POST | `/api/v1/heartbeat` | corpo JSON con `app_version`, `version_code`, `uptime`, `battery`, `charging`, `temps`, `screen_on`, `brightness` (0-100), `foreground`, `ip`, `wifi_rssi`, `free_mem_mb`, `tailscale_ip`, `last_crash`, `ota` (tutti opzionali; campi sconosciuti o di tipo sbagliato scartati). Tenuto solo in memoria. Risposta `{"ok": true, "commands": [...]}` |
| GET | `/api/v1/commands[?wait=N]` | comandi in coda per il dispositivo (`wait` 0-25 s: long poll). `{"commands": [{"id", "name", "args", "expires_in"}]}` |
| POST | `/api/v1/commands/{id}/ack` | `{"status": "done"\|"failed", "detail"}`; idempotente, 404 se l'id non esiste più |

```sh
curl -H "Authorization: Bearer $TOKEN" http://192.168.1.70:8099/api/v1/state
curl -X POST -H "Authorization: Bearer $TOKEN" http://192.168.1.70:8099/api/v1/lights/light.sala/toggle
curl -X POST -H "Authorization: Bearer $TOKEN" -d '{"app_version":"1.2","uptime":3600,"battery":87}' http://192.168.1.70:8099/api/v1/heartbeat
```

**OTA dell'app.** Mettere in `apps/` l'APK e `latest.json`: `{"version_code": 7, "version_name": "1.2", "file": "cybertick-1.2.apk"}`. L'sha256 viene calcolato dal server. `apps/` e montata in sola lettura, nessun riavvio necessario.
**Un APK per ABI** (splits Gradle: `app-armeabi-v7a-release.apk` versionCode 3N, `app-arm64-v8a-release.apk` 4N). `publish_apk.py a.apk b.apk` li pubblica insieme: in `latest.json` il livello alto e l'APK v7a (quello che scarica l'Echo e ogni app che non manda l'ABI), gli altri sono sotto `"abis"`: `{"armeabi-v7a": {"version_code", "file"}, "arm64-v8a": {...}}`. L'app chiede `/api/v1/app/latest?abi=<Build.SUPPORTED_ABIS>` e il server risponde col primo ABI che ha (url `/api/v1/app/download?abi=...`).
Per pubblicare con i controlli (`apksigner verify`, un solo firmatario, certificato = quello di rilascio, pacchetto, `version_code` crescente, scrittura atomica) usare `publish_apk.py`:

```sh
python3 publish_apk.py CyberTick.apk --apps-dir apps --pin-cert    # la prima volta: ricorda il certificato in apps/release-cert.sha256
python3 publish_apk.py CyberTick.apk --apps-dir apps               # poi: rifiuta qualunque altra firma
scp apps/cybertick-N.apk apps/latest.json cyberhub:/opt/cyberecho/cucina-app/apps/   # prima l'apk, per ultimo latest.json
```

Serve l'Android SDK (`apksigner`, `aapt2`: trovati da soli in `~/Library/Android/sdk`, oppure `APKSIGNER=`/`AAPT2=`) e un Java. `--version-code/--version-name` saltano `aapt2`; `--force` ripubblica o torna indietro.

**Comandi al dispositivo.** Coda in memoria per dispositivo (si perde al riavvio del server), nomi ammessi: `restart_app`, `reboot`, `screen on|off`, `brightness 1-100|auto`, `adb on|off`, `open <pagina del profilo>`. Un solo comando in attesa per nome, scadenza 5 min (10-3600 s), consegnato al massimo 5 volte. Si accoda da `/admin` (sezione Comandi), dalla riga di comando sull'host, o da HA:

```sh
sudo python3 server.py command cucina screen off            # token HA: --token-file, o HA_TOKEN_FILE, o (default) /opt/cyberecho/homeassistant/bridge_token
sudo python3 server.py command cucina brightness 40 --ttl 60
```

Contratto completo (formati, errori, regole per l'app): `cybertickos/ACCESSO-DOPO-FLASH.md`, "Contratto API comandi/heartbeat".

**Stato per Home Assistant e avvisi.** `GET /api/devices` (solo LAN, senza token): online (heartbeat negli ultimi 5 min), età, ultimo heartbeat e campi del heartbeat senza gli IP. `homeassistant/cucina_echo.yaml` è il pacchetto HA (luce `light.echo_cucina_schermo`, sensori online/schermo/app/luminosità/uptime/ultimo heartbeat, bottoni riavvio): istruzioni in testa al file. `ops/cyberecho-echo-check` è chiamato da `cyberecho-health` su cyberhub e manda l'avviso ntfy (solo al cambio di stato) se il heartbeat di `cucina` manca da 10 min; si attiva da solo al primo heartbeat ricevuto, quindi tace finché l'Echo è ancora TECHO5.

**Admin.** `GET /admin` (Basic auth, qualsiasi utente) elenca dispositivi, ultimo heartbeat, versione app e profilo. Si abilita con la variabile `ADMIN_PASSWORD_HASH` (anche in `.env` accanto a `docker-compose.yml`) oppure `admin_password_hash` in `config.json`; senza hash la pagina risponde 503. L'hash si genera con `python3 server.py hash-password`. Non c'e limite ai tentativi di password: restare in LAN. I POST della pagina (`/api/light/*`, `/api/echo/*`, `/api/timer/stop`, `/admin/*`) con un `Origin` diverso dall'`Host` sono rifiutati (403): una pagina web aperta in un browser della LAN non può comandare le luci. Non c'è difesa da DNS rebinding (il `Host` non è verificato): restare in LAN.

## Casa: Spesa, Scene e avvisi (Home Assistant)

`shopping.py` e `scenes.py` (moduli v1, PAGES-SPEC §2 e §6). Usano lo stesso token HA del resto dell'app (`/run/ha_token`).

**Spesa.** Integrazione *Shopping list* di HA (già installata) → `todo.shopping_list`. Profilo: `"shopping": {"entity": "todo.shopping_list"}` e `spesa` in `screens`.

| Metodo | Percorso | Cosa fa |
|---|---|---|
| GET | `/api/v1/shopping` | `{"items":[{"uid","name","done"}]}` da `todo.get_items` (needs_action + completed) |
| POST | `/api/v1/shopping/add` `{"name"}` | `todo.add_item`; nome con spazi compattati, 1–60 caratteri (altrimenti 400). Un nome già aperto non si aggiunge due volte, così una coda offline ripetuta arriva una volta sola |
| POST | `/api/v1/shopping/<uid>/done` `{"done": bool}` | `todo.update_item` (completed / needs_action) |
| POST | `/api/v1/shopping/<uid>/remove` | `todo.remove_item` |
| POST | `/api/v1/shopping/clear_done` | `todo.remove_completed_items` (solo se ce ne sono) |
| POST | `/api/v1/shopping/clear_all` | tutto (aperte e spuntate) con un `todo.remove_item` sugli uid; risponde anche `"removed":[{"name","done"}]` per l'annulla |
| POST | `/api/v1/shopping/restore` `{"items":[{"name","done"}]}` | rimette quelle voci (le aperte già presenti una volta sola, le spuntate tornano spuntate) |
| GET | `/api/v1/shopping/history` | `{"history":[{"id","ts","message_id","items":[{"name","section"}]}]}`: gli ultimi 30 invii su Telegram, il più nuovo prima (`history/shopping.json`, scritto con tmp + rename) |
| POST | `/api/v1/shopping/history/<id>/readd` | rimette in lista le voci di quell'invio, saltando quelle già aperte: `{"items","added","count"}` |
| POST | `/api/v1/shopping/history/<id>/resend` | rimanda quelle voci su Telegram (stesso limite di 30 s; diventa un invio nuovo nello storico) |
| GET | `/api/v1/cameras` | `{"cameras":[{id,name,online,rtsp,hls,snapshot,ptz,spotlight}]}` (`cameras.py`, schermo `telecamere`): URL RTSP/HLS con la password di lettura (`/run/bombecam_pw`), solo ai device con `cameras` nel profilo; `online` dal bridge osaio (127.0.0.1:8601) |
| GET | `/api/v1/cameras/<id>/snapshot.jpg` | JPEG del bridge (960 px), cache 2 s, timeout 4 s → 504; 503 mentre la camera si avvia. Le sessioni con le camere partono solo su richiesta (CAMERAS-PLAN §11) |
| GET | `/api/v1/notifications` | `{"notifications":[{id,type,source,title,detail,at,read}],"unread":N}`, il più nuovo per primo (`notifications.py`, schermo `notifications`): storico persistente in `history/notifications.json` (ultimi 100, al massimo 14 giorni). `type`: `appliance_done`, `appliance_problem`, `appliance_scheduled` (altri tipi si aggiungono con `notifications.add`); `at` ISO con fuso; `detail` può essere null |
| POST | `/api/v1/notifications/read` | `{"ids":["..."]}` o `{"all":true}` segna lette; `{"ok":true,"unread":N}`; altro corpo = 400. `/api/v1/state` ha `notifications_unread` per i profili con lo schermo `notifications` |

Ogni scrittura risponde con la lista aggiornata. Un uid sconosciuto dà 404: l'app lo toglie dalla coda invece di riprovare. Lo stato porta `"shopping": {"open": N}` (Home: "Spesa · N"). In voce l'app espone `add_todo`/`read_todo` di TECHO5.

**Spesa su Telegram** (`telegram.py`, HANDOFF §12u). `POST /api/v1/shopping/send_telegram` (token del dispositivo, profilo con `spesa`) legge le cose aperte (`todo.get_items`, sola lettura) e le manda al gruppo con `sendMessage` (HTTPS, 10 s, solo stdlib): `{"ok":true,"count":N}`; lista vuota → `count: 0` e nessun messaggio; 429 `{"retry_after"}` se lo stesso dispositivo ha mandato meno di 30 s fa; 502 `{"error":"telegram: …"}` se Telegram rifiuta o non risponde. Il messaggio (HTML) è una lista da supermercato: «🛒 Spesa — gio 12 nov · 7 cose», reparti in ordine di giro (🥦 Frutta e verdura, 🥖 Pane e forno, 🥩 Carne e pesce, 🧀 Latticini e uova, 🥫 Dispensa, 🧊 Surgelati, 🧴 Casa e igiene, 🍷 Bevande, 📦 Altro; parole chiave in `SECTIONS`), una riga «▫️ cosa» per voce, «Inviata da Boxy · CyberTick». Un pulsante per voce la spunta ▫️→✅ **solo nella chat** (nessuna scrittura su HA): long polling `getUpdates` da cyberhub, nessun webhook né porta aperta; il messaggio si ricostruisce dai suoi pulsanti, quindi un riavvio non perde le spunte. Anche da `/admin` (pulsante) e `docker compose exec cucina-app python3 server.py telegram-spesa`. Segreti: `devices-secrets/telegram-token` e `telegram-chat` (uid 10001, 600), montati in `/run/telegram_token` e `/run/telegram_chat`; il token non va mai in log.

**Scene.** Profilo con `scene` in `screens`:

```json
"scenes": [{"id": "script.tutto_spento", "name": "Tutto spento", "icon": "power", "confirm": true}],
"alerts": []
```

`POST /api/v1/scenes/<entity_id>/run` chiama `scene.turn_on` o `script.turn_on`, solo per gli id del profilo (altrimenti 404). Nello stato: `scenes` = `[{id, name, icon, available}]` e `alerts` = `[{id, text, level, since}]`. Un avviso `{"id", "when", "text", "after_s", "level": "warn"|"info"}` è attivo quando l'entità vale `when` da almeno `after_s` secondi (da `last_changed`); i `warn` vengono prima. Gli stati vengono dalla stessa cache di 2 s di `/api/v1/state`. Icone: `power`, `tv`, `dinner`, `film`, `moon` e quelle dell'app (`bulb`, `home`, `scene`…).

**Configurato in HA (11/11/2026).**
- `script.tutto_spento` (editor script / `scripts.yaml`): `light.turn_off` su un elenco esplicito delle 15 luci (`light.anticamera`, `camera`, `camera_dany`, `camera_sx`, `camera_vale`, `cameretta`, `cucina`, `cucina_interna`, `cucina_interna_2`, `faretti`, `giardino`, `ospiti`, `sala`, `soggiorno`, `tavolo`). **Solo luci, mai `switch.*`**: una presa alimenta il frigo. Lo schermo dell'Echo (`light.kitchen_cucina_screen`) è escluso. Una luce nuova va aggiunta a mano.
- Le scene della specifica (`scene.cena`, `script.film`) non esistono e non sono nel profilo. In HA ci sono solo le scene Tuya `scene.camera_dx_on/off` e `scene.se_camera_dx_switch_1_on/off`: per mostrarle basta aggiungerle a `scenes`.
- Avvisi: `alerts` è vuoto perché mancano le entità. Servono `binary_sensor.porta_ingresso` (sensore porta) e, per "Lavatrice finita", una presa con misura di consumo e un'automazione che accende `input_boolean.lavatrice_finita`. Poi si aggiunge al profilo, per esempio `{"id": "binary_sensor.porta_ingresso", "when": "on", "text": "Porta d'ingresso aperta", "after_s": 120, "level": "warn"}`.

## Camera dell'Echo (HANDOFF §12bb)

`camera.py`: `/cucina` sul bot Telegram (solo membri di CyberHouse, foto solo in privato, cancellata dopo 10 min) e il live per Home Assistant. Endpoint: `POST /api/v1/camera/frame?req=` (il JPEG dell'Echo, solo in RAM), `GET /api/camera/hold` (solo loopback: lo chiama il `runOnDemand` di MediaMTX sul path `cucina` e tiene accesa la camera finché resta aperto). Comandi `camera_photo {req}` e `camera_live {on}`. Registro senza immagini in `history/camera-log.jsonl`; `ECHO_CAMERA_DEVICE` (default `cucina`, `none` lo spegne).
