package it.cyberzec.cybertick

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RingPulseTest {
    @Test fun theRingHasGapsForTheMicToHearAlexa() {
        assertTrue(ringPulseOn(0)); assertTrue(ringPulseOn(1_399))
        assertFalse(ringPulseOn(1_400)); assertFalse(ringPulseOn(2_999))
        assertTrue(ringPulseOn(3_000)) // the next burst
    }
}
