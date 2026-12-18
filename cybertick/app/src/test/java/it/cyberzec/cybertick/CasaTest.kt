package it.cyberzec.cybertick

import it.cyberzec.cybertick.ui.ClearAsk
import it.cyberzec.cybertick.ui.Dictation
import it.cyberzec.cybertick.ui.Removed
import it.cyberzec.cybertick.ui.clearedText
import it.cyberzec.cybertick.ui.sentWhen
import it.cyberzec.cybertick.ui.LOCAL
import it.cyberzec.cybertick.ui.addedText
import it.cyberzec.cybertick.ui.sentText
import it.cyberzec.cybertick.ui.ShopItem
import it.cyberzec.cybertick.ui.ShopOp
import it.cyberzec.cybertick.ui.ShoppingStore
import it.cyberzec.cybertick.ui.applyOps
import it.cyberzec.cybertick.ui.cleanName
import it.cyberzec.cybertick.ui.frequent
import it.cyberzec.cybertick.ui.houseAlerts
import it.cyberzec.cybertick.ui.readTodoText
import it.cyberzec.cybertick.ui.sceneTiles
import it.cyberzec.cybertick.ui.repeatTap
import it.cyberzec.cybertick.ui.shoppingList
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException

class CasaTest {
    /** cucina-app's shopping.py in memory: dedupes open names, 404s unknown uids; [down] = unreachable. */
    private class FakeServer {
        var down = false
        val items = mutableListOf(ShopItem("a", "latte"), ShopItem("b", "uova", true))
        val adds = mutableListOf<String>()
        var sent = 0
        private var n = 0
        fun body() = json.encodeToString(mapOf("items" to items))
        fun post(path: String, body: String): String {
            if (down) throw IOException("connect timed out")
            val p = path.removePrefix("api/v1/shopping/").split("/")
            val b = json.parseToJsonElement(body).jsonObject
            when {
                p == listOf("add") -> {
                    val name = b["name"].toString().trim('"')
                    adds += name
                    if (items.none { !it.done && it.name.equals(name, true) }) items += ShopItem("n${n++}", name)
                }
                p == listOf("clear_done") -> items.removeAll { it.done }
                p == listOf("send_telegram") -> { sent++; return """{"ok":true,"count":${items.count { !it.done }}}""" }
                p == listOf("clear_all") -> {
                    val r = items.map { Removed(it.name, it.done) }
                    items.clear()
                    return """{"items":[],"removed":${json.encodeToString(r)}}"""
                }
                p == listOf("restore") -> json.decodeFromString<Map<String, List<Removed>>>(body)["items"]!!.forEach { items += ShopItem("n${n++}", it.name, it.done) }
                p.size == 3 && p[2] == "readd" -> {
                    val add = listOf("pane", "latte").filter { name -> items.none { !it.done && it.name == name } }
                    add.forEach { items += ShopItem("n${n++}", it) }
                    return """{"items":${json.encodeToString(items)},"added":${add.size},"count":2}"""
                }
                items.none { it.uid == p[0] } -> throw IOException("HTTP 404 /api/v1/shopping/${p[0]}")
                p[1] == "done" -> items.replaceAll { if (it.uid == p[0]) it.copy(done = b["done"].toString() == "true") else it }
                p[1] == "remove" -> items.removeAll { it.uid == p[0] }
            }
            return body()
        }
    }

    private fun store(srv: FakeServer, prefs: MutableMap<String, String> = HashMap()) = ShoppingStore(
        srv::post, { if (srv.down) throw IOException("down") else srv.body() }, { prefs[it] }, { k, v -> prefs[k] = v },
        CoroutineScope(Dispatchers.Unconfined), { 1000L }, Dispatchers.Unconfined, {},
        { """{"history":[{"id":"1","ts":1794484800,"items":[{"name":"pane"},{"name":"latte"}]}]}""" },
    )

    @Test fun offlineAddLandsExactlyOnceInOrder() = runBlocking {
        val srv = FakeServer()
        val prefs = HashMap<String, String>()
        val s = store(srv, prefs)
        s.sync()
        assertEquals(listOf("latte", "uova"), s.server.value!!.map { it.name })
        srv.down = true
        assertTrue(s.add("  pane   integrale "))
        s.toggle(s.server.value!!.first { it.uid == "a" }) // latte done, offline
        assertFalse(s.online.value)
        assertEquals(2, s.queue.value.size)
        val view = s.view(s.server.value, s.queue.value, emptySet())
        assertEquals(listOf(ShopItem("a", "latte", true), ShopItem("b", "uova", true), ShopItem(LOCAL + 0, "pane integrale")), view)
        // the app restarts while offline: the queue survives in prefs
        val again = store(srv, prefs)
        assertEquals(2, again.queue.value.size)
        again.sync(); again.sync()
        assertEquals(emptyList<String>(), srv.adds)
        srv.down = false
        again.sync()
        again.sync() // a second replay finds nothing left to send
        assertEquals(listOf("pane integrale"), srv.adds)
        assertTrue(again.queue.value.isEmpty())
        assertEquals(listOf("latte" to true, "uova" to true, "pane integrale" to false), again.server.value!!.map { it.name to it.done })
        assertTrue(again.online.value)
        assertEquals(1000L, again.lastSync.value)
        assertEquals(mapOf("pane integrale" to 1), again.counts.value)
    }

    @Test fun aHeldFrequentIsForgottenOnlyThere() = runBlocking {
        val srv = FakeServer()
        val prefs = HashMap<String, String>()
        val s = store(srv, prefs)
        s.sync()
        s.add("Watte"); s.add("pane"); s.add("pane")
        s.forget("watte") // any case, the stored spelling goes
        assertEquals(mapOf("pane" to 2), s.counts.value)
        assertEquals(mapOf("pane" to 2), store(srv, prefs).counts.value) // and stays gone after a restart
        assertEquals(listOf("latte", "uova", "Watte", "pane"), srv.items.map { it.name }) // the list itself is untouched
        s.add("watte") // added again, it is counted again
        assertEquals(1, s.counts.value["watte"])
    }

    @Test fun refusedWritesAreDroppedAndClearOnlyTakesDone() = runBlocking {
        val srv = FakeServer()
        val s = store(srv)
        s.sync()
        s.remove(ShopItem("gone", "x")) // 404: dropped, the queue moves on
        assertTrue(s.queue.value.isEmpty())
        s.add("pane")
        s.clearDone()
        assertEquals(listOf("latte", "pane"), srv.items.map { it.name })
        assertFalse(s.add("   "))
        assertFalse(s.add("x".repeat(61)))
        // an optimistic row removed before it synced never reaches the server
        srv.down = true
        s.add("burro")
        val local = s.view(s.server.value, s.queue.value, emptySet()).last()
        assertTrue(local.uid.startsWith(LOCAL))
        s.remove(local)
        srv.down = false
        s.sync()
        assertFalse(srv.items.any { it.name == "burro" })
    }

    @Test fun authAndThrottleRefusalsStayQueuedButDefinitiveOnesDrop() = runBlocking {
        for ((code, kept) in listOf(401 to true, 403 to true, 408 to true, 429 to true, 503 to true, 400 to false, 404 to false, 409 to false, 410 to false, 422 to false)) {
            var posts = 0
            val prefs = HashMap<String, String>()
            val s = ShoppingStore({ _, _ -> posts++; throw IOException("HTTP $code /api/v1/shopping/add") }, { "{}" }, { prefs[it] }, { k, v -> prefs[k] = v },
                CoroutineScope(Dispatchers.Unconfined), { 1000L }, Dispatchers.Unconfined, {})
            s.add("pane")
            s.flush()
            assertEquals("HTTP $code", if (kept) 1 else 0, s.queue.value.size)
            assertEquals(kept, prefs.getValue("shopping_queue").contains("pane"))
            assertTrue(posts >= 1)
        }
    }

    @Test fun sceneDoubleTapRunsOnce() {
        val ms = 1_000_000L
        assertTrue(repeatTap("scene.cena" to 0L, "scene.cena", 300 * ms)) // second tap of a double tap
        assertFalse(repeatTap("scene.cena" to 0L, "scene.cena", 1_500 * ms)) // asked again later
        assertFalse(repeatTap("scene.cena" to 0L, "script.film", 300 * ms)) // another scene
        assertFalse(repeatTap(null, "scene.cena", 0))
    }

    @Test fun pureHelpers() {
        val server = listOf(ShopItem("a", "Latte"), ShopItem("b", "uova", true))
        assertEquals(server, applyOps(server, listOf(ShopOp("add", name = "latte")))) // already open
        assertEquals(listOf(ShopItem("a", "Latte")), applyOps(server, listOf(ShopOp("clear"))))
        assertEquals(listOf(ShopItem("b", "uova", true)), applyOps(server, listOf(ShopOp("remove", "a"))))
        assertEquals("api/v1/shopping/a/done", ShopOp("done", "a", done = true).path)
        assertEquals("""{"done":true}""", ShopOp("done", "a", done = true).body)
        assertEquals("""{"name":"pa\"ne"}""", ShopOp("add", name = "pa\"ne").body)
        assertEquals("api/v1/shopping/clear_done", ShopOp("clear").path)
        assertEquals("a b", cleanName("  a \n b ")); assertNull(cleanName(" ")); assertNull(cleanName("x".repeat(61)))
        assertEquals(listOf("latte", "Pane", "uova"), frequent(mapOf("uova" to 1, "Pane" to 3, "latte" to 3)))
        assertEquals(12, frequent((1..20).associate { "i$it" to it }).size)
    }

    @Test fun todoToolsAsTechO5() {
        shoppingList(""); shoppingList("spesa"); shoppingList("lista della spesa"); shoppingList("Shopping list")
        val e = assertThrows(IllegalArgumentException::class.java) { shoppingList("cose da fare") }
        assertEquals("there is no list called \"cose da fare\"; the lists are: spesa", e.message)
        assertEquals("on the spesa list: latte; uova", readTodoText(listOf("latte", "uova")))
        assertEquals("nothing is left on the spesa list", readTodoText(emptyList()))
    }

    // HANDOFF §12u: several things at once by voice, the list sent to Telegram, dictation
    @Test fun spesaByVoiceAndTelegram() = runBlocking {
        val srv = FakeServer()
        val s = store(srv)
        s.sync()
        assertEquals(listOf("pane", "6 uova"), s.addAll(listOf(" pane ", "", "6 uova")))
        assertEquals(listOf("pane", "6 uova"), srv.adds) // flushed (in the background on the device)
        assertEquals(3, s.sendTelegram()) // latte, pane, 6 uova: the queue goes first
        assertEquals(1, srv.sent)
        assertEquals("added 2 items to the spesa list: pane; 6 uova", addedText(listOf("pane", "6 uova")))
        assertEquals("added 1 item to the spesa list: pane", addedText(listOf("pane")))
        assertEquals("sent 3 items of the spesa list to Telegram", sentText(3))
        assertEquals("sent 1 item of the spesa list to Telegram", sentText(1))
        assertEquals("the spesa list is empty, nothing was sent", sentText(0))
    }

    // HANDOFF §12v: the whole list off and back exactly, the last list sent put back, the spoken yes
    @Test fun clearAllUndoAndHistory() = runBlocking {
        val srv = FakeServer()
        val s = store(srv)
        s.sync()
        assertEquals(2, s.clearAll())
        assertTrue(srv.items.isEmpty())
        assertEquals(listOf(Removed("latte"), Removed("uova", true)), s.cleared.value)
        s.undoClear()
        assertEquals(listOf("latte" to false, "uova" to true), srv.items.map { it.name to it.done })
        assertNull(s.cleared.value)
        assertEquals(0, s.clearAll().let { s.clearAll() }) // already empty: nothing to undo
        assertEquals("pane", s.loadHistory().single().items.first().name)
        assertEquals(2 to 2, s.readd("1"))
        assertEquals(0 to 2, s.readd("1")) // already open
        assertEquals("gio 12 nov · 11:40", sentWhen(1794480000, java.time.ZoneId.of("Europe/Rome")))
        assertEquals("cleared 7 items from the spesa list", clearedText(7))
        assertEquals("cleared 1 item from the spesa list", clearedText(1))
    }

    @Test fun clearByVoiceNeedsTheYesRightAfterTheQuestion() {
        var now = 0L
        ClearAsk.clock = { now }
        try {
            assertFalse(ClearAsk.take()) // a confirm out of the blue clears nothing
            assertFalse(ClearAsk.pending)
            ClearAsk.ask()
            assertTrue(ClearAsk.listenAgain()) // the question's turn: listen for the answer
            assertTrue(ClearAsk.pending) // the bridge reads it (ClearAsk.CONTEXT) for the answer's turn
            assertTrue(ClearAsk.take())
            assertFalse(ClearAsk.pending)
            assertFalse(ClearAsk.take()) // once
            ClearAsk.ask(); ClearAsk.listenAgain()
            assertFalse(ClearAsk.listenAgain()) // the answer was «no»: over
            assertFalse(ClearAsk.take())
            ClearAsk.ask(); ClearAsk.listenAgain()
            assertEquals("Ok, la lascio com'è.", ClearAsk.silence())
            assertFalse(ClearAsk.pending) // silence: the next utterance is a command again
            assertFalse(ClearAsk.take())
            ClearAsk.ask(); ClearAsk.listenAgain()
            now += ClearAsk.WINDOW_MS
            assertFalse(ClearAsk.take()) // too late
        } finally {
            ClearAsk.clock = System::currentTimeMillis
        }
    }

    @Test fun dictationRunsUntilEndedOrIdle() {
        var now = 0L
        Dictation.clock = { now }
        try {
            assertFalse(Dictation.on)
            Dictation.added(listOf("pane")) // none on: ignored
            assertNull(Dictation.items.value)
            Dictation.start()
            Dictation.added(listOf("pane", "latte"))
            now += 20_000
            Dictation.added(listOf("uova"))
            now += 20_000
            assertTrue(Dictation.on) // 20 s since the last item
            assertEquals(3, Dictation.end())
            assertFalse(Dictation.on)
            Dictation.start()
            now += Dictation.IDLE_MS
            assertFalse(Dictation.on) // a tap or a failed turn left it on: over by itself
            assertEquals("Ho aggiunto 3 cose alla lista.", Dictation.closing(3))
            assertEquals("Ok, non ho aggiunto niente.", Dictation.closing(0))
        } finally {
            Dictation.clock = System::currentTimeMillis
            Dictation.end()
        }
    }

    @Test fun scenesAndAlertsFromStateAndProfile() {
        val profile = json.parseToJsonElement("""{"scenes":[{"id":"script.tutto_spento","name":"Tutto spento","icon":"power","confirm":true},
            {"id":"scene.cena","name":"Cena","icon":"dinner"}]}""").jsonObject
        val state = json.parseToJsonElement("""{"scenes":[{"id":"script.tutto_spento","name":"Tutto spento","icon":"power","available":true},
            {"id":"scene.cena","name":"Cena","icon":"dinner","available":false}],
            "alerts":[{"id":"binary_sensor.porta_ingresso","text":"Porta d'ingresso aperta","level":"warn","since":1794400000}]}""").jsonObject
        val t = sceneTiles(state, profile)
        assertEquals(listOf(true to true, false to false), t.map { it.confirm to it.available })
        assertEquals(listOf("script.tutto_spento", "scene.cena"), sceneTiles(null, profile).map { it.id }) // before the first state
        assertTrue(sceneTiles(null, null).isEmpty())
        val a = houseAlerts(state).single()
        assertEquals("warn" to 1794400000L, a.level to a.since)
        assertTrue(houseAlerts(null).isEmpty())
    }
}
