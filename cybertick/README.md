# CyberTick

Native home screen (launcher/kiosk) for the Echo Show 8 (LineageOS 18.1, Android 11) and guest-lodge tablets.
Kotlin + Jetpack Compose UI over a GLES 3.0 shader sky. Everything brand- or home-specific comes from the backend profile.

## Build and test

```sh
export JAVA_HOME=$(brew --prefix openjdk@17)/libexec/openjdk.jdk/Contents/Home
./gradlew assembleDebug test
```

Pinned: Gradle 8.14.3, AGP 8.13.2, Kotlin 2.2.20 (the same as cybertick-voice), Compose BOM 2025.05.01, OkHttp 4.12.0,
kotlinx.serialization 1.9.0, security-crypto 1.1.0. compileSdk/targetSdk 35, minSdk 30. ABIs: arm64-v8a + armeabi-v7a only.

## Modules

- `:app` is the app.
- `:voice` is `../cybertick-voice/voice` (included in `settings.gradle.kts`; both builds share its `build/` dir, so do not
  run them at the same time). The app implements its `DeviceTools` in `Voice.kt` with TECHO5's result wording.

| File | Role |
|---|---|
| `MainActivity.kt` | single activity: immersive, keep-screen-on, HOME, provisioning intent, screen router, brightness |
| `SkyView.kt` | GLSurfaceView + fragment shader (gradient, sun, fbm clouds, rain, snow, stars, hills), half-res, 30 fps |
| `Sky.kt` | port of cucina-app phase/kind/palette + shader parameters |
| `Hub.kt` / `Api.kt` | 5 s polling, offline tolerance, profile refresh, optimistic toggles, EncryptedSharedPreferences |
| `Timers.kt` / `App.kt` | `TimerController`, persisted `TimerEngine`, `Ringer` (bundled sounds, ramp, ducking), the 250 ms ring ticker |
| `Alarms.kt` | `AlarmEngine` (TECHO5 days/time rules, snooze) + `AlarmController` (persisted, `AlarmManager.setAlarmClock`) |
| `Voice.kt` | `AppTools` (the voice tools), `Voice` (pipeline lifetime, audio focus, live settings) |
| `Settings.kt` | audio/screen settings: defaults < profile `settings` < what was set on the device |
| `Network.kt` | the Rete page's Wi-Fi/server/voice-port readings |
| `Pin.kt` | `PinLock`: the Impostazioni › Server PIN (4–6 digits, salted PBKDF2 hash in the encrypted prefs, 5 tries then 30 s) |
| `Ota.kt` / `DeviceOwner.kt` | silent self-update from cucina-app (sha256 + signer checked) / device-owner policies and the cooperative exit |
| `Heartbeat.kt` / `RemoteCommands.kt` / `CrashReporter.kt` | 60 s heartbeat, server commands (long poll + ack, idempotent), last crash as class + line |
| `ui/Boxy.kt` | the mascot drawn on a Canvas (moods idle/listening/thinking/talking/happy/error/sleeping), `boxyMood()`, the start splash |
| `tools/gen_icon.py` | writes the Boxy adaptive icon (`drawable/ic_fg.xml`, `ic_bg.xml`) and the legacy `mipmap-*/ic_launcher.png` |
| `tools/gen_sounds.py` | synthesizes the 5 ring sounds in `res/raw` (no samples: CC0) |
| `ui/` | Home, Energia (Canvas scene), Luci, Impostazioni, placeholders, timer sheet, ring overlay |

The UI is laid out in the mockups' 1280×800 pixel space, then scaled to the panel (`Density(min(w/1280, h/800))`).

## Backend API v1

Every request sends `Authorization: Bearer <deviceToken>`.

- `GET  {server}/api/v1/state` returns the same JSON as cucina-app `/api/state` (`weather`, `sun`, `lights{quick,lights,plugs}`,
  `energy`, …) plus `profile_version`. Unknown keys are ignored and missing ones get defaults.
- `GET  {server}/api/v1/profile` returns a DeviceProfile (below). It is fetched on start and whenever `profile_version` changes,
  then cached. Before that the bundled `assets/default_profile.json` is used.
- `POST {server}/api/v1/lights/{entity_id}/toggle` takes `{}` as its body. The entity id is path-segment encoded.

`tools/mock_backend.py` serves the unit-test fixtures (`app/src/test/resources/*.json`) with times shifted to today.
Its token is `dev` and it listens on port 8790.

## DeviceProfile schema

```jsonc
{
  "version": 3,                       // bump on the server, devices refetch when state.profile_version differs
  "id": "cucina-senigallia",
  "name": "Cucina · Casa Zecca",
  "logo_text": "CyberZec",
  "colors": {"bg": "#080E10", "accent": "#C5F56C", "accent2": "#2FD6A6", "text": "#F1F4EE"},
  "timezone": "Europe/Rome",          // clock and date are shown in this zone, not the device's
  "quick_lights": [{"id": "light.cucina", "name": "Cucina"}, {"id": "light.sala"}],  // empty: use state.lights.quick
  "energy": {"enabled": true, "entities": {"pv_power": "sensor.…"}, "battery_capacity_kwh": 10, "price_eur_kwh": 0.25},
  "screens": ["luci", "telecamere", "ricette", "spesa", "impostazioni", "energia"]   // nav order; "energia" gates the tile
}
```

The backend applies the energy mapping and sends the computed values in `state.energy`. The app only displays those values.
Impostazioni stays reachable whatever `screens` says.

## Voice

The profile's `voice` section (`stt_host`, `stt_port`, `tts_host`, `tts_port`, `llm_url`, `wake_threshold`, `voice`, `place`)
turns the assistant on. The bridge key comes only from `GET /api/v1/voice-secret` and is kept in EncryptedSharedPreferences.
`VoicePipeline` starts with the app once RECORD_AUDIO is granted (asked at first run; the mic button asks again), holds a
microphone foreground service, takes transient audio focus (may-duck) while it listens or speaks, and ducks a ringing alarm.
Tools: timers, alarms, stop, set_volume (voice and alarm volume), weather from the latest backend state; anything else
answers `error: not available on this device`.

## Provisioning and debug

```sh
adb shell pm grant it.cyberzec.cybertick android.permission.RECORD_AUDIO          # voice, without the first-run prompt
adb shell pm grant it.cyberzec.cybertick android.permission.ACCESS_FINE_LOCATION  # Wi-Fi name on the Rete page (else "nascosto")
adb shell am start -n it.cyberzec.cybertick/.Provision --ez listen true           # push-to-talk
adb shell am start -n it.cyberzec.cybertick/.Provision --es say "Ciao"            # speak through the TTS server
adb shell am start -n it.cyberzec.cybertick/.Provision --es inject /data/local/tmp/q.wav  # 16 kHz mono WAV instead of the mic
adb shell am start -n it.cyberzec.cybertick/.Provision --es screen audio          # audio|schermo|rete
```

`adb logcat -s CyberTickVoice` prints each turn's listen/STT/LLM times and `endpoint to first audio`.

The `.Provision` alias requires `android.permission.DUMP`. `adb shell` holds that permission and ordinary apps do not.

```sh
adb shell am start -n it.cyberzec.cybertick/.Provision --es server http://192.168.1.10:8099 --es token <deviceToken>
adb shell am start -n it.cyberzec.cybertick/.Provision --es sky night/clear     # force phase/kind; "auto" clears it
adb shell am start -n it.cyberzec.cybertick/.Provision --es screen energia      # home|energia|luci|impostazioni|…
adb shell am start -n it.cyberzec.cybertick/.Provision --ei timer_s 90 --es timer_label Pasta
```

The server URL and token can also be entered in Impostazioni, behind a PIN that is chosen on first use. The saved token is
never shown there; leaving the field empty keeps it. All of it is stored in EncryptedSharedPreferences. Forgotten PIN:

```sh
adb shell am start -n it.cyberzec.cybertick/.Provision --ez reset_pin true
```

## Home and kiosk

```sh
adb shell cmd package set-home-activity it.cyberzec.cybertick/.MainActivity   # default home: starts at boot
# fresh device with no accounts:
adb shell dpm set-device-owner it.cyberzec.cybertick/.AdminReceiver
```

Release builds are signed with `~/.config/cybertick/release.jks` (password from the macOS Keychain item `cybertick-release`
or `CYBERTICK_KEYSTORE_PASSWORD`); an OTA build needs a higher `-PversionCode=N`. Contract and status:
`../cybertickos/ACCESSO-DOPO-FLASH.md`.

```sh
adb shell am start -n it.cyberzec.cybertick/.Provision --ez release_owner true   # leave device owner, no wipe
```

Being the home app is what starts CyberTick at boot. Device-owner status is the prerequisite for lock-task kiosk mode,
which is not enabled yet.

## Screenshots and frame pacing

```sh
python3 tools/mock_backend.py &
tools/shots.sh <out-dir>          # ANDROID_SERIAL=… when several devices are attached
```

The script takes home day/night/rain/cloudy/snow, Energia day/night, Luci and Impostazioni. It also records
`dumpsys gfxinfo` (Compose) and SurfaceFlinger present intervals for the GL sky.

On Android 11, gfxinfo counts almost every frame as "High input latency" even when there is no input. Read
*Frame deadline missed* instead of *Janky frames*.
