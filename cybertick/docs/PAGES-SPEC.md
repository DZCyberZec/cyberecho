# CyberTick: spec for the missing pages (kitchen, Echo Show 8)

Kitchen only. Coordinates in 1280×800 dp. Italian strings in `strings_<feature>.xml`.

## 0. Common rules

- **Look** (mockups Main/Ricetta/Energia): glass `Tile` (Ink α .36–.42, 1 px white α .18, radius 22) on the live sky. Primary action: lime `#C5F56C` filled, text `#080E10`. Secondary: lime outline + α .12 fill. Teal `#2FD6A6` info, `#FFC531` warning, `#FF8C46` offline/error. Text in Manrope, numerals in DM Sans.
- **Frame:** header y24 h72 (`‹ Casa` pill left, title 40/800, actions right); content y112–776, x24–1256. Body ≥24 px, anything read at 3 m ≥34 px, timers/temperatures DM Sans ≥40. Controls ≥72 px visible, hit area ≥88×88.
- **States** (shared `StateCard`): *loading* = skeleton tiles pulsing α .25↔.45 (1.2 s), no spinners; *empty* = sentence + next action; *offline* = cached data + chip "Offline · dati delle HH:MM"; *error* = message + "Riprova".
- **Animation:** `graphicsLayer` alpha/translation/scale only, no blur; enter 250 ms fade + 12 px rise, stagger 30 ms. Fullscreen video pauses the sky (`sky.setRunning(false)`).
- **Backend:** paths below are under `/api/v1`, Bearer auth, profile-gated (else 404); HA failure → 502. Stdlib only; one module `cucina-app/<feature>.py` + test each; fixtures in `tools/mock_backend.py`.
- **Voice:** where TECHO5 has a tool, copy its name, arguments and English result text exactly; ehigpt-bridge's fast path and replies then work unchanged.

## 1. Ricette

**Storage:** `recipes/<id>.json` on a new rw volume `./recipes:/app/recipes` (uid 10001). Writes are atomic (tmp + `os.replace`).
```json
{"id":"ragu","title":"Ragù alla bolognese","servings":4,"total_min":150,"image":"ragu.jpg","source_url":"https://…",
 "video":{"kind":"mp4","url":"/api/v1/recipes/media/ragu.mp4"},
 "ingredients":[{"text":"500 g macinato","qty":500,"unit":"g","name":"macinato"}],
 "steps":[{"text":"Sfuma con il vino…","timer_s":300,"video_at_s":412}]}
```
**Video** is `null` or `{kind: mp4|hls, url}` (relative URLs get the server base and Bearer). It is the plug point: future server-side resolvers fill it; the app never sees YouTube (`embedUrl` dropped, `source_url` kept).

**Endpoints:**
- `GET /recipes` → `{"recipes":[{id,title,servings,total_min,image_url,has_video}]}`
- `GET /recipes/{id}` → full recipe; `GET /recipes/{id}/image` → JPEG
- `GET /recipes/media/{file}` → MP4 with **Range/206** (seeking); names `[a-z0-9._-]+`
- `POST /recipes/import {"url"}` → 201 with the recipe · 400 for a bad or private URL · 422 `{"error":"nessuna ricetta schema.org trovata"}`
- `POST /recipes/{id}/delete`
- `/admin` gets an import form and a list with delete.

**Import** (trust boundary):
- http/https only; refuse private/loopback/link-local IPs; 10 s, 2 MB cap. `html.parser` collects `application/ld+json`; walk lists and `@graph` for `@type` containing `Recipe`.
- Map:
  - `recipeYield` → its first integer, default 4;
  - `totalTime` (or `prepTime` + `cookTime`), ISO-8601, → minutes;
  - `recipeInstructions` (strings, `HowToStep.text`, flattened `HowToSection`) → steps;
  - `image` → downloaded, ≤3 MB;
  - `video.contentUrl` → kept only for `.mp4`/`.m3u8`.
- Step timer: first match of `(\d+(?:[.,]\d+)?|una?|mezz)['\s]*(?:-\s*\d+\s*)?(ore|ora|h|minuti|minuto|min|secondi|sec)`.
- Ingredient: a leading `½`, `1/2`, `1,5` or `500` plus an optional unit gives `qty`; "q.b." gives `null`.

**List page:**
- Header pills "Cerca", "Importa" (URL field). Grid 4 × 296 w, cards 320 h: 200 h image, title 26/700, meta `4 pers · 2 h 30 · ▶`.

**Cooking mode** (detail, as in `Ricetta.dc.html`):
- Header: `‹ Ricette`, title, `− 4 persone +` (72×72).
- Left column (x24, w736):
  - Media y112 h300: PlayerView or image, 96 ø play, tap = fullscreen.
  - Ingredients y428–680, 24/1.45; scaled quantities bold lime.
- Step card (x776, w480, y112–680):
  - "PASSO 3 DI 8" (lime 20/800) + progress dots; text 34/600 (shrinks to 28); "Avvia timer 5 min" pill (72 h) if `timer_s`; "Guarda questo passo" seeks to `video_at_s`.
- Bottom bar (y696, h80): `‹ Indietro` (360 w), the soonest timer with a DM Sans 40 countdown (tap → Timer), and `Avanti ›` (lime). On the last step it reads "Fine ✓".
- Swipe = avanti/indietro; steps crossfade + 24 px slide (220 ms).

**Behaviour:**
- `keepAwake`: no idle-home, night view or dimming. Step and servings resume for 12 h.
- A step timer is `timers.start(timer_s*1000, "<titolo> · passo N")`.
- Scaling: `qty*servings/base`, rounded to ¼ below 10.
- Recipes, list and images cached for offline.

**Player:**
- Media3 ExoPlayer (`exoplayer`, `-hls`, `-ui`), one pinned stable version ≥1.6.1.
- `PlayerView` in `AndroidView` with `surface_type=texture_view` (the sky is already a SurfaceView).
- Controls hide after 3 s, ±10 s buttons, volume .2 while `voice.busy`, released on leave.

**Voice:**
- `recipe_step {action: next|previous|repeat|start_timer}` → `step 4 of 8: <text>`, or `error: no recipe is open`.
- `open_recipe {name}` → `showing <title>`.

**Acceptance:**
1. A `@graph` fixture imports; a page without a recipe gives 422; `http://192.168.1.5/x` gives 400.
2. `Range: bytes=0-99` returns 206 with 100 bytes.
3. Going from 4 to 6 servings shows "750 g"; "q.b." stays as it is.
4. 5 min idle, or 23:00, neither leaves nor dims cooking mode.
5. A step timer shows on Home and survives a restart.
6. With the server down, an opened recipe still renders.
7. A 720p MP4 plays with <5% "Frame deadline missed".

## 2. Spesa

**HA:**
- Add the *Shopping list* integration; it creates `todo.shopping_list`. Profile: `"shopping":{"entity":"todo.shopping_list"}`.
- Services used:
  - `todo.get_items` (with `?return_response`, `status:["needs_action","completed"]`; the response is `service_response[entity].items[]{uid,summary,status}`)
  - `todo.add_item {item}`
  - `todo.update_item {item:<uid>,status}`
  - `todo.remove_item {item:[uid]}`
  - `todo.remove_completed_items`

**Endpoints:**
- `GET /shopping` → `{"items":[{"uid","name","done"}]}`
- `POST /shopping/add {"name"}` (trimmed, 1–60 characters)
- `POST /shopping/{uid}/done {"done"}`
- `POST /shopping/{uid}/remove`
- `POST /shopping/clear_done`
- `state.shopping={"open":N}`, shown on Home as "Spesa · 3".

**Layout:**
- Header "Svuota spuntati" (confirm). List x24 w736: 88 h rows, 56 ø circle, 30/600; done rows last, α .45, struck. Tap toggles; long-press removes (4 s "Annulla").
- Right column (x776, w480):
  - add card h160 (30 px field, 88 h "Aggiungi"); "Frequenti": 12 most-added (local count) as 72 h chips; hint «Alexa, aggiungi il latte alla lista della spesa».
- The list polls every 5 s while the page is open.
- **Offline:** optimistic; failed writes queue in prefs (`shopping_queue`), replayed in order; chip "In attesa di sincronizzazione (N)".
- **Animation:** rows slide in over 200 ms; a check fills the circle (scale .6→1) and draws the strike over 180 ms; `animateItem` moves the row.

**Voice:**
- TECHO5's `add_todo {item,list}` → `added to the spesa list`.
- `read_todo` → `on the spesa list: latte; uova` / `nothing is left on the spesa list`.
- A list name that is empty or contains spesa/shopping is accepted; anything else is an error. The bridge already handles these phrasings.

**Acceptance:** HA add visible ≤6 s; voice add and device check reach HA; offline add lands exactly once; clear removes only completed.

## 3. Telecamere

**BombeCam** (from its repo, `mqtt_discovery.go` and `snapshot.go`):
- RTSP `rtsp://<host>:8554/<stream>`, HLS `http://<host>:8888/<stream>/index.m3u8` (optional user `bombecam`); snapshot `http://<host>:8655/api/v1/cameras/<stream>/snapshot.jpg` (FFmpeg).
- MQTT discovery per camera: `switch.<cam>_spotlight`, `button.<cam>_pan_left|pan_right|tilt_up|tilt_down` (400 ms move each), `select.<cam>_night_vision`, `binary_sensor.<cam>_stream_online`. Commands go via the Osaio cloud (~1 s).

**Gaps:**
- **No motion event** in BombeCam: use Frigate (BombeCam generates its config) → `binary_sensor.<cam>_person_occupancy`; popup optional per camera. K1 has no doorbell; the popup takes any `binary_sensor`.
- K1 is unverified (BombeCam tested on WS03): check stream, codec, PTZ first; if the MT8163 can't decode H.265, use substream/transcode.

**Profile:**
```json
"bombecam":{"host":"192.168.1.70","password_file":"/run/bombecam_pw"},
"cameras":[{"id":"giardino","name":"Giardino","stream":"giardino","ptz_prefix":"button.giardino_",
  "spotlight":"switch.giardino_spotlight","online":"binary_sensor.giardino_stream_online",
  "motion":"binary_sensor.giardino_person_occupancy"}]
```

**Endpoints:**
- `GET /cameras` → `{"cameras":[{id,name,online,spotlight,ptz,rtsp,hls,snapshot}]}`. Stream URLs carry credentials, so only devices with `cameras` in their profile get them.
- `GET /cameras/{id}/snapshot.jpg`: proxied, cached 2 s, 4 s timeout (then 504).
- `POST /cameras/{id}/ptz {"dir"}` → `button.press` on `ptz_prefix + pan_left|pan_right|tilt_up|tilt_down`.
- `POST /cameras/{id}/spotlight {"on"}` → `switch.turn_on` / `switch.turn_off`.
- `state.camera_events=[{id,since}]`.

**Grid:** two 608×342 tiles at x24 and x648, y112. Under each: name (28/700), an online dot and an 88 h "Faro" toggle. Snapshots refresh every 2 s with a 300 ms crossfade, never flashing black.

**Live** (fullscreen, sky paused):
- Player: `RtspMediaSource.Factory().setForceUseRtpTcp(true)` with `DefaultLoadControl` buffers of 300/1500/200/300 ms. Fall back to HLS if there is no frame after 5 s. The last snapshot stays on screen until the first frame arrives.
- Overlays (hide after 5 s): `‹` (88), name, LIVE dot; 104×104 D-pad bottom-right (hold repeats 600 ms); spotlight (104) bottom-left; mute (starts off). Auto-close after 3 min.

**Motion popup:**
- On `motion` off→on: 420×300 card top-right, snapshot every 1 s, "Movimento · Giardino", "Guarda"/"Chiudi"; closes after 30 s; ≤1 per camera per 2 min.

**States:** offline camera = grey last snapshot + "Non in linea"; BombeCam down → "Riprova".

**Acceptance:** snapshots ≤3 s; first live frame ≤2 s, latency ≤1.5 s (stopwatch); arrows move; spotlight in HA ≤3 s; popup ≤6 s; closing live releases the player.

## 4. Timer e sveglie

From the Home timer tile ("Tutti") and voice.

**Engine:**
- `TimerController.extend(id, deltaMs)` (moves `endsAt` and `totalMs`, cap `MAX_MS`), `rename(id,label)`; `AlarmEngine.update(id,h,m,days,label)`. Unit tests.

**Layout:**
- Left (x24, w736), "Timer":
  - 120 h rows: label 28/700, DM Sans 56 countdown, `Progress`, then `+1'`, `+5'` and `✕` (88×88 each);
  - a ringing row pulses lime (α .6↔1, 800 ms);
  - presets below, as 96 h chips in 3 columns.
- Right (x776, w480), "Sveglie":
  - 104 h rows: time in DM Sans 48, `Days.italian`, and a `Toggle`;
  - tapping a row opens an edit sheet (`TimeStep`, day chips L–D, label, "Elimina");
  - an 88 h "+ Nuova sveglia".

**Presets:** profile `"timer_presets":[{"label":"Pasta","s":600}]`. Defaults in `default_profile.json`: Pasta 10', Uova sode 9', Uova alla coque 3', Riso 18', Tè 4', Pizza 12', Arrosto 60', plus "Personalizzato…".

**Acceptance:** `+5'` on 2:00 → 7:00, survives restart; presets start labelled timers; edited alarms reschedule.

## 5. Meteo dettaglio

**Backend:**
- `fetch_weather`:
  - `forecast_days` becomes 7;
  - hourly adds `precipitation_probability,precipitation,apparent_temperature,wind_speed_10m,uv_index`;
  - daily adds `precipitation_sum,uv_index_max,wind_speed_10m_max`;
  - `state.weather` stays as it is.
- Air: `air-quality-api.open-meteo.com/v1/air-quality` with `current=european_aqi,pm2_5,pm10,ozone,grass_pollen,olive_pollen,birch_pollen,alder_pollen,mugwort_pollen,ragweed_pollen`, cached 1 h.
- `GET /weather` →
```json
{"days":[{"date":"2026-11-11","dow":"mer","icon":"rain","desc":"Pioggia","max":15,"min":9,"pop":80,"rain_mm":6.2,"uv":2,"wind":24}],
 "hours":[{"t":0,"h":"14","temp":13,"feels":11,"pop":60,"mm":0.4,"icon":"rain","night":false}],
 "sun":{"rise":0,"set":0},"air":{"aqi":32,"label":"Discreta","pm25":8,"pm10":14,"o3":61,"pollen":{"graminacee":3}},
 "credit":"Meteo: Open-Meteo.com (CC BY 4.0)"}
```
  - `hours` covers the next 24 h; `air` is null on failure.
  - EAQI labels: <20 Buona, <40 Discreta, <60 Moderata, <80 Scadente, <100 Molto scadente, otherwise Pessima.
  - Pollen (grains/m³): <10 basso, <50 medio, otherwise alto; only non-zero pollens are listed.
- `GET /radar` → `{"zoom":7,"center":{lat,lon},"base":<url>,"frames":[{"t","tile","nowcast"}],"credit":"Weather data by RainViewer · NASA GIBS"}`
  - Source: `api.rainviewer.com/public/weather-maps.json`, cached 10 min; last 6 past frames plus nowcast.
  - Tile: `<host><path>/256/{z}/{x}/{y}/2/1_1.png`.
  - Base: `gibs.earthdata.nasa.gov/wmts/epsg3857/best/BlueMarble_ShadedRelief_Bathymetry/default/GoogleMapsCompatible_Level8/{z}/{y}/{x}.jpeg`.
- **RainViewer terms** (rainviewer.com/api.html, read today): "personal and educational use only", attribution "Weather data by RainViewer" required (FAQ), no key/SLA, cache aggressively. Kitchen = personal: OK; a lodge needs commercial terms. Free tiles: zoom ≤7, color scheme 2 (TECHO5's 2026 client).

**Layout:**
- Left column (x24, w736):
  - *Now* (y112, h200): icon 120, DM Sans 96 temperature, desc, feels-like and wind. Also a 280×140 **sun arc** with the sun dot at the elapsed fraction of daylight (moon at night), sunrise/sunset times and day length.
  - *Hourly chart* on Canvas (y328, h220): lime temperature line, teal α .5 rain-probability bars, labels every 3 h, an "ora" marker.
  - *Radar* (480 w) and *air/pollen* (240 w) side by side at y564, h212.
- Radar details: a 4×3 grid of 256 px tiles (RGB_565, LRU ~12 MB), a darkened base and a lime home dot. 600 ms per frame with a 1.5 s hold on the latest; labels "14:20" / "+30 min". Tap → fullscreen. It stops when not visible.
- Right column (x776, w480): 7 rows of 80 h: day 26/700, icon 44, teal pop %, and a min–max bar scaled to the week.
- Chart line draws in over 600 ms; sun dot updates each minute.

**Voice:** TECHO5's `show_on_screen {page: weather|radar|calendar}`:
- weather or radar opens Meteo (radar fullscreen) → `the weather page is going up on the screen`;
- calendar → error.

**Acceptance:** 7 days, 24 hours; radar loops ≥6 frames with credit; air failure hides only its card; «Alexa, mostra il radar» works.

## 6. Scene e casa

**Profile:**
```json
"scenes":[{"id":"scene.cena","name":"Cena","icon":"dinner"},{"id":"script.film","name":"Film","icon":"tv"},
          {"id":"script.tutto_spento","name":"Tutto spento","icon":"power","confirm":true}],
"alerts":[{"id":"binary_sensor.porta_ingresso","when":"on","text":"Porta d'ingresso aperta","after_s":120,"level":"warn"},
          {"id":"input_boolean.lavatrice_finita","when":"on","text":"Lavatrice finita","level":"info"}]
```
**HA setup:** scenes in HA's editor; `script.tutto_spento` turns off lights only, never plugs (fridge); "Lavatrice finita" needs a metering plug + HA automation.

**Endpoints:**
- `POST /scenes/{entity_id}/run` → `scene.turn_on` or `script.turn_on`; only ids in the profile, otherwise 404.
- `state.scenes=[{id,name,icon,available}]`.
- `state.alerts=[{id,text,level,since}]`: an alert counts once the entity's state has equalled `when` for at least `after_s` (from `last_changed`).

**Page "Scene":**
- 400×300 tiles in 3 columns: icon 72, name 34/800.
- A tap flashes a lime border and a check (300 ms) and runs a ring pulse (scale 0→1.4 with fade). Tiles with `confirm` ask first.
- The active alerts are listed below.

**Home:** the most severe alert shows as a pill at x48 y592 w640 h64 with "+N" for the rest; tap → Scene. An alert can be dismissed until its state changes.

**Acceptance:** run shows in HA logbook, unknown id 404; door open >120 s → pill ≤7 s, clears on close.

## 7. Radio (minimal, later)

**Layout:** favourites 4×2 tiles 296×150; search with 88 h rows; Home mini-player in the alert slot (split 312/312 with an alert).

**Data:**
- Radio Browser (server from `all.api.radio-browser.info/json/servers`), search `/json/stations/search?name=<q>&countrycode=IT&hidebroken=true&order=clickcount&reverse=true&limit=30`, UA `CyberTick/1.0`.
- On play, call `/json/url/{uuid}`, then play `url_resolved` with ExoPlayer (`USAGE_MEDIA`, ducked under the voice).
- Up to 16 favourites, kept in prefs.

**Voice:** TECHO5's `play_radio {station}` (favourites first, then a search) → `playing <name>`. `stop` also stops the radio.

**Acceptance:** «metti Radio Deejay» plays ≤3 s; `stop` silences; favourites persist.

## 8. Home tweaks

**Voice navigation:**
- Tool: `open_screen {screen: home|luci|telecamere|ricette|spesa|meteo|timer|scene|radio|energia|impostazioni}` → `the <screen> page is up on the screen`. Only screens that are enabled are accepted.
- Bridge fast path, after `_SCREEN`: `(apri|mostra(mi)?|vai (a|al|alla|alle|su)) (le |la |il |i |l')?(luci|telecamere|ricette|(lista della )?spesa|timer|sveglie|scene|radio|energia|impostazioni|casa)`; reply "Ecco <x>.".

**Offline banner:** after 20 s offline, a pill at the top centre (y16, h56): "Server non raggiungibile · dati delle 14:32". It fades in over 300 ms; tap → Rete. Before 20 s only the existing dot shows.

**Onboarding** (when `!hub.configured`; ADB Provision skips it):
1. Benvenuto.
2. Server URL (prefilled `http://192.168.1.70:8099`) and token. "Collega" calls `Api.profile()`:
   - success: shows the profile name;
   - 401: "Token non valido";
   - timeout: "Server non raggiungibile".
3. Microphone permission (`askMic`).

**Nav:** at most 6 items. Meteo opens from the weather block and Timer from the timer tile.

**Acceptance:** «apri le telecamere» switches; banner shows/clears; fresh install onboards; wrong token gets its message.

## 9. Order and work packages

**Order:** P0 → Spesa → Timer → Ricette → Home tweaks → Meteo → Scene → Telecamere (after K1 check) → Radio.

**P0** (coordinator, before the fork; the only edits to shared files):
- `Api.kt`: `get/auth/call` internal, add `post`, `bytes`. `Hub.kt`: `stateJson`, `profileJson` (packages read their keys without touching `Model.kt`).
- `MainActivity.kt`: route the new screens to `XxxRoute(app)` stubs; add `LocalShell{go,keepAwake,pauseSky}`.
- Gradle: pinned Media3 exoplayer, hls, rtsp and ui.
- Voice: a defaulted `DeviceTools.extraSpecs` in `cybertick-voice`; `ToolRegistry` in a new `VoiceTools.kt`.
- `server.py`: a `V1_MODULES` hook (`get`/`post`/`state_extras`) and `ADMIN_SECTIONS`.
- Docker: `COPY *.py`; the recipes volume and the BombeCam password mount.

| WP | Pages | Owns |
|---|---|---|
| **A · Cucina** | Ricette, Timer | `ui/Recipes.kt`, `ui/RecipePlayer.kt`, `RecipeStore.kt`, `ui/TimersPage.kt`, `Timers.kt`, `Alarms.kt` + tests, presets in `default_profile.json`; `recipes.py` + test |
| **B · Casa** | Spesa, Scene, Telecamere | `ui/Shopping.kt`, `ui/Scenes.kt`, `ui/Cameras.kt`, `ui/MotionPopup.kt`; `shopping.py`, `scenes.py`, `cameras.py` + tests; HA/BombeCam section of `cucina-app/README.md` |
| **C · Info & shell** | Meteo, Radio, Home | `ui/Weather.kt`, `ui/Radar.kt`, `ui/Radio.kt`, `ui/Onboarding.kt`, `ui/Banner.kt`, `ui/Home.kt` (reads B's `state.alerts`); `weather_detail.py`; bridge `intents.py`/`replies.py` + tests |

Each WP registers its voice tools via `ToolRegistry`.
