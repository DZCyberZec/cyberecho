package it.cyberzec.cybertick

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class TimerEngineTest {
    private var now = 1_000_000L
    private var saved: List<Timer> = emptyList()
    private fun engine(initial: List<Timer> = emptyList()) = TimerEngine(initial, { now }) { saved = it }

    @Test fun startListsSoonestFirstAndPersists() {
        val e = engine()
        e.start(600_000, "Sugo"); e.start(60_000, "Uova"); e.start(300_000, " Pasta ")
        assertEquals(listOf("Uova", "Pasta", "Sugo"), e.list().map { it.label })
        assertEquals(e.list(), saved)
        assertNull(e.ringing.value)
    }

    @Test fun doubleTapStartsOneTimer() {
        val e = engine()
        val a = e.start(600_000, "Pasta"); now += 300
        assertEquals(a, e.start(600_000, "Pasta ")) // the second tap of a double tap
        assertEquals(1, e.list().size)
        e.start(600_000, "Riso"); e.start(540_000, "Pasta") // another label or length is another timer
        now += 1_500; e.start(600_000, "Pasta") // asked again later: a second one, on purpose
        assertEquals(4, e.list().size)
    }

    @Test fun cancel() {
        val e = engine()
        val t = e.start(60_000)
        assertTrue(e.cancel(t.id)); assertFalse(e.cancel(t.id))
        assertTrue(e.list().isEmpty() && saved.isEmpty())
    }

    @Test fun ringsAtTheEndUntilStopped() {
        val e = engine()
        val a = e.start(60_000, "A"); e.start(120_000, "B")
        now += 59_999; assertNull(e.tick())
        now += 1; assertEquals(a, e.tick())
        assertEquals(0L, e.list()[0].leftMs(now)) // left is clamped at 0
        e.stopRinging()
        assertNull(e.ringing.value)
        assertEquals(listOf("B"), e.list().map { it.label })
    }

    @Test fun forgottenRingDismissesItself() {
        val e = engine()
        e.start(1_000)
        now += 1_000 + TimerEngine.RING_MAX_MS + 1
        assertNull(e.tick())
        assertTrue(e.list().isEmpty())
    }

    @Test fun restartRestoresRunningAndRecentRingsDropsStale() {
        val running = Timer("r", "Arrosto", 3_600_000, now + 1_000_000)
        val justRang = Timer("j", "Uova", 60_000, now - 60_000)
        val stale = Timer("s", "Vecchio", 60_000, now - TimerEngine.RING_GRACE_MS - 1)
        val e = engine(listOf(running, stale, justRang))
        assertEquals(listOf("j", "r"), e.list().map { it.id })
        assertEquals("j", e.ringing.value?.id) // killed while it should ring: ring now
    }

    @Test fun rejectsSillyDurations() {
        val e = engine()
        assertThrows(IllegalArgumentException::class.java) { e.start(0) }
        assertThrows(IllegalArgumentException::class.java) { e.start(TimerEngine.MAX_MS + 1) }
    }

    @Test fun extendMovesEndAndTotalAndPersists() {
        val e = engine()
        val t = e.start(120_000, "Pasta")
        assertTrue(e.extend(t.id, 300_000))
        assertEquals(420_000L, e.list()[0].leftMs(now)) // +5' on 2:00 is 7:00
        assertEquals(420_000L, e.list()[0].totalMs)
        assertEquals(e.list(), saved)
        // a restart (new engine from what was saved) keeps it
        assertEquals("07:00", it.cyberzec.cybertick.ui.fmtTimer(engine(saved).list()[0].leftMs(now)))
        assertFalse(e.extend("nope", 60_000))
        e.extend(t.id, TimerEngine.MAX_MS)
        assertEquals(TimerEngine.MAX_MS, e.list()[0].leftMs(now)) // capped
    }

    @Test fun extendARingingTimerRestartsFromNow() {
        val e = engine()
        val t = e.start(60_000)
        now += 90_000; e.tick()
        assertEquals(t.id, e.ringing.value?.id)
        e.extend(t.id, 60_000)
        assertNull(e.ringing.value)
        assertEquals(60_000L, e.list()[0].leftMs(now))
    }

    @Test fun rename() {
        val e = engine()
        val t = e.start(60_000, "x")
        assertTrue(e.rename(t.id, "  Uova sode "))
        assertEquals("Uova sode", saved[0].label)
    }

    @Test fun restartUsesConfiguredRingMax() {
        val old = Timer("a", "", 1000, now - 8 * 60_000L)
        assertNull(TimerEngine(listOf(old), { now }) {}.ringing.value) // default 5 min: dismissed
        assertEquals("a", TimerEngine(listOf(old), { now }, 10 * 60_000L) {}.ringing.value?.id)
    }
}
