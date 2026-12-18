package it.cyberzec.cybertick.ui

import android.graphics.BitmapFactory
import android.view.LayoutInflater
import androidx.activity.compose.BackHandler
import androidx.annotation.OptIn
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.hls.HlsMediaSource
import androidx.media3.exoplayer.rtsp.RtspMediaSource
import androidx.media3.ui.PlayerView
import com.cybertick.voice.toolSpec
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.ToolRegistry
import it.cyberzec.cybertick.json
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

// ---------------------------------------------------------------- Telecamere, PAGES-SPEC §3 (CAMERAS-PLAN §11). No PTZ/spotlight yet.

data class Cam(val id: String, val name: String, val online: Boolean, val rtsp: String, val hls: String, val snapshot: String)

private fun JsonObject.s(k: String) = (this[k] as? JsonPrimitive)?.contentOrNull

/** GET /api/v1/cameras -> the cameras (entries without an id are dropped). */
fun parseCameras(raw: String): List<Cam> =
    ((json.parseToJsonElement(raw) as? JsonObject)?.get("cameras") as? JsonArray).orEmpty().mapNotNull { e ->
        val o = e as? JsonObject ?: return@mapNotNull null
        val id = o.s("id") ?: return@mapNotNull null
        Cam(id, o.s("name") ?: id, (o["online"] as? JsonPrimitive)?.booleanOrNull ?: false, o.s("rtsp").orEmpty(), o.s("hls").orEmpty(),
            o.s("snapshot") ?: "api/v1/cameras/$id/snapshot.jpg")
    }

/** The profile's cameras as (id, name), for the voice tool before the page has loaded. */
fun profileCameras(profile: JsonElement?): List<Pair<String, String>> =
    ((profile as? JsonObject)?.get("cameras") as? JsonArray).orEmpty().mapNotNull { e ->
        val o = e as? JsonObject ?: return@mapNotNull null
        val id = o.s("id") ?: return@mapNotNull null
        id to (o.s("name") ?: id)
    }

/** «l'ingresso», «il retro», «telecamera dell'Ingresso» -> the camera's id, or null. */
fun matchCamera(cams: List<Pair<String, String>>, said: String): String? {
    val w = said.lowercase().replace('’', '\'').trim()
        .replace(Regex("^(la )?(tele|video)?camera (dell'|del |della |dello |di |d')?"), "")
        .replace(Regex("^(l'|il |la |lo |i |le )"), "").trim()
    return cams.firstOrNull { (id, name) -> w == id.lowercase() || w == name.lowercase() }?.first
}

/** HLS through an http data source: the URL's user:password becomes a Basic header (Media3 does not read userinfo for http). */
internal fun splitAuth(url: String): Pair<String, String?> {
    val start = url.indexOf("://").takeIf { it > 0 }?.plus(3) ?: return url to null
    val end = url.indexOf('/', start).let { if (it < 0) url.length else it }
    val at = url.lastIndexOf('@', end - 1).takeIf { it >= start } ?: return url to null
    val info = java.net.URLDecoder.decode(url.substring(start, at).replace("+", "%2B"), "UTF-8")
    return url.removeRange(start, at + 1) to "Basic " + java.util.Base64.getEncoder().encodeToString(info.toByteArray())
}

/** Which camera the page shows fullscreen (set by a tap or by the show_camera voice tool). */
object CameraNav { val open = MutableStateFlow<String?>(null) }

fun registerCamerasTools(app: App, r: ToolRegistry) {
    r.register(toolSpec(
        "show_camera", "Show one of the house cameras live, fullscreen on this screen.",
        mapOf("camera" to JsonObject(mapOf("type" to JsonPrimitive("string"), "description" to JsonPrimitive("The camera's name, e.g. Ingresso")))), "camera",
    )) { a ->
        val cams = profileCameras(app.hub.profileJson.value)
        val said = a["camera"]?.jsonPrimitive?.contentOrNull.orEmpty()
        require(screenEnabled("telecamere", app.hub.profile.value.screens) && cams.isNotEmpty()) { "this device has no cameras" }
        val id = matchCamera(cams, said) ?: return@register "error: no camera called \"$said\"; the cameras are ${cams.joinToString { it.second }}"
        CameraNav.open.value = id
        Nav.go("telecamere")
        "the ${cams.first { it.first == id }.second} camera is live on the screen"
    }
}

private suspend fun fetchSnapshot(app: App, c: Cam): ImageBitmap? = withContext(Dispatchers.IO) {
    runCatching { app.hub.api().bytes(c.snapshot).let { BitmapFactory.decodeByteArray(it, 0, it.size)?.asImageBitmap() } }.getOrNull()
}

@Composable
fun CamerasRoute(app: App) {
    val shell = LocalShell.current
    var cams by remember { mutableStateOf<List<Cam>?>(null) }
    var failed by remember { mutableStateOf(false) }
    var reload by remember { mutableStateOf(0) }
    val snaps = remember { mutableStateMapOf<String, ImageBitmap>() }
    val open by CameraNav.open.collectAsState()
    DisposableEffect(Unit) { onDispose { CameraNav.open.value = null } }
    LaunchedEffect(reload) {
        while (true) {
            val got = withContext(Dispatchers.IO) { runCatching { parseCameras(app.hub.api().call(app.hub.api().get("api/v1/cameras"))) }.getOrNull() }
            if (got != null) cams = got
            failed = got == null && cams == null
            delay(30_000)
        }
    }
    // snapshots every 2 s while the grid is up (they keep the bridge's session warm; none run when the page is closed)
    cams?.forEach { c ->
        LaunchedEffect(c.id, open) { while (open == null) { fetchSnapshot(app, c)?.let { snaps[c.id] = it }; delay(2_000) } } // paused under the live view
    }
    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.nav_cameras), { shell.go("home") })
        val list = cams
        when {
            failed -> StateCard("camera", stringResource(R.string.cameras_error), stringResource(R.string.cameras_error_hint),
                Modifier.align(Alignment.Center), stringResource(R.string.cameras_retry)) { failed = false; reload++ }
            list == null -> Row(Modifier.offset(24.dp, 112.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) { repeat(2) { Skeleton() } }
            list.isEmpty() -> StateCard("camera", stringResource(R.string.cameras_empty), stringResource(R.string.cameras_empty_hint), Modifier.align(Alignment.Center))
            else -> Row(Modifier.offset(24.dp, 112.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                list.take(2).forEach { c -> CamTile(c, snaps[c.id]) { CameraNav.open.value = c.id } }
            }
        }
        list?.firstOrNull { it.id == open }?.let { c -> LiveView(c, snaps[c.id]) { CameraNav.open.value = null } }
    }
}

@Composable
private fun Skeleton() {
    val a by rememberInfiniteTransition(label = "sk").animateFloat(0.25f, 0.45f, infiniteRepeatable(tween(600), RepeatMode.Reverse), label = "a")
    Box(Modifier.size(608.dp, 342.dp).clip(RoundedCornerShape(22.dp)).background(Color.White.copy(alpha = a * 0.3f)))
}

private val GREY = ColorFilter.colorMatrix(ColorMatrix().apply { setToSaturation(0f) })

/** The last picture under the new one, which fades in over 300 ms: never a black frame between two snapshots. */
@Composable
private fun Snapshot(img: ImageBitmap?, grey: Boolean, modifier: Modifier) {
    var prev by remember { mutableStateOf<ImageBitmap?>(null) }
    var cur by remember { mutableStateOf<ImageBitmap?>(null) }
    val fade = remember { Animatable(1f) }
    LaunchedEffect(img) {
        if (img == null || img === cur) return@LaunchedEffect
        prev = cur; cur = img
        fade.snapTo(if (prev == null) 1f else 0f)
        fade.animateTo(1f, tween(300))
        prev = null
    }
    Box(modifier) {
        val f = if (grey) GREY else null
        prev?.let { Image(it, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop, colorFilter = f) }
        cur?.let { Image(it, null, Modifier.fillMaxSize().graphicsLayer { alpha = fade.value }, contentScale = ContentScale.Crop, colorFilter = f) }
    }
}

@Composable
private fun CamTile(c: Cam, img: ImageBitmap?, onOpen: () -> Unit) = Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
    Tile(Modifier.size(608.dp, 342.dp), onClick = onOpen, desc = c.name) {
        Snapshot(img, !c.online, Modifier.fillMaxSize())
        if (img == null) T(stringResource(if (c.online) R.string.cameras_starting else R.string.cameras_offline), 26, Modifier.align(Alignment.Center), weight = 700)
        else if (!c.online) T(stringResource(R.string.cameras_offline), 26, Modifier.align(Alignment.BottomStart).padding(20.dp), weight = 800, color = Orange)
    }
    Row(Modifier.width(608.dp).height(48.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Box(Modifier.size(14.dp).clip(CircleShape).background(if (c.online) Color(0xFF2FD6A6) else Orange))
        T(c.name, 28, weight = 700)
    }
}

/** Fullscreen live: RTSP over TCP with small buffers, HLS when no frame came in 5 s (12 s cold); the snapshot until the first frame; closes after 3 min. */
@OptIn(UnstableApi::class)
@Composable
private fun LiveView(c: Cam, img: ImageBitmap?, onClose: () -> Unit) {
    val shell = LocalShell.current
    val ctx = LocalContext.current
    var hls by remember(c.id) { mutableStateOf(false) }
    var shown by remember(c.id) { mutableStateOf(false) }
    var broken by remember(c.id) { mutableStateOf(false) }
    var attempt by remember(c.id) { mutableStateOf(0) }
    var chrome by remember { mutableStateOf(true) }
    var poke by remember { mutableStateOf(0) }
    BackHandler { onClose() }
    DisposableEffect(Unit) { shell.pauseSky(true); shell.keepAwake(true); onDispose { shell.pauseSky(false); shell.keepAwake(false) } }
    LaunchedEffect(Unit) { delay(180_000); onClose() }
    LaunchedEffect(poke) { chrome = true; delay(5_000); chrome = false }
    val player = remember(c.id, hls, attempt) {
        val load = DefaultLoadControl.Builder().setBufferDurationsMs(300, 1500, 200, 300).build()
        ExoPlayer.Builder(ctx).setLoadControl(load).build().apply {
            volume = 0f // muted by default (the bridge sends no audio yet)
            val src = if (!hls) RtspMediaSource.Factory().setForceUseRtpTcp(true).setTimeoutMs(20_000).createMediaSource(MediaItem.fromUri(c.rtsp))
            else splitAuth(c.hls).let { (url, auth) ->
                val http = DefaultHttpDataSource.Factory().setUserAgent("CyberTick")
                auth?.let { http.setDefaultRequestProperties(mapOf("Authorization" to it)) }
                HlsMediaSource.Factory(http).createMediaSource(MediaItem.fromUri(url))
            }
            setMediaSource(src)
            addListener(object : Player.Listener {
                override fun onRenderedFirstFrame() { shown = true }
                override fun onPlayerError(error: PlaybackException) { if (!hls) hls = true else broken = true }
            })
            prepare()
            playWhenReady = true
        }
    }
    DisposableEffect(player) { onDispose { player.release() } }
    // 5 s when the grid kept the camera warm; a cold start (voice, first open) needs ~5 s for the session + a 2 s GOP
    val wait = if (hls) 15_000L else if (img != null) 5_000L else 12_000L
    LaunchedEffect(player) { delay(wait); if (!shown) { if (!hls) hls = true else broken = true } }
    Box(Modifier.fillMaxSize().background(Color.Black).clickable(remember { MutableInteractionSource() }, null) { poke++ }) {
        AndroidView({ cx -> (LayoutInflater.from(cx).inflate(R.layout.camera_player, null) as PlayerView).also { it.player = player } },
            Modifier.fillMaxSize(), update = { it.player = player })
        if (!shown) {
            Snapshot(img, false, Modifier.fillMaxSize())
            T(stringResource(if (broken) R.string.cameras_live_failed else R.string.cameras_connecting), 30, Modifier.align(Alignment.Center), weight = 800)
        }
        if (chrome || broken || !shown) {
            // dark fade behind the header: the camera's own white clock sits in the same corner
            Box(Modifier.fillMaxWidth().height(150.dp).background(Brush.verticalGradient(listOf(Ink.copy(alpha = 0.75f), Color.Transparent))))
            Row(Modifier.offset(24.dp, 5.dp).height(88.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                HeaderPill(stringResource(R.string.cameras_back), onClick = onClose)
                T(c.name, 40, weight = 800)
                if (shown) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(Modifier.size(14.dp).clip(CircleShape).background(Color(0xFFFF4D4D)))
                    T(stringResource(R.string.cameras_live), 24, weight = 800)
                }
            }
            if (broken) Pill(stringResource(R.string.cameras_retry), Modifier.align(Alignment.BottomCenter).padding(bottom = 48.dp).height(72.dp)) {
                broken = false; shown = false; hls = false; attempt++; poke++
            }
        }
    }
}
