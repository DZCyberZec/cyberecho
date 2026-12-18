package com.cybertick.voice.live

import com.cybertick.voice.DeviceTools
import com.cybertick.voice.TestFiles
import com.cybertick.voice.llm.Assistant
import com.cybertick.voice.vad.SileroVad
import com.cybertick.voice.vad.Utterance
import com.cybertick.voice.wyoming.SttStream
import com.cybertick.voice.wyoming.TtsStream
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.io.RandomAccessFile

/**
 * One live turn per clip against the home servers (STT 10300, bridge 8088, TTS 10200), timed as
 * the device runs it: audio streamed in real time while VAD listens, then transcript, answer and
 * first speech. Off unless -Plive; 4 bridge requests in all. Answers are saved as WAVs in build/live.
 */
class LiveTest {
    private val host = TestFiles.local.getProperty("servers.host", "192.168.1.70")

    @Test fun endToEnd() = runBlocking {
        val live: String = System.getProperty("live") ?: "off"
        assumeTrue(live != "off")
        val secret = TestFiles.local.getProperty("bridge.secret").orEmpty()
        assumeTrue("bridge.secret in local.properties", secret.isNotEmpty())
        val tools = DeviceTools { name, _ -> if (name == "start_timer") "started a 5 minutes timer with no label" else "error: not here" }
        val assistant = Assistant("http://$host:8088/v1/chat/completions", secret, tools, place = "Milano")
        val vad = SileroVad(TestFiles.asset("silero_vad.onnx"))
        val out = File("build/live").apply { mkdirs() }
        val clips = if (live.isBlank() || live == "true") listOf("timer_alice", "ore_alice", "uovo_alice") else live.split(",")
        for (clip in clips) {
            val audio = TestFiles.concat(TestFiles.wav("wav/$clip.wav").first, TestFiles.noise(1500))
            vad.reset()
            val stt = SttStream(host, 10300, "it")
            val u = Utterance(vad) { stt.audio(it) }
            val frame = ShortArray(160)
            val start = System.nanoTime()
            var i = 0
            while (true) { // at the microphone's pace
                audio.copyInto(frame, 0, i * 160, i * 160 + 160)
                val due = start + (i + 1) * 10_000_000L
                while (System.nanoTime() < due) Thread.sleep(1)
                i++
                if (u.push(frame)) break
            }
            val t1 = System.nanoTime()
            val text = stt.finish()
            val t2 = System.nanoTime()
            val reply = assistant.think(text)
            val t3 = System.nanoTime()
            var first = 0L
            val pcm = java.io.ByteArrayOutputStream()
            var rate = 0
            TtsStream(host, 10200).synthesize(reply, "it_IT-diego", { rate = it }, {
                if (first == 0L) first = System.nanoTime()
                pcm.write(it)
            })
            val t4 = System.nanoTime()
            wav(File(out, "$clip.wav"), pcm.toByteArray(), rate)
            fun ms(a: Long, b: Long) = (b - a) / 1_000_000
            println("live $clip: endpoint at ${i * 10} ms | stt ${ms(t1, t2)} ms \"$text\" | llm ${ms(t2, t3)} ms \"$reply\" | " +
                "tts first audio ${ms(t3, first)} ms, all ${ms(t3, t4)} ms for ${pcm.size() / 2 * 1000 / rate} ms at $rate Hz | " +
                "end of speech -> first audio ${ms(t1, first)} ms")
            assertTrue(text.isNotBlank() && reply.isNotBlank())
        }
        vad.close()
    }

    private fun wav(f: File, pcm: ByteArray, rate: Int) = RandomAccessFile(f, "rw").use { w ->
        w.setLength(0)
        fun i32(v: Int) = w.write(byteArrayOf(v.toByte(), (v shr 8).toByte(), (v shr 16).toByte(), (v shr 24).toByte()))
        fun i16(v: Int) = w.write(byteArrayOf(v.toByte(), (v shr 8).toByte()))
        w.writeBytes("RIFF"); i32(36 + pcm.size); w.writeBytes("WAVEfmt "); i32(16); i16(1); i16(1)
        i32(rate); i32(rate * 2); i16(2); i16(16); w.writeBytes("data"); i32(pcm.size); w.write(pcm)
    }
}
