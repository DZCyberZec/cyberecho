package it.cyberzec.cybertick.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.background
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.ToolRegistry
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.time.Instant
import java.time.format.DateTimeFormatter

/** Screen changes asked from outside the activity (voice tools): [ShellOverlay] hands them to LocalShell.go. */
object Nav {
    val requests = MutableSharedFlow<String>(extraBufferCapacity = 4)
    /** Meteo opens with the radar fullscreen (show_on_screen radar); the page clears it. */
    val radarFull = MutableStateFlow(false)
    fun go(id: String) { requests.tryEmit(id) }
}

/** open_screen's ids (PAGES-SPEC §8); home and impostazioni are always enabled, the rest when the profile lists them. */
val SCREENS = listOf("home", "luci", "telecamere", "ricette", "spesa", "meteo", "timer", "scene", "radio", "energia", "notifications", "impostazioni")

internal fun screenEnabled(id: String, screens: List<String>) = id in SCREENS && (id == "home" || id == "impostazioni" || id in screens)

fun registerShellTools(app: App, r: ToolRegistry) {
    r.register(com.cybertick.voice.toolSpec(
        "open_screen", "Put one of this device's pages up on its screen.",
        mapOf("screen" to JsonObject(mapOf("type" to JsonPrimitive("string"), "enum" to JsonArray(SCREENS.map(::JsonPrimitive))))), "screen",
    )) { a ->
        val id = a["screen"]?.jsonPrimitive?.contentOrNull?.trim()?.lowercase().orEmpty()
        require(screenEnabled(id, app.hub.profile.value.screens)) { "the $id page is not enabled on this device" }
        Nav.go(id)
        "the $id page is up on the screen"
    }
}

/**
 * Drawn over every screen by MainActivity: the offline banner (after 20 s without the server: "Server non
 * raggiungibile · dati delle 14:32", tap → Rete; before that only the dot) and the voice tools' screen changes.
 */
@Composable
fun ShellOverlay(app: App, banner: Boolean = true) {
    val shell = LocalShell.current
    LaunchedEffect(Unit) { Nav.requests.collect { shell.go(it) } }
    val online by app.hub.online.collectAsState()
    val since by app.hub.lastSync.collectAsState()
    var late by remember { mutableStateOf(false) }
    LaunchedEffect(online) { late = false; if (!online) { delay(OFFLINE_BANNER_MS); late = true } }
    val a by animateFloatAsState(if (banner && late && !online && app.hub.configured) 1f else 0f, tween(300), label = "banner")
    if (a == 0f) return
    val hhmm = if (since <= 0) "—" else HHMM.format(Instant.ofEpochMilli(since).atZone(app.zone()))
    Box(Modifier.fillMaxSize().padding(top = 16.dp), contentAlignment = Alignment.TopCenter) {
        Tile(Modifier.height(56.dp).graphicsLayer { alpha = a }, alpha = 0.92f, radius = 28, onClick = { shell.go("rete") }) {
            Row(Modifier.align(Alignment.Center).padH(28), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                Box(Modifier.size(14.dp).clip(CircleShape).background(Orange))
                T(stringResource(R.string.banner_offline, hhmm), 24, weight = 700)
            }
        }
    }
}

const val OFFLINE_BANNER_MS = 20_000L
private val HHMM = DateTimeFormatter.ofPattern("HH:mm")
