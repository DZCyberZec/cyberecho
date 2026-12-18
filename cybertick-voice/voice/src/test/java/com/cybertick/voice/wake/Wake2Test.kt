package com.cybertick.voice.wake

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.net.ServerSocket
import kotlin.concurrent.thread

/** §12ar: the second stage's request (key, score, raw PCM) and its one deadline, against a local fake bridge. */
class Wake2Test {
    private fun bridge(reply: String?, delayMs: Long = 0, seen: (String, ByteArray) -> Unit = { _, _ -> }): ServerSocket {
        val server = ServerSocket(0)
        thread(isDaemon = true) {
            server.accept().use { s ->
                val input = java.io.DataInputStream(s.getInputStream())
                val head = StringBuilder()
                while (!head.endsWith("\r\n\r\n")) head.append(input.read().toChar())
                val n = Regex("Content-Length: (\\d+)").find(head)!!.groupValues[1].toInt()
                val body = ByteArray(n).also { input.readFully(it) }
                seen(head.toString(), body)
                Thread.sleep(delayMs)
                if (reply != null) s.getOutputStream().write(("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n\r\n$reply").toByteArray())
                else Thread.sleep(2000)
            }
        }
        return server
    }

    @Test fun sendsTheKeyTheScoreAndTheClipAndReadsTheVerdict() {
        var head = ""
        var body = ByteArray(0)
        val pcm = ShortArray(40000) { (it % 300 - 150).toShort() }
        bridge("""{"ok": true, "p": 0.731}""") { h, b -> head = h; body = b }.use { s ->
            val v = Wake2.ask("http://127.0.0.1:${s.localPort}/v1/wake2", "k".repeat(40), pcm, 0.5f, 600)!!
            assertTrue(v.ok)
            assertEquals(0.731f, v.score, 1e-6f)
        }
        assertTrue(head.startsWith("POST /v1/wake2 HTTP/1.1\r\n"))
        assertTrue("Authorization: Bearer ${"k".repeat(40)}\r\n" in head)
        assertTrue("X-Wake-Score: 0.500\r\n" in head)
        assertEquals(80000, body.size)
        assertEquals(pcm[1], ((body[2].toInt() and 0xff) or (body[3].toInt() shl 8)).toShort()) // little-endian
    }

    // §12bd: the numbers of a wake or near miss go to /v1/wakelog as JSON, with the key; a 200 is "taken".
    @Test fun logsALineOfNumbers() {
        var head = ""
        var body = ""
        bridge("""{"ok": true}""") { h, b -> head = h; body = String(b) }.use { s ->
            assertTrue(Wake2.log("http://127.0.0.1:${s.localPort}/v1/wakelog", "k", """{"ev":"near","apm":0.5}""", 600))
        }
        assertTrue(head.startsWith("POST /v1/wakelog HTTP/1.1\r\n"))
        assertTrue("Content-Type: application/json\r\n" in head)
        assertEquals("""{"ev":"near","apm":0.5}""", body)
    }

    @Test fun aNoIsANo() {
        bridge("""{"ok": false, "p": 0.02}""").use { s ->
            val v = Wake2.ask("http://127.0.0.1:${s.localPort}/v1/wake2", "k", ShortArray(40000), 0.6f, 600)!!
            assertEquals(false, v.ok)
        }
    }

    @Test fun lateOrMissingIsNullWithinTheDeadline() {
        bridge(null).use { s ->
            val t0 = System.nanoTime()
            assertNull(Wake2.ask("http://127.0.0.1:${s.localPort}/v1/wake2", "k", ShortArray(40000), 0.6f, 300))
            assertTrue((System.nanoTime() - t0) / 1_000_000 < 450)
        }
        val closed = ServerSocket(0).also { it.close() }.localPort
        assertNull(Wake2.ask("http://127.0.0.1:$closed/v1/wake2", "k", ShortArray(40000), 0.6f, 300))
    }
}
