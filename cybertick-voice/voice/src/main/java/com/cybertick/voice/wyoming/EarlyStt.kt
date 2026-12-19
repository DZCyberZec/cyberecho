package com.cybertick.voice.wyoming

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import java.io.Closeable

/**
 * Speech-to-text that starts at the first [pause] instead of at the endpoint: by the time the endpoint
 * confirms the question is over (600 ms of silence) the text is nearly ready, ~0.35 s sooner than
 * transcribing only then (measured 11 nov: STT 0.4-0.5 s). Speech after the pause ([resume]) throws that
 * take away and streams all that was heard on a new connection.
 */
internal class EarlyStt(private val scope: CoroutineScope, private val open: () -> SttStream) : Closeable {
    private val heard = ArrayList<ShortArray>()
    @Volatile private var stt: SttStream? = open()
    private var early: Deferred<String?>? = null

    /** One chunk of the question, as it is spoken. */
    fun audio(chunk: ShortArray) {
        heard += chunk
        if (early == null) stt?.audio(chunk)
    }

    /** Maybe over: transcribe what was said so far. */
    fun pause() {
        val s = stt ?: return
        if (early == null) early = scope.async(Dispatchers.IO) { runCatching { timed("early", s) }.getOrNull() }
    }

    /** Not over after all: all of it again, on a new connection, and on as it is spoken. */
    fun resume() {
        val e = early ?: return
        early = null
        stt?.close()
        e.cancel()
        stt = open().also { it.audio(all()) }
    }

    /** The question's text, once it is over. */
    suspend fun text(): String {
        val e = early ?: return timed("at the end", stt!!) // ended without a pause (the 10 s cap): what was streamed
        e.await()?.let { return it }
        stt?.close() // the early take failed: once more, from the start
        return timed("again", open().also { stt = it; it.audio(all()) })
    }

    private fun timed(what: String, s: SttStream): String {
        val t0 = System.nanoTime()
        try { return s.finish() } finally { val ms = (System.nanoTime() - t0) / 1_000_000; com.cybertick.voice.Diag.log { "stt $what: $ms ms" } }
    }

    private fun all(): ShortArray {
        val out = ShortArray(heard.sumOf { it.size })
        var at = 0
        for (c in heard) { c.copyInto(out, at); at += c.size }
        return out
    }

    override fun close() {
        early?.cancel()
        stt?.close()
    }
}
