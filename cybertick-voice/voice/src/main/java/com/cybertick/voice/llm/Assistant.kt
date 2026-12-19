package com.cybertick.voice.llm

import com.cybertick.voice.DeviceTools
import com.cybertick.voice.Route
import com.cybertick.voice.routeOf
import com.cybertick.voice.toolSpec
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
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
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.Locale

/** The bridge refused or failed; [message] is its own words (Italian), fit to be spoken. */
internal class BridgeException(val status: Int, message: String) : IOException(message)

/**
 * One conversation with the bridge, as TECHO5's assistant.go runs it: system prompt, the last
 * five minutes (at most 12 messages, never starting on a tool message), the device tools; tool
 * calls run on the device and go back as `role: tool`, up to [ROUNDS] times a turn.
 */
internal class Assistant(
    private val url: String,
    @Volatile private var key: String,
    private val tools: DeviceTools,
    private val place: String = "",
    searchUrl: String = "",
    private val now: () -> ZonedDateTime = { ZonedDateTime.now() },
    private val clockMs: () -> Long = System::currentTimeMillis,
    private val readTimeoutMs: Int = READ_TIMEOUT_MS,
) {
    /** `web_search` runs here, on this device, as on TECHO5; no search server in the profile, no tool offered. */
    private val search = searchUrl.takeIf { it.isNotBlank() }?.let { WebSearch(it) }
    private val history = ArrayList<JsonObject>()
    private var lastAt = 0L

    @Synchronized
    private fun past(): List<JsonObject> {
        if (clockMs() - lastAt > MEMORY_MS) history.clear()
        return history.toList()
    }

    @Synchronized
    private fun remember(added: List<JsonObject>) {
        history += added
        if (history.size > KEPT) {
            history.subList(0, history.size - KEPT).clear()
            while (history.isNotEmpty() && history[0].role != "user") history.removeAt(0)
        }
        lastAt = clockMs()
    }

    /**
     * The reply to speak for what was [heard]; blocking network IO, call off the main thread. The bridge
     * streams: [onText] gets the answer's text as the model writes it (an older bridge: never), [onRoute] who answers
     * each round as soon as the bridge says it (an older bridge: never).
     */
    suspend fun think(heard: String, onRoute: (Route) -> Unit = {}, onText: (String) -> Unit = {}): String {
        val user = message("user", heard)
        val msgs = ArrayList<JsonObject>().apply { add(message("system", instructions())); addAll(past()); add(user) }
        val added = arrayListOf(user)
        val mine = aborts
        timings = "" // a barged-in turn's are not this one's
        repeat(ROUNDS) {
            currentCoroutineContext().ensureActive() // a tap or a new wake during Thinking: no request, no command
            val m = chat(msgs, onText, onRoute, mine)
            msgs += m
            added += m
            val calls = m["tool_calls"] as? JsonArray
            if (calls.isNullOrEmpty()) {
                remember(added)
                return m["content"]?.jsonPrimitive?.contentOrNull.orEmpty().trim()
            }
            for (c in calls) {
                val call = c.jsonObject
                val fn = call["function"]!!.jsonObject
                val name = fn["name"]!!.jsonPrimitive.content
                currentCoroutineContext().ensureActive()
                val result = try {
                    val args = fn["arguments"]?.jsonPrimitive?.contentOrNull ?: "{}"
                    if (name == "web_search" && search != null) withContext(Dispatchers.IO) {
                        search.run(runCatching { Json.parseToJsonElement(args).jsonObject["query"]?.jsonPrimitive?.contentOrNull }.getOrNull().orEmpty())
                    } else tools.run(name, args)
                } catch (e: Exception) {
                    if (e is kotlinx.coroutines.CancellationException) throw e
                    "error: ${e.message ?: e.javaClass.simpleName}"
                }
                val r = buildJsonObject {
                    put("role", "tool")
                    put("tool_call_id", call["id"]!!.jsonPrimitive.content)
                    put("name", name)
                    put("content", result)
                }
                msgs += r
                added += r
            }
        }
        remember(added)
        return "Scusa, non ci sono riuscito."
    }

    private fun chat(msgs: List<JsonObject>, onText: (String) -> Unit, onRoute: (Route) -> Unit, mine: Int): JsonObject = try {
        post(msgs, onText, onRoute, mine)
    } catch (e: BridgeException) {
        com.cybertick.voice.Diag.log { "http ${e.status} POST chat (bridge key)" }
        val k = if (e.status == 401) tools.freshKey()?.takeIf { it.isNotEmpty() && it != key } else null
        if (k == null) throw e
        key = k
        post(msgs, onText, onRoute, mine) // once: a second 401 is the bridge's answer
    }

    /** The bridge key in use (it may have been renewed after a 401), for the wake word's second stage (§12ar). */
    val bridgeKey get() = key

    /** Where the last requests' time went (connection, body built, answer started; ms), for the turn log. */
    @Volatile var timings = ""

    // A plain socket with TCP_NODELAY, not HttpURLConnection, and connected ahead: on the emulator a new connection
    // took ~500 ms before the bridge could read it (bridge: answered 10 ms after accepting), which the Wyoming
    // connections, opened ahead, never showed (11 nov). One request per connection, as the bridge closes it.
    private val u = java.net.URI(url)
    private val spares = ArrayDeque<Pair<java.net.Socket, Long>>() // oldest first

    private fun connect() = java.net.Socket().apply {
        tcpNoDelay = true
        soTimeout = readTimeoutMs
        connect(java.net.InetSocketAddress(u.host, if (u.port > 0) u.port else 80), 3000)
    }

    /**
     * Connects [n] sockets for the coming requests in the background: call when a question starts. Two, as a
     * device tool takes two rounds (the call, then its spoken result) and a socket connected after the first
     * answer was still not readable by the bridge in time on the emulator.
     */
    fun warm(n: Int = 1) = repeat(n) {
        Thread({
            val s = runCatching { connect() }.getOrNull() ?: return@Thread
            // the oldest goes when there are too many: it would expire first
            val old = synchronized(this) { spares.addLast(s to System.nanoTime()); if (spares.size > SPARES) spares.removeFirst() else null }
            old?.first?.close()
        }, "cybertick-bridge-warm").start()
    }

    private fun takeSpare(): java.net.Socket? {
        while (true) {
            val (s, at) = synchronized(this) { spares.removeFirstOrNull() } ?: return null // the oldest fresh one: connected longest
            if (System.nanoTime() - at < SPARE_MAX_NS && alive(s)) return s
            s.close()
        }
    }

    /**
     * Whether the bridge still holds [s] open, checked before a byte of the request is sent: nothing is due on an idle
     * connection, so data or an end of stream within 1 ms means the bridge dropped it. Once a request is sent it is never
     * sent again: the bridge may already have acted on it (a light, the shopping list) before failing to answer.
     */
    private fun alive(s: java.net.Socket): Boolean = try {
        s.soTimeout = 1
        s.getInputStream().read()
        false
    } catch (e: java.net.SocketTimeoutException) {
        true
    } catch (e: IOException) {
        false
    } finally {
        runCatching { s.soTimeout = readTimeoutMs }
    }

    @Volatile private var live: java.net.Socket? = null
    @Volatile private var aborts = 0

    /** Barge-in: the request in flight (and any later round of that question) fails at once instead of reading the answer out. */
    fun abort() {
        aborts++
        live?.close()
    }

    private fun post(msgs: List<JsonObject>, onText: (String) -> Unit, onRoute: (Route) -> Unit, mine: Int): JsonObject {
        val t0 = System.nanoTime()
        fun ms() = (System.nanoTime() - t0) / 1_000_000
        val body = buildJsonObject {
            put("model", "cyberecho") // the bridge picks its own model
            put("messages", JsonArray(msgs))
            put("tools", JsonArray(DeviceToolSpecs.ALL + tools.extraSpecs + listOfNotNull(search?.let { WebSearch.SPEC })))
            put("stream", true)
        }.toString().toByteArray()
        val built = ms()
        val head = "POST ${u.rawPath} HTTP/1.1\r\nHost: ${u.host}\r\nContent-Type: application/json\r\n" +
            "Authorization: Bearer $key\r\nContent-Length: ${body.size}\r\nConnection: close\r\n\r\n"
        val spared = takeSpare()
        val sock = spared ?: connect()
        live = sock
        try {
            if (aborts != mine) throw IOException("bridge: aborted") // barged in before this round: nothing is sent
            sock.getOutputStream().apply { write(head.toByteArray() + body); flush() }
            val input = java.io.BufferedInputStream(sock.getInputStream())
            val statusLine = line(input)
            warm() // the next round's: a tool's result goes back at once
            val status = statusLine.split(" ").getOrNull(1)?.toIntOrNull() ?: throw IOException("bridge: not HTTP")
            val headers = generateSequence { line(input).takeIf { it.isNotEmpty() } }
                .associate { it.substringBefore(":").trim().lowercase() to it.substringAfter(":").trim() }
            timings += "[${if (spared != null) "warm" else "new"} $built/${ms()}]"
            if (status in 200..299) routeOf(headers["x-cyberecho-route"])?.let(onRoute)
            if (status in 200..299 && headers["content-type"].orEmpty().startsWith("text/event-stream")) {
                return readStream(input.bufferedReader(), onText, onRoute)
            }
            val text = (headers["content-length"]?.toIntOrNull()?.let { n -> exactly(input, n) } ?: input.readBytes()).decodeToString()
            if (status !in 200..299) {
                // Said aloud, so in Italian: the bridge's own words, but not its English protocol errors or a proxy's page.
                val msg = runCatching {
                    Json.parseToJsonElement(text).jsonObject["error"]!!.jsonObject["message"]!!.jsonPrimitive.content
                }.getOrNull()?.takeIf { it !in PROTOCOL_ERRORS } ?: "L'assistente non è disponibile ora, errore $status."
                throw BridgeException(status, msg)
            }
            val m = Json.parseToJsonElement(text).jsonObject["choices"]!!.jsonArray[0].jsonObject["message"]!!.jsonObject
            // The bridge validates history: content must be a string, never null.
            return JsonObject(m + ("role" to kotlinx.serialization.json.JsonPrimitive("assistant")) +
                ("content" to kotlinx.serialization.json.JsonPrimitive(m["content"]?.jsonPrimitive?.contentOrNull.orEmpty())))
        } catch (e: java.net.SocketTimeoutException) {
            // no byte for [readTimeoutMs]: a hung bridge, not a long answer (a streamed one keeps the clock reset). Said aloud, so Italian.
            throw BridgeException(504, "L'assistente non risponde, riprova tra poco.")
        } finally {
            sock.close()
            if (live === sock) live = null
        }
    }

    private fun exactly(input: java.io.InputStream, n: Int) = ByteArray(n).also {
        var at = 0
        while (at < n) at += input.read(it, at, n - at).takeIf { r -> r >= 0 } ?: throw IOException("bridge: answer cut off")
    }

    /** One HTTP header line, without its CRLF. */
    private fun line(input: java.io.InputStream): String {
        val b = java.io.ByteArrayOutputStream()
        while (true) {
            val c = input.read()
            if (c < 0) throw IOException("bridge: connection closed")
            if (c == '\n'.code) return b.toString(Charsets.UTF_8.name()).trimEnd('\r')
            if (b.size() > 16384) throw IOException("bridge: header too long")
            b.write(c)
        }
    }

    /** The bridge's chat.completion.chunk events -> the whole message, its text passed on as it comes. */
    private fun readStream(input: java.io.BufferedReader, onText: (String) -> Unit, onRoute: (Route) -> Unit): JsonObject {
        val content = StringBuilder()
        val calls = sortedMapOf<Int, Triple<String, String, StringBuilder>>() // index -> id, name, arguments
        var event = "" // the SSE event name, until the blank line that ends the event
        while (true) {
            val line = input.readLine() ?: throw IOException("bridge: stream cut off")
            if (line.isEmpty()) event = ""
            if (line.startsWith("event:")) event = line.removePrefix("event:").trim()
            if (!line.startsWith("data:")) continue
            val data = line.removePrefix("data:").trim()
            if (event == "route") { // {"route":"gpt"}: not a chunk; unreadable = no badge, never a failed turn
                runCatching { Json.parseToJsonElement(data).jsonObject["route"]?.jsonPrimitive?.contentOrNull }.getOrNull()?.let(::routeOf)?.let(onRoute)
                continue
            }
            if (data == "[DONE]") break
            val ev = Json.parseToJsonElement(data).jsonObject
            ev["error"]?.let { e ->
                throw BridgeException(502, e.jsonObject["message"]?.jsonPrimitive?.contentOrNull ?: "bridge error")
            }
            val delta = ev["choices"]?.jsonArray?.firstOrNull()?.jsonObject?.get("delta")?.jsonObject ?: continue
            delta["content"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotEmpty() }?.let { content.append(it); onText(it) }
            (delta["tool_calls"] as? JsonArray)?.forEach { t ->
                val o = t.jsonObject
                val f = o["function"]?.jsonObject
                val i = o["index"]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: calls.size
                val c = calls.getOrPut(i) { Triple(o["id"]?.jsonPrimitive?.contentOrNull.orEmpty(), f?.get("name")?.jsonPrimitive?.contentOrNull.orEmpty(), StringBuilder()) }
                f?.get("arguments")?.jsonPrimitive?.contentOrNull?.let { c.third.append(it) }
            }
        }
        return buildJsonObject {
            put("role", "assistant")
            put("content", content.toString())
            if (calls.isNotEmpty()) put("tool_calls", JsonArray(calls.values.map { (id, name, args) ->
                buildJsonObject {
                    put("id", id); put("type", "function")
                    put("function", buildJsonObject { put("name", name); put("arguments", args.toString()) })
                }
            }))
        }
    }

    private fun instructions(): String {
        val t = now()
        // TECHO5's own English sentences: the bridge's local time, date and forecast replies read them.
        val en = Locale.US
        val coming = (1L..7L).joinToString(", ") { t.plusDays(it).format(DateTimeFormatter.ofPattern("EEEE MMMM d", en)) }
        return buildString {
            append("Sei l'assistente vocale di un display da cucina. ")
            append("The date and time right now are ${t.format(DateTimeFormatter.ofPattern("EEEE, MMMM d, yyyy", en))}, ")
            append("${t.format(DateTimeFormatter.ofPattern("h:mm a", en))}, time zone ${t.zone}: they are correct, so use them ")
            append("whenever the time or the date is asked for. The coming days are $coming: use these rather than working a date out. ")
            // The bridge's weather reply reads the place out of this exact English sentence.
            if (place.isNotBlank()) append("This device is in $place. ")
            append("Tutto ciò che scrivi viene letto ad alta voce: scrivi solo la risposta, in una o due frasi brevi, ")
            append("senza elenchi, markdown, emoji o simboli, e i numeri come si pronunciano. ")
            append("Usa gli strumenti per agire su questo dispositivo, poi di' in breve cosa hai fatto. Fai solo ciò che è chiesto: ")
            append("un timer è un timer, mai anche una sveglia. Una sveglia senza mattina o sera è di mattina dalle 4 alle 11. ")
            append("Se non puoi fare qualcosa dillo, e non dire mai di aver fatto ciò che uno strumento non ha fatto. ")
            append("Ciò che senti viene dal riconoscimento vocale: rispondi al significato più probabile.")
            tools.context.takeIf { it.isNotBlank() }?.let { append(" ").append(it) }
        }
    }

    private val JsonObject.role get() = this["role"]?.jsonPrimitive?.contentOrNull

    companion object {
        const val ROUNDS = 6
        const val MEMORY_MS = 5 * 60_000L
        const val KEPT = 12
        private const val SPARES = 2
        /** ehigpt-bridge's Handler refusals (bridge.py do_POST), in English: never spoken. */
        private val PROTOCOL_ERRORS = setOf("unauthorized", "not found", "Content-Type must be application/json",
            "Content-Length required", "request too large", "malformed request", "method not allowed")
        /** No byte at all for this long = a hung bridge (it answers a local intent in 20 ms, ChatGPT's first words in ~3 s, and pings a
         *  stream every 5 s until then, so its own 50 s turn deadline rules a slow turn); every byte of a stream restarts it. */
        internal const val READ_TIMEOUT_MS = 20_000
        private const val SPARE_MAX_NS = 8_000_000_000L // the bridge drops a connection with no request after 10 s

        private fun message(role: String, content: String) = buildJsonObject { put("role", role); put("content", content) }
    }
}

/** TECHO5's device tool schemas (echod/internal/feature/assistant/tools.go), the ones CyberTick runs. */
internal object DeviceToolSpecs {
    private fun str(d: String) = buildJsonObject { put("type", "string"); put("description", d) }
    private fun num(d: String) = buildJsonObject { put("type", "number"); put("description", d) }
    private fun tool(name: String, description: String, props: Map<String, JsonObject> = emptyMap(), vararg required: String) =
        toolSpec(name, description, props, *required)

    const val VOLUME_STEPS = 30 // TECHO5's media.VolumeSteps; the bridge's local intents assume it

    val ALL: JsonArray = JsonArray(listOf(
        tool("start_timer", "Start a countdown timer on this device.",
            mapOf("seconds" to num("How long, in seconds."), "label" to str("What it is for, like pasta; empty if not said.")), "seconds"),
        tool("list_timers", "List the timers running on this device and how long each has left."),
        tool("cancel_timers", "Cancel timers: the one with this label, or all of them.",
            mapOf("label" to str("The timer's label; empty cancels all."))),
        tool("set_alarm", "Set an alarm on this device.", mapOf(
            "time" to str("The time as the person said it: 6:30, 6:30 pm, 18:30, 7 am. Keep am or pm only if said."),
            "days" to str("once (the next time it comes round), daily, weekdays, weekends, or days like mon,wed,fri. Default once."),
            "label" to str("What it is for; empty if not said.")), "time"),
        tool("list_alarms", "List the alarms and reminders set on this device."),
        tool("delete_alarm", "Delete an alarm or reminder, found by its time or label. Use list_alarms first when unsure.", mapOf(
            "time" to str("Its time of day, 24-hour, as HH:MM; empty to go by the label."),
            "label" to str("Its label; empty to go by the time."))),
        tool("stop", "Stop whatever is ringing or playing on this device right now: a ringing alarm or timer, the radio or music. It does not delete alarms or cancel timers."),
        tool("set_volume", "Set the speaker volume, 0 to $VOLUME_STEPS.", mapOf("level" to num("0 to $VOLUME_STEPS.")), "level"),
        tool("weather", "The weather where this device is, now and for the next days. Only this device's own location."),
    ))
}
