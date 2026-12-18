package it.cyberzec.cybertick

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FleetTest {
    @Test fun crashSummaryHasClassAndLineButNoMessage() {
        val e = try {
            try { error("secret user text: compra il latte") } catch (x: IllegalStateException) { throw RuntimeException("wrap with token abc", x) }
        } catch (x: RuntimeException) { x }
        val s = CrashReporter.summary(e, 0)
        assertTrue(s, s.startsWith("java.lang.IllegalStateException at FleetTest."))
        assertTrue(s, s.contains("FleetTest.kt:"))
        assertFalse(s, s.contains("latte") || s.contains("abc"))
        assertTrue(s, s.endsWith("1970-01-01T00:00:00Z"))
    }

    @Test fun commandsFromServerShape() {
        // commands.py _public(): {id, name, args, expires_in}
        val list = json.decodeFromString<List<RemoteCommands.Cmd>>(
            """[{"id":"a1b2c3d4e5f6","name":"brightness","args":{"pct":40},"expires_in":299},{"id":"x","name":"reboot","args":{},"expires_in":5}]""",
        )
        assertEquals("brightness", list[0].name)
        assertEquals(JsonPrimitive(40), list[0].args["pct"])
        assertTrue(list[1].args.isEmpty())
    }

    @Test fun latestFromServerShape() {
        // server.py app_latest()
        val l = json.decodeFromString<Ota.Latest>("""{"version_code":3,"version_name":"0.3.0","sha256":"ab","url":"/api/v1/app/download"}""")
        assertEquals(3L, l.versionCode); assertEquals("/api/v1/app/download", l.url)
    }

    @Test fun signerFingerprintIsSha256Hex() {
        assertEquals(setOf("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"), Ota.signers(listOf("abc".toByteArray())))
        assertTrue(Ota.signers(null).isEmpty())
    }

    // One bad command (args not an object, no name) must not hold back the good ones in the same reply.
    @Test fun aMalformedCommandFailsAloneNotTheBatch() {
        val list = RemoteCommands.parse(
            """{"commands":[{"id":"bad1","name":"brightness","args":"40"},{"id":"ok1","name":"open","args":{"page":"timer"}},{"name":"x"},{"id":"bad2"}],"ok":true}""",
        )
        assertEquals(listOf("bad1" to "malformed", "ok1" to "open", "bad2" to "malformed"), list.map { it.id to it.name })
        assertTrue(RemoteCommands.parse("""{"ok":true}""").isEmpty()) // a heartbeat reply without commands
    }

    // An ack the server did not take stays on the list (bounded, oldest out) and goes again with the next poll until it is answered.
    @Test fun unackedCommandsAreSentAgainUntilTheServerAnswers() = runBlocking {
        var disk = emptyList<String>()
        val u = Unacked({ disk }, { disk = it }, keep = 3)
        listOf("a", "b", "c", "d").forEach(u::mark)
        assertEquals(listOf("b", "c", "d"), u.ids()) // bounded: "a" fell off
        val sent = ArrayList<String>()
        u.resend(skip = setOf("b")) { sent += it; false } // server away: the first refusal ends the round
        assertEquals(listOf("c"), sent)
        assertEquals(listOf("b", "c", "d"), u.ids())
        sent.clear()
        u.resend(emptySet()) { sent += it; it != "c" } // "b" answered, "c" refused: the round stops there
        assertEquals(listOf("b", "c"), sent)
        assertEquals(listOf("c", "d"), u.ids())
        u.resend(emptySet()) { true }
        assertTrue(u.ids().isEmpty())
        Unit
    }

    // release_owner puts the screen timeout back to what it was before apply(), and never saves our own value as the original.
    @Test fun originalsAreKeptOnceAndRestored() {
        val disk = HashMap<String, String>()
        val o = Originals({ disk[it] }, { k, v -> disk[k] = v })
        o.keep("t", "300000", "2147483647")
        o.keep("t", "2147483647", "2147483647") // the second apply: our own value now
        assertEquals("300000", o.back("t", "60000"))
        assertEquals("60000", o.back("other", "60000")) // never saved: the default
        val old = Originals({ null }, { _, _ -> }).also { it.keep("t", "2147483647", "2147483647") }
        assertEquals("60000", old.back("t", "60000"))
        val d2 = HashMap<String, String>()
        Originals({ d2[it] }, { k, v -> d2[k] = v }).apply { keep("t", "2147483647", "2147483647"); keep("t", "120000", "2147483647") }
        assertEquals("60000", Originals({ d2[it] }, { _, _ -> }).back("t", "60000")) // an older build had set ours: unknown, so the default
    }
}
