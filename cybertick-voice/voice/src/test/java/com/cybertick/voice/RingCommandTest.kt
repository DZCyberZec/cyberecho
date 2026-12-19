package com.cybertick.voice

import com.cybertick.voice.vad.Endpointer
import org.junit.Assert.*
import org.junit.Test

class RingCommandTest {
    // The same lists as the bridge's tests/test_stop_repeat.py.
    private val stops = listOf("Alexa stop", "Alex stop", "Alexa Alexa stop", "Alexa spegni timer", "Alexa spegni il timer", "Ferma timer", "Basta",
        "Silenzio", "Stop stop", "Stop!", "Spegni il timer.", "STOP TIMER", "Stop, Alexa, stop", "Alexa, stop. Alexa, stop", "Alexa, stop, stop, stop, stop", "Alessia, stop",
        "spegni la sveglia", "Alexa, ferma la sveglia")
    private val others = listOf("", "Alexa", "Alexa. Alexa", "non Alexa stop", "non dire Alexa stop", "non ho detto Alexa, stop", "non fermare il timer", "Alexa, non spegnere il timer", "stop musica",
        "spegni luce", "ferma la lavatrice", "xa stop")

    @Test fun explicitOnly() {
        for (s in stops) assertTrue(s, isTimerStop(s))
        for (s in others + listOf("ferma tutti i timer", "stop radio", "ferma la musica")) assertFalse(s, isTimerStop(s))
        assertTrue(isTimerStop("poi Alexa, stop")) // the pre-roll's word before the wake word
        for (t in listOf("Non lo so. Alexa, stop", "Alexa, non si ferma. Alexa, stop", "non si ferma. Alexa, stop")) assertTrue(t, isTimerStop(t)) // the "non" of another sentence
        for (t in listOf("Non ho detto Alexa. Stop.", "Boh! Non dire Alexa, stop")) assertFalse(t, isTimerStop(t))
        assertFalse(isTimerStop("non è Alexa, stop"))
        assertFalse(isTimerStop("ho detto non Alexa, stop")) // 3062 read what follows the wake word: «stop», and the timer ended
    }

    @Test fun dispatchWithFakeTimer() {
        var calls = 0
        val stop = { _: StopTarget -> calls++; true }
        assertFalse(dispatchTimerStop("Alexa, stop", true, true, true, true, stop))
        assertFalse(dispatchTimerStop("Alexa, stop", false, false, true, true, stop))
        for (s in others) assertFalse(s, dispatchTimerStop(s, false, true, true, false, stop))
        assertEquals(0, calls)
        assertTrue(dispatchTimerStop("Alexa, stop!", false, true, true, false, stop))
        assertEquals(1, calls)
    }

    // What comes before the wake word in the pre-roll is the talk before it: the TV's «basta!» that woke it is no order.
    @Test fun onlyTheWordsAfterTheWakeWord() {
        fun tail(t: String) = isTimerStop(afterWakeWord(t).orEmpty(), t)
        for (t in listOf("Alexa stop", "poi Alex, basta", "Alexa. Alexa, stop")) assertTrue(t, tail(t))
        for (t in listOf("Basta, Alexa", "Basta!", "Stop. Alexa.", "non dire Alexa, stop", "")) assertFalse(t, tail(t))
        for (t in listOf("Alexa stop", "Stop, Alexa", "poi Alex, basta")) assertTrue(t, saysWake(t))
        for (t in listOf("Basta!", "Stop.", "Alessandro, basta", "")) assertFalse(t, saysWake(t))
    }

    // Without the wake word in the words only these are taken as meant for the ring (the turn's `mayStop`).
    @Test fun whatTheStopIsAbout() {
        for (t in listOf("ferma il timer", "Alexa, spegni timer", "basta timer")) assertEquals(t, StopTarget.Timer, ringTarget(t))
        for (t in listOf("spegni la sveglia", "ferma tutte le sveglie")) assertEquals(t, StopTarget.Alarm, ringTarget(t))
        for (t in listOf("stop", "basta così", "ferma tutto", "ferma timer e sveglia", "svegliati", "ma basta", "basta, lascia perdere")) assertEquals(t, StopTarget.Any, ringTarget(t))
        for (t in listOf("ferma la sveglia ma lascia il timer", "ferma la sveglia ma non il timer", "ferma la sveglia, ma il timer no", "ferma tutto tranne il timer")) assertEquals(t, StopTarget.Alarm, ringTarget(t))
        for (t in listOf("ferma il timer e lascia la sveglia", "spegni tutto ma lascia la sveglia", "ma ferma il timer")) assertEquals(t, StopTarget.Timer, ringTarget(t))
        for (t in listOf("lascia la sveglia e ferma il timer", "lascia il timer", "ferma timer e sveglia ma non la musica")) {
            assertNull(t, ringTarget(t)); assertFalse(t, toolStop(t, true) { true }) // not clear: nothing stops
        }
        var got: StopTarget? = null
        assertTrue(dispatchTimerStop("Alexa, ferma la sveglia", false, true, true, false) { got = it; true })
        assertEquals(StopTarget.Alarm, got)
    }

    // As the turn has them: the whole transcript, with no wake word in it (misheard, or a false wake), and the question alone.
    @Test fun withoutTheWakeWordOnlyAPlainStop() {
        val got = ArrayList<StopTarget>()
        val ring = { t: StopTarget -> got += t; true }
        fun local(question: String, strong: Boolean, whole: String = "Алейпса $question") =
            dispatchTimerStop(question, false, true, saysWake(whole) || saysWake(question), strong, ring)
        val plain = listOf("stop.", "Stop, stop", "stop stop stop stop", "Basta!", "silenzio", "ferma", "fermati", "zitto")
        for (t in plain) assertTrue(t, local(t, strong = true))
        assertEquals(plain.map { StopTarget.Any }, got); got.clear() // «Alexa» misheard ends an alarm too
        for (t in plain) assertTrue(t, local(t, strong = false))
        assertEquals(plain.map { StopTarget.Timer }, got); got.clear() // a weak, maybe false, wake never does
        assertFalse(dispatchTimerStop("basta", false, true, false, false) { it != StopTarget.Timer }) // an alarm alone: it rings on
        for (t in listOf("Alexa, stop. Alexa, stop", "Alexa stop")) assertTrue(t, local(t, strong = false)) // read in the question alone
        assertEquals(listOf(StopTarget.Any, StopTarget.Any), got); got.clear()
        for (strong in listOf(true, false)) {
            for (t in listOf("ferma timer", "ferma il timer", "spegni la sveglia")) assertTrue(t, local(t, strong))
            assertEquals(listOf(StopTarget.Timer, StopTarget.Timer, StopTarget.Alarm), got); got.clear()
            for (t in listOf("basta così", "e poi basta", "basta con questa storia", "ferma la musica", "non fermare il timer", "che ore sono", "")) assertFalse(t, local(t, strong))
        }
        assertFalse(toolStop("basta così", false, ring)); assertFalse(toolStop("ferma tutto", false, ring)) // longer talk, read by the bridge
        assertTrue(toolStop("puoi fermare il timer", false, ring))
        assertEquals(listOf(StopTarget.Timer), got)
    }

    @Test fun aWakeIsStrongOnItsOwn300Ms() {
        val p = WakePeak()
        assertFalse(p.strong); p.frame(true); assertFalse(p.strong) // no wake yet
        p.start(); repeat(29) { p.frame(false) }; p.frame(true); assertTrue(p.strong)
        p.start(); assertFalse(p.strong); repeat(30) { p.frame(false) }; p.frame(true); assertFalse(p.strong)
    }

    // The bridge says "Ok." to whatever begins with «stopped ».
    @Test fun noOkWhileSomethingRings() {
        assertEquals("stopped the ringing and anything playing", stopResult(stopped = true, ringing = false))
        assertNull(stopResult(stopped = false, ringing = false)) // the app's own answer
        for (stopped in listOf(true, false)) assertFalse(stopResult(stopped, ringing = true)!!.startsWith("stopped "))
    }

    @Test fun overARingABargeInHasItsPreRoll() {
        val audio = shortArrayOf(1, 2)
        assertSame(audio, preRollIf(quiet = false, ringing = true) { audio }) // «Alexa stop» while the Echo speaks over the ring
        assertNull(preRollIf(quiet = false, ringing = false) { error("the answer's own words") })
        assertSame(audio, preRollIf(quiet = true, ringing = false) { audio })
    }

    // «Basta così», «ferma tutto»: the bridge answers with the stop tool, which gets what the turn opened on and nothing else.
    @Test fun theModelsStopGetsTheTurnsRing() {
        val got = ArrayList<StopTarget>()
        val ring = { t: StopTarget -> got += t; true }
        assertTrue(toolStop("basta così", true, ring)); assertTrue(toolStop("per favore ferma la sveglia adesso", true, ring))
        assertEquals(listOf(StopTarget.Any, StopTarget.Alarm), got)
        assertFalse(toolStop("ferma la musica", true, ring)); assertFalse(toolStop("non dire Alexa stop", true, ring))
        assertEquals(2, got.size)
        assertFalse(toolStop("ferma tutto", true) { false }) // it rings no more
    }

    @Test fun everySpellingOfTheWakeWordCountsEverywhere() {
        for (w in listOf("Alexa", "Alex", "Alessa", "Alessia", "Alexia", "Aleksa", "Alexi")) {
            assertTrue(w, isWakeWordOnly("$w.")); assertTrue(w, saysWake(w)); assertTrue(w, notTheWake("non $w")); assertEquals(w, "stop", afterWakeWord("$w, stop"))
        }
    }

    @Test fun aRefusedTryThatIsLostWaitsLess() {
        assertEquals(1_000L, wake2Gap(lost = true)); assertEquals(3_000L, wake2Gap(lost = false))
    }

    // The bridge (or ChatGPT) may answer these with the stop tool, which ends the ring too.
    @Test fun whatIsNotAboutTheRingKeepsIt() {
        for (s in listOf("stop musica", "ferma la musica", "Spegni la radio.", "non Alexa stop", "non dire Alexa stop", "non ho detto Alexa, stop", "non fermare il timer", "non devi spegnere il timer")) assertTrue(s, keepsRing(s))
        for (s in stops + listOf("Alexa, non si ferma, basta", "non si spegne, fermalo", "Non lo so. Ferma tutto", "spegni tutto", "basta così", "non voglio più sentirlo, spegnilo")) assertFalse(s, keepsRing(s))
    }

    // Mute while it listens and reads the words; back once they are no stop, with no wait for the answer; mute under the answer.
    @Test fun theRingIsMuteOnlyWhileItMatters() {
        assertNotNull(ringMute(VoiceState.Listening, notAStop = false))
        assertNotNull(ringMute(VoiceState.Thinking, notAStop = false))
        assertNull(ringMute(VoiceState.Thinking, notAStop = true))
        assertNotNull(ringMute(VoiceState.Speaking, notAStop = true))
        assertNull(ringMute(VoiceState.Idle, notAStop = false)) // a wake and silence: the ring is back
        assertNull(ringMute(VoiceState.Error("x"), notAStop = false))
    }

    @Test fun shortStopAndLongSpeech() {
        val e = Endpointer()
        repeat(6) { assertFalse(e.push(0.95f)) }
        repeat(18) { assertFalse(e.push(0f)) }
        assertTrue(e.push(0f))
        val long = Endpointer()
        repeat(200) { assertFalse(long.push(0.95f)) }
    }
}
