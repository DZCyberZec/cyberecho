package it.cyberzec.cybertick.ui

import com.cybertick.voice.VoiceState
import it.cyberzec.cybertick.json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.ZoneId

class NotificationsTest {
    private val rome = ZoneId.of("Europe/Rome")
    private val now = Instant.parse("2026-11-13T19:45:00Z").toEpochMilli() // Fri 13 Nov, 20:45 in Rome
    private fun body(vararg items: String) = json.parseToJsonElement("""{"notifications":[${items.joinToString()}],"unread":1}""").jsonObject
    private fun n(id: String, at: String, title: String = "Lavatrice finita", detail: String? = "cotone 40°", read: Boolean = false, type: String = "appliance_done", source: String = "washer") =
        """{"id":"$id","type":"$type","source":"$source","title":"$title","detail":${detail?.let { "\"$it\"" }},"at":"$at","read":$read}"""

    @Test fun lineReadsLikeTheSpec() {
        val x = notificationsOf(body(n("a", "2026-11-13T19:30:00+01:00"))).single()
        assertEquals("Lavatrice finita · cotone 40° · oggi 19:30", notificationLine(x, now, rome))
        assertFalse(x.read)
    }

    @Test fun noDetailLeavesOutTheMiddle() {
        val x = notificationsOf(body(n("a", "2026-11-13T09:05:00+01:00", detail = null))).single()
        assertEquals("Lavatrice finita · oggi 09:05", notificationLine(x, now, rome))
    }

    @Test fun dayLabels() {
        fun ms(s: String) = Instant.parse(s).toEpochMilli()
        assertEquals("oggi 00:10", whenLabel(ms("2026-11-12T23:10:00Z"), now, rome)) // 00:10 on the 13th in Rome
        assertEquals("ieri 22:05", whenLabel(ms("2026-11-12T21:05:00Z"), now, rome))
        assertEquals("lun 9 nov 08:10", whenLabel(ms("2026-11-09T07:10:00Z"), now, rome))
        assertEquals("ven 1 gen 12:00", whenLabel(ms("2027-01-01T11:00:00Z"), ms("2027-01-05T11:00:00Z"), rome))
    }

    @Test fun newestFirstWhateverTheOrderAndBadRowsDropped() {
        val l = notificationsOf(body(n("old", "2026-11-12T08:00:00+01:00"), n("new", "2026-11-13T19:30:00+01:00"), """{"id":"x"}""", """{"title":"no id","at":"2026-11-13T19:30:00+01:00"}""", n("bad", "yesterday")))
        assertEquals(listOf("new", "old"), l.map { it.id })
        assertTrue(notificationsOf(null).isEmpty())
        assertTrue(notificationsOf(JsonObject(emptyMap())).isEmpty())
    }

    @Test fun unreadComesFromTheState() {
        assertEquals(3, unreadOf(json.parseToJsonElement("""{"notifications_unread":3}""").jsonObject))
        assertEquals(0, unreadOf(json.parseToJsonElement("""{"lights":{}}""").jsonObject)) // a profile without Notifiche
        assertEquals(0, unreadOf(null))
    }

    @Test fun readRequestsAndOptimisticMarking() {
        assertEquals("""{"ids":["a","b"]}""", readBody(listOf("a", "b")))
        assertEquals("""{"all":true}""", readBody(null))
        val l = notificationsOf(body(n("a", "2026-11-13T19:30:00+01:00"), n("b", "2026-11-13T18:30:00+01:00")))
        assertEquals(listOf(true, false), markRead(l, listOf("a")).map { it.read })
        assertTrue(markRead(l, null).all { it.read })
    }

    @Test fun problemsGetTheirOwnIcon() {
        val l = notificationsOf(body(n("p", "2026-11-13T19:30:00+01:00", title = "Asciugatrice: serbatoio acqua pieno", detail = null, type = "appliance_problem", source = "dryer")))
        assertEquals("Asciugatrice: serbatoio acqua pieno · oggi 19:30", notificationLine(l.single(), now, rome))
    }

    @Test fun sixTilesKeepSettingsLastAndNotificationsIn() {
        val all = listOf("luci", "telecamere", "ricette", "spesa", "notifications", "impostazioni")
        assertEquals(all, navItems(all))
        assertEquals(all, navItems(listOf("home", "energia", "luci", "telecamere", "ricette", "spesa", "timer", "meteo", "notifications", "impostazioni")))
    }

    // Tap to cancel (HANDOFF §12aw): the panel takes the tap while the voice is active, and between the turns of an open dictation or yes/no.
    @Test fun theVoicePanelTakesTheTapOnlyWhenItShould() {
        listOf(VoiceState.Listening, VoiceState.Thinking, VoiceState.Speaking).forEach { assertTrue("$it", tapStops(it, false)) }
        listOf(VoiceState.Idle, VoiceState.Error("x")).forEach { assertFalse("$it", tapStops(it, false)) } // over: the page gets taps again
        assertTrue(tapStops(VoiceState.Idle, true)) // the gap between two turns of a dictation
        assertTrue(tapStops(VoiceState.Error("x"), true))
    }

    @Test fun aTapDropsAPendingYesNoAndAnOpenDictation() {
        var t = 1_000_000L
        ClearAsk.clock = { t }
        Dictation.clock = { t }
        try {
            ClearAsk.ask()
            assertTrue(ClearAsk.pending)
            ClearAsk.cancel()
            assertFalse(ClearAsk.pending)
            assertFalse(ClearAsk.listenAgain()) // no second listening for the answer
            assertEquals(null, ClearAsk.silence()) // and nothing said
            assertFalse(ClearAsk.take()) // a late «sì» clears nothing
            Dictation.start(); Dictation.added(listOf("latte"))
            assertTrue(Dictation.on)
            assertEquals(1, Dictation.end())
            assertFalse(Dictation.on)
        } finally {
            ClearAsk.clock = System::currentTimeMillis
            Dictation.clock = System::currentTimeMillis
        }
    }
}
