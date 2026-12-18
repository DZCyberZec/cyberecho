package it.cyberzec.cybertick

import org.junit.Assert.assertEquals
import org.junit.Test
import java.nio.ByteBuffer

class CameraProbeTest {
    @Test fun constantFrameHasNoVariance() {
        val s = CameraProbe.stats(ByteBuffer.wrap(ByteArray(4 * 3) { 200.toByte() }), 4, 3, 4, 1)
        assertEquals(200.0, s.mean, 1e-9); assertEquals(0.0, s.variance, 1e-9)
    }

    @Test fun stridesSkipPaddingAndReadUnsigned() {
        // 2x2 luma 0,255 / 255,0 with a pixel stride of 2 (interleaved byte) and 2 bytes of row padding: padding is 77, never read
        val b = byteArrayOf(0, 77, 255.toByte(), 77, 77, 77, 255.toByte(), 77, 0, 77, 77, 77)
        val s = CameraProbe.stats(ByteBuffer.wrap(b), 2, 2, 6, 2)
        assertEquals(127.5, s.mean, 1e-9); assertEquals(127.5 * 127.5, s.variance, 1e-9)
    }
}
