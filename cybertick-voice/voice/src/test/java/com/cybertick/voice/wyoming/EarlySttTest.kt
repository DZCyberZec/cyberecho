package com.cybertick.voice.wyoming

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Test
import java.net.ServerSocket
import java.util.concurrent.atomic.AtomicInteger
import kotlin.concurrent.thread

class EarlySttTest {
    /** A Wyoming STT that answers "n=<samples heard>" at audio-stop, on any number of connections. */
    private class Fake : AutoCloseable {
        val server = ServerSocket(0)
        val connections = AtomicInteger()
        init {
            thread(isDaemon = true) {
                while (true) {
                    val s = runCatching { server.accept() }.getOrNull() ?: break
                    connections.incrementAndGet()
                    thread(isDaemon = true) {
                        s.use {
                            val input = it.getInputStream().buffered()
                            var n = 0
                            while (true) {
                                val e = runCatching { Wyoming.read(input) }.getOrNull() ?: break
                                if (e.type == "audio-chunk") n += e.payload.size / 2
                                if (e.type == "audio-stop") {
                                    it.getOutputStream().write(Wyoming.encode("transcript", buildJsonObject { put("text", "n=$n") }))
                                    break
                                }
                            }
                        }
                    }
                }
            }
        }
        override fun close() = server.close()
    }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    @Test fun aPauseThatEndsTheQuestionIsTheText() = runBlocking {
        Fake().use { f ->
            val stt = EarlyStt(scope) { SttStream("127.0.0.1", f.server.localPort, "it") }
            stt.audio(ShortArray(512)); stt.audio(ShortArray(512))
            stt.pause()
            stt.audio(ShortArray(512)) // the silence after the pause: not sent
            assertEquals("n=1024", stt.text())
            assertEquals(1, f.connections.get())
        }
    }

    @Test fun speechAfterThePauseStartsOverWithAllOfIt() = runBlocking {
        Fake().use { f ->
            val stt = EarlyStt(scope) { SttStream("127.0.0.1", f.server.localPort, "it") }
            stt.audio(ShortArray(512))
            stt.pause()
            stt.audio(ShortArray(512))
            stt.resume()
            stt.audio(ShortArray(512))
            stt.pause()
            assertEquals("n=1536", stt.text())
            assertEquals(2, f.connections.get())
        }
    }

    @Test fun noPauseIsTheStreamedText() = runBlocking {
        Fake().use { f ->
            val stt = EarlyStt(scope) { SttStream("127.0.0.1", f.server.localPort, "it") }
            stt.audio(ShortArray(512))
            assertEquals("n=512", stt.text())
        }
    }
}
