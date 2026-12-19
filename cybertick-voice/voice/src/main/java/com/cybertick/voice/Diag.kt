package com.cybertick.voice

import android.util.Log
import java.util.concurrent.ConcurrentLinkedQueue
import java.util.concurrent.atomic.AtomicInteger
import kotlin.math.log10
import kotlin.math.sqrt

/**
 * Voice diagnostics, off by default (the app's `--ez diag true`): numbers and reasons only, never audio or words.
 * [log] only queues (lock-free), so the audio thread may call it; the text is built and written by a thread of its own.
 */
object Diag {
    private const val MAX_QUEUED = 2000
    private val queue = ConcurrentLinkedQueue<Pair<Long, () -> String>>()
    private val queued = AtomicInteger()
    private var writer: Thread? = null
    internal var sink: (String) -> Unit = { Log.i("CyberTickDiag", it) }

    @Volatile var on = false
        @Synchronized set(v) {
            field = v
            if (v && writer == null) writer = Thread(::write, "cybertick-diag").apply { isDaemon = true; priority = Thread.MIN_PRIORITY; start() }
        }

    /** Queues a line; [line] runs later on the writer's thread, so it must only use values already captured. */
    fun log(line: () -> String) {
        if (!on) return
        if (queued.incrementAndGet() > MAX_QUEUED) queued.decrementAndGet() else queue += System.currentTimeMillis() to line
    }

    private fun write() {
        val clock = java.text.SimpleDateFormat("HH:mm:ss.SSS", java.util.Locale.ROOT)
        while (true) {
            while (true) {
                val (at, line) = queue.poll() ?: break
                queued.decrementAndGet()
                runCatching { sink("${clock.format(at)} ${line()}") }
            }
            synchronized(this) { if (!on && queue.isEmpty()) { writer = null; return } }
            Thread.sleep(200)
        }
    }
}

/** One line a second about the microphone and the wake models, from sums kept on the audio thread (nothing allocated per frame). */
internal class MicDiag {
    private var frames = 0
    private var energy = 0.0
    private var quietest = Double.MAX_VALUE
    private var peak = 0
    private var apm = 0f
    private var raw = 0f
    private var homeApm = 0f
    private var homeRaw = 0f
    private var worstNs = 0L

    fun frame(mic: ShortArray, apmMean: Float, rawMean: Float, hApm: Float, hRaw: Float, tookNs: Long) {
        var e = 0.0
        for (s in mic) { val x = s.toInt(); e += x.toDouble() * x; peak = maxOf(peak, if (x < 0) -x else x) }
        e /= mic.size
        energy += e; quietest = minOf(quietest, e)
        apm = maxOf(apm, apmMean); raw = maxOf(raw, rawMean); homeApm = maxOf(homeApm, hApm); homeRaw = maxOf(homeRaw, hRaw)
        worstNs = maxOf(worstNs, tookNs)
        if (++frames < 100) return
        val level = db(sqrt(energy / frames)); val floor = db(sqrt(quietest)); val top = db(peak.toDouble())
        val a = apm; val r = raw; val ha = homeApm; val hr = homeRaw; val us = worstNs / 1000
        Diag.log { "mic level=%.1f floor=%.1f peak=%.1f dBFS, wake max old apm=%.2f raw=%.2f home apm=%.2f raw=%.2f, slowest frame %d us".format(java.util.Locale.ROOT, level, floor, top, a, r, ha, hr, us) }
        frames = 0; energy = 0.0; quietest = Double.MAX_VALUE; peak = 0; apm = 0f; raw = 0f; homeApm = 0f; homeRaw = 0f; worstNs = 0
    }

    private fun db(x: Double) = 20 * log10(maxOf(x, 0.1) / 32768)
}
