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

    @Test fun dispatchWithFakeTimer() {
        var calls = 0
        val stop = { calls++; true }
        assertFalse(dispatchTimerStop("Alexa, stop", true, true, stop))
        assertFalse(dispatchTimerStop("Alexa, stop", false, false, stop))
        assertFalse(dispatchTimerStop("Alexa", false, true, stop))
        assertFalse(dispatchTimerStop("non Alexa stop", false, true, stop))
        assertEquals(0, calls)
        assertTrue(dispatchTimerStop("Alexa, stop!", false, true, stop))
        assertEquals(1, calls)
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
