package it.cyberzec.cybertick

import android.content.Context
import android.graphics.BitmapFactory
import android.util.Log
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asAndroidBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.core.content.edit
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.job
import kotlinx.coroutines.launch
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.ConnectionPool
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.roundToLong

// Ricette (PAGES-SPEC §1): cucina-app's /api/v1/recipes, cached on disk so an opened recipe still renders offline.

@Serializable
data class RecipeSummary(
    val id: String, val title: String, val servings: Int = 4, @SerialName("total_min") val totalMin: Int? = null,
    @SerialName("image_url") val imageUrl: String? = null, @SerialName("has_video") val hasVideo: Boolean = false,
    val thumb: String? = null, // the cover at 320 px, a served path (§12ah); a server without it: the cover itself
)

@Serializable
private data class RecipeList(val recipes: List<RecipeSummary> = emptyList())

@Serializable
data class Ingredient(val text: String, val qty: Double? = null, val unit: String = "", val name: String = "")

@Serializable
data class Step(
    val text: String, @SerialName("timer_s") val timerS: Int? = null, @SerialName("video_at_s") val videoAtS: Int? = null,
    val image: String? = null, // the step's first photo, a served path ("/api/v1/recipes/media/<id>.s1.1.webp", HANDOFF §12ac)
    val images: List<String> = emptyList(), // all of them (1-4), in order
) {
    val photos get() = images.ifEmpty { listOfNotNull(image) }.take(4)
}

@Serializable
data class RecipeVideo(val kind: String, val url: String)

@Serializable
data class Recipe(
    val id: String, val title: String, val servings: Int = 4, @SerialName("total_min") val totalMin: Int? = null,
    val image: String? = null, @SerialName("source_url") val sourceUrl: String? = null, val video: RecipeVideo? = null,
    val ingredients: List<Ingredient> = emptyList(), val steps: List<Step> = emptyList(),
    val site: String? = null, // found on a site by voice (cucina-app recipe_search, §12ae): its name, e.g. GialloZafferano
)

/** What is being cooked: shared by the page and the recipe_step voice tool. [step] is 0-based. */
data class Cooking(val recipe: Recipe, val step: Int, val servings: Int)

/** [d] steps on, within the steps there are (none yet while a voice recipe is written: step 1); servings and recipe kept. */
fun Cooking.moved(d: Int) = copy(step = (step + d).coerceIn(0, (recipe.steps.size - 1).coerceAtLeast(0)))

@Serializable
private data class Session(val id: String, val step: Int, val servings: Int, val at: Long, val open: Boolean)

/** Data from the server, or the cached copy with [offlineSince] = the cache's time (0 = fresh). */
data class Loaded<T>(val value: T, val offlineSince: Long = 0)

class RecipeStore(private val app: App) {
    private val dir = File(app.filesDir, "recipes").apply { mkdirs() }
    private val prefs = app.getSharedPreferences("recipes", Context.MODE_PRIVATE)
    private val images = object : android.util.LruCache<String, ImageBitmap>(16 shl 20) { // bytes of decoded pixels
        override fun sizeOf(key: String, value: ImageBitmap) = value.asAndroidBitmap().byteCount
    }
    val cooking = MutableStateFlow<Cooking?>(null)
    /** A recipe the voice asked for (open_recipe); the page opens it and clears this. */
    val openRequest = MutableStateFlow<String?>(null)
    /** The recipe asked by voice (show_recipe, §12aa), written line by line by the model; on the server only once saved. */
    private var temp: Recipe? = null
    /** While the model writes [temp]: "" = writing, else why it failed (Italian); null = done, or nothing asked. */
    val writing = MutableStateFlow<String?>(null)
    private var job: Job? = null
    private var asked = ""
    /** A saved recipe written by ChatGPT (no photos) that the site's version, once saved, takes the place of (§12ae). */
    var replaces: String? = null
        private set
    /** Cooking mode's big ingredient list is up (the button, or the voice: recipe_step "ingredients"). */
    val ingredientsShown = MutableStateFlow(false)

    /** The list; throws only when the server is down and nothing is cached. [quick]: see [cached]. */
    suspend fun list(quick: Boolean = true): Loaded<List<RecipeSummary>> = cached("list.json", "api/v1/recipes", quick)
        .let { (raw, since) -> Loaded(json.decodeFromString<RecipeList>(raw).recipes, since) }
        .also { if (it.offlineSince == 0L) withContext(Dispatchers.IO) { tidy(it.value.map { r -> r.id }.toSet()) } }

    /** The list as last downloaded, without asking the server: the voice tool opens the page before any network wait. */
    suspend fun cachedList(): List<RecipeSummary> = withContext(Dispatchers.IO) { json.decodeFromString<RecipeList>(File(dir, "list.json").readText()).recipes }

    suspend fun recipe(id: String, quick: Boolean = true): Loaded<Recipe> = if (id == TEMP) Loaded(temp ?: withContext(Dispatchers.IO) {
        json.decodeFromString<Recipe>(File(dir, "$TEMP.json").readText()) // throws when gone: the page says so
    }.also { temp = it }) else cached("$id.json", "api/v1/recipes/$id", quick)
        .let { (raw, since) -> Loaded(json.decodeFromString<Recipe>(raw), since) }

    /** A step's photo ([Step.image], a served path; also a list's thumb), kept on disk the same way. */
    suspend fun stepImage(path: String, maxW: Int): ImageBitmap? = picture(served(path), path.trimStart('/'), maxW)

    /** [stepImage] if it is decoded already: a swipe to a prefetched step shows its photo in the first frame. */
    fun cachedImage(path: String, maxW: Int): ImageBitmap? = images.get("${served(path).name}@$maxW")

    /** The cover's served path: [image] is "<id>.<hash>.webp" in the json (media/), so a new cover is a new file name and is fetched again. */
    private fun coverPath(id: String, image: String) = coverPathOf(id, image)

    /** The file of a served path: media/ keeps its name ("step-<id>.s1.1.webp"), a cover's URL becomes "step-<id>_image". */
    private fun served(path: String) =
        File(dir, "step-" + path.trimStart('/').removePrefix("api/v1/recipes/").removePrefix("media/").replace(Regex("[^A-Za-z0-9._-]"), "_"))

    private suspend fun picture(f: File, path: String, maxW: Int): ImageBitmap? = images.get("${f.name}@$maxW") ?: withContext(Dispatchers.IO) {
        if (!download(f, path)) return@withContext null
        runCatching { decode(f.readBytes(), maxW) }.onFailure { Log.i(TAG, "image ${f.name}: ${it.message}") }.getOrNull()?.also { images.put("${f.name}@$maxW", it) }
    }

    /** [f] on disk ([path] downloaded if it is not), its time touched: the cache drops the least used first. Blocking. */
    private fun download(f: File, path: String): Boolean = runCatching {
        if (f.exists()) f.setLastModified(System.currentTimeMillis()) else write(f, app.hub.api().bytes(path))
    }.onFailure { Log.i(TAG, "image ${f.name}: ${it.message}") }.isSuccess

    /**
     * Every photo of [r] (its steps from the one on screen on, then the cover) to disk, two at a time: a Wi-Fi that drops
     * while cooking leaves no step without its photo. Returns how many it could not get.
     */
    suspend fun prefetch(r: Recipe): Int = withContext(Dispatchers.IO) {
        val at = cooking.value?.takeIf { it.recipe.id == r.id }?.step ?: 0
        val steps = r.steps.indices.sortedBy { (it - at).mod(r.steps.size) }
        val cover = r.image?.let { coverPath(r.id, it) }?.let { served(it) to it.trimStart('/') }
        val todo = java.util.concurrent.ConcurrentLinkedQueue(steps.flatMap { r.steps[it].photos }.distinct().map { served(it) to it.trimStart('/') } + listOfNotNull(cover))
        val missing = java.util.concurrent.atomic.AtomicInteger()
        coroutineScope { repeat(2) { launch { while (true) { val (f, p) = todo.poll() ?: break; if (!download(f, p)) missing.incrementAndGet() } } } }
        missing.get()
    }

    /** The photos of step [i] decoded at the sizes cooking mode draws them ([photoWidths]), ready before a swipe gets there. */
    suspend fun warm(r: Recipe, i: Int) {
        val photos = r.steps.getOrNull(i)?.photos ?: return
        photos.zip(photoWidths(photos.size)).forEach { (p, w) -> stepImage(p, w) }
    }

    /**
     * While [id] is open in cooking mode: its photos to disk ([prefetch]) and, while the page shows the offline copy
     * ([offline] > 0) or photos are still missing (the server adds them after an import, for up to a minute), its json again
     * every 4 s with the usual timeouts. [onFresh]: the server answered, the copy on screen is current. [onGone]: the server says 404
     * (the recipe was deleted there): the loop ends, the page closes and says so.
     */
    suspend fun keepFresh(id: String, offline: Long, onGone: () -> Unit = {}, onFresh: () -> Unit) {
        var since = offline
        val t0 = System.currentTimeMillis()
        while (true) {
            val r = cooking.value?.recipe?.takeIf { it.id == id } ?: return
            val missing = prefetch(r)
            val photosToCome = (missing > 0 || r.steps.any { it.photos.isEmpty() }) && System.currentTimeMillis() - t0 < 60_000
            if (since == 0L && !photosToCome) return
            delay(4_000)
            if (id == TEMP) continue // a voice or site recipe has no json on the server: only its photos to wait for
            val fresh = runCatching { recipe(id, quick = false) }.onFailure {
                if (isGone(it)) { close(clear = true); dir.listFiles()?.filter { f -> owner(f.name) == id }?.forEach { f -> f.delete() }; onGone(); return }
            }.getOrNull() ?: continue
            if (fresh.offlineSince == 0L && since > 0) { since = 0; onFresh() }
            cooking.value?.takeIf { it.recipe.id == id && it.recipe != fresh.value }?.let { cooking.value = it.copy(recipe = fresh.value).moved(0) }
        }
    }

    /**
     * After a fresh list: the files of recipes no longer on the server, a site's photos older than a day (the server keeps them
     * that long), then the least used photos while the cache is over [CAP]. The json files and the voice recipe stay.
     */
    private fun tidy(ids: Set<String>) {
        val now = System.currentTimeMillis()
        val (gone, kept) = dir.listFiles().orEmpty().partition { f ->
            val id = owner(f.name)
            when {
                f.name == "list.json" || f.name == "$TEMP.json" -> false
                f.name.endsWith(".img") -> true // the old "<id>.img" covers (v29): never refreshed, now named by their hash
                f.name.endsWith(".tmp") -> now - f.lastModified() > 3_600_000 // a write cut by a kill
                id.startsWith("web-") -> now - f.lastModified() > 86_400_000
                else -> id !in ids
            }
        }
        gone.forEach { it.delete() }
        var total = kept.sumOf { it.length() }
        kept.filter { !it.name.endsWith(".json") }.sortedBy { it.lastModified() }.forEach { if (total > CAP) { total -= it.length(); it.delete() } }
        if (gone.isNotEmpty()) Log.i(TAG, "cache: ${gone.size} files of gone recipes dropped, ${total / 1024} KB kept")
    }

    /** Deletes a saved recipe on the server (its photos go with it there) and here. */
    suspend fun delete(id: String) {
        withContext(Dispatchers.IO) {
            app.hub.api().post("api/v1/recipes/$id/delete")
            dir.listFiles()?.filter { owner(it.name) == id }?.forEach { it.delete() }
        }
        if (session()?.id == id) close(clear = true)
        runCatching { list() }
    }

    /**
     * "Come si fa il ragù?" (show_recipe): cooking mode opens at once on [name] with nothing in it, and the model's lines
     * (ehigpt-bridge /v1/recipe) fill in the ingredients and the steps as they are written. Replaces any earlier one.
     */
    fun ask(name: String, replaces: String? = null) {
        job?.cancel()
        close(clear = true) // a new one starts at step 1, not at the last one's step
        asked = name.trim()
        this.replaces = replaces
        temp = Recipe(TEMP, asked.replaceFirstChar { it.titlecase() }, 4)
        writing.value = ""
        open(temp!!)
        val t0 = System.currentTimeMillis()
        Log.i(TAG, "ask: cooking mode open") // timings only, never the dish (as VoicePipeline keeps the text out of release logs)
        job = app.scope.launch {
            withContext(Dispatchers.IO) { File(dir, "$TEMP.json").delete() } // a kill while this one comes must not reopen the last one
            // §12ae: a real site first (one search, one page, ~1.5 s; its photos come after); the model only when nothing is found
            val web = runCatching {
                withContext(Dispatchers.IO) { json.decodeFromString<Recipe>(app.hub.api().post("api/v1/recipes/web", JsonObject(mapOf("name" to JsonPrimitive(asked))).toString())) }
            }.onFailure { if (it is CancellationException) throw it; Log.i(TAG, "ask: web ${it.message}") }.getOrNull()
            if (web != null) {
                Log.i(TAG, "ask: web recipe +${System.currentTimeMillis() - t0} ms, ${web.ingredients.size} ingredients, ${web.steps.size} steps, ${web.steps.sumOf { it.photos.size }} photos")
                show(web.copy(id = TEMP))
                writing.value = null
                withContext(Dispatchers.IO) { runCatching { write(File(dir, "$TEMP.json"), json.encodeToString(Recipe.serializer(), temp!!).toByteArray()) } }
                return@launch
            }
            if (replaces != null) { // not on the sites: the saved one, as before §12ae
                writing.value = null
                close(clear = true)
                openRequest.value = replaces
                return@launch
            }
            var complete = false // the bridge's last line is "F": without it the recipe was cut, never saved as if whole
            val failed = try {
                stream(asked) { line ->
                    withContext(Dispatchers.Main) {
                        if (line.trim() == "F") { complete = true; return@withContext }
                        val before = temp ?: return@withContext
                        show(recipeLine(before, line))
                        if (before.ingredients.isEmpty() && temp!!.ingredients.isNotEmpty()) Log.i(TAG, "ask: first ingredient +${System.currentTimeMillis() - t0} ms")
                        if (before.steps.isEmpty() && temp!!.steps.isNotEmpty()) Log.i(TAG, "ask: first step +${System.currentTimeMillis() - t0} ms")
                    }
                }
                Log.i(TAG, "ask: done +${System.currentTimeMillis() - t0} ms, ${temp?.ingredients?.size} ingredients, ${temp?.steps?.size} steps")
                if (temp?.steps.isNullOrEmpty()) "Non ho trovato una ricetta per «$asked»" else if (!complete) CUT else null
            } catch (e: CancellationException) {
                throw e
            } catch (e: IOException) {
                ensureActive() // cancelled by a new ask: its call was cut on purpose, nothing to report
                Log.i(TAG, "ask: ${e.message}")
                if (temp?.steps.isNullOrEmpty()) "Non riesco a scrivere la ricetta adesso" else CUT // a cut after some steps keeps them, as incomplete
            }
            writing.value = failed
            temp?.let { t -> withContext(Dispatchers.IO) { runCatching { write(File(dir, "$TEMP.json"), json.encodeToString(Recipe.serializer(), t).toByteArray()) } } }
        }
    }

    /** The last voice recipe again (after a failure). */
    fun retry() { if (asked.isNotEmpty()) ask(asked) }

    private fun show(r: Recipe) {
        temp = r
        // a site's recipe is for its own people (the Norma for 6): it starts there, not at the 4 the page opened with
        cooking.value?.takeIf { it.recipe.id == TEMP }?.let { cooking.value = it.copy(recipe = r, servings = if (r.servings != it.recipe.servings) r.servings else it.servings) }
    }

    private suspend fun stream(name: String, onLine: suspend (String) -> Unit) = withContext(Dispatchers.IO) {
        val v = app.hub.profile.value.voice ?: throw IOException("voice not configured")
        val url = v.llmUrl.substringBefore("/v1/") + "/v1/recipe"
        val body = JsonObject(mapOf("name" to JsonPrimitive(name))).toString().toRequestBody("application/json".toMediaType())
        var key = app.hub.voiceKey.value
        for (attempt in 0..1) {
            val call = BRIDGE.newCall(Request.Builder().url(url).header("Authorization", "Bearer $key").post(body).build())
            val gone = coroutineContext.job.invokeOnCompletion { call.cancel() } // a new ask, or leaving: the socket closes at once
            var again = false
            call.execute().use { r ->
                if (r.code == 401 && attempt == 0) { key = app.voice.adoptFreshKey() ?: throw IOException("HTTP 401"); again = true }
                else {
                    if (!r.isSuccessful) throw IOException("HTTP ${r.code}")
                    val src = r.body!!.source()
                    while (true) onLine(src.readUtf8Line() ?: break)
                }
            }
            gone.dispose()
            if (!again) break
        }
    }

    /** Keeps the voice recipe in the server's book; on screen the saved copy takes its place, at the same step. */
    suspend fun save(): Result<Recipe> = runCatching {
        val r = temp ?: throw IOException("nothing to save")
        val saved = json.decodeFromString<Recipe>(withContext(Dispatchers.IO) {
            if (r.sourceUrl == null) app.hub.api().post("api/v1/recipes/save", json.encodeToString(Recipe.serializer(), r))
            else app.hub.api().post("api/v1/recipes/web/save", JsonObject(mapOf("url" to JsonPrimitive(r.sourceUrl), "replaces" to JsonPrimitive(replaces))).toString()) // with its photos (§12ae)
        })
        replaces?.takeIf { r.sourceUrl != null }?.let { old -> withContext(Dispatchers.IO) { File(dir, "$old.json").delete() } }
        replaces = null
        if (temp === r) { // a new ask while saving keeps its own
            temp = null
            withContext(Dispatchers.IO) { File(dir, "$TEMP.json").delete() }
        }
        cooking.value?.takeIf { it.recipe === r }?.let { set(it.copy(recipe = saved)) }
        runCatching { list() }
        saved
    }.onFailure { Log.i(TAG, "save: ${it.message}") }

    /** Opens [r], resuming its step and servings if it was being cooked in the last 12 h. */
    fun open(r: Recipe): Cooking {
        val s = session()?.takeIf { it.id == r.id && System.currentTimeMillis() - it.at < RESUME_MS }
        return Cooking(r, (s?.step ?: 0).coerceIn(0, (r.steps.size - 1).coerceAtLeast(0)), (s?.servings ?: r.servings).coerceIn(1, MAX_SERVINGS))
            .also { set(it) }
    }

    /** A step forward or back from what is on screen now (a swipe's handler outlives the composition that made it). */
    fun move(d: Int) { cooking.value?.let { set(it.moved(d)) } }

    fun set(c: Cooking) {
        cooking.value = c
        prefs.edit { putString("session", json.encodeToString(Session.serializer(), Session(c.recipe.id, c.step, c.servings, System.currentTimeMillis(), true))) }
    }

    /** Leaving cooking mode: the step and servings are kept, but the page no longer reopens it on its own. */
    fun close(clear: Boolean = false) {
        cooking.value = null
        val s = session() ?: return
        prefs.edit { if (clear) remove("session") else putString("session", json.encodeToString(Session.serializer(), s.copy(open = false))) }
    }

    /** The recipe to reopen when the page comes back (cooked in the last 12 h and not closed). */
    fun resumable(): String? = session()?.takeIf { it.open && System.currentTimeMillis() - it.at < RESUME_MS }?.id

    private fun session() = runCatching { json.decodeFromString(Session.serializer(), prefs.getString("session", null)!!) }.getOrNull()

    /**
     * Server first; on failure the cached file with its time. With a copy on disk and [quick] the server gets 1 s to connect and 2 s
     * in all, not 4 and 8: unreachable, the copy is up at once (the page then refreshes it in the background with quick = false).
     */
    private suspend fun cached(name: String, path: String, quick: Boolean): Pair<String, Long> = withContext(Dispatchers.IO) {
        val f = File(dir, name)
        try {
            val api = if (quick && f.exists()) Api(app.hub.server, app.hub.token, QUICK) else app.hub.api()
            api.call(api.get(path)).also { write(f, it.toByteArray()) } to 0L
        } catch (e: IOException) {
            Log.i(TAG, "$name: ${e.message}")
            if (isGone(e)) f.delete() // deleted on the server: no stale copy to fall back on
            if (!f.exists() || isGone(e)) throw e
            f.readText() to f.lastModified()
        }
    }

    private fun write(f: File, b: ByteArray) {
        val tmp = File.createTempFile(f.name, ".tmp", dir) // its own: a prefetch and the page may fetch the same photo at once
        tmp.writeBytes(b)
        if (!tmp.renameTo(f)) { tmp.delete(); throw IOException("cache write ${f.name}") }
    }

    companion object {
        private const val TAG = "Recipes"
        const val CUT = "La ricetta si è interrotta: riprova"
        /** The server's own limit on a recipe's persone (cucina-app recipes.first_int). */
        const val MAX_SERVINGS = 100
        const val RESUME_MS = 12 * 3_600_000L
        /** The voice recipe's id: never a server id (those are [a-z0-9-]). */
        const val TEMP = "voce_"
        /** The photo cache on disk; the least used go first beyond it. */
        const val CAP = 50L shl 20
        // On the LAN a connection takes 4-16 ms (spikes ~100 ms), a json 20-30 ms; a dead server is only known from the timeout.
        // The whole call too: since §12ah cucina-app keeps connections alive, and a pooled one to a gone server fails on the read.
        private val QUICK = Api.client.newBuilder().connectTimeout(1, TimeUnit.SECONDS).callTimeout(2, TimeUnit.SECONDS).build()

        /** The recipe a cache file belongs to: "ragu.json", "ragu.img", "step-ragu.s1.1.webp", "step-ragu_image" -> ragu (ids are [a-z0-9-]). */
        /** A recipe's cover as a served path: "/…" as is; "<id>.<hash>.webp" -> media/ (the hash is the cache key); no hash (old server) -> /image. */
        fun coverPathOf(id: String, image: String) = when {
            image.startsWith("/") -> image
            Regex("\\.[0-9a-f]{6,}\\.[a-z]+$").containsMatchIn(image) -> "/api/v1/recipes/media/${image.substringAfterLast('/')}"
            else -> "/api/v1/recipes/$id/image"
        }

        /** The server answered 404: the recipe is gone there. */
        fun isGone(e: Throwable) = e is IOException && e.message?.startsWith("HTTP 404") == true

        fun owner(file: String) = file.removePrefix("step-").substringBefore('.').substringBefore('_')
        // The model writes for ~5-10 s; a POST is never replayed (a second recipe would cost a second ChatGPT turn).
        private val BRIDGE = Api.client.newBuilder().retryOnConnectionFailure(false).connectionPool(ConnectionPool(0, 1, TimeUnit.SECONDS))
            .readTimeout(25, TimeUnit.SECONDS).callTimeout(90, TimeUnit.SECONDS).build()

        private fun decode(b: ByteArray, maxW: Int): ImageBitmap? {
            val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
            BitmapFactory.decodeByteArray(b, 0, b.size, o)
            var sample = 1
            while (o.outWidth / (sample * 2) >= maxW) sample *= 2
            return BitmapFactory.decodeByteArray(b, 0, b.size, BitmapFactory.Options().apply { inSampleSize = sample })?.asImageBitmap()
        }
    }
}

/**
 * runCatching that lets a cancellation through: a coroutine cancelled half-way (a LaunchedEffect whose key changed) must not
 * act on it as a failure. §12ao: the page's open was cancelled by the voice request and said «Ricetta non disponibile».
 */
suspend fun <T> attempt(block: suspend () -> T): Result<T> =
    try { Result.success(block()) } catch (e: CancellationException) { throw e } catch (e: Throwable) { Result.failure(e) }

private var store: RecipeStore? = null

/** Is a recipe open in cooking mode (any thread; never makes the store). */
fun cookingNow(): Boolean = store?.cooking?.value != null

/** The process-wide store (main thread). */
fun recipeStore(app: App): RecipeStore = store ?: RecipeStore(app).also { store = it }

// ---------------------------------------------------------------- scaling

private val FRACTIONS = listOf(0.0 to "", 0.25 to "¼", 1 / 3.0 to "⅓", 0.5 to "½", 2 / 3.0 to "⅔", 0.75 to "¾", 1.0 to "")

/** [v] to the nearest of ¼ ⅓ ½ ⅔ ¾ (or a whole one), e.g. 1.99 -> "2", 0.3 -> "⅓". */
fun fmtQty(v: Double): String {
    val whole = floor(v).toLong()
    val (at, sym) = FRACTIONS.minByOrNull { abs(it.first - (v - whole)) }!!
    val n = if (at == 1.0) whole + 1 else whole
    return if (n == 0L && sym.isNotEmpty()) sym else "$n$sym"
}

/** [v] as written: a whole number, a fraction it is (⅓ = 0.333), else up to two decimals with the Italian comma: 0,1 · 0,25 · 1,2. */
fun plainQty(v: Double): String {
    val whole = floor(v + 0.005).toLong()
    if (abs(v - whole) < 0.005) return "$whole"
    if (FRACTIONS.any { (at, sym) -> sym.isNotEmpty() && abs(v - floor(v) - at) < 0.01 }) return fmtQty(v)
    return decimal(v)
}

private fun decimal(v: Double) = "%.2f".format(java.util.Locale.ROOT, v).trimEnd('0').trimEnd('.').replace('.', ',')

// Weights and volumes: the unit and its size in grams or millilitres ("kg" under a kilo becomes grams)
private val METRIC = mapOf("g" to ("g" to 1), "gr" to ("gr" to 1), "grammi" to ("g" to 1), "kg" to ("g" to 1000), "ml" to ("ml" to 1),
    "cl" to ("ml" to 10), "dl" to ("ml" to 100), "l" to ("ml" to 1000), "lt" to ("ml" to 1000), "litro" to ("ml" to 1000), "litri" to ("ml" to 1000))
// Counted whole, never "3¼ uova" or half a clove
private val WHOLE = ("uova uovo tuorli tuorlo albumi albume spicchi spicchio foglie foglia fette fetta savoiardi biscotti pezzi pezzo " +
    "bustine bustina rametti rametto chiodi bacche cubetti dadi dado").split(' ').toSet()
// Vague by nature: a pinch of salt or a few drops do not double with the guests; left as written
private val VAGUE = "pizzico pizzichi goccia gocce ciuffo ciuffi mazzetto mazzetti manciata manciate".split(' ').toSet()
// Halves make sense at any size
private val SPOONS = "cucchiaio cucchiai cucchiaino cucchiaini bicchiere bicchieri tazza tazze tazzina tazzine".split(' ').toSet()
// singular -> plural of the counted things and the measures: "1 foglia", "8 foglie", "½ cucchiaio", "1½ cucchiai"
private val PLURALS = mapOf("uovo" to "uova", "tuorlo" to "tuorli", "albume" to "albumi", "foglia" to "foglie", "spicchio" to "spicchi",
    "fetta" to "fette", "pezzo" to "pezzi", "bustina" to "bustine", "rametto" to "rametti", "savoiardo" to "savoiardi", "biscotto" to "biscotti",
    "cubetto" to "cubetti", "cucchiaio" to "cucchiai", "cucchiaino" to "cucchiaini", "bicchiere" to "bicchieri", "tazza" to "tazze", "tazzina" to "tazzine")
private val SINGULARS = PLURALS.entries.associate { it.value to it.key }

/** The first word of [s] in its singular ([many] false) or plural form when it is one of [PLURALS]; capitals kept. */
private fun agree(s: String, many: Boolean): String {
    val m = Regex("^\\p{L}+").find(s) ?: return s
    val w = m.value.lowercase()
    val to = (if (many) PLURALS[w] else SINGULARS[w]) ?: return s
    return (if (m.value[0].isUpperCase()) to.replaceFirstChar { it.uppercase() } else to) + s.substring(m.value.length)
}

/** An ingredient's amount as shown, and whether it is more than one (for the plural of its unit and name). */
private class Shown(val text: String, val many: Boolean)

private fun Ingredient.shown(base: Int, servings: Int): Shown? {
    val q = qty ?: return null
    fun out(n: String, many: Boolean, u: String) = Shown(n + if (u.isNotEmpty()) " " + agree(u, many) else "", many)
    if (servings == base) return out(plainQty(q), q > 1.0001, unit) // nothing to scale: as written (0,1 kg stays 0,1 kg)
    val v = q * servings / base.coerceAtLeast(1)
    METRIC[fold(unit).trimEnd('.')]?.let { (small, k) ->
        val x = v * k
        if (k == 1000 && x >= 1000) return out(fmtQty(Math.round(x / 250) / 4.0), true, unit)
        // Under 1 g (ml) the decimal, not 1: 2 g of yeast for 8 is 0,25 g for 1, never 1 g (4 times too much). "Un pizzico" would be
        // vaguer and read badly before the name ("un pizzico lievito"); a 0,1 g scale or the tip of a knife does 0,25 g.
        if (x < 1) return Shown(decimal(Math.round(x * 20).coerceAtLeast(1) / 20.0) + " " + if (k == 1) unit else small, false)
        val step = if (x < 10) 1 else if (x < 100) 5 else 10
        return Shown("${Math.round(x / step) * step} " + if (k == 1) unit else small, true)
    }
    val words = wordsOf("$unit ${name.ifBlank { text }}").take(3)
    if (words.any { it in VAGUE }) return out(plainQty(q), q > 1.0001, unit)
    val whole = words.any { it in WHOLE } || v >= (if (words.any { it in SPOONS }) 10 else 3)
    val t = if (whole) Math.round(v).coerceAtLeast(1L).toString() else fmtQty(v.coerceAtLeast(0.25)) // never rounds to nothing
    return out(t, t !in ONE_OR_LESS, unit)
}

private val ONE_OR_LESS = setOf("¼", "⅓", "½", "⅔", "¾", "1")

/**
 * The amount as shown for [servings] (the recipe is for [base]), e.g. "750 g"; null for "q.b." and the like (the text stays).
 * As written for [base] (0,1 kg, ⅓ tazza). Scaled: grams and millilitres to 1 under 10, 5 under 100, 10 above, the decimal under 1
 * (kg and l become g and ml under a kilo, ¼ of a kilo from there); what is counted (uova, spicchi, foglie, fette…) to whole ones;
 * spoons and glasses (under 10) and anything else (melanzane, cipolle; under 3) to the nearest of ¼ ⅓ ½ ⅔ ¾, whole ones above;
 * pinches, drops and bunches as written; units in the right plural.
 */
fun Ingredient.amount(base: Int, servings: Int): String? = shown(base, servings)?.text

/** The name as shown beside [amount]: "Uova" becomes "Uovo" for one, "foglia di alloro" "foglie di alloro" for 8 (only a bare noun or "noun di…"). */
fun Ingredient.nameFor(base: Int, servings: Int): String {
    if (servings == base) return name
    val s = shown(base, servings) ?: return name
    return if (Regex("^\\p{L}+(\\s*\\(.*\\)|\\s+d[i']\\s*.*)?$").matches(name.trim())) agree(name.trim(), s.many) else name
}

/** The width each of a step's 1-4 photos is drawn at in cooking mode (one fills the box, two side by side, then one big and the rest beside it). */
fun photoWidths(n: Int): List<Int> = when (n) { 0 -> emptyList(); 1 -> listOf(736); 2 -> listOf(368, 368); else -> listOf(440) + List(n - 1) { 296 } }

/** "2 h 30" / "45 min". */
fun fmtMinutes(m: Int?): String? = when {
    m == null || m <= 0 -> null
    m < 60 -> "$m min"
    m % 60 == 0 -> "${m / 60} h"
    else -> "${m / 60} h ${"%02d".format(m % 60)}"
}

/** Lowercase, accents off: "Ragù" matches "ragu". */
fun fold(s: String): String = java.text.Normalizer.normalize(s.lowercase(), java.text.Normalizer.Form.NFD).replace(Regex("\\p{M}+"), "")

/**
 * One line of the bridge's recipe (RECIPE_RULES in ehigpt-bridge/bridge.py) added to [r]: "T title", "M minutes",
 * "I qty|unit|name", "S minutes|step". Anything else ("NO", a stray word) leaves it as it is; "E message" is the bridge's error.
 */
fun recipeLine(r: Recipe, raw: String): Recipe {
    val line = raw.trim().trimStart('-', '*', '•', ' ').replace("**", "")
    if (line.length < 3 || line[1] != ' ') return r
    val rest = line.substring(2).trim()
    val cut = rest.split('|').map { it.trim() }
    // the number in it: the model once wrote "ış320" (12 nov); a step's text is never taken for its minutes
    fun num(s: String) = Regex("^\\D{0,3}(\\d+(?:[.,]\\d+)?)$").find(s)?.groupValues?.get(1)?.replace(',', '.')?.toDoubleOrNull()?.takeIf { it.isFinite() }
    return when (line[0]) {
        'T' -> if (rest.isNotEmpty()) r.copy(title = rest.take(120)) else r
        'M' -> num(rest)?.let { r.copy(totalMin = it.toInt().takeIf { m -> m in 1..10_000 }) } ?: r
        'I' -> {
            if (r.ingredients.size >= 100) return r
            val (q, unit, name) = if (cut.size >= 3) Triple(num(cut[0]), cut[1], cut.drop(2).joinToString(" ")) else Triple(null, "", rest)
            if (name.isEmpty()) return r
            val qb = unit.equals("q.b.", true) || unit.equals("qb", true)
            val qty = q?.takeIf { !qb && it > 0 }
            val plain = qty?.let { if (it == Math.floor(it)) it.toLong().toString() else it.toString() } // never "1½": read back it is 1 of "½ cipolle"
            val text = listOfNotNull(plain, unit.takeIf { it.isNotEmpty() && qty != null }, name, unit.takeIf { it.isNotEmpty() && qty == null }).joinToString(" ")
            r.copy(ingredients = r.ingredients + Ingredient(text.take(200), qty, if (qty == null) "" else unit, name.take(200)))
        }
        'S' -> {
            if (r.steps.size >= 100) return r
            val text = (if (cut.size >= 2) cut.drop(1).joinToString(" | ") else rest).take(2000) // the first field is the minutes, even when unreadable
            val s = if (cut.size >= 2) num(cut[0])?.times(60)?.roundToLong()?.takeIf { it in 1..86_400 }?.toInt() else null
            if (text.isEmpty()) r else r.copy(steps = r.steps + Step(text, s))
        }
        'E' -> throw IOException("bridge: $rest")
        else -> r
    }
}

// ---------------------------------------------------------------- the ingredients of each step

// Words that are never an ingredient's name: articles, amounts, containers, labels ("di biscotti", "mezzo bicchiere di acqua").
private val NOT_NAME = ("di del dello della dei degli delle dell da dal dalla con per in e ed o il lo la i gli le un uno una qualche mezzo mezza " +
    "goccia gocce bicchiere bicchieri cucchiaio cucchiai cucchiaino cucchiaini pizzico pizzichi tazza tazze fetta fette spicchio spicchi " +
    "bacca bacche foglia foglie rametto rametti ciuffo mazzetto noce pezzo pezzi bustina bustine vasetto vasetti lattina confezione " +
    "tipo doppio grammi litri dop igp fino fina fini intero intera interi intere fresco fresca freschi fresche grosso grossa medio media " +
    "medie piccolo piccola grande grandi").split(' ').toSet()

// The same thing said another way in the steps: "scolate la pasta" is the spaghetti, "il formaggio spalmabile" the Philadelphia.
private val ALSO = mapOf("philadelphia" to listOf("spalmabile")) +
    "spaghetti spaghettoni linguine bucatini penne rigatoni fusilli farfalle paccheri tagliatelle fettuccine pappardelle trofie orecchiette pici mezze maniche"
        .split(' ').associateWith { listOf("pasta") }
private val PLURAL = mapOf("uova" to "uovo", "mele" to "mela", "pere" to "pera", "noci" to "noce", "uvetta" to "uvett")

/** A word's stem: last vowel off from 5 letters (cipolla = cipolle, tuorlo = tuorli; sale stays sale), uova = uovo; never nuovo = uovo. */
private fun stem(w: String) = PLURAL[w] ?: if (w.length >= 5 && w.last() in "aeio") w.dropLast(1) else w

private fun wordsOf(s: String) = fold(s).split(Regex("[^a-z]+")).filter { it.length >= 3 }

/**
 * For each step, the indices of the ingredients it uses: an ingredient's name word ("400 g Macinato di manzo" -> macinato,
 * "Tuorli (di uova medie)" -> tuorli or uova) found in the step's words, singular or plural. Only when the name word is in no
 * step at all do its other words count ("confettura di lamponi", said "marmellata di lamponi"): "passata di pomodoro" must
 * not light up in the step of the "concentrato di pomodoro".
 */
fun stepIngredients(r: Recipe): List<List<Int>> {
    // what is only mentioned does not count: "(la cipolla non deve bruciare)", "l'acqua della pasta" (not the pasta itself)
    val said = { t: String -> t.replace(Regex("\\([^)]*\\)"), " ").replace(Regex("(?i)acqua (?:di cottura )?della pasta"), " ") }
    val steps = r.steps.map { st -> wordsOf(said(st.text)).map(::stem).toSet() }
    val out = List(steps.size) { mutableListOf<Int>() }
    r.ingredients.forEachIndexed { i, ing ->
        val name = ing.name.ifBlank { ing.text }.replace(Regex("(?i)q\\.?\\s?b\\.?"), " ")
        val inner = Regex("\\(([^)]*)\\)").findAll(name).map { it.groupValues[1] }.toList()
        val main = wordsOf(name.replace(Regex("\\([^)]*\\)"), " ")).filter { it !in NOT_NAME }
        val head = listOfNotNull(main.firstOrNull()) + inner.mapNotNull { wordsOf(it).firstOrNull { w -> w !in NOT_NAME } }
        val keys = (head + head.flatMap { ALSO[it].orEmpty() }).map(::stem)
        val hits = steps.indices.filter { s -> keys.any { it in steps[s] } }
            .ifEmpty { main.drop(1).map(::stem).let { rest -> steps.indices.filter { s -> rest.any { it in steps[s] } } } }
        hits.forEach { out[it] += i }
    }
    return out
}

/**
 * The voice tool's pick: exact title, then a title with every word asked as a whole word (singular = plural): "pane" is not
 * "Panettone". "pasta" is any pasta ("pasta alla carbonara" = "Spaghetti alla Carbonara") as long as something else is asked.
 */
fun matchRecipe(list: List<RecipeSummary>, name: String): RecipeSummary? {
    val small = setOf("di", "del", "della", "dei", "delle", "al", "alla", "allo", "ai", "alle", "il", "lo", "la", "le", "gli", "con", "e", "in")
    val q = wordsOf(name).filter { it !in small }.map(::stem).let { w -> if (w.size > 1) w - "past" else w }
    if (q.isEmpty()) return null
    return list.firstOrNull { fold(it.title) == fold(name) } ?: list.firstOrNull { r -> wordsOf(r.title).map(::stem).toSet().containsAll(q) }
}

// Word stems (folded) -> the drawing of that kind of dish; the first kind whose word is in the title wins, in this order.
private val DISH_KINDS = listOf(
    "🍰" to "torta tiramis cheesecake crostat biscott dolce budin pannacott crema gelat semifredd muffin ciambell pasticc zabaion",
    "🍕" to "pizza focacc piadin calzon",
    "🍞" to "pane panin bruschett",
    "🍲" to "zuppa minestr brodo vellutat ribollit passato",
    "🍝" to "pasta spaghett penne lasagn gnocch ravioli tortell risott carbonar amatrician ragu fettuccin tagliatell linguin orecchiett paccheri rigatoni pici norma cacio",
    "🐟" to "pesce salmon tonno merluzz baccal gamber cozz vongol calamar polp orata branzin acciugh",
    "🍗" to "pollo tacchin anatra",
    "🥩" to "manzo vitell maiale agnell bistecc arrost spezzatin polpett ossobuc salsicc brasat",
    "🥚" to "uova uovo frittat omelette",
    "🥗" to "insalat verdur zucchin melanzan parmigian peperon caponat ortagg legum ceci fagiol lenticch",
    "☕" to "caffe cappuccin tisan cioccolata",
    "🍹" to "cocktail spritz succo frullat smoothie limonata",
)

/** A kind-of-dish drawing for a recipe without a photo (written by ChatGPT): an emoji, never a made-up photo; 🍽️ when unknown. */
fun dishEmoji(title: String): String {
    val words = fold(title).split(Regex("[^a-z]+")).filter { it.isNotEmpty() }
    return DISH_KINDS.firstOrNull { (_, stems) -> stems.split(' ').any { s -> words.any { it.startsWith(s) } } }?.first ?: "🍽️"
}
