package com.cybertick.voice.vad

import ai.onnxruntime.OnnxTensor
import ai.onnxruntime.OrtEnvironment
import ai.onnxruntime.OrtSession
import java.nio.FloatBuffer
import java.nio.LongBuffer

/**
 * Silero VAD v5 (snakers4/silero-vad, MIT) through ONNX Runtime: speech probability of each
 * [CHUNK] samples of 16 kHz audio, with the 64-sample context its own wrapper prepends.
 */
internal class SileroVad(model: ByteArray) : AutoCloseable {
    private val env = OrtEnvironment.getEnvironment()
    private val session = env.createSession(model, OrtSession.SessionOptions().apply {
        setIntraOpNumThreads(1)
        setInterOpNumThreads(1)
    })
    private var state = FloatArray(2 * 128)
    private val input = FloatArray(CONTEXT + CHUNK)
    private val sr = OnnxTensor.createTensor(env, LongBuffer.wrap(longArrayOf(16000)), longArrayOf())

    fun probability(chunk: ShortArray): Float {
        require(chunk.size == CHUNK)
        System.arraycopy(input, CHUNK, input, 0, CONTEXT) // the last 64 samples become the context
        for (i in 0 until CHUNK) input[CONTEXT + i] = chunk[i] / 32768f
        OnnxTensor.createTensor(env, FloatBuffer.wrap(input), longArrayOf(1, input.size.toLong())).use { x ->
            OnnxTensor.createTensor(env, FloatBuffer.wrap(state), longArrayOf(2, 1, 128)).use { s ->
                session.run(mapOf("input" to x, "state" to s, "sr" to sr)).use { out ->
                    @Suppress("UNCHECKED_CAST")
                    state = (out[1].value as Array<Array<FloatArray>>).let { it[0][0] + it[1][0] }
                    return (out[0].value as Array<FloatArray>)[0][0]
                }
            }
        }
    }

    fun reset() {
        state = FloatArray(2 * 128)
        input.fill(0f)
    }

    override fun close() {
        sr.close()
        session.close()
    }

    companion object {
        const val CHUNK = 512 // 32 ms
        private const val CONTEXT = 64
    }
}

/**
 * End of an utterance from VAD probabilities, as Silero's VADIterator decides it: speech starts
 * at [threshold], and ends after [trailingSilenceMs] of silence, which begins below `threshold - 0.15` and which only
 * a chunk at [threshold] takes back; [maxMs] caps it.
 * After [pauseMs] of that silence it is [paused]: maybe over, which the speech-to-text can start on.
 */
internal class Endpointer(
    private val trailingSilenceMs: Int = 600,
    private val maxMs: Int = 10_000,
    private val threshold: Float = 0.5f,
    private val pauseMs: Int = 200,
    /** No speech by then: over (a follow-up that heard nothing). */
    private val noSpeechMs: Int = maxMs,
) {
    var speechSeen = false
        private set
    private var elapsed = 0
    private var noSpeechAt = noSpeechMs
    /** ms of silence so far (0: in speech). */
    var silence = 0
        private set
    private var unsure = 0 // ms since the last chunk at [threshold]
    private var inSpeech = false
    /** Why it is over, for the log; null while it is not. */
    var ended: End? = null
        private set
    /** Where the speech starts and where its last sure chunk ends, ms from the start of this audio (-1: none). */
    var speechFrom = -1
        private set
    var speechTo = -1
        private set
    /** Chunks per band of probability: under 0.2, 0.35, 0.5, 0.9 and over, for the log. */
    val bands = IntArray(5)
    val elapsedMs get() = elapsed
    /** §12bd, for the "Non ho capito" check: ms of speech, how much of it was sure (>= 0.9), and runs apart by >= [SEGMENT_GAP_MS]. */
    var speechMs = 0
        private set
    var sureMs = 0
        private set
    var segments = 0
        private set

    /** Speech, then at least [pauseMs] of silence; false again when speech comes back. */
    val paused get() = speechSeen && silence >= pauseMs

    /** At [maxMs]: over whatever was heard. */
    val timedOut get() = elapsed >= maxMs

    /** §12be: what was heard so far was no speech (the earcon through the AEC): wait for the question afresh, same clock. */
    fun forget() {
        speechSeen = false; silence = 0; unsure = 0; inSpeech = false; speechMs = 0; sureMs = 0; segments = 0; speechFrom = -1; speechTo = -1; ended = null
        // 11 dic: "Alexa, timer" said at once was taken for the earcon and the turn waited out the 10 s; no question after it
        // within AFTER_FORGET_MS means that run was the command (a real question starts within a second or two of the earcon).
        noSpeechAt = minOf(noSpeechMs, elapsed + AFTER_FORGET_MS)
    }

    /** Feeds one chunk's probability; true when the utterance is over. */
    fun push(probability: Float, chunkMs: Int = 32): Boolean {
        elapsed += chunkMs
        bands[if (probability < 0.2f) 0 else if (probability < threshold - 0.15f) 1 else if (probability < threshold) 2 else if (probability < 0.9f) 3 else 4]++
        when {
            probability >= threshold -> {
                if (speechFrom < 0) speechFrom = elapsed - chunkMs
                speechTo = elapsed
                if (!speechSeen || silence >= SEGMENT_GAP_MS) segments++
                speechSeen = true; silence = 0; unsure = -chunkMs; inSpeech = true
            }
            // 3063: once begun, the silence goes on through 0.35-0.5 as in Silero's VADIterator: not counted, a room's hum held the turn to 10 s
            speechSeen && (silence > 0 || probability < threshold - 0.15f) -> { silence += chunkMs; inSpeech = false }
        }
        unsure += chunkMs
        if (inSpeech) { speechMs += chunkMs; if (probability >= 0.9f) sureMs += chunkMs }
        ended = when {
            speechSeen && silence >= trailingSilenceMs -> End.Silence
            speechSeen && unsure >= UNSURE_MS -> End.Unsure
            elapsed >= maxMs -> End.Max
            !speechSeen && elapsed >= noSpeechAt -> End.NoSpeech
            else -> null
        }
        return ended != null
    }

    /** [Unsure]: never silent, but no chunk at the threshold for [UNSURE_MS]. */
    enum class End { Silence, Unsure, NoSpeech, Max }

    private companion object {
        const val AFTER_FORGET_MS = 3500
        const val UNSURE_MS = 1200 // 3063, Silero on 54 clips of 6 voices, clean and far in noise: inside speech at most 512 ms without a chunk at 0.5
        const val SEGMENT_GAP_MS = 300 // the gap faster-whisper's VAD splits at (STT-ANALYSIS-1116)
    }
}

/**
 * A question being heard: 10 ms frames in, 32 ms chunks to [sink] and the VAD, until it ends;
 * [onPause] when the speaker stops for [Endpointer]'s pause, [onResume] if they go on after it.
 */
internal class Utterance(
    private val vad: SileroVad,
    private val endpointer: Endpointer = Endpointer(),
    private val onPause: () -> Unit = {},
    private val onResume: () -> Unit = {},
    /**
     * §12bd: a run of speech at the very start that stops within this many ms is the end of "Alexa" (the turn opens on the
     * word's tail, and with the second stage on the frames kept since the near miss): dropped, neither speech nor sent, so
     * the 600 ms of silence while the user waits for the earcon no longer end the turn. Longer, it is the question said in
     * one breath with the word, and all of it counts. 0: off (push-to-talk, follow-ups).
     * Giro 3: the run may start up to [LEAD_MS] in (a chunk or few of silence before the tail: 12 nov 17:42, 13 nov 19:25,
     * 14 nov 18:46). A run under [SHORT_RUN_MS] is only the tail (no command fits in it): dropped at once, and the usual wait
     * for the question (the Endpointer's 10 s) goes on. A longer one is held: speech after it drops it, nothing for
     * [TAIL_HOLD_MS] (counted after [replayMs]) makes it the question («Alexa stop» said in one breath: later, not lost).
     */
    private val tailMs: Int = 0,
    /** ms at the start that are frames kept during the second stage, replayed at once: the hold counts only after them. */
    private val replayMs: Int = 0,
    /**
     * §12be: where the earcon starts in this audio (ms; -1: none plays). It comes back through the AEC 0.4-0.7 s later as
     * up to ~350 ms of "speech" (16-22 nov: 4 of 14 real wakes ended there, the turn closed 600 ms after it). A run that
     * starts in [EARCON_MS] from here and stays under [SHORT_RUN_MS] does not end the turn: it waits for the question as
     * if nothing was heard; if nothing else comes, it is what was heard ([earconHeard]).
     */
    private val earconAtMs: Int = -1,
    /** §12bh: the chunks of the word's tail that are dropped (never the VAD's speech), in order with [sink]'s: the pre-roll's STT hears it all. */
    private val dropped: (ShortArray) -> Unit = {},
    private val sink: (ShortArray) -> Unit,
) {
    private val chunk = ShortArray(SileroVad.CHUNK)
    private var filled = 0
    private var tail: ArrayList<Pair<ShortArray, Float>>? = if (tailMs > 0) ArrayList() else null
    private var tailGap = 0
    private var runFrom = -1 // where the run starts in [tail], -1 before it
    private var held: ArrayList<Pair<ShortArray, Float>>? = null // the word's tail, then the silence after it
    private var heldTail = 0 // how many of [held] are the tail
    private var chunks = 0
    private var holdFrom = 0 // the chunk the hold counts from

    val speechSeen get() = endpointer.speechSeen
    /** ms of the word's tail dropped at the start (0: none). */
    var tailDroppedMs = 0
        private set
    /** The held run had nothing after it and was heard as the question («Alexa stop»). */
    var tailHeard = false
        private set
    /** §12be: a short run in the earcon's window was set aside, and nothing came after it. */
    var earconHeard = false
        private set
    /** Loudest chunk since the last set-aside; the earcon's echo is faint, a spoken command (11 dic: "timer" at -10..0 dBFS) is not. */
    private var runPeakDb = -120f
    /** Peak of the last run taken for the earcon, for the log (tuning EARCON_MAX_DB). */
    var setAsidePeakDb = -120f
        private set
    private var runAt = -1 // ms of the first speech since the start or the last set-aside
    /** Loudest sample of what was heard (after the dropped tail), dBFS. */
    var peakDb = -120f
        private set
    val speechMs get() = endpointer.speechMs
    val sureMs get() = endpointer.sureMs
    val segments get() = endpointer.segments

    /** True once the utterance is over; the frame that ends it is still sent. */
    fun push(frame: ShortArray, count: Int = frame.size): Boolean {
        var i = 0
        var done = false
        while (i < count) {
            val n = minOf(chunk.size - filled, count - i)
            System.arraycopy(frame, i, chunk, filled, n)
            filled += n; i += n
            if (filled == chunk.size) {
                filled = 0
                val p = vad.probability(chunk)
                chunks++
                val h = held
                if (h != null) {
                    if (p >= SPEECH_P) { // the question: the held run was the word's tail
                        held = null
                        tailDroppedMs = heldTail * CHUNK_MS
                        for ((c, _) in h.subList(0, heldTail)) dropped(c)
                        for ((c, q) in h.subList(heldTail, h.size)) done = feed(c, q) || done
                        done = feed(chunk.copyOf(), p) || done
                    } else {
                        h += chunk.copyOf() to p
                        if ((chunks - holdFrom) * CHUNK_MS >= TAIL_HOLD_MS) { // nothing came: it was the question, in order
                            held = null; tailHeard = true
                            for ((c, q) in h) done = feed(c, q) || done
                        }
                    }
                    continue
                }
                val t = tail
                if (t != null) {
                    t += chunk.copyOf() to p
                    if (runFrom < 0) { // the lead: silence before the tail
                        if (p >= TAIL_P) runFrom = t.size - 1
                        else if (t.size * CHUNK_MS > LEAD_MS) { tail = null; for ((c, q) in t) done = feed(c, q) || done } // it opens on silence: no tail
                        continue
                    }
                    tailGap = if (p < TAIL_P) tailGap + 1 else 0
                    if (tailGap >= TAIL_GAP) { // the word ended (its own short dips are not a pause)
                        tail = null
                        if ((t.size - runFrom - tailGap) * CHUNK_MS < SHORT_RUN_MS) { tailDroppedMs = t.size * CHUNK_MS; for ((c, _) in t) dropped(c) } // only the tail: gone
                        else { held = t; heldTail = t.size; holdFrom = maxOf(chunks, replayMs / CHUNK_MS) } // held, dropped once speech follows
                        continue
                    }
                    if ((t.size - runFrom) * CHUNK_MS <= tailMs) continue
                    tail = null // longer than the word's tail: the question, all of it
                    for ((c, q) in t) done = feed(c, q) || done
                    continue
                }
                done = feed(chunk.copyOf(), p) || done
            }
        }
        return done
    }

    private fun feed(c: ShortArray, p: Float): Boolean {
        sink(c)
        var most = 1
        for (x in c) most = maxOf(most, if (x < 0) -x else x.toInt())
        val db = (20 * kotlin.math.log10(most / 32768.0)).toFloat()
        peakDb = maxOf(peakDb, db)
        runPeakDb = maxOf(runPeakDb, db)
        val was = endpointer.paused
        if (p >= SPEECH_P) { if (runAt < 0) { runAt = chunks * CHUNK_MS; runPeakDb = db }; earconHeard = false }
        var done = endpointer.push(p)
        if (done && earconAtMs >= 0 && !endpointer.timedOut && endpointer.speechSeen && runAt - earconAtMs in 0 until EARCON_MS &&
            minOf(endpointer.speechMs, endpointer.speechTo - endpointer.speechFrom) < SHORT_RUN_MS && runPeakDb < EARCON_MAX_DB) { // the earcon, not the question; a hum that follows does not make it longer
            endpointer.forget(); runAt = -1; earconHeard = true; done = false
            setAsidePeakDb = runPeakDb; runPeakDb = -120f
        }
        if (!was && endpointer.paused) onPause() else if (was && !endpointer.paused) onResume()
        return done
    }

    private companion object {
        const val TAIL_P = 0.35f // the Endpointer's "still speech"
        const val TAIL_GAP = 3 // 96 ms under it end the word (14 nov 13:23: "Alexa" dipped for 64 ms)
        const val CHUNK_MS = 32
        const val SPEECH_P = 0.5f // the Endpointer's speech start
        // 12 nov 15:08: the question came 1.57 s after the tail; the earcon of a second-stage yes comes 0.25-0.8 s after it
        const val TAIL_HOLD_MS = 2500
        const val LEAD_MS = 192 // 6 chunks: the real turns' leads before the tail are 32-96 ms
        // giro 3: the real tails run 128-576 ms for the VAD, say's «stop» with 200 ms of the word 0.7 s: nothing under it is a command
        const val SHORT_RUN_MS = 608
        const val EARCON_MAX_DB = -15f // louder than this is a voice, not the echo (peaks measured 11 dic: speech -10..0; echo not yet logged)
        const val EARCON_MS = 1100 // 16-22 nov: the earcon's run starts 0.38-0.70 s after it, at most ~0.35 s long
    }
}
