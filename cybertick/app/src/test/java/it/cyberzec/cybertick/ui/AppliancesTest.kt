package it.cyberzec.cybertick.ui

import it.cyberzec.cybertick.ApplianceStore
import it.cyberzec.cybertick.ApplianceVoice
import it.cyberzec.cybertick.json
import it.cyberzec.cybertick.nextToSay
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

class AppliancesTest {
    private val rome = ZoneId.of("Europe/Rome")
    private val t0 = Instant.parse("2026-11-13T14:00:00Z").toEpochMilli() // 15:00 in Rome
    private fun state(vararg machines: String, events: String = "[]") = json.parseToJsonElement("""{"appliances":[${machines.joinToString()}],"appliance_events":$events}""").jsonObject
    private fun m(id: String, st: String) = """{"id":"$id","name":"${if (id == "washer") "Lavatrice" else "Asciugatrice"}","state":"$st","program":null,"remaining_min":null,"ends_at":null,"started_at":null,"done_at":null,"duration_min":null,"online":true,"door":null,"problem":null}"""
    private fun mx(id: String, st: String, vararg kv: Pair<String, String>): String {
        val o = json.parseToJsonElement(m(id, st)).jsonObject.toMutableMap()
        kv.forEach { (k, v) -> o[k] = json.parseToJsonElement(v) }
        return JsonObject(o).toString()
    }

    @Test fun runningShowsTimeLeftAndEndTime() {
        val a = appliancesOf(state(mx("washer", "running", "remaining_min" to "72", "ends_at" to "\"2026-11-13T16:12:00+01:00\"", "program" to "\"cotone 40°\""))).single()
        val now = Instant.parse("2026-11-13T14:00:00Z").toEpochMilli() // 15:00 Rome: 72 min to 16:12
        assertEquals("Lavatrice · 1 h 12", applianceTitle(a, now))
        assertEquals("finisce alle 16:12", applianceSub(a, rome))
        assertEquals(listOf(a), shownAppliances(listOf(a), emptyList()))
    }

    @Test fun timeLeftKeepsCountingFromTheEndTimeAndFormatsLikeTheSpec() {
        val a = appliancesOf(state(mx("dryer", "running", "remaining_min" to "72", "ends_at" to "\"2026-11-13T16:12:00+01:00\""))).single()
        assertEquals(72, leftMin(a, t0))
        assertEquals(71, leftMin(a, t0 + 90_000)) // 70 min 30 s left: rounds up
        assertEquals(0, leftMin(a, t0 + 3 * 3_600_000)) // past the end: never negative
        assertEquals("meno di 1 min", fmtLeft(0)); assertEquals("45 min", fmtLeft(45)); assertEquals("2 h", fmtLeft(120)); assertEquals("1 h 05", fmtLeft(65)); assertEquals("1 h 12", fmtLeft(72))
    }

    @Test fun scheduledShowsStartAndEstimatedEnd() { // §12ax: delayed start, 15:00 in Rome
        val a = appliancesOf(state(mx("washer", "scheduled", "starts_at" to "\"2026-11-13T23:00:00+01:00\"", "ends_at" to "\"2026-11-14T01:10:00+01:00\"", "duration_min" to "130"))).single()
        assertEquals("Lavatrice · parte alle 23:00", applianceTitle(a, t0, rome))
        assertEquals("finisce verso le 01:10", applianceSub(a, rome, t0)) // the end never carries the day
        assertEquals(1, shownAppliances(listOf(a), emptyList()).size)
        assertEquals("Lavatrice · parte alle 23:00", applianceTitle(a, t0 + 7 * 3_600_000, rome)) // at 22:00 the start is still today
        val tomorrow = appliancesOf(state(mx("dryer", "scheduled", "starts_at" to "\"2026-11-14T05:01:00+01:00\"", "ends_at" to "\"2026-11-14T07:51:00+01:00\""))).single()
        assertEquals("Asciugatrice · parte domani alle 05:01", applianceTitle(tomorrow, t0, rome))
        assertEquals("finisce verso le 07:51", applianceSub(tomorrow, rome, t0))
        assertEquals(listOf("Lavatrice", "parte alle 23:00", "finisce verso le 01:10"), applianceLines(a, t0, rome, true)) // alone: three short lines
        assertEquals(listOf("Lavatrice", "parte alle 23:00 · fine 01:10"), applianceLines(a, t0, rome, false)) // two machines / the strip
        assertEquals(listOf("Lavatrice · 1 h 12", "finisce alle 16:12"), applianceLines(appliancesOf(state(mx("washer", "running", "remaining_min" to "72", "ends_at" to "\"2026-11-13T16:12:00+01:00\""))).single(), t0, rome, true))
        val broken = appliancesOf(state(mx("washer", "scheduled"))).single() // no starts_at: nothing to promise, not shown
        assertTrue(shownAppliances(listOf(broken), emptyList()).isEmpty())
    }

    @Test fun anUnknownStateAndNewKeysNeverBreakAndAreNotShown() { // what the 3037 does with «scheduled»: nothing; the same code path as any unknown word
        val a = appliancesOf(state(mx("washer", "frobnicating", "starts_at" to "\"2026-11-13T23:00:00+01:00\""), m("dryer", "idle"))).first()
        assertEquals("frobnicating", a.state)
        assertTrue(shownAppliances(listOf(a), emptyList()).isEmpty())
        assertEquals("Lavatrice", applianceTitle(a, t0, rome))
    }

    @Test fun pausedKeepsTheServersMinutesAndSaysSo() {
        val a = appliancesOf(state(mx("washer", "paused", "remaining_min" to "40", "ends_at" to "\"2026-11-13T12:00:00+01:00\""))).single() // the old end time is ignored
        assertEquals("Lavatrice · 40 min", applianceTitle(a, t0))
        assertEquals("in pausa", applianceSub(a, rome))
        assertEquals(1, shownAppliances(listOf(a), emptyList()).size)
    }

    @Test fun doneShowsTheTimeUntilTappedOrIdle() {
        val a = appliancesOf(state(mx("washer", "done", "done_at" to "\"2026-11-13T14:35:00+01:00\"", "duration_min" to "125"))).single()
        assertEquals("Lavatrice finita", applianceTitle(a, t0))
        assertEquals("alle 14:35", applianceSub(a, rome))
        assertEquals(1, shownAppliances(listOf(a), emptyList()).size)
        assertTrue(shownAppliances(listOf(a), listOf(a.key)).isEmpty()) // tapped
        val next = a.copy(doneAt = a.doneAt!! + 86_400_000) // another cycle finished: shown again
        assertEquals(1, shownAppliances(listOf(next), listOf(a.key)).size)
        assertTrue(shownAppliances(appliancesOf(state(mx("washer", "idle"))), emptyList()).isEmpty()) // back to idle: gone
    }

    @Test fun idleOfflineAndMissingKeyShowNothing() {
        assertTrue(shownAppliances(appliancesOf(state(mx("washer", "idle"), mx("dryer", "offline"))), emptyList()).isEmpty())
        assertTrue(appliancesOf(json.parseToJsonElement("""{"alerts":[]}""").jsonObject).isEmpty()) // a profile without "appliances"
        assertTrue(appliancesOf(null).isEmpty())
        assertTrue(applianceEventsOf(null).isEmpty())
    }

    @Test fun aMachineProblemReplacesTheSubline() {
        val a = appliancesOf(state(mx("dryer", "running", "ends_at" to "\"2026-11-13T16:12:00+01:00\"", "problem" to "\"Svuota il serbatoio\""))).single()
        assertEquals("Svuota il serbatoio", applianceSub(a, rome))
    }

    // ------------------------------------------------------------ voice
    private fun ev(id: String, speak: Boolean = true, speech: String = "La lavatrice ha finito.") = """{"id":"$id","appliance":"washer","kind":"done","text":"Lavatrice finita","speech":"$speech","at":"2026-11-13T14:35:00+01:00","speak":$speak}"""
    private class Mem { val m = HashMap<String, String>(); fun store() = ApplianceStore({ m[it] }, { k, v -> m[k] = v }) }

    @Test fun saysEachSpeakableEventOnceAndNeverOneWithSpeakFalse() {
        val mem = Mem(); val said = ArrayList<String>()
        var s = state(events = "[${ev("w-1")},${ev("w-0", speak = false)}]")
        val v = ApplianceVoice(mem.store(), { s }, { true }) { said += it }
        assertTrue(v.step()); assertFalse(v.step()); assertFalse(v.step())
        assertEquals(listOf("La lavatrice ha finito."), said)
        s = state(events = "[${ev("w-1")},${ev("d-2", speech = "L'asciugatrice ha finito.")}]") // a new id is said, the old one is not
        assertTrue(v.step()); assertFalse(v.step())
        assertEquals(listOf("La lavatrice ha finito.", "L'asciugatrice ha finito."), said)
    }

    @Test fun waitsWhileAVoiceTurnOrARingIsGoingOnThenSaysIt() {
        val mem = Mem(); val said = ArrayList<String>(); var free = false
        val v = ApplianceVoice(mem.store(), { state(events = "[${ev("w-1")}]") }, { free }) { said += it }
        repeat(5) { assertFalse(v.step()) }
        assertTrue(said.isEmpty())
        free = true
        assertTrue(v.step()); assertEquals(1, said.size)
    }

    @Test fun spokenIdsSurviveARestart() {
        val mem = Mem(); val said = ArrayList<String>()
        val st = state(events = "[${ev("w-1")}]")
        assertTrue(ApplianceVoice(mem.store(), { st }, { true }) { said += it }.step())
        assertFalse(ApplianceVoice(mem.store(), { st }, { true }) { said += it }.step()) // new process, same prefs
        assertEquals(1, said.size)
    }

    @Test fun dismissedCyclesSurviveARestartAndTheListIsBounded() {
        val mem = Mem(); val s1 = mem.store()
        s1.dismiss("washer@1")
        assertEquals(listOf("washer@1"), mem.store().dismissed.toList())
        repeat(30) { s1.dismiss("k$it") }
        assertEquals(20, mem.store().dismissed.size)
        repeat(130) { s1.markSaid("id$it") }
        assertTrue(mem.store().isSaid("id129")); assertFalse(mem.store().isSaid("id0"))
    }

    @Test fun eventsParseAndIgnoreJunk() {
        val e = applianceEventsOf(state(events = "[${ev("a")},{\"speak\":true},3,${ev("b", speak = false)}]"))
        assertEquals(listOf("a", "b"), e.map { it.id }); assertEquals(listOf(true, false), e.map { it.speak })
        assertNull(nextToSay(e.drop(1), { false }))
    }
}
