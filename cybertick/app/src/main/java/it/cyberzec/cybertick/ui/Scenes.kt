package it.cyberzec.cybertick.ui

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.shape.RoundedCornerShape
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.ToolRegistry
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.longOrNull
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

// ---------------------------------------------------------------- Scene e casa, PAGES-SPEC §6 (WP B)

data class SceneTile(val id: String, val name: String, val icon: String, val available: Boolean, val confirm: Boolean)
data class HouseAlert(val id: String, val text: String, val level: String, val since: Long)

private fun JsonElement?.list() = (this as? JsonArray).orEmpty().mapNotNull { it as? JsonObject }
private fun JsonObject.s(k: String) = (this[k] as? JsonPrimitive)?.contentOrNull
private fun JsonObject.b(k: String) = (this[k] as? JsonPrimitive)?.booleanOrNull

/** state.scenes (names, availability) with the profile's `confirm`; the profile alone before the first state. */
fun sceneTiles(state: JsonObject?, profile: JsonObject?): List<SceneTile> {
    val prof = profile?.get("scenes").list().associateBy { it.s("id") }
    val src = state?.get("scenes")?.list() ?: prof.values.toList()
    return src.mapNotNull { o ->
        val id = o.s("id") ?: return@mapNotNull null
        SceneTile(id, o.s("name") ?: id, o.s("icon") ?: "scene", o.b("available") ?: true, prof[id]?.b("confirm") ?: false)
    }
}

fun houseAlerts(state: JsonObject?): List<HouseAlert> = state?.get("alerts").list().mapNotNull { o ->
    HouseAlert(o.s("id") ?: return@mapNotNull null, o.s("text").orEmpty(), o.s("level") ?: "info", (o["since"] as? JsonPrimitive)?.longOrNull ?: 0)
}

/** The same scene tapped again within the timers' double-tap window ([last] = id and System.nanoTime of the last run). */
internal fun repeatTap(last: Pair<String, Long>?, id: String, nowNs: Long) =
    last != null && last.first == id && nowNs - last.second in 0 until it.cyberzec.cybertick.TimerEngine.DOUBLE_TAP_MS * 1_000_000

/** Scene e casa has no TECHO5 voice tool to copy, so it registers none. */
@Suppress("UNUSED_PARAMETER")
fun registerScenesTools(app: App, r: ToolRegistry) {}

@Composable
fun ScenesRoute(app: App) {
    val shell = LocalShell.current
    val state by app.hub.stateJson.collectAsState()
    val profile by app.hub.profileJson.collectAsState()
    val online by app.hub.online.collectAsState()
    val lastSync by app.hub.lastSync.collectAsState()
    val scope = rememberCoroutineScope()
    val tiles = sceneTiles(state, profile)
    val alerts = houseAlerts(state)
    var ask by remember { mutableStateOf<SceneTile?>(null) }
    var failed by remember { mutableStateOf<String?>(null) }
    var ran by remember { mutableStateOf<Pair<String, Long>?>(null) } // the tile that just ran flashes (after its confirm, too)
    LaunchedEffect(failed) { if (failed != null) { delay(4_000); failed = null } }
    val zone = app.zone()
    val run = run@{ t: SceneTile ->
        if (repeatTap(ran, t.id, System.nanoTime())) return@run // a double tap runs the scene once
        ran = t.id to System.nanoTime()
        scope.launch {
            val ok = withContext(Dispatchers.IO) { runCatching { app.hub.api().post("api/v1/scenes/${t.id}/run") }.isSuccess }
            if (!ok) failed = t.name else { delay(700); app.hub.refresh() }
        }
        Unit
    }
    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.nav_scenes), { shell.go("home") }) {
            when {
                failed != null -> CasaChip(stringResource(R.string.scene_failed, failed!!), Orange)
                !online && state != null -> OfflineChip(lastSync, zone)
            }
        }
        if (tiles.isEmpty() && alerts.isEmpty()) {
            StateCard("scene", stringResource(R.string.scene_empty), stringResource(R.string.scene_empty_hint), Modifier.align(Alignment.Center))
            return@Box
        }
        LazyVerticalGrid(
            GridCells.Fixed(3), Modifier.offset(0.dp, 112.dp).width(1280.dp).height(688.dp),
            contentPadding = PaddingValues(24.dp, 0.dp, 24.dp, 24.dp),
            horizontalArrangement = Arrangement.spacedBy(16.dp), verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            items(tiles, key = { it.id }) { t -> SceneButton(t, tiles.indexOf(t), ran?.takeIf { it.first == t.id }) { if (t.confirm) ask = t else run(t) } }
            item(span = { GridItemSpan(3) }, key = "alerts") { AlertList(alerts, zone) }
        }
        ask?.let { t ->
            CasaConfirm(stringResource(R.string.scene_confirm_title, t.name), stringResource(R.string.scene_confirm_sub),
                stringResource(R.string.scene_confirm_ok), { ask = null }) { ask = null; run(t) }
        }
    }
}

@Composable
private fun SceneButton(t: SceneTile, index: Int, ran: Pair<String, Long>?, onRun: () -> Unit) {
    val c = LocalColors.current
    val flash = remember { Animatable(0f) }
    val ring = remember { Animatable(1f) }
    LaunchedEffect(ran) {
        if (ran == null) return@LaunchedEffect
        launch { ring.snapTo(0f); ring.animateTo(1f, tween(600)) }
        flash.snapTo(1f); delay(300); flash.animateTo(0f, tween(150))
    }
    val hint = stringResource(if (t.available) R.string.scene_run_hint else R.string.scene_unavailable)
    Tile(Modifier.fillMaxWidth().height(300.dp).casaEnter(index * 30), alpha = 0.40f, desc = "${t.name}. $hint", onClick = {
        if (t.available) onRun()
    }) {
        Canvas(Modifier.fillMaxSize()) { // ring pulse: scale 0→1.4 while it fades
            if (ring.value < 1f) drawCircle(c.accent.copy(alpha = 0.6f * (1 - ring.value)), size.minDimension / 2 * 1.4f * ring.value, style = Stroke(4.dp.toPx()))
        }
        Box(Modifier.fillMaxSize().graphicsLayer { alpha = flash.value }.border(3.dp, c.accent, RoundedCornerShape(22.dp)))
        Column(Modifier.align(Alignment.Center).graphicsLayer { alpha = if (t.available) 1f else 0.45f },
            horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(20.dp)) {
            SceneIcon(t.icon, 72.dp, c.accent)
            T(t.name, 34, weight = 800)
            if (!t.available) T(hint, 22, weight = 600, color = c.dim)
        }
        Canvas(Modifier.align(Alignment.TopEnd).padding(20.dp).size(40.dp).graphicsLayer { alpha = flash.value; scaleX = 0.6f + 0.4f * flash.value; scaleY = scaleX }) {
            drawCircle(c.accent)
            val s = size.width / 24f
            withTransform({ scale(s, s, Offset.Zero) }) { drawPath(CHECK, Ink, style = Stroke(2.6f, cap = StrokeCap.Round, join = StrokeJoin.Round)) }
        }
    }
}

@Composable
private fun AlertList(alerts: List<HouseAlert>, zone: ZoneId) {
    val c = LocalColors.current
    Column(Modifier.padding(top = 8.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Label(stringResource(R.string.scene_alerts))
        if (alerts.isEmpty()) T(stringResource(R.string.scene_no_alerts), 26, weight = 500, color = c.dim)
        alerts.forEach { a ->
            val tint = if (a.level == "warn") Amber else c.accent2
            Tile(Modifier.fillMaxWidth().height(88.dp), alpha = 0.42f) {
                Row(Modifier.fillMaxSize().padding(horizontal = 24.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(20.dp)) {
                    Icon("alert", 40.dp, tint)
                    T(a.text, 30, Modifier.weight(1f), weight = 700)
                    if (a.since > 0) T(stringResource(R.string.scene_since, Instant.ofEpochSecond(a.since).atZone(zone).format(HHMM)), 24, weight = 600, color = c.dim, font = DmSans)
                }
            }
        }
    }
}

private val HHMM = DateTimeFormatter.ofPattern("HH:mm")
private val CHECK by lazy { PathParser().parsePathString("M6 12.5l4 4 8-9").toPath() } // lazy: android Paths, kept out of the JVM tests

/** The profile's scene icons; anything else falls back to the shared set ("scene" star when unknown there too). */
private val SCENE_PATHS by lazy { mapOf(
    "power" to "M12 3v8M7.1 6.6a7 7 0 1 0 9.8 0",
    "tv" to "M3 6h18v11H3zM8 21h8M12 17v4",
    "dinner" to "M3 12a9 9 0 0 0 18 0zM12 12V8M9 8h6M7 3v3M12 2v3M17 3v3",
    "film" to "M3 5h18v14H3zM7 5v14M17 5v14M3 9h4M3 15h4M17 9h4M17 15h4",
    "moon" to "M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z",
).mapValues { PathParser().parsePathString(it.value).toPath() } }

private val SHARED_ICONS = setOf("sun", "moon", "bulb", "plug", "camera", "fork", "cart", "home", "timer", "alert", "scene", "radio")

@Composable
private fun SceneIcon(kind: String, size: Dp, color: Color) {
    val p = SCENE_PATHS[kind] ?: return Icon(if (kind in SHARED_ICONS) kind else "scene", size, color)
    Canvas(Modifier.size(size)) {
        val s = this.size.width / 24f
        withTransform({ scale(s, s, Offset.Zero) }) { drawPath(p, color, style = Stroke(1.8f, cap = StrokeCap.Round, join = StrokeJoin.Round)) }
    }
}
