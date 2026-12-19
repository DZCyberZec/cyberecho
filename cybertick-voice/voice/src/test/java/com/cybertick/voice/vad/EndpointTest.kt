package com.cybertick.voice.vad

import com.cybertick.voice.TestFiles
import com.cybertick.voice.TestFiles.concat
import com.cybertick.voice.TestFiles.noise
import org.junit.AfterClass
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs

/** Endpointing (Silero VAD v5, 0.6 s trailing silence, 10 s cap) on `say -v Alice` recordings. */
class EndpointTest {
    private class Run(val endMs: Int?, val speech: Boolean, val sentMs: Int, val usPerChunk: Double)

    private fun run(audio: ShortArray): Run {
        vad.reset()
        var sent = 0
        val u = Utterance(vad) { sent += it.size }
        val frame = ShortArray(160)
        val t0 = System.nanoTime()
        var chunks = 0
        for (i in 0 until audio.size / 160) {
            audio.copyInto(frame, 0, i * 160, i * 160 + 160)
            chunks = sent / SileroVad.CHUNK
            if (u.push(frame)) return Run((i + 1) * 10, u.speechSeen, sent / 16, (System.nanoTime() - t0) / 1000.0 / (sent / SileroVad.CHUNK))
        }
        return Run(null, u.speechSeen, sent / 16, (System.nanoTime() - t0) / 1000.0 / maxOf(1, chunks))
    }

    /** Where the speech in a `say` clip really ends: the last 10 ms above -50 dBFS. */
    private fun speechEndMs(clip: ShortArray): Int {
        var last = 0
        for (i in 0 until clip.size / 160) if ((0 until 160).maxOf { abs(clip[i * 160 + it].toInt()) } > 100) last = i
        return (last + 1) * 10
    }

    private fun check(name: String) {
        val (clip, rate) = TestFiles.wav("wav/$name.wav")
        assertEquals(16000, rate)
        val lead = 700
        val audio = concat(noise(lead), clip, noise(3000, seed = 2))
        val end = lead + speechEndMs(clip)
        val r = run(audio)
        println("endpoint $name: speech ends ${end} ms, endpoint ${r.endMs} ms (+${r.endMs!! - end} ms), ${"%.0f".format(r.usPerChunk)} µs/32 ms chunk")
        assertTrue(r.speech)
        // 600 ms of silence after the last word, plus the VAD's own hangover of a chunk or few.
        assertTrue("endpoint ${r.endMs} for speech ending at $end", r.endMs - end in 550..1100)
    }

    @Test fun endsAfterAShortQuestion() = check("ore_alice")
    @Test fun endsAfterACommand() = check("timer_alice")
    @Test fun endsAfterASentenceWithPauses() = check("negative_alice")

    @Test fun capsALongQuestionAtTenSeconds() {
        val (clip, _) = TestFiles.wav("wav/long_alice.wav")
        val r = run(concat(noise(300), clip, clip))
        println("endpoint long: ${clip.size / 16} ms clip twice, endpoint ${r.endMs} ms")
        assertTrue("${r.endMs}", r.endMs!! in 10_000..10_040) // 32 ms chunks
    }

    // A pause starts the speech-to-text early; speech after it takes that back; the endpoint is unchanged.
    @Test fun pausesAndResumes() {
        val e = Endpointer(trailingSilenceMs = 600, pauseMs = 200)
        val seen = ArrayList<String>()
        fun feed(p: Float, n: Int) = repeat(n) { val was = e.paused; if (e.push(p)) seen += "end"; if (!was && e.paused) seen += "pause" else if (was && !e.paused) seen += "resume" }
        feed(0f, 10) // silence before speech is no pause
        feed(0.9f, 10)
        feed(0.1f, 7) // 224 ms
        feed(0.9f, 5)
        feed(0.1f, 19) // 608 ms
        assertEquals(listOf("pause", "resume", "pause", "end"), seen)
    }

    @Test fun silenceIsNoQuestion() {
        val r = run(noise(12_000))
        assertTrue("${r.endMs}", r.endMs!! in 10_000..10_040)
        assertFalse(r.speech)
    }

    // A follow-up (dictation, no wake word) gives up after 8 s without speech, but a question started by then runs on.
    @Test fun aFollowUpEndsAfterEightSecondsOfSilence() {
        val e = Endpointer(maxMs = 18_000, noSpeechMs = 8_000)
        assertEquals(250, (1..600).first { e.push(0.1f) }) // 250 chunks of 32 ms = 8 s
        val talk = Endpointer(maxMs = 18_000, noSpeechMs = 8_000)
        repeat(240) { assertFalse(talk.push(0.1f)) }
        repeat(30) { assertFalse(talk.push(0.9f)) } // speech from 7.7 s to 8.6 s
        assertEquals(19, (1..100).first { talk.push(0.1f) }) // then the usual 600 ms of silence
    }

    // §12bd: a turn that opens on the end of "Alexa" and then waits for the question must not end on that tail's silence.
    // 800 ms: a second-stage turn (kept frames + 300 ms); the VAD itself holds a 200 ms word for ~550 ms.
    @Test fun theWordsTailAtTheStartIsNoQuestion() {
        val (clip, _) = TestFiles.wav("wav/timer_alice.wav")
        val start = (0 until clip.size / 160).first { i -> (0 until 160).maxOf { abs(clip[i * 160 + it].toInt()) } > 1000 } * 160
        val tail = clip.copyOfRange(start, start + 16000 * 20 / 100) // 200 ms of a word
        fun utter(tailMs: Int, audio: ShortArray): Pair<Utterance, Int?> {
            vad.reset()
            val u = Utterance(vad, tailMs = tailMs) {}
            for (i in 0 until audio.size / 160) if (u.push(audio.copyOfRange(i * 160, i * 160 + 160))) return u to (i + 1) * 10
            return u to null
        }
        val waits = concat(tail, noise(1500))
        val (before, endBefore) = utter(0, waits)
        assertTrue(before.speechSeen) // what 3039 did: the tail is speech, its silence ends the turn
        assertTrue("$endBefore", endBefore!! < 1200)
        val (after, endAfter) = utter(800, waits)
        assertFalse(after.speechSeen) // still waiting for the question (the tail held, giro 2)
        assertEquals(null, endAfter)
        assertFalse(after.tailHeard)
        // the question after the wait is heard as usual, the tail dropped
        val (q, endQ) = utter(800, concat(tail, noise(800), clip, noise(1500)))
        assertTrue("${q.tailDroppedMs}", q.tailDroppedMs in 200..800)
        assertFalse(q.tailHeard)
        assertTrue(q.speechSeen)
        assertTrue("${q.speechMs}", q.speechMs >= 800)
        assertTrue("$endQ", endQ!! > 800 + clip.size / 16)
        // said in one breath with the word, nothing is dropped
        val (one, _) = utter(800, concat(clip, noise(1500)))
        assertEquals(0, one.tailDroppedMs)
        assertTrue(one.speechSeen)
    }

    // §12bh: the tail the VAD drops still reaches the pre-roll's STT, in order: what it hears is the audio as said, no hole
    // where «-xa» was (with a hole, «Ale» + the question is no wake word for the text rule); the plain STT still gets no tail.
    @Test fun theDroppedTailStillReachesThePreRollsStt() {
        val (clip, _) = TestFiles.wav("wav/timer_alice.wav")
        val start = (0 until clip.size / 160).first { i -> (0 until 160).maxOf { abs(clip[i * 160 + it].toInt()) } > 1000 } * 160
        val tail = clip.copyOfRange(start, start + 16000 * 20 / 100)
        for (audio in listOf(concat(tail, noise(800), clip, noise(1500)), concat(tail, noise(3000)), concat(clip, noise(1500)))) {
            vad.reset()
            val all = ArrayList<ShortArray>()
            var plain = 0
            val u = Utterance(vad, tailMs = 800, dropped = { all += it }) { all += it; plain += it.size }
            for (i in 0 until audio.size / 160) if (u.push(audio.copyOfRange(i * 160, i * 160 + 160))) break
            val heard = all.fold(ShortArray(0)) { a, c -> a + c }
            assertTrue(heard.contentEquals(audio.copyOfRange(0, heard.size))) // from the first sample, nothing skipped or reordered
            assertEquals(u.tailDroppedMs * 16, heard.size - plain) // the plain STT: all of it but the dropped tail
        }
    }

    // Giro 2: a short command said with the word and no pause («Alexa stop», after a second-stage yes) is not lost with the tail:
    // nothing follows it, so after the hold it is heard; a 1 s one («mostra il retro») is no tail under the 640 ms cap at all.
    @Test fun aShortCommandSaidWithTheWordIsHeardAfterTheHold() {
        fun trimmed(name: String): ShortArray {
            val (c, _) = TestFiles.wav("wav/$name.wav")
            val from = (0 until c.size / 160).first { i -> (0 until 160).maxOf { abs(c[i * 160 + it].toInt()) } > 1000 } * 160
            return c.copyOfRange(from, c.size)
        }
        val word = trimmed("timer_alice").copyOfRange(0, 16000 * 20 / 100) // 200 ms of a word: the tail of «Alexa»
        fun utter(tailMs: Int, audio: ShortArray, replayMs: Int = 0): Pair<Utterance, Int?> {
            vad.reset()
            var sent = 0
            val u = Utterance(vad, tailMs = tailMs, replayMs = replayMs) { sent += it.size }
            for (i in 0 until audio.size / 160) if (u.push(audio.copyOfRange(i * 160, i * 160 + 160))) return u to (i + 1) * 10
            return u to null
        }
        // say's «stop» and «mostra il retro» with the tail run 0.7 s and 1.3 s for the VAD: under the cap, heard at once as before
        // giro 1; under giro 1's window after a Parakeet yes (up to ~1.25 s; here 2 s) they were dropped whole, now held and heard.
        for (name in listOf("stop_alice", "retro_alice")) {
            val cmd = trimmed(name)
            val run = (word.size + cmd.size) / 16
            val (now, endNow) = utter(640, concat(word, cmd, noise(4000)))
            assertTrue(name, now.speechSeen); assertFalse(name, now.tailHeard); assertEquals(name, 0, now.tailDroppedMs)
            assertTrue("$name $endNow", endNow!! < run + 1100)
            val (late, endLate) = utter(2000, concat(word, cmd, noise(4000)))
            println("tail+$name: at 640 ms end $endNow ms; at 2000 ms heard ${late.tailHeard}, speech ${late.speechMs} ms, end $endLate ms")
            assertTrue(name, late.tailHeard && late.speechSeen) // not lost
            assertTrue("$name $endLate", endLate!! < run + 2500 + 1100) // only late
        }
        // the hold counts after the frames replayed from the second stage, not from the run's end (giro 3)
        val cmd = trimmed("stop_alice")
        val (rep, endRep) = utter(2000, concat(word, cmd, noise(6000)), replayMs = 1500)
        assertTrue(rep.tailHeard)
        assertTrue("$endRep", endRep!! >= 1500 + 2500 - 40) // without the replay: 3270 ms (above)
        // giro 3: «Alexa» then nothing: a run that short is only the tail, dropped, and the usual 10 s wait goes on (giro 2 ended at 2.5 s)
        val (w, endW) = utter(640, concat(word, noise(12_000)))
        assertFalse(w.tailHeard); assertFalse(w.speechSeen)
        assertTrue("${w.tailDroppedMs}", w.tailDroppedMs > 0)
        assertTrue("$endW", endW!! in 10_000..11_000)
    }

    // Giro 3 (tester): the turn may open on a chunk or few of silence before the tail (real leads 32-96 ms), and the user may
    // wait long after the earcon: the tail is still dropped and the question still heard, whatever the lead and the wait.
    @Test fun theTailIsDroppedAfterALeadAndTheQuestionHeardAfterAnyWait() {
        val (clip, _) = TestFiles.wav("wav/ore_alice.wav")
        val from = (0 until clip.size / 160).first { i -> (0 until 160).maxOf { abs(clip[i * 160 + it].toInt()) } > 1000 } * 160
        val word = TestFiles.wav("wav/timer_alice.wav").first.let { c ->
            val f = (0 until c.size / 160).first { i -> (0 until 160).maxOf { abs(c[i * 160 + it].toInt()) } > 1000 } * 160
            c.copyOfRange(f, f + 16000 * 20 / 100) // 200 ms of a word
        }
        val question = clip.copyOfRange(from, clip.size)
        for (lead in listOf(0, 32, 64, 96, 160)) for (wait in listOf(1500, 2400, 2600, 3000, 4000, 6000)) {
            vad.reset()
            val u = Utterance(vad, tailMs = 640) {}
            val audio = concat(ShortArray(lead * 16), word, noise(wait, seed = 3), question, noise(1500, seed = 4))
            val end = (0 until audio.size / 160).firstOrNull { i -> u.push(audio.copyOfRange(i * 160, i * 160 + 160)) }?.let { (it + 1) * 10 }
            val at = "lead $lead wait $wait: dropped ${u.tailDroppedMs} heard ${u.tailHeard} speech ${u.speechMs} end $end"
            println(at)
            assertTrue(at, u.tailDroppedMs > 0 && !u.tailHeard)
            assertTrue(at, u.speechMs >= question.size / 16 * 6 / 10) // the question, not the tail
            assertTrue(at, end != null && end > lead + 200 + wait + question.size / 16)
        }
    }

    // §12be: the earcon comes back through the AEC 0.4-0.7 s after it starts as a short run of "speech" (16-22 nov: 4 of 14
    // real wakes ended on it). Here 200 ms of a word at 450 ms stands for it: with no earcon it ends the turn 600 ms on, as
    // in 3042; with one, the question said 1.5-4 s later is heard, and with nothing after it the turn ends at 10 s.
    @Test fun theEarconsEchoDoesNotEndTheTurn() {
        val (clip, _) = TestFiles.wav("wav/ore_alice.wav")
        val from = (0 until clip.size / 160).first { i -> (0 until 160).maxOf { abs(clip[i * 160 + it].toInt()) } > 1000 } * 160
        val question = clip.copyOfRange(from, clip.size)
        val blip = TestFiles.wav("wav/timer_alice.wav").first.let { c ->
            val f = (0 until c.size / 160).first { i -> (0 until 160).maxOf { abs(c[i * 160 + it].toInt()) } > 1000 } * 160
            c.copyOfRange(f, f + 16000 * 20 / 100).let { b -> ShortArray(b.size) { (b[it] * 0.05).toInt().toShort() } } // an echo is faint (11 dic: the loud one is a voice)
        }
        fun utter(earconAt: Int, audio: ShortArray): Pair<Utterance, Int?> {
            vad.reset()
            val u = Utterance(vad, tailMs = 300, earconAtMs = earconAt) {}
            return u to (0 until audio.size / 160).firstOrNull { i -> u.push(audio.copyOfRange(i * 160, i * 160 + 160)) }?.let { (it + 1) * 10 }
        }
        for (wait in listOf(1500, 3000, 4000)) {
            val audio = concat(noise(450, seed = 2), blip, noise(wait, seed = 3), question, noise(1500, seed = 4))
            val (old, oldEnd) = utter(-1, audio)
            assertTrue("no earcon, wait $wait: end $oldEnd", oldEnd != null && oldEnd < 450 + 200 + 1000 && old.speechMs < 608)
            val (u, end) = utter(0, audio)
            println("earcon, wait $wait: end $end speech ${u.speechMs}")
            assertTrue("earcon, wait $wait: end $end", end != null && end > 650 + wait + question.size / 16)
            assertTrue(u.speechMs >= question.size / 16 * 6 / 10 && !u.earconHeard)
        }
        val (u, end) = utter(0, concat(noise(450, seed = 2), blip, noise(11000, seed = 3)))
        assertTrue("nothing after it: end $end", u.earconHeard && !u.speechSeen && end != null && end in 4000..5500)  // 11 dic: was 10 s of waiting
    }

    // 3063 review: with a hum after the earcon's echo the run never turned silent; it is still the echo, and the question after it is heard.
    @Test fun aHumAfterTheEarconsEchoKeepsTheTurnOpen() {
        val e = Endpointer()
        repeat(8) { e.push(0.9f) }
        while (!e.push(0.42f)) { }
        assertEquals(Endpointer.End.Unsure, e.ended)
        assertTrue(e.speechMs >= 1200) // what the old measure saw
        assertEquals(8 * 32, e.speechTo - e.speechFrom) // what it lasted, under the earcon's 608 ms
    }

    // 11 dic: "Alexa, timer" said at once: a loud short run in the earcon's window is the command, not the echo: the turn ends on it.
    @Test
    fun aLoudShortRunInTheEarconWindowIsTheCommand() {
        val c = TestFiles.wav("wav/timer_alice.wav").first
        val f = (0 until c.size / 160).first { i -> (0 until 160).maxOf { abs(c[i * 160 + it].toInt()) } > 1000 } * 160
        val word = c.copyOfRange(f, f + 16000 * 20 / 100)
        val audio = concat(noise(450, seed = 2), word, noise(11000, seed = 3))
        vad.reset()
        val u = Utterance(vad, tailMs = 300, earconAtMs = 0) {}
        val end = (0 until audio.size / 160).firstOrNull { i -> u.push(audio.copyOfRange(i * 160, i * 160 + 160)) }?.let { (it + 1) * 10 }
        assertTrue("end $end", end != null && end < 2000 && u.speechSeen && !u.earconHeard)
    }

    private fun endMs(e: Endpointer, vararg runs: Pair<Float, Int>): Int { // runs of (probability, chunks), the last one repeated
        var ms = 0
        for ((p, n) in runs.toList() + (runs.last().first to 1000)) repeat(n) { ms += 32; if (e.push(p)) return ms }
        error("never over")
    }

    // 3063: after a word the room's hum at 0.35-0.5 neither counted as silence nor as speech: the turn ran to its 10 s.
    @Test fun aHumBetweenTheThresholdsEndsTheTurn() {
        val dip = Endpointer()
        assertEquals((10 + 1 + 18) * 32, endMs(dip, 0.9f to 10, 0.2f to 1, 0.42f to 18)) // silence begun: 600 ms, whatever the hum (3062: 10 s)
        assertEquals(Endpointer.End.Silence, dip.ended)
        val hum = Endpointer()
        assertEquals((10 + 38) * 32, endMs(hum, 0.9f to 10, 0.42f to 1)) // never silent: 1.2 s without a sure chunk (3062: 10 s)
        assertEquals(Endpointer.End.Unsure, hum.ended)
        // real speech goes on: the longest run without a sure chunk measured in it is 512 ms
        val talk = Endpointer()
        repeat(8) { repeat(10) { assertFalse(talk.push(0.9f)) }; repeat(3) { assertFalse(talk.push(0.42f)) }; repeat(13) { assertFalse(talk.push(0.3f)) } }
        assertEquals(0, talk.speechFrom); assertEquals((7 * 26 + 10) * 32, talk.speechTo)
        assertEquals(Endpointer.End.NoSpeech, Endpointer(noSpeechMs = 6000).also { assertEquals(6016, endMs(it, 0.42f to 1)) }.ended)
    }

    // 3063: over a ring «Alexa», a pause, «stop»: 3062 began a 3.5 s wait at the dropped tail, so a longer pause lost the command.
    @Test fun overARingThePauseAfterTheWakeWordMayLast5Seconds() {
        fun trimmed(name: String) = TestFiles.wav("wav/$name.wav").first.let { c ->
            c.copyOfRange((0 until c.size / 160).first { i -> (0 until 160).maxOf { abs(c[i * 160 + it].toInt()) } > 1000 } * 160, c.size) }
        val word = trimmed("timer_alice").copyOfRange(0, 16000 * 20 / 100)
        for (forgets in listOf(true, false)) for (wait in listOf(300, 600, 1200, 2000, 3000, 4000, 5000)) {
            vad.reset()
            val ends = if (forgets) Endpointer() else Endpointer(noSpeechMs = 6000)
            val u = Utterance(vad, ends, tailMs = 640, dropped = { if (forgets && ends.elapsedMs == 0) ends.forget() }) {}
            val audio = concat(word, noise(wait, seed = 3), trimmed("stop_alice"), noise(7000, seed = 4))
            (0 until audio.size / 160).first { i -> u.push(audio.copyOfRange(i * 160, i * 160 + 160)) }
            assertEquals("3062 $forgets, pause $wait", !forgets || wait < 3500, u.speechSeen)
        }
    }

    // §12bd: how much speech, how much of it sure and in how many pieces, for the "Non ho capito" check.
    @Test fun countsSpeechSureSpeechAndSegments() {
        val e = Endpointer()
        repeat(10) { e.push(0.1f) }
        repeat(20) { e.push(0.95f) } // 640 ms sure
        repeat(5) { e.push(0.4f) } // still speech (hysteresis), not sure
        repeat(5) { e.push(0.1f) } // 160 ms gap: the same piece
        repeat(10) { e.push(0.6f) }
        repeat(12) { e.push(0.1f) } // 384 ms gap: a new piece
        repeat(3) { e.push(0.7f) }
        assertEquals((20 + 5 + 10 + 3) * 32, e.speechMs)
        assertEquals(20 * 32, e.sureMs)
        assertEquals(2, e.segments)
    }

    companion object {
        private val vad = SileroVad(TestFiles.asset("silero_vad.onnx"))
        @JvmStatic @AfterClass fun close() = vad.close()
    }
}
