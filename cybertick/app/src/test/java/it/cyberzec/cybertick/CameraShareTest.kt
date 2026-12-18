package it.cyberzec.cybertick

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Test
import java.nio.ByteBuffer

class CameraShareTest {
    @Test fun nv21TakesStridesAndInterleavesVThenU() {
        // 2x2: Y with 1 byte of row padding (9), U and V 1x1 read from one interleaved buffer (pixel stride 2)
        val y = CameraShare.Plane(ByteBuffer.wrap(byteArrayOf(1, 2, 9, 3, 4, 9)), 3, 1)
        val uv = ByteBuffer.wrap(byteArrayOf(50, 60))
        val out = CameraShare.nv21(2, 2, y, CameraShare.Plane(uv, 2, 2), CameraShare.Plane(ByteBuffer.wrap(byteArrayOf(60, 50)), 2, 2))
        assertArrayEquals(byteArrayOf(1, 2, 3, 4, 60, 50), out)
    }

    @Test fun annexBSplitsOnThreeAndFourByteStartCodes() {
        val b = byteArrayOf(0, 0, 0, 1, 0x67, 1, 2, 0, 0, 1, 0x68, 3, 0, 0, 0, 1, 0x65, 4, 5)
        val n = RtspPublisher.nals(b)
        assertEquals(3, n.size)
        assertArrayEquals(byteArrayOf(0x67, 1, 2), n[0]); assertArrayEquals(byteArrayOf(0x68, 3), n[1]); assertArrayEquals(byteArrayOf(0x65, 4, 5), n[2])
    }

    @Test fun smallNalsAreSinglePacketsAndOnlyTheLastHasTheMarker() {
        val p = RtspPublisher.packets(listOf(byteArrayOf(0x67, 1), byteArrayOf(0x65, 2)), 90_000, 65535, 7)
        assertEquals(2, p.size)
        assertEquals(0x80, p[0][0].toInt() and 0xff); assertEquals(96, p[0][1].toInt() and 0xff); assertEquals(0x80 or 96, p[1][1].toInt() and 0xff)
        assertEquals(0xffff, (p[0][2].toInt() and 0xff) shl 8 or (p[0][3].toInt() and 0xff)); assertEquals(0, p[1][3].toInt()) // seq wraps
        assertEquals(90_000, ByteBuffer.wrap(p[0], 4, 4).int); assertEquals(7, ByteBuffer.wrap(p[0], 8, 4).int)
        assertArrayEquals(byteArrayOf(0x65, 2), p[1].copyOfRange(12, p[1].size))
    }

    @Test fun bigNalBecomesFuAWithStartAndEndBits() {
        val nal = ByteArray(3000) { if (it == 0) 0x65 else (it % 251).toByte() }
        val p = RtspPublisher.packets(listOf(nal), 0, 0, 1)
        assertEquals(3, p.size) // 2999 payload bytes in chunks of 1398
        assertEquals(0x60 or 28, p[0][12].toInt() and 0xff) // NRI of 0x65 (0x60) + type 28
        assertEquals(0x80 or 5, p[0][13].toInt() and 0xff); assertEquals(5, p[1][13].toInt() and 0xff); assertEquals(0x40 or 5, p[2][13].toInt() and 0xff)
        assertEquals(0, p[0][1].toInt() and 0x80); assertEquals(0x80, p[2][1].toInt() and 0x80)
        val rebuilt = byteArrayOf(0x65) + p.flatMap { it.copyOfRange(14, it.size).toList() }
        assertArrayEquals(nal, rebuilt)
    }
}
