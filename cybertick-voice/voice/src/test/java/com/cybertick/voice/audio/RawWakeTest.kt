package com.cybertick.voice.audio

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RawWakeTest {
    private fun tone(amp: Int) = ShortArray(160) { (amp * kotlin.math.sin(it * 0.3)).toInt().toShort() }

    @Test fun boostsAQuietFrameBy12dB() {
        val w = RawWake()
        val x = tone(1000)
        val y = w.feed(x)
        for (i in x.indices) assertEquals(x[i] * 4.0, y[i].toDouble(), 1.0)
    }

    @Test fun limitsALoudWordAndRecoversSlowly() {
        val w = RawWake()
        val loud = w.feed(tone(20000)).maxOf { kotlin.math.abs(it.toInt()) }
        assertTrue("no clipping: $loud", loud in 30000..32000)
        val after = w.feed(tone(1000)).maxOf { kotlin.math.abs(it.toInt()) }
        assertTrue("+1 dB per frame, not back to x4 at once: $after", after < 2000)
        repeat(30) { w.feed(tone(1000)) }
        assertEquals(4000.0, w.feed(tone(1000)).maxOf { kotlin.math.abs(it.toInt()) }.toDouble(), 10.0)
        assertEquals(-4.3, w.wordPeakDb.toDouble(), 0.2) // 20000 within the last second
        assertEquals(-30.3, w.peakDb.toDouble(), 0.2)
    }

    @Test fun noiseFloorIsThe10thPercentileOfAMinute() {
        val w = RawWake()
        repeat(5999) { w.feed(if (it % 2 == 0) tone(10) else tone(3000)) }
        assertNull(w.floorDb())
        repeat(50) { w.feed(tone(3000), measure = false) } // injected: not counted
        assertNull(w.floorDb())
        w.feed(tone(10))
        assertTrue(w.floorDb() in -75..-74) // a 10-amplitude sine truncated to integers: about -74.5 dBFS RMS
        assertNull(w.floorDb())
    }
}
