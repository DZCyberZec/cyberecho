package com.cybertick.voice

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * Where the home servers are and how the pipeline listens.
 *
 * @param sttHost Wyoming speech-to-text server (cyberecho-server voice.py, port 10300).
 * @param ttsHost Wyoming text-to-speech server (same process, port 10200).
 * @param llmUrl OpenAI-compatible chat completions URL (ehigpt-bridge), e.g.
 *   `http://192.168.1.70:8088/v1/chat/completions`.
 * @param llmKey Bearer secret of the bridge.
 * @param wakeThreshold microWakeWord "alexa" cutoff: the mean of the last 5 probabilities must
 *   exceed it (0.93 worked on the TECHO5 device; the model's own default is 0.9).
 * @param language STT language and answer language.
 * @param voice TTS voice name, as the server lists it.
 */
data class VoiceConfig(
    val sttHost: String,
    val sttPort: Int = 10300,
    val ttsHost: String,
    val ttsPort: Int = 10200,
    val llmUrl: String,
    val llmKey: String,
    val wakeThreshold: Float = 0.93f,
    val language: String = "it",
    val voice: String = "it_IT-diego",
    /** Shown to the model ("This device is in ..."), and used by the bridge's weather replies. */
    val place: String = "",
    /** The home SearXNG (`http://192.168.1.70:8888`): when set, the device offers and runs `web_search`; empty = no search. */
    val searchUrl: String = "",
    /** §12bd microphone source under WebRTC APM: "recognition" (VOICE_RECOGNITION, the default) or "mic" (MIC, the raw one Kiosk Satellite uses). */
    val micSource: String = "recognition",
    /** §12bd gain on the raw mic for the raw wake detector, dB, through its peak limiter: +12 since §12aq. */
    val rawGainDb: Float = 12f,
    /** §12bd: every quiet first-stage wake is checked by the bridge's second stage while the turn listens; true lets a dubious one's no end the turn, false (default, giro 2) only counts it in the wake log. */
    val wakeCheck: Boolean = false,
    /** Giro 3: a weak word (under -42 dBFS) with a score under 0.92 asks the second stage before the earcon; false (default) only marks its wake line. */
    val weakGate: Boolean = false,
    /** §12be: the lowest near miss sent to the second stage (0.45 until 3042); 22 nov: 2 of 16 real first tries were lost at 0.41 and 0.45; the log starts 0.05 under it. */
    val wake2Min: Float = 0.25f,
    /** §12be: a dubious first-stage wake ([wakeDubious]) asks the second stage before the earcon, like a near miss; false: the earcon at once, as in 3042. */
    val checkFirst: Boolean = true,
    /** §12bg: the home «Alexa» model (alexa_home_v1) runs in the shadow on both inputs, numbers in the log and the wake log only; never wakes. */
    val homeShadow: Boolean = false,
    /** §12bh: a second STT hears each wake-word turn with the 1.5 s before it; its text, after the wake word, wins when the word is there. */
    val preRoll: Boolean = true,
    /**
     * §12bi: which model wakes. "old" (default: the ESPHome `alexa.tflite`, the platform's); "home": alexa_home_v1 at 0.97 wakes
     * (a weak word asks the second stage first) and the old model only sends its detections and near misses to the second stage.
     * The home model is for personal use only (§12bf licences): no other device turns it on.
     */
    val wakeModel: String = "old",
    /** §12bi: the home model's threshold. From it to [com.cybertick.voice.wake.HomeShadow.SURE] (0.97) a quiet-Echo wake asks the second stage before the earcon. */
    val homeThreshold: Float = 0.97f,
)

/** What the pipeline is doing, for the UI to animate. */
sealed interface VoiceState {
    /** Waiting for the wake word. */
    data object Idle : VoiceState
    /** Wake word heard: recording the question. */
    data object Listening : VoiceState
    /** Transcribing and asking the model. */
    data object Thinking : VoiceState
    /** Playing the answer (saying the wake word stops it). */
    data object Speaking : VoiceState
    /** The last turn failed; back to [Idle] after a few seconds. */
    data class Error(val message: String) : VoiceState
}

/**
 * Who answers the turn, as the bridge says it (header `X-CyberEcho-Route: local|gpt`, stream event `route` with
 * `{"route":"gpt"|"search"}`; HANDOFF §12o). [None]: no word from the bridge (an older one) or no turn yet.
 */
enum class Route { None, Local, Gpt, Search }

/** Within a turn the route only rises: a later round's "local" or "gpt" does not hide that ChatGPT or a search was involved. */
fun Route.then(next: Route) = maxOf(this, next)

/** The bridge's word for a route; null for anything else (a newer bridge's word is ignored, not guessed). */
internal fun routeOf(s: String?) = when (s?.trim()?.lowercase()) {
    "local" -> Route.Local
    "gpt" -> Route.Gpt
    "search" -> Route.Search
    else -> null
}

/**
 * Device tools the model may call (TECHO5's schemas, see [com.cybertick.voice.llm.DeviceToolSpecs]):
 * start_timer, list_timers, cancel_timers, stop, set_volume, set_alarm, list_alarms, delete_alarm,
 * weather. Implemented by the app.
 *
 * Return the result as TECHO5's tools.go words it, so the bridge speaks the confirmation itself
 * (ehigpt-bridge replies.py) ~2 s sooner than a second model round would:
 * - start_timer: `started a 5 minutes timer with no label` / `started a 1 hour 5 minutes timer labeled "pasta"`
 * - list_timers: `no timers` / `"pasta" with 4 minutes 10 seconds left; a timer with no label with 30 seconds left`
 * - cancel_timers: `canceled one timer` / `canceled 2 timers` / `no timer matched, and none was canceled`
 * - stop: `stopped the ringing and anything playing` / `stopped anything playing`
 * - set_volume (0..30): `volume is 12 of 30`
 * - set_alarm: `alarm set for 07:30 (once)`; list_alarms: `alarm at 07:30, daily, on` (`; `-joined) / `no alarms or reminders`
 * - delete_alarm: `deleted the 07:30 one` / `no alarm matched; nothing was deleted`
 * - weather: `now: cloudy, 14°; today: rainy, high 15, low 9, 80% chance of rain or snow; Tuesday: ...`
 *
 * Throwing reports `error: <message>` to the model, which then answers in its own words.
 */
fun interface DeviceTools {
    /** Runs [name] with the model's JSON [arguments]; called on a background thread. */
    suspend fun run(name: String, arguments: String): String

    /** More tool schemas sent after the built-in ones (build them with [toolSpec]); read on every request. */
    val extraSpecs: List<JsonObject> get() = emptyList()

    /** The bridge refused the key (401, e.g. rotated): a newly fetched one, which retries that request once; null gives up. Blocking, background thread. */
    fun freshKey(): String? = null

    /** A sentence added to the system prompt, read on every request (a dictation in progress, say); "" adds none. */
    val context: String get() = ""

    /** Asked when a turn has been answered: true listens again at once, without the wake word, for up to 8 s of silence. */
    fun listenAgain(): Boolean = false

    /** Stops a ringing timer or alarm; true if something was ringing. */
    fun stopRing(): Boolean = false

    /** That follow-up heard nothing: what to say instead (null: nothing). */
    fun silence(): String? = null
}

/** One OpenAI `tools` entry: a function [name], what it does, its JSON-schema [props] and the [required] ones. */
fun toolSpec(name: String, description: String, props: Map<String, JsonObject> = emptyMap(), vararg required: String): JsonObject =
    buildJsonObject {
        put("type", "function")
        put("function", buildJsonObject {
            put("name", name)
            put("description", description)
            put("parameters", buildJsonObject {
                put("type", "object")
                put("properties", JsonObject(props))
                if (required.isNotEmpty()) put("required", buildJsonArray { required.forEach { add(JsonPrimitive(it)) } })
            })
        })
    }
