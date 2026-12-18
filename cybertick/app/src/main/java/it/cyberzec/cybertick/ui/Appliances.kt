package it.cyberzec.cybertick.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** One of `state.appliances` (HANDOFF §12at): washer and dryer, read only. A profile without the key has none. */
data class Appliance(val id: String, val name: String, val state: String, val remainingMin: Int?, val endsAt: Long?, val doneAt: Long?, val problem: String?,
                     val startsAt: Long? = null) {
    /** A tap on "finita" hides this finished cycle; the next one (another done_at) shows again. */
    val key get() = "$id@${doneAt ?: 0}"
}

/** One of `state.appliance_events`; [speak] is the server's decision (8-22, under 15 minutes old). */
data class ApplianceEvent(val id: String, val speech: String, val speak: Boolean)

private fun JsonObject.str(k: String) = (this[k] as? JsonPrimitive)?.contentOrNull
private fun JsonObject.at(k: String) = str(k)?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() }

internal fun appliancesOf(s: JsonObject?): List<Appliance> = (s?.get("appliances") as? JsonArray).orEmpty().mapNotNull { e ->
    val o = e as? JsonObject ?: return@mapNotNull null
    val id = o.str("id") ?: return@mapNotNull null
    Appliance(id, o.str("name") ?: id, o.str("state") ?: "idle", (o["remaining_min"] as? JsonPrimitive)?.intOrNull, o.at("ends_at"), o.at("done_at"), o.str("problem"), o.at("starts_at"))
}

internal fun applianceEventsOf(s: JsonObject?): List<ApplianceEvent> = (s?.get("appliance_events") as? JsonArray).orEmpty().mapNotNull { e ->
    val o = e as? JsonObject ?: return@mapNotNull null
    val id = o.str("id") ?: return@mapNotNull null
    ApplianceEvent(id, o.str("speech").orEmpty(), (o["speak"] as? JsonPrimitive)?.booleanOrNull == true)
}

/** Running, paused and scheduled (delayed start, §12ax) always; done until the tap or until the server says idle; idle and offline never. */
internal fun shownAppliances(all: List<Appliance>, dismissed: Collection<String>) =
    all.filter { it.state == "running" || it.state == "paused" || (it.state == "scheduled" && it.startsAt != null) || (it.state == "done" && it.key !in dismissed) }

/** Minutes to go: from the end time when there is one (it keeps counting between polls), else the server's number. */
internal fun leftMin(a: Appliance, nowMs: Long): Int? =
    if (a.state == "running" && a.endsAt != null) ((a.endsAt - nowMs + 59_999) / 60_000).toInt().coerceAtLeast(0) else a.remainingMin

internal fun fmtLeft(min: Int) = when {
    min <= 0 -> "meno di 1 min"
    min < 60 -> "$min min"
    min % 60 == 0 -> "${min / 60} h"
    else -> "${min / 60} h %02d".format(min % 60)
}

private val CLOCK = DateTimeFormatter.ofPattern("HH:mm")
private fun hhmm(ms: Long, zone: ZoneId) = CLOCK.format(Instant.ofEpochMilli(ms).atZone(zone))

/** «alle 23:00», «domani alle 05:01»: the day only when it is not today (at [nowMs]). */
private fun whenOf(ms: Long, nowMs: Long, zone: ZoneId, pre: String = "alle"): String { // the end («verso le») never carries the day
    val days = java.time.temporal.ChronoUnit.DAYS.between(Instant.ofEpochMilli(nowMs).atZone(zone).toLocalDate(), Instant.ofEpochMilli(ms).atZone(zone).toLocalDate())
    return (if (days == 1L && pre == "alle") "domani " else "") + "$pre ${hhmm(ms, zone)}"
}

/** «Lavatrice · 1 h 12», «Lavatrice · parte alle 23:00» or «Lavatrice finita». */
internal fun applianceTitle(a: Appliance, nowMs: Long, zone: ZoneId = ZoneId.systemDefault()) = when {
    a.state == "done" -> "${a.name} finita"
    a.state == "scheduled" -> a.startsAt?.let { "${a.name} · parte ${whenOf(it, nowMs, zone)}" } ?: a.name
    else -> leftMin(a, nowMs)?.let { "${a.name} · ${fmtLeft(it)}" } ?: a.name
}

/** «finisce alle 16:12», «finisce verso le 01:10» (delayed start), «in pausa», «alle 14:35»; a machine problem (filter, full tank, error) wins. */
internal fun applianceSub(a: Appliance, zone: ZoneId, nowMs: Long = System.currentTimeMillis()): String? = a.problem ?: when (a.state) {
    "running" -> a.endsAt?.let { "finisce alle ${hhmm(it, zone)}" }
    "scheduled" -> a.endsAt?.let { "finisce ${whenOf(it, nowMs, zone, "verso le")}" }
    "paused" -> "in pausa"
    else -> a.doneAt?.let { "alle ${hhmm(it, zone)}" }
}

/**
 * The tile's lines for one machine. A delayed start does not fit on two lines («Lavatrice · parte alle 23:00» is cut at 44 sp), so alone it gets
 * three: name / «parte alle 23:00» / «finisce verso le 01:10»; with two machines (or in the strip) two: name / «parte alle 23:00 · fine 01:10».
 */
internal fun applianceLines(a: Appliance, nowMs: Long, zone: ZoneId, roomy: Boolean): List<String> {
    if (a.state != "scheduled" || a.problem != null) return listOfNotNull(applianceTitle(a, nowMs, zone), applianceSub(a, zone, nowMs))
    val start = a.startsAt?.let { "parte ${whenOf(it, nowMs, zone)}" }
    return if (roomy) listOfNotNull(a.name, start, applianceSub(a, zone, nowMs))
    else listOfNotNull(a.name, listOfNotNull(start, a.endsAt?.let { "fine ${hhmm(it, zone)}" }).joinToString(" · "))
}

/**
 * The Home block for the machines that are on or just finished. Full size (two lines per machine) in the Energia slot while the Solis
 * is not there; [compact] is one line in the strip under the weather. A tap hides a finished machine (running ones do not react).
 */
@Composable
fun ApplianceTile(items: List<Appliance>, now: Long, zone: ZoneId, modifier: Modifier, compact: Boolean, onDismiss: (Appliance) -> Unit) {
    val c = LocalColors.current
    fun tint(a: Appliance) = when (a.state) { "running" -> c.accent2; "scheduled" -> c.dim; "paused" -> Amber; else -> c.accent }
    fun kind(a: Appliance) = if (a.id == "dryer") "dryer" else "washer"
    @Composable fun tap(a: Appliance) = if (a.state == "done") Modifier.clickable(remember { MutableInteractionSource() }, null, role = Role.Button) { onDismiss(a) } else Modifier
    if (compact) {
        val a = items.first()
        Tile(modifier, alpha = 0.55f, radius = 32, desc = applianceTitle(a, now, zone)) {
            Row(Modifier.fillMaxSize().then(tap(a)).padding(horizontal = 24.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                Icon(kind(a), 36.dp, tint(a), 1.8f)
                T(applianceLines(a, now, zone, false).joinToString(" · "), 26, Modifier.weight(1f), weight = 700)
                if (items.size > 1) Box(Modifier.height(36.dp).clip(RoundedCornerShape(18.dp)).background(tint(a).copy(alpha = 0.18f)).padH(14), contentAlignment = Alignment.Center) {
                    T("+${items.size - 1}", 22, weight = 800, color = tint(a))
                }
            }
        }
        return
    }
    val one = items.size == 1
    Tile(modifier, onClick = null) {
        Column(Modifier.fillMaxSize().padding(horizontal = 22.dp, vertical = 10.dp), verticalArrangement = Arrangement.SpaceEvenly) {
            items.take(2).forEach { a ->
                Row(Modifier.fillMaxWidth().then(tap(a)), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(18.dp)) {
                    Icon(kind(a), if (one) 72.dp else 48.dp, tint(a), 1.6f)
                    Column {
                        val lines = applianceLines(a, now, zone, one)
                        T(lines.first(), if (one) 44 else 32, weight = 800)
                        lines.drop(1).forEachIndexed { i, l ->
                            val start = one && a.state == "scheduled" && a.problem == null && i == 0 // «parte alle 23:00» is the news: brighter and larger
                            T(l, if (start) 32 else if (one) 28 else 22, weight = if (start) 700 else 600, color = if (start) c.text else c.dim)
                        }
                    }
                }
            }
        }
    }
}
