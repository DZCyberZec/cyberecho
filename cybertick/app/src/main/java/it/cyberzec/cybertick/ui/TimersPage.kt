package it.cyberzec.cybertick.ui

import android.content.Context
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import it.cyberzec.cybertick.Alarm
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.Days
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.Timer
import it.cyberzec.cybertick.ToolRegistry
import it.cyberzec.cybertick.json
import it.cyberzec.cybertick.minuteOf
import kotlinx.coroutines.delay
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.longOrNull

/** Timer e sveglie, PAGES-SPEC §4. */
@Composable
fun TimersRoute(app: App) {
    val shell = LocalShell.current
    val c = LocalColors.current
    val timers by app.timers.timers.collectAsState()
    val ringing by app.timers.ringing.collectAsState()
    val all by app.alarms.engine.alarms.collectAsState()
    val profile by app.hub.profileJson.collectAsState()
    val ctx = LocalContext.current
    val presets = remember(profile) { presets(profile, ctx) }
    val now by produceState(System.currentTimeMillis()) { while (true) { delay(250); value = System.currentTimeMillis() } }
    var custom by remember { mutableStateOf(false) }
    var editing by remember { mutableStateOf<Alarm?>(null) } // id "" = a new one
    val alarms = all.filterNot { it.snooze }.sortedBy { it.hour * 60 + it.minute }

    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.timers_title), { shell.go("home") })
        Column(Modifier.offset(24.dp, 112.dp).size(736.dp, 664.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Label(stringResource(R.string.timer), c.accent)
            Box(Modifier.weight(1f).fillMaxWidth()) {
                if (timers.isEmpty()) Tile(Modifier.fillMaxSize(), alpha = 0.36f) {
                    Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
                        T(stringResource(R.string.no_timer_active), 30, weight = 800)
                        T(stringResource(R.string.timers_empty_hint), 24, weight = 500, color = c.dim)
                    }
                } else LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    itemsIndexed(timers, key = { _, t -> t.id }) { i, t ->
                        TimerRow(t, now, ringing?.id == t.id, Modifier.rise(i), { app.timers.extend(t.id, it) }) { app.timers.cancel(t.id) }
                    }
                }
            }
            Spacer(Modifier.height(4.dp))
            (presets + (stringResource(R.string.preset_custom) to 0L)).chunked(3).forEachIndexed { r, row ->
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    row.forEachIndexed { k, (label, s) ->
                        Tile(Modifier.weight(1f).height(96.dp).rise(r * 3 + k), alpha = 0.42f, onClick = {
                            if (s == 0L) custom = true else runCatching { app.timers.start(s * 1000, label) }
                        }) {
                            Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
                                T(label, 26, weight = 700)
                                if (s > 0) T(mins(s), 22, weight = 700, font = DmSans, color = c.accent)
                            }
                        }
                    }
                    repeat(3 - row.size) { Box(Modifier.weight(1f)) }
                }
            }
        }
        Column(Modifier.offset(776.dp, 112.dp).size(480.dp, 664.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Label(stringResource(R.string.alarms), c.accent)
            Box(Modifier.weight(1f).fillMaxWidth()) {
                if (alarms.isEmpty()) Tile(Modifier.fillMaxSize()) {
                    T(stringResource(R.string.no_alarms), 26, Modifier.align(Alignment.Center), weight = 700, color = c.dim)
                } else LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    itemsIndexed(alarms, key = { _, a -> a.id }) { i, a ->
                        AlarmRow(a, Modifier.rise(i), { app.alarms.engine.setOn(a.id, it) }) { editing = a }
                    }
                }
            }
            SecondaryButton(stringResource(R.string.new_alarm), Modifier.fillMaxWidth().height(88.dp)) { editing = Alarm("", 7, 0) }
        }
        if (custom) TimerSheet(now, timers, { ms, l -> runCatching { app.timers.start(ms, l) }; custom = false }, app.timers::cancel) { custom = false }
        editing?.let { a ->
            AlarmSheet(a, onSave = { h, m, d, l ->
                if (a.id.isEmpty()) app.alarms.engine.set(h, m, d, l) else app.alarms.engine.update(a.id, h, m, d, l)
                editing = null
            }, onDelete = { app.alarms.engine.delete(a.id); editing = null }) { editing = null }
        }
    }
}

@Composable
private fun TimerRow(t: Timer, now: Long, ringing: Boolean, modifier: Modifier, onAdd: (Long) -> Unit, onCancel: () -> Unit) {
    val c = LocalColors.current
    val pulse = if (ringing) rememberInfiniteTransition(label = "ring").animateFloat(0.6f, 1f, infiniteRepeatable(tween(800), RepeatMode.Reverse), label = "a") else null
    val fg = if (ringing) Ink else c.text
    Tile(modifier.fillMaxWidth().height(120.dp).drawBehind { pulse?.let { drawRect(c.accent.copy(alpha = it.value)) } }, alpha = 0.40f) {
        Row(Modifier.fillMaxSize().padding(start = 24.dp, end = 16.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Column(Modifier.weight(1f)) {
                T(t.label.ifEmpty { stringResource(R.string.timer_default) }, 28, weight = 700, color = fg)
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    T(fmtTimer(t.leftMs(now)), 56, weight = 700, font = DmSans, color = fg, tight = true)
                    Progress(t.leftMs(now).toFloat() / t.totalMs, Modifier.weight(1f).padding(end = 8.dp))
                }
            }
            Square("+1'", fg, stringResource(R.string.add_minutes, 1)) { onAdd(60_000) }
            Square("+5'", fg, stringResource(R.string.add_minutes, 5)) { onAdd(300_000) }
            Square("✕", fg, stringResource(R.string.cancel)) { onCancel() }
        }
    }
}

@Composable
private fun Square(text: String, color: Color, desc: String, onClick: () -> Unit) =
    Tile(Modifier.size(88.dp), alpha = 0.45f, onClick = onClick, desc = desc) {
        T(text, 30, Modifier.align(Alignment.Center), weight = 700, font = DmSans, color = color)
    }

@Composable
private fun AlarmRow(a: Alarm, modifier: Modifier, onToggle: (Boolean) -> Unit, onEdit: () -> Unit) {
    val c = LocalColors.current
    val fg = if (a.on) c.text else c.text.copy(alpha = 0.5f)
    Tile(modifier.fillMaxWidth().height(104.dp), alpha = 0.40f, onClick = onEdit) {
        Row(Modifier.fillMaxSize().padding(horizontal = 24.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                T(a.hhmm, 48, weight = 700, font = DmSans, color = fg, tight = true)
                T(Days.italian(a.days) + if (a.label.isNotEmpty()) " · " + a.label else "", 22, Modifier.padding(top = 6.dp), weight = 600, color = fg.copy(alpha = fg.alpha * 0.8f))
            }
            val desc = stringResource(R.string.alarm_at, a.hhmm)
            Box(Modifier.width(112.dp).semantics { contentDescription = desc }) { Toggle("", a.on, onToggle) }
        }
    }
}

/** Lunedì first, as on an Italian calendar; values are [Days] bits (bit 0 Sunday). */
private val DAY_CHIPS = listOf("L" to 1, "M" to 2, "M" to 3, "G" to 4, "V" to 5, "S" to 6, "D" to 0)

@Composable
private fun AlarmSheet(a: Alarm, onSave: (Int, Int, Int, String) -> Unit, onDelete: () -> Unit, onClose: () -> Unit) {
    val c = LocalColors.current
    var hhmm by remember { mutableStateOf(a.hhmm) }
    var days by remember { mutableStateOf(a.days) }
    var label by remember { mutableStateOf(a.label) }
    Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.55f)).clickable(remember { MutableInteractionSource() }, null, onClick = onClose)) {
        Tile(Modifier.align(Alignment.Center).width(800.dp).clickable(remember { MutableInteractionSource() }, null) {}, alpha = 0.97f) {
            Column(Modifier.padding(32.dp), verticalArrangement = Arrangement.spacedBy(20.dp)) {
                T(stringResource(if (a.id.isEmpty()) R.string.new_alarm_title else R.string.edit_alarm), 34, weight = 800)
                TimeStep(stringResource(R.string.alarm_time), hhmm) { hhmm = it }
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    DAY_CHIPS.forEach { (d, bit) ->
                        val on = days and (1 shl bit) != 0
                        Hit88({ days = days xor (1 shl bit) }, Modifier.weight(1f).semantics { selected = on }, Role.Checkbox) { // chip 80 tall, tap area 88
                            Box(
                                Modifier.fillMaxWidth().height(80.dp).clip(RoundedCornerShape(20.dp)).background(if (on) c.accent else Color.White.copy(alpha = 0.10f)),
                                contentAlignment = Alignment.Center,
                            ) { T(d, 28, weight = 800, color = if (on) Ink else c.text) }
                        }
                    }
                }
                T(Days.italian(days), 22, weight = 600, color = c.dim)
                TextBox(label, stringResource(R.string.alarm_label)) { label = it }
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    if (a.id.isNotEmpty()) SecondaryButton(stringResource(R.string.delete), Modifier.height(72.dp).width(200.dp), Orange, onDelete)
                    Spacer(Modifier.weight(1f))
                    Pill(stringResource(R.string.cancel), Modifier.height(72.dp), onClose)
                    PrimaryButton(stringResource(R.string.save)) {
                        val m = minuteOf(hhmm) ?: 0
                        onSave(m / 60, m % 60, days, label)
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------- small pieces shared by WP A's pages

/** Secondary action: [color] outline on an α .12 fill. */
@Composable
internal fun SecondaryButton(text: String, modifier: Modifier = Modifier, color: Color = LocalColors.current.accent, onClick: () -> Unit) =
    Box(
        modifier.clip(RoundedCornerShape(22.dp)).background(color.copy(alpha = 0.12f)).border(2.dp, color, RoundedCornerShape(22.dp))
            .clickable(remember { MutableInteractionSource() }, null, role = Role.Button, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) { T(text, 26, weight = 800, color = color) }

/** A one-line text input with a placeholder. */
@Composable
internal fun TextBox(value: String, hint: String, modifier: Modifier = Modifier, onGo: (() -> Unit)? = null, onChange: (String) -> Unit) {
    val c = LocalColors.current
    Box(modifier.fillMaxWidth().height(72.dp).clip(RoundedCornerShape(18.dp)).background(Ink.copy(alpha = 0.5f))
        .border(1.dp, Color.White.copy(alpha = 0.2f), RoundedCornerShape(18.dp)).padding(horizontal = 20.dp), contentAlignment = Alignment.CenterStart) {
        if (value.isEmpty()) T(hint, 24, weight = 500, color = c.faint)
        BasicTextField(value, onChange, Modifier.fillMaxWidth(), singleLine = true, cursorBrush = SolidColor(c.accent),
            textStyle = TextStyle(color = c.text, fontSize = 24.sp, fontFamily = Manrope), keyboardOptions = KeyboardOptions(autoCorrectEnabled = false, imeAction = if (onGo != null) ImeAction.Go else ImeAction.Default),
            keyboardActions = KeyboardActions(onGo = { onGo?.invoke() }))
    }
}

/** Enter: 250 ms fade + 12 px rise, staggered 30 ms by [index] (PAGES-SPEC §0). */
@Composable
internal fun Modifier.rise(index: Int): Modifier {
    val a = remember { Animatable(0f) }
    LaunchedEffect(Unit) { delay(30L * index.coerceAtMost(12)); a.animateTo(1f, tween(250)) }
    return graphicsLayer { alpha = a.value; translationY = (1 - a.value) * 12.dp.toPx() }
}

internal fun mins(s: Long) = if (s % 60 == 0L) "${s / 60}'" else "${s / 60}' ${s % 60}\""

/** (label, seconds) from the profile's "timer_presets", else the bundled default_profile.json's. */
internal fun presets(profile: JsonObject, ctx: Context): List<Pair<String, Long>> {
    fun parse(o: JsonObject?) = (o?.get("timer_presets") as? JsonArray)?.mapNotNull { e ->
        val p = e as? JsonObject ?: return@mapNotNull null
        val l = p["label"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
        val s = p["s"]?.jsonPrimitive?.longOrNull?.takeIf { it in 1..86_400 } ?: return@mapNotNull null
        l to s
    }?.takeIf { it.isNotEmpty() }
    return parse(profile) ?: parse(runCatching { json.parseToJsonElement(ctx.assets.open("default_profile.json").bufferedReader().readText()).jsonObject }.getOrNull()).orEmpty()
}

/** Timer e sveglie's voice tools: the built-in start/list/cancel_timers and alarm tools already cover this page. */
@Suppress("UNUSED_PARAMETER")
fun registerTimersPageTools(app: App, r: ToolRegistry) {}
