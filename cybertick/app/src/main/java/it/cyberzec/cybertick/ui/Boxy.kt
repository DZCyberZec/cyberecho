package it.cyberzec.cybertick.ui

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.ui.Alignment
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import androidx.compose.foundation.layout.Spacer
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.graphics.drawscope.withTransform
import androidx.compose.ui.graphics.lerp
import com.cybertick.voice.VoiceState
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.tanh
import kotlin.random.Random

/** Boxy's expressions. [Boot] is the app splash: the screen comes on, the eyes open, the mouth bars light up. [Searching]: thinking while the web is searched. */
enum class BoxyMood { Idle, Listening, Thinking, Talking, Happy, Error, Sleeping, Boot, Searching }

/** The face for a voice [state]; once Idle, [last] (what came before) picks "done" or "sorry", else idle or asleep at [night]. */
fun boxyMood(state: VoiceState, last: VoiceState?, night: Boolean): BoxyMood = when (state) {
    VoiceState.Listening -> BoxyMood.Listening
    VoiceState.Thinking -> BoxyMood.Thinking
    VoiceState.Speaking -> BoxyMood.Talking
    is VoiceState.Error -> BoxyMood.Error
    VoiceState.Idle -> when {
        last == VoiceState.Speaking -> BoxyMood.Happy
        last is VoiceState.Error -> BoxyMood.Error
        night -> BoxyMood.Sleeping
        else -> BoxyMood.Idle
    }
}

/**
 * Boxy, the CyberTick mascot (scratchpad mascot-svg/bot-2.svg), drawn on a Canvas in the SVG's 512 space so it is
 * crisp at any size. Moods cross-fade in 220 ms. One state read per frame, in the draw phase only: no recomposition
 * while it animates. [fps] caps the redraws (Home idles at 30); [level] 0..1 drives the ear rings (listening) and
 * the mouth bars (talking); without it they follow a speech-like rhythm.
 * Glows are a wider low-alpha copy behind the shape: no blur (GPU-cheap, PAGES-SPEC §0).
 */
@Composable
fun Boxy(mood: BoxyMood, modifier: Modifier = Modifier, full: Boolean = true, fps: Int = 60, level: (() -> Float)? = null) {
    val a = remember { BoxyAnim(mood) }
    SideEffect { a.target(mood, System.nanoTime()) }
    val tick = remember { mutableLongStateOf(0L) }
    LaunchedEffect(fps) {
        val dt = 1_000_000_000L / fps - 2_000_000L
        var last = 0L
        while (true) withFrameNanos { if (it - last >= dt) { last = it; tick.longValue = it } }
    }
    Spacer(modifier.drawBehind { tick.longValue; drawBoxy(a, full, level?.invoke()) })
}

// ---------------------------------------------------------------- the face as numbers, so moods interpolate

private const val HAPPY = 0; private const val CLOSED = 1; private const val K = 2; private const val KY = 3
private const val EDY = 4; private const val LX = 5; private const val LY = 6; private const val BROW = 7
// the mouth: 7 LED bars (an equalizer) on an arc: MY its centre line, BEND > 0 smiles (ends up), BH the bar height,
// TALK how much the bars follow the voice, SCAN the thinking sweep
private const val MY = 8; private const val BEND = 9; private const val BH = 10; private const val TALK = 11
private const val MA = 15; private const val LED = 16; private const val ERR = 17
private const val WAVES = 18; private const val SCAN = 19; private const val ZZZ = 20; private const val DIM = 21
private const val DY = 22; private const val DX = 23; private const val ROT = 24; private const val BLINK = 25
private const val TRIM = 26; private const val POWER = 27; private const val HOP = 28; private const val N = 29

private fun face(vararg kv: Pair<Int, Float>) = FloatArray(N).also { f ->
    f[K] = 1f; f[KY] = 1f; f[MY] = 286f; f[BEND] = 8f; f[BH] = 10f; f[MA] = 1f; f[LED] = 0.55f; f[BLINK] = 1f; f[TRIM] = 1f; f[POWER] = 1f
    kv.forEach { (i, v) -> f[i] = v }
}
private val FACES = mapOf(
    BoxyMood.Idle to face(),
    BoxyMood.Listening to face(K to 1.22f, EDY to -4f, LY to -3f, BEND to 0f, MA to 0.55f, LED to 1f),
    BoxyMood.Thinking to face(K to 0.95f, KY to 0.9f, LY to -14f, BEND to 0f, MA to 0.3f, SCAN to 1f, LED to 0.7f),
    BoxyMood.Searching to face(K to 1.08f, LY to -4f, BEND to 0f, MA to 0.35f, SCAN to 1f, LED to 0.85f), // eyes wide, level: scanning the room
    BoxyMood.Talking to face(K to 1.04f, MY to 284f, BEND to 0f, TALK to 1f, LED to 0.8f),
    BoxyMood.Happy to face(HAPPY to 1f, MY to 292f, BEND to 20f, BH to 14f, LED to 0.9f),
    BoxyMood.Error to face(K to 0.9f, KY to 0.72f, EDY to 8f, BROW to 1f, MY to 280f, BEND to -14f, ERR to 1f, LED to 0.9f),
    BoxyMood.Sleeping to face(CLOSED to 1f, MY to 292f, BEND to 0f, BH to 4f, MA to 0.45f, LED to 0.18f, ZZZ to 1f, DIM to 0.5f),
    BoxyMood.Boot to face(POWER to 0f, BLINK to 0f, TRIM to 0f, LED to 0.25f),
)

/** Per-instance animation clock: the mood cross-fade, the random blinks, scratch paths. Touched on the UI thread only. */
internal class BoxyAnim(start: BoxyMood) {
    private var from = FACES.getValue(start).copyOf()
    private var fromMood = start
    var mood = start; private set
    private var since = System.nanoTime() // from == to: no fade, but one-shots (boot, hop, shake) play on first show
    private val t0 = System.nanoTime()
    private val rnd = Random(System.nanoTime())
    private var blinkAt = 0f
    private var blinkNext = 1.5f + rnd.nextFloat() * 2f
    private val out = FloatArray(N)
    private val base = FloatArray(N)
    val path = Path()
    private var lv = 0f

    /** The voice level, smoothed (it arrives ~33 times a second, the frames come at 60). */
    fun voice(raw: Float): Float { lv += (raw.coerceIn(0f, 1f) - lv) * 0.35f; return lv }

    fun target(m: BoxyMood, now: Long) {
        if (m == mood) return
        base(now).copyInto(from) // from wherever the face is now, so a change mid-fade does not jump
        fromMood = mood; mood = m; since = now
    }

    private fun progress(now: Long) = FastOutSlowInEasing.transform(((now - since) / 220e6f).coerceIn(0f, 1f))

    private fun base(now: Long): FloatArray {
        val p = progress(now); val to = FACES.getValue(mood)
        for (i in 0 until N) base[i] = from[i] + (to[i] - from[i]) * p
        return base
    }

    private var drawn = false

    /** The face to draw at [now], with the moods' motion added on top. */
    fun frame(now: Long, level: Float?): FloatArray {
        if (!drawn) { drawn = true; since = now } // one-shots (boot, hop, shake) start when first seen, not when composed
        base(now).copyInto(out)
        val p = progress(now)
        val t = (now - t0) / 1e9f
        val e = (now - since) / 1e9f
        if (p < 1f) motion(fromMood, t, e + 10f, level, 1f - p) // the old mood's motion fades out (its one-shots are over)
        motion(mood, t, e, level, p)
        if (mood != BoxyMood.Sleeping && mood != BoxyMood.Boot && mood != BoxyMood.Happy) {
            if (t > blinkNext) { blinkAt = t; blinkNext = t + 3f + rnd.nextFloat() * 3f } // every 3–6 s
            val u = (t - blinkAt) / 0.16f
            if (u in 0f..1f) out[BLINK] *= 1f - 0.92f * sin(PI.toFloat() * u)
        }
        return out
    }

    private fun motion(m: BoxyMood, t: Float, e: Float, level: Float?, w: Float) {
        fun add(i: Int, v: Float) { out[i] += v * w }
        when (m) {
            BoxyMood.Idle -> { add(DY, 4f * wave(t, 3.4f)); add(LED, 0.08f * wave(t, 3.4f)) }
            BoxyMood.Listening -> {
                val l = level ?: (0.35f + 0.65f * (0.5f + 0.5f * wave(t, 0.77f)) * (0.6f + 0.4f * wave(t + 0.3f, 0.32f)))
                add(WAVES, l); add(K, 0.05f * l); add(DY, 1.5f * wave(t, 1.2f))
            }
            BoxyMood.Thinking -> {
                val side = tanh(2.5f * wave(t, 2.8f)) // looks left, holds, looks right
                add(LX, 15f * side); add(ROT, 3f * side); add(DY, 2f * wave(t, 1.9f))
            }
            BoxyMood.Searching -> { // looks all around, quicker than thinking: left, up, right, down
                add(LX, 17f * sin(2f * PI.toFloat() * t / 1.7f)); add(LY, 6f * sin(4f * PI.toFloat() * t / 1.7f))
                add(ROT, 2f * sin(2f * PI.toFloat() * t / 1.7f)); add(DY, 1.5f * wave(t, 1.3f))
            }
            BoxyMood.Talking -> {
                val s = level ?: speech(t) // the bars themselves read the level in draw
                add(K, 0.03f * s)
                add(DY, -2.5f * s + 1.5f * wave(t, 1.6f)); add(ROT, 2.2f * wave(t, 2.1f))
            }
            BoxyMood.Happy -> {
                if (e < 0.42f) add(HOP, -30f * sin(PI.toFloat() * e / 0.42f)) // one hop
                add(DY, 2f * wave(t, 2f))
            }
            BoxyMood.Error -> if (e < 1f) add(DX, 10f * sin(2f * PI.toFloat() * 6f * e) * exp(-5f * e)) // a short head shake
            BoxyMood.Sleeping -> add(DY, 3f * wave(t, 5.5f))
            BoxyMood.Boot -> {
                add(POWER, ramp(e, 0.04f, 0.18f)); add(BLINK, ramp(e, 0.18f, 0.3f)); add(TRIM, ramp(e, 0.24f, 0.42f)) // the bars light up left to right
                add(LED, 0.75f * sin(PI.toFloat() * ramp(e, 0.36f, 0.56f)))
            }
        }
    }

    fun seconds(now: Long) = (now - t0) / 1e9f
}

/** Each mouth bar's own bounce rate (Hz), so the equalizer never moves in lockstep. */
private val BAR_HZ = floatArrayOf(3.1f, 4.3f, 3.7f, 5.2f, 4.1f, 4.8f, 3.4f)

private fun wave(t: Float, period: Float) = sin(2f * PI.toFloat() * t / period)
private fun ramp(e: Float, a: Float, b: Float) = ((e - a) / (b - a)).coerceIn(0f, 1f)

/** Syllables at ~4.6/s, grouped into words by a slower envelope: reads as speech, not as a metronome. */
private fun speech(t: Float): Float {
    val syl = max(0f, sin(2f * PI.toFloat() * 4.6f * t))
    val words = 0.5f + 0.5f * sin(2f * PI.toFloat() * 1.1f * t + 2f * sin(2f * PI.toFloat() * 0.37f * t))
    return (syl * (0.25f + 0.75f * words)).coerceIn(0f, 1f)
}

// ---------------------------------------------------------------- drawing, in the SVG's 512 space

private val EYE = Color(0xFFE6FFA8)
private val LINE = Color(0xFF071209)
private val AMBER = Color(0xFFFFC531)
private val ORANGE = Color(0xFFFF8C46)
private val TEAL = Color(0xFF7DF2CF)
private val ARM = Color(0xFF7DB840)
private val EAR_IN = Color(0xFF0B2C25)
private val SHELL = Brush.linearGradient(0f to Color(0xFFECFFB8), 0.5f to Color(0xFFC5F56C), 1f to Color(0xFF5E9E2A), start = Offset(168.4f, 108f), end = Offset(256f, 372f))
private val DARK = listOf(Color(0xFF9CD155), Color(0xFF4E8A24))
private val LEGS = Brush.verticalGradient(DARK, 448f, 482f)
private val TORSO = Brush.verticalGradient(DARK, 352f, 456f)
private val ACC = listOf(Color(0xFF7DF2CF), Color(0xFF159C7A))
private val EARS = Brush.verticalGradient(ACC, 186f, 290f)
private val HANDS = Brush.verticalGradient(ACC, 416f, 448f)
private val SCR = listOf(0f to Color(0xFF1C3238), 0.6f to Color(0xFF0A1417), 1f to Color(0xFF03080A))
private val SCREEN = Brush.radialGradient(*SCR.toTypedArray(), center = Offset(223.5f, 197.4f), radius = 194f)
private val CHEST = Brush.radialGradient(*SCR.toTypedArray(), center = Offset(250.4f, 395.2f), radius = 36f)
private val OUT6 = Stroke(6f, join = StrokeJoin.Round)
private fun round(w: Float) = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round)
// lazy: android.graphics.Path must not load in the JVM unit tests
private val GLOSS1 by lazy { Path().apply { moveTo(134f, 210f); quadraticTo(132f, 136f, 196f, 124f) } }
private val GLOSS2 by lazy { Path().apply { moveTo(166f, 214f); quadraticTo(166f, 172f, 206f, 166f) } }
private val CHEST_TICK by lazy { Path().apply { moveTo(246f, 404f); lineTo(253f, 411f); lineTo(267f, 397f) } }

private fun DrawScope.rr(b: Brush, x: Float, y: Float, w: Float, h: Float, r: Float, alpha: Float = 1f) =
    drawRoundRect(b, Offset(x, y), Size(w, h), CornerRadius(r), alpha = alpha)
private fun DrawScope.rr(c: Color, x: Float, y: Float, w: Float, h: Float, r: Float, alpha: Float = 1f, style: Stroke? = null) =
    if (style == null) drawRoundRect(c, Offset(x, y), Size(w, h), CornerRadius(r), alpha = alpha)
    else drawRoundRect(c, Offset(x, y), Size(w, h), CornerRadius(r), alpha = alpha, style = style)

private fun DrawScope.drawBoxy(a: BoxyAnim, full: Boolean, level: Float?) {
    val now = System.nanoTime()
    val f = a.frame(now, level)
    val t = a.seconds(now)
    val lv = a.voice(level ?: speech(t)) // once per frame: the smoothing runs at the frame rate
    val boxH = if (full) 388f else 280f
    val s = min(size.width / 428f, size.height / boxH)
    withTransform({
        translate((size.width - 428f * s) / 2f - 42f * s, (size.height - boxH * s) / 2f - 100f * s)
        scale(s, s, Offset.Zero)
    }) {
        val power = f[POWER]
        translate(f[DX] * 0.5f, f[DY] * 0.4f + f[HOP]) { if (full) body() }
        translate(f[DX], f[DY] + f[HOP]) {
            rotate(f[ROT], Offset(256f, 300f)) {
                head(f, power)
                face(a, f, t, power, lv)
            }
        }
    }
}

private fun DrawScope.body() {
    for (x in floatArrayOf(188f, 272f)) { rr(LEGS, x, 448f, 52f, 34f, 14f); rr(LINE, x, 448f, 52f, 34f, 14f, style = OUT6) }
    drawLine(ARM, Offset(196f, 390f), Offset(150f, 428f), 24f, StrokeCap.Round)
    drawLine(ARM, Offset(316f, 390f), Offset(362f, 428f), 24f, StrokeCap.Round)
    for (x in floatArrayOf(146f, 366f)) { drawCircle(HANDS, 16f, Offset(x, 432f)); drawCircle(LINE, 16f, Offset(x, 432f), style = OUT6) }
    rr(TORSO, 182f, 352f, 148f, 104f, 34f); rr(LINE, 182f, 352f, 148f, 104f, 34f, style = OUT6)
    drawCircle(CHEST, 20f, Offset(256f, 404f)); drawCircle(LINE, 20f, Offset(256f, 404f), style = OUT6)
    drawPath(CHEST_TICK, EYE, style = round(5f))
}

private fun DrawScope.head(f: FloatArray, power: Float) {
    for (x in floatArrayOf(100f, 412f)) {
        val c = Offset(x, 238f)
        drawCircle(EARS, 52f, c); drawCircle(LINE, 52f, c, style = OUT6)
        drawCircle(EAR_IN, 33f, c)
        drawCircle(TEAL, 21f, c, style = Stroke(5f))
        drawCircle(TEAL, 7f, c)
    }
    rr(SHELL, 110f, 108f, 292f, 264f, 86f); rr(LINE, 110f, 108f, 292f, 264f, 86f, style = OUT6)
    val led = lerp(AMBER, ORANGE, f[ERR])
    val la = f[LED].coerceIn(0.1f, 1f)
    rr(led, 226f, 113f, 60f, 22f, 11f, alpha = 0.3f * la) // glow
    rr(led, 232f, 118f, 48f, 12f, 6f, alpha = la)
    rr(LINE, 137f, 139f, 238f, 204f, 65f, style = Stroke(7f))
    rr(Color(0xFF03080A), 140f, 142f, 232f, 198f, 62f)
    rr(SCREEN, 140f, 142f, 232f, 198f, 62f, alpha = power)
    if (f[DIM] > 0f) rr(Color.Black, 140f, 142f, 232f, 198f, 62f, alpha = f[DIM])
    if (power in 0.01f..0.99f) { // CRT: a line of light opening into the screen
        val w = 232f * min(1f, power * 3f)
        rr(EYE, 256f - w / 2f, 239f, w, 4f, 2f, alpha = 1f - power)
    }
    drawPath(GLOSS1, Color.White, alpha = 0.6f, style = round(14f))
    drawPath(GLOSS2, Color.White, alpha = 0.13f, style = round(16f))
}

private fun DrawScope.face(a: BoxyAnim, f: FloatArray, t: Float, power: Float, lv: Float) {
    val p = a.path
    val ledA = (1f - f[HAPPY] - f[CLOSED]).coerceIn(0f, 1f) * power
    for (x0 in floatArrayOf(210f, 302f)) {
        val cx = x0 + f[LX]; val cy = 222f + f[EDY] + f[LY]
        if (ledA > 0.01f) {
            val w = 40f * f[K]; val h = max(4f, 54f * f[K] * f[KY] * f[BLINK])
            val r = min(18f * f[K], h / 2f)
            rr(EYE, cx - w / 2 - 12f, cy - h / 2 - 12f, w + 24f, h + 24f, r + 12f, alpha = 0.08f * ledA)
            rr(EYE, cx - w / 2 - 6f, cy - h / 2 - 6f, w + 12f, h + 12f, r + 6f, alpha = 0.2f * ledA)
            rr(EYE, cx - w / 2, cy - h / 2, w, h, r, alpha = ledA)
            if (h > 24f) {
                val ry = 9f * f[K] * f[KY] * f[BLINK]; val rx = 6f * f[K]
                drawOval(Color.White, Offset(cx - w * 0.18f - rx, cy - h * 0.22f - ry), Size(2 * rx, 2 * ry), alpha = 0.85f * ledA)
            }
        }
        val ey = 222f + f[EDY]
        if (f[HAPPY] > 0.01f) { // ^ ^
            p.reset(); p.moveTo(x0 - 24f, ey + 10f); p.quadraticTo(x0, ey - 30f, x0 + 24f, ey + 10f)
            drawPath(p, EYE, alpha = 0.2f * f[HAPPY] * power, style = round(24f))
            drawPath(p, EYE, alpha = f[HAPPY] * power, style = round(12f))
        }
        if (f[CLOSED] > 0.01f) { // asleep
            p.reset(); p.moveTo(x0 - 22f, ey + 2f); p.quadraticTo(x0, ey + 20f, x0 + 22f, ey + 2f)
            drawPath(p, EYE, alpha = 0.55f * f[CLOSED] * power, style = round(9f))
        }
        if (f[BROW] > 0.01f) { // sorry: brows up at the middle
            val inner = if (x0 < 256f) 1f else -1f
            drawLine(EYE, Offset(x0 - inner * 22f, ey - 30f), Offset(x0 + inner * 20f, ey - 44f), 8f, StrokeCap.Round, alpha = f[BROW] * power)
        }
    }
    // the mouth: 7 LED bars on an arc; talking, each bar bounces with the voice level at its own pace; TRIM lights them left to right
    val ma = f[MA] * power
    if (f[TRIM] > 0.01f) for (i in 0 until 7) {
        val u = (i - 3) / 3f
        val lit = (f[TRIM] * 7f - i).coerceIn(0f, 1f)
        val scan = f[SCAN] * 0.7f * max(0f, 1f - abs(i - (3f + 3.4f * sin(2f * PI.toFloat() * t / 1.5f))) / 1.6f) // thinking: a light sweeping across
        val alpha = ((ma + scan) * lit).coerceIn(0f, 1f) * power
        if (alpha < 0.01f) continue
        val bounce = 0.45f + 0.55f * abs(sin(2f * PI.toFloat() * (BAR_HZ[i] * t) + i * 1.3f))
        val h = f[BH] + f[TALK] * 36f * lv * bounce * (1f - 0.35f * u * u)
        val x = 214f + 14f * i; val cy = f[MY] - f[BEND] * u * u
        rr(EYE, x - 9f, cy - h / 2f - 4f, 18f, h + 8f, 9f, alpha = 0.16f * alpha) // glow
        rr(EYE, x - 5f, cy - h / 2f, 10f, h, 5f, alpha = alpha)
    }
    if (f[WAVES] > 0.01f) for (sd in floatArrayOf(-1f, 1f)) { // speaker rings, with the level
        for ((dx, amp0, op) in listOf(Triple(0f, 26f, 1f), Triple(24f, 44f, 0.55f))) {
            val amp = amp0 * (0.8f + 0.25f * f[WAVES]); val x = 256f + sd * (178f + dx + 6f * f[WAVES])
            p.reset(); p.moveTo(x, 238f - amp); p.quadraticTo(x + sd * (14f + amp * 0.35f), 238f, x, 238f + amp)
            drawPath(p, EYE, alpha = (op * f[WAVES]).coerceIn(0f, 1f), style = round(8f))
        }
    }
    if (f[ZZZ] > 0.01f) for (i in 0 until 2) { // floating z
        val u = (t / 2.8f + i * 0.5f) % 1f
        val z = 22f + 18f * u; val x = 372f + 40f * u; val y = 118f - 80f * u
        p.reset(); p.moveTo(x, y); p.lineTo(x + z, y); p.lineTo(x, y + z); p.lineTo(x + z, y + z)
        drawPath(p, EYE, alpha = f[ZZZ] * 0.9f * sin(PI.toFloat() * u), style = round(z * 0.2f))
    }
}

/**
 * App start: Boxy powers on as in the boot animation (screen line, eyes, mouth bars lighting up), then fades into Home in 600 ms
 * all told. It covers Home's first frames instead of delaying them: Home is composed underneath from the start.
 */
@Composable
fun Splash(onDone: () -> Unit) {
    val fade = remember { Animatable(1f) }
    LaunchedEffect(Unit) {
        withFrameNanos { } // count from the first frame, as Boxy's boot does
        delay(430)
        fade.animateTo(0f, tween(170))
        onDone()
    }
    Box(Modifier.fillMaxSize().graphicsLayer { alpha = fade.value }.background(Ink), contentAlignment = Alignment.Center) {
        Boxy(BoxyMood.Boot, Modifier.size(330.dp, 300.dp).graphicsLayer { val k = 1f + 0.06f * (1f - fade.value); scaleX = k; scaleY = k })
    }
}
