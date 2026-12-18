package com.cybertick.voice.audio

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * The fallback when WebRTC APM cannot load: a 2nd-order Butterworth high-pass (hum, fan rumble,
 * DC of raw mics) and a slow gain normaliser toward a speech level, in place on 16-bit frames.
 */
internal class Conditioner(rate: Int = 16000, cutoffHz: Double = 80.0) {
    private val b0: Double
    private val b1: Double
    private val b2: Double
    private val a1: Double
    private val a2: Double
    private var x1 = 0.0; private var x2 = 0.0; private var y1 = 0.0; private var y2 = 0.0
    private var gain = 1.0

    init { // RBJ cookbook high-pass, Q = 1/sqrt(2)
        val w = 2 * PI * cutoffHz / rate
        val alpha = sin(w) / (2 * sqrt(0.5))
        val a0 = 1 + alpha
        b0 = (1 + cos(w)) / 2 / a0; b1 = -(1 + cos(w)) / a0; b2 = b0
        a1 = -2 * cos(w) / a0; a2 = (1 - alpha) / a0
    }

    fun process(frame: ShortArray, count: Int = frame.size) {
        var energy = 0.0
        val out = DoubleArray(count)
        for (i in 0 until count) {
            val x = frame[i].toDouble()
            val y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            x2 = x1; x1 = x; y2 = y1; y1 = y
            out[i] = y
            energy += y * y
        }
        val rms = sqrt(energy / count)
        if (rms > NOISE_FLOOR) { // only louder frames move the gain: silence is not boosted
            val want = (TARGET_RMS / rms).coerceIn(1.0, MAX_GAIN)
            gain += (want - gain) * (if (want < gain) 0.3 else 0.01) // fast down, slow up
        }
        for (i in 0 until count) {
            val y = out[i] * gain
            frame[i] = (if (abs(y) > 32767) 32767 * Math.signum(y) else y).toInt().toShort()
        }
    }

    private companion object {
        const val TARGET_RMS = 3000.0 // about -21 dBFS
        const val MAX_GAIN = 8.0
        const val NOISE_FLOOR = 150.0
    }
}

/**
 * What the wake word hears while the Echo is quiet: the raw microphone +12 dB, ahead of APM's NS and AGC2,
 * which cost a spoken "Alexa" up to 0.4 of score (§12ap). A peak limiter (instant attack, +1 dB per 10 ms
 * release) keeps a loud word from clipping. It also keeps the raw levels for the log: the last frame's
 * peak, the loudest peak of the last second, and the noise floor (10th percentile of the 10 ms RMS).
 * Its buffers are reused: nothing is allocated per frame.
 */
internal class RawWake(private val boost: Float = 4f, size: Int = 160) {
    /** The boosted frame of the last [feed]. */
    val out = ShortArray(size)
    private var gain = boost
    private val peaks = IntArray(100) // the last second's frame peaks
    private var at = 0
    private val floor = IntArray(121) // frames per raw RMS, whole dBFS from -120 to 0
    private var counted = 0
    /** Measured raw frames at full scale since the last [floorDb] (§12bd: clipping, for the mic source and gain choice). */
    var clipped = 0
        private set

    /** Raw peak of the last frame fed, dBFS. */
    val peakDb get() = db(peaks[(at + peaks.size - 1) % peaks.size].toDouble())

    /** Loudest raw peak of the last second, dBFS. */
    val wordPeakDb get() = db(peaks.max().toDouble())

    /** Boosts [raw] into [out]; [measure] false (injected audio) leaves the floor statistics alone. */
    fun feed(raw: ShortArray, count: Int = raw.size, measure: Boolean = true): ShortArray {
        var peak = 1
        var energy = 0.0
        for (i in 0 until count) {
            val x = raw[i].toInt()
            peak = maxOf(peak, if (x < 0) -x else x)
            energy += x.toDouble() * x
        }
        peaks[at] = peak
        at = (at + 1) % peaks.size
        if (measure) {
            floor[(db(sqrt(energy / count)) + 120).toInt().coerceIn(0, 120)]++
            counted++
            if (peak >= 32767) clipped++
        }
        val most = 32000f / peak
        gain = if (most < gain) most else minOf(most, boost, gain * 1.122f)
        for (i in 0 until count) out[i] = (raw[i] * gain).toInt().coerceIn(-32768, 32767).toShort()
        return out
    }

    /** Once [frames] have been measured (6000 = a minute): their noise floor in dBFS, and a fresh count; else null. */
    fun floorDb(frames: Int = 6000): Int? {
        if (counted < frames) return null
        var seen = 0
        var bin = 0
        while (bin < 120 && seen + floor[bin] < counted / 10) seen += floor[bin++]
        floor.fill(0)
        counted = 0
        clipped = 0
        return bin - 120
    }

    private fun db(amplitude: Double) = (20 * kotlin.math.log10(amplitude / 32768.0)).toFloat()
}
