package it.cyberzec.cybertick.ui

import android.content.Context
import android.util.Log
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.draw.drawWithContent
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.disabled
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.cybertick.voice.toolSpec
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.ToolRegistry
import it.cyberzec.cybertick.json
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import java.io.IOException

// ---------------------------------------------------------------- Spesa, PAGES-SPEC §2 (WP B)

@Serializable
data class ShopItem(val uid: String, val name: String, val done: Boolean = false)

/** One write, kept in prefs (`shopping_queue`) until the server took it: add / done / remove / clear. */
@Serializable
data class ShopOp(val op: String, val uid: String = "", val name: String = "", val done: Boolean = false) {
    val path get() = "api/v1/shopping/" + when (op) { "add" -> "add"; "clear" -> "clear_done"; else -> "$uid/$op" }
    val body get() = when (op) { "add" -> json.encodeToString(mapOf("name" to name)); "done" -> """{"done":$done}"""; else -> "{}" }
}

@Serializable
private data class Items(val items: List<ShopItem> = emptyList())

/** One thing taken off by "Svuota lista", as restore takes it back (HANDOFF §12v). */
@Serializable
data class Removed(val name: String, val done: Boolean = false)

@Serializable
private data class Cleared(val removed: List<Removed> = emptyList())

@Serializable
private data class Restore(val items: List<Removed>)

/** One list sent to Telegram, as cucina-app keeps it (newest first, last 30). */
@Serializable
data class SentList(val id: String, val ts: Long, val items: List<SentItem> = emptyList())

@Serializable
data class SentItem(val name: String, val section: String = "")

@Serializable
private data class History(val history: List<SentList> = emptyList())

@Serializable
private data class Readd(val added: Int = 0, val count: Int = 0)

private val DAYS = "lun mar mer gio ven sab dom".split(" ")
private val MONTHS = "gen feb mar apr mag giu lug ago set ott nov dic".split(" ")

/** "gio 12 nov · 11:40" for a send at unix time [ts] (seconds), as the Telegram message dates it. */
fun sentWhen(ts: Long, zone: java.time.ZoneId): String {
    val t = java.time.Instant.ofEpochSecond(ts).atZone(zone)
    return "${DAYS[t.dayOfWeek.value - 1]} ${t.dayOfMonth} ${MONTHS[t.monthValue - 1]} · %02d:%02d".format(t.hour, t.minute)
}

/** Optimistic rows still in the queue have this uid prefix; they are shown but cannot be toggled yet. */
const val LOCAL = "local:"

/** The server's list with the queued writes applied on top: what the page shows while offline. */
fun applyOps(server: List<ShopItem>, ops: List<ShopOp>): List<ShopItem> = ops.foldIndexed(server) { i, l, o ->
    when (o.op) {
        "add" -> if (l.any { !it.done && it.name.equals(o.name, true) }) l else l + ShopItem(LOCAL + i, o.name)
        "done" -> l.map { if (it.uid == o.uid) it.copy(done = o.done) else it }
        "remove" -> l.filter { it.uid != o.uid }
        "clear" -> l.filter { !it.done }
        else -> l
    }
}

/** Trimmed and with single spaces, 1–60 characters (as the server), or null. */
fun cleanName(s: String): String? = s.trim().split(Regex("\\s+")).joinToString(" ").takeIf { it.length in 1..60 }

/** The [n] most-added names, most first. */
fun frequent(counts: Map<String, Int>, n: Int = 12): List<String> =
    counts.entries.sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key.lowercase() }).take(n).map { it.key }

/**
 * The list, its offline queue and the local "Frequenti" counts. All writes go through the queue, replayed in order
 * by one [flush] at a time: a write is dropped once the server answered it (or definitively refused it: 400/404/409/410/422), and kept
 * while the server cannot be reached. The server ignores an add whose name is already open, so a replay whose
 * answer was lost still lands once. [post]/[fetch] are blocking (run on [io]); [load]/[save] are the prefs.
 */
class ShoppingStore(
    private val post: (path: String, body: String) -> String,
    private val fetch: () -> String,
    private val load: (String) -> String?,
    private val save: (String, String) -> Unit,
    private val scope: CoroutineScope,
    private val clock: () -> Long = System::currentTimeMillis,
    private val io: kotlin.coroutines.CoroutineContext = Dispatchers.IO,
    private val log: (String) -> Unit = { Log.i(TAG, it) },
    private val get: (path: String) -> String = { throw IOException("no GET") },
) {
    /** The server's list as last seen (cached across restarts); null = never loaded. */
    val server = MutableStateFlow(load(K_ITEMS)?.let { runCatching { json.decodeFromString<List<ShopItem>>(it) }.getOrNull() })
    val queue = MutableStateFlow(load(K_QUEUE)?.let { runCatching { json.decodeFromString<List<ShopOp>>(it) }.getOrNull() } ?: emptyList())
    val counts = MutableStateFlow(load(K_FREQ)?.let { runCatching { json.decodeFromString<Map<String, Int>>(it) }.getOrNull() } ?: emptyMap())
    /** Rows removed by long-press, hidden for the 4 s "Annulla". */
    val hidden = MutableStateFlow(emptySet<String>())
    val online = MutableStateFlow(true)
    val lastSync = MutableStateFlow(0L)
    /** What the last "Svuota lista" took off, for its 6 s "Annulla" (page or voice); null when there is nothing to undo. */
    val cleared = MutableStateFlow<List<Removed>?>(null)
    /** The lists sent to Telegram, newest first; null = not loaded yet. */
    val history = MutableStateFlow<List<SentList>?>(null)
    private val lock = Mutex()
    private val undo = HashMap<String, Job>()

    fun view(server: List<ShopItem>?, queue: List<ShopOp>, hidden: Set<String>) = applyOps(server.orEmpty(), queue).filter { it.uid !in hidden }

    /** Replay the queue, then read the list. */
    suspend fun sync() {
        flush()
        if (queue.value.isNotEmpty()) return
        runCatching { withContext(io) { fetch() } }.fold(::took) { e -> offline(e) }
    }

    suspend fun flush() = lock.withLock {
        while (true) {
            val op = queue.value.firstOrNull() ?: break
            try {
                took(withContext(io) { post(op.path, op.body) })
            } catch (e: Exception) {
                if (e !is IOException || e.message?.removePrefix("HTTP ")?.take(3)?.toIntOrNull() !in DEFINITIVE) { offline(e); break }
                log("dropped ${op.op}: ${e.message}") // the server refused it (gone, invalid): retrying cannot help
            }
            setQueue(queue.value.drop(1))
        }
    }

    /** Returns false for a name that is empty or over 60 characters. */
    suspend fun add(raw: String): Boolean {
        val name = cleanName(raw) ?: return false
        count(name)
        write(ShopOp("add", name = name))
        return true
    }

    /** Several at once (voice): queued now and sent in the background, so the answer does not wait for each round trip. */
    suspend fun addAll(raw: List<String>): List<String> {
        val names = raw.mapNotNull(::cleanName)
        names.forEach(::count)
        lock.withLock { setQueue(queue.value + names.map { ShopOp("add", name = it) }) }
        scope.launch { flush() }
        return names
    }

    /** The open items to the house's Telegram group (cucina-app, HANDOFF §12u), queued writes first: how many, 0 = empty, nothing sent. */
    suspend fun sendTelegram(): Int {
        flush()
        val body = withContext(io) { post("api/v1/shopping/send_telegram", "{}") }
        return json.parseToJsonElement(body).jsonObject["count"]?.jsonPrimitive?.intOrNull ?: 0
    }

    /** Everything off the list, open and ticked (never queued: it needs the server); how many. [undoClear] puts them back for 6 s. */
    suspend fun clearAll(): Int {
        flush()
        val body = withContext(io) { post("api/v1/shopping/clear_all", "{}") }
        took(body)
        val r = json.decodeFromString<Cleared>(body).removed
        if (r.isNotEmpty()) {
            cleared.value = r
            scope.launch { delay(UNDO_CLEAR_MS); if (cleared.value === r) cleared.value = null }
        }
        return r.size
    }

    /** "Annulla": exactly what [clearAll] took off, ticks included. */
    suspend fun undoClear() {
        val r = cleared.value ?: return
        cleared.value = null
        took(withContext(io) { post("api/v1/shopping/restore", json.encodeToString(Restore(r))) })
    }

    suspend fun loadHistory(): List<SentList> =
        json.decodeFromString<History>(withContext(io) { get("api/v1/shopping/history") }).history.also { history.value = it }

    /** That send's items back on the list, the open ones skipped: (added, in that send). */
    suspend fun readd(id: String): Pair<Int, Int> {
        flush()
        val body = withContext(io) { post("api/v1/shopping/history/$id/readd", "{}") }
        took(body)
        return json.decodeFromString<Readd>(body).let { it.added to it.count }
    }

    /** That send again on Telegram (30 s limit as any send: HTTP 429); how many. */
    suspend fun resend(id: String): Int {
        val body = withContext(io) { post("api/v1/shopping/history/$id/resend", "{}") }
        runCatching { loadHistory() }
        return json.parseToJsonElement(body).jsonObject["count"]?.jsonPrimitive?.intOrNull ?: 0
    }

    private fun count(name: String) {
        val key = counts.value.keys.firstOrNull { it.equals(name, true) }
        counts.value = counts.value - (key ?: name) + (name to (counts.value[key] ?: 0) + 1) // keeps the latest spelling
        save(K_FREQ, json.encodeToString(counts.value))
    }

    /** Long-press on a Frequenti chip: [name] is no longer suggested (until it is added again). Local only, never the list. */
    fun forget(name: String) {
        counts.value = counts.value.filterKeys { !it.equals(name, true) }
        save(K_FREQ, json.encodeToString(counts.value))
    }

    suspend fun toggle(i: ShopItem) { if (!i.uid.startsWith(LOCAL)) write(ShopOp("done", i.uid, done = !i.done)) }

    suspend fun clearDone() = write(ShopOp("clear"))

    /** Long-press: hide now, remove after 4 s unless [undoRemove]. A queued add is simply dropped. */
    fun removeLater(i: ShopItem) {
        hidden.value += i.uid
        undo[i.uid] = scope.launch {
            delay(4_000)
            undo.remove(i.uid)
            remove(i)
            hidden.value -= i.uid
        }
    }

    fun undoRemove(i: ShopItem) { undo.remove(i.uid)?.cancel(); hidden.value -= i.uid }

    // shortcut: a queued add is matched by its queue index, stable only while offline (when such rows exist); fine for one kitchen.
    suspend fun remove(i: ShopItem) {
        if (!i.uid.startsWith(LOCAL)) return write(ShopOp("remove", i.uid))
        lock.withLock { setQueue(queue.value.filterIndexed { n, o -> !(o.op == "add" && LOCAL + n == i.uid) }) }
    }

    private suspend fun write(op: ShopOp) {
        lock.withLock { setQueue(queue.value + op) }
        flush()
    }

    private fun setQueue(q: List<ShopOp>) { queue.value = q; save(K_QUEUE, json.encodeToString(q)) }

    private fun took(body: String) {
        val items = json.decodeFromString<Items>(body).items
        server.value = items
        save(K_ITEMS, json.encodeToString(items))
        online.value = true
        lastSync.value = clock()
    }

    private fun offline(e: Throwable) { log("${e.javaClass.simpleName} ${e.message}"); online.value = false }

    companion object {
        private const val TAG = "Shopping"
        const val K_QUEUE = "shopping_queue"
        /** Only these refusals drop a write; 401/403 (token rotating), 408, 429 and 5xx stay queued for the next replay. */
        val DEFINITIVE = setOf(400, 404, 409, 410, 422)
        const val K_ITEMS = "shopping_items"
        const val K_FREQ = "shopping_freq"
        const val UNDO_CLEAR_MS = 6_000L
    }
}

private var shoppingStore: ShoppingStore? = null

fun shoppingStore(app: App): ShoppingStore = shoppingStore ?: run {
    val prefs = app.getSharedPreferences("shopping", Context.MODE_PRIVATE)
    ShoppingStore(
        { p, b -> app.hub.api().post(p, b) }, { app.hub.api().let { it.call(it.get("api/v1/shopping")) } },
        { prefs.getString(it, null) }, { k, v -> prefs.edit().putString(k, v).apply() }, app.scope,
        get = { p -> app.hub.api().let { it.call(it.get(p)) } },
    ).also { shoppingStore = it }
}

/** TECHO5's list check: no name, or one that says spesa/shopping, is this list; anything else is an error. */
fun shoppingList(asked: String) {
    val l = asked.trim().lowercase()
    require(l.isEmpty() || "spesa" in l || "shopping" in l) { "there is no list called \"${asked.trim()}\"; the lists are: spesa" }
}

/** TECHO5's read_todo result for these open items. */
fun readTodoText(open: List<String>) =
    if (open.isEmpty()) "nothing is left on the spesa list" else "on the spesa list: " + open.joinToString("; ")

private fun strProp(desc: String) = buildJsonObject { put("type", "string"); put("description", desc) }
private fun JsonObject.str(k: String) = (this[k] as? JsonPrimitive)?.contentOrNull?.trim().orEmpty()

/** Spesa's voice tools, registered once at start (see ToolRegistry): TECHO5's add_todo / read_todo. */
fun registerShoppingTools(app: App, r: ToolRegistry) {
    val s = shoppingStore(app)
    app.scope.launch { app.hub.online.collect { if (it && s.queue.value.isNotEmpty()) s.flush() } } // replay when the server is back
    val list = strProp("Which list, as asked for (shopping); empty when none was named.")
    r.register(toolSpec("add_todo", "Add an item to one of this device's to-do or shopping lists.",
        mapOf("item" to strProp("What to add, like milk."), "list" to list), "item")) { a ->
        val item = a.str("item").take(60)
        require(item.isNotEmpty()) { "no item was given" }
        shoppingList(a.str("list"))
        s.add(item)
        "added to the spesa list"
    }
    r.register(toolSpec("read_todo", "Read out what is still to do on one of this device's to-do or shopping lists.", mapOf("list" to list))) { a ->
        shoppingList(a.str("list"))
        s.sync()
        readTodoText(s.view(s.server.value, s.queue.value, emptySet()).filter { !it.done }.map { it.name })
    }
    // HANDOFF §12u: several things at once, dictation (the bridge reads Dictation.CONTEXT), the list sent to Telegram
    r.register(toolSpec("add_shopping_items", "Add several things to the shopping list at once, each as said, with its quantity.",
        mapOf("items" to buildJsonObject { put("type", "array"); put("items", buildJsonObject { put("type", "string") }) }), "items")) { a ->
        val names = s.addAll((a["items"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }.orEmpty())
        require(names.isNotEmpty()) { "no items were given" }
        Dictation.added(names)
        addedText(names)
    }
    r.register(toolSpec("shopping_dictation", "Start (on: true) or end (on: false) a dictation of the shopping list: the user then says " +
        "the things one at a time, without the wake word.", mapOf("on" to buildJsonObject { put("type", "boolean") }), "on")) { a ->
        if ((a["on"] as? JsonPrimitive)?.booleanOrNull != false) { Dictation.start(); "dictation started" }
        else {
            // «Alexa, stop» in a dictation ends it and also silences a ringing timer or alarm
            if (app.timers.ringing.value != null) app.timers.stopRinging()
            if (app.alarms.engine.ringing.value != null) app.alarms.engine.stop()
            "dictation ended: added ${Dictation.end()} items"
        }
    }
    r.register(toolSpec("send_shopping_list", "Send the open items of the shopping list to the house's Telegram group.")) { _ ->
        recent { sentText(s.sendTelegram()) }
    }
    // HANDOFF §12v: the whole list cleared after a spoken yes (ClearAsk), and the last list sent, again
    r.register(toolSpec("clear_shopping_list", "Clear the WHOLE shopping list, open and ticked items. Call it with confirm false: the " +
        "device asks the user. Only the user's yes to that question may call it with confirm true.",
        mapOf("confirm" to buildJsonObject { put("type", "boolean") }), "confirm")) { a ->
        if ((a["confirm"] as? JsonPrimitive)?.booleanOrNull == true) {
            if (ClearAsk.take()) clearedText(s.clearAll()) else "nothing was cleared: ask first, with confirm false"
        } else {
            s.sync()
            val n = s.view(s.server.value, s.queue.value, emptySet()).size
            if (n == 0) "the spesa list is already empty" else { ClearAsk.ask(); "the spesa list has $n item${if (n == 1) "" else "s"}; asked to confirm" }
        }
    }
    r.register(toolSpec("last_shopping_list", "The last shopping list sent to Telegram: put its items back on the list (readd) or send it again (resend).",
        mapOf("action" to buildJsonObject { put("type", "string"); put("enum", JsonArray(listOf(JsonPrimitive("readd"), JsonPrimitive("resend")))) }), "action")) { a ->
        val last = s.loadHistory().firstOrNull()
        when {
            last == null -> "no list was sent to Telegram yet"
            a.str("action") == "resend" -> recent { s.resend(last.id).let { n -> "sent $n item${if (n == 1) "" else "s"} of the last list to Telegram" } }
            else -> s.readd(last.id).let { (n, of) -> "re-added $n of $of items of the last list sent" }
        }
    }
}

private inline fun recent(send: () -> String): String = try {
    send()
} catch (e: IOException) {
    if (e.message?.startsWith("HTTP 429") == true) "the spesa list was sent less than 30 seconds ago, not sent again" else throw e
}

/** clear_shopping_list's result, read by the bridge (replies.py). */
fun clearedText(n: Int) = "cleared $n item${if (n == 1) "" else "s"} from the spesa list"

/**
 * «Svuota la lista» by voice (HANDOFF §12v): the question is asked, the voice listens once for the answer without the wake
 * word, and only a confirm within [WINDOW_MS] of the question clears. Any other answer, or silence, leaves the list as it is.
 */
object ClearAsk {
    const val WINDOW_MS = 30_000L
    const val KEEP = "Ok, la lascio com'è."
    /** In the system prompt while the question waits (DeviceTools.context): only then is the next utterance its answer (intents.CLEAR_PENDING). */
    const val CONTEXT = "Domanda in sospeso: svuotare tutta la lista della spesa, aspetto un sì o un no."
    var clock: () -> Long = System::currentTimeMillis
    @Volatile private var at: Long? = null // when the question was asked; null = none pending
    @Volatile private var listen = false

    fun ask() { at = clock(); listen = true }

    val pending: Boolean get() = at?.let { clock() - it < WINDOW_MS } == true

    /** The yes: true once, and only right after the question. */
    fun take(): Boolean = pending.also { at = null; listen = false }

    /** After a turn: listen once for the answer; the turn after that ends the question, whatever it was. */
    fun listenAgain(): Boolean {
        if (listen) { listen = false; return at != null }
        at = null
        return false
    }

    /** A tap on the screen: the question is dropped, the list stays as it is, nothing is said (HANDOFF §12aw). */
    fun cancel() { at = null; listen = false }

    /** No answer came: what to say. */
    fun silence(): String? = if (at != null) { at = null; KEEP } else null
}

/** add_shopping_items' result, read by the bridge (replies.py). */
fun addedText(names: List<String>) = "added ${names.size} item${if (names.size == 1) "" else "s"} to the spesa list: " + names.joinToString("; ")

/** send_shopping_list's result, read by the bridge (replies.py). */
fun sentText(n: Int) = if (n == 0) "the spesa list is empty, nothing was sent" else "sent $n item${if (n == 1) "" else "s"} of the spesa list to Telegram"

/**
 * A Spesa dictation by voice (HANDOFF §12u), from «ti dico la spesa» to «basta», 8 s of silence or a tap: while it is on the voice
 * listens again after each answer without the wake word (AppTools.listenAgain) and the panel lists what was added.
 */
object Dictation {
    /** In the system prompt while on: the bridge turns every utterance into things to buy (intents.DICTATION). */
    const val CONTEXT = "Dettatura della spesa in corso: ogni frase è una cosa da comprare, «basta» la chiude."
    /** No answer for this long (a tap stopped the voice, a failed turn): over, so a later «Alexa, …» is a question again. */
    const val IDLE_MS = 30_000L
    /** What this dictation added, newest last; null when none is on. */
    val items = MutableStateFlow<List<String>?>(null)
    @Volatile private var last = 0L
    var clock: () -> Long = System::currentTimeMillis

    val on: Boolean get() {
        if (items.value != null && clock() - last >= IDLE_MS) items.value = null
        return items.value != null
    }

    fun start() { items.value = emptyList(); last = clock() }
    fun added(names: List<String>) { items.value?.let { items.value = it + names; last = clock() } }
    /** Ends it: how many things it added. */
    fun end(): Int = (items.value?.size ?: 0).also { items.value = null }

    /** What is said when it ends on its own (silence). */
    fun closing(n: Int) = when (n) { 0 -> "Ok, non ho aggiunto niente."; 1 -> "Ho aggiunto 1 cosa alla lista."; else -> "Ho aggiunto $n cose alla lista." }
}

// ---------------------------------------------------------------- page

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun ShoppingRoute(app: App) {
    val shell = LocalShell.current
    val s = remember { shoppingStore(app) }
    val server by s.server.collectAsState()
    val queue by s.queue.collectAsState()
    val hidden by s.hidden.collectAsState()
    val counts by s.counts.collectAsState()
    val online by s.online.collectAsState()
    val lastSync by s.lastSync.collectAsState()
    val scope = rememberCoroutineScope()
    var confirm by remember { mutableStateOf(false) }
    var removed by remember { mutableStateOf<ShopItem?>(null) }
    var failed by remember { mutableStateOf(false) }
    var sending by remember { mutableStateOf(false) }
    var toast by remember { mutableStateOf<String?>(null) }
    var confirmAll by remember { mutableStateOf(false) }
    var showHistory by remember { mutableStateOf(false) }
    var forget by remember { mutableStateOf<String?>(null) } // a Frequenti chip held down
    val haptic = LocalHapticFeedback.current
    val cleared by s.cleared.collectAsState()
    LaunchedEffect(toast) { if (toast != null) { delay(4_000); toast = null } }
    LaunchedEffect(Unit) { while (true) { s.sync(); failed = s.server.value == null && !s.online.value; delay(5_000) } }
    LaunchedEffect(removed) { if (removed != null) { delay(4_000); removed = null } }

    val items = s.view(server, queue, hidden).sortedBy { it.done } // done rows last, otherwise in the list's order
    val doneN = items.count { it.done }
    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.nav_shopping), { shell.go("home") }) {
            when {
                queue.isNotEmpty() -> CasaChip(stringResource(R.string.shop_pending, queue.size), Amber)
                !online && server != null -> OfflineChip(lastSync, app.zone())
            }
            if (doneN > 0) CasaButton(stringResource(R.string.shop_clear_done), small = true) { confirm = true }
            if (items.isNotEmpty()) CasaButton(stringResource(R.string.shop_clear_all), small = true) { confirmAll = true }
            val canSend = items.any { !it.done } && !sending
            CasaButton(stringResource(if (sending) R.string.shop_tg_sending else R.string.shop_telegram),
                Modifier.alpha(if (canSend) 1f else 0.4f).semantics { if (!canSend) disabled() }, small = true) {
                if (canSend) scope.launch {
                    sending = true
                    toast = try {
                        val n = s.sendTelegram()
                        if (n == 0) app.getString(R.string.shop_empty) else app.resources.getQuantityString(R.plurals.shop_tg_sent, n, n)
                    } catch (e: IOException) {
                        app.getString(if (e.message?.startsWith("HTTP 429") == true) R.string.shop_tg_recent else R.string.shop_tg_error)
                    }
                    sending = false
                }
            }
        }
        Box(Modifier.offset(24.dp, 112.dp).width(736.dp).height(664.dp).casaEnter()) {
            when {
                server == null && failed -> StateCard("cart", stringResource(R.string.shop_error), stringResource(R.string.shop_error_hint),
                    Modifier.align(Alignment.Center), stringResource(R.string.retry)) { scope.launch { s.sync(); failed = s.server.value == null } }
                server == null && queue.isEmpty() -> Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    repeat(5) { Skeleton(Modifier.fillMaxWidth().height(88.dp)) }
                }
                items.isEmpty() -> StateCard("cart", stringResource(R.string.shop_empty), stringResource(R.string.shop_empty_hint), Modifier.align(Alignment.Center))
                else -> LazyColumn(Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(bottom = 96.dp)) {
                    items(items, key = { it.uid }) { i ->
                        ShopRow(i, Modifier.animateItem(tween(200), tween(200), tween(200)),
                            { scope.launch { s.toggle(i) } }) { s.removeLater(i); removed = i }
                    }
                }
            }
            if (removed == null) cleared?.let { r ->
                Tile(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(80.dp), alpha = 0.85f) {
                    Row(Modifier.fillMaxSize().padding(start = 28.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                        T(pluralStringResource(R.plurals.shop_cleared, r.size, r.size), 28, Modifier.weight(1f), weight = 700)
                        CasaButton(stringResource(R.string.cancel)) {
                            scope.launch { toast = try { s.undoClear(); null } catch (e: IOException) { app.getString(R.string.shop_net_error) } }
                        }
                    }
                }
            }
            if (removed == null && cleared == null) toast?.let { msg ->
                Tile(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(80.dp), alpha = 0.85f) {
                    T(msg, 28, Modifier.align(Alignment.CenterStart).padding(start = 28.dp), weight = 700)
                }
            }
            removed?.let { r ->
                Tile(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(80.dp), alpha = 0.85f) {
                    Row(Modifier.fillMaxSize().padding(start = 28.dp, end = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                        T(stringResource(R.string.shop_removed, r.name), 28, Modifier.weight(1f), weight = 700)
                        CasaButton(stringResource(R.string.cancel)) { s.undoRemove(r); removed = null }
                    }
                }
            }
        }
        Column(Modifier.offset(776.dp, 112.dp).width(480.dp).height(664.dp).casaEnter(30), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            AddCard { name -> scope.launch { s.add(name) } }
            val open = items.filter { !it.done }.map { it.name.lowercase() }.toSet()
            val freq = frequent(counts.filterKeys { it.lowercase() !in open })
            if (freq.isNotEmpty()) {
                Label(stringResource(R.string.shop_frequent))
                @OptIn(ExperimentalLayoutApi::class)
                FlowRow(Modifier.offset(x = (-8).dp).heightIn(max = 352.dp).clipToBounds()) {
                    freq.forEach { f -> // 72 px chip in an 88 px hit area (PAGES-SPEC §0); the padding is the 16 px gap
                        Box(Modifier.combinedClickable(remember { MutableInteractionSource() }, null, role = Role.Button, onLongClickLabel = stringResource(R.string.shop_forget_label),
                            onLongClick = { haptic.performHapticFeedback(HapticFeedbackType.LongPress); forget = f }) { scope.launch { s.add(f) } }.padding(8.dp)) {
                            Tile(Modifier.height(72.dp), alpha = 0.42f, radius = 36) {
                                T("+ $f", 26, Modifier.align(Alignment.Center).padH(26), weight = 700)
                            }
                        }
                    }
                }
            }
            Box(Modifier.weight(1f))
            CasaButton(stringResource(R.string.shop_history), Modifier.offset(x = (-8).dp)) { showHistory = true }
            T(stringResource(R.string.shop_voice_hint), 24, weight = 500, color = LocalColors.current.dim, maxLines = 2)
        }
        if (confirm) CasaConfirm(stringResource(R.string.shop_clear_title), pluralStringResource(R.plurals.shop_clear_sub, doneN, doneN),
            stringResource(R.string.shop_clear_ok), { confirm = false }) { confirm = false; scope.launch { s.clearDone() } }
        if (confirmAll) CasaConfirm(pluralStringResource(R.plurals.shop_clear_all_title, items.size, items.size),
            stringResource(R.string.shop_clear_all_sub), stringResource(R.string.yes), { confirmAll = false }, stringResource(R.string.no)) {
            confirmAll = false
            scope.launch { try { s.clearAll() } catch (e: IOException) { toast = app.getString(R.string.shop_net_error) } }
        }
        forget?.let { f ->
            CasaConfirm(stringResource(R.string.shop_forget_title, f), stringResource(R.string.shop_forget_sub), stringResource(R.string.yes),
                { forget = null }, stringResource(R.string.no)) { forget = null; s.forget(f) }
        }
        if (showHistory) HistorySheet(s, app, { showHistory = false }) { msg -> showHistory = false; toast = msg }
    }
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
private fun ShopRow(i: ShopItem, modifier: Modifier, onToggle: () -> Unit, onRemove: () -> Unit) {
    val c = LocalColors.current
    val p by animateFloatAsState(if (i.done) 1f else 0f, tween(180), label = "check")
    val pending = i.uid.startsWith(LOCAL)
    val state = stringResource(if (i.done) R.string.shop_done_state else R.string.shop_open_state)
    val hint = stringResource(R.string.shop_row_hint)
    val shape = RoundedCornerShape(22.dp)
    Row(
        modifier.fillMaxWidth().height(88.dp).graphicsLayer { alpha = 1f - 0.55f * p }.clip(shape).background(Ink.copy(alpha = 0.38f))
            .border(1.dp, Color.White.copy(alpha = 0.18f), shape)
            .combinedClickable(remember { MutableInteractionSource() }, null, onLongClick = onRemove, onClick = onToggle)
            .semantics { role = Role.Checkbox; stateDescription = state; contentDescription = "${i.name}. $hint" }
            .padding(horizontal = 16.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(20.dp),
    ) {
        CheckCircle(p, if (pending) c.text.copy(alpha = 0.5f) else c.accent)
        T(i.name, 30, Modifier.weight(1f, fill = false).drawWithContent {
            drawContent()
            if (p > 0f) drawLine(c.text, Offset(0f, size.height / 2), Offset(size.width * p, size.height / 2), 3.dp.toPx(), StrokeCap.Round)
        }, weight = 600)
    }
}

/** 56 ø circle; [p] 0→1 fills it and scales the check .6→1. */
@Composable
private fun CheckCircle(p: Float, color: Color) = Canvas(Modifier.size(56.dp)) {
    val r = size.minDimension / 2
    drawCircle(color, r - 1.5.dp.toPx(), style = Stroke(3.dp.toPx()))
    if (p <= 0f) return@Canvas
    drawCircle(color.copy(alpha = p), r)
    val k = 0.6f + 0.4f * p
    val path = Path().apply {
        moveTo(center.x - r * 0.42f * k, center.y + r * 0.02f * k)
        lineTo(center.x - r * 0.12f * k, center.y + r * 0.32f * k)
        lineTo(center.x + r * 0.44f * k, center.y - r * 0.30f * k)
    }
    drawPath(path, Ink.copy(alpha = p), style = Stroke(4.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
}

@Composable
private fun AddCard(onAdd: (String) -> Unit) {
    val c = LocalColors.current
    var text by remember { mutableStateOf("") }
    val kb = LocalSoftwareKeyboardController.current
    val submit = { cleanName(text)?.let { onAdd(it); text = "" }; Unit }
    Tile(Modifier.fillMaxWidth().height(160.dp), alpha = 0.42f) {
        Column(Modifier.padding(horizontal = 20.dp, vertical = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Label(stringResource(R.string.shop_new), c.accent)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Box(Modifier.weight(1f).height(88.dp).clip(RoundedCornerShape(16.dp)).background(Ink.copy(alpha = 0.5f))
                    .border(1.dp, Color.White.copy(alpha = 0.2f), RoundedCornerShape(16.dp)).padding(horizontal = 18.dp), contentAlignment = Alignment.CenterStart) {
                    if (text.isEmpty()) T(stringResource(R.string.shop_field_hint), 30, weight = 500, color = c.faint.copy(alpha = 0.5f))
                    BasicTextField(
                        text, { if (it.length <= 60) text = it }, Modifier.fillMaxWidth(), singleLine = true,
                        textStyle = TextStyle(color = c.text, fontSize = 30.sp, fontFamily = Manrope, fontWeight = FontWeight(600)),
                        cursorBrush = SolidColor(c.accent),
                        keyboardOptions = KeyboardOptions(KeyboardCapitalization.None, imeAction = ImeAction.Done),
                        keyboardActions = KeyboardActions(onDone = { submit(); kb?.hide() }),
                    )
                }
                Box(Modifier.height(88.dp).clip(RoundedCornerShape(44.dp)).background(c.accent)
                    .clickable(remember { MutableInteractionSource() }, null, role = Role.Button, onClick = submit).padH(28), contentAlignment = Alignment.Center) {
                    T(stringResource(R.string.shop_add), 28, weight = 800, color = Ink)
                }
            }
        }
    }
}

/** The lists sent to Telegram (HANDOFF §12v), newest first: tap one to see it, then put it back on the list or send it again. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun HistorySheet(s: ShoppingStore, app: App, onClose: () -> Unit, onDone: (String) -> Unit) {
    val c = LocalColors.current
    val list by s.history.collectAsState()
    var failed by remember { mutableStateOf(false) }
    var open by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    LaunchedEffect(Unit) { failed = runCatching { s.loadHistory() }.isFailure && s.history.value == null }
    val run = { work: suspend () -> String -> if (!busy) scope.launch { busy = true; onDone(try { work() } catch (e: IOException) {
        app.getString(if (e.message?.startsWith("HTTP 429") == true) R.string.shop_tg_recent else R.string.shop_net_error) }); busy = false } }
    Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.55f)).clickable(remember { MutableInteractionSource() }, null, onClick = onClose)) {
        Tile(Modifier.align(Alignment.Center).width(1040.dp).height(680.dp).clickable(remember { MutableInteractionSource() }, null) {}, alpha = 0.9f) {
            Column(Modifier.padding(start = 32.dp, end = 24.dp, top = 20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    T(stringResource(R.string.shop_history_title), 34, Modifier.weight(1f), weight = 800)
                    CasaButton(stringResource(R.string.close), onClick = onClose)
                }
                val l = list
                when {
                    l == null && failed -> T(stringResource(R.string.shop_net_error), 28, color = c.dim)
                    l == null -> repeat(4) { Skeleton(Modifier.fillMaxWidth().height(88.dp)) }
                    l.isEmpty() -> T(stringResource(R.string.shop_history_empty), 28, color = c.dim, maxLines = 2)
                    else -> LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(bottom = 24.dp)) {
                        items(l, key = { it.id }) { e ->
                            val expanded = open == e.id
                            Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(22.dp)).background(Ink.copy(alpha = 0.38f))
                                .border(1.dp, Color.White.copy(alpha = 0.18f), RoundedCornerShape(22.dp))) {
                                Row(Modifier.fillMaxWidth().height(88.dp).clickable(remember { MutableInteractionSource() }, null, role = Role.Button) {
                                    open = if (expanded) null else e.id
                                }.padding(horizontal = 24.dp), verticalAlignment = Alignment.CenterVertically) {
                                    T(sentWhen(e.ts, app.zone()) + " · " + pluralStringResource(R.plurals.shop_things, e.items.size, e.items.size),
                                        30, Modifier.weight(1f), weight = 700)
                                    T(if (expanded) "‹" else "›", 34, weight = 700, color = c.accent)
                                }
                                if (expanded) Column(Modifier.padding(start = 24.dp, end = 16.dp, bottom = 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                    T(e.items.joinToString(" · ") { it.name }, 26, weight = 500, color = c.dim, maxLines = 6)
                                    FlowRow(Modifier.offset(x = (-8).dp)) {
                                        CasaButton(stringResource(R.string.shop_readd)) {
                                            run {
                                                val (n, _) = s.readd(e.id)
                                                if (n == 0) app.getString(R.string.shop_readd_none) else app.resources.getQuantityString(R.plurals.shop_readded, n, n)
                                            }
                                        }
                                        CasaButton(stringResource(R.string.shop_resend)) {
                                            run { s.resend(e.id).let { n -> app.resources.getQuantityString(R.plurals.shop_tg_sent, n, n) } }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------- shared by Spesa and Scene

@Composable
internal fun CasaChip(text: String, color: Color) =
    Box(Modifier.height(44.dp).clip(RoundedCornerShape(22.dp)).background(color.copy(alpha = 0.18f)).padH(20), contentAlignment = Alignment.Center) {
        T(text, 22, weight = 700, color = color)
    }

/** Lime outline with an α .12 fill (PAGES-SPEC §0 secondary action); 72 px visible in an 88 px hit area. */
@Composable
internal fun CasaButton(text: String, modifier: Modifier = Modifier, small: Boolean = false, onClick: () -> Unit) {
    val c = LocalColors.current
    val shape = RoundedCornerShape(36.dp)
    Box(modifier.clickable(remember { MutableInteractionSource() }, null, role = Role.Button, onClick = onClick).padding(if (small) PaddingValues(vertical = 19.dp) else PaddingValues(8.dp))) { // small: 50 px in an 88 px tall header hit area
        Box(Modifier.height(if (small) 50.dp else 72.dp).clip(shape).background(c.accent.copy(alpha = 0.12f)).border(2.dp, c.accent, shape).padH(if (small) 22 else 32),
            contentAlignment = Alignment.Center) { T(text, if (small) 22 else 28, weight = 800, color = c.accent) }
    }
}

@Composable
internal fun CasaConfirm(title: String, sub: String, ok: String, onCancel: () -> Unit, no: String? = null, onOk: () -> Unit) =
    Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.55f)).clickable(remember { MutableInteractionSource() }, null, onClick = onCancel)) {
        Tile(Modifier.align(Alignment.Center).width(640.dp).clickable(remember { MutableInteractionSource() }, null) {}, alpha = 0.88f) {
            Column(Modifier.padding(36.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                T(title, 36, weight = 800, maxLines = 2)
                T(sub, 26, weight = 500, color = LocalColors.current.dim, maxLines = 3)
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End)) {
                    CasaButton(no ?: stringResource(R.string.cancel), onClick = onCancel)
                    PrimaryButton(ok, onClick = onOk)
                }
            }
        }
    }

/** Page entrance (PAGES-SPEC §0): 250 ms fade + 12 px rise, after [delayMs]. */
@Composable
internal fun Modifier.casaEnter(delayMs: Int = 0): Modifier {
    val a = remember { Animatable(0f) }
    LaunchedEffect(Unit) { delay(delayMs.toLong()); a.animateTo(1f, tween(250)) }
    return graphicsLayer { alpha = a.value; translationY = (1 - a.value) * 12.dp.toPx() }
}

