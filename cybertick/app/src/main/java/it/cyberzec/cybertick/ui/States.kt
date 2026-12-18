package it.cyberzec.cybertick.ui

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import it.cyberzec.cybertick.R
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

// Shared page states (PAGES-SPEC §0): empty/error cards, loading skeletons, the offline chip.

/** Warning and offline/error accents; primary/info come from the brand (LocalColors.accent/accent2). */
val Amber = Color(0xFFFFC531)
val Orange = Color(0xFFFF8C46)

/**
 * Empty or error state: icon, one sentence, a hint, and optionally the next action as a primary button
 * (error = message + [R.string.retry]).
 */
@Composable
fun StateCard(icon: String, title: String, hint: String, modifier: Modifier = Modifier, action: String? = null, onAction: () -> Unit = {}) =
    Tile(modifier.widthIn(max = 880.dp), alpha = 0.40f) {
        Column(Modifier.padding(horizontal = 48.dp, vertical = 40.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(16.dp)) {
            Icon(icon, 88.dp, stroke = 1.5f)
            T(title, 36, weight = 800, align = TextAlign.Center, maxLines = 2)
            T(hint, 24, weight = 500, color = LocalColors.current.dim, align = TextAlign.Center, maxLines = 3)
            if (action != null) PrimaryButton(action, onClick = onAction)
        }
    }

/** Lime filled action: 72 px visible inside an 88 px hit area. */
@Composable
fun PrimaryButton(text: String, modifier: Modifier = Modifier, onClick: () -> Unit) =
    Box(modifier.clickable(remember { MutableInteractionSource() }, null, role = Role.Button, onClick = onClick).padding(8.dp)) {
        Box(Modifier.height(72.dp).clip(RoundedCornerShape(36.dp)).background(LocalColors.current.accent).padH(36), contentAlignment = Alignment.Center) {
            T(text, 28, weight = 800, color = Ink)
        }
    }

/** Loading placeholder in a tile's shape: pulses α .25↔.45 every 1.2 s. No spinners. Animates in the draw phase only. */
@Composable
fun Skeleton(modifier: Modifier = Modifier, radius: Int = 22) {
    val t = rememberInfiniteTransition(label = "skeleton")
    val a by t.animateFloat(0.25f, 0.45f, infiniteRepeatable(tween(1200), RepeatMode.Reverse), label = "a")
    Box(modifier.drawBehind {
        val r = CornerRadius(radius.dp.toPx())
        drawRoundRect(Ink.copy(alpha = a), cornerRadius = r)
        drawRoundRect(Color.White.copy(alpha = 0.18f), cornerRadius = r, style = Stroke(1.dp.toPx())) // the Tile's edge: reads on a night sky too
    })
}

/** "Offline · dati delle HH:MM": shown over cached data; [since] is the wall-clock ms of the last good sync (0 = never). */
@Composable
fun OfflineChip(since: Long, zone: ZoneId, modifier: Modifier = Modifier) {
    val hhmm = if (since <= 0) "—" else Instant.ofEpochMilli(since).atZone(zone).format(HHMM)
    Box(modifier.height(44.dp).clip(RoundedCornerShape(22.dp)).background(Orange.copy(alpha = 0.18f)).padH(20), contentAlignment = Alignment.Center) {
        T(stringResource(R.string.offline_since, hhmm), 22, weight = 700, color = Orange)
    }
}

private val HHMM = DateTimeFormatter.ofPattern("HH:mm")
