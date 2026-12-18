package it.cyberzec.cybertick

import android.Manifest
import android.content.pm.PackageManager
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.util.Log
import com.cybertick.voice.DeviceTools
import com.cybertick.voice.VoiceConfig
import com.cybertick.voice.VoicePipeline
import com.cybertick.voice.VoiceState
import com.cybertick.voice.audio.Earcons
import it.cyberzec.cybertick.ui.ClearAsk
import it.cyberzec.cybertick.ui.Dictation
import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.jsonObject
import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.time.Instant
import java.time.ZoneId
import java.time.format.TextStyle
import java.util.Locale
import kotlin.math.roundToInt
import kotlin.math.roundToLong

/**
 * The device tools the voice model calls, run on this device with TECHO5's argument shapes and result
 * wording (techo5 echod/internal/feature/assistant/tools.go): the bridge reads these sentences to say
 * its own Italian confirmation without a second model round.
 */
class AppTools(private val app: App) : DeviceTools {
    override suspend fun run(name: String, arguments: String): String = withContext(Dispatchers.Main) {
        val a = runCatching { json.parseToJsonElement(arguments.ifBlank { "{}" }).jsonObject }.getOrDefault(JsonObject(emptyMap()))
        val str = { k: String -> (a[k] as? JsonPrimitive)?.contentOrNull?.trim().orEmpty() }
        val num = { k: String -> (a[k] as? JsonPrimitive)?.let { it.doubleOrNull ?: it.contentOrNull?.trim()?.toDoubleOrNull() } }
        if (name in BUILT_IN) tool(name, str, num) else app.voiceTools.run(name, a) ?: "error: not available on this device"
    }

    override val extraSpecs get() = app.voiceTools.specs

    override fun freshKey(): String? = app.voice.adoptFreshKey()

    // A Spesa dictation (ui/Shopping.kt): the bridge reads the context, the pipeline listens again while it is on.
    override val context get() = if (Dictation.on) Dictation.CONTEXT else if (ClearAsk.pending) ClearAsk.CONTEXT else ""

    // ...and after «Svuota la lista?» it listens once for the yes or no (HANDOFF §12v).
    override fun listenAgain() = Dictation.on || ClearAsk.listenAgain()

    override fun stopRing(): Boolean {
        val rang = app.timers.ringing.value != null || app.alarms.engine.ringing.value != null
        if (rang) { app.timers.stopRinging(); app.alarms.engine.stop() }
        return rang
    }

    override fun silence(): String? = if (Dictation.on) Dictation.closing(Dictation.end()) else ClearAsk.silence()

    private fun tool(name: String, str: (String) -> String, num: (String) -> Double?): String {
        val timers = app.timers
        val alarms = app.alarms.engine
        return when (name) {
            "start_timer" -> {
                val s = num("seconds")
                require(s != null && s >= 1 && s <= 86400) { "seconds must be between 1 and 86400" }
                val secs = s.roundToLong()
                val label = str("label")
                timers.start(secs * 1000, label)
                if (label.isEmpty()) "started a ${words(secs)} timer with no label" else "started a ${words(secs)} timer labeled ${quote(label)}"
            }
            "list_timers" -> {
                val now = System.currentTimeMillis()
                val list = timers.list().filter { it.leftMs(now) > 0 }
                if (list.isEmpty()) "no timers"
                else list.joinToString("; ") { t ->
                    "${if (t.label.isEmpty()) "a timer with no label" else quote(t.label)} with ${words((t.leftMs(now) / 1000.0).roundToLong())} left"
                }
            }
            "cancel_timers" -> cancelTimers(timers.list(), str("label"), str("all").lowercase() == "true", timers::cancel)
            "stop" -> {
                val rang = timers.ringing.value != null || alarms.ringing.value != null
                timers.stopRinging()
                alarms.stop()
                // no media player yet; the answer being spoken is this turn's own (the wake word already cut any earlier one)
                if (rang) "stopped the ringing and anything playing" else "stopped anything playing"
            }
            "set_volume" -> {
                val v = num("level") ?: throw IllegalArgumentException("level is a number")
                val level = v.roundToInt().coerceIn(0, VOLUME_STEPS)
                app.settings.update { it.copy(volVoice = level) }
                "volume is $level of $VOLUME_STEPS"
            }
            "set_alarm" -> {
                val (h, m) = alarmClock(str("time"))
                val al = alarms.set(h, m, Days.parse(str("days")), str("label"))
                "alarm set for ${al.hhmm} (${Days.label(al.days)})"
            }
            "list_alarms" -> alarms.list().joinToString("; ") { al ->
                "alarm at ${al.hhmm}, ${Days.label(al.days)}, ${if (al.on) "on" else "off"}" + if (al.label.isNotEmpty()) ", labeled ${quote(al.label)}" else ""
            }.ifEmpty { "no alarms or reminders" }
            "delete_alarm" -> {
                val list = alarms.list()
                val label = str("label").lowercase()
                val byTime = str("time").isNotEmpty()
                val hm = if (byTime) minuteOf(str("time")) ?: throw IllegalArgumentException("\"${str("time")}\" is not a time as HH:MM") else 0
                var found = list.filter { (!byTime || it.hour * 60 + it.minute == hm) && (label.isEmpty() || it.label.lowercase() == label) }
                if (!byTime && label.isEmpty() && list.size == 1) found = list // "delete the alarm" with one set means that one
                when (found.size) {
                    0 -> "no alarm matched; nothing was deleted"
                    1 -> { alarms.delete(found[0].id); "deleted the ${found[0].hhmm} one" }
                    else -> "${found.size} alarms matched; ask which one, nothing was deleted"
                }
            }
            "weather" -> weatherText(app.hub.state.value, System.currentTimeMillis(), app.zone())
            else -> "error: not available on this device"
        }
    }

    companion object {
        /** cancel_timers: a label cancels its timers; no label cancels the only one, all=true all of them, else asks which (nothing canceled). */
        fun cancelTimers(list: List<Timer>, label: String, all: Boolean, cancel: (String) -> Boolean): String {
            val l = label.trim().lowercase()
            if (l.isEmpty() && !all && list.size > 1)
                return "which timer? there are: " + list.joinToString("; ") { if (it.label.isEmpty()) "one with no label" else quote(it.label) } + "; ask which one, nothing was canceled"
            val n = list.count { (all || l.isEmpty() || it.label.lowercase() == l) && cancel(it.id) }
            return when (n) { 0 -> "no timer matched, and none was canceled"; 1 -> "canceled one timer"; else -> "canceled $n timers" }
        }

        const val VOLUME_STEPS = 30
        /** The ones [tool] runs (the voice library's DeviceToolSpecs); [ToolRegistry] refuses these names. */
        val BUILT_IN = setOf("start_timer", "list_timers", "cancel_timers", "stop", "set_volume", "set_alarm", "list_alarms", "delete_alarm", "weather")
    }
}

/** Go's %q for the labels people say. */
internal fun quote(s: String) = "\"" + s.replace("\\", "\\\\").replace("\"", "\\\"") + "\""

/** tools.go words(): "2 minutes", "1 hour 5 minutes", "40 seconds"; seconds only under an hour. */
internal fun words(totalSeconds: Long): String {
    val h = totalSeconds / 3600; val m = totalSeconds % 3600 / 60; val s = totalSeconds % 60
    val out = ArrayList<String>()
    fun part(n: Long, unit: String) { if (n == 1L) out += "1 $unit" else if (n > 1) out += "$n ${unit}s" }
    part(h, "hour"); part(m, "minute")
    if (h == 0L) part(s, "second")
    return out.joinToString(" ").ifEmpty { "0 seconds" }
}

/** HA-style condition words (home.ConditionWords) for an Open-Meteo WMO code, else for the backend's icon. */
internal fun conditionWords(code: Int?, icon: String, night: Boolean): String = when (code) {
    0 -> if (night) "Clear" else "Sunny"
    1, 2 -> "Partly cloudy"
    3 -> "Cloudy"
    45, 48 -> "Fog"
    51, 53, 55, 61, 63, 80, 81 -> "Rainy"
    65, 82 -> "Pouring"
    56, 57, 66, 67 -> "Sleet"
    71, 73, 75, 77, 85, 86 -> "Snowy"
    95, 96, 99 -> "Thunderstorms"
    else -> when (icon) {
        "sun" -> if (night) "Clear" else "Sunny"
        "partly" -> "Partly cloudy"
        "fog" -> "Fog"
        "rain" -> "Rainy"
        "storm" -> "Thunderstorms"
        "snow" -> "Snowy"
        else -> "Cloudy"
    }
}

/** tools.go's weather result, from the backend's latest state: `now: Cloudy, 14°; today: …; Thursday: …`. */
internal fun weatherText(s: State?, nowMs: Long, zone: ZoneId): String {
    val w = s?.weather ?: throw IllegalStateException("this device has no weather source")
    val sun = s.sun
    val night = sun != null && sun.sunrise > 0 && (nowMs / 1000 < sun.sunrise || nowMs / 1000 >= sun.sunset)
    val parts = arrayListOf(
        "now: ${conditionWords(w.code, w.icon, night)}, ${w.temp}°",
        "today: ${conditionWords(w.code, w.icon, false)}, high ${w.max}, low ${w.min}",
    )
    w.tomorrow?.let { t ->
        val day = Instant.ofEpochMilli(nowMs).atZone(zone).plusDays(1).dayOfWeek.getDisplayName(TextStyle.FULL, Locale.US)
        parts += "$day: ${conditionWords(null, t.icon, false)}, high ${t.max}, low ${t.min}" + (t.pop?.let { ", $it% chance of rain or snow" } ?: "")
    }
    return parts.joinToString("; ")
}

/** Reads a 16 kHz mono 16-bit WAV (afconvert's), for the debug inject intent. */
internal fun readWav16k(f: File): ShortArray {
    val b = ByteBuffer.wrap(f.readBytes()).order(ByteOrder.LITTLE_ENDIAN)
    require(b.getInt(0) == 0x46464952) { "not a WAV" }
    var pos = 12
    var rate = 0
    while (pos + 8 <= b.limit()) {
        val id = b.getInt(pos); val len = b.getInt(pos + 4)
        if (id == 0x20746d66) { require(b.getShort(pos + 10).toInt() == 1 && b.getShort(pos + 22).toInt() == 16) { "WAV must be mono 16-bit" }; rate = b.getInt(pos + 12) }
        if (id == 0x61746164) {
            require(rate == 16000) { "WAV must be 16 kHz, is $rate" }
            val n = minOf(len, b.limit() - pos - 8) / 2
            return ShortArray(n) { b.getShort(pos + 8 + 2 * it) }
        }
        pos += 8 + len + (len and 1)
    }
    throw IllegalArgumentException("WAV without data")
}

/**
 * The voice assistant's lifetime: one [VoicePipeline] for the profile's voice servers and the bridge key,
 * (re)built when either changes; audio focus while it listens or speaks; the settings applied live.
 */
class Voice(private val app: App) {
    private val _pipeline = MutableStateFlow<VoicePipeline?>(null)
    val pipeline: StateFlow<VoicePipeline?> = _pipeline
    /** True while it listens, thinks or speaks: the ring goes mute under it. */
    val busy = MutableStateFlow(false)
    @Volatile private var running: VoiceConfig? = null
    private val tools = AppTools(app)
    private val audio = app.getSystemService(AudioManager::class.java)
    private val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
        .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANT).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
        .build()

    private val guard = app.getSharedPreferences("voice_guard", Context.MODE_PRIVATE).let { p ->
        // commit, not apply: a native crash right after leaves no time for a background write
        StartGuard({ p.getString("starts", null) }, { p.edit().putString("starts", it).commit() }, Version.code)
    }
    private var offReported = false

    val granted get() = app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    /** Starts, restarts or stops the pipeline to match the profile, the key and the microphone permission. */
    fun sync() {
        val v = app.hub.profile.value.voice
        val key = app.hub.voiceKey.value
        val cfg = if (v == null || key.isEmpty() || !granted || v.sttHost.isBlank() || v.llmUrl.isBlank()) null
        else VoiceConfig(v.sttHost, v.sttPort, v.ttsHost.ifBlank { v.sttHost }, v.ttsPort, v.llmUrl, key, v.wakeThreshold, "it", v.voice, v.place, v.searchUrl,
            v.micSource, v.rawGainDb.coerceIn(0f, 30f), v.wakeCheck, v.weakGate, v.wake2Min.coerceIn(0.2f, 0.85f), v.checkFirst, v.homeShadow, v.preRoll, v.wakeModel, v.homeThreshold.coerceIn(0.5f, 0.99f))
        if (cfg == running) return
        stop()
        if (cfg == null) return
        if (!guard.begin()) {
            if (!offReported) {
                offReported = true
                Log.e(TAG, "voice off: the process died while starting it ${StartGuard.LIMIT} times in a row (native crash), until a new version")
                CrashReporter.note(app, "native crash at voice start, voice off")
            }
            return
        }
        running = cfg
        Log.i(TAG, "voice: STT ${cfg.sttHost}:${cfg.sttPort}, TTS ${cfg.ttsHost}:${cfg.ttsPort}, bridge ${cfg.llmUrl}")
        val p = VoicePipeline(app, cfg, tools)
        apply(p, app.settings.value.value, app.quiet.value)
        try {
            p.start()
        } catch (e: IllegalStateException) {
            Log.w(TAG, "voice start: ${e.message}, again in 15 s")
            running = null
            guard.healthy()
            app.scope.launch { delay(15_000); sync() }
            return
        }
        _pipeline.value = p
        app.scope.launch { delay(StartGuard.HEALTHY_MS); if (_pipeline.value === p) guard.healthy() }
    }

    /** The bridge said 401 (key rotated): fetch it again; the running pipeline keeps going with it instead of a rebuild. */
    fun adoptFreshKey(): String? {
        val k = app.hub.fetchVoiceKey() ?: return null
        running = running?.copy(llmKey = k) // first, so sync() on the voiceKey change below sees nothing to rebuild
        app.hub.voiceKey.value = k
        return k
    }

    fun stop() {
        if (_pipeline.value != null) guard.healthy() // a clean stop: this start did not crash
        _pipeline.value?.stop()
        _pipeline.value = null
        running = null
        onState(VoiceState.Idle)
    }

    fun apply(s: Settings, quiet: Boolean) = _pipeline.value?.let { apply(it, s, quiet) }

    private fun apply(p: VoicePipeline, s: Settings, quiet: Boolean) {
        p.speechGain = if (quiet) 0.5f else 1f // quiet hours: the answer at half the voice volume
        p.earcon = if (s.earcon && !quiet && s.volSystem > 0) Earcons.make(s.earconStyle, (s.volSystem / 30f).coerceIn(0.15f, 1f)) else null
        p.wakeThreshold = s.wakeThreshold.takeIf { it in 0.5f..0.99f } ?: (running?.wakeThreshold ?: 0.93f)
    }

    fun onState(s: VoiceState) {
        val b = s == VoiceState.Listening || s == VoiceState.Thinking || s == VoiceState.Speaking
        if (b == busy.value) return
        busy.value = b
        if (b) audio.requestAudioFocus(focus) else audio.abandonAudioFocusRequest(focus)
    }

    private companion object {
        const val TAG = "CyberTickVoice"
    }
}

/**
 * A native crash in the voice engines (ONNX Runtime, APM, wake word) kills the process with nothing to catch, and the
 * app comes back as HOME at once: a crash loop. Each start of this [version] is counted before it, the count cleared
 * once it has run [HEALTHY_MS] or stopped cleanly; after [LIMIT] starts in a row that died, [begin] says no until a new version.
 */
internal class StartGuard(private val load: () -> String?, private val save: (String?) -> Unit, private val version: Int) {
    private fun starts() = load()?.split(':')?.takeIf { it.size == 2 && it[0] == "$version" }?.get(1)?.toIntOrNull() ?: 0

    /** False if the last [LIMIT] starts died; else counts this one. */
    fun begin(): Boolean {
        val n = starts()
        if (n >= LIMIT) return false
        save("$version:${n + 1}")
        return true
    }

    fun healthy() = save(null)

    companion object {
        const val LIMIT = 3 // an early death can be a reboot, an OTA or a kill; three in a row is a crash
        const val HEALTHY_MS = 10_000L // a native fault in the idle loop (APM, wake word) shows in the first frames
    }
}
