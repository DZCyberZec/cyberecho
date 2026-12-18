package com.cybertick.voice.wake

import com.cybertick.voice.TestFiles
import com.cybertick.voice.TestFiles.concat
import com.cybertick.voice.TestFiles.noise
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** microWakeWord "alexa" (v2) on `say` recordings, with the device's threshold of 0.93. */
class WakeWordTest {
    private class Score(val detections: List<Int>, val peak: Float, val usPer10ms: Double)

    private fun score(audio: ShortArray, threshold: Float = 0.93f): Score {
        MicroWakeWord(TestFiles.asset("alexa.tflite"), threshold).use { w ->
            val hits = ArrayList<Int>()
            var peak = 0f
            val frame = ShortArray(160)
            val t0 = System.nanoTime()
            val n = audio.size / 160
            for (i in 0 until n) {
                audio.copyInto(frame, 0, i * 160, i * 160 + 160)
                if (w.process(frame)) hits += i * 10
                peak = maxOf(peak, w.lastProbability)
            }
            return Score(hits, peak, (System.nanoTime() - t0) / 1000.0 / n)
        }
    }

    // 3.5 s of room noise first: ESPHome ignores the first 100 inferences (3 s) while the model settles.
    private fun clip(name: String) = concat(noise(3500), TestFiles.wav("wav/$name.wav").first, noise(1500, seed = 3))

    private fun report(name: String, s: Score) =
        println("wake $name: peak %.3f, detections at %s ms, %.1f µs per 10 ms".format(s.peak, s.detections, s.usPer10ms))

    @Test fun hearsAlexaSaidByAlice() {
        val s = score(clip("alexa_alice")).also { report("alexa_alice", it) }
        assertEquals(1, s.detections.size)
        assertTrue(s.detections[0] in 3500..5000)
    }

    @Test fun hearsAlexaSaidBySamantha() {
        val s = score(clip("alexa_samantha")).also { report("alexa_samantha", it) }
        assertEquals(1, s.detections.size)
    }

    @Test fun hearsAlexaBeforeACommand() {
        val s = score(clip("alexa_timer_alice")).also { report("alexa_timer_alice", it) }
        assertEquals(1, s.detections.size)
    }

    @Test fun ignoresSpeechWithoutIt() {
        val s = score(concat(clip("negative_alice"), clip("long_alice"), clip("ore_alice"))).also { report("negative", it) }
        assertEquals(emptyList<Int>(), s.detections)
    }

    @Test fun hearsItAgainAfterTheCoolOff() {
        val one = clip("alexa_alice")
        val s = score(concat(one, one)).also { report("alexa_alice x2", it) }
        assertEquals(2, s.detections.size)
    }

    // §12be: a detection the pipeline sets aside (too quiet: 22 nov, 4 a day) held both detectors for 3 s, so an «Alexa»
    // said 0.5 s after it was not heard; released, it is.
    @Test fun hearsAnAlexaRightAfterOneSetAside() {
        val word = TestFiles.wav("wav/alexa_alice.wav").first
        val audio = concat(noise(3500), word, noise(500, seed = 2), word, noise(1500, seed = 3))
        fun hits(release: Boolean) = MicroWakeWord(TestFiles.asset("alexa.tflite"), 0.85f).use { w -> // the Echo's slider
            val frame = ShortArray(160)
            (0 until audio.size / 160).count { i ->
                audio.copyInto(frame, 0, i * 160, i * 160 + 160)
                w.process(frame).also { if (it && release) w.release() }
            }
        }
        assertEquals(1, hits(release = false)) // the cool-off before §12be
        assertEquals(2, hits(release = true))
    }
}
