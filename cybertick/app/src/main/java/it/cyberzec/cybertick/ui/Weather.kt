package it.cyberzec.cybertick.ui

import android.content.Context
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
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
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.LocalShell
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.ToolRegistry
import it.cyberzec.cybertick.json
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

// ---------------------------------------------------------------- GET /api/v1/weather (cucina-app weather_detail.py)

@Serializable data class WDay(
    val date: String = "", val dow: String = "", val icon: String = "cloud", val desc: String = "", val max: Int = 0, val min: Int = 0,
    val pop: Int? = null, @SerialName("rain_mm") val rainMm: Double? = null, val uv: Int? = null, val wind: Int? = null,
)
@Serializable data class WHour(
    val t: Long = 0, val h: String = "", val temp: Int = 0, val feels: Int? = null, val pop: Int? = null, val mm: Double? = null,
    val wind: Int? = null, val icon: String = "cloud", val night: Boolean = false,
)
@Serializable data class WSun(val rise: Long = 0, val set: Long = 0)
@Serializable data class WAir(val aqi: Int = 0, val label: String = "", val pm25: Int? = null, val pm10: Int? = null, val o3: Int? = null, val pollen: Map<String, Double> = emptyMap())
@Serializable data class WeatherDetail(val days: List<WDay> = emptyList(), val hours: List<WHour> = emptyList(), val sun: WSun = WSun(), val air: WAir? = null, val credit: String = "")

/** grains/m³: <10 basso, <50 medio, otherwise alto. */
internal fun pollenLevel(v: Double) = when { v < 10 -> R.string.w_pollen_low; v < 50 -> R.string.w_pollen_mid; else -> R.string.w_pollen_high }

/** "9 h 44 min" of daylight. */
internal fun dayLength(rise: Long, set: Long): String { val m = ((set - rise) / 60).coerceAtLeast(0); return "${m / 60} h ${m % 60} min" }

/** Where the sun (or the moon, at night) sits on the arc, 0..1 from the left; true when it is day. */
internal fun arcFraction(nowS: Long, rise: Long, set: Long): Pair<Float, Boolean> {
    if (set <= rise) return 0.5f to true
    if (nowS in rise until set) return (nowS - rise).toFloat() / (set - rise) to true
    val night = 86_400 - (set - rise) // tonight's length, from today's day
    val since = if (nowS >= set) nowS - set else nowS - (set - 86_400)
    return (since.toFloat() / night).coerceIn(0f, 1f) to false
}

/** The week's min..max scale for the day bars, never zero wide. */
internal fun weekRange(days: List<WDay>): Pair<Int, Int> {
    val lo = days.minOfOrNull { it.min } ?: 0; val hi = days.maxOfOrNull { it.max } ?: 1
    return lo to maxOf(hi, lo + 1)
}

private const val PREFS = "cache"
private const val KEY = "weather_detail"

private fun cachedDetail(ctx: Context): Pair<WeatherDetail?, Long> {
    val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
    return p.getString(KEY, null)?.let { runCatching { json.decodeFromString<WeatherDetail>(it) }.getOrNull() } to p.getLong("${KEY}_at", 0)
}

/** Meteo dettaglio, PAGES-SPEC §5 (WP C). */
@Composable
fun WeatherRoute(app: App) {
    val shell = LocalShell.current
    val zone = remember { app.zone() }
    val cached = remember { cachedDetail(app) }
    var detail by remember { mutableStateOf(cached.first) }
    var at by remember { mutableLongStateOf(cached.second) }
    var failed by remember { mutableStateOf(false) }
    var retry by remember { mutableIntStateOf(0) }
    LaunchedEffect(retry) {
        while (true) {
            val r = withContext(Dispatchers.IO) {
                runCatching { app.hub.api().let { it.call(it.get("api/v1/weather")) }.let { it to json.decodeFromString<WeatherDetail>(it) } }
            }
            r.onSuccess { (raw, d) ->
                detail = d; at = System.currentTimeMillis()
                app.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putString(KEY, raw).putLong("${KEY}_at", at).apply()
            }
            failed = r.isFailure
            delay(if (failed) 30_000 else 10 * 60_000L)
        }
    }
    val radar = rememberRadar(app)
    val full by Nav.radarFull.collectAsState()
    androidx.compose.runtime.DisposableEffect(Unit) { onDispose { Nav.radarFull.value = false } } // left on the radar (idle, voice): Meteo reopens on its page
    if (full) return RadarFull(radar, zone) { Nav.radarFull.value = false }

    val state by app.hub.state.collectAsState()
    val c = LocalColors.current
    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.nav_weather), { shell.go("home") }) {
            if (failed && detail != null) OfflineChip(at, zone)
            T(detail?.credit?.ifEmpty { null } ?: "Meteo: Open-Meteo.com (CC BY 4.0)", 18, weight = 500, color = c.faint)
        }
        val d = detail?.takeIf { it.days.isNotEmpty() || it.hours.isNotEmpty() } // an empty forecast is no forecast
        when {
            detail == null && !failed -> {
                Skeleton(Modifier.offset(24.dp, 112.dp).size(736.dp, 200.dp))
                Skeleton(Modifier.offset(24.dp, 328.dp).size(736.dp, 220.dp))
                Skeleton(Modifier.offset(24.dp, 564.dp).size(480.dp, 212.dp))
                Skeleton(Modifier.offset(520.dp, 564.dp).size(240.dp, 212.dp))
                Skeleton(Modifier.offset(776.dp, 112.dp).size(480.dp, 664.dp))
            }
            d == null -> StateCard("cloud", stringResource(R.string.w_error), stringResource(if (detail != null) R.string.w_empty_sub else R.string.w_error_sub), Modifier.align(Alignment.Center),
                stringResource(R.string.retry)) { failed = false; retry++ }
            else -> {
                NowTile(d, state?.weather, zone, Modifier.offset(24.dp, 112.dp).size(736.dp, 200.dp).enter(0))
                HourlyChart(d.hours, Modifier.offset(24.dp, 328.dp).size(736.dp, 220.dp).enter(1))
                RadarCard(radar, zone, Modifier.offset(24.dp, 564.dp).size(480.dp, 212.dp).enter(2)) { Nav.radarFull.value = true }
                d.air?.let { AirTile(it, Modifier.offset(520.dp, 564.dp).size(240.dp, 212.dp).enter(3)) } // air down: only this card goes
                Days(d.days, Modifier.offset(776.dp, 112.dp).width(480.dp))
            }
        }
    }
}

/** Enter: 250 ms fade + 12 px rise, staggered 30 ms (PAGES-SPEC §0); draw-phase only. */
@Composable
private fun Modifier.enter(i: Int): Modifier {
    val p = remember { Animatable(0f) }
    LaunchedEffect(Unit) { delay(30L * i); p.animateTo(1f, tween(250)) }
    return graphicsLayer { alpha = p.value; translationY = (1 - p.value) * 12.dp.toPx() }
}

@Composable
private fun NowTile(d: WeatherDetail, w: it.cyberzec.cybertick.Weather?, zone: ZoneId, modifier: Modifier) {
    val c = LocalColors.current
    val h0 = d.hours.firstOrNull()
    val nowS by produceState(System.currentTimeMillis() / 1000) { while (true) { delay(60_000); value = System.currentTimeMillis() / 1000 } }
    val (f, day) = arcFraction(nowS, d.sun.rise, d.sun.set)
    Tile(modifier, alpha = 0.40f) {
        Row(Modifier.fillMaxSize().padding(horizontal = 20.dp, vertical = 12.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Icon(w?.icon ?: h0?.icon ?: "cloud", 120.dp, stroke = 1.6f, night = !day)
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                T("${w?.temp ?: h0?.temp ?: "—"}°", 96, weight = 700, font = DmSans, tight = true)
                T(w?.desc?.ifEmpty { null } ?: d.days.firstOrNull()?.desc.orEmpty(), 28, weight = 700)
                T(stringResource(R.string.w_feels_wind, h0?.feels?.toString() ?: "—", h0?.wind?.toString() ?: "—"), 22, weight = 600, color = c.dim)
            }
            SunArc(d.sun, f, day, zone, Modifier.size(280.dp, 168.dp))
        }
    }
}

@Composable
private fun SunArc(sun: WSun, f: Float, day: Boolean, zone: ZoneId, modifier: Modifier) {
    val c = LocalColors.current
    val hm = { s: Long -> if (s <= 0) "—" else HM.format(Instant.ofEpochSecond(s).atZone(zone)) }
    Box(modifier) {
        Canvas(Modifier.size(280.dp, 140.dp)) {
            val r = size.width / 2 - 16.dp.toPx()
            val cx = size.width / 2; val cy = size.height - 6.dp.toPx()
            drawArc(Color.White.copy(alpha = 0.3f), 180f, 180f, false, Offset(cx - r, cy - r), Size(2 * r, 2 * r),
                style = Stroke(2.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(6.dp.toPx(), 8.dp.toPx()))))
            if (day) drawArc(Gold.copy(alpha = 0.8f), 180f, 180f * f, false, Offset(cx - r, cy - r), Size(2 * r, 2 * r), style = Stroke(3.dp.toPx(), cap = StrokeCap.Round))
            drawLine(Color.White.copy(alpha = 0.25f), Offset(0f, cy), Offset(size.width, cy), 1.dp.toPx())
            val a = PI * (1 - f)
            val p = Offset(cx + r * cos(a).toFloat(), cy - r * sin(a).toFloat())
            if (day) { drawCircle(Gold.copy(alpha = 0.25f), 18.dp.toPx(), p); drawCircle(Gold, 11.dp.toPx(), p) }
            else { drawCircle(Color(0xFFE8EEF8), 10.dp.toPx(), p); drawCircle(Ink, 8.dp.toPx(), p + Offset(5.dp.toPx(), -4.dp.toPx())) }
        }
        Row(Modifier.align(Alignment.BottomCenter).fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            T(hm(sun.rise), 22, weight = 700, font = DmSans)
            T(dayLength(sun.rise, sun.set), 20, weight = 600, color = c.faint)
            T(hm(sun.set), 22, weight = 700, font = DmSans)
        }
    }
}

/** 24 h: lime temperature line over teal α .5 rain-probability bars, labels every 3 h, an "ora" marker. */
@Composable
private fun HourlyChart(hours: List<WHour>, modifier: Modifier) {
    val c = LocalColors.current
    val tm = rememberTextMeasurer(cacheSize = 48)
    val draw = remember { Animatable(0f) }
    LaunchedEffect(Unit) { draw.animateTo(1f, tween(600)) }
    val label = TextStyle(color = c.text, fontSize = 22.sp, fontFamily = DmSans, fontWeight = FontWeight(700))
    val dim = label.copy(color = c.faint, fontSize = 20.sp, fontWeight = FontWeight(500))
    val oraTxt = stringResource(R.string.w_now_marker)
    val popTxt = stringResource(R.string.w_rain_chance)
    Tile(modifier, alpha = 0.36f) {
        if (hours.isEmpty()) return@Tile
        Canvas(Modifier.fillMaxSize().padding(horizontal = 24.dp, vertical = 16.dp)) {
            val n = hours.size
            val step = size.width / n
            val top = 30.dp.toPx(); val lineBottom = size.height * 0.55f
            val barBottom = size.height - 28.dp.toPx(); val barTop = lineBottom + 18.dp.toPx()
            val lo = hours.minOf { it.temp } - 1; val hi = hours.maxOf { it.temp } + 1
            fun x(i: Int) = step * (i + 0.5f)
            fun y(t: Int) = lineBottom - (t - lo).toFloat() / (hi - lo) * (lineBottom - top)
            hours.forEachIndexed { i, h ->
                val p = (h.pop ?: 0) / 100f
                if (p > 0) drawRoundRect(c.accent2.copy(alpha = 0.5f), Offset(x(i) - step * 0.3f, barBottom - p * (barBottom - barTop)),
                    Size(step * 0.6f, p * (barBottom - barTop)), androidx.compose.ui.geometry.CornerRadius(3.dp.toPx()))
            }
            val pl = tm.measure(popTxt, dim.copy(color = c.accent2, fontSize = 16.sp))
            drawText(pl, topLeft = Offset(size.width - pl.size.width, barTop - pl.size.height))
            // "ora": the current hour's slot (the first one) at the minute we are in
            val frac = ((System.currentTimeMillis() / 1000 - hours[0].t) / 3600f).coerceIn(0f, 1f)
            val ox = x(0) + step * frac
            drawLine(c.accent.copy(alpha = 0.7f), Offset(ox, top - 8.dp.toPx()), Offset(ox, barBottom + 4.dp.toPx()), 2.dp.toPx(),
                pathEffect = PathEffect.dashPathEffect(floatArrayOf(5.dp.toPx(), 6.dp.toPx())))
            val path = Path().apply { hours.forEachIndexed { i, h -> if (i == 0) moveTo(x(i), y(h.temp)) else lineTo(x(i), y(h.temp)) } }
            clipRect(right = size.width * draw.value) {
                drawPath(path, c.accent, style = Stroke(4.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
            }
            for (i in 0 until n step 3) {
                val h = hours[i]
                val t = tm.measure("${h.temp}°", label)
                if (x(i) < size.width * draw.value) {
                    drawCircle(c.accent, 5.dp.toPx(), Offset(x(i), y(h.temp)))
                    drawText(t, topLeft = Offset(x(i) - t.size.width / 2f, y(h.temp) - t.size.height - 6.dp.toPx()))
                }
                val hl = if (i == 0) tm.measure(oraTxt, dim.copy(color = c.accent, fontWeight = FontWeight(800))) else tm.measure(h.h, dim)
                drawText(hl, topLeft = Offset(x(i) - hl.size.width / 2f, size.height - hl.size.height))
            }
        }
    }
}

@Composable
private fun AirTile(a: WAir, modifier: Modifier) {
    val c = LocalColors.current
    val tint = when { a.aqi < 40 -> c.accent2; a.aqi < 60 -> c.accent; a.aqi < 80 -> Amber; else -> Orange }
    val pollen = a.pollen.entries.sortedByDescending { it.value }.take(2)
    Tile(modifier, alpha = 0.40f) {
        Column(Modifier.fillMaxSize().padding(horizontal = 20.dp, vertical = 16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Label(stringResource(R.string.w_air))
            Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                T("${a.aqi}", 48, weight = 700, font = DmSans, color = tint, tight = true)
                T(a.label, 24, Modifier.padding(bottom = 2.dp), weight = 700, color = tint)
            }
            T("PM2,5 ${a.pm25 ?: "—"} · PM10 ${a.pm10 ?: "—"}", 18, weight = 600, color = c.dim)
            Box(Modifier.weight(1f))
            if (pollen.isEmpty()) T(stringResource(R.string.w_pollen_none), 20, weight = 600, color = c.dim)
            pollen.forEach { (k, v) -> T("${k.replaceFirstChar { it.titlecase() }} · ${stringResource(pollenLevel(v))}", 20, weight = 700, color = c.text) }
        }
    }
}

@Composable
private fun Days(days: List<WDay>, modifier: Modifier) {
    val c = LocalColors.current
    val (lo, hi) = weekRange(days)
    Column(modifier, verticalArrangement = Arrangement.spacedBy(17.dp)) {
        days.take(7).forEachIndexed { i, d ->
            Tile(Modifier.fillMaxWidth().height(80.dp).enter(i + 4), alpha = 0.40f) {
                Row(Modifier.fillMaxSize().padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    val name = when (i) { 0 -> stringResource(R.string.w_today); else -> d.dow.replaceFirstChar { it.titlecase() } + " " + d.date.takeLast(2).trimStart('0') }
                    T(name, 26, Modifier.width(104.dp), weight = 700)
                    Icon(d.icon, 44.dp)
                    T(d.pop?.let { "$it%" } ?: "", 24, Modifier.width(62.dp), weight = 700, color = c.accent2, font = DmSans)
                    T("${d.min}°", 26, Modifier.width(48.dp), weight = 700, color = c.dim, font = DmSans)
                    Canvas(Modifier.weight(1f).height(8.dp).clip(RoundedCornerShape(4.dp)).background(Color.White.copy(alpha = 0.15f))) {
                        val span = (hi - lo).toFloat()
                        val x0 = size.width * (d.min - lo) / span; val x1 = size.width * (d.max - lo) / span
                        drawRoundRect(c.accent, Offset(x0, 0f), Size((x1 - x0).coerceAtLeast(size.height), size.height),
                            androidx.compose.ui.geometry.CornerRadius(size.height / 2))
                    }
                    T("${d.max}°", 26, Modifier.width(52.dp), weight = 800, font = DmSans)
                }
            }
        }
    }
}

private val HM = DateTimeFormatter.ofPattern("HH:mm")

/** Meteo dettaglio's voice tools: TECHO5's show_on_screen (assistant/screen.go), and the shell's open_screen. */
fun registerWeatherTools(app: App, r: ToolRegistry) {
    r.register(com.cybertick.voice.toolSpec(
        "show_on_screen", "Show a page on this device's screen: the weather forecast, the rain map (radar), or the calendar. The forecast and the radar are for this device's own location only.",
        mapOf("page" to JsonObject(mapOf("type" to JsonPrimitive("string"), "enum" to JsonArray(listOf("weather", "radar", "calendar").map(::JsonPrimitive))))), "page",
    )) { a ->
        val page = a["page"]?.jsonPrimitive?.contentOrNull?.trim().orEmpty()
        require(page in setOf("weather", "radar") && screenEnabled("meteo", app.hub.profile.value.screens)) { "that page cannot be shown here" }
        Nav.radarFull.value = page == "radar"
        Nav.go("meteo")
        "the $page page is going up on the screen once you have answered"
    }
    registerShellTools(app, r)
}
