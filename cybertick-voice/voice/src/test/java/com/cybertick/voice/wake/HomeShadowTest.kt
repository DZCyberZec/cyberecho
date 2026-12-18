package com.cybertick.voice.wake

import com.cybertick.voice.TestFiles
import com.cybertick.voice.TestFiles.concat
import com.cybertick.voice.TestFiles.noise
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** §12bg: the home model (stride 2, an inference every 20 ms) in the shadow beside the first stage. */
class HomeShadowTest {
    private val word = TestFiles.wav("wav/alexa_alice.wav").first
    private fun clip(vararg w: ShortArray) = concat(noise(3500), *w.flatMap { listOf(it, noise(500, seed = 2)) }.toTypedArray(), noise(1500, seed = 3))

    /** Feeds [audio] in 10 ms frames to the shadow (both inputs) and, beside it, to a first-stage detector as the pipeline does. */
    private class Run(val home: List<Int>, val homeNear: Int, val firstStage: List<Int>, val peak: Float, val usPer10ms: Double)

    private fun run(audio: ShortArray, shadow: Boolean = true, firstThreshold: Float = 0.85f, release: Boolean = false): Run {
        val first = MicroWakeWord(TestFiles.asset("alexa.tflite"), firstThreshold)
        val h = if (shadow) HomeShadow(TestFiles.asset(HomeShadow.ASSET)) else null
        try {
            val frame = ShortArray(160)
            val homeHits = ArrayList<Int>(); val firstHits = ArrayList<Int>()
            var near = 0; var peak = 0f; var ns = 0L
            for (i in 0 until audio.size / 160) {
                audio.copyInto(frame, 0, i * 160, i * 160 + 160)
                if (first.process(frame)) firstHits += i * 10
                val t0 = System.nanoTime()
                when (h?.feed(frame, frame)) {
                    HomeShadow.WAKE -> { homeHits += i * 10; peak = maxOf(peak, h.apmMean, h.rawMean); if (release) h.release() }
                    HomeShadow.NEAR -> near++
                }
                ns += System.nanoTime() - t0
            }
            return Run(homeHits, near, firstHits, peak, ns / 1000.0 / (audio.size / 160))
        } finally {
            first.close(); h?.close()
        }
    }

    @Test fun hearsAlexaOncePerWordWithItsOwnCoolOff() {
        val r = run(clip(word)).also { println("home: detections at ${it.home} ms, peak %.3f, %.1f µs per 10 ms".format(it.peak, it.usPer10ms)) }
        assertEquals(1, r.home.size)
        assertTrue(r.home[0] in 3500..5000)
        // two words 0.5 s apart: one, the 150 inferences of 20 ms are 3 s; 6 s apart: two
        assertEquals(1, run(clip(word, word)).home.size)
        assertEquals(2, run(concat(clip(word), clip(word))).home.size)
    }

    // §12bi: a wake set aside (too quiet, or left to the second stage) cools off 300 ms, not 3 s: the «Alexa» said again 0.5 s on is heard
    @Test fun aWakeSetAsideCoolsOffOnly300ms() {
        assertEquals(2, run(clip(word, word), release = true).home.size)
    }

    @Test fun staysQuietOnSpeechWithoutIt() {
        val words = listOf("negative_alice", "long_alice", "ore_alice", "timer_alice").map { TestFiles.wav("wav/$it.wav").first }
        assertEquals(emptyList<Int>(), run(clip(*words.toTypedArray())).home)
    }

    // The third detector never wakes: what the first stage hears is the same with it and without it, and a word only it
    // hears (the first stage held at 1.0) gives a shadow line and no first-stage detection.
    @Test fun neverStartsTheWake() {
        val audio = concat(clip(word), clip(word))
        assertEquals(run(audio, shadow = false).firstStage, run(audio, shadow = true).firstStage)
        val only = run(clip(word), firstThreshold = 1f)
        assertEquals(1, only.home.size)
        assertEquals(emptyList<Int>(), only.firstStage)
    }
}
