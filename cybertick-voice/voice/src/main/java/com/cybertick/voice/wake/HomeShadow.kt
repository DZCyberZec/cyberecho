package com.cybertick.voice.wake

/**
 * §12bg: the home «Alexa» model (alexa_home_v1, §12bf) on the first stage's two inputs (APM always, the raw mic +12 dB while
 * the Echo is quiet). [feed] only says what it heard: in the shadow (`home_shadow`) the pipeline just logs it; with
 * `wake_model: "home"` (§12bi) the pipeline wakes on it.
 * Its model has stride 2, one inference every 20 ms (the first stage's every 30 ms): the window of 5 is 100 ms and the
 * cool-off counts 20 ms steps, so [COOLDOWN] is 150 for the same 3 s. Frames stay 10 ms; nothing is allocated per frame.
 */
internal class HomeShadow(model: ByteArray, threshold: Float = THRESHOLD) : AutoCloseable {
    /** The configured threshold; [threshold] is lowered while an alarm rings. */
    val base = threshold
    private val apm = MicroWakeWord(model, threshold, cooldown = COOLDOWN, releaseSteps = RELEASE)
    private val raw = try { MicroWakeWord(model, threshold, cooldown = COOLDOWN, releaseSteps = RELEASE) } catch (e: Throwable) { apm.close(); throw e }
    var threshold: Float = threshold
        set(v) { field = v; apm.threshold = v; raw.threshold = v }
    private var wasQuiet = true
    private var frames = 0L
    private var nearApm = 0f // highest means of the near miss under way, 0 when none
    private var nearRaw = 0f
    private var nearAt = 0L

    /** The means of the last [WAKE] or ended [NEAR]: on APM, on raw (0 when the Echo spoke). */
    var apmMean = 0f
        private set
    var rawMean = 0f
        private set
    /** The means right now, for the diagnostics. */
    val liveApm get() = apm.lastMean
    val liveRaw get() = raw.lastMean
    /** The last [WAKE] came from the raw detector. */
    var byRaw = false
        private set

    /** One 10 ms frame after APM and, while the Echo is quiet, the same raw +12 dB ([boosted], else null): [WAKE], [NEAR] (one ended) or [NONE]. */
    fun feed(frame: ShortArray, boosted: ShortArray?): Int {
        frames++
        val quiet = boosted != null
        if (quiet && !wasQuiet) raw.reset() // its audio state is from before the answer
        wasQuiet = quiet
        val a = apm.process(frame)
        val r = quiet && raw.process(boosted!!)
        if (a) raw.holdOff() else if (r) apm.holdOff()
        if (a || r) {
            apmMean = apm.lastMean; rawMean = if (quiet) raw.lastMean else 0f; byRaw = !a
            nearApm = 0f; nearRaw = 0f
            return WAKE
        }
        val am = if (apm.cooling) 0f else apm.lastMean
        val rm = if (!quiet || raw.cooling) 0f else raw.lastMean
        val best = maxOf(am, rm)
        // ends when the mean falls back, or NEAR_END_FRAMES after its highest, as the first stage's near miss does
        if (maxOf(nearApm, nearRaw) > 0f && (best < NEAR_MIN - 0.1f || frames - nearAt >= NEAR_END_FRAMES)) {
            apmMean = nearApm; rawMean = nearRaw
            nearApm = 0f; nearRaw = 0f
            return NEAR
        }
        if (best >= NEAR_MIN) {
            if (best > maxOf(nearApm, nearRaw)) nearAt = frames
            nearApm = maxOf(nearApm, am); nearRaw = maxOf(nearRaw, rm)
        }
        return NONE
    }

    /** §12bi: a detection the pipeline set aside (too quiet, or left to the second stage): 300 ms of cool-off, not 3 s. */
    fun release() {
        apm.release()
        raw.release()
    }

    override fun close() {
        apm.close()
        raw.close()
    }

    companion object {
        const val ASSET = "alexa_home.tflite"
        const val THRESHOLD = 0.97f // §12bf: 1 false wake in 75 h of kitchen clips held out
        const val SURE = 0.97f // §12bi: from here a wake needs no second stage (with `home_threshold` lower)
        const val NEAR_MIN = 0.5f // a near miss is logged from here
        const val COOLDOWN = 150 // 3 s of 20 ms inferences
        const val RELEASE = 15 // 300 ms of 20 ms inferences, as the first stage's MicroWakeWord.RELEASE
        const val NEAR_END_FRAMES = 30 // 300 ms
        const val NONE = 0
        const val WAKE = 1
        const val NEAR = 2
    }
}
