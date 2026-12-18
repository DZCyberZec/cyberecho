package com.cybertick.voice

import android.Manifest
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.rule.GrantPermissionRule
import com.cybertick.voice.audio.WebRtcApm
import com.cybertick.voice.vad.SileroVad
import com.cybertick.voice.vad.Utterance
import com.cybertick.voice.wake.MicroWakeWord
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import java.nio.ByteBuffer
import java.nio.ByteOrder

/** The native engines and the pipeline on Android itself (the AVD, or the Echo over adb). */
@RunWith(AndroidJUnit4::class)
class OnDeviceTest {
    @get:Rule val mic: GrantPermissionRule = GrantPermissionRule.grant(Manifest.permission.RECORD_AUDIO)

    private val ctx = InstrumentationRegistry.getInstrumentation().targetContext
    private val testAssets = InstrumentationRegistry.getInstrumentation().context.assets

    private fun model(name: String) = ctx.assets.open(name).use { it.readBytes() }

    private fun wav(name: String): ShortArray { // afconvert's 16 kHz mono 16-bit, "data" chunk found by walking
        val b = ByteBuffer.wrap(testAssets.open(name).use { it.readBytes() }).order(ByteOrder.LITTLE_ENDIAN)
        var pos = 12
        while (b.getInt(pos) != 0x61746164) pos += 8 + b.getInt(pos + 4)
        return ShortArray(b.getInt(pos + 4) / 2) { b.getShort(pos + 8 + 2 * it) }
    }

    private fun noise(ms: Int) = java.util.Random(1).let { r -> ShortArray(16 * ms) { (r.nextGaussian() * 30).toInt().toShort() } }

    @Test fun wakeWordOnDevice() {
        val alexa = wav("alexa_alice.wav")
        val audio = noise(3500) + alexa + noise(1000) + wav("negative_alice.wav")
        val alexaEnds = 16 * 3500 + alexa.size + 16000
        MicroWakeWord(model("alexa.tflite"), 0.93f).use { w ->
            val hits = ArrayList<Int>()
            var peak = 0f
            val t0 = System.nanoTime()
            for (i in 0 until audio.size / 160) {
                if (w.process(audio.copyOfRange(i * 160, i * 160 + 160))) hits += i * 10
                if (i * 160 < alexaEnds) peak = maxOf(peak, w.lastProbability)
            }
            val us = (System.nanoTime() - t0) / 1000.0 / (audio.size / 160)
            println("device wake: detections $hits ms, peak ${"%.3f".format(peak)}, ${"%.1f".format(us)} µs per 10 ms")
            assertEquals(1, hits.size)
        }
    }

    @Test fun vadOnDevice() {
        SileroVad(model("silero_vad.onnx")).use { vad ->
            val audio = noise(500) + wav("ore_alice.wav") + noise(2000)
            val u = Utterance(vad) {}
            var end = -1
            val t0 = System.nanoTime()
            for (i in 0 until audio.size / 160) if (u.push(audio.copyOfRange(i * 160, i * 160 + 160))) { end = i * 10; break }
            println("device vad: endpoint $end ms, ${(System.nanoTime() - t0) / 1000 / (end / 32)} µs per 32 ms chunk")
            assertTrue(u.speechSeen && end > 0)
        }
    }

    @Test fun apmLoadsOnDevice() {
        assertTrue(WebRtcApm.available)
        WebRtcApm(16000, 24000).use { apm ->
            val t0 = System.nanoTime()
            repeat(500) { apm.processRender(ShortArray(240)); apm.processCapture(ShortArray(160)) }
            println("device apm: ${(System.nanoTime() - t0) / 1000 / 500} µs per 10 ms (render+capture)")
        }
    }

    @Test fun pipelineStartsListeningAndStops() = runBlocking {
        val p = VoicePipeline(ctx, VoiceConfig(sttHost = "127.0.0.1", ttsHost = "127.0.0.1",
            llmUrl = "http://127.0.0.1:9/v1/chat/completions", llmKey = "x"), DeviceTools { _, _ -> "ok" })
        p.start()
        Thread.sleep(2000) // mic, APM, wake word running on the real audio stack
        assertEquals(VoiceState.Idle, withTimeout(1000) { p.state.first() })
        p.stop()
        assertEquals(VoiceState.Idle, p.state.value)
    }
}
