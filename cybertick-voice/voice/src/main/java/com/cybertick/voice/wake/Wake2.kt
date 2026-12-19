package com.cybertick.voice.wake

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.float
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * Second stage of the wake word (§12ar): a near miss's raw clip goes to the bridge's `/v1/wake2` (openWakeWord
 * "alexa" on cyberhub, in the house only) with the same key as the chat requests. A plain socket with TCP_NODELAY,
 * as [com.cybertick.voice.llm.Assistant] does, with one deadline for connect, send and answer.
 */
internal object Wake2 {
    class Verdict(val ok: Boolean, val score: Float)

    /** The bridge's verdict on [pcm] (16 kHz mono), or null when it did not come within [deadlineMs] or was no answer. */
    fun ask(url: String, key: String, pcm: ShortArray, score: Float, deadlineMs: Int): Verdict? {
        val body = java.nio.ByteBuffer.allocate(pcm.size * 2).order(java.nio.ByteOrder.LITTLE_ENDIAN).apply { asShortBuffer().put(pcm) }.array()
        val reply = post(url, key, "application/octet-stream", body, deadlineMs, "X-Wake-Score: ${"%.3f".format(java.util.Locale.ROOT, score)}\r\n") ?: return null
        return try {
            val o = Json.parseToJsonElement(reply).jsonObject
            Verdict(o["ok"]!!.jsonPrimitive.boolean, o["p"]!!.jsonPrimitive.float)
        } catch (e: Exception) { null }
    }

    /** §12bd: one line of numbers about a wake or a near miss for the bridge's log (`/v1/wakelog`); false if it was not taken. */
    fun log(url: String, key: String, json: String, deadlineMs: Int = 2000) = post(url, key, "application/json", json.toByteArray(), deadlineMs) != null

    /** POSTs [body]; the reply's body on a 200 within [deadlineMs] (one deadline for connect, send and answer), else null. */
    private fun post(url: String, key: String, type: String, body: ByteArray, deadlineMs: Int, extra: String = ""): String? {
        val end = System.nanoTime() + deadlineMs * 1_000_000L
        fun left() = ((end - System.nanoTime()) / 1_000_000).toInt().also { if (it <= 0) throw java.net.SocketTimeoutException() }
        val u = java.net.URI(url)
        val head = "POST ${u.rawPath} HTTP/1.1\r\nHost: ${u.host}\r\nContent-Type: $type\r\n" +
            "Authorization: Bearer $key\r\n$extra" +
            "Content-Length: ${body.size}\r\nConnection: close\r\n\r\n"
        return try {
            java.net.Socket().use { s ->
                s.tcpNoDelay = true
                s.connect(java.net.InetSocketAddress(u.host, if (u.port > 0) u.port else 80), left())
                s.soTimeout = left()
                s.getOutputStream().apply { write(head.toByteArray() + body); flush() }
                val input = java.io.BufferedInputStream(s.getInputStream())
                val reply = java.io.ByteArrayOutputStream()
                val buf = ByteArray(512)
                while (true) { // Connection: close, a few hundred bytes
                    s.soTimeout = left()
                    val n = input.read(buf)
                    if (n < 0) break
                    reply.write(buf, 0, n)
                }
                val text = reply.toString("UTF-8")
                val status = text.substringAfter(' ').take(3)
                if (status != "200") com.cybertick.voice.Diag.log { "http $status POST ${u.rawPath} (bridge key)" }
                if (status != "200") null else text.substringAfter("\r\n\r\n")
            }
        } catch (e: Exception) { // timeout, no bridge, a bad reply
            null
        }
    }
}
