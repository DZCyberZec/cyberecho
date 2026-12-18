package it.cyberzec.cybertick.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import it.cyberzec.cybertick.BuildConfig
import it.cyberzec.cybertick.NetInfo
import it.cyberzec.cybertick.Profile
import it.cyberzec.cybertick.RING_SOUNDS
import it.cyberzec.cybertick.Settings
import it.cyberzec.cybertick.minuteOf
import com.cybertick.voice.audio.Earcons
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import kotlin.math.roundToInt

// ---------------------------------------------------------------- shared controls (64+ px touch targets)

@Composable
fun Page(title: String, onBack: () -> Unit, extra: @Composable () -> Unit = {}, left: @Composable ColumnScope.() -> Unit, right: @Composable ColumnScope.() -> Unit) =
    Box(Modifier.fillMaxSize()) {
        Row(Modifier.offset(24.dp, 5.dp).width(1232.dp).height(88.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) { // as Header
            HeaderPill("‹ Impostazioni", onClick = onBack)
            T(title, 40, Modifier.weight(1f).padding(start = 8.dp), weight = 800)
            extra()
        }
        Row(Modifier.offset(24.dp, 96.dp).width(1232.dp).height(690.dp), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(16.dp), content = left)
            Column(Modifier.weight(1f).verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(16.dp), content = right)
        }
    }

@Composable
fun Section(title: String, content: @Composable ColumnScope.() -> Unit) = Tile(Modifier.fillMaxWidth(), alpha = 0.42f) {
    Column(Modifier.padding(24.dp), verticalArrangement = Arrangement.spacedBy(24.dp)) { // 24: the 88 px hit areas of stacked controls (Hit88) do not overlap
        Label(title, LocalColors.current.accent)
        content()
    }
}

@Composable
fun Hint(text: String) = T(text, 18, weight = 500, color = LocalColors.current.faint, maxLines = 4)

/** 0..[max] with a draggable track and −/+ steps. */
@Composable
fun Slider(label: String, value: Int, max: Int = 30, min: Int = 0, suffix: String = "", onChange: (Int) -> Unit) {
    val c = LocalColors.current
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            T(label, 24, Modifier.weight(1f), weight = 700)
            T("$value$suffix", 26, weight = 700, font = DmSans, color = c.accent)
        }
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Round("−") { onChange((value - 1).coerceAtLeast(min)) }
            val pick = { x: Float, w: Int -> onChange((min + (x / w).coerceIn(0f, 1f) * (max - min)).roundToInt()) }
            Canvas(
                Modifier.weight(1f).height(56.dp)
                    .pointerInput(min, max) { detectTapGestures { pick(it.x, size.width) } }
                    .pointerInput(min, max) { detectHorizontalDragGestures { ch, _ -> pick(ch.position.x, size.width) } }
                    .semantics { role = Role.Button; stateDescription = "$value" },
            ) {
                val f = (value - min).toFloat() / (max - min).coerceAtLeast(1)
                val y = size.height / 2; val h = 12.dp.toPx()
                drawRoundRect(Color.White.copy(alpha = 0.18f), Offset(0f, y - h / 2), Size(size.width, h), CornerRadius(h / 2))
                drawRoundRect(c.accent, Offset(0f, y - h / 2), Size(size.width * f, h), CornerRadius(h / 2))
                drawCircle(c.text, 16.dp.toPx(), Offset(size.width * f, y))
            }
            Round("+") { onChange((value + 1).coerceAtMost(max)) }
        }
    }
}

@Composable
private fun Round(s: String, onClick: () -> Unit) = Hit88(onClick) {
    Tile(Modifier.size(64.dp), alpha = 0.45f, radius = 32) { T(s, 34, Modifier.align(Alignment.Center), weight = 700) }
}

@Composable
fun Toggle(label: String, on: Boolean, onChange: (Boolean) -> Unit) {
    val c = LocalColors.current
    Hit88({ onChange(!on) }, Modifier.fillMaxWidth().semantics { stateDescription = if (on) "attivo" else "spento" }, Role.Switch) { Row(
        Modifier.fillMaxWidth().height(64.dp).clip(RoundedCornerShape(18.dp)),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        T(label, 24, Modifier.weight(1f), weight = 700, maxLines = 2)
        Box(Modifier.width(88.dp).height(48.dp).clip(RoundedCornerShape(24.dp)).background(if (on) c.accent else Color.White.copy(alpha = 0.18f))) {
            Box(Modifier.padding(6.dp).size(36.dp).align(if (on) Alignment.CenterEnd else Alignment.CenterStart).clip(CircleShape).background(if (on) Ink else c.text))
        }
    } }
}

/** One of a few; the chosen one is filled. */
@Composable
fun <T> Choices(options: List<Pair<T, String>>, selected: T, onSelect: (T) -> Unit) {
    val c = LocalColors.current
    options.chunked(4).forEach { row ->
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            row.forEach { (v, label) ->
                val on = v == selected
                Hit88({ onSelect(v) }, Modifier.weight(1f).semantics { stateDescription = if (on) "scelto" else "" }, Role.RadioButton) { Box(
                    Modifier.fillMaxWidth().height(60.dp).clip(RoundedCornerShape(16.dp))
                        .background(if (on) c.accent else Ink.copy(alpha = 0.45f)),
                ) { T(label, 21, Modifier.align(Alignment.Center), weight = 700, color = if (on) Ink else c.text) } }
            }
            repeat(4 - row.size) { Box(Modifier.weight(1f)) }
        }
    }
}

/** "HH:MM" in 15-minute steps. */
@Composable
fun TimeStep(label: String, hhmm: String, onChange: (String) -> Unit) {
    val m = minuteOf(hhmm) ?: 0
    val step = { d: Int -> val x = Math.floorMod(m + d, 1440); onChange("%02d:%02d".format(x / 60, x % 60)) }
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        T(label, 24, Modifier.weight(1f), weight = 700)
        Round("−") { step(-15) }
        T(hhmm, 34, Modifier.width(120.dp), weight = 700, font = DmSans, align = TextAlign.Center)
        Round("+") { step(15) }
    }
}

// ---------------------------------------------------------------- Audio e suoni

class AudioActions(
    val update: ((Settings) -> Settings) -> Unit,
    val previewRing: (String) -> Unit,
    val previewEarcon: (Int) -> Unit,
    val sayTest: () -> String?,
)

@Composable
fun AudioScreen(s: Settings, profile: Profile, voiceOn: Boolean, voiceMsg: String?, a: AudioActions, onBack: () -> Unit) {
    val u = a.update
    val sounds = RING_SOUNDS.map { (id, v) -> id to v.second }
    Page("Audio e suoni", onBack, left = {
        Section("VOLUMI") {
            Slider("Voce e risposte", s.volVoice) { v -> u { it.copy(volVoice = v) } }
            Slider("Sveglie e timer", s.volAlarm) { v -> u { it.copy(volAlarm = v) } }
            Slider("Musica e media", s.volMedia) { v -> u { it.copy(volMedia = v) } }
            Slider("Suoni di sistema", s.volSystem) { v -> u { it.copy(volSystem = v) } }
            Hint("Da 0 a 30, come \"Alexa, volume 12\". La voce usa il volume multimediale di Android; \"Musica e media\" vale per la musica in arrivo.")
        }
        Section("ASSISTENTE VOCALE") {
            Toggle("Suono di attivazione dopo \"Alexa\"", s.earcon) { v -> u { it.copy(earcon = v) } }
            if (s.earcon) {
                Choices(Earcons.NAMES.mapIndexed { i, n -> i to n }, s.earconStyle) { v -> u { it.copy(earconStyle = v) }; a.previewEarcon(v) }
            }
            val th = s.wakeThreshold.takeIf { it > 0f } ?: profile.voice?.wakeThreshold ?: 0.93f
            Slider("Sensibilità \"Alexa\"", ((0.97f - th) * 100).roundToInt().coerceIn(0, 12), max = 12, suffix = " / 12") { v -> u { it.copy(wakeThreshold = 0.97f - v / 100f) } }
            Hint("A destra risponde anche da lontano o a voce bassa, ma può attivarsi da solo con la TV. A sinistra serve dirlo più chiaro. Soglia ${"%.2f".format(th)} (0,85–0,97).")
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                Column(Modifier.weight(1f)) {
                    T("Voce: Diego", 24, weight = 700)
                    Hint("it_IT-diego; se Microsoft non risponde il server usa Paola (Piper) da solo.")
                }
                Pill("Prova voce", Modifier.height(60.dp)) { a.sayTest() }
            }
            if (!voiceOn) Hint("Assistente non attivo: serve il profilo voce del server e il permesso del microfono.")
            voiceMsg?.let { T(it, 20, weight = 600, color = LocalColors.current.accent2, maxLines = 2) }
        }
    }, right = {
        Section("SVEGLIE E TIMER") {
            Row(verticalAlignment = Alignment.CenterVertically) { T("Suoneria sveglie", 24, Modifier.weight(1f), weight = 700); Pill("Prova", Modifier.height(54.dp)) { a.previewRing(s.alarmSound) } }
            Choices(sounds, s.alarmSound) { v -> u { it.copy(alarmSound = v) }; a.previewRing(v) }
            Row(verticalAlignment = Alignment.CenterVertically) { T("Suoneria timer", 24, Modifier.weight(1f), weight = 700); Pill("Prova", Modifier.height(54.dp)) { a.previewRing(s.timerSound) } }
            Choices(sounds, s.timerSound) { v -> u { it.copy(timerSound = v) }; a.previewRing(v) }
            Toggle("Aumenta gradualmente (30 s)", s.ringRamp) { v -> u { it.copy(ringRamp = v) } }
            T("Smetti di suonare dopo", 24, weight = 700)
            Choices(listOf(1 to "1 min", 5 to "5 min", 10 to "10 min"), s.ringMinutes) { v -> u { it.copy(ringMinutes = v) } }
            T("Posponi sveglia di", 24, weight = 700)
            Choices(listOf(5 to "5 min", 9 to "9 min", 10 to "10 min", 15 to "15 min"), s.snoozeMinutes) { v -> u { it.copy(snoozeMinutes = v) } }
        }
        Section("NON DISTURBARE") {
            Toggle("Ore silenziose", s.quiet) { v -> u { it.copy(quiet = v) } }
            TimeStep("Dalle", s.quietStart) { v -> u { it.copy(quietStart = v) } }
            TimeStep("Alle", s.quietEnd) { v -> u { it.copy(quietEnd = v) } }
            Hint("In queste ore niente suono di attivazione né suoni di sistema, e la voce risponde più piano. Sveglie e timer suonano comunque.")
        }
    })
}

// ---------------------------------------------------------------- Schermo

@Composable
fun DisplayScreen(s: Settings, profile: Profile, hasLightSensor: Boolean, update: ((Settings) -> Settings) -> Unit, onTryNight: () -> Unit, onBack: () -> Unit) {
    val u = update
    val c = LocalColors.current
    Page("Schermo", onBack, left = {
        Section("LUMINOSITÀ") {
            Toggle("Automatica", s.brightnessAuto) { v -> u { it.copy(brightnessAuto = v) } }
            Hint(if (hasLightSensor) "Segue il sensore di luce ambiente." else "Nessun sensore di luce: segue l'ora del giorno (più chiara di giorno, tenue la sera).")
            if (!s.brightnessAuto) Slider("Livello", (s.brightness * 100).roundToInt(), max = 100, min = 5, suffix = "%") { v -> u { it.copy(brightness = v / 100f) } }
        }
        Section("TESTO") {
            Choices(listOf(false to "Normale", true to "Grande"), s.largeText) { v -> u { it.copy(largeText = v) } }
            Hint("Grande: più leggibile da 2–3 metri. L'orologio è sempre a 24 ore.")
        }
        Section("CIELO ANIMATO") {
            Toggle("Animazione", s.skyAnim) { v -> u { it.copy(skyAnim = v) } }
            if (s.skyAnim) Choices(listOf(0 to "Leggera", 1 to "Media", 2 to "Piena"), s.skyLevel) { v -> u { it.copy(skyLevel = v) } }
            Hint("Leggera: 10 fotogrammi al secondo e nuvole più tenui, per i dispositivi lenti. Spenta: il cielo resta fermo.")
        }
        Section("TEMA") {
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                listOf(c.accent, c.accent2, c.bg).forEach { Box(Modifier.size(48.dp).clip(CircleShape).background(it)) }
                Hint("Colori dal profilo \"${profile.id}\": si cambiano sul server.")
            }
        }
    }, right = {
        Section("NOTTE") {
            Toggle("Modalità notte", s.night) { v -> u { it.copy(night = v) } }
            TimeStep("Dalle", s.nightStart) { v -> u { it.copy(nightStart = v) } }
            TimeStep("Alle", s.nightEnd) { v -> u { it.copy(nightEnd = v) } }
            Toggle("Spegni lo schermo di notte", s.nightScreenOff) { v -> u { it.copy(nightScreenOff = v) } }
            Hint("Di notte la Home mostra solo un grande orologio tenue e il cielo rallenta. Un tocco riaccende tutto per un minuto.")
            Pill("Prova notte", Modifier.height(60.dp), onTryNight)
        }
        Section("RITORNO ALLA HOME") {
            T("Dalle altre pagine dopo", 24, weight = 700)
            Choices(listOf(1 to "1 min", 2 to "2 min", 5 to "5 min", 10 to "10 min"), s.idleMinutes) { v -> u { it.copy(idleMinutes = v) } }
        }
    })
}

// ---------------------------------------------------------------- Rete

@Composable
fun NetworkScreen(
    n: NetInfo?, lastSync: Long, zone: ZoneId, uptimeMs: Long, message: String?,
    onRefresh: () -> Unit, onWifiSettings: () -> Unit, onReconnect: () -> Unit, onBack: () -> Unit,
) {
    val c = LocalColors.current
    fun ms(v: Long?) = v?.let { "$it ms" } ?: "non raggiungibile"
    Page("Rete", onBack, extra = { HeaderPill("Aggiorna", onClick = onRefresh) }, left = {
        Section("WI-FI") {
            InfoRow("Rete", n?.ssid ?: if (n == null) "…" else "nascosto")
            InfoRow("Segnale", n?.rssi?.let { "$it dBm" } ?: "—", bars = n?.bars)
            InfoRow("Banda", n?.band ?: "—")
            InfoRow("Velocità", n?.linkMbps?.let { "$it Mbit/s" } ?: "—")
            InfoRow("Indirizzo IP", n?.ip ?: "—")
            InfoRow("Gateway", n?.gateway ?: "—")
            InfoRow("DNS", n?.dns ?: "—")
            n?.tailscale?.let { InfoRow("Tailscale", it) }
            InfoRow("MAC", n?.mac ?: "nascosto da Android")
        }
        Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Pill("Impostazioni Wi-Fi di Android", Modifier.height(64.dp), onWifiSettings)
            Pill("Riconnetti", Modifier.height(64.dp), onReconnect)
        }
        message?.let { T(it, 20, weight = 600, color = c.accent2, maxLines = 2) }
    }, right = {
        Section("RAGGIUNGIBILITÀ") {
            InfoRow("Internet", if (n == null) "…" else if (n.internet) "sì" else "no", ok = n?.internet)
            InfoRow("Server", if (n == null) "…" else ms(n.serverMs), ok = n?.serverMs != null)
            InfoRow("Riconoscimento (STT)", if (n == null) "…" else ms(n.sttMs), ok = n?.sttMs != null)
            InfoRow("Sintesi (TTS)", if (n == null) "…" else ms(n.ttsMs), ok = n?.ttsMs != null)
            InfoRow("Assistente (bridge)", if (n == null) "…" else ms(n.bridgeMs), ok = n?.bridgeMs != null)
            Hint("Server: tempo di GET /api/v1/state. Voce: tempo di connessione TCP alle porte.")
        }
        Section("DISPOSITIVO") {
            InfoRow("Ultima sincronizzazione", if (lastSync == 0L) "mai" else DateTimeFormatter.ofPattern("HH:mm:ss").format(Instant.ofEpochMilli(lastSync).atZone(zone)))
            InfoRow("Versione app", BuildConfig.VERSION_NAME)
            val m = uptimeMs / 60_000
            InfoRow("Acceso da", if (m >= 1440) "${m / 1440} g ${m % 1440 / 60} h" else "${m / 60} h ${m % 60} min")
        }
    })
}

@Composable
private fun InfoRow(label: String, value: String, ok: Boolean? = null, bars: Int? = null) {
    val c = LocalColors.current
    Row(Modifier.fillMaxWidth().height(44.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        T(label, 22, Modifier.weight(1f), weight = 600, color = c.dim)
        if (bars != null) Canvas(Modifier.size(34.dp, 26.dp)) {
            for (i in 0 until 4) {
                val h = size.height * (i + 1) / 4
                drawRoundRect(if (i < bars) c.accent else Color.White.copy(alpha = 0.2f), Offset(i * size.width / 4, size.height - h), Size(size.width / 4 - 4, h), CornerRadius(2f))
            }
        }
        T(value, 26, weight = 700, color = when (ok) { true -> c.accent2; false -> Color(0xFFFF8C46); null -> c.text }, align = TextAlign.End)
    }
}
