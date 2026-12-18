package com.cybertick.voice.wyoming

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.contentOrNull
import java.io.BufferedInputStream
import java.io.ByteArrayOutputStream
import java.io.Closeable
import java.io.EOFException
import java.io.IOException
import java.io.InputStream
import java.net.InetSocketAddress
import java.net.Socket

/**
 * Wyoming protocol, as cyberecho-server/voice.py serves it and TECHO5's wyoming.go speaks it:
 * a JSON header line `{type, data_length, payload_length}` (zero lengths left out), then the data
 * JSON, then the raw payload. Data may also arrive inline in the header (`data`), merged under
 * the separate data.
 */
internal class Event(val type: String, val data: JsonObject = EMPTY, val payload: ByteArray = ByteArray(0)) {
    companion object {
        val EMPTY = JsonObject(emptyMap())
    }
}

internal object Wyoming {
    /** Same bound as the device client and the server: a stray length cannot make us allocate more. */
    const val MAX_BODY = 8 shl 20

    val MIC: JsonObject = buildJsonObject { put("rate", 16000); put("width", 2); put("channels", 1) }

    fun encode(type: String, data: JsonObject? = null, payload: ByteArray = ByteArray(0)): ByteArray {
        val body = data?.toString()?.toByteArray() ?: ByteArray(0)
        val header = buildJsonObject {
            put("type", type)
            if (body.isNotEmpty()) put("data_length", body.size)
            if (payload.isNotEmpty()) put("payload_length", payload.size)
        }.toString().toByteArray()
        return ByteArrayOutputStream(header.size + 1 + body.size + payload.size).apply {
            write(header); write('\n'.code); write(body); write(payload)
        }.toByteArray()
    }

    /** The next event, or null at a clean end of stream. */
    fun read(input: InputStream): Event? {
        val line = readLine(input) ?: return null
        val header = try {
            Json.parseToJsonElement(line.toString(Charsets.UTF_8)).jsonObject
        } catch (e: Exception) {
            throw IOException("wyoming: not an event", e)
        }
        val type = header["type"]?.jsonPrimitive?.contentOrNull ?: throw IOException("wyoming: no type")
        val dataLength = header["data_length"]?.jsonPrimitive?.int ?: 0
        val payloadLength = header["payload_length"]?.jsonPrimitive?.int ?: 0
        if (dataLength !in 0..MAX_BODY || payloadLength !in 0..MAX_BODY) throw IOException("wyoming: event too large")
        val data = (header["data"] as? JsonObject).orEmpty().toMutableMap()
        if (dataLength > 0) {
            data += Json.parseToJsonElement(readExactly(input, dataLength).toString(Charsets.UTF_8)).jsonObject
        }
        return Event(type, JsonObject(data), if (payloadLength > 0) readExactly(input, payloadLength) else ByteArray(0))
    }

    private fun readLine(input: InputStream): ByteArray? {
        val buf = ByteArrayOutputStream(128)
        while (true) {
            val b = input.read()
            if (b < 0) {
                if (buf.size() == 0) return null
                throw EOFException("wyoming: header cut off")
            }
            if (b == '\n'.code) return buf.toByteArray()
            if (buf.size() >= MAX_BODY) throw IOException("wyoming: header too long")
            buf.write(b)
        }
    }

    private fun readExactly(input: InputStream, n: Int): ByteArray {
        val out = ByteArray(n)
        var off = 0
        while (off < n) {
            val r = input.read(out, off, n - off)
            if (r < 0) throw EOFException("wyoming: event cut off")
            off += r
        }
        return out
    }
}

/** One TCP connection to a Wyoming server; closing it from another thread aborts a blocked read. */
internal open class WyomingConnection(host: String, port: Int, readTimeoutMs: Int) : Closeable {
    private val socket = Socket().apply {
        tcpNoDelay = true // every audio chunk goes out at once: the server transcribes when we stop
        soTimeout = readTimeoutMs
        connect(InetSocketAddress(host, port), CONNECT_TIMEOUT_MS)
    }
    private val output = socket.getOutputStream()
    private val input = BufferedInputStream(socket.getInputStream())

    fun send(type: String, data: JsonObject? = null, payload: ByteArray = ByteArray(0)) =
        output.write(Wyoming.encode(type, data, payload)) // one write per event, as wyoming.go does

    fun receive(): Event = Wyoming.read(input) ?: throw EOFException("wyoming: server closed")

    override fun close() = socket.close()

    companion object {
        const val CONNECT_TIMEOUT_MS = 3000
    }
}

private fun errorText(e: Event) = e.data["text"]?.jsonPrimitive?.contentOrNull ?: "server error"

/** One utterance streamed to speech-to-text while it is spoken; [finish] waits for the text. */
internal class SttStream(host: String, port: Int, language: String) :
    WyomingConnection(host, port, readTimeoutMs = 15_000) {
    init {
        try {
            send("transcribe", buildJsonObject { put("language", language) })
            send("audio-start", Wyoming.MIC)
        } catch (e: IOException) {
            close()
            throw e
        }
    }

    /** 16-bit mono 16 kHz samples, sent as one audio-chunk. */
    fun audio(pcm: ShortArray, count: Int = pcm.size) = send("audio-chunk", Wyoming.MIC, Pcm.toBytes(pcm, count))

    fun finish(): String {
        try {
            send("audio-stop")
            while (true) {
                val e = receive()
                when (e.type) {
                    "transcript" -> return e.data["text"]?.jsonPrimitive?.contentOrNull.orEmpty().trim()
                    "error" -> throw IOException("stt: " + errorText(e))
                }
            }
        } finally {
            close()
        }
    }
}

/** Text-to-speech, streamed: [onAudio] gets each chunk (16-bit mono at [onStart]'s rate) as it arrives. */
internal class TtsStream(host: String, port: Int) : WyomingConnection(host, port, readTimeoutMs = 25_000) {
    fun synthesize(text: String, voice: String, onStart: (rate: Int) -> Unit, onAudio: (ByteArray) -> Unit): Unit = use {
        send("synthesize", buildJsonObject {
            put("text", text)
            put("voice", buildJsonObject { put("name", voice) })
        })
        var started = false
        while (true) {
            val e = receive()
            when (e.type) {
                "audio-start", "audio-chunk" -> {
                    if (!started) {
                        val width = e.data["width"]?.jsonPrimitive?.int ?: 2
                        val channels = e.data["channels"]?.jsonPrimitive?.int ?: 1
                        if (width != 2 || channels != 1) throw IOException("tts: not 16-bit mono")
                        onStart(e.data["rate"]?.jsonPrimitive?.int ?: 24000)
                        started = true
                    }
                    if (e.payload.isNotEmpty()) onAudio(e.payload)
                }
                "audio-stop" -> return@use
                "error" -> throw IOException("tts: " + errorText(e))
            }
        }
    }
}

internal object Pcm {
    fun toBytes(pcm: ShortArray, count: Int = pcm.size): ByteArray {
        val out = ByteArray(count * 2)
        for (i in 0 until count) {
            val s = pcm[i].toInt()
            out[2 * i] = s.toByte()
            out[2 * i + 1] = (s shr 8).toByte()
        }
        return out
    }

    fun toShorts(bytes: ByteArray, count: Int = bytes.size / 2): ShortArray =
        ShortArray(count) { ((bytes[2 * it].toInt() and 0xff) or (bytes[2 * it + 1].toInt() shl 8)).toShort() }
}
