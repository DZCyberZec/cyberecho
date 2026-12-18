package com.cybertick.voice.llm

import com.cybertick.voice.toolSpec
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI
import java.net.URL
import java.net.URLEncoder

/**
 * TECHO5's `web_search` (echod/internal/feature/assistant/web.go), run on this device against the home SearXNG
 * ([base], e.g. `http://192.168.1.70:8888`): the bridge's rules and its `route: search` signal (HANDOFF §12o) assume it.
 * Result as TECHO5 words it: `answer: …` lines, `about <infobox>: …`, then `1. Title <host> snippet`, or `no results`;
 * trimmed harder than TECHO5 (5 results, short snippets, the host and not the whole address) to keep the tokens low.
 * Failures throw with TECHO5's own words, which the assistant reports to the model as `error: …`.
 * shortcut: the timeout is per connect and per read, not one deadline for a server that drips bytes; SearXNG answers whole.
 */
internal class WebSearch(base: String, private val timeoutMs: Int = TIMEOUT_MS) {
    private val base = base.trimEnd('/')

    fun run(query: String): String {
        if (query.isBlank()) throw IllegalArgumentException("nothing to search for")
        val url = "$base/search?format=json&language=it&q=" + URLEncoder.encode(query.trim(), "UTF-8")
        val c = URL(url).openConnection() as HttpURLConnection
        c.connectTimeout = timeoutMs; c.readTimeout = timeoutMs
        try {
            val body = try {
                if (c.responseCode != 200) throw IOException("the search server answered ${c.responseCode} (is its JSON format turned on?)")
                c.inputStream.use { it.readBytes().decodeToString() } // not readNBytes(n): Java 11, absent on this Android
            } catch (e: java.net.SocketTimeoutException) {
                throw IOException("the search server did not answer")
            } catch (e: java.net.ConnectException) {
                throw IOException("the search server did not answer")
            }
            return format(body)
        } finally {
            c.disconnect()
        }
    }

    companion object {
        const val TIMEOUT_MS = 4000
        const val RESULTS = 5

        /** TECHO5's spec; "read a page" is left out of the description, as CyberTick has no read_page. */
        val SPEC: JsonObject = toolSpec("web_search",
            "Search the web. Use it for anything current or that you are not sure of: sports schedules and scores, news, " +
                "weather elsewhere, business hours, prices. Returns titles, sites and snippets.",
            mapOf("query" to buildJsonObject {
                put("type", "string"); put("description", "What to search for, as you would type it into a search engine.")
            }), "query")

        fun format(body: String): String {
            val o = try { Json.parseToJsonElement(body).jsonObject } catch (e: Exception) { throw IOException("the search server's answer was not JSON") }
            val out = ArrayList<String>()
            for (a in (o["answers"] as? JsonArray).orEmpty().take(2)) { // older SearXNG: text; newer: an object with "answer"
                val t = (a as? JsonObject)?.get("answer")?.text() ?: runCatching { a.jsonPrimitive.content }.getOrNull()
                if (!t.isNullOrBlank()) out += "answer: " + clip(t, 300)
            }
            (o["infoboxes"] as? JsonArray)?.firstOrNull()?.jsonObject?.let { b ->
                val t = b["content"]?.text().orEmpty()
                if (t.isNotBlank()) out += "about ${b["infobox"]?.text().orEmpty()}: " + clip(t, 300)
            }
            for ((i, r) in (o["results"] as? JsonArray).orEmpty().take(RESULTS).withIndex()) {
                val r = r.jsonObject
                val host = runCatching { URI(r["url"]?.text().orEmpty()).host.removePrefix("www.") }.getOrNull().orEmpty()
                out += "${i + 1}. ${clip(r["title"]?.text().orEmpty(), 90)} <$host> ${clip(r["content"]?.text().orEmpty(), 200)}".trimEnd()
            }
            return out.joinToString("\n").ifEmpty { "no results" }
        }

        private fun kotlinx.serialization.json.JsonElement.text() = runCatching { jsonPrimitive.contentOrNull }.getOrNull()?.trim()?.replace(Regex("\\s+"), " ")

        /** TECHO5's clip: cut at a space with an ellipsis when over [n]. */
        private fun clip(s: String, n: Int): String {
            if (s.length <= n) return s
            val cut = s.substring(0, n)
            val i = cut.lastIndexOf(' ')
            return (if (i > n / 2) cut.substring(0, i) else cut) + " ..."
        }
    }
}
