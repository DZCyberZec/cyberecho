package it.cyberzec.cybertick.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.json
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId

// ---------------------------------------------------------------- Notifiche (HANDOFF §12aw): the server's log of the house's alerts

/** One of `GET api/v1/notifications` (cucina-app/notifications.py); [at] in epoch ms. */
data class Notification(val id: String, val type: String, val source: String, val title: String, val detail: String?, val at: Long, val read: Boolean)

private fun JsonObject.str(k: String) = (this[k] as? JsonPrimitive)?.contentOrNull

internal fun notificationsOf(root: JsonObject?): List<Notification> = (root?.get("notifications") as? JsonArray).orEmpty().mapNotNull { e ->
    val o = e as? JsonObject ?: return@mapNotNull null
    val id = o.str("id") ?: return@mapNotNull null
    val at = o.str("at")?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() } ?: return@mapNotNull null
    Notification(id, o.str("type").orEmpty(), o.str("source").orEmpty(), o.str("title") ?: return@mapNotNull null, o.str("detail"), at,
        (o["read"] as? JsonPrimitive)?.booleanOrNull == true)
}.sortedByDescending { it.at } // the server sends newest first; the page does not depend on it

/** `state.notifications_unread` (a profile without the Notifiche screen has none: 0). */
internal fun unreadOf(s: JsonObject?): Int = ((s?.get("notifications_unread") as? JsonPrimitive)?.intOrNull ?: 0).coerceAtLeast(0)

private val DAYS = listOf("lun", "mar", "mer", "gio", "ven", "sab", "dom")
private val MONTHS = listOf("gen", "feb", "mar", "apr", "mag", "giu", "lug", "ago", "set", "ott", "nov", "dic")

/** «oggi 19:30», «ieri 22:05», «ven 6 nov 08:10». */
internal fun whenLabel(ms: Long, nowMs: Long, zone: ZoneId): String {
    val t = Instant.ofEpochMilli(ms).atZone(zone)
    val days = java.time.temporal.ChronoUnit.DAYS.between(t.toLocalDate(), Instant.ofEpochMilli(nowMs).atZone(zone).toLocalDate())
    val hm = "%02d:%02d".format(t.hour, t.minute)
    return when (days) {
        0L -> "oggi $hm"
        1L -> "ieri $hm"
        else -> "${DAYS[t.dayOfWeek.value - 1]} ${t.dayOfMonth} ${MONTHS[t.monthValue - 1]} $hm"
    }
}

/** «Lavatrice finita · cotone 40° · oggi 19:30». */
internal fun notificationLine(n: Notification, nowMs: Long, zone: ZoneId) = listOfNotNull(n.title, n.detail, whenLabel(n.at, nowMs, zone)).joinToString(" · ")

/** What a tap or the "all" button sends to POST api/v1/notifications/read. */
internal fun readBody(ids: List<String>?): String = buildJsonObject { if (ids == null) put("all", true) else putJsonArray("ids") { ids.forEach { add(JsonPrimitive(it)) } } }.toString()

internal fun markRead(list: List<Notification>, ids: List<String>?) = list.map { if (ids == null || it.id in ids) it.copy(read = true) else it }

@Composable
fun NotificationsRoute(app: App) {
    val shell = LocalShell.current
    val online by app.hub.online.collectAsState()
    val lastSync by app.hub.lastSync.collectAsState()
    val scope = rememberCoroutineScope()
    val zone = app.zone()
    var items by remember { mutableStateOf<List<Notification>?>(null) } // null until the first answer
    val now by produceState(System.currentTimeMillis()) { while (true) { delay(30_000); value = System.currentTimeMillis() } }
    LaunchedEffect(Unit) {
        while (true) {
            val got = withContext(Dispatchers.IO) {
                runCatching { app.hub.api().let { it.call(it.get("api/v1/notifications")) }.let { json.parseToJsonElement(it) as? JsonObject } }.getOrNull()
            }
            if (got != null) items = notificationsOf(got)
            delay(5_000)
        }
    }
    val send = { ids: List<String>? ->
        items = items?.let { markRead(it, ids) } // at once; the server confirms with the next poll
        scope.launch {
            withContext(Dispatchers.IO) { runCatching { app.hub.api().post("api/v1/notifications/read", readBody(ids)) } }
            app.hub.refresh()
        }
        Unit
    }
    val list = items.orEmpty()
    val unread = list.count { !it.read }
    val c = LocalColors.current
    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.nav_notifications), { shell.go("home") }) {
            if (!online) OfflineChip(lastSync, zone)
            if (unread > 0) HeaderPill(stringResource(R.string.notif_mark_all)) { send(null) }
        }
        when {
            items == null -> if (!online) StateCard("bell", stringResource(R.string.notif_unreachable), stringResource(R.string.notif_unreachable_hint), Modifier.align(Alignment.Center))
            list.isEmpty() -> StateCard("bell", stringResource(R.string.notif_empty), stringResource(R.string.notif_empty_hint), Modifier.align(Alignment.Center))
            else -> LazyColumn(
                Modifier.offset(0.dp, 104.dp).width(1280.dp).height(696.dp), contentPadding = PaddingValues(24.dp, 8.dp, 24.dp, 24.dp),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                items(list, key = { it.id }) { n ->
                    val line = notificationLine(n, now, zone)
                    Tile(Modifier.fillMaxWidth().height(88.dp), alpha = if (n.read) 0.28f else 0.5f, desc = line, onClick = if (n.read) null else ({ send(listOf(n.id)) })) {
                        Row(Modifier.fillMaxSize().padding(horizontal = 24.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(20.dp)) {
                            Box(Modifier.size(14.dp).clip(CircleShape).background(if (n.read) androidx.compose.ui.graphics.Color.Transparent else c.accent))
                            Icon(iconOf(n), 40.dp, if (n.read) c.dim else if (n.type.contains("problem")) Amber else c.accent, 1.8f)
                            T(line, 30, Modifier.weight(1f), weight = if (n.read) 500 else 700, color = if (n.read) c.dim else c.text)
                        }
                    }
                }
            }
        }
    }
}

private fun iconOf(n: Notification) = when {
    n.type.contains("problem") -> "alert"
    n.source == "washer" || n.source == "dryer" -> n.source
    else -> "bell"
}
