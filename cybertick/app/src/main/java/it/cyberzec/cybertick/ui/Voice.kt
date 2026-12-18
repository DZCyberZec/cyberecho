package it.cyberzec.cybertick.ui

import android.os.SystemClock
import androidx.compose.animation.togetherWith
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.produceState
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutVertically
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.cybertick.voice.Route
import com.cybertick.voice.VoiceState
import androidx.compose.foundation.border
import androidx.compose.ui.draw.drawBehind
import com.cybertick.voice.cancellable
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import kotlinx.coroutines.delay

/**
 * The voice turn: Boxy, big, over a card at the bottom. It listens (wide eyes, ear rings), thinks (looks around, dots),
 * talks (the mouth's LED bars follow the voice) over the answer, written large and lit up word by word at about the speaking pace, then smiles and
 * leaves on its own. Errors: a sorry face and the reason in Italian. Each face holds at least [DWELL] ms, so even a
 * very fast turn shows every step; the panel enters in 150 ms, the moment the wake word is heard.
 */
@Composable
fun BoxScope.VoiceOverlay(state: VoiceState, transcript: String, reply: String, level: (() -> Float)? = null, route: Route = Route.None,
                          dictated: List<String>? = null, holdTaps: Boolean = false, onCancel: () -> Unit = {}) {
    var shown by remember { mutableStateOf<VoiceState>(VoiceState.Idle) }
    var before by remember { mutableStateOf<VoiceState?>(null) }
    var visible by remember { mutableStateOf(false) }
    var errText by remember { mutableStateOf("") }
    val shownAt = remember { longArrayOf(0L) }
    var speakAt by remember { mutableLongStateOf(0L) }
    LaunchedEffect(state) {
        if (state is VoiceState.Error) errText = italianError(state.message.ifBlank { reply })
        if (state == VoiceState.Speaking) speakAt = SystemClock.uptimeMillis()
        val tapped = state == VoiceState.Idle && VoicePanel.tapped // a tap ended the turn: the panel leaves at once, no smile and no waiting
        if (state == VoiceState.Idle) VoicePanel.tapped = false
        val wait = if (shown == VoiceState.Idle || tapped) 0L else shownAt[0] + DWELL - SystemClock.uptimeMillis()
        if (wait > 0) delay(wait)
        if (state == VoiceState.Idle) {
            if (shown == VoiceState.Idle) return@LaunchedEffect
            before = shown; shown = VoiceState.Idle; shownAt[0] = SystemClock.uptimeMillis()
            if (!tapped) delay(if (before == VoiceState.Speaking || before is VoiceState.Error) 2500 else 700)
            visible = false
        } else {
            if (shown == VoiceState.Idle) before = null
            shown = state; shownAt[0] = SystemClock.uptimeMillis(); visible = true
        }
    }
    androidx.compose.runtime.SideEffect { VoicePanel.up = visible }
    val phase = if (shown == VoiceState.Idle) before ?: VoiceState.Idle else shown
    val mood = boxyMood(shown, before, night = false).let { if (it == BoxyMood.Thinking && route == Route.Search) BoxyMood.Searching else it }
    AnimatedVisibility(
        visible, Modifier.align(Alignment.BottomCenter),
        enter = fadeIn(tween(150)) + slideInVertically(tween(150)) { it / 8 },
        exit = fadeOut(tween(450)) + slideOutVertically(tween(450)) { it / 8 },
    ) {
        val c = LocalColors.current
        // a tap anywhere on the panel (big Boxy included) stops the turn and is not passed to the page; once it is over (Idle, Error) taps fall
        // through, except while a dictation or a yes/no is still open (holdTaps): the gap between its turns must not press what is underneath
        Box(Modifier.fillMaxWidth().height(800.dp).clickable(remember { MutableInteractionSource() }, null, enabled = tapStops(state, holdTaps), onClick = onCancel)) {
            // a scrim under Boxy and the card, so the page behind does not compete with them
            Box(Modifier.align(Alignment.BottomCenter).fillMaxWidth().height(600.dp).background(Brush.verticalGradient(listOf(Ink.copy(alpha = 0f), Ink.copy(alpha = 0.8f)))))
            Aurora(phase == VoiceState.Listening || phase == VoiceState.Speaking, if (phase is VoiceState.Error) Color(0xFFFF8C46) else c.accent, c.accent2)
            Column(Modifier.align(Alignment.BottomCenter).padding(bottom = 28.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Box(Modifier.width(1100.dp).height(250.dp)) {
                    Boxy(mood, Modifier.align(Alignment.Center).size(276.dp, 250.dp), level = level) // feet on the card; level: the mic or the answer, 0..1
                    // where the answer comes from, just right of Boxy (its right edge is 688 dp in): beside it, so the card never jumps
                    // sized to its words, past this box's right edge if need be (the screen has 478 dp right of 712): "Cerco su internet…" was cut at 388
                    RouteBadge(route, phase, Modifier.align(Alignment.CenterStart).padding(start = 712.dp).wrapContentWidth(Alignment.Start, unbounded = true))
                }
                Column(
                    Modifier.width(1100.dp).clip(RoundedCornerShape(28.dp)).background(Ink.copy(alpha = 0.96f)) // page text under it must not show through
                        .padding(horizontal = 36.dp, vertical = 22.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp), horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    when {
                        dictated != null && phase == VoiceState.Listening -> Dictated(dictated)
                        phase == VoiceState.Listening -> T("Ti ascolto…", 44, weight = 800, color = c.accent)
                        phase == VoiceState.Thinking -> {
                            T(transcript.ifBlank { "…" }, 36, weight = 600, align = TextAlign.Center, maxLines = 2)
                            Shimmer()
                        }
                        phase is VoiceState.Error -> T(errText, 36, weight = 700, color = Color(0xFFFFB27A), align = TextAlign.Center, maxLines = 2)
                        else -> {
                            if (transcript.isNotBlank()) T("«$transcript»", 26, weight = 500, color = c.dim, align = TextAlign.Center)
                            Spoken(reply, if (shown == VoiceState.Speaking) speakAt else 0L)
                        }
                    }
                }
            }
        }
    }
}

/** Whether the panel takes a tap now (and stops the turn, quietly): while the turn is active, or between the turns of an open dictation or yes/no. */
internal fun tapStops(state: VoiceState, holdTaps: Boolean) = state.cancellable() || holdTaps

/** A Spesa dictation (HANDOFF §12u): still listening, with what it added so far (the newest last, as many as fit on one line). */
@Composable
private fun Dictated(items: List<String>) {
    val c = LocalColors.current
    T("Ti ascolto…", 44, weight = 800, color = c.accent)
    if (items.isEmpty()) T(androidx.compose.ui.res.stringResource(it.cyberzec.cybertick.R.string.voice_dictation_hint), 26, weight = 500, color = c.dim)
    else T("✓ " + items.takeLast(6).joinToString("   ✓ ") + if (items.size > 6) "   (+${items.size - 6})" else "", 28, weight = 600,
        align = TextAlign.Center, maxLines = 2)
}

/**
 * The badge for who answers (HANDOFF §12p), only while Boxy thinks or talks. A local answer (the usual one, and instant) gets none:
 * a badge on every answer would be noise, so no badge = the house answered. Unknown (an older bridge): none either.
 */
internal fun routeLabel(route: Route, phase: VoiceState): String? = when {
    phase != VoiceState.Thinking && phase != VoiceState.Speaking -> null
    route == Route.Gpt -> "ChatGPT"
    route == Route.Search -> if (phase == VoiceState.Thinking) "Cerco su internet…" else "Da internet"
    else -> null
}

/** A pill: ChatGPT in teal with a breathing glow while it is awaited; a web search in amber with a magnifier circling while it runs. */
@Composable
private fun RouteBadge(route: Route, phase: VoiceState, modifier: Modifier) {
    val label = routeLabel(route, phase)
    val last = remember { arrayOf<Any>("", Route.None) } // what to show while it fades out
    if (label != null) { last[0] = label; last[1] = route }
    val search = last[1] == Route.Search
    val waiting = phase == VoiceState.Thinking
    val col = if (search) Amber else Color(0xFF2FD6A6) // CyberZec teal, fixed like Boxy's own colours: a brand's accent2 (cucina: blue) would hide it
    AnimatedVisibility(label != null, modifier, enter = fadeIn(tween(200)), exit = fadeOut(tween(300))) {
        val t = rememberInfiniteTransition(label = "route")
        val k by t.animateFloat(0f, 1f, infiniteRepeatable(tween(1600, easing = LinearEasing)), label = "k")
        val shape = RoundedCornerShape(40.dp)
        androidx.compose.foundation.layout.Row(
            Modifier.drawBehind {
                if (!waiting) return@drawBehind
                // the glow: wider, fainter copies of the pill (no blur), breathing
                val g = 0.5f + 0.5f * kotlin.math.sin(2f * Math.PI.toFloat() * k)
                for (i in 1..3) {
                    val d = i * 5.dp.toPx() * (0.6f + 0.4f * g)
                    drawRoundRect(col.copy(alpha = 0.16f * g / i), Offset(-d, -d), androidx.compose.ui.geometry.Size(size.width + 2 * d, size.height + 2 * d),
                        androidx.compose.ui.geometry.CornerRadius(size.height / 2 + d))
                }
            }.clip(shape).background(Ink.copy(alpha = 0.94f)).border(2.dp, col.copy(alpha = if (waiting) 0.95f else 0.6f), shape)
                .padding(start = 18.dp, end = 26.dp, top = 10.dp, bottom = 10.dp),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            Canvas(Modifier.size(36.dp)) {
                val s = size.width
                if (search) { // a magnifier, circling while it searches
                    val a = 2f * Math.PI.toFloat() * k
                    val c = Offset(s * 0.42f, s * 0.42f) + if (waiting) Offset(3.dp.toPx() * kotlin.math.cos(a), 3.dp.toPx() * kotlin.math.sin(a)) else Offset.Zero
                    drawCircle(col, s * 0.24f, c, style = androidx.compose.ui.graphics.drawscope.Stroke(s * 0.1f))
                    drawLine(col, c + Offset(s * 0.18f, s * 0.18f), c + Offset(s * 0.4f, s * 0.4f), s * 0.12f, androidx.compose.ui.graphics.StrokeCap.Round)
                } else { // a four-point spark, turning slowly while it waits
                    val r = s * 0.46f; val q = s * 0.11f
                    val path = androidx.compose.ui.graphics.Path()
                    for (i in 0 until 8) {
                        val a = (i * Math.PI / 4 + if (waiting) k * Math.PI / 2 else 0.0).toFloat()
                        val d = if (i % 2 == 0) r else q
                        val p = Offset(s / 2 + d * kotlin.math.cos(a), s / 2 + d * kotlin.math.sin(a))
                        if (i == 0) path.moveTo(p.x, p.y) else path.lineTo(p.x, p.y)
                    }
                    path.close()
                    drawPath(path, col)
                }
            }
            T(last[0] as String, 34, weight = 800, color = col)
        }
    }
}

/** True while the voice panel is up (its exit included): Home hides its small Boxy meanwhile. */
object VoicePanel {
    var up by mutableStateOf(false)
    /** Set by a tap (or the mic, or Back) that stops an active turn; the panel reads it once, when the state goes Idle. */
    @Volatile var tapped = false
}

/** Shortest a face stays up, so a quick turn still shows listening → thinking → talking. */
private const val DWELL = 450L
/** The voice's pace (chars/s) and the TTS start-up after Speaking, for lighting the words up as they are said. */
private const val CPS = 11.5f // Diego measured on the home server: 11.4–11.7 chars/s (numbers are read out in words)
private const val TTS_LAG_MS = 600L

/** The answer in pages of three lines at most; the page being said is shown, its said words lit. [since] 0: all said. */
@Composable
private fun Spoken(reply: String, since: Long) {
    val c = LocalColors.current
    val pages = remember(reply) { replyPages(reply.ifBlank { "…" }) }
    val full = remember(pages) { pages.joinToString(" ") }
    val starts = remember(pages) { pages.runningFold(0) { a, p -> a + p.length + 1 } }
    val said by produceState(Int.MAX_VALUE, since, full) {
        value = Int.MAX_VALUE
        if (since == 0L) return@produceState
        while (true) {
            val n = ((SystemClock.uptimeMillis() - since - TTS_LAG_MS) * CPS / 1000f).toInt().coerceAtLeast(0)
            value = if (n >= full.length) Int.MAX_VALUE else full.indexOf(' ', n).let { if (it < 0) Int.MAX_VALUE else it } // whole words
            if (value == Int.MAX_VALUE) break
            delay(80)
        }
    }
    val idx = pages.indices.firstOrNull { said <= starts[it] + pages[it].length } ?: pages.lastIndex
    val lit = (said - starts[idx]).coerceIn(0, pages[idx].length)
    androidx.compose.animation.AnimatedContent(idx, transitionSpec = { fadeIn(tween(160, delayMillis = 120)) togetherWith fadeOut(tween(120)) }, label = "page") { i ->
        val p = pages.getOrElse(i) { "" }
        val text = androidx.compose.ui.text.buildAnnotatedString {
            append(p)
            if (i == idx && lit < p.length) addStyle(androidx.compose.ui.text.SpanStyle(color = c.text.copy(alpha = 0.38f)), lit, p.length)
        }
        androidx.compose.foundation.text.BasicText(
            text, Modifier.fillMaxWidth(),
            style = androidx.compose.ui.text.TextStyle(color = c.text, fontSize = 42.sp, fontWeight = FontWeight(700), fontFamily = Manrope, textAlign = TextAlign.Center, lineHeight = 52.sp),
            minLines = if (pages.size > 1) 3 else 1, maxLines = 3, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
        )
    }
}

/** Splits an answer into pages of at most [max] chars, at sentence ends when it can, else between words. */
internal fun replyPages(text: String, max: Int = 120): List<String> {
    val out = ArrayList<String>()
    val cur = StringBuilder()
    for (w in text.trim().split(Regex("\\s+"))) {
        if (cur.isNotEmpty() && cur.length + 1 + w.length > max) { out += cur.toString(); cur.clear() }
        if (cur.isNotEmpty()) cur.append(' ')
        cur.append(w)
        if (cur.length > max * 0.6f && w.isNotEmpty() && w.last() in ".!?") { out += cur.toString(); cur.clear() } // a sentence that fills most of a page ends it
    }
    if (cur.isNotEmpty() || out.isEmpty()) out += cur.toString()
    return out
}

/** A soft band of light along the bottom edge, breathing while listening. */
@Composable
private fun BoxScope.Aurora(active: Boolean, a: Color, b: Color) {
    val t = rememberInfiniteTransition(label = "aurora")
    val x by t.animateFloat(0f, 1f, infiniteRepeatable(tween(4000, easing = LinearEasing)), label = "x")
    val k by t.animateFloat(0.65f, 1f, infiniteRepeatable(tween(900), RepeatMode.Reverse), label = "k")
    Canvas(Modifier.align(Alignment.BottomCenter).width(1280.dp).height(AURORA_H.dp).graphicsLayer { alpha = if (active) k else 0.5f }) {
        val w = size.width; val h = size.height
        // three glows sliding along the bottom edge, phase-shifted; radial gradients fade to nothing, no offscreen layer needed
        for (i in 0 until 3) {
            val p = (x + i / 3f) % 1f
            val cx = -0.2f * w + p * 1.4f * w
            val col = if (i == 1) b else a
            val o = Offset(cx, h + 0.01f * w) // just below the bottom edge; radius 0.32 w < AURORA_H, so it fades out inside the layer
            drawCircle(Brush.radialGradient(listOf(col.copy(alpha = 0.55f), col.copy(alpha = 0f)), o, w * 0.32f), w * 0.32f, o)
        }
    }
}

private const val AURORA_H = 430

@Composable
private fun Shimmer() {
    val c = LocalColors.current
    val t = rememberInfiniteTransition(label = "shimmer")
    val x by t.animateFloat(-0.4f, 1.4f, infiniteRepeatable(tween(1300, easing = LinearEasing)), label = "x")
    Canvas(Modifier.width(520.dp).height(10.dp).clip(RoundedCornerShape(5.dp))) {
        drawRect(Color.White.copy(alpha = 0.12f))
        drawRect(Brush.horizontalGradient(listOf(Color.Transparent, c.accent, Color.Transparent), startX = (x - 0.3f) * size.width, endX = (x + 0.3f) * size.width))
    }
}

/** The pipeline's errors are English (or the bridge's own Italian): say them in Italian. */
fun italianError(m: String): String {
    val s = m.lowercase()
    return when {
        "permission" in s -> "Il microfono non è autorizzato"
        "microphone" in s -> "Il microfono è occupato"
        "tts" in s -> "La sintesi vocale non risponde"
        listOf("connect", "timed out", "timeout", "refused", "unreachable", "reset", "closed", "eof", "host").any { it in s } ->
            "Non riesco a raggiungere il server vocale"
        "http" in s -> "L'assistente non è disponibile ora"
        else -> m.ifBlank { "Qualcosa non ha funzionato" }
    }
}

/** Push-to-talk; while a turn is [active] it is the "tap to stop" button: the mic turns into a close glyph. */
@Composable
fun MicButton(listening: Boolean, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val c = LocalColors.current
    Tile(modifier.size(72.dp), alpha = if (listening) 0.85f else 0.42f, radius = 36, onClick = onClick, desc = if (listening) "Ferma l'assistente" else "Parla con l'assistente") {
        Canvas(Modifier.align(Alignment.Center).size(34.dp)) {
            val s = size.width / 24f
            val col = if (listening) c.accent else c.text
            val st = androidx.compose.ui.graphics.drawscope.Stroke(2f * s, cap = androidx.compose.ui.graphics.StrokeCap.Round)
            if (listening) { // same box, colour and stroke as the mic: an X
                drawLine(col, Offset(6 * s, 6 * s), Offset(18 * s, 18 * s), 2f * s, androidx.compose.ui.graphics.StrokeCap.Round)
                drawLine(col, Offset(18 * s, 6 * s), Offset(6 * s, 18 * s), 2f * s, androidx.compose.ui.graphics.StrokeCap.Round)
                return@Canvas
            }
            drawRoundRect(col, Offset(9 * s, 3 * s), androidx.compose.ui.geometry.Size(6 * s, 11 * s), androidx.compose.ui.geometry.CornerRadius(3 * s), style = st)
            drawArc(col, 0f, 180f, false, Offset(5.5f * s, 6 * s), androidx.compose.ui.geometry.Size(13 * s, 11 * s), style = st)
            drawLine(col, Offset(12 * s, 17 * s), Offset(12 * s, 21 * s), 2f * s, androidx.compose.ui.graphics.StrokeCap.Round)
        }
    }
}
