package it.cyberzec.cybertick

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime

class AlarmEngineTest {
    private val rome = ZoneId.of("Europe/Rome")
    private fun at(d: Int, h: Int, m: Int) = ZonedDateTime.of(2026, 11, d, h, m, 0, 0, rome).toInstant().toEpochMilli()

    @Test fun updateReschedulesAndPersists() {
        val now = at(11, 7, 0) // Wednesday
        var saved = emptyList<Alarm>()
        val e = AlarmEngine(emptyList(), { now }, { rome }) { saved = it }
        val a = e.set(7, 30, Days.ONCE, "")
        e.setOn(a.id, false)
        assertTrue(e.update(a.id, 6, 45, Days.WEEKENDS, " Caffè "))
        val u = saved.single()
        assertEquals(listOf(6, 45, Days.WEEKENDS, "Caffè", true), listOf(u.hour, u.minute, u.days, u.label, u.on))
        assertEquals(at(14, 6, 45), u.nextAt) // Saturday, and switched back on
        assertEquals(a.id, e.next()?.id)
        assertFalse(e.update("nope", 6, 0, 0, ""))
    }

    @Test fun ringIsAnnouncedOnceWithTitle() {
        var now = at(11, 6, 30)
        val e = AlarmEngine(emptyList(), { now }, { rome }) {}
        val a = e.set(6, 31, Days.ONCE, "")
        now = at(11, 6, 31)
        val r = e.tick(60_000)
        assertEquals(a.id, newRing(null, r)?.id)
        assertEquals(null, newRing(a.id, e.tick(60_000))) // still the same ring: no second notification
        assertEquals("Sveglia 06:31", ringTitle(r!!))
        assertEquals("Caffè", ringTitle(r.copy(label = "Caffè")))
        e.stop()
        assertEquals(null, newRing(a.id, e.tick(60_000)))
    }

    @Test fun ringSurvivesRestartWithinMax() {
        var now = at(11, 6, 30)
        var ringSaved: RingState? = null
        val e = AlarmEngine(emptyList(), { now }, { rome }, saveRing = { ringSaved = it }) {}
        e.set(6, 31, Days.ONCE, "Sveglia")
        now = at(11, 6, 31); e.tick(300_000)
        assertEquals("Sveglia", ringSaved?.alarm?.label)
        now = at(11, 6, 33) // process restarted 2 min later
        val r = AlarmEngine(emptyList(), { now }, { rome }, ringSaved, 300_000) {}
        assertEquals("Sveglia", r.ringing.value?.label)
        now = at(11, 6, 40) // past the max ring: not restored
        assertEquals(null, AlarmEngine(emptyList(), { now }, { rome }, ringSaved, 300_000) {}.ringing.value)
        e.stop(); assertEquals(null, ringSaved)
    }

    @Test fun missedOnceIsNotMovedToTomorrow() {
        val now = at(11, 12, 0)
        val missed = Alarm("a", 7, 0, Days.ONCE, nextAt = at(11, 7, 0))
        val e = AlarmEngine(listOf(missed), { now }, { rome }) {}
        assertFalse(e.alarms.value.single().on)
        assertEquals(0L, e.alarms.value.single().nextAt)
    }

    @Test fun snoozeIsClamped() {
        var now = at(11, 6, 30)
        val e = AlarmEngine(emptyList(), { now }, { rome }) {}
        e.set(6, 31, Days.ONCE, ""); now = at(11, 6, 31); e.tick(300_000)
        e.snooze(100_000)
        assertEquals(now + 60 * 60_000L, e.next()?.nextAt)
    }

    @Test fun rearmAllFollowsZone() {
        val now = at(11, 5, 0)
        var z = rome
        val e = AlarmEngine(emptyList(), { now }, { z }) {}
        e.set(7, 0, Days.EVERY, "")
        z = ZoneId.of("America/New_York")
        e.rearmAll()
        assertEquals(ZonedDateTime.of(2026, 11, 11, 7, 0, 0, 0, z).toInstant().toEpochMilli().let { if (it > now) it else it + 86_400_000L }, e.next()?.nextAt)
    }

    @Test fun ringNoteOnlyInBackground() {
        val a = Alarm("x", 7, 0, label = "Caffè")
        val t = Timer("t", "", 1000, 0)
        assertEquals(null, ringNote(a, null, true))
        assertEquals("Caffè", ringNote(a, t, false)?.second)
        assertEquals("Timer", ringNote(null, t, false)?.second)
        assertEquals(null, ringNote(null, null, false))
    }
}
