package it.cyberzec.cybertick

import android.app.Application
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.media.AudioManager
import android.util.Log
import androidx.core.content.edit
import com.cybertick.voice.VoiceState
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.withTimeoutOrNull
import it.cyberzec.cybertick.ui.ClearAsk
import it.cyberzec.cybertick.ui.Dictation
import kotlinx.coroutines.launch
import kotlinx.serialization.encodeToString
import java.time.Instant
import java.time.ZoneId
import kotlin.math.roundToInt

/**
 * The installed versionCode. Not BuildConfig.VERSION_CODE: the per-ABI APKs get theirs from the splits (base * 10 + ABI,
 * app/build.gradle.kts), which BuildConfig does not see. Set first thing in App.onCreate.
 */
object Version {
    @Volatile var code = BuildConfig.VERSION_CODE
    @Suppress("DEPRECATION") fun init(ctx: Context) { code = runCatching { ctx.packageManager.getPackageInfo(ctx.packageName, 0).longVersionCode.toInt() }.getOrDefault(code) }
}

class App : Application() {
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    lateinit var hub: Hub
    /** Process-wide timers: they keep counting and ringing while another app is in front. */
    lateinit var timers: TimerController
    private lateinit var timerEngine: TimerEngine
    lateinit var alarms: AlarmController
    lateinit var settings: SettingsStore
    lateinit var voice: Voice
    lateinit var ringer: Ringer
    private lateinit var ringNotifier: RingNotifier
    lateinit var appliances: ApplianceStore
    /** Voice tools the feature pages add (VoiceTools.kt). */
    val voiceTools = ToolRegistry()
    /** Inside the "Non disturbare" hours right now. */
    val quiet = MutableStateFlow(false)

    fun zone(): ZoneId = runCatching { ZoneId.of(hub.profile.value.timezone) }.getOrDefault(ZoneId.systemDefault())

    @OptIn(ExperimentalCoroutinesApi::class)
    override fun onCreate() {
        super.onCreate()
        Version.init(this)
        CrashReporter.install(this) // first: a crash in the rest of onCreate is reported too
        hub = Hub(this, scope)
        settings = SettingsStore(this, hub.profile, scope)
        val prefs = getSharedPreferences("timers", Context.MODE_PRIVATE)
        val saved = runCatching { json.decodeFromString<List<Timer>>(prefs.getString("list", "[]")!!) }.getOrDefault(emptyList())
        timerEngine = TimerEngine(saved, System::currentTimeMillis, settings.value.value.ringMinutes.coerceIn(1, 60) * 60_000L) { prefs.edit { putString("list", json.encodeToString(it)) } }
        timers = timerEngine
        alarms = AlarmController(this, ::zone, settings.value.value.ringMinutes.coerceIn(1, 60) * 60_000L)
        ringer = Ringer(this)
        ringNotifier = RingNotifier(this)
        voice = Voice(this)
        registerFeatureTools(this, voiceTools)
        appliances = getSharedPreferences("appliances", Context.MODE_PRIVATE).let { p -> ApplianceStore({ p.getString(it, null) }, { k, v -> p.edit { putString(k, v) } }) }
        startFleet() // device owner, OTA, heartbeat, remote commands (Heartbeat.kt)

        // shortcut: in-process ticker for timers, so a killed process rings a timer only on next start (HOME restarts it); alarms also have AlarmManager.
        scope.launch {
            var announced: String? = null // key of the ring the notification is up for
            var wasRinging = false
            while (true) {
                val s = settings.value.value
                timerEngine.ringMaxMs = s.ringMinutes.coerceIn(1, 60) * 60_000L
                val t = timerEngine.tick()
                val a = alarms.engine.tick(s.ringMinutes.coerceIn(1, 60) * 60_000L)
                val note = ringNote(a, t, Foreground.on)
                if (note?.first != announced) {
                    runCatching { if (note == null) ringNotifier.clear() else ringNotifier.show(note.second, note.third) }.onFailure { Log.w("App", "ring notification", it) }
                    announced = note?.first
                }
                val rang = a != null || t != null
                if (rang != wasRinging) { wasRinging = rang; Log.i("App", "ring ${if (rang) "start" else "end"} (alarm ${a != null}, timer ${t != null}, pipeline ${voice.pipeline.value != null})") }
                voice.pipeline.value?.let { pipeline ->
                    pipeline.stopCurrentTimer = if (a == null && t != null) {
                        {
                            val active = timerEngine.ringing.value
                            if (alarms.engine.ringing.value != null || active?.id != t.id ||
                                active.endsAt != t.endsAt || !timerEngine.cancel(t.id)) false
                            else {
                                ringer.stop()
                                pipeline.stopCurrentTimer = null
                                pipeline.ringing = false
                                true
                            }
                        }
                    } else null
                    pipeline.ringing = rang
                }
                runCatching {
                    when {
                        a != null -> ringer.play(s.alarmSound, s.ringRamp, voice.busy.value)
                        t != null -> ringer.play(s.timerSound, s.ringRamp, voice.busy.value)
                        else -> ringer.stop()
                    }
                }.onFailure { Log.w("App", "ringer", it) }
                val m = Instant.now().atZone(zone()).let { it.hour * 60 + it.minute }
                quiet.value = s.quietAt(m)
                delay(250)
            }
        }
        scope.launch { hub.profile.map { it.timezone }.distinctUntilChanged().drop(1).collect { alarms.engine.rearmAll() } } // zone change: alarms follow the wall clock
        registerReceiver(object : BroadcastReceiver() { // clock or zone set by hand / network
            override fun onReceive(c: Context, i: Intent) = alarms.engine.rearmAll()
        }, IntentFilter().apply { addAction(Intent.ACTION_TIME_CHANGED); addAction(Intent.ACTION_TIMEZONE_CHANGED) })
        scope.launch { combine(settings.value, quiet) { s, q -> s to q }.collect { (s, q) -> applyAudio(s, q); voice.apply(s, q) } }
        scope.launch { combine(hub.profile, hub.voiceKey) { _, _ -> }.collect { voice.sync() } }
        // Washer/dryer alerts (HANDOFF §12at): spoken from the polled state, only when nothing else is talking or ringing
        val announcer = ApplianceVoice(appliances, { hub.stateJson.value.takeIf { System.currentTimeMillis() - hub.lastSync.value < 60_000 } }, {
            voice.pipeline.value?.state?.value == VoiceState.Idle && timers.ringing.value == null && alarms.engine.ringing.value == null && !Dictation.on && !ClearAsk.pending
        }) { voice.pipeline.value?.say(it) }
        scope.launch {
            while (true) {
                delay(1000)
                if (announcer.step()) { // let the speech start, then wait for it to end before the next one
                    withTimeoutOrNull(15_000) { voice.busy.first { it } }
                    withTimeoutOrNull(60_000) { voice.busy.first { !it } }
                }
            }
        }
        scope.launch { voice.pipeline.flatMapLatest { it?.state ?: flowOf(VoiceState.Idle) }.collect { state ->
            if (state == VoiceState.Listening) runCatching { ringer.muteNow() }
                .onFailure { Log.w("App", "immediate ring mute", it) }
            voice.onState(state)
        } }
    }

    /** Volumes 0..30 onto the streams: voice answers play on music, rings on alarm, earcon/taps on system. */
    private fun applyAudio(s: Settings, quiet: Boolean) {
        val am = getSystemService(AudioManager::class.java)
        fun set(stream: Int, level: Int) = runCatching {
            am.setStreamVolume(stream, (level.coerceIn(0, 30) * am.getStreamMaxVolume(stream) / 30f).roundToInt(), 0)
        }.onFailure { Log.w("App", "volume $stream: ${it.message}") } // Do Not Disturb may refuse
        set(AudioManager.STREAM_MUSIC, s.volVoice)
        set(AudioManager.STREAM_ALARM, s.volAlarm.coerceAtLeast(3)) // an alarm must stay audible: the voice "volume 0" does not touch it
        set(AudioManager.STREAM_SYSTEM, if (quiet) 0 else s.volSystem)
    }
}

val Context.app get() = applicationContext as App
