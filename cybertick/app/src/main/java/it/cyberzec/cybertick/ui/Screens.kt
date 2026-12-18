package it.cyberzec.cybertick.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import it.cyberzec.cybertick.BuildConfig
import it.cyberzec.cybertick.Light
import it.cyberzec.cybertick.Profile
import it.cyberzec.cybertick.PinLock
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.Timer

/** The page header every screen uses (PAGES-SPEC §0): the back pill left, the title, optional [extra] actions right. */
@Composable
fun Header(title: String, onBack: () -> Unit, extra: @Composable () -> Unit = {}) =
    Row(Modifier.offset(24.dp, 5.dp).width(1232.dp).height(88.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) { // 88: the pills' hit area, same centre as y24 h50
        BackPill(onBack)
        T(title, 40, Modifier.weight(1f).padding(start = 8.dp), weight = 800)
        extra()
    }

// ---------------------------------------------------------------- Luci

@Composable
fun LightsScreen(lights: List<Light>, plugs: List<Light>, isOn: (Light) -> Boolean, onToggle: (Light) -> Unit, onBack: () -> Unit) {
    val c = LocalColors.current
    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.nav_lights), onBack) {
            val on = (lights + plugs).filter(isOn)
            if (on.isNotEmpty()) HeaderPill(stringResource(R.string.all_off)) { on.forEach(onToggle) }
        }
        if (lights.isEmpty() && plugs.isEmpty()) T(stringResource(R.string.no_lights), 28, Modifier.offset(48.dp, 120.dp), color = c.dim)
        LazyVerticalGrid(
            GridCells.Fixed(4), Modifier.offset(0.dp, 96.dp).width(1280.dp).height(704.dp),
            contentPadding = PaddingValues(24.dp, 8.dp, 24.dp, 24.dp),
            horizontalArrangement = Arrangement.spacedBy(16.dp), verticalArrangement = Arrangement.spacedBy(16.dp),
        ) {
            items(lights.map { it to false } + plugs.map { it to true }, key = { it.first.id }) { (l, plug) -> LightTile(l, plug, isOn(l)) { onToggle(l) } }
        }
    }
}

@Composable
private fun LightTile(l: Light, plug: Boolean, on: Boolean, onClick: () -> Unit) {
    val c = LocalColors.current
    val shape = RoundedCornerShape(22.dp)
    val status = stringResource(if (!l.available) R.string.unreachable else if (on) R.string.on else R.string.off)
    val fg = if (on) Ink else c.text
    Column(
        Modifier.fillMaxWidth().height(150.dp).clip(shape)
            .background(if (on) c.accent else Ink.copy(alpha = 0.42f)).border(1.dp, Color.White.copy(alpha = if (on) 0f else 0.18f), shape)
            .clickable(enabled = l.available, onClick = onClick).semantics { role = Role.Switch; stateDescription = status }
            .padding(horizontal = 22.dp, vertical = 18.dp),
        verticalArrangement = Arrangement.SpaceBetween,
    ) {
        Icon(if (plug) "plug" else "bulb", 36.dp, if (on) Ink else c.accent)
        T(l.name, 24, weight = 800, color = if (l.available) fg else fg.copy(alpha = 0.45f))
        T((if (plug) stringResource(R.string.plug_prefix) else "") + status, 20, weight = 500, color = fg.copy(alpha = 0.75f))
    }
}

// ---------------------------------------------------------------- Impostazioni

@Composable
fun SettingsScreen(
    profile: Profile, server: String, online: Boolean, pin: PinLock,
    onSave: (String, String) -> String?, go: (String) -> Unit, onBack: () -> Unit,
) {
    val c = LocalColors.current
    Box(Modifier.fillMaxSize()) {
        Header(stringResource(R.string.nav_settings), onBack)
        Row(Modifier.offset(24.dp, 96.dp).width(1232.dp).height(680.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(12.dp)) { // 12, not 16: the about card's two lines fit above the bottom edge
                Card {
                    Label(stringResource(R.string.profile), c.accent)
                    T(profile.logoText, 44, weight = 800, font = DmSans)
                    T(profile.name, 26)
                    T(stringResource(R.string.profile_meta, profile.id, profile.version.take(8), profile.timezone), 20, weight = 500, color = c.dim)
                }
                listOf("audio" to ("Audio e suoni" to "Volumi, suonerie, voce, non disturbare"),
                    "schermo" to ("Schermo" to "Luminosità, notte, cielo, testo"),
                    "rete" to ("Rete" to "Wi-Fi, server e servizi vocali")).forEach { (id, t) ->
                    Tile(Modifier.fillMaxWidth().height(88.dp), alpha = 0.42f, onClick = { go(id) }) {
                        Column(Modifier.align(Alignment.CenterStart).padding(horizontal = 24.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            T(t.first + "  ›", 30, weight = 800)
                            T(t.second, 20, weight = 500, color = c.dim)
                        }
                    }
                }
                Card {
                    Label(stringResource(R.string.about))
                    T(stringResource(R.string.about_line, BuildConfig.VERSION_NAME), 20, weight = 500, color = c.dim, maxLines = 3)
                }
            }
            Column(Modifier.weight(1f)) {
                var unlocked by remember { mutableStateOf(false) } // until this page is left
                var url by remember { mutableStateOf(server) }
                var tok by remember { mutableStateOf("") } // the saved token is never shown or prefilled
                var msg by remember { mutableStateOf<String?>(null) }
                Card {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        Label(stringResource(R.string.server), c.accent)
                        T(stringResource(if (server.isBlank()) R.string.not_configured else if (online) R.string.online else R.string.offline), 18, weight = 700,
                            color = if (online) c.accent2 else Color(0xFFFF8C46))
                    }
                    if (!unlocked) PinPad(pin) { unlocked = true }
                    else {
                        Field(stringResource(R.string.server_url), url, KeyboardType.Uri) { url = it }
                        Field(stringResource(R.string.device_token), tok, KeyboardType.Password, secret = true, hint = stringResource(R.string.token_keep)) { tok = it }
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                            Pill(stringResource(R.string.save), Modifier.height(56.dp)) { msg = onSave(url, tok); tok = "" }
                            msg?.let { T(it, 20, weight = 600, color = c.accent2) }
                        }
                        T(stringResource(R.string.provision_hint), 18, weight = 500, color = c.faint, maxLines = 3)
                    }
                }
            }
        }
    }
}

/** Sets the PIN on first use (twice), then asks for it. Its own keypad: 88 px keys, no soft keyboard on the kiosk. */
@Composable
private fun PinPad(pin: PinLock, onOk: () -> Unit) {
    val c = LocalColors.current
    var entry by remember { mutableStateOf("") }
    var first by remember { mutableStateOf<String?>(null) } // creating: the first entry, waiting for the repeat
    var msg by remember { mutableStateOf<Int?>(null) }
    val creating = !pin.isSet
    fun submit() {
        val e = entry; entry = ""
        when {
            !PinLock.valid(e) -> msg = R.string.pin_digits
            creating && first == null -> { first = e; msg = null }
            creating -> if (e == first) { pin.set(e); onOk() } else { first = null; msg = R.string.pin_mismatch }
            pin.waitMs() > 0 -> msg = R.string.pin_wait
            pin.check(e) -> onOk()
            else -> msg = if (pin.waitMs() > 0) R.string.pin_wait else R.string.pin_wrong
        }
    }
    T(stringResource(when { !creating -> R.string.pin_enter; first == null -> R.string.pin_new; else -> R.string.pin_repeat }), 26, weight = 700)
    Row(Modifier.height(36.dp), horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
        repeat(6) { i -> Box(Modifier.size(22.dp).clip(RoundedCornerShape(11.dp)).background(if (i < entry.length) c.accent else Color.White.copy(alpha = if (i < 4) 0.22f else 0.1f))) }
    }
    T(msg?.let { stringResource(it) } ?: stringResource(R.string.pin_why), 20, weight = 600, color = if (msg != null) Color(0xFFFFB27A) else c.dim, maxLines = 2)
    listOf("123", "456", "789", "⌫0✓").forEach { row ->
        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            row.forEach { k ->
                val desc = when (k) { '⌫' -> "Cancella"; '✓' -> "Conferma"; else -> k.toString() }
                Tile(Modifier.weight(1f).height(76.dp), alpha = if (k == '✓') 0.9f else 0.5f, desc = desc, onClick = {
                    when (k) { '⌫' -> entry = entry.dropLast(1); '✓' -> submit(); else -> if (entry.length < 6) { entry += k; msg = null } }
                }) {
                    if (k == '✓') Box(Modifier.fillMaxSize().background(c.accent))
                    T(k.toString(), 34, Modifier.align(Alignment.Center), weight = 800, font = DmSans, color = if (k == '✓') Ink else c.text)
                }
            }
        }
    }
}

@Composable
private fun Card(content: @Composable () -> Unit) = Tile(Modifier.fillMaxWidth(), alpha = 0.42f) {
    Column(Modifier.padding(24.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) { content() }
}

@Composable
private fun Field(label: String, value: String, type: KeyboardType, secret: Boolean = false, hint: String? = null, onChange: (String) -> Unit) {
    val c = LocalColors.current
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        T(label, 18, weight = 700, color = c.faint)
        BasicTextField(
            value, onChange, singleLine = true,
            textStyle = TextStyle(color = c.text, fontSize = 24.sp, fontFamily = Manrope),
            cursorBrush = SolidColor(c.accent),
            keyboardOptions = KeyboardOptions(keyboardType = type, autoCorrectEnabled = false),
            visualTransformation = if (secret) PasswordVisualTransformation() else VisualTransformation.None,
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Ink.copy(alpha = 0.5f))
                .border(1.dp, Color.White.copy(alpha = 0.2f), RoundedCornerShape(14.dp)).padding(horizontal = 18.dp, vertical = 14.dp),
            decorationBox = { inner -> Box { if (value.isEmpty() && hint != null) T(hint, 22, weight = 500, color = c.faint); inner() } },
        )
    }
}

// ---------------------------------------------------------------- placeholders

@Composable
fun Placeholder(title: String, icon: String, onBack: () -> Unit) = Box(Modifier.fillMaxSize()) {
    Header(title, onBack)
    StateCard(icon, stringResource(R.string.coming_soon), stringResource(R.string.coming_soon_sub), Modifier.align(Alignment.Center))
}

// ---------------------------------------------------------------- timers

private val PRESETS = listOf(1, 3, 5, 10, 15, 20, 30, 45, 60)

@Composable
fun TimerSheet(now: Long, timers: List<Timer>, onStart: (Long, String) -> Unit, onCancel: (String) -> Unit, onClose: () -> Unit) {
    val c = LocalColors.current
    var label by remember { mutableStateOf("") }
    Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 0.55f)).clickable(remember { MutableInteractionSource() }, null, onClick = onClose)) {
        Tile(Modifier.align(Alignment.Center).width(1120.dp).height(600.dp).clickable(remember { MutableInteractionSource() }, null) {}, alpha = 0.88f) {
            Row(Modifier.padding(28.dp).fillMaxSize(), horizontalArrangement = Arrangement.spacedBy(28.dp)) {
                Column(Modifier.weight(1.2f), verticalArrangement = Arrangement.spacedBy(16.dp)) {
                    Label(stringResource(R.string.new_timer), c.accent)
                    Field(stringResource(R.string.timer_label), label, KeyboardType.Text) { label = it }
                    PRESETS.chunked(3).forEach { row ->
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                            row.forEach { m ->
                                Tile(Modifier.weight(1f).height(82.dp), alpha = 0.5f, onClick = { onStart(m * 60_000L, label); label = "" }) {
                                    T(stringResource(R.string.minutes, m), 30, Modifier.align(Alignment.Center), weight = 800, font = DmSans)
                                }
                            }
                        }
                    }
                }
                Column(Modifier.weight(1f).fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Label(stringResource(R.string.active_timers), c.faint)
                        Box(Modifier.weight(1f))
                        Pill(stringResource(R.string.close), Modifier.height(50.dp), onClose)
                    }
                    if (timers.isEmpty()) T(stringResource(R.string.no_timer_active), 24, weight = 500, color = c.dim)
                    LazyColumn(verticalArrangement = Arrangement.spacedBy(14.dp)) { // 14: the 88 px hit areas of the stacked Annulla pills (rows ~74 + 10 touched for ~1 px)
                        items(timers, key = { it.id }) { t ->
                            Row(
                                Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp)).background(Ink.copy(alpha = 0.5f)).padding(horizontal = 20.dp, vertical = 12.dp),
                                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp),
                            ) {
                                Column(Modifier.weight(1f)) {
                                    T(t.label.ifEmpty { stringResource(R.string.timer_default) }, 22, weight = 600, color = c.dim)
                                    T(fmtTimer(t.leftMs(now)), 40, weight = 700, font = DmSans, tight = true)
                                }
                                Pill(stringResource(R.string.cancel), Modifier.height(50.dp)) { onCancel(t.id) }
                            }
                        }
                    }
                }
            }
        }
    }
}

/** Full-screen ring for a timer or an alarm; an alarm also offers snooze. */
@Composable
fun RingOverlay(label: String, icon: String, onStop: () -> Unit, onSnooze: (() -> Unit)? = null, snoozeMin: Int = 9) {
    val c = LocalColors.current
    Column(
        Modifier.fillMaxSize().background(c.accent).clickable(remember { MutableInteractionSource() }, null, onClick = onStop).padding(64.dp),
        verticalArrangement = Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Icon(icon, 120.dp, Ink, stroke = 1.8f)
        T(stringResource(R.string.ringing, label.uppercase()), 32, weight = 800, color = Ink, spacing = 0.14f)
        T(stringResource(R.string.stop), 168, weight = 700, font = DmSans, color = Ink, tight = true)
        T(stringResource(R.string.tap_to_stop), 32, weight = 600, color = Ink.copy(alpha = 0.75f))
        if (onSnooze != null) Box(
            Modifier.padding(top = 32.dp).height(84.dp).clip(RoundedCornerShape(42.dp)).background(Ink)
                .clickable(remember { MutableInteractionSource() }, null, onClick = onSnooze).padding(horizontal = 48.dp),
        ) { T("Posponi $snoozeMin min", 34, Modifier.align(Alignment.Center), weight = 800, color = c.accent) }
    }
}

/** Night: only a large, dim clock (and the soonest [timer], still counting); a tap brings the Home back. */
@Composable
fun NightClock(now: Long, zone: java.time.ZoneId, timer: Timer? = null, onTap: () -> Unit) {
    val c = LocalColors.current
    val t = java.time.Instant.ofEpochMilli(now).atZone(zone)
    Box(Modifier.fillMaxSize().clickable(remember { MutableInteractionSource() }, null, onClick = onTap)) {
        Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
            T("%02d:%02d".format(t.hour, t.minute), 300, weight = 700, font = DmSans, color = c.text.copy(alpha = 0.55f), spacing = -0.03f, tight = true)
            T(java.time.format.DateTimeFormatter.ofPattern("EEEE d MMMM", java.util.Locale.ITALIAN).format(t), 34, Modifier.padding(top = 24.dp), weight = 600, color = c.text.copy(alpha = 0.4f))
            if (timer != null) T(timer.label.ifEmpty { stringResource(R.string.timer_default) } + " · " + fmtTimer(timer.leftMs(now)), 44, Modifier.padding(top = 28.dp),
                weight = 700, font = DmSans, color = c.accent.copy(alpha = 0.6f))
        }
    }
}
