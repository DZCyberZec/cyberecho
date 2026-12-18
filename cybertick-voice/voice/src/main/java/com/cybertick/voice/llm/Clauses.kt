package com.cybertick.voice.llm

/**
 * Streamed answer text cut where a speaker pauses, so speech starts on the first clause while the model
 * still writes the rest: after `. ! ? ; :` once a piece has [MIN_SENTENCE] characters, after a comma once
 * it has [MIN_CLAUSE], always followed by a space (so "2.5" stays whole). Text that comes in one go (the
 * bridge's own replies, a non-streaming bridge) stays one piece: the speech server cuts it itself and has
 * already started on it (the bridge's prefetch).
 */
internal class Clauses(private val emit: (String) -> Unit) {
    private val buf = StringBuilder()
    private var parts = 0

    fun add(delta: String) {
        buf.append(delta)
        if (++parts < 2) return
        while (true) {
            val end = boundary() ?: return
            say(buf.substring(0, end))
            buf.delete(0, end)
        }
    }

    /** The answer is complete: whatever is left is the last piece. */
    fun finish() {
        say(buf.toString())
        buf.clear()
    }

    private fun say(piece: String) = piece.trim().takeIf { it.isNotEmpty() }?.let(emit)

    private fun boundary(): Int? {
        for (i in 0 until buf.length - 1) {
            if (!buf[i + 1].isWhitespace()) continue
            val c = buf[i]
            if ((c in ".!?;:" && i + 1 >= MIN_SENTENCE) || (c == ',' && i + 1 >= MIN_CLAUSE)) return i + 1
        }
        return null
    }

    companion object {
        const val MIN_SENTENCE = 12
        const val MIN_CLAUSE = 30
    }
}
