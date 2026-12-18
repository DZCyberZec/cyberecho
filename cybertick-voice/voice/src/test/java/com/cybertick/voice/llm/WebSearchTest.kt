package com.cybertick.voice.llm

import com.cybertick.voice.DeviceTools
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.mockwebserver.SocketPolicy
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException

class WebSearchTest {
    private val server = MockWebServer().apply { start() }
    @After fun stop() = server.shutdown()
    private val base get() = server.url("/").toString().trimEnd('/') + "/" // a trailing slash is fine

    private fun json(body: String) = MockResponse().setHeader("Content-Type", "application/json").setBody(body)

    @Test fun specIsTecho5s() {
        val f = WebSearch.SPEC["function"]!!.jsonObject
        assertEquals("web_search", f["name"]!!.jsonPrimitive.content)
        assertTrue(f["description"]!!.jsonPrimitive.content.startsWith("Search the web. Use it for anything current"))
        val p = f["parameters"]!!.jsonObject
        assertEquals("query", p["required"]!!.jsonArray[0].jsonPrimitive.content)
        assertEquals("string", p["properties"]!!.jsonObject["query"]!!.jsonObject["type"]!!.jsonPrimitive.content)
    }

    @Test fun asksSearxngForJsonInItalianAndFormatsTheTopFive() {
        val results = (1..8).joinToString(",") { """{"title":"Titolo $it","url":"https://www.sito$it.it/pagina?x=1","content":"  Aperto   fino alle 21 ${"x".repeat(400)}"}""" }
        server.enqueue(json("""{"answers":[{"answer":"Oggi 12 novembre"}],"infoboxes":[{"infobox":"Ipercoop","content":"Un negozio."}],"results":[$results]}"""))
        val out = WebSearch(base).run("orari Ipercoop Senigallia")
        val r = server.takeRequest()
        assertEquals("/search?format=json&language=it&q=orari+Ipercoop+Senigallia", r.path)
        val lines = out.lines()
        assertEquals("answer: Oggi 12 novembre", lines[0])
        assertEquals("about Ipercoop: Un negozio.", lines[1])
        assertEquals(2 + 5, lines.size)
        assertTrue(lines[2], lines[2].startsWith("1. Titolo 1 <sito1.it> Aperto fino alle 21 xxx"))
        assertTrue(lines[2], lines[2].endsWith(" ...") && lines[2].length < 240) // snippet cut, not the 400 x's
        assertFalse(out.contains("pagina?x=1")) // the host, not the address
    }

    @Test fun olderSearxngAnswersAreText() {
        server.enqueue(json("""{"answers":["42"],"results":[]}"""))
        assertEquals("answer: 42", WebSearch(base).run("risposta"))
    }

    @Test fun noResults() {
        server.enqueue(json("""{"results":[]}"""))
        assertEquals("no results", WebSearch(base).run("zzz"))
    }

    @Test fun failuresSayWhatTecho5Says() {
        server.enqueue(MockResponse().setResponseCode(403))
        assertTrue(assertThrows(IOException::class.java) { WebSearch(base).run("x") }.message!!.startsWith("the search server answered 403"))
        server.enqueue(MockResponse().setBody("<html>"))
        assertEquals("the search server's answer was not JSON", assertThrows(IOException::class.java) { WebSearch(base).run("x") }.message)
        assertThrows(IllegalArgumentException::class.java) { WebSearch(base).run("  ") }
    }

    @Test fun aServerThatDoesNotAnswerTimesOut() {
        server.enqueue(MockResponse().setSocketPolicy(SocketPolicy.NO_RESPONSE))
        val t = System.nanoTime()
        val e = assertThrows(IOException::class.java) { WebSearch(base, timeoutMs = 300).run("x") }
        assertEquals("the search server did not answer", e.message)
        assertTrue(System.nanoTime() - t < 2_000_000_000L)
        assertEquals(4000, WebSearch.TIMEOUT_MS)
    }

    // The assistant offers web_search only with a search server, and runs it itself: the device tools never see it.
    @Test fun theAssistantOffersAndRunsWebSearchOnTheDevice() = runBlocking {
        val bridge = MockWebServer().apply { start() }
        try {
            fun reply(m: String) = json("""{"choices":[{"index":0,"message":$m}]}""")
            bridge.enqueue(reply("""{"role":"assistant","content":"","tool_calls":[{"id":"c1","type":"function","function":{"name":"web_search","arguments":"{\"query\":\"orari Ipercoop\"}"}}]}"""))
            bridge.enqueue(reply("""{"role":"assistant","content":"Chiude alle ventuno."}"""))
            server.enqueue(json("""{"results":[{"title":"Ipercoop","url":"https://www.coop.it/x","content":"Orari 8-21"}]}"""))
            val ran = ArrayList<String>()
            val a = Assistant(bridge.url("/v1/chat/completions").toString(), "k", DeviceTools { n, _ -> ran += n; "x" }, searchUrl = base)
            assertEquals("Chiude alle ventuno.", a.think("a che ora chiude l'Ipercoop"))
            val first = Json.parseToJsonElement(bridge.takeRequest().body.readUtf8()).jsonObject
            assertEquals("web_search", first["tools"]!!.jsonArray.last().jsonObject["function"]!!.jsonObject["name"]!!.jsonPrimitive.content)
            val second = Json.parseToJsonElement(bridge.takeRequest().body.readUtf8()).jsonObject["messages"]!!.jsonArray.last().jsonObject
            assertEquals("1. Ipercoop <coop.it> Orari 8-21", second["content"]!!.jsonPrimitive.content)
            assertTrue(ran.isEmpty())

            // no search server in the profile: no tool
            bridge.enqueue(reply("""{"role":"assistant","content":"Ok."}"""))
            Assistant(bridge.url("/v1/chat/completions").toString(), "k", DeviceTools { _, _ -> "x" }).think("ciao")
            val names = Json.parseToJsonElement(bridge.takeRequest().body.readUtf8()).jsonObject["tools"]!!.jsonArray
                .map { it.jsonObject["function"]!!.jsonObject["name"]!!.jsonPrimitive.content }
            assertFalse("web_search" in names)
        } finally { bridge.shutdown() }
    }
}
