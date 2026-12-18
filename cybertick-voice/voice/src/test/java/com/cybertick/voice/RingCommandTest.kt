package com.cybertick.voice

import com.cybertick.voice.vad.Endpointer
import org.junit.Assert.*
import org.junit.Test

class RingCommandTest {
    @Test fun explicitOnly() {
        for (s in listOf("Stop!", "Spegni timer", "Spegni il timer.", "STOP TIMER", "Stop, Alexa, stop"))
            assertTrue(s, isTimerStop(s))
        for (s in listOf("", "Alexa", "non fermare il timer", "spegni luce", "ferma tutti i timer", "stop radio"))
            assertFalse(s, isTimerStop(s))
    }

    @Test fun silenceAfterReplay() {
        val e = Endpointer(noSpeechMs = initialWaitMs(false, 608))
        repeat(143) { assertFalse(e.push(0f)) }
        assertTrue(e.push(0f))
        assertFalse(e.timedOut)
    }

    @Test fun shortStopAndLongSpeech() {
        val e = Endpointer(noSpeechMs = initialWaitMs(true, 0))
        repeat(6) { assertFalse(e.push(0.95f)) }
        repeat(18) { assertFalse(e.push(0f)) }
        assertTrue(e.push(0f))
        val long = Endpointer(noSpeechMs = initialWaitMs(false, 0))
        repeat(200) { assertFalse(long.push(0.95f)) }
    }
}
