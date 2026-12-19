package com.cybertick.voice

import org.junit.After
import org.junit.Assert.*
import org.junit.Test
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

class DiagTest {
    private val lines = LinkedBlockingQueue<String>()
    @After fun off() { Diag.on = false }

    @Test fun offItNeitherBuildsNorWrites() {
        Diag.sink = { lines += it }
        Diag.log { error("built while off") }
        assertNull(lines.poll(300, TimeUnit.MILLISECONDS))
    }

    @Test fun onItWritesFromItsOwnThreadInOrderAndAgainAfterOff() {
        var thread = ""
        Diag.sink = { thread = Thread.currentThread().name; lines += it }
        repeat(2) {
            Diag.on = true
            for (i in 1..3) Diag.log { "line $i" }
            for (i in 1..3) assertTrue(lines.poll(3, TimeUnit.SECONDS)!!.endsWith("line $i"))
            assertEquals("cybertick-diag", thread)
            Diag.on = false
        }
    }

    @Test fun theMicLineComesOnceASecond() {
        Diag.sink = { lines += it }
        Diag.on = true
        val m = MicDiag()
        for (i in 0 until 250) m.frame(ShortArray(160) { if (i < 50) 3277 else 33 }, if (i == 10) 0.7f else 0f, 0.1f, 0f, 0f, 1000)
        val first = lines.poll(3, TimeUnit.SECONDS)!!
        assertTrue(first, "floor=-59.9 peak=-20.0" in first && "old apm=0.70 raw=0.10" in first)
        assertTrue("apm=0.00" in lines.poll(3, TimeUnit.SECONDS)!!)
        assertNull(lines.poll(300, TimeUnit.MILLISECONDS))
    }
}
