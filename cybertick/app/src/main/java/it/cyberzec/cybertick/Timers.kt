package it.cyberzec.cybertick

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.util.Log
import kotlinx.serialization.Serializable
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.util.UUID

@Serializable
data class Timer(val id: String, val label: String, val totalMs: Long, val endsAt: Long) {
    fun leftMs(now: Long) = (endsAt - now).coerceAtLeast(0)
}

/** What the voice module (and the UI) drive. Times are wall-clock epoch ms. */
interface TimerController {
    /** Every timer, soonest first; a ringing timer stays here until stopped. */
    val timers: StateFlow<List<Timer>>
    /** The timer currently ringing, if any. */
    val ringing: StateFlow<Timer?>
    fun start(durationMs: Long, label: String = ""): Timer
    fun cancel(id: String): Boolean
    fun list(): List<Timer> = timers.value
    /** Adds [deltaMs] to a timer (a ringing one restarts from now); false when [id] is gone. */
    fun extend(id: String, deltaMs: Long): Boolean
    fun rename(id: String, label: String): Boolean
    /** Silences and removes every timer that has finished. */
    fun stopRinging()
}

/** Pure timer logic: persistence is a callback, time is injected, [tick] is called a few times a second. */
class TimerEngine(initial: List<Timer>, private val clock: () -> Long, ringMaxMs: Long = RING_MAX_MS, private val save: (List<Timer>) -> Unit) : TimerController {
    private val all = MutableStateFlow(initial.filter { clock() - it.endsAt < RING_GRACE_MS }.sortedBy { it.endsAt })
    private val ring = MutableStateFlow<Timer?>(null)
    override val timers: StateFlow<List<Timer>> = all
    override val ringing: StateFlow<Timer?> = ring

    /** How long a timer may ring before it is dismissed on its own (the "spegni dopo" setting); declared before init, which ticks. */
    @Volatile var ringMaxMs = ringMaxMs

    init { tick() }

    override fun start(durationMs: Long, label: String): Timer {
        require(durationMs in 1_000..MAX_MS) { "durata fuori range" }
        val l = label.trim().take(40)
        // a double tap (wet fingers on a preset or a step timer) starts one timer, not two
        all.value.firstOrNull { it.label == l && it.totalMs == durationMs && clock() + durationMs - it.endsAt in 0 until DOUBLE_TAP_MS }?.let { return it }
        val t = Timer(UUID.randomUUID().toString().take(8), l, durationMs, clock() + durationMs)
        set((all.value + t).sortedBy { it.endsAt })
        return t
    }

    override fun cancel(id: String): Boolean {
        val before = all.value
        set(before.filterNot { it.id == id })
        return before.size != all.value.size
    }

    override fun extend(id: String, deltaMs: Long): Boolean {
        require(deltaMs > 0) { "durata fuori range" }
        val now = clock()
        return edit(id) {
            val ends = (maxOf(it.endsAt, now) + deltaMs).coerceAtMost(now + MAX_MS)
            it.copy(endsAt = ends, totalMs = (it.totalMs + ends - it.endsAt).coerceIn(1_000, MAX_MS))
        }
    }

    override fun rename(id: String, label: String) = edit(id) { it.copy(label = label.trim().take(40)) }

    private fun edit(id: String, f: (Timer) -> Timer): Boolean {
        if (all.value.none { it.id == id }) return false
        set(all.value.map { if (it.id == id) f(it) else it }.sortedBy { it.endsAt })
        return true
    }

    override fun stopRinging() { val now = clock(); set(all.value.filter { it.endsAt > now }) }

    /** Updates [ringing]; a timer left ringing for [ringMaxMs] is dismissed on its own. */
    fun tick(): Timer? {
        val now = clock()
        if (all.value.any { now - it.endsAt > ringMaxMs }) set(all.value.filter { now - it.endsAt <= ringMaxMs })
        ring.value = all.value.firstOrNull { it.endsAt <= now }
        return ring.value
    }

    private fun set(list: List<Timer>) { all.value = list; save(list); tick() }

    companion object {
        const val MAX_MS = 24 * 3_600_000L
        const val DOUBLE_TAP_MS = 1_500L
        const val RING_MAX_MS = 5 * 60_000L
        /** On restart, a timer that finished up to this long ago still rings (the app was killed meanwhile). */
        const val RING_GRACE_MS = 10 * 60_000L
    }
}

/** The bundled ring sounds (tools/gen_sounds.py, synthesized, CC0): id -> raw resource, Italian name. */
val RING_SOUNDS = linkedMapOf(
    "aurora" to (R.raw.ring_aurora to "Aurora"),
    "cristallo" to (R.raw.ring_cristallo to "Cristallo"),
    "marimba" to (R.raw.ring_marimba to "Marimba"),
    "classico" to (R.raw.ring_classico to "Classico"),
    "campane" to (R.raw.ring_campane to "Campane"),
)

/**
 * Loops a bundled sound on the alarm stream (its volume is the "Sveglie e timer" setting). [play] is called a few
 * times a second while something rings: it starts once, then only moves the volume (ramp, mute under the voice).
 */
/** 11 dic: the ring sounds in bursts (1.4 s on, 1.6 s off): over a continuous ring the Echo could not hear «Alexa, stop». */
internal fun ringPulseOn(elapsedMs: Long) = elapsedMs % RING_PULSE_MS < RING_ON_MS
internal const val RING_PULSE_MS = 3_000L
internal const val RING_ON_MS = 1_400L

class Ringer(private val ctx: Context) {
    private var player: MediaPlayer? = null
    private var sound: String? = null
    private var since = 0L
    private var failedAt = 0L

    fun muteNow() { player?.setVolume(0f, 0f) }

    fun play(id: String, ramp: Boolean, duck: Boolean) {
        if (sound != id) {
            stop()
            val now = android.os.SystemClock.elapsedRealtime()
            if (failedAt == 0L || now - failedAt >= RETRY_MS) { // a sound that cannot play is retried every few seconds, not 4 times a second
                player = make(id, loop = true)?.takeIf { p ->
                    p.setOnErrorListener { _, _, _ -> if (player === p) this@Ringer.stop(); true } // a dead player is dropped, play() starts a new one
                    runCatching { p.setVolume(0f, 0f); p.start() }.onFailure { p.release() }.isSuccess
                }
                if (player != null) { sound = id; since = now } else failedAt = now
            }
        }
        val up = if (ramp) (0.12f + 0.88f * (android.os.SystemClock.elapsedRealtime() - since) / RAMP_MS).coerceAtMost(1f) else 1f
        val v = up * if (duck || !ringPulseOn(android.os.SystemClock.elapsedRealtime() - since)) 0f else 1f // mute while it listens: at 20% the «stop» after «Alexa» was not heard (7 dic); the gaps of the pulse let the mic hear «Alexa» over the ring (11 dic: it was deaf)
        player?.setVolume(v, v)
    }

    fun stop() {
        player?.run { runCatching { stop() }; release() }
        player = null; sound = null
    }

    /** "Prova": plays [id] once, on the alarm stream, unless something is ringing. */
    fun preview(id: String) {
        if (sound != null) return
        make(id, loop = false)?.apply { setOnCompletionListener { it.release() }; start() }
    }

    private fun make(id: String, loop: Boolean): MediaPlayer? = runCatching {
        val res = (RING_SOUNDS[id] ?: RING_SOUNDS.values.first()).first
        MediaPlayer().apply {
            setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ALARM).setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build())
            ctx.resources.openRawResourceFd(res).use { setDataSource(it.fileDescriptor, it.startOffset, it.length) }
            isLooping = loop
            prepare()
        }
    }.onFailure { Log.w("Ringer", "sound $id", it) }.getOrNull()

    private companion object {
        const val RAMP_MS = 30_000f
        const val RETRY_MS = 3_000L
    }
}
