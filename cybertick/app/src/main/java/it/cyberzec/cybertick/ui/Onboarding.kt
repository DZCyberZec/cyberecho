package it.cyberzec.cybertick.ui

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import it.cyberzec.cybertick.Api
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.R
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.IOException
import java.io.InterruptedIOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.UnknownHostException

/** Stays true from the first step to "Fine", although saving the server already makes the hub configured. */
object OnboardingFlow { var active by mutableStateOf(false) }

/** Why "Collega" failed, as Italian text resource; null = connected. */
internal fun connectError(e: Throwable?): Int? = when {
    e == null -> null
    e is IllegalArgumentException -> R.string.onb_bad_url
    e.message?.startsWith("HTTP 401") == true || e.message?.startsWith("HTTP 403") == true -> R.string.onb_bad_token
    e is InterruptedIOException || e is ConnectException || e is UnknownHostException || e is NoRouteToHostException -> R.string.onb_unreachable
    e is IOException && e.message?.startsWith("HTTP ") == true -> R.string.onb_server_error
    else -> R.string.onb_unreachable
}

/** PAGES-SPEC §8 onboarding, shown by Home while `!hub.configured` (the ADB Provision intent configures and skips it). */
@Composable
fun Onboarding(app: App) {
    val c = LocalColors.current
    LaunchedEffect(Unit) { OnboardingFlow.active = true }
    val configured by app.hub.isConfigured.collectAsState()
    var mine by remember { mutableStateOf(false) } // saved by step 2 here: stay for the microphone step
    LaunchedEffect(configured) { if (configured && !mine) OnboardingFlow.active = false } // configured from outside (adb .Provision): close
    var step by remember { mutableStateOf(0) }
    var url by remember { mutableStateOf(DEFAULT_SERVER) }
    var tok by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    var err by remember { mutableStateOf<Int?>(null) }
    var errCode by remember { mutableStateOf("") }
    var name by remember { mutableStateOf<String?>(null) }
    var mic by remember { mutableStateOf(app.voice.granted) }
    val scope = rememberCoroutineScope()
    val askMic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) { mic = it; app.voice.sync() }

    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
        Tile(Modifier.width(880.dp), alpha = 0.55f) {
            Column(Modifier.padding(horizontal = 56.dp, vertical = 44.dp), verticalArrangement = Arrangement.spacedBy(20.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    repeat(3) { i -> Box(Modifier.size(12.dp).clip(CircleShape).background(if (i <= step) c.accent else Color.White.copy(alpha = 0.25f))) }
                }
                when (step) {
                    0 -> {
                        Label(stringResource(R.string.onb_step, 1), c.accent)
                        T(stringResource(R.string.onb_welcome), 48, weight = 800)
                        T(stringResource(R.string.onb_welcome_sub), 28, weight = 500, color = c.dim, maxLines = 3)
                        PrimaryButton(stringResource(R.string.onb_start)) { step = 1 }
                    }
                    1 -> {
                        Label(stringResource(R.string.onb_step, 2), c.accent)
                        T(stringResource(R.string.onb_server_title), 40, weight = 800)
                        OnbField(stringResource(R.string.server_url), url, KeyboardType.Uri) { url = it; name = null; err = null }
                        val connect = {
                            if (!busy) {
                                busy = true; err = null
                                scope.launch {
                                    val r = withContext(Dispatchers.IO) { runCatching { Api(url.trim(), tok.trim()).profile() } }
                                    busy = false
                                    err = connectError(r.exceptionOrNull())
                                    errCode = r.exceptionOrNull()?.message?.substringAfter("HTTP ")?.substringBefore(' ').orEmpty()
                                    r.getOrNull()?.let { p -> mine = true; runCatching { app.hub.saveServer(url, tok) }.onSuccess { name = p.name }.onFailure { err = R.string.onb_bad_url } }
                                }
                            }
                        }
                        OnbField(stringResource(R.string.device_token), tok, KeyboardType.Password, secret = true, onDone = connect) { tok = it; name = null; err = null }
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(20.dp)) {
                            if (name == null) PrimaryButton(stringResource(if (busy) R.string.onb_connecting else R.string.onb_connect), onClick = connect)
                            else PrimaryButton(stringResource(R.string.onb_next)) { step = 2 }
                            when {
                                name != null -> T(stringResource(R.string.onb_connected, name!!), 26, weight = 700, color = c.accent2, maxLines = 2)
                                err != null -> T(stringResource(err!!, errCode), 26, weight = 700, color = Orange, maxLines = 2)
                            }
                        }
                    }
                    else -> {
                        Label(stringResource(R.string.onb_step, 3), c.accent)
                        T(stringResource(R.string.onb_mic_title), 40, weight = 800)
                        T(stringResource(if (mic) R.string.onb_mic_on else R.string.onb_mic_sub), 26, weight = 500, color = if (mic) c.accent2 else c.dim, maxLines = 3)
                        Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                            if (!mic) PrimaryButton(stringResource(R.string.onb_mic_allow)) { askMic.launch(Manifest.permission.RECORD_AUDIO) }
                            Pill(stringResource(if (mic) R.string.onb_done else R.string.onb_skip), Modifier.padding(8.dp).size(220.dp, 72.dp)) { OnboardingFlow.active = false }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun OnbField(label: String, value: String, type: KeyboardType, secret: Boolean = false, onDone: (() -> Unit)? = null, onChange: (String) -> Unit) {
    val keyboard = LocalSoftwareKeyboardController.current
    val c = LocalColors.current
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        T(label, 20, weight = 700, color = c.faint)
        BasicTextField(
            value, onChange, singleLine = true,
            textStyle = TextStyle(color = c.text, fontSize = 30.sp, fontFamily = Manrope),
            cursorBrush = SolidColor(c.accent),
            keyboardOptions = KeyboardOptions(keyboardType = type, autoCorrectEnabled = false, imeAction = if (onDone != null) ImeAction.Done else ImeAction.Next),
            keyboardActions = KeyboardActions(onDone = { keyboard?.hide(); onDone?.invoke() }), // the keyboard covers "Collega": Done connects
            visualTransformation = if (secret) PasswordVisualTransformation() else VisualTransformation.None,
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(Ink.copy(alpha = 0.5f))
                .border(1.dp, Color.White.copy(alpha = 0.2f), RoundedCornerShape(16.dp)).padding(horizontal = 20.dp, vertical = 18.dp),
        )
    }
}

const val DEFAULT_SERVER = "http://192.168.1.70:8099"

