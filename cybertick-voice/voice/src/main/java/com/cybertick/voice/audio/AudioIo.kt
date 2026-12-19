package com.cybertick.voice.audio

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AutomaticGainControl
import android.media.audiofx.AudioEffect
import android.media.audiofx.NoiseSuppressor
import android.os.Process
import android.util.Log
import kotlin.math.PI
import kotlin.math.sin

private const val TAG = "CyberTickVoice"

/**
 * The microphone, 16 kHz mono, in 10 ms frames, cleaned before anyone hears it:
 * - WebRTC APM (AEC3 against what [Speaker] plays, NS, AGC2, high-pass) when its library loads,
 *   on the VOICE_RECOGNITION source so no platform processing runs under it;
 * - otherwise VOICE_COMMUNICATION with the platform's AEC/NS/AGC where offered, then our
 *   high-pass and gain normaliser ([Conditioner]).
 * [onFrame] gets the cleaned frame and the same 10 ms as recorded, before any of it (for the wake word).
 */
internal class Mic(private val apm: WebRtcApm?, private val rawSource: Boolean = false, private val onFrame: (clean: ShortArray, raw: ShortArray) -> Unit) {
    @Volatile private var running = false
    private var thread: Thread? = null

    /** What runs on this device, for logs and the report: "webrtc-apm" or the platform effects. */
    var processing = ""
        private set

    @SuppressLint("MissingPermission") // VoicePipeline.start checks RECORD_AUDIO
    fun start() {
        // §12bd: MIC is the raw source Kiosk Satellite uses (ECHO-MIC-RESEARCH 3); chosen in the device's voice profile
        val source = when {
            apm == null -> MediaRecorder.AudioSource.VOICE_COMMUNICATION
            rawSource -> MediaRecorder.AudioSource.MIC
            else -> MediaRecorder.AudioSource.VOICE_RECOGNITION
        }
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val record = AudioRecord(source, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, FRAME * 2 * 20))
        check(record.state == AudioRecord.STATE_INITIALIZED) { "microphone unavailable" }
        val effects = ArrayList<AudioEffect>()
        val conditioner = if (apm == null) Conditioner(RATE) else null
        processing = if (apm != null) "webrtc-apm" else {
            fun <T : AudioEffect> add(available: Boolean, name: String, make: () -> T?): String? =
                if (!available) null else runCatching { make()?.also { it.enabled = true; effects += it } }.getOrNull()?.let { name }
            listOfNotNull(
                add(AcousticEchoCanceler.isAvailable(), "aec") { AcousticEchoCanceler.create(record.audioSessionId) },
                add(NoiseSuppressor.isAvailable(), "ns") { NoiseSuppressor.create(record.audioSessionId) },
                add(AutomaticGainControl.isAvailable(), "agc") { AutomaticGainControl.create(record.audioSessionId) },
                "highpass+gain",
            ).joinToString("+")
        }
        Log.i(TAG, "mic: $processing, source $source")
        running = true
        record.startRecording()
        thread = Thread({
            Process.setThreadPriority(Process.THREAD_PRIORITY_URGENT_AUDIO)
            val frame = ShortArray(FRAME)
            val raw = ShortArray(FRAME)
            try {
                while (running) {
                    var got = 0
                    while (got < FRAME && running) {
                        val n = record.read(frame, got, FRAME - got)
                        if (n < 0) throw IllegalStateException("AudioRecord.read $n")
                        got += n
                    }
                    if (!running) break
                    frame.copyInto(raw)
                    apm?.processCapture(frame)
                    conditioner?.process(frame)
                    onFrame(frame, raw)
                }
            } catch (e: Exception) {
                Log.e(TAG, "mic stopped", e)
            } finally {
                record.stop()
                effects.forEach { it.release() }
                record.release()
            }
        }, "cybertick-mic").apply { start() }
    }

    fun stop() {
        running = false
        thread?.join(1000)
        thread = null
    }

    companion object {
        const val RATE = 16000
        const val FRAME = RATE / 100
    }
}

/**
 * One stream of speech to the speaker: playback starts with the first [write], and every 10 ms
 * of it goes to APM as the echo reference just before the AudioTrack gets it.
 */
internal class Speaker(private val rate: Int, private val apm: WebRtcApm?, gain: Float = 1f, private val onLevel: ((Float) -> Unit)? = null) {
    private val track = AudioTrack.Builder()
        .setAudioAttributes(AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_ASSISTANT)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
        .setAudioFormat(AudioFormat.Builder().setSampleRate(rate)
            .setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
        .setBufferSizeInBytes(maxOf(AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT), rate / 10 * 2))
        .setTransferMode(AudioTrack.MODE_STREAM)
        .build().apply { setVolume(gain.coerceIn(0f, 1f)) }
    private val frame = rate / 100
    private val pending = ShortArray(frame)
    private var filled = 0
    private var written = 0L
    @Volatile private var cancelled = false

    /** Blocks while the track's buffer is full, so the reference keeps pace with playback. */
    fun write(pcm: ShortArray) {
        if (written == 0L && filled == 0) track.play()
        var i = 0
        while (i < pcm.size && !cancelled) {
            val n = minOf(frame - filled, pcm.size - i)
            System.arraycopy(pcm, i, pending, filled, n)
            filled += n; i += n
            if (filled == frame) flushFrame()
        }
    }

    private fun flushFrame() {
        apm?.processRender(pending)
        val n = track.write(pending, 0, frame) // blocks while the buffer is full: in step with playback, ~0.1 s ahead
        if (n < 0) com.cybertick.voice.Diag.log { "AudioTrack write error $n" }
        written += frame
        filled = 0
        if (onLevel != null && written / frame % 3 == 0L) onLevel.invoke(level(pending))
    }

    private fun head() = track.playbackHeadPosition.toLong() and 0xffffffffL

    /**
     * Plays out what is buffered, then releases the track. Waits only for what is still unplayed: the
     * old wait (all of the audio's length + 2 s, from here) ran in full whenever the head position never
     * reached the frames written, which is what the emulator does after stop(): the speaking state lasted
     * 2.3x the audio (11 nov).
     */
    fun finish() {
        if (filled > 0 && !cancelled) { pending.fill(0, filled); filled = frame; flushFrame() }
        if (!cancelled && written > 0) {
            val left = (written - head()).coerceIn(0, written)
            val deadline = System.nanoTime() + left * 1_000_000_000L / rate + 300_000_000L
            track.stop() // MODE_STREAM: what was written still plays
            // shortcut: a head that resets after draining makes this wait 0.3 s more than needed, no worse
            while (!cancelled && head() < written && System.nanoTime() < deadline) Thread.sleep(10)
        }
        onLevel?.invoke(0f)
        release()
    }

    /** Stops at once (barge-in); safe from any thread. */
    fun cancel() {
        cancelled = true
        runCatching { track.pause(); track.flush() }
    }

    /** [cancel] and release, from the writing thread: after a barge-in [finish] is never called. */
    fun close() {
        cancel()
        release()
    }

    private fun release() = runCatching {
        if (com.cybertick.voice.Diag.on) { val n = track.underrunCount; val ms = written * 1000 / rate; com.cybertick.voice.Diag.log { "AudioTrack done: $ms ms written, $n underruns" } }
        track.release()
    }

}

/** 0..1 loudness of 16-bit audio: its RMS on a dB scale from -50 dBFS (0) to -10 dBFS (1). */
internal fun level(pcm: ShortArray, count: Int = pcm.size): Float {
    if (count == 0) return 0f
    var sum = 0.0
    for (i in 0 until count) { val x = pcm[i] / 32768.0; sum += x * x }
    val db = 10 * kotlin.math.log10(sum / count + 1e-12)
    return ((db + 50) / 40).toFloat().coerceIn(0f, 1f)
}

/** Wake earcons the app can pick from, 24 kHz mono. */
object Earcons {
    /** Display names, Italian, in style order (index = style). */
    val NAMES = listOf("Trillo", "Due bip", "Campanella")

    /** [style] 0: a 140 ms rising chirp; 1: two short blips; 2: a soft bell. [gain] 0..1. */
    fun make(style: Int, gain: Float = 1f, rate: Int = 24000): ShortArray = when (style) {
        1 -> tone(rate, 70, gain) { 1320.0 } + ShortArray(rate * 50 / 1000) + tone(rate, 70, gain) { 1760.0 }
        2 -> {
            val n = rate * 380 / 1000
            ShortArray(n) { i ->
                val t = i.toDouble() / rate
                val env = minOf(1.0, i / (rate * 0.004)) * kotlin.math.exp(-t * 9)
                ((sin(2 * PI * 1046.5 * t) + 0.4 * sin(2 * PI * 2093.0 * t)) / 1.4 * env * 9000 * gain).toInt().toShort()
            }
        }
        else -> tone(rate, 140, gain) { t -> 880 + 660 * t }
    }

    /** A falling 220 ms chirp: the hub could not be reached. */
    fun error(gain: Float = 1f, rate: Int = 24000): ShortArray = tone(rate, 220, gain) { t -> 660 - 330 * t }

    private fun tone(rate: Int, ms: Int, gain: Float, hz: (Double) -> Double): ShortArray {
        val n = rate * ms / 1000
        var phase = 0.0
        return ShortArray(n) { i ->
            val t = i.toDouble() / n
            phase += 2 * PI * hz(t) / rate
            val env = minOf(1.0, t * 20, (1 - t) * 10) // ramps in and out: no clicks
            (sin(phase) * env * 9000 * gain).toInt().toShort()
        }
    }
}
