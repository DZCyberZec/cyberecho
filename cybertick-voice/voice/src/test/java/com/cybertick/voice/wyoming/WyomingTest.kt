package com.cybertick.voice.wyoming

import com.cybertick.voice.TestFiles
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.EOFException
import java.io.IOException
import java.net.ServerSocket
import kotlin.concurrent.thread

class WyomingTest {
    private fun bytes(s: String, payload: ByteArray = ByteArray(0)) = s.toByteArray() + payload

    // Exactly what techo5's wyoming.go writes: compact JSON, zero lengths omitted, struct field order.
    @Test fun encodesLikeTheTecho5Client() {
        assertArrayEquals(bytes("{\"type\":\"transcribe\",\"data_length\":17}\n{\"language\":\"it\"}"),
            Wyoming.encode("transcribe", buildJsonObject { put("language", "it") }))
        assertArrayEquals(bytes("{\"type\":\"audio-start\",\"data_length\":37}\n{\"rate\":16000,\"width\":2,\"channels\":1}"),
            Wyoming.encode("audio-start", Wyoming.MIC))
        assertArrayEquals(bytes("{\"type\":\"audio-chunk\",\"data_length\":37,\"payload_length\":4}\n{\"rate\":16000,\"width\":2,\"channels\":1}",
            byteArrayOf(1, 0, -1, 127)),
            Wyoming.encode("audio-chunk", Wyoming.MIC, Pcm.toBytes(shortArrayOf(1, 32767.toShort()))))
        assertArrayEquals(bytes("{\"type\":\"audio-stop\"}\n"), Wyoming.encode("audio-stop"))
        assertArrayEquals(bytes("{\"type\":\"synthesize\",\"data_length\":49}\n{\"text\":\"Ciao è\",\"voice\":{\"name\":\"it_IT-diego\"}}"),
            Wyoming.encode("synthesize", buildJsonObject {
                put("text", "Ciao è"); put("voice", buildJsonObject { put("name", "it_IT-diego") })
            }))
    }

    // Fixtures written by cyberecho-server/voice.py frame(): Python's spaced JSON, explicit zero lengths.
    @Test fun decodesTheServersEvents() {
        val t = Wyoming.read(TestFiles.fixture("wyoming/server_transcript.bin").inputStream())!!
        assertEquals("transcript", t.type)
        assertEquals("Che ore sono?", t.data["text"]!!.jsonPrimitive.content)

        val tts = TestFiles.fixture("wyoming/server_tts.bin").inputStream().buffered()
        val start = Wyoming.read(tts)!!
        assertEquals("audio-start", start.type)
        assertEquals(24000, start.data["rate"]!!.jsonPrimitive.int)
        val chunk = Wyoming.read(tts)!!
        assertEquals("audio-chunk", chunk.type)
        assertArrayEquals(shortArrayOf(1, 32767), Pcm.toShorts(chunk.payload))
        assertEquals("audio-stop", Wyoming.read(tts)!!.type)
        assertNull(Wyoming.read(tts))
    }

    @Test fun mergesInlineDataUnderSeparateData() {
        val e = Wyoming.read(ByteArrayInputStream(bytes("{\"type\":\"x\",\"data\":{\"a\":1,\"b\":1},\"data_length\":7}\n{\"b\":2}")))!!
        assertEquals(1, e.data["a"]!!.jsonPrimitive.int)
        assertEquals(2, e.data["b"]!!.jsonPrimitive.int)
    }

    @Test(expected = IOException::class) fun refusesHugeLengths() {
        Wyoming.read(ByteArrayInputStream(bytes("{\"type\":\"x\",\"payload_length\":999999999}\n")))
    }

    @Test(expected = EOFException::class) fun refusesCutOffEvents() {
        Wyoming.read(ByteArrayInputStream(bytes("{\"type\":\"x\",\"payload_length\":10}\nabc")))
    }

    // The client classes against a fake server replaying the real server's bytes.
    @Test fun sttAndTtsAgainstAFakeServer() {
        ServerSocket(0).use { server ->
            val got = ArrayList<String>()
            val srv = thread {
                server.accept().use { s ->
                    val input = s.getInputStream().buffered()
                    while (true) {
                        val e = Wyoming.read(input) ?: break
                        got += e.type
                        if (e.type == "audio-stop") { s.getOutputStream().write(TestFiles.fixture("wyoming/server_transcript.bin").readBytes()); break }
                    }
                }
                server.accept().use { s ->
                    got += Wyoming.read(s.getInputStream().buffered())!!.type
                    s.getOutputStream().write(TestFiles.fixture("wyoming/server_tts.bin").readBytes())
                }
            }
            val stt = SttStream("127.0.0.1", server.localPort, "it")
            stt.audio(ShortArray(512))
            assertEquals("Che ore sono?", stt.finish())
            var rate = 0
            val audio = ArrayList<Byte>()
            TtsStream("127.0.0.1", server.localPort).synthesize("ciao", "it_IT-diego", { rate = it }, { audio += it.toList() })
            srv.join()
            assertEquals(listOf("transcribe", "audio-start", "audio-chunk", "audio-stop", "synthesize"), got)
            assertEquals(24000, rate)
            assertEquals(4, audio.size)
        }
    }
}
