package it.cyberzec.cybertick.ui

import androidx.compose.ui.unit.Constraints
import androidx.compose.ui.layout.Layout
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.wrapContentHeight
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicText
import androidx.compose.runtime.Composable
import androidx.compose.runtime.Immutable
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.ExperimentalTextApi
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontVariation
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp
import it.cyberzec.cybertick.Brand
import it.cyberzec.cybertick.R
import java.util.Locale

// ---------------------------------------------------------------- brand

@Immutable
data class Colors(val bg: Color, val accent: Color, val accent2: Color, val text: Color) {
    val dim get() = text.copy(alpha = 0.8f)
    val faint get() = text.copy(alpha = 0.75f)
}

fun hex(s: String, fallback: Color): Color = runCatching { Color(android.graphics.Color.parseColor(s)) }.getOrDefault(fallback)

fun Brand.toColors() = Colors(hex(bg, Color(0xFF080E10)), hex(accent, Color(0xFFC5F56C)), hex(accent2, Color(0xFF2FD6A6)), hex(text, Color(0xFFF1F4EE)))

val LocalColors = staticCompositionLocalOf { Brand().toColors() }

@OptIn(ExperimentalTextApi::class)
private fun vf(res: Int, w: Int) = Font(res, FontWeight(w), variationSettings = FontVariation.Settings(FontVariation.weight(w)))
val Manrope = FontFamily(vf(R.font.manrope, 500), vf(R.font.manrope, 600), vf(R.font.manrope, 700), vf(R.font.manrope, 800))
val DmSans = FontFamily(vf(R.font.dmsans, 500), vf(R.font.dmsans, 700))

val Gold = Color(0xFFFFD25A)
val Sky1 = Color(0xFF8EC5FF)
val Mint = Color(0xFF4CF0BD)
val RainBlue = Color(0xFFBFE0FF)
val Ink = Color(0xFF080E10)

/**
 * One text primitive; sizes are in mockup pixels (the root density maps 1280x800 mockup px onto the screen).
 * [tight] = CSS `line-height: 1`: the box is exactly [size] tall with the glyphs centred, as in the mockups.
 */
@Composable
fun T(
    text: String, size: Int, modifier: Modifier = Modifier, weight: Int = 600, color: Color = LocalColors.current.text,
    font: FontFamily = Manrope, spacing: Float = 0f, tight: Boolean = false, align: TextAlign = TextAlign.Start, maxLines: Int = 1,
) = BasicText(
    text, if (tight) modifier.height(size.dp).wrapContentHeight(Alignment.CenterVertically, unbounded = true) else modifier,
    style = TextStyle(color = color, fontSize = size.sp, fontWeight = FontWeight(weight), fontFamily = font, letterSpacing = spacing.em, textAlign = align),
    overflow = TextOverflow.Ellipsis, maxLines = maxLines,
)

@Composable
fun Label(text: String, color: Color = LocalColors.current.faint, size: Int = 18) = T(text, size, weight = 800, color = color, spacing = 0.14f)

/** Extra Tile opacity for the current sky (Sky.tileLift): bright cloudy skies wash the glass out, so it darkens there. */
val LocalTileLift = androidx.compose.runtime.compositionLocalOf { 0f }

/** The translucent glass tile every card on the sky uses. */
@Composable
fun Tile(
    modifier: Modifier = Modifier, alpha: Float = 0.36f, radius: Int = 22, onClick: (() -> Unit)? = null, desc: String? = null,
    content: @Composable BoxScope.() -> Unit,
) {
    val shape = RoundedCornerShape(radius.dp)
    val lift = LocalTileLift.current
    var m = modifier.clip(shape).background(Ink.copy(alpha = minOf(alpha + lift, maxOf(alpha, 0.7f)))).border(1.dp, Color.White.copy(alpha = 0.18f + lift * 0.6f), shape)
    if (onClick != null) m = m.clickable(remember { MutableInteractionSource() }, indication = null, role = Role.Button, onClick = onClick)
    if (desc != null) m = m.semantics { contentDescription = desc }
    Box(m, content = content)
}

@Composable
fun Pill(text: String, modifier: Modifier = Modifier, onClick: (() -> Unit)? = null) {
    val face = @Composable { m: Modifier -> Tile(m, alpha = 0.45f, radius = 25) { T(text, 22, Modifier.align(Alignment.Center).padH(22), weight = 700) } }
    if (onClick == null) face(modifier) else Hit88(onClick, modifier) { face(Modifier) }
}

/**
 * [content] keeps its size and place; taps land in an 88×88 box centred on it (PAGES-SPEC §0: hit area ≥ 88). The box is
 * drawn over the content, so where two such boxes overlap the later one wins: keep ≥ 24 px between stacked small controls.
 */
@Composable
fun Hit88(onClick: () -> Unit, modifier: Modifier = Modifier, role: Role = Role.Button, content: @Composable () -> Unit) {
    val src = remember { MutableInteractionSource() }
    Layout({ content(); Box(Modifier.clickable(src, null, role = role, onClick = onClick)) }, modifier) { ms, c ->
        val v = ms[0].measure(c)
        val min = 88.dp.roundToPx()
        val (w, h) = hitSize(v.width, v.height, min)
        val hit = ms[1].measure(Constraints.fixed(w, h))
        layout(v.width, v.height) { v.place(0, 0); hit.place((v.width - w) / 2, (v.height - h) / 2) }
    }
}

/** The tap box over a control of [w]×[h] px: never smaller than [min] either way, the control itself keeps its size. */
internal fun hitSize(w: Int, h: Int, min: Int) = maxOf(w, min) to maxOf(h, min)

fun Modifier.padH(h: Int) = padding(horizontal = h.dp)

// ---------------------------------------------------------------- icons (24x24 SVG paths from the web app)

private fun circle(cx: Float, cy: Float, r: Float) = "M${cx - r} ${cy}a$r $r 0 1 0 ${2 * r} 0a$r $r 0 1 0 ${-2 * r} 0"
private const val RAYS = "M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"
private const val CLOUD_HI = "M7 15h10a4 4 0 0 0 0-8 6 6 0 0 0-11.5 1.5A3.3 3.3 0 0 0 7 15z"

private val PATHS = mapOf(
    "sun" to circle(12f, 12f, 4.5f) + RAYS,
    "moon" to "M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5z",
    "cloud" to "M7 18h10a4 4 0 0 0 0-8 6 6 0 0 0-11.5 1.5A3.3 3.3 0 0 0 7 18z",
    "partly" to "M8 2.5V4M2.5 8H4M4.1 4.1l1 1M11.9 4.1l-1 1M5.5 10.5a3 3 0 1 1 5.4-2.6M8 20h9a3.5 3.5 0 0 0 0-7 5 5 0 0 0-9.6 1.3A2.9 2.9 0 0 0 8 20z",
    "rain" to "${CLOUD_HI}M9 18l-1 2M13 18l-1 2M17 18l-1 2",
    "storm" to "${CLOUD_HI}M12.5 16l-2 3.5h3l-2 3.5",
    "snow" to "${CLOUD_HI}M9 19h.01M13 19h.01M17 19h.01M11 22h.01M15 22h.01",
    "fog" to "M4 9h16M4 13h16M6 17h12",
    "bulb" to "M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0 0 12 3z",
    "plug" to "M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4",
    "rise" to "M4 18h16M7 18a5 5 0 0 1 10 0M12 5v5M9 8l3-3 3 3",
    "set" to "M4 18h16M7 18a5 5 0 0 1 10 0M12 5v5M9 7l3 3 3-3",
    "camera" to "M5 6h9a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2zM16 10l5-3v10l-5-3z",
    "fork" to "M6 3v8a2 2 0 0 0 2 2v8M10 3v8M18 3c-2 0-3 3-3 6s1 4 3 4v8",
    "cart" to "M3 4h2l2.4 11h11l2-8H6.3" + circle(9f, 20f, 1.5f) + circle(17f, 20f, 1.5f),
    "gear" to circle(12f, 12f, 3f) + "M12 2v3M12 19v3M2 12h3M19 12h3M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2",
    "home" to "M3 11l9-7 9 7v9H3zM10 20v-6h4v6",
    "self" to "M21 12a9 9 0 1 1-9-9M21 3v6h-6",
    "euro" to circle(12f, 12f, 9f) + "M15 8.5c-.8-.9-1.9-1.4-3.2-1.4-2.3 0-4 2-4 4.9s1.7 4.9 4 4.9c1.3 0 2.4-.5 3.2-1.4M6.5 10.5h6M6.5 13.5h6",
    "up" to "M12 20V6M6 12l6-6 6 6",
    "down" to "M12 4v14M6 12l6 6 6-6",
    "panel" to "M4 7h16a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1zM3 12h18M9 7v10M15 7v10",
    "forecast" to "M3 17c3-6 6-9 9-9s6 3 9 9M12 3v2",
    "timer" to circle(12f, 13f, 8f) + "M12 9v4l2.5 2.5M9 2h6",
    "alert" to "M12 3l10 18H2zM12 10v5M12 18h.01",
    "scene" to "M12 3l2.2 5.6 6 .4-4.6 3.9 1.5 5.8L12 15.5l-5.1 3.2 1.5-5.8L3.8 9l6-.4z",
    "radio" to "M4 9h16v11H4zM7 9l10-5" + circle(15f, 14.5f, 2.5f) + "M7 13h3M7 16h3",
    "bell" to "M6 9a6 6 0 0 1 12 0c0 6 2.5 7.5 2.5 7.5h-17S6 15 6 9zM10 20a2 2 0 0 0 4 0",
    "washer" to "M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM4 8h16M7.5 5.5h.01M10.5 5.5h.01" + circle(12f, 14.5f, 4f) + "M9.6 14.6c1-1.2 2-1.2 2.8 0s1.8 1.2 2.4 0",
    "dryer" to "M6 3h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zM4 8h16M7.5 5.5h.01M10.5 5.5h.01" + circle(12f, 14.5f, 4f) + "M12 11.5c-1.5 1-1.5 2.2 0 3s1.5 2 0 3",
)

val ICON_COLORS = mapOf(
    "sun" to Color(0xFFFFC531), "moon" to Color(0xFFE8EEF8), "cloud" to Color(0xFFB8C4C8), "partly" to Color(0xFFFFC531),
    "rain" to Color(0xFF4DA3FF), "storm" to Color(0xFF4DA3FF), "snow" to Color(0xFFE8EEF8), "fog" to Color(0xFFB8C4C8),
    "rise" to Color(0xFFFFC531), "set" to Color(0xFFFF8C46),
)

private val cache = HashMap<String, Path>()
fun iconPath(k: String): Path = cache.getOrPut(k) { PathParser().parsePathString(PATHS[k] ?: PATHS.getValue("cloud")).toPath() }

/** Weather icons swap to their night form; colour defaults to the weather palette. */
@Composable
fun Icon(kind: String, size: Dp, color: Color? = null, stroke: Float = 2f, night: Boolean = false) {
    val k = if (night && kind == "sun") "moon" else if (night && kind == "partly") "cloud" else kind
    val c = color ?: ICON_COLORS[k] ?: LocalColors.current.accent
    Canvas(Modifier.size(size)) {
        val s = this.size.width / 24f
        withTransform({ scale(s, s, Offset.Zero) }) {
            drawPath(iconPath(k), c, style = Stroke(stroke, cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
    }
}

// ---------------------------------------------------------------- formatting (Italian: comma decimals)

fun dec(v: Double, d: Int = 1): String = String.format(Locale.ITALY, "%.${d}f", v)
fun kW(v: Double?) = when { v == null -> "—"; kotlin.math.abs(v) < 1 -> "${Math.round(v * 1000)} W"; else -> "${dec(v)} kW" }
fun kWh(v: Double?) = if (v == null) "—" else "${dec(v)} kWh"

fun fmtTimer(ms: Long): String {
    val s = (ms + 999) / 1000 // ceil: shows 00:01 until the very end, never 00:00 while running
    val h = s / 3600; val m = s % 3600 / 60; val x = s % 60
    return if (h > 0) "%d:%02d:%02d".format(h, m, x) else "%02d:%02d".format(m, x)
}
