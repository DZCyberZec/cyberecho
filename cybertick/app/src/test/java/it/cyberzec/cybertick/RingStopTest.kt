package it.cyberzec.cybertick

import com.cybertick.voice.StopTarget
import org.junit.Assert.*
import org.junit.Test
import java.time.ZoneId

/** «Stop» ends only what rang when the wake word was heard. */
class RingStopTest {
    private var now = 1_000_000_000L
    private val timers = TimerEngine(emptyList(), { now }) {}
    private val alarms = AlarmEngine(emptyList(), { now }, { ZoneId.of("UTC") }) {}
    private fun ringAlarm(): Alarm { // rings within a minute
        val t = java.time.Instant.ofEpochMilli(now).atZone(ZoneId.of("UTC")).plusMinutes(1)
        val id = alarms.set(t.hour, t.minute, Days.ONCE, "").id
        now += 60_000; timers.tick()
        return alarms.tick(300_000)!!.also { assertEquals(id, it.id) }
    }

    @Test fun aMuteThatNeverEndsIsGivenUp() {
        val m = MuteLimit()
        assertEquals("listening", m.hold("listening", 1_000)); assertEquals("reading the words", m.hold("reading the words", 30_999))
        assertNull(m.hold("listening", 31_000)); assertNull(m.hold("listening", 60_000))
        assertNull(m.hold(null, 61_000)); assertEquals("listening", m.hold("listening", 61_250)) // the next turn mutes again
    }

    // A ring stopped while mute (as every «stop» by voice does) must not leave its clock to the next one, minutes later.
    @Test fun theNextRingStartsItsOwnLimit() {
        val r = Ringer(object : android.content.ContextWrapper(null) {})
        assertEquals("listening", r.limit.hold("listening", 1_000))
        r.stop()
        assertEquals("listening", r.limit.hold("listening", 600_000))
    }

    @Test fun anAnswerIsNotCoveredByTheRing() {
        val m = MuteLimit()
        m.hold("listening", 0); assertNull(m.hold("listening", 30_000))
        assertEquals("speaking", m.hold("speaking", 31_000)); assertEquals("speaking", m.hold("speaking", 150_999)) // a clock of its own
        assertNull(m.hold("speaking", 151_000))
    }

    @Test fun theTimerThatRang() {
        val t = timers.start(1_000); val later = timers.start(60_000, "pasta")
        now += 1_000; timers.tick()
        assertTrue(stopRing(alarms, timers, null, listOf(t), StopTarget.Any))
        assertNull(timers.ringing.value); assertEquals(listOf(later), timers.list())
        assertFalse(stopRing(alarms, timers, null, listOf(t), StopTarget.Any)) // again: nothing left, nothing touched
    }

    @Test fun notTheOneThatTookItsPlace() {
        val old = timers.start(1_000); now += 1_000; timers.tick()
        timers.cancel(old.id)
        val new = timers.start(1_000, "altro"); now += 1_000; timers.tick()
        assertFalse(stopRing(alarms, timers, null, listOf(old), StopTarget.Any))
        assertEquals(new, timers.ringing.value)
        timers.extend(new.id, 1_000); now += 1_000; timers.tick() // same id, another ring
        assertFalse(stopRing(alarms, timers, null, listOf(new), StopTarget.Any))
        assertNotNull(timers.ringing.value)
    }

    @Test fun everythingThatRangTogether() {
        val t = timers.start(1_000); val u = timers.start(2_000, "pasta")
        val a = ringAlarm()
        assertTrue(stopRing(alarms, timers, a, listOf(t, u), StopTarget.Any))
        assertNull(alarms.ringing.value); assertNull(timers.ringing.value)
        assertFalse(stopRing(alarms, timers, a, listOf(t, u), StopTarget.Any))
    }

    @Test fun whatBeganAfterTheWakeWordGoesOn() {
        val t = timers.start(1_000)
        val a = ringAlarm() // over the turn opened on [t] alone
        assertTrue(stopRing(alarms, timers, null, listOf(t), StopTarget.Any))
        assertEquals(a, alarms.ringing.value); assertNull(timers.ringing.value)
        val u = timers.start(1_000, "dopo"); now += 1_000; timers.tick() // over the turn opened on [a] alone
        assertTrue(stopRing(alarms, timers, a, emptyList(), StopTarget.Any))
        assertNull(alarms.ringing.value); assertEquals(u, timers.ringing.value)
    }

    @Test fun onlyWhatIsNamed() {
        val t = timers.start(1_000)
        val a = ringAlarm()
        assertTrue(stopRing(alarms, timers, a, listOf(t), StopTarget.Timer))
        assertEquals(a, alarms.ringing.value); assertNull(timers.ringing.value)
        assertFalse(stopRing(alarms, timers, a, emptyList(), StopTarget.Timer)) // «ferma il timer», or a bare «stop» with no wake word, with the alarm alone
        assertEquals(a, alarms.ringing.value)
        assertTrue(stopRing(alarms, timers, a, emptyList(), StopTarget.Alarm))
        val u = timers.start(1_000, "altro"); now += 1_000; timers.tick()
        assertFalse(stopRing(alarms, timers, null, listOf(u), StopTarget.Alarm)) // «ferma la sveglia» with a timer alone
        assertEquals(u, timers.ringing.value)
    }
}
