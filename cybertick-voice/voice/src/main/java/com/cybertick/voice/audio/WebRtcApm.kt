package com.cybertick.voice.audio

import java.util.concurrent.locks.ReentrantReadWriteLock
import kotlin.concurrent.read
import kotlin.concurrent.write

/** WebRTC APM: AEC3 + NS + AGC2 + high-pass on 10 ms frames. Thread-safe: render and capture may be called from different threads. */
internal class WebRtcApm(captureRate: Int = 16000, renderRate: Int = 24000) : AutoCloseable {
    companion object {
        /** false when the native library could not be loaded (e.g. missing ABI) */
        val available: Boolean = try {
            System.loadLibrary("cybertick_apm"); true
        } catch (t: Throwable) {
            false
        }

        @JvmStatic private external fun nativeCreate(captureRate: Int, renderRate: Int): Long
        @JvmStatic private external fun nativeRender(handle: Long, frame: ShortArray): Int
        @JvmStatic private external fun nativeCapture(handle: Long, frame: ShortArray, delayMs: Int): Int
        @JvmStatic private external fun nativeDestroy(handle: Long)
    }

    private val captureSamples = captureRate / 100
    private val renderSamples = renderRate / 100

    // APM locks render vs. capture itself; this only keeps close() from freeing it mid-call.
    private val lock = ReentrantReadWriteLock()
    private var handle: Long

    init {
        check(available) { "libcybertick_apm not loaded" }
        handle = nativeCreate(captureRate, renderRate)
        require(handle != 0L) { "WebRTC APM rejected rates capture=$captureRate render=$renderRate" }
    }

    /** Far-end audio just written to the speaker: exactly renderRate/100 samples, mono. */
    fun processRender(frame: ShortArray) {
        require(frame.size == renderSamples) { "render frame must be $renderSamples samples, got ${frame.size}" }
        lock.read { if (handle != 0L) check(nativeRender(handle, frame) == 0) { "APM ProcessReverseStream failed" } }
    }

    /** Mic audio, processed in place: exactly captureRate/100 samples, mono. delayMs = APM stream delay hint (render-to-capture), 0 if unknown. */
    fun processCapture(frame: ShortArray, delayMs: Int = 0) {
        require(frame.size == captureSamples) { "capture frame must be $captureSamples samples, got ${frame.size}" }
        // APM clamps delayMs to [0, 500].
        lock.read { if (handle != 0L) check(nativeCapture(handle, frame, delayMs) == 0) { "APM ProcessStream failed" } }
    }

    override fun close() = lock.write {
        if (handle != 0L) nativeDestroy(handle)
        handle = 0L
    }
}
