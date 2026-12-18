package it.cyberzec.cybertick

import android.content.Context
import androidx.core.content.edit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.launch
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.encodeToJsonElement
import kotlinx.serialization.json.jsonObject

/** Audio and screen settings. Volumes are 0..30 like TECHO5; times are "HH:MM" in the profile's zone. */
@Serializable
data class Settings(
    @SerialName("vol_voice") val volVoice: Int = 18,
    @SerialName("vol_alarm") val volAlarm: Int = 22,
    @SerialName("vol_media") val volMedia: Int = 15,
    @SerialName("vol_system") val volSystem: Int = 12,
    @SerialName("alarm_sound") val alarmSound: String = "aurora",
    @SerialName("timer_sound") val timerSound: String = "cristallo",
    @SerialName("ring_ramp") val ringRamp: Boolean = false,
    @SerialName("ring_minutes") val ringMinutes: Int = 5,
    @SerialName("snooze_minutes") val snoozeMinutes: Int = 9,
    val earcon: Boolean = true,
    @SerialName("earcon_style") val earconStyle: Int = 0,
    /** microWakeWord threshold; 0 means the profile's voice.wake_threshold. */
    @SerialName("wake_threshold") val wakeThreshold: Float = 0f,
    val quiet: Boolean = false,
    @SerialName("quiet_start") val quietStart: String = "22:00",
    @SerialName("quiet_end") val quietEnd: String = "07:00",

    val brightness: Float = 0.8f,
    @SerialName("brightness_auto") val brightnessAuto: Boolean = true,
    val night: Boolean = true,
    @SerialName("night_start") val nightStart: String = "23:00",
    @SerialName("night_end") val nightEnd: String = "06:00",
    @SerialName("night_screen_off") val nightScreenOff: Boolean = false,
    @SerialName("idle_minutes") val idleMinutes: Int = 2,
    @SerialName("sky_anim") val skyAnim: Boolean = true,
    /** 0 low (10 fps, softer effects), 1 medium (15 fps), 2 high (30 fps). */
    @SerialName("sky_level") val skyLevel: Int = 2,
    @SerialName("large_text") val largeText: Boolean = false,
) {
    fun quietAt(minuteOfDay: Int) = quiet && inWindow(minuteOfDay, quietStart, quietEnd)
    fun nightAt(minuteOfDay: Int) = night && inWindow(minuteOfDay, nightStart, nightEnd)
}

/** "HH:MM" -> minute of the day, or null. */
fun minuteOf(hhmm: String): Int? {
    val (h, m) = hhmm.split(":").takeIf { it.size == 2 }?.map { it.trim().toIntOrNull() ?: return null } ?: return null
    return if (h in 0..23 && m in 0..59) h * 60 + m else null
}

/** True when [minute] is inside [start, end), which may wrap past midnight (22:00–07:00). */
fun inWindow(minute: Int, start: String, end: String): Boolean {
    val s = minuteOf(start) ?: return false
    val e = minuteOf(end) ?: return false
    return if (s <= e) minute in s until e else minute >= s || minute < e
}

/**
 * Effective settings = built-in defaults < the profile's `settings` (and its night window) < what was set on
 * this device. Only the keys the person changed are stored, so a profile default still reaches the rest.
 */
private val full = Json(json) { encodeDefaults = true } // the diff must see every key, defaults too

class SettingsStore(ctx: Context, private val profile: StateFlow<Profile>, scope: CoroutineScope) {
    private val prefs = ctx.getSharedPreferences("settings", Context.MODE_PRIVATE)
    private var overrides: JsonObject = prefs.getString("overrides", null)
        ?.let { runCatching { json.parseToJsonElement(it).jsonObject }.getOrNull() } ?: JsonObject(emptyMap())
    private val _value = MutableStateFlow(compute(profile.value))
    val value: StateFlow<Settings> = _value

    init { scope.launch { profile.collect { _value.value = compute(it) } } }

    private fun compute(p: Profile): Settings {
        val night = p.night?.let { mapOf("night_start" to JsonPrimitive(it.start), "night_end" to JsonPrimitive(it.end)) }.orEmpty()
        return runCatching { json.decodeFromJsonElement<Settings>(JsonObject(night + p.settings + overrides)) }
            .getOrElse { runCatching { json.decodeFromJsonElement<Settings>(JsonObject(night + overrides)) }.getOrDefault(Settings()) }
    }

    @Synchronized
    fun update(f: (Settings) -> Settings) {
        val old = full.encodeToJsonElement(_value.value).jsonObject
        val new = full.encodeToJsonElement(f(_value.value)).jsonObject
        val changed = new.filter { (k, v) -> old[k] != v }
        if (changed.isEmpty()) return
        overrides = JsonObject(overrides + changed)
        prefs.edit { putString("overrides", overrides.toString()) }
        _value.value = compute(profile.value)
    }
}
