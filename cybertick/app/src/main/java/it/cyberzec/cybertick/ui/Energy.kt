package it.cyberzec.cybertick.ui

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import it.cyberzec.cybertick.Energy
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.SkyParams
import it.cyberzec.cybertick.Sun
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.min
import kotlin.random.Random

private fun p(d: String) = PathParser().parsePathString(d).toPath()
private val ARC = p("M170 236 Q 640 -40 1110 236")
private val PYLON = p("M170 250 L130 430 M170 250 L210 430 M142 372 H198 M150 330 H190 M158 290 H182 M112 300 H228 M122 340 H218 M170 250 V236 M142 372 L190 330 M198 372 L150 330 M150 330 L182 290 M190 330 L158 290")
private val ROOF = p("M-10 92 L140 6 L290 92 Z")
private val PANELS = listOf(p("M0 0 L54 30 L46 36 L-8 6 Z"), p("M-12 8 L42 38 L34 44 L-20 14 Z"), p("M56 4 L110 34 L102 40 L48 10 Z"), p("M44 12 L98 42 L90 48 L36 18 Z"))
private val MULLIONS = p("M30 136 H92 M61 108 V164 M108 136 H170 M139 108 V164")
private val BAT_FLOW = p("M790 380 H 900 Q 920 380 930 360 L 1040 360")
private val GRID_FLOW = p("M220 380 H 380 Q 400 380 410 398 L 500 398")
private val STARS = Random(7).let { r -> List(30) { floatArrayOf(r.nextFloat() * 1280, r.nextFloat() * 240, 0.7f + r.nextFloat() * 0.9f, 0.3f + r.nextFloat() * 0.5f) } }

private val SUN_Y = Color(0xFFFFC531)
private val FLOW_SUN = Gold
private val GRID_BLUE = Color(0xFF4DA3FF)
private val DEEP = Color(0xFF071624)
private val HM = DateTimeFormatter.ofPattern("HH:mm")

// Fixed brushes, made once: the scene redraws every frame and a new Brush is a new shader each time.
private val GROUND = Brush.verticalGradient(listOf(Color(0xFF3E7FB3), DEEP), startY = 430f, endY = 520f)
private val ROOF_B = Brush.linearGradient(listOf(Color(0xFF3A3F46), Color(0xFF1E2227)), Offset(-10f, 6f), Offset(290f, 92f))
private val PANEL_B = Brush.linearGradient(listOf(Color(0xFF2A5C96), Color(0xFF0E2747)), Offset(-20f, -14f), Offset(110f, 48f))
private val WALL = Brush.verticalGradient(listOf(Color(0xFFF3F1EC), Color(0xFFC9C6BF)), startY = 90f, endY = 182f)
private val WIN_GLOW = Brush.radialGradient(listOf(Color(0x55FFC56A), Color(0x00FFC56A)), Offset(100f, 136f), 140f)
private val BAT_CASE = Brush.horizontalGradient(listOf(Color(0xFF0D1517), Color(0xFF1C2A33), Color(0xFF0D1517)), 0f, 84f)
private val BAT_FILL = Brush.horizontalGradient(listOf(Color(0xFF1FA67E), Mint, Color(0xFF1FA67E)), 8f, 76f)

/** 0..1 back and forth with ease-in-out, like CSS `alternate` + ease-in-out. */
private fun swing(t: Float, period: Float): Float {
    val x = (t / period) % 2f
    return ((1 - cos(PI * (if (x < 1) x else 2 - x))) / 2).toFloat()
}

/** Thickness and dash speed both grow with the power flowing; capped so 6 kW does not look like a firehose. */
private fun DrawScope.flow(path: Path, color: Color, kw: Double?, time: Float, reverse: Boolean) {
    val k = abs(kw ?: 0.0)
    if (k <= 0.005) {
        drawPath(path, color.copy(alpha = 0.4f), style = Stroke(4f, cap = StrokeCap.Round, pathEffect = PathEffect.dashPathEffect(floatArrayOf(6f, 12f))))
        return
    }
    val w = 3f + 1.4f * min(k, 4.0).toFloat()
    val shift = (time * (15f + 13f * min(k, 6.0).toFloat())) % 28f
    drawPath(path, color.copy(alpha = 0.25f), style = Stroke(w + 2f, cap = StrokeCap.Round))
    drawPath(path, color, style = Stroke(w, cap = StrokeCap.Round, pathEffect = PathEffect.dashPathEffect(floatArrayOf(10f, 18f), if (reverse) shift else 28f - shift)))
}

@Composable
fun EnergyScreen(e: Energy, sun: Sun?, sky: SkyParams, now: Long, zone: ZoneId, onBack: () -> Unit) {
    val c = LocalColors.current
    val time = remember { mutableFloatStateOf(0f) }
    LaunchedEffect(Unit) {
        val start = withFrameNanos { it }
        while (true) withFrameNanos { time.floatValue = (it - start) / 1e9f }
    }
    val u = sky.sunT
    val day = u in 0f..1f
    val uu = u.coerceIn(0f, 1f)
    val sx = (1 - uu) * (1 - uu) * 170 + 2 * (1 - uu) * uu * 640 + uu * uu * 1110
    val sy = (1 - uu) * (1 - uu) * 236 + 2 * (1 - uu) * uu * -40 + uu * uu * 236
    val skyCols = (if (sky.phase == "day" && sky.kind == "clear") intArrayOf(0xFF0E3F6E.toInt(), 0xFF2D78B8.toInt(), 0xFF7FB8E0.toInt()) else sky.colors).map { Color(it) }
    val pvOn = e.configured && day && (e.pvPower ?: 0.0) > 0.005
    val soc = e.batterySoc
    val level by animateFloatAsState(((soc ?: 0.0) / 100).toFloat().coerceIn(0f, 1f), tween(1600), label = "soc")
    val sunFlow = remember(sx.toInt(), sy.toInt()) { p("M$sx ${sy + 28} C $sx ${sy + 80}, 700 230, 650 262") }
    val skyB = remember(skyCols) { Brush.verticalGradient(0f to skyCols[0], 0.55f to skyCols[1], 1f to skyCols[2], endY = 520f) }
    val glow = remember(sx.toInt(), sy.toInt()) { Brush.radialGradient(0f to Color(0xF2FFF3C4), 0.35f to Color(0x8CFFD25A), 1f to Color(0x00FFD25A), center = Offset(sx, sy), radius = 90f) }
    val sceneDesc = stringResource(R.string.energy_scene, sun?.sunriseTxt ?: "—", sun?.sunsetTxt ?: "—")

    Box(Modifier.fillMaxSize().background(DEEP)) {
        // own layer: the per-frame redraw re-records this canvas only, not the KPI cards and labels
        Canvas(Modifier.size(1280.dp, 520.dp).graphicsLayer().semantics { contentDescription = sceneDesc }) {
            val t = time.floatValue
            withTransform({ scale(size.width / 1280f, size.width / 1280f, Offset.Zero) }) {
                drawRect(skyB, size = Size(1280f, 520f))
                if (!day) STARS.forEachIndexed { i, s -> drawCircle(Color.White.copy(alpha = s[3] * (0.6f + 0.4f * swing(t + i, 3f))), s[2], Offset(s[0], s[1])) }

                drawPath(ARC, Color(0xBFFFD25A), style = Stroke(3f))
                drawPath(ARC, Color.White.copy(alpha = 0.18f), style = Stroke(3f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(2f, 10f))))
                drawCircle(SUN_Y, 7f, Offset(170f, 236f)); drawCircle(Color(0xFFFF8C46), 7f, Offset(1110f, 236f))

                val cl = if (day) 1f else 0.4f // clouds catch less light at night
                translate(60f * swing(t, 40f)) {
                    drawOval(Color.White.copy(alpha = 0.47f * cl), Offset(230f, 128f), Size(140f, 44f))
                    drawOval(Color.White.copy(alpha = 0.51f * cl), Offset(293f, 116f), Size(84f, 44f))
                }
                translate(60f * (1 - swing(t, 55f))) {
                    drawOval(Color.White.copy(alpha = 0.40f * cl), Offset(890f, 306f), Size(180f, 48f))
                    drawOval(Color.White.copy(alpha = 0.44f * cl), Offset(970f, 292f), Size(100f, 48f))
                }

                if (day) {
                    val g = swing(t, 2.5f)
                    scale(1f + 0.08f * g, Offset(sx, sy)) { drawCircle(glow, 90f, Offset(sx, sy), alpha = 0.6f + 0.4f * g) } // = a radius 90·(1+.08g) gradient
                    drawCircle(Color(0xFFFFE27A), 26f, Offset(sx, sy))
                    drawCircle(Color(0xFFFFF6CF), 26f, Offset(sx, sy), style = Stroke(3f))
                } else {
                    drawCircle(Color(0xFFE8EEF8), 22f, Offset(1000f, 100f))
                    drawCircle(skyCols[0], 19f, Offset(1011f, 93f))
                }

                drawRect(GROUND, Offset(0f, 430f), Size(1280f, 90f))
                drawOval(Color(0x8C143C28), Offset(410f, 416f), Size(460f, 32f))
                drawOval(Color(0x80143C28), Offset(60f, 420f), Size(220f, 24f))
                drawOval(Color(0x73143C28), Offset(1020f, 422f), Size(180f, 20f))

                drawPath(PYLON, Color(0xFF2C3A46), style = Stroke(3f, cap = StrokeCap.Round, join = StrokeJoin.Round))

                translate(500f, 250f) {
                    drawPath(ROOF, ROOF_B)
                    translate(150f, 22f) {
                        PANELS.forEach { drawPath(it, PANEL_B); drawPath(it, Color(0xFF6FA6D8), style = Stroke(1.5f)) }
                    }
                    drawRect(WALL, Offset(10f, 90f), Size(260f, 92f))
                    drawRect(Color(0xFF3A3F46), Offset(196f, 30f), Size(18f, 34f))
                    val win = 0.85f + 0.15f * swing(t, 3.5f)
                    if (!day) drawRect(WIN_GLOW, Offset(-40f, 60f), Size(280f, 160f))
                    drawRoundRect(Color(0xFFFFC56A), Offset(30f, 108f), Size(62f, 56f), CornerRadius(4f), alpha = win)
                    drawRoundRect(Color(0xFFFFD48A), Offset(108f, 108f), Size(62f, 56f), CornerRadius(4f), alpha = win)
                    drawRoundRect(Color(0xFF2B2F35), Offset(188f, 118f), Size(56f, 64f), CornerRadius(3f))
                    drawPath(MULLIONS, Color(0x593C2814), style = Stroke(2f))
                }

                translate(1046f, 270f) {
                    drawRoundRect(Color(0xFF9AA6AF), Offset(18f, -12f), Size(48f, 16f), CornerRadius(5f))
                    drawRoundRect(BAT_CASE, Offset.Zero, Size(84f, 160f), CornerRadius(18f))
                    drawRoundRect(Color.White.copy(alpha = 0.35f), Offset.Zero, Size(84f, 160f), CornerRadius(18f), style = Stroke(2f))
                    val h = 144f * level
                    if (h > 1f) drawRoundRect(BAT_FILL, Offset(8f, 152f - h), Size(68f, h), CornerRadius(min(12f, h / 2)))
                    drawRoundRect(Color.White.copy(alpha = 0.18f), Offset(14f, 10f), Size(10f, 138f), CornerRadius(5f))
                }

                if (day) flow(sunFlow, FLOW_SUN, if (pvOn) e.pvPower else 0.0, t, false)
                if (e.configured) {
                    flow(BAT_FLOW, Mint, e.batteryPower, t, (e.batteryPower ?: 0.0) < 0)
                    flow(GRID_FLOW, GRID_BLUE, e.gridPower, t, (e.gridPower ?: 0.0) < 0)
                }
            }
        }

        // ---------------- labels over the scene
        // beside the arc ends, not under them: under the sunset end sits the battery
        T(sun?.sunriseTxt ?: "", 22, Modifier.offset(70.dp, 222.dp).width(86.dp), weight = 700, align = TextAlign.End, tight = true, maxLines = 1)
        T(sun?.sunsetTxt ?: "", 22, Modifier.offset(1124.dp, 222.dp).width(86.dp), weight = 700, tight = true)
        if (day && e.configured) Box(
            Modifier.offset((sx + 48).dp, max(64f, sy - 54).dp).height(50.dp).clip(RoundedCornerShape(25.dp)).background(Ink.copy(alpha = 0.45f))
                .border(2.dp, Gold, RoundedCornerShape(25.dp)).padding(horizontal = 20.dp), contentAlignment = Alignment.Center,
        ) { T(kW(e.pvPower), 28, weight = 700, font = DmSans, color = Color(0xFFFFE27A)) }

        Tile(Modifier.offset(24.dp, 24.dp).height(50.dp), alpha = 0.45f, radius = 25) {
            Row(Modifier.align(Alignment.Center).padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Box(Modifier.size(10.dp).shadow(if (pvOn) 6.dp else 0.dp, CircleShape, ambientColor = c.accent, spotColor = c.accent).clip(CircleShape).background(if (pvOn) c.accent else c.faint))
                T(stringResource(when { !e.configured -> R.string.energy_waiting; pvOn -> R.string.energy_producing; else -> R.string.energy_idle }), 22, weight = 800, spacing = 0.12f)
            }
        }
        BackPill(onBack, Modifier.align(Alignment.TopEnd).padding(top = 5.dp, end = 24.dp)) // 88 tall hit area, pill still at y24

        if (e.configured) {
            T(kW(e.gridPower?.let(::abs)), 26, Modifier.offset(290.dp, 326.dp), weight = 700, font = DmSans, color = Sky1)
            val b = e.batteryPower
            T(if (b == null) "—" else (if (b > 0.005) "+" else if (b < -0.005) "−" else "") + kW(abs(b)), 26, Modifier.offset(905.dp, 316.dp), weight = 700, font = DmSans, color = Mint)
            T(soc?.let { "${Math.round(it)}%" } ?: "—", 26, Modifier.offset(1046.dp, 360.dp).width(84.dp), weight = 700, font = DmSans,
                color = if ((soc ?: 0.0) > 30) DEEP else c.text, align = TextAlign.Center)
        }

        // ---------------- live row
        val g = e.gridPower
        val full = e.batteryFullAt?.let { stringResource(R.string.battery_full_at, HM.format(Instant.ofEpochSecond(it.toLong()).atZone(zone))) } ?: ""
        Row(Modifier.offset(24.dp, 448.dp).width(1232.dp)) {
            Stat(R.string.grid, if (g == null) "—" else kW(abs(g)) + if (g < -0.005) stringResource(R.string.exported_suffix) else "", Sky1)
            Stat(R.string.home_load, kW(e.loadPower), c.accent)
            Stat(R.string.battery, soc?.let { "${Math.round(it)}%$full" } ?: "—", Mint)
        }

        // ---------------- 8 KPI cards
        val kpis = listOf(
            Kpi("sun", SUN_Y, R.string.kpi_produced, kWh(e.pvToday), Gold),
            Kpi("home", c.accent, R.string.kpi_consumed, kWh(e.loadToday), c.accent),
            Kpi("self", c.accent2, R.string.kpi_self, e.selfSufficiency?.let { "$it%" } ?: "—", c.accent2),
            Kpi("euro", Gold, R.string.kpi_savings, e.savings?.let { "${dec(it, 2)} €" } ?: "—", Gold),
            Kpi("up", Color(0xFFA280DB), R.string.kpi_exported, kWh(e.exportToday), Color(0xFFC4A8F0)),
            Kpi("down", Sky1, R.string.kpi_imported, kWh(e.importToday), Sky1),
            Kpi("panel", SUN_Y, R.string.kpi_strings, if (e.pv1Power == null && e.pv2Power == null) "—" else "${e.pv1Power?.let { dec(it) } ?: "—"} · ${e.pv2Power?.let { dec(it) } ?: "—"} kW", Gold),
            Kpi("forecast", c.text, R.string.kpi_forecast, kWh(e.forecastTomorrow), c.text),
        )
        Column(Modifier.offset(24.dp, 556.dp).width(1232.dp).height(220.dp), verticalArrangement = Arrangement.spacedBy(14.dp)) {
            kpis.chunked(4).forEach { row ->
                Row(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(14.dp)) { row.forEach { KpiCard(it, Modifier.weight(1f).fillMaxHeight()) } }
            }
        }
    }
}

private data class Kpi(val icon: String, val iconColor: Color, val label: Int, val value: String, val color: Color)

@Composable
private fun KpiCard(k: Kpi, modifier: Modifier) {
    val shape = RoundedCornerShape(20.dp)
    Row(
        modifier.clip(shape).background(Color(0xD9102030)).border(1.dp, Sky1.copy(alpha = 0.22f), shape).padding(horizontal = 18.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Icon(k.icon, 40.dp, k.iconColor)
        Column {
            T(stringResource(k.label), 16, weight = 800, color = LocalColors.current.faint, spacing = 0.1f)
            T(k.value, 32, weight = 700, font = DmSans, color = k.color)
        }
    }
}

@Composable
private fun androidx.compose.foundation.layout.RowScope.Stat(label: Int, value: String, color: Color) =
    Column(Modifier.weight(1f), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(2.dp)) {
        T(stringResource(label), 18, weight = 800, color = LocalColors.current.dim, spacing = 0.12f)
        T(value, 34, weight = 700, font = DmSans, color = color)
    }
