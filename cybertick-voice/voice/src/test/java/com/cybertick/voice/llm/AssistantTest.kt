package com.cybertick.voice.llm

import com.cybertick.voice.DeviceTools
import com.cybertick.voice.Route
import com.cybertick.voice.routeOf
import com.cybertick.voice.then
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime

class AssistantTest {
    private val server = MockWebServer().apply { start() }
    private var now = 0L
    private val ran = ArrayList<Pair<String, String>>()
    private val tools = DeviceTools { name, args ->
        ran += name to args
        if (name == "set_volume") error("speaker busy")
        "started a 5 minutes timer with no label"
    }
    private val assistant = Assistant(server.url("/v1/chat/completions").toString(), "s3cret", tools, place = "Milano",
        now = { ZonedDateTime.of(2026, 11, 11, 18, 5, 0, 0, ZoneId.of("Europe/Rome")) }, clockMs = { now })

    @After fun stop() = server.shutdown()

    private fun reply(message: String) = MockResponse().setHeader("Content-Type", "application/json")
        .setBody("""{"id":"x","object":"chat.completion","choices":[{"index":0,"message":$message,"finish_reason":"stop"}]}""")

    private fun request(): JsonObject {
        val r = server.takeRequest()
        assertEquals("Bearer s3cret", r.getHeader("Authorization"))
        assertEquals("/v1/chat/completions", r.path)
        return Json.parseToJsonElement(r.body.readUtf8()).jsonObject
    }

    private val JsonObject.messages get() = this["messages"]!!.jsonArray.map { it.jsonObject }
    private val JsonObject.role get() = this["role"]!!.jsonPrimitive.content

    // The bridge's local fast path: a tool call with empty content, then its spoken confirmation.
    @Test fun runsToolCallsAndSendsTheResultsBack() = runBlocking {
        server.enqueue(reply("""{"role":"assistant","content":"","tool_calls":[{"id":"call_1","type":"function",
            "function":{"name":"start_timer","arguments":"{\"seconds\": 300}"}}]}"""))
        server.enqueue(reply("""{"role":"assistant","content":"Timer di 5 minuti avviato."}"""))

        assertEquals("Timer di 5 minuti avviato.", assistant.think("metti un timer di cinque minuti"))
        assertEquals(listOf("start_timer" to "{\"seconds\": 300}"), ran)

        val first = request()
        assertEquals(listOf("system", "user"), first.messages.map { it.role })
        val system = first.messages[0]["content"]!!.jsonPrimitive.content
        assertTrue(system, "Wednesday, November 11, 2026, 6:05 PM" in system && "Thursday November 12" in system && "This device is in Milano." in system)
        val names = first["tools"]!!.jsonArray.map { it.jsonObject["function"]!!.jsonObject["name"]!!.jsonPrimitive.content }
        assertEquals(listOf("start_timer", "list_timers", "cancel_timers", "set_alarm", "list_alarms", "delete_alarm",
            "stop", "set_volume", "weather"), names)

        val second = request().messages
        assertEquals(listOf("system", "user", "assistant", "tool"), second.map { it.role })
        assertEquals("", second[2]["content"]!!.jsonPrimitive.content) // the bridge wants a string, never null
        assertEquals("call_1", second[3]["tool_call_id"]!!.jsonPrimitive.content)
        assertEquals("start_timer", second[3]["name"]!!.jsonPrimitive.content)
        assertEquals("started a 5 minutes timer with no label", second[3]["content"]!!.jsonPrimitive.content)
    }

    @Test fun sendsExtraSpecsAfterTheBuiltIns() = runBlocking {
        val extra = object : DeviceTools {
            override suspend fun run(name: String, arguments: String) = "ok"
            override val extraSpecs = listOf(com.cybertick.voice.toolSpec("add_to_list", "Add an item.",
                mapOf("item" to kotlinx.serialization.json.buildJsonObject { put("type", kotlinx.serialization.json.JsonPrimitive("string")) }), "item"))
        }
        server.enqueue(reply("""{"role":"assistant","content":"Fatto."}"""))
        Assistant(server.url("/v1/chat/completions").toString(), "s3cret", extra).think("aggiungi il latte")
        val tools = request()["tools"]!!.jsonArray.map { it.jsonObject["function"]!!.jsonObject }
        assertEquals("add_to_list", tools.last()["name"]!!.jsonPrimitive.content)
        assertEquals(10, tools.size)
        assertEquals("item", tools.last()["parameters"]!!.jsonObject["required"]!!.jsonArray[0].jsonPrimitive.content)
    }

    @Test fun theDevicesContextGoesIntoTheSystemPrompt() = runBlocking {
        var context = "Dettatura della spesa in corso."
        val dictating = object : DeviceTools {
            override suspend fun run(name: String, arguments: String) = "ok"
            override val context get() = context
        }
        val a = Assistant(server.url("/v1/chat/completions").toString(), "s3cret", dictating)
        server.enqueue(reply("""{"role":"assistant","content":"Pane."}"""))
        a.think("pane")
        assertTrue(request().messages[0]["content"]!!.jsonPrimitive.content.endsWith(" Dettatura della spesa in corso."))
        context = ""
        server.enqueue(reply("""{"role":"assistant","content":"Ok."}"""))
        a.think("basta")
        assertTrue("Dettatura" !in request().messages[0]["content"]!!.jsonPrimitive.content)
    }

    @Test fun toolErrorsGoToTheModel() = runBlocking {
        server.enqueue(reply("""{"role":"assistant","content":"","tool_calls":[{"id":"c","type":"function",
            "function":{"name":"set_volume","arguments":"{\"level\":5}"}}]}"""))
        server.enqueue(reply("""{"role":"assistant","content":"Non riesco a cambiare il volume."}"""))
        assistant.think("volume cinque")
        request()
        assertEquals("error: speaker busy", request().messages.last()["content"]!!.jsonPrimitive.content)
    }

    // The pipeline's `stop` finds there what the turn opened on («basta così» over a ring), whichever thread the request ran on.
    @Test fun theStopToolSeesItsTurnsRing() = runBlocking {
        server.enqueue(reply("""{"role":"assistant","content":"","tool_calls":[{"id":"c","type":"function","function":{"name":"stop","arguments":"{}"}}]}"""))
        server.enqueue(reply("""{"role":"assistant","content":"Fatto."}"""))
        val stopped = ArrayList<com.cybertick.voice.StopTarget>()
        val a = Assistant(server.url("/v1/chat/completions").toString(), "s3cret", { name, _ ->
            val turn = kotlin.coroutines.coroutineContext[com.cybertick.voice.TurnRing]!!
            "$name ${com.cybertick.voice.toolStop(turn.text, turn.called, turn.stop)}"
        })
        kotlinx.coroutines.withContext(com.cybertick.voice.TurnRing("basta così", true) { stopped += it; true }) { a.think("basta così") }
        request()
        assertEquals("stop true", request().messages.last()["content"]!!.jsonPrimitive.content)
        assertEquals(listOf(com.cybertick.voice.StopTarget.Any), stopped)
    }

    @Test fun keepsFiveMinutesOfHistory() = runBlocking {
        repeat(3) { server.enqueue(reply("""{"role":"assistant","content":"ok $it"}""")) }
        assistant.think("uno")
        now += 4 * 60_000
        assistant.think("due")
        now += 5 * 60_000 + 1
        assistant.think("tre")
        assertEquals(2, request().messages.size)
        assertEquals(listOf("system", "user", "assistant", "user"), request().messages.map { it.role })
        assertEquals(2, request().messages.size) // more than five minutes later: a new conversation
    }

    @Test fun historyNeverStartsOnAToolMessage() = runBlocking {
        // Each turn adds user + assistant(tool_calls) + tool + assistant = 4 messages; 12 are kept.
        repeat(4) {
            server.enqueue(reply("""{"role":"assistant","content":"","tool_calls":[{"id":"c$it","type":"function","function":{"name":"start_timer","arguments":"{}"}}]}"""))
            server.enqueue(reply("""{"role":"assistant","content":"fatto"}"""))
        }
        server.enqueue(reply("""{"role":"assistant","content":"ultimo"}"""))
        repeat(4) { assistant.think("timer $it") }
        assistant.think("e adesso?")
        repeat(8) { request() }
        val last = request().messages
        assertEquals("user", last[1].role)
        assertTrue(last.size <= 1 + 12 + 1)
    }

    private fun stream(vararg events: String) = MockResponse().setHeader("Content-Type", "text/event-stream")
        .setBody(events.joinToString("") { "data: $it\n\n" } + "data: [DONE]\n\n")

    private fun delta(d: String, finish: String? = null) =
        """{"object":"chat.completion.chunk","choices":[{"index":0,"delta":$d,"finish_reason":${finish?.let { "\"$it\"" } ?: "null"}}]}"""

    // The bridge streams: the text as it is written, tool calls put together from their pieces.
    @Test fun streamedAnswersComeAsTheyAreWritten() = runBlocking {
        server.enqueue(stream(delta("""{"tool_calls":[{"index":0,"id":"call_1","type":"function","function":{"name":"start_timer","arguments":"{\"seconds\":"}}]}"""),
            delta("""{"tool_calls":[{"index":0,"function":{"arguments":"300}"}}]}"""), delta("{}", "tool_calls")))
        server.enqueue(stream(delta("""{"content":"Avviato un "}"""), delta("""{"content":"timer."}"""), delta("{}", "stop")))
        val got = ArrayList<String>()
        assertEquals("Avviato un timer.", assistant.think("metti un timer") { got += it })
        assertEquals(listOf("Avviato un ", "timer."), got)
        assertEquals(listOf("start_timer" to "{\"seconds\":300}"), ran)
        assertEquals(true, request()["stream"]!!.jsonPrimitive.content.toBoolean())
        val second = request().messages
        assertEquals("call_1", second[3]["tool_call_id"]!!.jsonPrimitive.content)
    }

    // HANDOFF §12o: the header says who answers, `event: route` says it again mid-stream (ChatGPT called, then a web search).
    @Test fun theRouteComesFromTheHeaderAndTheRouteEvents() = runBlocking {
        server.enqueue(MockResponse().setHeader("Content-Type", "text/event-stream").setHeader("X-CyberEcho-Route", "local")
            .setBody(": ping\n\nevent: route\ndata: {\"route\":\"gpt\"}\n\nevent: route\ndata: {\"route\":\"search\"}\n\n" +
                "event: route\ndata: not json\n\n" + "data: ${delta("""{"content":"Ecco."}""")}\n\n" + "data: [DONE]\n\n"))
        val routes = ArrayList<Route>()
        assertEquals("Ecco.", assistant.think("chi ha vinto ieri", { routes += it }))
        assertEquals(listOf(Route.Local, Route.Gpt, Route.Search), routes)
    }

    // An older bridge (no header, no route events) and a plain JSON answer: no route at all, and nothing breaks.
    @Test fun noRouteSignalMeansNoRoute() = runBlocking {
        server.enqueue(stream(delta("""{"content":"Sì."}""")))
        server.enqueue(reply("""{"role":"assistant","content":"No."}""").setHeader("X-CyberEcho-Route", "gpt"))
        val routes = ArrayList<Route>()
        assertEquals("Sì.", assistant.think("uno", { routes += it }))
        assertEquals(emptyList<Route>(), routes)
        assertEquals("No.", assistant.think("due", { routes += it }))
        assertEquals(listOf(Route.Gpt), routes)
    }

    // The pipeline's turn route only rises: gpt -> search -> the next round's gpt (it reads the results) stays search.
    @Test fun aTurnsRouteOnlyRises() {
        val r = Route.entries
        assertEquals(Route.Search, listOf(r[1], r[2], r[3], r[2], r[1]).fold(Route.None, Route::then))
        assertEquals(Route.Local, Route.None.then(Route.Local))
        assertEquals(listOf(r[1], r[2], r[3], null, null), listOf("local", " GPT ", "search", "other", null).map { routeOf(it) })
    }

    @Test fun anErrorMidStreamCarriesItsMessage() = runBlocking {
        server.enqueue(stream(delta("""{"content":"Dante "}"""), """{"error":{"message":"Risposta di ChatGPT interrotta.","code":null}}"""))
        try { assistant.think("chi era Dante"); fail() } catch (e: BridgeException) { assertEquals("Risposta di ChatGPT interrotta.", e.message) }
    }

    // The connection opened ahead was dropped unread by the bridge (10 s idle): the request goes once more on a new one.
    @Test fun aDroppedWarmConnectionIsRetriedOnce() = runBlocking {
        java.net.ServerSocket(0).use { srv ->
            val t = kotlin.concurrent.thread {
                srv.accept().close() // the warm one
                srv.accept().use { s ->
                    val input = s.getInputStream().bufferedReader()
                    while (input.readLine().isNotEmpty()) Unit // the headers; the body is not needed to answer
                    val body = """{"choices":[{"index":0,"message":{"role":"assistant","content":"Ciao."}}]}"""
                    s.getOutputStream().write("HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: ${body.length}\r\n\r\n$body".toByteArray())
                }
            }
            val a = Assistant("http://127.0.0.1:${srv.localPort}/v1/chat/completions", "k", tools)
            a.warm()
            Thread.sleep(300)
            assertEquals("Ciao.", a.think("ciao"))
            t.join(2000)
        }
    }

    @Test fun bridgeErrorsCarryItsMessage() = runBlocking {
        server.enqueue(MockResponse().setResponseCode(504).setBody("""{"error":{"message":"ChatGPT ci mette troppo: riprova.","code":null}}"""))
        try {
            assistant.think("ciao")
            fail()
        } catch (e: BridgeException) {
            assertEquals(504, e.status)
            assertEquals("ChatGPT ci mette troppo: riprova.", e.message)
        }
    }

    // A rotated bridge key: fetch it once more and retry that request; a second 401 is final (no loop).
    @Test fun unauthorizedFetchesTheKeyOnceAndRetries() = runBlocking {
        var asked = 0
        val rotating = object : DeviceTools {
            override suspend fun run(name: String, arguments: String) = "ok"
            override fun freshKey(): String { asked++; return "n3w" }
        }
        val a = Assistant(server.url("/v1/chat/completions").toString(), "old", rotating)
        val no = MockResponse().setResponseCode(401).setBody("""{"error":{"message":"unauthorized","code":null}}""")
        server.enqueue(no)
        server.enqueue(reply("""{"role":"assistant","content":"Ciao."}"""))
        assertEquals("Ciao.", a.think("ciao"))
        assertEquals("Bearer old", server.takeRequest().getHeader("Authorization"))
        assertEquals("Bearer n3w", server.takeRequest().getHeader("Authorization"))
        assertEquals(1, asked)

        server.enqueue(no) // n3w refused too: the same key comes back, so no retry
        try { a.think("ciao"); fail() } catch (e: BridgeException) {
            assertEquals(401, e.status)
            assertEquals("L'assistente non è disponibile ora, errore 401.", e.message) // spoken: not the bridge's English "unauthorized"
        }
        assertEquals(2, asked)
        assertEquals(3, server.requestCount)
    }

    // The bridge read the request (it may have switched a light on or added to the shopping list) and then closed without
    // a word: the request must not go again, even on a connection opened ahead (11 nov: it did, once).
    @Test fun aRequestAlreadySentIsNeverRepeated() = runBlocking {
        java.net.ServerSocket(0).use { srv ->
            var requests = 0
            val t = kotlin.concurrent.thread {
                runCatching {
                    while (true) srv.accept().use { s ->
                        val input = s.getInputStream().bufferedReader()
                        while (input.readLine().isNotEmpty()) Unit
                        requests++ // read, acted on, then gone without an answer
                    }
                }
            }
            val a = Assistant("http://127.0.0.1:${srv.localPort}/v1/chat/completions", "k", tools)
            a.warm()
            Thread.sleep(300)
            try { a.think("aggiungi il latte"); fail() } catch (e: java.io.IOException) { assertTrue(e !is BridgeException) }
            Thread.sleep(200)
            assertEquals(1, requests)
            srv.close(); t.join(1000)
        }
    }

    // Barge-in while the model still writes: the request is cut at once and no later round goes out.
    @Test fun abortCutsTheAnswerInFlight() {
        java.net.ServerSocket(0).use { srv ->
            val t = kotlin.concurrent.thread {
                runCatching {
                    srv.accept().use { s ->
                        val input = s.getInputStream().bufferedReader()
                        while (input.readLine().isNotEmpty()) Unit
                        s.getOutputStream().write("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\ndata: ${delta("""{"content":"Dante "}""")}\n\n".toByteArray())
                        Thread.sleep(10_000) // ChatGPT still writing
                    }
                }
            }
            val a = Assistant("http://127.0.0.1:${srv.localPort}/v1/chat/completions", "k", tools)
            var got = ""
            val asked = kotlin.concurrent.thread { got = runCatching { runBlocking { a.think("chi era Dante") } }.exceptionOrNull()?.javaClass?.simpleName ?: "answered" }
            Thread.sleep(500)
            val t0 = System.nanoTime()
            a.abort()
            asked.join(2000)
            assertTrue("think still blocked", !asked.isAlive)
            assertTrue((System.nanoTime() - t0) / 1_000_000 < 1000)
            assertEquals("SocketException", got)
            srv.close(); t.interrupt()
        }
    }

    @Test fun anAbortBetweenRoundsSendsNoMoreRequests() = runBlocking {
        lateinit var a: Assistant
        val slow = DeviceTools { _, _ -> a.abort(); "ok" } // the wake word comes while a tool runs
        a = Assistant(server.url("/v1/chat/completions").toString(), "s3cret", slow)
        server.enqueue(reply("""{"role":"assistant","content":"","tool_calls":[{"id":"c","type":"function","function":{"name":"stop","arguments":"{}"}}]}"""))
        try { a.think("stop"); fail() } catch (e: java.io.IOException) { assertEquals("bridge: aborted", e.message) }
        assertEquals(1, server.requestCount)
        server.enqueue(reply("""{"role":"assistant","content":"Ciao."}"""))
        assertEquals("Ciao.", a.think("ciao")) // the next question is not affected
    }

    @Test fun aProxyErrorPageIsSaidInItalian() = runBlocking {
        server.enqueue(MockResponse().setResponseCode(502).setBody("<html>Bad Gateway</html>"))
        try { assistant.think("ciao"); fail() } catch (e: BridgeException) {
            assertEquals(502, e.status)
            assertEquals("L'assistente non è disponibile ora, errore 502.", e.message)
        }
    }

    // A bridge that took the request and then hangs: no byte for the timeout = an Italian error to say, not a 60 s wait.
    @Test fun aHungBridgeFailsAfterTheNoProgressTimeout() {
        java.net.ServerSocket(0).use { srv ->
            val t = kotlin.concurrent.thread {
                runCatching { srv.accept().use { s -> while (s.getInputStream().read() >= 0) Unit } } // reads, never answers
            }
            val a = Assistant("http://127.0.0.1:${srv.localPort}/v1/chat/completions", "k", tools, readTimeoutMs = 400)
            val t0 = System.nanoTime()
            try { runBlocking { a.think("ciao") }; fail() } catch (e: BridgeException) {
                assertEquals(504, e.status)
                assertEquals("L'assistente non risponde, riprova tra poco.", e.message)
            }
            assertTrue((System.nanoTime() - t0) / 1_000_000 in 350..3000)
            srv.close(); t.interrupt()
        }
    }

    // The timeout is between bytes, not for the whole answer: a long streamed one that keeps coming is not cut.
    @Test fun aLongStreamedAnswerOutlivesTheTimeout() {
        java.net.ServerSocket(0).use { srv ->
            val t = kotlin.concurrent.thread {
                runCatching {
                    srv.accept().use { s ->
                        val input = s.getInputStream().bufferedReader()
                        while (input.readLine().isNotEmpty()) Unit
                        val out = s.getOutputStream()
                        out.write("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n".toByteArray())
                        repeat(5) { out.write("data: ${delta("""{"content":"p$it "}""")}\n\n".toByteArray()); out.flush(); Thread.sleep(250) } // 1.25 s > 600 ms
                        out.write("data: [DONE]\n\n".toByteArray())
                    }
                }
            }
            val a = Assistant("http://127.0.0.1:${srv.localPort}/v1/chat/completions", "k", tools, readTimeoutMs = 600)
            assertEquals("p0 p1 p2 p3 p4", runBlocking { a.think("racconta") })
            srv.close(); t.join(1000)
        }
    }

    // The bridge's `: ping` comments (every 5 s while ChatGPT has not written yet) are progress: a slow first word is not a hung bridge.
    @Test fun keepAlivePingsBeforeTheFirstWordAreProgress() {
        java.net.ServerSocket(0).use { srv ->
            val t = kotlin.concurrent.thread {
                runCatching {
                    srv.accept().use { s ->
                        val input = s.getInputStream().bufferedReader()
                        while (input.readLine().isNotEmpty()) Unit
                        val out = s.getOutputStream()
                        out.write("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n".toByteArray())
                        repeat(5) { out.write(": ping\n\n".toByteArray()); out.flush(); Thread.sleep(250) } // 1.25 s > 600 ms
                        out.write("data: ${delta("""{"content":"Canberra."}""")}\n\ndata: [DONE]\n\n".toByteArray())
                    }
                }
            }
            val a = Assistant("http://127.0.0.1:${srv.localPort}/v1/chat/completions", "k", tools, readTimeoutMs = 600)
            assertEquals("Canberra.", runBlocking { a.think("capitale dell'Australia") })
            srv.close(); t.join(1000)
        }
    }
}
