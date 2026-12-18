package com.cybertick.voice.wake

/**
 * microWakeWord (esphome/micro-wake-word-models, Apache-2.0) on 16 kHz mono audio, run by
 * libcybertick_mww (TFLite Micro + micro frontend, as ESPHome runs it; see native/mww).
 *
 * Detection is ESPHome's: the mean of the last [window] probabilities above [threshold], none
 * within [cooldown] inferences (30 ms each) of the start or of the last detection.
 */
internal class MicroWakeWord(
    model: ByteArray,
    threshold: Float,
    private val window: Int = 5,
    private val cooldown: Int = 100,
    stepMs: Int = 10,
    private val releaseSteps: Int = RELEASE, // inferences of [release]: 10 = 300 ms at the first stage's 30 ms
) : AutoCloseable {
    private var handle = nativeCreate(model, stepMs).also { require(it != 0L) { "microWakeWord model did not load" } }
    @Volatile private var cutoff = cut(threshold)

    /** The detection threshold, 0..1; may change while running (the app's "sensibilità"). */
    var threshold: Float = threshold
        set(v) { field = v; cutoff = cut(v) }

    private fun cut(t: Float) = (t.coerceIn(0f, 1f) * 255).toInt()
    private val recent = IntArray(window)
    private var next = 0
    private var ignore = -cooldown

    /** Last inference's probability, 0..1 (for tuning and tests). */
    var lastProbability = 0f
        private set

    /** Mean of the last [window] probabilities, 0..1: the value the threshold is held against (for the log). */
    var lastMean = 0f
        private set

    /** In the cool-off after the start or a detection: a high [lastMean] now is no near miss. */
    val cooling get() = ignore < 0

    /** Feeds audio (any length); true when the wake word was just heard. */
    @Synchronized
    fun process(pcm: ShortArray, count: Int = pcm.size): Boolean {
        val p = nativeProcess(handle, pcm, count)
        if (p < 0) return false
        lastProbability = p / 255f
        recent[next] = p
        next = (next + 1) % window
        lastMean = recent.sum() / (window * 255f)
        if (p < cutoff) ignore = minOf(ignore + 1, 0)
        if (ignore < 0 || recent.sum() <= cutoff * window) return false
        recent.fill(0)
        ignore = -cooldown
        return true
    }

    /** A cool-off as after a detection, without clearing the audio state: another detector just heard it. */
    @Synchronized
    fun holdOff() {
        recent.fill(0)
        ignore = -cooldown
    }

    /**
     * §12be: a detection the pipeline set aside (too quiet, or left to the second stage) ends its cool-off after
     * [releaseSteps] inferences instead of 3 s, so an «Alexa» said right after it is still heard.
     */
    @Synchronized
    fun release() {
        recent.fill(0)
        ignore = maxOf(ignore, -releaseSteps)
    }

    @Synchronized
    fun reset() {
        nativeReset(handle)
        recent.fill(0)
        ignore = -cooldown
    }

    @Synchronized
    override fun close() {
        if (handle != 0L) nativeDestroy(handle)
        handle = 0L
    }

    companion object {
        const val RELEASE = 10 // 300 ms: the same word's own frames still fall in it

        init {
            System.loadLibrary("cybertick_mww")
        }

        @JvmStatic private external fun nativeCreate(model: ByteArray, stepMs: Int): Long
        @JvmStatic private external fun nativeProcess(handle: Long, pcm: ShortArray, count: Int): Int
        @JvmStatic private external fun nativeReset(handle: Long)
        @JvmStatic private external fun nativeDestroy(handle: Long)
    }
}
