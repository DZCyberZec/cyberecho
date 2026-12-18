package it.cyberzec.cybertick.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import it.cyberzec.cybertick.app
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.unit.sp
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import it.cyberzec.cybertick.Light
import it.cyberzec.cybertick.Profile
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.State
import it.cyberzec.cybertick.Timer
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

private val IT = Locale.ITALIAN
private val HM = DateTimeFormatter.ofPattern("HH:mm", IT)
private val DATE = DateTimeFormatter.ofPattern("EEEE d MMMM", IT)

@Composable
fun Home(
    now: Long, zone: ZoneId, state: State?, profile: Profile, night: Boolean, configured: Boolean,
    quick: List<Light>, isOn: (Light) -> Boolean, onToggle: (Light) -> Unit,
    timers: List<Timer>, onTimers: () -> Unit, go: (String) -> Unit, lightsOn: Int,
) {
    val app = LocalContext.current.app
    if (!configured || OnboardingFlow.active) return Onboarding(app)
    val c = LocalColors.current
    val t = Instant.ofEpochMilli(now).atZone(zone)
    val w = state?.weather
    val extra by app.hub.stateJson.collectAsState()
    // washer/dryer (HANDOFF §12at): the Energia slot while the Solis is not there, else a line under the weather; nothing without the key or when idle
    val appl = shownAppliances(appliancesOf(extra), app.appliances.dismissed)
    val solis = state?.energy?.configured == true
    val energyTile = "energia" in profile.screens && profile.energy.enabled
    val dismissAppl = { a: Appliance -> app.appliances.dismiss(a.key) }
    val meteo = { go("meteo") } // go() ignores it when the profile has no Meteo
    Box(Modifier.fillMaxSize()) {
        // bare text (date, Max/Min) sits straight on the sky: a soft shade from the left edge, only on bright skies
        val lift = LocalTileLift.current
        if (lift > 0.01f) Box(Modifier.width(720.dp).fillMaxHeight().background(Brush.horizontalGradient(0f to Ink.copy(alpha = lift * 2.2f), 0.85f to Ink.copy(alpha = lift * 2f), 1f to Ink.copy(alpha = 0f))))
        // ---------------- clock, date, weather
        Column(Modifier.offset(48.dp, 36.dp).width(640.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            T(HM.format(t), 168, weight = 700, font = DmSans, spacing = -0.03f, tight = true)
            T(DATE.format(t).replaceFirstChar { it.titlecase(IT) }, 32, color = c.text.copy(alpha = 0.85f))
            if (w != null) Row(Modifier.padding(top = 18.dp).clickable(remember { MutableInteractionSource() }, null, role = Role.Button, onClick = meteo), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(20.dp)) {
                Icon(w.icon, 72.dp, stroke = 1.8f, night = night)
                T("${w.temp}°", 96, weight = 700, font = DmSans, tight = true)
                Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    T(w.desc, 30)
                    if (w.rainUntil != null) T(stringResource(R.string.rain_until, w.rainUntil), 24, color = RainBlue)
                    else T(stringResource(R.string.max_min_place, w.max, w.min, state.location), 24, weight = 500, color = c.dim)
                }
            }
        }

        // ---------------- 6-hour strip, or tomorrow in the evening
        val strip = Modifier.offset(48.dp, 420.dp).width(640.dp).height(150.dp)
        val tom = w?.tomorrow
        when {
            !configured -> Tile(strip, onClick = { go("impostazioni") }) {
                Column(Modifier.padding(horizontal = 24.dp, vertical = 18.dp).fillMaxSize(), verticalArrangement = Arrangement.SpaceBetween) {
                    Label(stringResource(R.string.setup_label), c.accent)
                    T(stringResource(R.string.setup_title), 30)
                    T(stringResource(R.string.setup_sub), 22, color = c.dim)
                }
            }
            tom != null && t.hour >= 18 -> Tile(strip, alpha = 0.42f, onClick = meteo) {
                Column(Modifier.padding(horizontal = 24.dp, vertical = 18.dp).fillMaxSize(), verticalArrangement = Arrangement.SpaceBetween) {
                    Label(stringResource(R.string.tomorrow))
                    T(tom.desc, 30)
                    T(stringResource(R.string.max_min, tom.max, tom.min) + (tom.pop?.let { stringResource(R.string.pop, it) } ?: ""), 24, weight = 500, color = c.dim)
                }
            }
            w != null && w.hourly.isNotEmpty() -> Tile(strip, alpha = 0.32f, onClick = meteo) {
                Row(Modifier.padding(horizontal = 24.dp, vertical = 18.dp).fillMaxSize()) {
                    w.hourly.take(6).forEach { h ->
                        Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(8.dp)) {
                            T(h.h, 22, weight = 500, color = if (h.rain) RainBlue else c.faint)
                            Icon(h.icon, 38.dp, night = h.night)
                            T("${h.temp}°", 28, weight = 800, color = if (h.rain) RainBlue else c.text)
                        }
                    }
                }
            }
        }

        // ---------------- right column
        Column(Modifier.offset(720.dp, 36.dp).width(512.dp), verticalArrangement = Arrangement.spacedBy(16.dp)) {
            TimerTile(now, timers, state, zone) { if ("timer" in profile.screens) go("timer") else onTimers() }
            if (appl.isNotEmpty() && !(energyTile && solis)) ApplianceTile(appl, now, zone, Modifier.fillMaxWidth().height(168.dp), false, dismissAppl)
            else if (energyTile) EnergyTile(state, onClick = { go("energia") })
            Tile(Modifier.fillMaxWidth().height(196.dp)) {
                Column(Modifier.padding(horizontal = 22.dp, vertical = 18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Label(stringResource(R.string.quick_lights))
                    Row(Modifier.fillMaxSize(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        if (quick.isEmpty()) T(stringResource(R.string.no_quick_lights), 22, Modifier.align(Alignment.CenterVertically), color = c.dim)
                        quick.take(3).forEach { l -> LightButton(l, isOn(l), Modifier.weight(1f).fillMaxHeight()) { onToggle(l) } }
                    }
                }
            }
        }

        val alerts = alertsOf(extra)
        if (appl.isNotEmpty() && energyTile && solis && alerts.none { "${it.id}@${it.since}" !in dismissed })
            ApplianceTile(appl, now, zone, Modifier.offset(48.dp, 592.dp).width(640.dp).height(64.dp), true, dismissAppl)
        AlertPill(alerts, Modifier.offset(48.dp, 592.dp).width(640.dp).height(64.dp)) { go("scene") }
        NavBar(profile, lightsOn, shoppingOpen(extra), unreadOf(extra), go)
    }
}

/** One of `state.alerts` (scenes.py): most severe first; [since] changes when the entity's state does. */
data class HomeAlert(val id: String, val text: String, val level: String, val since: Long)

internal fun alertsOf(s: JsonObject?): List<HomeAlert> = (s?.get("alerts") as? JsonArray).orEmpty().mapNotNull { e ->
    val o = e as? JsonObject ?: return@mapNotNull null
    fun str(k: String) = (o[k] as? JsonPrimitive)?.contentOrNull
    val id = str("id") ?: return@mapNotNull null
    HomeAlert(id, str("text") ?: id, str("level") ?: "info", (o["since"] as? JsonPrimitive)?.doubleOrNull?.toLong() ?: 0)
}.sortedBy { if (it.level == "warn") 0 else 1 }

/** `state.shopping.open` (shopping.py), or null without the Spesa backend. */
internal fun shoppingOpen(s: JsonObject?): Int? = ((s?.get("shopping") as? JsonObject)?.get("open") as? JsonPrimitive)?.intOrNull

/** Dismissed alerts as "id@since": an alert comes back once its state changes. Process-wide, like the Home itself. */
private val dismissed = mutableStateListOf<String>()

@Composable
private fun AlertPill(all: List<HomeAlert>, modifier: Modifier, onClick: () -> Unit) {
    val shown = all.filter { "${it.id}@${it.since}" !in dismissed }
    val a = shown.firstOrNull() ?: return
    val tint = if (a.level == "warn") Amber else LocalColors.current.accent2
    Tile(modifier, alpha = 0.55f, radius = 32, onClick = onClick, desc = a.text) {
        Row(Modifier.fillMaxSize().padding(start = 24.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            Icon("alert", 32.dp, tint)
            T(a.text, 26, Modifier.weight(1f), weight = 700)
            if (shown.size > 1) Box(Modifier.height(36.dp).clip(RoundedCornerShape(18.dp)).background(tint.copy(alpha = 0.18f)).padH(14), contentAlignment = Alignment.Center) {
                T("+${shown.size - 1}", 22, weight = 800, color = tint)
            }
            val close = stringResource(R.string.alert_dismiss)
            Box(Modifier.fillMaxHeight().width(88.dp).clickable(remember { MutableInteractionSource() }, null, role = Role.Button) { dismissed += "${a.id}@${a.since}" }
                .semantics { contentDescription = close }, contentAlignment = Alignment.Center) { T("✕", 28, weight = 700, color = LocalColors.current.dim) }
        }
    }
}

@Composable
private fun LightButton(l: Light, on: Boolean, modifier: Modifier, onClick: () -> Unit) {
    val c = LocalColors.current
    val shape = RoundedCornerShape(18.dp)
    val state = stringResource(if (on) R.string.on else R.string.off)
    Box(
        modifier.clip(shape)
            .background(if (on) c.accent else Ink.copy(alpha = 0.4f))
            .then(if (on) Modifier else Modifier.border(1.dp, Color.White.copy(alpha = 0.22f), shape))
            .clickable(enabled = l.available, onClick = onClick)
            .semantics { role = Role.Switch; stateDescription = state },
        contentAlignment = Alignment.Center,
    ) {
        T(l.name, 24, weight = if (on) 800 else 700, color = if (on) Ink else if (l.available) c.text else c.text.copy(alpha = 0.4f), align = TextAlign.Center)
    }
}

@Composable
private fun TimerTile(now: Long, timers: List<Timer>, state: State?, zone: ZoneId, onClick: () -> Unit) {
    val c = LocalColors.current
    Tile(Modifier.fillMaxWidth().height(200.dp), onClick = onClick) {
        Row(Modifier.padding(horizontal = 26.dp, vertical = 18.dp).fillMaxSize(), horizontalArrangement = Arrangement.spacedBy(20.dp)) {
            val first = timers.firstOrNull()
            Column(Modifier.weight(1f).fillMaxHeight(), verticalArrangement = Arrangement.SpaceBetween) {
                if (first == null) {
                    Label(stringResource(R.string.no_timer))
                    val sun = state?.sun
                    if (sun != null) {
                        val ev = listOf(Triple("rise", R.string.sunrise, sun.sunriseTxt), Triple("set", R.string.sunset, sun.sunsetTxt))
                        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            sunOrder(now / 1000, sun.sunrise, sun.sunset, ev).forEach { (k, n, txt) ->
                                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                    Icon(k, 36.dp); T(stringResource(n), 26, weight = 600); T(txt, 26, weight = 800)
                                }
                            }
                        }
                    }
                    T(stringResource(R.string.tap_for_timer), 22, color = c.dim)
                } else {
                    Label(stringResource(R.string.timer) + if (first.label.isNotEmpty()) " · " + first.label.uppercase(IT) else "", c.accent)
                    T(fmtTimer(first.leftMs(now)), 80, weight = 700, font = DmSans, tight = true)
                    Progress(first.leftMs(now).toFloat() / first.totalMs)
                }
            }
            if (timers.size > 1) Row(Modifier.fillMaxHeight()) {
                Box(Modifier.width(1.dp).fillMaxHeight().background(Color.White.copy(alpha = 0.18f)))
                Column(Modifier.width(170.dp).fillMaxHeight().padding(start = 18.dp), verticalArrangement = Arrangement.spacedBy(10.dp, Alignment.CenterVertically)) {
                    timers.drop(1).take(2).forEach { x ->
                        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                            T(x.label.ifEmpty { stringResource(R.string.timer_default) }, 22, Modifier.weight(1f), weight = 500, color = c.dim)
                            T(fmtTimer(x.leftMs(now)), 22, weight = 700, font = DmSans)
                        }
                    }
                    if (timers.size > 3) Box(Modifier.height(34.dp).clip(RoundedCornerShape(17.dp)).background(c.accent.copy(alpha = 0.16f)).padding(horizontal = 14.dp), contentAlignment = Alignment.Center) {
                        T(pluralStringResource(R.plurals.more_n, timers.size - 3, timers.size - 3), 18, weight = 800, color = c.accent)
                    }
                }
            }
        }
    }
}

@Composable
fun Progress(f: Float, modifier: Modifier = Modifier) {
    val c = LocalColors.current
    Box(modifier.fillMaxWidth().height(8.dp).clip(RoundedCornerShape(8.dp)).background(Color.White.copy(alpha = 0.15f))) {
        Box(Modifier.fillMaxWidth(f.coerceIn(0f, 1f)).fillMaxHeight().clip(RoundedCornerShape(8.dp)).background(c.accent))
    }
}

@Composable
private fun EnergyTile(state: State?, onClick: () -> Unit) {
    val c = LocalColors.current
    val e = state?.energy
    val live = e?.configured == true && (e.pvPower ?: 0.0) > 0.005
    Tile(Modifier.fillMaxWidth().height(168.dp), onClick = onClick) {
        Row(Modifier.padding(horizontal = 26.dp, vertical = 20.dp).fillMaxSize(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween) {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Label(stringResource(R.string.energy), c.accent2)
                if (e?.configured == true) {
                    T(kW(e.pvPower), 56, weight = 700, font = DmSans, tight = true)
                    T(stringResource(R.string.from_sun_home, kW(e.loadPower)), 22, weight = 500, color = c.dim)
                } else {
                    T(stringResource(R.string.pv), 48, weight = 700, font = DmSans, tight = true)
                    T(stringResource(R.string.pv_coming), 22, weight = 500, color = c.dim)
                }
            }
            // static on purpose: an animated dash here would redraw the whole window at 60 fps; motion lives in the sky and on Energia
            Canvas(Modifier.size(150.dp, 90.dp)) {
                drawCircle(Color(0xFFFFC531), 16f, Offset(20f, 45f), style = Stroke(3f))
                drawCircle(c.accent2, 16f, Offset(130f, 45f), style = Stroke(3f))
                drawLine(Color(0xFFFFC531).copy(alpha = if (live) 1f else 0.35f), Offset(40f, 45f), Offset(110f, 45f), 4f, StrokeCap.Round,
                    PathEffect.dashPathEffect(floatArrayOf(6f, 8f)))
            }
        }
    }
}

private val NAV = mapOf(
    "luci" to ("bulb" to R.string.nav_lights), "telecamere" to ("camera" to R.string.nav_cameras),
    "ricette" to ("fork" to R.string.nav_recipes), "spesa" to ("cart" to R.string.nav_shopping),
    "scene" to ("scene" to R.string.nav_scenes), "radio" to ("radio" to R.string.nav_radio),
    "notifications" to ("bell" to R.string.nav_notifications),
    "impostazioni" to ("gear" to R.string.nav_settings), "energia" to ("panel" to R.string.nav_energy),
)

/** At most 6 nav tiles, Impostazioni kept last; Meteo and Timer open from their Home blocks instead. */
internal fun navItems(screens: List<String>): List<String> {
    val all = screens.filter { it in NAV && it != "energia" }.distinct().ifEmpty { listOf("impostazioni") }
    return all.filter { it != "impostazioni" }.take(if ("impostazioni" in all) 5 else 6) + listOfNotNull("impostazioni".takeIf { it in all })
}

/** Sunrise then sunset, except in daylight, when the sunset comes next. After sunset the next event is (tomorrow's) sunrise. */
internal fun <T> sunOrder(nowS: Long, rise: Long, set: Long, ev: List<T>) = if (nowS in rise until set) ev.reversed() else ev

@Composable
private fun NavBar(profile: Profile, lightsOn: Int, shopping: Int?, unread: Int, go: (String) -> Unit) {
    val items = navItems(profile.screens)
    val lift = LocalTileLift.current
    // soft dark band under the row: the horizon silhouette no longer cuts through the tiles on bright skies
    Box(Modifier.offset(0.dp, 640.dp).width(1280.dp).height(160.dp).background(Brush.verticalGradient(listOf(Ink.copy(alpha = 0f), Ink.copy(alpha = 0.3f + lift * 1.5f)))))
    val gap = 16
    val tileW = (1232 - gap * (items.size - 1)) / items.size
    val labels = items.map { id ->
        val n = when (id) { "luci" -> lightsOn; "spesa" -> shopping ?: 0; "notifications" -> unread; else -> 0 }
        stringResource(NAV.getValue(id).second) + if (n > 0) " · $n" else ""
    }
    // one font size for every tile: the largest 28..22 (26 is the aim; 24 when 6 tiles are too narrow) whose widest label keeps NAV_PAD px on each side of the tile
    val measurer = rememberTextMeasurer()
    val density = LocalDensity.current
    val fs = (28 downTo 22).firstOrNull { sz ->
        labels.all { measurer.measure(it, TextStyle(fontSize = sz.sp, fontWeight = FontWeight(700), fontFamily = Manrope), maxLines = 1).size.width <= with(density) { (tileW - 2 * NAV_PAD).dp.toPx() } }
    } ?: 22
    Row(Modifier.offset(24.dp, 680.dp).width(1232.dp).height(96.dp), horizontalArrangement = Arrangement.spacedBy(gap.dp)) {
        items.forEachIndexed { i, id ->
            Tile(Modifier.weight(1f).fillMaxHeight(), alpha = 0.5f, onClick = { go(id) }) {
                // icon above the label for 5 and 6 tiles alike: "Impostazioni" never fits beside its icon
                Column(Modifier.align(Alignment.Center).padding(horizontal = NAV_PAD.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Icon(NAV.getValue(id).first, 34.dp)
                    T(labels[i], fs, weight = 700, align = TextAlign.Center)
                }
            }
        }
    }
}

/** 16: with 6 tiles (192 px) «Impostazioni» is 152 px wide at 24, which a 20 px padding (152 inside) cut to «Impostazio…»; 5 tiles still get 28 and far more room. */
private const val NAV_PAD = 16

@Composable
fun OfflineDot(modifier: Modifier) {
    val desc = stringResource(R.string.offline)
    Box(modifier.size(14.dp).clip(CircleShape).background(Color(0xFFFF8C46)).semantics { stateDescription = desc })
}

@Composable
fun BackPill(onClick: () -> Unit, modifier: Modifier = Modifier) = HeaderPill(stringResource(R.string.back_home), modifier, onClick)

/** A header pill: 50 px visible, centred in an 88 px tall hit area (PAGES-SPEC §0); the header rows are 88 tall. */
@Composable
fun HeaderPill(text: String, modifier: Modifier = Modifier, onClick: () -> Unit) =
    Box(modifier.height(88.dp).clickable(remember { MutableInteractionSource() }, null, role = Role.Button, onClick = onClick), contentAlignment = Alignment.Center) {
        Pill(text, Modifier.height(50.dp))
    }
