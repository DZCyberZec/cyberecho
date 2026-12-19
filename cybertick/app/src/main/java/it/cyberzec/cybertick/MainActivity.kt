package it.cyberzec.cybertick

import com.cybertick.voice.Diag
import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import android.net.wifi.WifiManager
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings.ACTION_WIFI_SETTINGS
import android.util.Log
import android.view.MotionEvent
import android.view.WindowManager
import android.widget.FrameLayout
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.Density
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import com.cybertick.voice.VoiceState
import com.cybertick.voice.cancellable
import com.cybertick.voice.audio.Earcons
import it.cyberzec.cybertick.ui.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import java.io.File
import java.time.Instant
import kotlin.math.log10

class MainActivity : ComponentActivity() {
    private val hub by lazy { app.hub }
    private val timers by lazy { app.timers }
    private lateinit var sky: SkyView
    private var shown by mutableStateOf("home")
    /** A new screen drops the previous one's keepAwake/pauseSky. */
    private var screen: String
        get() = shown
        set(v) { if (v != shown) { holdAwake = false; skyPaused = false; lastTouch = SystemClock.uptimeMillis() }; shown = v } // the idle minutes count from here: a page opened by voice stays up
    /** State, so cooking mode's keepAwake lifts the night dimming at once. */
    private var holdAwake by mutableStateOf(false)
    private var skyPaused = false
    private val shell = Shell(::go, { holdAwake = it }, { skyPaused = it; updateSky() })
    private var sheet by mutableStateOf(false)
    /** Boxy powering on, once per process: drawn over the first frames of Home, so it adds no wait of its own. */
    private var splash by mutableStateOf(!splashDone)
    private var lastTouch = SystemClock.uptimeMillis()
    private var resumed = false
    /** Night view and dark screen give way to a tap for a minute; "Prova notte" forces night for a while. */
    private var wakeUntil by mutableLongStateOf(0L)
    private var nightPreviewUntil by mutableLongStateOf(0L)
    private var lux by mutableFloatStateOf(-1f)
    private var net by mutableStateOf<NetInfo?>(null)
    private var netMsg by mutableStateOf<String?>(null)
    private var voiceMsg by mutableStateOf<String?>(null)
    private val sensors by lazy { getSystemService(SensorManager::class.java) }
    private val light by lazy { sensors.getDefaultSensor(Sensor.TYPE_LIGHT) }
    private val luxListener = object : SensorEventListener {
        override fun onSensorChanged(e: SensorEvent) { lux = e.values[0] }
        override fun onAccuracyChanged(s: Sensor?, a: Int) {}
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        WindowCompat.setDecorFitsSystemWindows(window, false)
        WindowInsetsControllerCompat(window, window.decorView).run {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
        sky = SkyView(this)
        val ui = ComposeView(this).apply { setContent { Root() } }
        setContentView(FrameLayout(this).apply { addView(sky); addView(ui) })
        if (savedInstanceState == null) handle(intent) // recreated after a process death: its one-shot extras (restart_app, timer_s) already ran
        askMic(first = true)

        lifecycleScope.launch { repeatOnLifecycle(Lifecycle.State.STARTED) { hub.pollForever() } }
    }

    /** The microphone is asked for once at first run (provisioning grants it with adb); the mic button asks again. */
    private fun askMic(first: Boolean) {
        if (app.voice.granted) return
        val prefs = getSharedPreferences("cache", MODE_PRIVATE)
        if (first && prefs.getBoolean("mic_asked", false)) return
        prefs.edit().putBoolean("mic_asked", true).apply()
        if (first && !hub.configured) return // first run: onboarding's step 3 asks, not a dialog over its Welcome
        requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_MIC) app.voice.sync()
        if (requestCode == REQ_LOCATION) refreshNet()
    }

    override fun onNewIntent(intent: Intent) { super.onNewIntent(intent); handle(intent) }
    override fun onResume() {
        super.onResume(); resumed = true; Foreground.on = true; updateSky()
        light?.let { sensors.registerListener(luxListener, it, SensorManager.SENSOR_DELAY_NORMAL) }
        app.voice.sync() // a permission granted from adb while we were away
    }
    override fun onPause() { resumed = false; Foreground.on = false; updateSky(); sensors.unregisterListener(luxListener); super.onPause() }
    override fun onDestroy() {
        if (isFinishing) app.voice.stop() // leaving for good: release the microphone and the foreground service
        super.onDestroy()
    }

    override fun dispatchTouchEvent(ev: MotionEvent): Boolean { lastTouch = SystemClock.uptimeMillis(); return super.dispatchTouchEvent(ev) }

    /** The Energia scene (or a page's fullscreen video) covers the whole screen: no point burning GPU on a hidden sky. */
    private fun updateSky() = sky.setRunning(resumed && screen != "energia" && !skyPaused)

    /**
     * Only the `.Provision` alias (guarded by android.permission.DUMP, i.e. adb shell) may change settings:
     * adb shell am start -n it.cyberzec.cybertick/.Provision --es server http://host:8099 --es token T
     * Ops: --ez restart_app true (clean restart) · --ez release_owner true (kiosk exit) · --ez reset_pin true · --ez camera_probe true
     * Voice diagnostics (numbers only, logcat tag CyberTickDiag, kept across restarts): --ez diag true|false
     * Debug: --es sky night/clear (or auto) · --es screen energia · --ei timer_s 90 --es timer_label Pasta
     * Voice: --ez listen true (push-to-talk) · --es say "testo" · --es inject /data/local/tmp/q.wav (16 kHz mono)
     */
    private fun handle(i: Intent?) {
        if (i?.component?.className?.endsWith(".Provision") != true) {
            if (i?.hasCategory(Intent.CATEGORY_HOME) == true) { screen = "home"; sheet = false } // HOME pressed
            return // ACTION_ALARM only brings us forward: the App's ticker rings what is due
        }
        val server = i.getStringExtra("server"); val token = i.getStringExtra("token")
        if (server != null && token != null) runCatching { hub.saveServer(server, token) }
        if (i.getBooleanExtra("reset_pin", false)) hub.pin.reset() // forgotten Impostazioni PIN
        if (i.getBooleanExtra("restart_app", false)) { RemoteCommands.restart(this); return } // tools/echo.sh restart-app
        if (i.getBooleanExtra("release_owner", false)) Log.i(TAG, "release owner: ${DeviceOwner.release(this)}") // cooperative kiosk exit
        if (i.hasExtra("diag")) {
            Diag.on = i.getBooleanExtra("diag", false)
            getSharedPreferences("diag", MODE_PRIVATE).edit().putBoolean("on", Diag.on).apply()
            Log.i(TAG, "diag ${Diag.on}")
        }
        if (i.getBooleanExtra("camera_probe", false)) CameraProbe.run(this) // ECHO-CAMERA-PLAN step 0: numbers only, in the log
        i.getStringExtra("ts_authkey")?.let { runCatching { DeviceOwner.tailscale(this, it, i.getStringExtra("ts_hostname")) } } // Tailscale MDM login
        i.getStringExtra("sky")?.let { hub.forceSky.value = it.takeIf { it != "auto" } }
        i.getStringExtra("screen")?.let { if (it in SUB) go(it) else screen = it }
        val secs = i.getIntExtra("timer_s", 0)
        if (secs > 0) runCatching { timers.start(secs * 1000L, i.getStringExtra("timer_label") ?: "") }
        val p = app.voice.pipeline.value
        if (i.getBooleanExtra("listen", false)) p?.listen()
        i.getStringExtra("say")?.let { p?.say(it) }
        i.getStringExtra("inject")?.let { path ->
            runCatching { p?.inject(readWav16k(File(path))) ?: Log.w(TAG, "inject: voice not running") }.onFailure { Log.w(TAG, "inject $path: ${it.message}") }
        }
    }

    private fun go(id: String) {
        val p = hub.profile.value
        if (id in ALWAYS || id in p.screens) screen = id // settings stay reachable whatever the profile says
        if (id == "rete") {
            if (checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION), REQ_LOCATION) // only for the SSID
            }
            refreshNet()
        }
        updateSky()
    }

    private fun refreshNet() { lifecycleScope.launch { net = null; net = readNetwork(this@MainActivity, hub) } }

    @Suppress("DEPRECATION")
    private fun reconnect() {
        val ok = getSystemService(WifiManager::class.java).reconnect() // allowed to device owner / system apps only on Android 10+
        netMsg = if (ok) "Riconnessione al Wi-Fi in corso…" else "Android non permette di riconnettere da qui: usa le impostazioni Wi-Fi"
        lifecycleScope.launch { delay(4000); hub.refresh(); refreshNet() }
    }

    private fun previewEarcon(style: Int) = Thread {
        val pcm = Earcons.make(style, (app.settings.value.value.volSystem / 30f).coerceIn(0.15f, 1f))
        runCatching {
            val t = AudioTrack.Builder()
                .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
                .setAudioFormat(AudioFormat.Builder().setSampleRate(24000).setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
                .setBufferSizeInBytes(pcm.size * 2).setTransferMode(AudioTrack.MODE_STATIC).build()
            t.write(pcm, 0, pcm.size); t.play(); Thread.sleep(pcm.size / 24L + 100); t.release()
        }
    }.start()

    /** Target backlight 0..1, or -1 for the system's. */
    private fun brightness(s: Settings, phase: String, night: Boolean, dark: Boolean): Float {
        if (dark) return 0f
        val b = when {
            !s.brightnessAuto -> s.brightness
            light != null && lux >= 0 -> (0.08f + log10(lux + 1f) / 3.2f).coerceIn(0.05f, 1f) // ~0.08 in the dark, full near 1500 lx
            else -> when (phase) { "day" -> 0.85f; "night" -> 0.25f; else -> 0.55f }
        }
        return if (night) b.coerceAtMost(0.15f) else b
    }

    @Composable
    private fun Root() {
        val profile by hub.profile.collectAsState()
        val state by hub.state.collectAsState()
        val online by hub.online.collectAsState()
        val configured by hub.isConfigured.collectAsState()
        val force by hub.forceSky.collectAsState()
        val s by app.settings.value.collectAsState()
        val list by timers.timers.collectAsState()
        val ringing by timers.ringing.collectAsState()
        val alarm by app.alarms.engine.ringing.collectAsState()
        val lastSync by hub.lastSync.collectAsState()
        val pipe by app.voice.pipeline.collectAsState()
        val idle = remember { MutableStateFlow<VoiceState>(VoiceState.Idle) }
        val empty = remember { MutableStateFlow("") }
        val vstate by (pipe?.state ?: idle).collectAsState()
        val heard by (pipe?.lastTranscript ?: empty).collectAsState()
        val said by (pipe?.lastReply ?: empty).collectAsState()
        val noRoute = remember { MutableStateFlow(com.cybertick.voice.Route.None) }
        val route by (pipe?.route ?: noRoute).collectAsState()
        hub.pending.collectAsState().value // recompose on optimistic toggles
        val now by produceState(System.currentTimeMillis()) {
            while (true) { delay(1000 - value % 1000); value = System.currentTimeMillis() }
        }
        val zone = remember(profile.timezone) { app.zone() }
        val minute = Instant.ofEpochMilli(now).atZone(zone).let { it.hour * 60 + it.minute }
        val nightOn = s.nightAt(minute) || now < nightPreviewUntil
        val awake = now < wakeUntil
        // not over onboarding (someone is typing), and the screen never goes black while a timer counts down
        val nightView = nightOn && !awake && screen == "home" && !sheet && ringing == null && alarm == null && vstate == VoiceState.Idle && !VoicePanel.up && configured && !OnboardingFlow.active
        val dark = nightView && s.nightScreenOff && now >= nightPreviewUntil && list.isEmpty()
        val skyP0 = remember(now / 30_000, state?.weather, force, zone) { Sky.params(now / 1000, state?.weather, zone, force) }
        val k = if (!s.skyAnim) 1f else listOf(0.6f, 0.8f, 1f)[s.skyLevel.coerceIn(0, 2)]
        val skyP = remember(skyP0, k) { skyP0.copy(clouds = skyP0.clouds * k, rain = skyP0.rain * k, snow = skyP0.snow * k, stars = skyP0.stars * k) }
        val lift by animateFloatAsState(skyP.tileLift(), tween(3000), label = "tileLift")
        val lastForce = remember { arrayOf<String?>("") }
        LaunchedEffect(skyP) { sky.setSky(skyP, snap = force != lastForce[0]); lastForce[0] = force } // debug changes snap, weather/time cross-fades
        LaunchedEffect(s.skyAnim, s.skyLevel, nightOn) {
            sky.divisor = when { !s.skyAnim -> 30; nightOn -> 6; else -> listOf(6, 4, 2)[s.skyLevel.coerceIn(0, 2)] }
            sky.setFrozen(!s.skyAnim)
        }
        val target = brightness(s, skyP.phase, nightOn && !holdAwake && ringing == null && alarm == null, dark)
        LaunchedEffect(target) { Heartbeat.shown = target; window.attributes = window.attributes.apply { screenBrightness = if (target < 0) WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE else target } }
        LaunchedEffect(screen, s.idleMinutes) {
            updateSky()
            while (screen != "home") { // kiosk: wander back home after the idle minutes
                delay(5_000)
                if (!holdAwake && SystemClock.uptimeMillis() - lastTouch > s.idleMinutes.coerceIn(1, 60) * 60_000L) { screen = "home"; sheet = false; updateSky() }
            }
        }
        BackHandler(screen != "home" || sheet) { if (sheet) sheet = false else if (screen in SUB) go("impostazioni") else go("home") }
        val stopVoice: () -> Unit = { if (vstate.cancellable()) VoicePanel.tapped = true; Dictation.end(); ClearAsk.cancel(); pipe?.cancel() } // a tap, the mic or Back: the turn, an open dictation and a pending yes/no all end, silently
        BackHandler(vstate.cancellable()) { stopVoice() } // registered last, so Back stops an active voice turn before it leaves the page

        BoxWithConstraints(Modifier.fillMaxSize()) {
            // Lay out in mockup pixels (1280x800) and scale to whatever panel this runs on.
            val sc = minOf(constraints.maxWidth / 1280f, constraints.maxHeight / 800f)
            CompositionLocalProvider(LocalTileLift provides lift, LocalDensity provides Density(sc, if (s.largeText) 1.15f else 1f), LocalColors provides profile.colors.toColors(), LocalShell provides shell) {
                Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Box(Modifier.size(1280.dp, 800.dp)) {
                        val back = { go("home") }
                        val toSettings = { go("impostazioni") }
                        val lights = state?.lights
                        when {
                            nightView -> NightClock(now, zone, list.firstOrNull()) { wakeUntil = System.currentTimeMillis() + 60_000 }
                            screen == "energia" -> EnergyScreen(state?.energy ?: Energy(), state?.sun, skyP, now, zone, back)
                            screen == "luci" -> LightsScreen(lights?.lights.orEmpty(), lights?.plugs.orEmpty(), hub::isOn, hub::toggle, back)
                            screen == "impostazioni" -> SettingsScreen(profile, hub.server, online, hub.pin, { u, t ->
                                runCatching { hub.saveServer(u, t) }.fold({ getString(R.string.saved) }, { it.message ?: getString(R.string.invalid) })
                            }, ::go, back)
                            screen == "audio" -> AudioScreen(s, profile, pipe != null, voiceMsg, AudioActions(
                                app.settings::update, app.ringer::preview, ::previewEarcon,
                            ) { voiceMsg = if (pipe == null) "Assistente non attivo" else null; pipe?.say("Ciao! Sono l'assistente della cucina. Mi senti bene?"); voiceMsg }, toSettings)
                            screen == "schermo" -> DisplayScreen(s, profile, light != null, app.settings::update, {
                                nightPreviewUntil = System.currentTimeMillis() + 15_000; wakeUntil = 0; screen = "home"; updateSky()
                            }, toSettings)
                            screen == "rete" -> NetworkScreen(net, lastSync, zone, SystemClock.elapsedRealtime(), netMsg, ::refreshNet,
                                { startActivity(Intent(ACTION_WIFI_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }, ::reconnect, toSettings)
                            screen == "ricette" -> RecipesRoute(app)
                            screen == "spesa" -> ShoppingRoute(app)
                            screen == "timer" -> TimersRoute(app)
                            screen == "meteo" -> WeatherRoute(app)
                            screen == "scene" -> ScenesRoute(app)
                            screen == "telecamere" -> CamerasRoute(app)
                            screen == "radio" -> RadioRoute(app)
                            screen == "notifications" -> NotificationsRoute(app)
                            else -> {
                                Home(
                                    now, zone, state, profile, skyP.phase == "night", configured,
                                    hub.quickLights(profile, state), hub::isOn, hub::toggle,
                                    list, { sheet = true }, ::go, lights?.lights?.count(hub::isOn) ?: 0,
                                )
                                if (profile.voice != null && configured && !OnboardingFlow.active) {
                                    val talk = { if (vstate.cancellable()) stopVoice() else pipe?.listen() ?: askMic(first = false) } // a toggle: a tap while a turn is active stops it
                                    MicButton(vstate.cancellable(), Modifier.offset(600.dp, 64.dp)) { talk() }
                                    // Boxy next to the mic: idles and blinks, sleeps in the night hours; a tap talks too
                                    val boxyA by animateFloatAsState(if (VoicePanel.up) 0f else 1f, label = "boxy") // one Boxy at a time: the panel's big one takes over
                                    Boxy(if (nightOn) BoxyMood.Sleeping else BoxyMood.Idle, Modifier.offset(506.dp, 60.dp).size(84.dp, 76.dp).graphicsLayer { alpha = boxyA }
                                        .clickable(remember { MutableInteractionSource() }, null) { talk() }, fps = 20) // 20 fps: a 0.7 px breath needs no more, and Home stays cheap
                                }
                            }
                        }
                        ShellOverlay(app, banner = screen == "home" && !nightView) // offline banner (Home only: pages show their own chip) + voice screen changes
                        if (configured && !online) OfflineDot(Modifier.offset(1252.dp, 14.dp))
                        if (sheet) TimerSheet(now, list, { ms, l -> timers.start(ms, l) }, timers::cancel) { sheet = false }
                        val dictated by Dictation.items.collectAsState()
                        VoiceOverlay(vstate, heard, said, pipe?.level?.let { l -> { l.value } }, route, dictated, holdTaps = Dictation.on || ClearAsk.pending, onCancel = stopVoice)
                        alarm?.let { a -> RingOverlay(ringTitle(a), "timer", { app.alarms.engine.stop() }, { app.alarms.engine.snooze(s.snoozeMinutes) }, s.snoozeMinutes) }
                            ?: ringing?.let { RingOverlay(it.label.ifEmpty { stringResource(R.string.timer_default) }, "timer", timers::stopRinging) }
                        if (splash) Splash { splash = false; splashDone = true }
                        if (dark) Box(Modifier.fillMaxSize().background(Color.Black).clickable(remember { MutableInteractionSource() }, null) {
                            wakeUntil = System.currentTimeMillis() + 60_000
                        })
                    }
                }
            }
        }
    }

    private companion object {
        var splashDone = false
        const val TAG = "CyberTick"
        const val REQ_MIC = 1
        const val REQ_LOCATION = 2
        val SUB = setOf("audio", "schermo", "rete")
        val ALWAYS = setOf("home", "impostazioni") + SUB
    }
}

/**
 * What a page may ask of the activity: [go] to another screen id (profile-gated, as the nav tiles),
 * [keepAwake] (true: no idle return to Home, e.g. a recipe being cooked) and [pauseSky] (true: fullscreen video).
 * Both reset when the screen changes; set them from a DisposableEffect.
 */
class Shell(val go: (String) -> Unit, val keepAwake: (Boolean) -> Unit, val pauseSky: (Boolean) -> Unit)

val LocalShell = staticCompositionLocalOf<Shell> { error("LocalShell is provided by MainActivity") }
