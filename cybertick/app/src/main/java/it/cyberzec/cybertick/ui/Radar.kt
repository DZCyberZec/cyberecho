package it.cyberzec.cybertick.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas as ACanvas
import android.util.Log
import android.util.LruCache
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.Stable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.repeatOnLifecycle
import it.cyberzec.cybertick.Api
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.json
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import okhttp3.Request
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.ln
import kotlin.math.roundToInt
import kotlin.math.tan

// Rain radar (PAGES-SPEC §5): RainViewer frames over a NASA GIBS base, 4x3 tiles of 256 px around home.
// Each frame is drawn once into one RGB_565 bitmap (darkened base + radar), so the loop only swaps bitmaps.

@Serializable data class RadarFrame(val t: Long = 0, val tile: String = "", val nowcast: Boolean = false)
@Serializable data class LatLon(val lat: Double = 0.0, val lon: Double = 0.0)
@Serializable data class RadarInfo(val zoom: Int = 7, val center: LatLon = LatLon(), val base: String = "", val frames: List<RadarFrame> = emptyList(), val credit: String = "")

const val TILES_X = 4
const val TILES_Y = 3
const val TILE = 256

/** The 4x3 tile block whose centre is nearest home at zoom [z]; [homeX]/[homeY] are home in the block's pixels. */
internal data class Grid(val z: Int, val x0: Int, val y0: Int, val homeX: Float, val homeY: Float) {
    val key get() = "$z/$x0/$y0"
}

internal fun gridFor(lat: Double, lon: Double, z: Int): Grid {
    val n = 1 shl z
    val fx = (lon + 180) / 360 * n
    val r = Math.toRadians(lat)
    val fy = (1 - ln(tan(r) + 1 / cos(r)) / PI) / 2 * n
    val x0 = (fx - TILES_X / 2.0).roundToInt()
    val y0 = (fy - TILES_Y / 2.0).roundToInt().coerceIn(0, n - TILES_Y)
    return Grid(z, x0, y0, ((fx - x0) * TILE).toFloat(), ((fy - y0) * TILE).toFloat())
}

/** RainViewer and GIBS templates use {z}/{x}/{y}; x wraps round the date line. */
internal fun tileUrl(template: String, z: Int, x: Int, y: Int) =
    template.replace("{z}", "$z").replace("{x}", "${Math.floorMod(x, 1 shl z)}").replace("{y}", "$y")

/** "14:20" for a past frame, "+30 min" for a nowcast one (from the newest past frame). */
internal fun frameLabel(frames: List<RadarFrame>, i: Int, zone: ZoneId): String {
    val f = frames[i]
    if (!f.nowcast) return HM.format(Instant.ofEpochSecond(f.t).atZone(zone))
    val last = frames.lastOrNull { !it.nowcast }?.t ?: f.t
    return "+${(f.t - last) / 60} min"
}

/** Top-left of the [viewW]x[viewH] window (block pixels) centred on home and kept inside the block. */
internal fun cropOrigin(g: Grid, viewW: Float, viewH: Float) = Offset(
    (g.homeX - viewW / 2).coerceIn(0f, (TILES_X * TILE - viewW).coerceAtLeast(0f)),
    (g.homeY - viewH / 2).coerceIn(0f, (TILES_Y * TILE - viewH).coerceAtLeast(0f)),
)

/** Composed frames and bases, by tile URL + block: ~12 MB (8 RGB_565 1024x768 bitmaps: a base and 7 frames). */
private object RadarCache : LruCache<String, Bitmap>(8 * TILES_X * TILE * TILES_Y * TILE * 2) {
    override fun sizeOf(key: String, value: Bitmap) = value.byteCount
}

private val http get() = Api.client // public tile servers: no bearer

private fun fetchTile(url: String): Bitmap? = runCatching {
    http.newCall(Request.Builder().url(url).header("User-Agent", "CyberTick/1.0").build()).execute().use { r ->
        if (!r.isSuccessful) null else r.body?.bytes()?.let { BitmapFactory.decodeByteArray(it, 0, it.size) }
    }
}.getOrNull()

private suspend fun block(template: String, g: Grid): List<Bitmap?> = coroutineScope {
    (0 until TILES_X * TILES_Y).map { i -> async(Dispatchers.IO) { fetchTile(tileUrl(template, g.z, g.x0 + i % TILES_X, g.y0 + i / TILES_X)) } }.awaitAll()
}

private fun ACanvas.drawTiles(tiles: List<Bitmap?>) = tiles.forEachIndexed { i, b ->
    if (b != null) { drawBitmap(b, (i % TILES_X * TILE).toFloat(), (i / TILES_X * TILE).toFloat(), null); b.recycle() }
}

private suspend fun base(info: RadarInfo, g: Grid): Bitmap = withContext(Dispatchers.IO) {
    val key = "base:${info.base}:${g.key}"
    RadarCache.get(key) ?: Bitmap.createBitmap(TILES_X * TILE, TILES_Y * TILE, Bitmap.Config.RGB_565).also { bm ->
        val c = ACanvas(bm)
        c.drawColor(android.graphics.Color.rgb(16, 26, 34))
        c.drawTiles(block(info.base, g))
        c.drawColor(android.graphics.Color.argb(115, 0, 0, 0)) // darkened, so the rain reads
        RadarCache.put(key, bm)
    }
}

private suspend fun frame(info: RadarInfo, g: Grid, f: RadarFrame): Bitmap = withContext(Dispatchers.IO) {
    val key = "${f.tile}:${g.key}"
    RadarCache.get(key) ?: run {
        val tiles = block(f.tile, g)
        Bitmap.createBitmap(TILES_X * TILE, TILES_Y * TILE, Bitmap.Config.RGB_565).also { bm ->
            val c = ACanvas(bm)
            c.drawBitmap(base(info, g), 0f, 0f, null)
            c.drawTiles(tiles)
            if (tiles.any { it != null }) RadarCache.put(key, bm) // a failed frame is tried again next time
        }
    }
}

/** The radar's data, shared by the card and the fullscreen view. */
@Stable
class RadarState {
    var info by mutableStateOf<RadarInfo?>(null)
    var failed by mutableStateOf(false)
    internal var grid: Grid? = null
    val frames = mutableStateMapOf<Int, ImageBitmap>()
    var retry by mutableIntStateOf(0)
}

/** Loads /radar (every 10 min while the page is open) and composes its frames, newest first. */
@Composable
fun rememberRadar(app: App): RadarState {
    val s = remember { RadarState() }
    LaunchedEffect(s.retry) {
        while (true) {
            val r = withContext(Dispatchers.IO) { runCatching { app.hub.api().let { it.call(it.get("api/v1/radar")) }.let { json.decodeFromString<RadarInfo>(it) } } }
            val info = r.getOrNull()
            s.failed = info == null || info.frames.isEmpty()
            if (info != null && info.frames.isNotEmpty() && info != s.info) {
                val g = gridFor(info.center.lat, info.center.lon, info.zoom)
                if (info.frames != s.info?.frames || g != s.grid) s.frames.clear()
                s.grid = g; s.info = info
                val order = info.frames.indices.reversed().toMutableList().apply { // the newest past frame first: "now" shows at once
                    val now = info.frames.indexOfLast { !it.nowcast }
                    if (now >= 0) { remove(now); add(0, now) }
                }
                for (i in order) runCatching { s.frames[i] = frame(info, g, info.frames[i]).asImageBitmap() }
                    .onFailure { Log.w("Radar", "frame $i: ${it.javaClass.simpleName}") }
            }
            delay(if (s.failed) 60_000 else 10 * 60_000L)
        }
    }
    return s
}

/** The loop's frame index: 600 ms per frame, 1.5 s on the newest; runs only while the screen is started. */
@Composable
private fun loopIndex(s: RadarState): Int {
    var i by remember { mutableIntStateOf(-1) }
    val owner = LocalLifecycleOwner.current
    LaunchedEffect(s.info) {
        owner.lifecycle.repeatOnLifecycle(Lifecycle.State.STARTED) {
            while (true) {
                val ready = s.frames.keys.sorted()
                if (ready.isEmpty()) { delay(200); continue }
                val next = ready.firstOrNull { it > i } ?: ready.first()
                i = next
                delay(if (next == ready.last()) 1500 else 600)
            }
        }
    }
    return i
}

@Composable
private fun RadarMap(s: RadarState, i: Int, modifier: Modifier) {
    val accent = LocalColors.current.accent
    Canvas(modifier) {
        val g = s.grid ?: return@Canvas
        val bm = s.frames[i] ?: s.frames.values.firstOrNull() ?: return@Canvas
        val dpW = size.width / density; val dpH = size.height / density
        val k = maxOf(1f, dpW / (TILES_X * TILE), dpH / (TILES_Y * TILE)) // block px per dp: 1 on the card, cover when fullscreen
        val vw = dpW / k; val vh = dpH / k
        val o = cropOrigin(g, vw, vh)
        drawImage(bm, IntOffset(o.x.toInt(), o.y.toInt()), IntSize(vw.toInt(), vh.toInt()), dstSize = IntSize(size.width.toInt(), size.height.toInt()))
        val home = Offset((g.homeX - o.x) * size.width / vw, (g.homeY - o.y) * size.height / vh)
        drawCircle(Ink, 9.dp.toPx(), home)
        drawCircle(accent, 6.dp.toPx(), home)
        drawCircle(accent.copy(alpha = 0.5f), 14.dp.toPx(), home, style = Stroke(2.dp.toPx()))
    }
}

/** The 480x212 card; a tap opens the fullscreen radar. */
@Composable
fun RadarCard(s: RadarState, zone: ZoneId, modifier: Modifier, onTap: () -> Unit) {
    val c = LocalColors.current
    Tile(modifier, alpha = 0.42f, onClick = { if (s.failed && s.frames.isEmpty()) s.retry++ else onTap() }) {
        val info = s.info
        if (info == null || s.frames.isEmpty()) {
            if (s.failed) Box(Modifier.fillMaxSize().padding(20.dp)) {
                Label(stringResource(R.string.w_radar), c.faint)
                T(stringResource(R.string.w_radar_down), 24, Modifier.align(Alignment.CenterStart), weight = 600, color = c.dim, maxLines = 2)
            } else Skeleton(Modifier.fillMaxSize())
        } else {
            val i = loopIndex(s)
            RadarMap(s, i, Modifier.fillMaxSize())
            Overlays(info, i, zone, big = false)
        }
    }
}

@Composable
private fun Overlays(info: RadarInfo, i: Int, zone: ZoneId, big: Boolean) = Box(Modifier.fillMaxSize().padding(if (big) 24.dp else 12.dp)) {
    val idx = i.coerceIn(0, info.frames.lastIndex)
    Chip(stringResource(R.string.w_radar), Modifier.align(Alignment.TopStart).padding(start = if (big) 168.dp else 0.dp), big) // fullscreen: after the back pill
    Chip(frameLabel(info.frames, idx, zone), Modifier.align(Alignment.TopEnd), big, LocalColors.current.accent)
    Chip(info.credit.ifEmpty { "Weather data by RainViewer" }, Modifier.align(Alignment.BottomStart), big = false, small = true)
}

@Composable
private fun Chip(text: String, modifier: Modifier, big: Boolean, color: Color = LocalColors.current.text, small: Boolean = false) =
    Box(modifier.clip(RoundedCornerShape(14.dp)).background(Ink.copy(alpha = 0.6f)).padding(horizontal = 12.dp, vertical = 4.dp)) {
        T(text, if (small) 16 else if (big) 34 else 22, weight = if (small) 600 else 800, color = color, font = if (small) Manrope else DmSans)
    }

/** Fullscreen radar (tap on the card, or «mostra il radar»): covers the sky, which pauses meanwhile. */
@Composable
fun RadarFull(s: RadarState, zone: ZoneId, onClose: () -> Unit) {
    val shell = LocalShell.current
    androidx.compose.runtime.DisposableEffect(Unit) { shell.pauseSky(true); onDispose { shell.pauseSky(false) } }
    BackHandler(onBack = onClose)
    Box(Modifier.fillMaxSize().background(Ink).clickable(remember { MutableInteractionSource() }, null, role = Role.Button, onClick = onClose)) {
        val info = s.info
        if (info == null || s.frames.isEmpty()) {
            if (s.failed) StateCard("rain", stringResource(R.string.w_radar_down), stringResource(R.string.w_radar_down_sub), Modifier.align(Alignment.Center),
                stringResource(R.string.retry)) { s.retry++ }
            else Skeleton(Modifier.fillMaxSize(), radius = 0)
        } else {
            val i = loopIndex(s)
            RadarMap(s, i, Modifier.fillMaxSize())
            Overlays(info, i, zone, big = true)
        }
        Pill(stringResource(R.string.w_back_meteo), Modifier.align(Alignment.TopStart).offset(24.dp, 24.dp).height(56.dp), onClose) // back pill left (PAGES-SPEC §0)
    }
}

private val HM = DateTimeFormatter.ofPattern("HH:mm")

