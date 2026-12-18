package com.cybertick.voice.audio

import java.io.File
import java.nio.ByteBuffer
import java.nio.ByteOrder
import kotlin.math.exp
import kotlin.math.log10
import kotlin.math.sqrt
import kotlin.random.Random
import org.junit.Assert.assertTrue
import org.junit.BeforeClass
import org.junit.Test

/**
 * AEC on a simulated loudspeaker echo through the host build of libcybertick_apm (native/apm/build.sh).
 *
 * Fixtures (fixtures/apm/), made on macOS with:
 *   say -v Alice -o far.aiff "Buongiorno! Oggi a Milano il cielo è sereno, ..."   (far end = TTS)
 *   say -v Rocko -o near.aiff "Alexa, ferma tutto e accendi la luce in cucina, per favore."
 *   afconvert -f WAVE -d LEI16@24000 -c 1 far.aiff far_24k.wav   (render stream, 24 kHz like the TTS)
 *   afconvert -f WAVE -d LEI16@16000 -c 1 far.aiff far_16k.wav   (same audio at the mic rate, for the echo path)
 *   afconvert -f WAVE -d LEI16@16000 -c 1 near.aiff near_16k.wav
 */
class WebRtcApmTest {
    companion object {
        private const val ECHO_DELAY_MS = 60

        @BeforeClass @JvmStatic fun native() {
            assertTrue("voice/native-host/libcybertick_apm.dylib not loadable; build it with native/apm/build.sh", WebRtcApm.available)
        }

        private fun fixture(name: String) = readWav(File(System.getProperty("fixtures") ?: "../fixtures", "apm/$name"))

        /** 16-bit mono PCM WAV; walks chunks because afconvert inserts an FLLR chunk before "data". */
        private fun readWav(f: File): ShortArray {
            val b = ByteBuffer.wrap(f.readBytes()).order(ByteOrder.LITTLE_ENDIAN)
            b.position(12)
            while (b.remaining() >= 8) {
                val id = String(ByteArray(4).also { b.get(it) }, Charsets.US_ASCII)
                val len = b.int
                if (id == "data") return ShortArray(len / 2).also { b.asShortBuffer().get(it) }
                b.position(b.position() + len + (len and 1))
            }
            error("no data chunk in $f")
        }

        /** Loudspeaker -> room -> mic: 60 ms delay, 20 ms decaying random impulse response, x0.4. */
        private fun echoPath(far16: ShortArray): FloatArray {
            val rnd = Random(42)
            val h = FloatArray(320) { k -> (if (k == 0) 1f else rnd.nextFloat() - 0.5f) * exp(-k / 60f) }
            val d = 16 * ECHO_DELAY_MS
            return FloatArray(far16.size) { n ->
                var acc = 0f
                for (k in h.indices) { val i = n - d - k; if (i >= 0) acc += h[k] * far16[i] }
                0.4f * acc
            }
        }

        private fun pcm(x: FloatArray) = ShortArray(x.size) { x[it].toInt().coerceIn(-32768, 32767).toShort() }
        private fun energy(x: ShortArray, from: Int, to: Int) = (from until to).sumOf { x[it].toDouble() * x[it] }
        private fun db(r: Double) = 10 * log10(r)

        /** Runs both streams through APM frame by frame; returns processed mic and mean µs per (render+capture) frame. */
        private fun process(far24: ShortArray, mic: ShortArray, delayMs: Int): Pair<ShortArray, Double> {
            val frames = minOf(far24.size / 240, mic.size / 160)
            val out = ShortArray(frames * 160)
            var nanos = 0L
            WebRtcApm(captureRate = 16000, renderRate = 24000).use { apm ->
                val r = ShortArray(240)
                val c = ShortArray(160)
                for (i in 0 until frames) {
                    far24.copyInto(r, 0, i * 240, i * 240 + 240)
                    mic.copyInto(c, 0, i * 160, i * 160 + 160)
                    val t = System.nanoTime()
                    apm.processRender(r)
                    apm.processCapture(c, delayMs)
                    nanos += System.nanoTime() - t
                    c.copyInto(out, i * 160)
                }
            }
            return out to nanos / 1000.0 / frames
        }

        /** Best normalized cross-correlation of out vs ref over [from,to), lag 0..30 ms; returns (corr, lag). */
        private fun bestCorr(out: ShortArray, ref: ShortArray, from: Int, to: Int): Pair<Double, Int> =
            (0..480).map { lag ->
                var xy = 0.0; var xx = 0.0; var yy = 0.0
                for (n in from until minOf(to, out.size - lag)) {
                    val x = out[n + lag].toDouble(); val y = ref[n].toDouble()
                    xy += x * y; xx += x * x; yy += y * y
                }
                xy / sqrt(xx * yy + 1e-9) to lag
            }.maxBy { it.first }

        /**
         * Pearson correlation of 20 ms log-energy envelopes (x shifted by lag). Unlike waveform correlation it
         * ignores the phase/spectral changes of HPF + NS + AGC, so it shows whose speech the output follows.
         */
        private fun envCorr(x: ShortArray, lag: Int, ref: ShortArray, from: Int, to: Int): Double {
            fun env(s: ShortArray, off: Int) = (from until to - 320 step 320).map { f ->
                10 * log10((f until f + 320).sumOf { s[it + off].toDouble() * s[it + off] } / 320 + 1)
            }
            val a = env(x, lag); val b = env(ref, 0)
            val ma = a.average(); val mb = b.average()
            val cov = a.indices.sumOf { (a[it] - ma) * (b[it] - mb) }
            return cov / sqrt(a.sumOf { (it - ma) * (it - ma) } * b.sumOf { (it - mb) * (it - mb) })
        }
    }

    @Test fun echoOnly_erle() {
        val far24 = fixture("far_24k.wav")
        val echo = pcm(echoPath(fixture("far_16k.wav")))
        for (delayMs in listOf(0, ECHO_DELAY_MS)) {
            val (out, us) = process(far24, echo, delayMs)
            val half = out.size / 2
            val erle = db(energy(echo, half, out.size) / energy(out, half, out.size))
            println("APM echo-only delayMs=$delayMs: ERLE (2nd half) = ${"%.1f".format(erle)} dB, ${"%.1f".format(us)} µs/frame (render+capture)")
            assertTrue("ERLE $erle dB too low", erle > 30) // measured 43.6 dB
        }
    }

    @Test fun doubleTalk_keepsNearEnd() {
        val far24 = fixture("far_24k.wav")
        val echo = echoPath(fixture("far_16k.wav"))
        val near = fixture("near_16k.wav")
        // Near-end talker starts halfway through the far-end speech (AEC converged by then).
        val start = echo.size / 2
        val end = minOf(echo.size, start + near.size)
        val nearAtMic = ShortArray(echo.size).also { near.copyInto(it, start, 0, end - start) }
        val mic = pcm(FloatArray(echo.size) { echo[it] + nearAtMic[it] })
        val (out, _) = process(far24, mic, 0)
        val end2 = minOf(end, out.size - 480)
        val (corrIn, _) = bestCorr(mic, nearAtMic, start, end2)
        val (corrOut, lag) = bestCorr(out, nearAtMic, start, end2) // lag = APM capture latency (~14 ms)
        val envIn = envCorr(mic, 0, nearAtMic, start, end2)
        val envOut = envCorr(out, lag, nearAtMic, start, end2)
        val echoToNear = db(energy(pcm(echo), start, end2) / energy(nearAtMic, start, end2))
        println(
            "APM double-talk (echo ${"%.1f".format(echoToNear)} dB above near): waveform corr with near " +
                "mic ${"%.3f".format(corrIn)} -> out ${"%.3f".format(corrOut)} (lag ${lag / 16} ms); " +
                "20 ms envelope corr mic ${"%.3f".format(envIn)} -> out ${"%.3f".format(envOut)}",
        )
        assertTrue("output envelope doesn't follow the near-end talker: $envIn -> $envOut", envOut > 0.6 && envOut > envIn + 0.15)
    }
}
