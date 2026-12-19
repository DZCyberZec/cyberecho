package com.cybertick.voice

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.IBinder
import android.os.SystemClock
import android.util.Log
import com.cybertick.voice.audio.Mic
import com.cybertick.voice.audio.Speaker
import com.cybertick.voice.audio.WebRtcApm
import com.cybertick.voice.llm.Assistant
import com.cybertick.voice.llm.BridgeException
import com.cybertick.voice.llm.Clauses
import com.cybertick.voice.vad.Endpointer
import com.cybertick.voice.vad.SileroVad
import com.cybertick.voice.vad.Utterance
import com.cybertick.voice.wake.MicroWakeWord
import com.cybertick.voice.wyoming.EarlyStt
import com.cybertick.voice.wyoming.Pcm
import com.cybertick.voice.wyoming.SttStream
import com.cybertick.voice.wyoming.TtsStream
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Deferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlin.coroutines.coroutineContext
import java.util.concurrent.atomic.AtomicInteger

/**
 * "Alexa" → question → answer, hands-free:
 * wake word (microWakeWord, on device) → earcon → VAD-endpointed question streamed to Wyoming STT
 * → bridge chat completions with the device tools → Wyoming TTS streamed to the speaker. Saying
 * the wake word while it speaks stops the answer and listens again.
 *
 * Needs RECORD_AUDIO granted before [start]; runs a microphone foreground service while started.
 * The bridge URL is plain http: the app must allow cleartext traffic to it.
 */
class VoicePipeline(context: Context, private val config: VoiceConfig, private val tools: DeviceTools) {
    private val app = context.applicationContext
    @Volatile private var toolRuns = 0 // device tools run so far: an empty answer after none is the bridge's "noise" (§12bd)
    private val assistant = Assistant(config.llmUrl, config.llmKey, object : DeviceTools by tools {
        override suspend fun run(name: String, arguments: String): String {
            toolRuns++
            // only what rang when this turn opened, never what began since
            if (name == "stop") {
                val turn = coroutineContext[TurnRing]
                kotlinx.coroutines.withContext(Dispatchers.Main.immediate) {
                    stopResult(turn != null && toolStop(turn.text, turn.called, turn.stop), ringing)
                }?.let { return it }
            }
            return tools.run(name, arguments)
        }
    }, config.place, config.searchUrl)

    private val _state = MutableStateFlow<VoiceState>(VoiceState.Idle)
    /** Idle, Listening, Thinking, Speaking or Error, for the UI. */
    val state: StateFlow<VoiceState> = _state.asStateFlow()

    private val _lastTranscript = MutableStateFlow("")
    /** What the last question was heard as. */
    val lastTranscript: StateFlow<String> = _lastTranscript.asStateFlow()

    private val _lastReply = MutableStateFlow("")
    /** The last answer spoken. */
    val lastReply: StateFlow<String> = _lastReply.asStateFlow()

    /** TTS playback gain 0..1 on top of the music stream volume (the app's "Voce" and quiet hours). */
    @Volatile var speechGain = 1f
    /** The wake earcon (24 kHz mono, see [com.cybertick.voice.audio.Earcons]); null plays none. */
    @Volatile var earcon: ShortArray? = com.cybertick.voice.audio.Earcons.make(0)
    /** TTS voice name; the server may ignore it. */
    @Volatile var voice = config.voice
    /** microWakeWord threshold, 0.85 (sensitive) .. 0.97 (strict); applies at once. A second detector hears the raw mic +12 dB while the Echo is quiet (§12aq). */
    var wakeThreshold = config.wakeThreshold
        set(v) { field = v; applyThresholds() }
    /**
     * An alarm or timer rings on the device (set by the app): the mic is flooded by the ring, which the APM does not cancel,
     * so the wake word is easier ([ringThreshold]) and the second stage is skipped ([ringVerdict]). A false wake here only opens
     * the listening, which ducks the ring: no harm. The thresholds are restored exactly when it ends.
     */
    @Volatile var ringing = false
        set(v) { if (field != v) { field = v; applyThresholds() } }

    /** Main-thread action that stops what rings now, or only its timers or its alarm, bound by the host to those; null when nothing rings. */
    @Volatile var stopCurrentTimer: ((StopTarget) -> Boolean)? = null

    /** Why the ring must be mute now, null when it may sound ([ringMute]). */
    val ringMute get() = ringMute(_state.value, notAStop)
    @Volatile private var notAStop = false // this turn's words are known, and they do not stop the ring

    private fun applyThresholds() {
        val r = ringing
        wake?.threshold = ringThreshold(wakeThreshold, r); wakeRaw?.threshold = ringThreshold(wakeThreshold, r)
        home?.let { it.threshold = ringThreshold(it.base, r) }
    }

    private val _level = MutableStateFlow(0f)
    /** 0..1 loudness ~33 times a second: the microphone while listening, the answer while speaking, else 0. */
    val level: StateFlow<Float> = _level.asStateFlow()
    private var micFrames = 0

    private val _route = MutableStateFlow(Route.None)
    /** Who answers this turn (local, ChatGPT, a web search), live while it thinks and talks; [Route.None] from each new turn's start. */
    val route: StateFlow<Route> = _route.asStateFlow()

    private val _lastLatencyMs = MutableStateFlow(0L)
    /** Last turn's end of the question (VAD endpoint) to first answer audio, ms. */
    val lastLatencyMs: StateFlow<Long> = _lastLatencyMs.asStateFlow()

    @Volatile private var injecting = false
    @Volatile private var cutId = 0 // the last turn a tap, the wake word or a new turn cut short: its check line says nothing
    private var scope: CoroutineScope? = null
    private var mic: Mic? = null
    private var apm: WebRtcApm? = null
    private var wake: MicroWakeWord? = null
    private var vad: SileroVad? = null
    private val rawWake = com.cybertick.voice.audio.RawWake(boost = Math.pow(10.0, config.rawGainDb / 20.0).toFloat(), size = Mic.FRAME)
    private var floorDb: Int? = null // the raw floor of the last minute, for the wake log
    private var wakeRaw: MicroWakeWord? = null
    private var home: com.cybertick.voice.wake.HomeShadow? = null // §12bg: the home model, in the shadow or (§12bi) the one that wakes
    @Volatile private var homeMain = false // §12bi: `wake_model: "home"` and the model loaded
    @Volatile private var wasQuiet = true
    // §12be: near misses from here on (0.45 before) go to the second stage; the log starts 0.05 under it
    private val wake2Min = config.wake2Min
    private val nearMiss = minOf(0.4f, wake2Min - 0.05f)
    private var nearApm = 0f // highest means of the near miss under way, 0 when none
    private var nearRaw = 0f
    private var nearPeakDb = 0f
    private var nearAt = 0L // frame of the near miss's highest mean
    private var nearApmLast = 0f // the means of the near miss that just ended, for its log line
    private var nearRawLast = 0f
    private var frameNo = 0L
    // §12ar second stage: the last 2.5 s as recorded (the clip for cyberhub), the last APM frames (the question's start)
    private val wake2Url = config.llmUrl.takeIf { it.startsWith("http") }?.let { java.net.URI(it).resolve(WAKE2_PATH).toString() }
    private val rawRing = ShortArray(WAKE2_CLIP)
    private var rawAt = 0
    // §12bh: also the PRE_ROLL_FRAMES before a wake (or before a near miss's kept frames), for the pre-roll's STT
    private val cleanRing = Array(PRE_ROLL_FRAMES + NEAR_END_FRAMES + 2) { ShortArray(Mic.FRAME) }
    @Volatile private var pending: Wake2Pending? = null
    private var lastWake2 = 0L
    private val micDiag = MicDiag()
    private val wakePeak = WakePeak()
    private var checkToSend: WakeCheck? = null // a first-stage wake whose clip goes to cyberhub CHECK_AFTER frames on
    private val wakeLogUrl = wake2Url?.let { java.net.URI(it).resolve(WAKE_LOG_PATH).toString() }
    private val turnId = AtomicInteger()
    @Volatile private var sttNow: EarlyStt? = null
    @Volatile private var turn: Job? = null
    @Volatile private var listener: Channel<ShortArray>? = null
    @Volatile private var speaker: Speaker? = null
    /** Every speech connection of the turn, closed at once on barge-in. */
    private val tts = java.util.concurrent.ConcurrentLinkedQueue<TtsStream>()
    /** Transcripts and answers in the log only in a debuggable build: they are the user's own words. */
    private val verbose = app.applicationInfo.flags and android.content.pm.ApplicationInfo.FLAG_DEBUGGABLE != 0

    /** Starts listening for the wake word. */
    @Synchronized
    fun start() {
        if (mic != null) return
        if (app.checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) {
            _state.value = VoiceState.Error("microphone permission not granted")
            return
        }
        app.startForegroundService(Intent(app, VoiceService::class.java))
        // An error that escapes a turn (an AudioTrack that cannot be built, say) is logged, not a crash of the app.
        scope = CoroutineScope(SupervisorJob() + Dispatchers.IO + CoroutineExceptionHandler { _, e -> Log.e(TAG, "voice", e) })
        apm = if (WebRtcApm.available) WebRtcApm(Mic.RATE, TTS_RATE) else null
        wake = MicroWakeWord(asset("alexa.tflite"), wakeThreshold)
        wakeRaw = if (apm != null) MicroWakeWord(asset("alexa.tflite"), wakeThreshold) else null // without APM the "raw" audio has the platform's processing
        val homeWanted = config.wakeModel == "home"
        home = if (!config.homeShadow && !homeWanted) null else try { com.cybertick.voice.wake.HomeShadow(asset(com.cybertick.voice.wake.HomeShadow.ASSET), config.homeThreshold) }
            catch (e: Exception) { Log.e(TAG, "home model off", e); null } // it cannot load: the old model wakes, as before
        homeMain = homeWanted && home != null
        applyThresholds()
        Log.i(TAG, "wake model: ${if (homeMain) "home, soglia %.2f".format(java.util.Locale.ROOT, home!!.threshold) else "old"}${if (home != null && !homeMain) ", home in the shadow" else ""}")
        vad = SileroVad(asset("silero_vad.onnx"))
        _state.value = VoiceState.Idle
        mic = try {
            Mic(apm, rawSource = config.micSource == "mic") { f, raw -> if (!injecting) onFrame(f, raw) }.also { it.start() }
        } catch (e: IllegalStateException) { // the mic not ready yet (a process just killed still holds it): engines closed, the caller may retry
            wake?.close(); wakeRaw?.close(); home?.close(); vad?.close(); apm?.close(); wake = null; wakeRaw = null; home = null; vad = null; apm = null
            scope?.cancel(); scope = null
            throw e // the service stays: stopped before its startForeground() it would crash the app, and the retry starts it anyway
        }
    }

    /** Push-to-talk: listens for a question now, as if the wake word had been heard. */
    fun listen() {
        val s = _state.value
        if (mic != null && s.startsTurn()) onWake(tailMs = 0, confirmed = true)
    }

    /**
     * Tap to stop: ends a Listening, Thinking or Speaking turn at once and quietly (no error, no spoken word, no request after it)
     * through the barge-in path ([hush]); the state goes straight to Idle. Idle and Error are left alone.
     */
    fun cancel() {
        if (mic == null || !_state.value.cancellable()) return
        cutId = turnId.get()
        turnId.incrementAndGet() // the cancelled turn's late set()/settle() calls are ignored, so no error follows
        hush()
        turn?.cancel() // a Listening turn is stopped before it reaches STT or the bridge
        _level.value = 0f
        _state.value = VoiceState.Idle
    }

    /** Says [text] through the TTS server (the "Prova voce" button); the wake word stops it. */
    fun say(text: String) {
        val sc = scope ?: return
        val id = turnId.incrementAndGet()
        hush()
        _route.value = Route.None
        val previous = turn
        turn = sc.launch {
            previous?.cancelAndJoin()
            try {
                _lastTranscript.value = ""
                _lastReply.value = text
                val one = Channel<String>(1).apply { trySend(text); close() }
                speak(id, one, null)
                settle(id, VoiceState.Idle)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                settle(id, VoiceState.Error(e.message ?: e.javaClass.simpleName))
            }
        }
    }

    /**
     * Debug/test: plays [pcm] (16 kHz mono) into the pipeline in real time instead of the
     * microphone, then 1.5 s of silence so the question can end. Returns at once.
     */
    fun inject(pcm: ShortArray) {
        if (mic == null) return
        Thread({
            injecting = true
            try {
                val audio = pcm + ShortArray(Mic.RATE * 3 / 2)
                var next = SystemClock.elapsedRealtime()
                for (i in 0 until audio.size / Mic.FRAME) {
                    onFrame(audio.copyOfRange(i * Mic.FRAME, (i + 1) * Mic.FRAME))
                    next += 10
                    val wait = next - SystemClock.elapsedRealtime()
                    if (wait > 0) Thread.sleep(wait)
                }
            } finally {
                injecting = false
            }
        }, "cybertick-inject").start()
    }

    /** Stops listening and speaking, and the foreground service. */
    fun stop() {
        val m: Mic = synchronized(this) { mic.also { mic = null } } ?: return
        m.stop() // joins the mic thread (up to 1 s): outside the lock, or an onWake of that thread waits on it
        synchronized(this) { stopRest() }
    }

    private fun stopRest() {
        turnId.incrementAndGet()
        hush()
        scope?.cancel()
        // Native engines are closed once the turn that may be using them is gone.
        val w = wake; val wr = wakeRaw; val h = home; val v = vad; val a = apm
        turn?.invokeOnCompletion { w?.close(); wr?.close(); h?.close(); v?.close(); a?.close() } ?: run { w?.close(); wr?.close(); h?.close(); v?.close(); a?.close() }
        wake = null; wakeRaw = null; home = null; vad = null; apm = null; turn = null; pending = null
        app.stopService(Intent(app, VoiceService::class.java))
        _state.value = VoiceState.Idle
    }

    private fun asset(name: String) = app.assets.open(name).use { it.readBytes() }

    /**
     * On the mic thread, every 10 ms: [frame] after APM, [raw] as recorded. Injected audio comes as both.
     * Two detectors in OR (§12aq): [wake] on the APM audio, always (with the echo cancelled, so "Alexa" can cut an
     * answer), and [wakeRaw] on the raw mic +12 dB while the Echo is quiet: microWakeWord's own front end already
     * does noise reduction and gain, and on 25 "Alexa" clips the OR hears 6-12 points more than either alone, with no
     * more false wakes at 0.85 on 980 s of speech without it.
     */
    private fun onFrame(frame: ShortArray, raw: ShortArray = frame) {
        val t0 = if (Diag.on) System.nanoTime() else 0L
        pending?.let { p -> // a near miss sent to cyberhub: its question is kept until the verdict
            when {
                p.verdict > 0 -> {
                    pending = null
                    if (_state.value.startsTurn()) {
                        Log.i(TAG, "wake2 turn, ${p.frames.size} frames kept")
                        // §12bd: they start on the end of "Alexa"; that and the wait after it are no question (Utterance.tailMs).
                        // Capped (giro 2): with 1.2 s, «mostra il retro» said at once (a 1 s run) was taken for the tail.
                        onWake(tailMs = minOf(p.frames.size * 10 + WAKE_TAIL_MS, WAKE2_TAIL_MAX_MS), confirmed = true, replayMs = p.frames.size * 10, preRoll = p.pre)
                        p.frames.forEach { listener?.trySend(it) }
                    }
                }
                p.verdict < 0 || p.frames.size >= WAKE2_KEEP -> pending = null
                else -> p.frames += frame.copyOf()
            }
        }
        listener?.trySend(frame.copyOf()) // its level is set by the turn: set here, one could land after the turn's 0
        raw.copyInto(rawRing, rawAt, 0, minOf(raw.size, WAKE2_CLIP - rawAt))
        if (raw.size > WAKE2_CLIP - rawAt) raw.copyInto(rawRing, 0, WAKE2_CLIP - rawAt, raw.size)
        rawAt = (rawAt + raw.size) % WAKE2_CLIP
        frame.copyInto(cleanRing[(frameNo % cleanRing.size).toInt()])
        frameNo++
        val boosted = rawWake.feed(raw, measure = !injecting)
        checkToSend?.let { c -> if (frameNo >= c.sendAt) { checkToSend = null; sendCheck(c) } }
        val w = wake ?: return
        val r = wakeRaw
        val quiet = speaker == null
        if (r != null && quiet && !wasQuiet) r.reset() // its audio state is from before the answer
        wasQuiet = quiet
        // The models hear everything, so their cool-off after a detection runs during the question.
        val byApm = w.process(frame)
        val byRaw = r != null && quiet && r.process(boosted)
        if (byApm) r?.holdOff() else if (byRaw) w.holdOff()
        val heard = byApm || byRaw
        val rq = r?.takeIf { quiet }
        val apmMean = if (w.cooling && !heard) 0f else w.lastMean
        val rawMean = if (rq == null || rq.cooling && !heard) 0f else rq.lastMean
        val best = maxOf(apmMean, rawMean)
        val first = if (heard) ringVerdict(ringing, wakeVerdict(byRaw, rq?.lastMean, rawWake.wordPeakDb, best).let { if (homeMain) oldUnderHome(it) else it }) else WakeVerdict.None
        // a weak word: with `weak_gate` off (default, giro 3) a wake as before, marked in its line; on, the second stage first,
        // unless it cannot take it now (a near miss in flight, 3 s gap): then a wake as before, never lost
        val weak = first == WakeVerdict.Weak
        val verdict = if (weak && (!config.weakGate || !askWake2(best, 0))) WakeVerdict.Wake else first
        // §12be: a detection set aside (quiet, or left to the second stage) no longer holds both detectors for 3 s
        if (heard && verdict != WakeVerdict.Wake) { w.release(); r?.release() }
        if (verdict == WakeVerdict.Wake) pending = null // a wake of its own: no second stage
        val near = logWake(w, apmMean, rawMean, heard)
        val s = _state.value
        when (verdict) {
            WakeVerdict.Quiet -> {
                Log.i(TAG, "wake ignored, word peak %.1f dBFS".format(java.util.Locale.ROOT, rawWake.wordPeakDb))
                wakeEvent("wake", apmMean, rawMean, rawWake.wordPeakDb, "quiet")
            }
            WakeVerdict.Ask -> wakeEvent("wake", apmMean, rawMean, rawWake.wordPeakDb, if (askWake2(if (homeMain) best else w.lastMean, 0, lost = true)) "ask" else "ask_skip")
            WakeVerdict.Weak -> wakeEvent("wake", apmMean, rawMean, rawWake.wordPeakDb, "weak") // sent above: no earcon unless it says yes
            WakeVerdict.Wake -> when {
                !s.startsTurn() -> wakeEvent("wake", apmMean, rawMean, rawWake.wordPeakDb, "busy")
                !quiet -> { onWake(tailMs = WAKE_TAIL_MS, preRoll = preRollIf(quiet, ringing) { preRoll(0) }); wakeEvent("wake", apmMean, rawMean, rawWake.wordPeakDb, "barge") }
                else -> {
                    // Giro 2: every quiet first-stage wake is checked, but by default only in the shadow (counted in the wake
                    // log, the turn goes on): a wrong "no" would be an earcon and then a deaf Echo. `wake_check: true` lets
                    // the no of a dubious one end the turn.
                    val dubious = wakeDubious(apmMean, rawMean, w.threshold, rawWake.wordPeakDb)
                    // §12be: a dubious one asks the second stage before the earcon (16-22 nov in the shadow: 9 of 9 real yes,
                    // 27 of 29 false no); it cannot now (a near miss in flight, 3 s gap): a wake as before, never lost
                    if (config.checkFirst && dubious && !ringing && askWake2(best, 0)) {
                        w.release(); r?.release()
                        wakeEvent("wake", apmMean, rawMean, rawWake.wordPeakDb, "first", weak)
                    } else {
                        val c = if (wake2Url != null && !ringing) WakeCheck(frameNo + CHECK_AFTER_FRAMES, best, dubious, config.wakeCheck && dubious, injecting) else null // no check over a ring: its clip is noise
                        checkToSend = c
                        onWake(tailMs = WAKE_TAIL_MS, check = c, preRoll = preRoll(0))
                        wakeEvent("wake", apmMean, rawMean, rawWake.wordPeakDb, if (c == null) "turn" else if (c.enforce) "check" else "shadow", weak)
                    }
                }
            }
            WakeVerdict.None -> {}
        }
        if (near > 0f) {
            val sent = near >= wake2Min && askWake2(near, (frameNo - nearAt).toInt(), lost = true)
            wakeEvent("near", nearApmLast, nearRawLast, nearPeakDb, if (sent) "sent" else if (near < wake2Min) "low" else "skip")
        }
        home?.let { h ->
            val b = if (r != null && quiet) boosted else null
            if (homeMain) homeWake(h, w, r, frame, b) else shadowHome(h, frame, b) // last: the old model decides first
        }
        wakePeak.frame(home?.takeIf { homeMain }?.let { maxOf(it.liveApm, if (quiet) it.liveRaw else 0f) >= com.cybertick.voice.wake.HomeShadow.SURE }
            ?: (maxOf(w.lastMean, if (quiet) r?.lastMean ?: 0f else 0f) >= WEAK_WAKE))
        if (t0 != 0L) micDiag.frame(raw, w.lastMean, if (quiet) r?.lastMean ?: 0f else 0f, home?.liveApm ?: 0f, if (quiet) home?.liveRaw ?: 0f else 0f, System.nanoTime() - t0)
    }

    /**
     * §12bi, `wake_model: "home"`: the home model at 0.97 wakes. 22 nov 21:20 - 23 nov 13:20 in the shadow: it heard the user's
     * 10 «Alexa» of 13:14-13:20 (word -16..-32 dBFS) where the old one woke on 3, and it never fired at night (the old one: 15
     * detections, 0 real). As the old one: a word under -51 dBFS (the night's noise) wakes nothing; a weak one (under -42) asks
     * the second stage before the earcon, when it can (else a wake, never lost); a clear one wakes at once, its clip still sent
     * to cyberhub to be counted (shadow check); while the Echo speaks it cuts the answer.
     */
    private fun homeWake(h: com.cybertick.voice.wake.HomeShadow, w: MicroWakeWord, r: MicroWakeWord?, frame: ShortArray, boosted: ShortArray?) {
        val got = h.feed(frame, boosted)
        if (got == com.cybertick.voice.wake.HomeShadow.NEAR) {
            Log.i(TAG, "home near %.2f (apm %.2f, raw %.2f; soglia %.2f), word peak %.1f dBFS".format(java.util.Locale.ROOT,
                maxOf(h.apmMean, h.rawMean), h.apmMean, h.rawMean, h.threshold, rawWake.wordPeakDb))
            wakeEvent("home_near", h.apmMean, h.rawMean, rawWake.wordPeakDb, "near", thr = h.threshold)
        }
        if (got != com.cybertick.voice.wake.HomeShadow.WAKE) return
        val best = maxOf(h.apmMean, h.rawMean)
        val by = if (h.byRaw) "raw" else "apm"
        val word = rawWake.wordPeakDb
        Log.i(TAG, "wake %.2f home %s (apm %.2f, raw %.2f; soglia %.2f), peak %.1f dBFS raw, word peak %.1f dBFS".format(java.util.Locale.ROOT,
            best, by, h.apmMean, h.rawMean, h.threshold, rawWake.peakDb, word))
        val quiet = speaker == null
        val s = _state.value
        val v = ringVerdict(ringing, homeVerdict(quiet, boosted != null, word, best))
        val out = when {
            v == WakeVerdict.Quiet -> { h.release(); Log.i(TAG, "wake ignored, word peak %.1f dBFS".format(java.util.Locale.ROOT, word)); "quiet" }
            !s.startsTurn() -> "busy"
            !quiet -> { w.holdOff(); r?.holdOff(); pending = null; onWake(tailMs = WAKE_TAIL_MS, preRoll = preRollIf(quiet, ringing) { preRoll(0) }); "barge" }
            v == WakeVerdict.Weak && config.checkFirst && askWake2(best, 0) -> { h.release(); "first" }
            else -> {
                w.holdOff(); r?.holdOff(); pending = null // the old model stays out of this turn
                val c = if (wake2Url != null && !ringing) WakeCheck(frameNo + CHECK_AFTER_FRAMES, best, v == WakeVerdict.Weak, false, injecting) else null
                checkToSend = c
                onWake(tailMs = WAKE_TAIL_MS, check = c, preRoll = preRoll(0))
                if (c == null) "turn" else "shadow"
            }
        }
        wakeEvent("home", h.apmMean, h.rawMean, word, out, weak = v == WakeVerdict.Weak, thr = h.threshold, by = by)
    }

    /** §12bg: the home model's lines, numbers only, beside the first stage's (same log, same wake log); it never wakes. */
    private fun shadowHome(h: com.cybertick.voice.wake.HomeShadow, frame: ShortArray, boosted: ShortArray?) {
        when (h.feed(frame, boosted)) {
            com.cybertick.voice.wake.HomeShadow.WAKE -> {
                Log.i(TAG, "home wake %.2f %s (apm %.2f, raw %.2f; soglia %.2f), word peak %.1f dBFS".format(java.util.Locale.ROOT,
                    maxOf(h.apmMean, h.rawMean), if (h.byRaw) "raw" else "apm", h.apmMean, h.rawMean, h.threshold, rawWake.wordPeakDb))
                wakeEvent("home", h.apmMean, h.rawMean, rawWake.wordPeakDb, if (h.byRaw) "raw" else "apm", thr = h.threshold)
            }
            com.cybertick.voice.wake.HomeShadow.NEAR -> {
                Log.i(TAG, "home near %.2f (apm %.2f, raw %.2f; soglia %.2f), word peak %.1f dBFS".format(java.util.Locale.ROOT,
                    maxOf(h.apmMean, h.rawMean), h.apmMean, h.rawMean, h.threshold, rawWake.wordPeakDb))
                wakeEvent("home_near", h.apmMean, h.rawMean, rawWake.wordPeakDb, "near", thr = h.threshold)
            }
        }
    }

    /**
     * Numbers only, release builds too: detections, near misses (a mean that reached [nearMiss]) and the raw floor once a minute.
     * Returns the highest mean of a near miss that just ended (it is logged), else 0.
     */
    private fun logWake(w: MicroWakeWord, apmMean: Float, rawMean: Float, heard: Boolean): Float {
        var ended = 0f
        when {
            heard -> {
                Log.i(TAG, "wake %.2f old (apm %.2f, raw %.2f; soglia %.2f), peak %.1f dBFS raw, word peak %.1f dBFS".format(java.util.Locale.ROOT,
                    maxOf(apmMean, rawMean), apmMean, rawMean, w.threshold, rawWake.peakDb, rawWake.wordPeakDb))
                nearApm = 0f; nearRaw = 0f
            }
            // ends when the mean falls back, or NEAR_END_FRAMES after its highest: the clip ends just after the word
            maxOf(nearApm, nearRaw) > 0f && (maxOf(apmMean, rawMean) < nearMiss - 0.1f || frameNo - nearAt >= NEAR_END_FRAMES) -> {
                ended = maxOf(nearApm, nearRaw)
                Log.i(TAG, "wake near miss %.2f (apm %.2f, raw %.2f; soglia %.2f), word peak %.1f dBFS".format(java.util.Locale.ROOT,
                    ended, nearApm, nearRaw, w.threshold, nearPeakDb))
                nearApmLast = nearApm; nearRawLast = nearRaw
                nearApm = 0f; nearRaw = 0f
            }
            maxOf(apmMean, rawMean) >= nearMiss -> {
                if (maxOf(apmMean, rawMean) > maxOf(nearApm, nearRaw)) { nearPeakDb = rawWake.wordPeakDb; nearAt = frameNo }
                nearApm = maxOf(nearApm, apmMean); nearRaw = maxOf(nearRaw, rawMean)
            }
        }
        val clipped = rawWake.clipped
        rawWake.floorDb()?.let { floorDb = it; Log.i(TAG, "mic floor $it dBFS raw, $clipped frames clipped") }
        return ended
    }

    /** §12bd: one line of numbers per wake and near miss to the bridge (`/v1/wakelog`, kept with the clips on cyberhub), so missed ones can be counted. */
    private fun wakeEvent(ev: String, apm: Float, raw: Float, wordDb: Float, out: String, weak: Boolean = false, thr: Float = wakeThreshold, by: String? = null) {
        if (Diag.on) {
            val state = _state.value.javaClass.simpleName; val ring = ringing; val id = turnId.get()
            Diag.log { "wake $ev -> $out (apm %.2f, raw %.2f, thr %.2f, word %.1f dBFS) state=$state ring=$ring turn=$id".format(java.util.Locale.ROOT, apm, raw, thr, wordDb) }
        }
        val url = wakeLogUrl ?: return
        val sc = scope ?: return
        val json = "{\"ev\":\"$ev\",\"apm\":%.3f,\"raw\":%.3f,\"thr\":%.2f,\"word\":%.1f,\"floor\":%s,\"out\":\"$out\",\"src\":\"%s\",\"gain\":%.0f%s%s%s%s}".format(
            java.util.Locale.ROOT, apm, raw, thr, wordDb, floorDb?.toString() ?: "null", config.micSource, config.rawGainDb,
            if (by != null) ",\"by\":\"$by\"" else "", // §12bi: the home model's input
            if (homeMain) ",\"model\":\"home\"" else "", // §12bi: which model wakes
            if (weak) ",\"weak\":1" else "", // the weak gate would have asked the second stage first (giro 3: counted while it is off)
            if (injecting) ",\"inj\":1" else "") // a test's audio, to leave out of the counts
        sc.launch(Dispatchers.IO) { com.cybertick.voice.wake.Wake2.log(url, assistant.bridgeKey, json) }
    }

    /**
     * §12bd: a first-stage wake's check, set off the mic thread: 0 waiting, 1 yes, -1 no, 2 no answer (the turn goes on).
     * [enforce]: its no ends the turn; else it is only counted (shadow, the default since giro 2).
     */
    private class WakeCheck(val sendAt: Long, val score: Float, val dubious: Boolean, val enforce: Boolean, val injected: Boolean) {
        val made = SystemClock.elapsedRealtime()
        @Volatile var verdict = 0
        @Volatile var ms = -1L // send to verdict
        val closes get() = enforce && verdict == -1
    }

    /** Waits for [c]'s verdict, at most until its deadline (CHECK_AFTER_FRAMES + WAKE2_MS after the wake). */
    private suspend fun awaitCheck(c: WakeCheck) {
        while (c.verdict == 0 && SystemClock.elapsedRealtime() - c.made < CHECK_AFTER_FRAMES * 10 + WAKE2_MS + 100) delay(10)
    }

    /**
     * Giro 2: the check's line in the wake log, numbers and codes only: `v` yes/no/err/none, `ms` send to verdict, `dub`/`enf`,
     * and what the turn became (`out`: closed, words (sent to the bridge and answered), wakeonly («Alex», or a held tail with
     * no words), noise (the bridge's empty answer to a noise text), empty, silent; `speech` ms), so the shadow's no can be
     * counted against the wakes that were the user's (words) and the spontaneous ones (noise, empty, silent). None for a
     * turn a tap, the wake word or a new turn cut (giro 3).
     */
    private fun checkEvent(c: WakeCheck, out: String, speechMs: Int) {
        val url = wakeLogUrl ?: return
        val sc = scope ?: return
        sc.launch(Dispatchers.IO) {
            awaitCheck(c) // a short turn can end before its verdict
            val v = when (c.verdict) { 1 -> "yes"; -1 -> "no"; 2 -> "err"; else -> "none" }
            val json = "{\"ev\":\"check\",\"v\":\"$v\",\"ms\":${c.ms},\"score\":%.3f,\"dub\":${if (c.dubious) 1 else 0},\"enf\":${if (c.enforce) 1 else 0},\"out\":\"$out\",\"speech\":$speechMs%s}"
                .format(java.util.Locale.ROOT, c.score, if (c.injected) ",\"inj\":1" else "") // a test's wake, to leave out of the counts
            com.cybertick.voice.wake.Wake2.log(url, assistant.bridgeKey, json)
        }
    }

    /** Sends the last 2.5 s as recorded, now that the word is in them (the clip a near miss sends), for [c]'s verdict. */
    private fun sendCheck(c: WakeCheck) {
        val url = wake2Url ?: return
        val sc = scope ?: return
        val clip = ShortArray(WAKE2_CLIP).also { rawRing.copyInto(it, 0, rawAt); rawRing.copyInto(it, WAKE2_CLIP - rawAt, 0, rawAt) }
        sc.launch(Dispatchers.IO) {
            val t0 = SystemClock.elapsedRealtime()
            val v = com.cybertick.voice.wake.Wake2.ask(url, assistant.bridgeKey, clip, c.score, WAKE2_MS)
            c.ms = SystemClock.elapsedRealtime() - t0
            c.verdict = when { v == null -> 2; v.ok -> 1; else -> -1 }
            Log.i(TAG, "wake check %s in %d ms%s".format(java.util.Locale.ROOT, if (v == null) "err" else if (v.ok) "ok %.2f".format(java.util.Locale.ROOT, v.score) else "no",
                c.ms, if (c.enforce) "" else " (shadow)"))
        }
    }

    /** A near miss's verdict from cyberhub, set off the mic thread; [frames]: the APM audio from the word's end on; [pre]: the pre-roll before them. */
    private class Wake2Pending(val frames: ArrayList<ShortArray>, val pre: ShortArray?) { @Volatile var verdict = 0 }

    /** §12bh: the PRE_ROLL_FRAMES of APM audio that end [before] frames ago (the word itself, said before the turn opens); null when off. */
    private fun preRoll(before: Int): ShortArray? =
        if (!config.preRoll) null else ringTail(cleanRing, frameNo, before, PRE_ROLL_FRAMES)

    /**
     * Second stage (§12ar): a near miss at [p] ([wake2Min] .. the threshold) sends the last 2.5 s as recorded to cyberhub,
     * while the Echo is quiet and free to start a turn. Nothing shows or sounds until it says yes within WAKE2_MS; then
     * the turn starts as after a wake, with the audio since the word ([since] frames ago), so "Alexa" is not said again.
     * [lost]: refused, it is no wake at all ([wake2Gap]).
     */
    private fun askWake2(p: Float, since: Int, lost: Boolean = false): Boolean {
        val url = wake2Url ?: return false
        val now = SystemClock.elapsedRealtime()
        val no = when {
            ringing -> "ringing"
            speaker != null -> "speaking"
            !_state.value.startsTurn() -> "listening"
            pending != null -> "one in flight"
            now - lastWake2 < wake2Gap(lost) -> "gap"
            else -> null
        }
        if (no != null) { Diag.log { "wake2 not asked: $no" }; return false }
        val sc = scope ?: return false
        lastWake2 = now
        val clip = ShortArray(WAKE2_CLIP).also { rawRing.copyInto(it, 0, rawAt); rawRing.copyInto(it, WAKE2_CLIP - rawAt, 0, rawAt) }
        val kept = ArrayList<ShortArray>(WAKE2_KEEP)
        for (k in since.coerceAtMost(cleanRing.size - 1) downTo 1) kept += cleanRing[((frameNo - k) % cleanRing.size).toInt()].copyOf()
        val ask = Wake2Pending(kept, preRoll(kept.size)).also { pending = it }
        Log.i(TAG, "wake2 sent %.2f".format(java.util.Locale.ROOT, p))
        sc.launch(Dispatchers.IO) {
            val t0 = SystemClock.elapsedRealtime()
            val v = com.cybertick.voice.wake.Wake2.ask(url, assistant.bridgeKey, clip, p, WAKE2_MS)
            val ms = SystemClock.elapsedRealtime() - t0
            if (v == null) Log.i(TAG, "wake2 err in $ms ms")
            else Log.i(TAG, "wake2 %s %.2f in %d ms".format(java.util.Locale.ROOT, if (v.ok) "ok" else "no", v.score, ms))
            ask.verdict = if (v?.ok == true) 1 else -1
        }
        return true
    }

    /**
     * [followUp]: no wake word was said ([DeviceTools.listenAgain]); the question must start within [FOLLOW_UP_MS].
     * [tailMs]: how long a run of speech at the start may be and still be the end of "Alexa" ([Utterance]); 0 after no word.
     * [check]: a first-stage wake's check under way: its "no" ends the turn quietly, before STT and the bridge.
     * [again]: the turn heard only "Alexa" once already, so another one is no question either.
     * [expectedId]: a follow-up's own turn; if another has begun since, nothing starts.
     * [carry], [ring]: for [again] over a ring, the turn before's microphone channel (no frame lost between them) and what its wake word was said over.
     * [confirmed]: someone is surely there (a tap, a second-stage yes): an empty turn may say "Non ho capito, ripeti?" ([notHeard]).
     */
    @Synchronized
    private fun onWake(followUp: Boolean = false, tailMs: Int = 0, check: WakeCheck? = null, again: Boolean = false, confirmed: Boolean = false,
                       replayMs: Int = 0, injected: Boolean = injecting, preRoll: ShortArray? = null, expectedId: Int = -1,
                       carry: Channel<ShortArray>? = null, ring: ((StopTarget) -> Boolean)? = null) {
        if (mic == null) return // stopped meanwhile
        if (expectedId >= 0 && turnId.get() != expectedId) return // a follow-up of a turn that a tap or a new wake has since cut
        if (!followUp && !again) wakePeak.start()
        if (!followUp && !again) cutId = turnId.get() // a wake or a tap: the turn before, if still on, is cut (its own follow-ups are not)
        val id = turnId.incrementAndGet()
        hush() // barge-in
        val frames = carry ?: Channel(Channel.UNLIMITED)
        listener = frames
        notAStop = false
        _route.value = Route.None
        _state.value = VoiceState.Listening
        val previous = turn
        val rang = ring ?: stopCurrentTimer // what «stop» may end in this turn, however long it lasts
        Diag.log { "turn $id start: ring=${rang != null} followUp=$followUp again=$again tail=$tailMs replay=$replayMs preRoll=${preRoll != null}" }
        turn = scope?.launch {
            previous?.cancelAndJoin() // a barged-in answer has already stopped; an error's hold ends now
            runTurn(id, frames, followUp, tailMs, check, again, confirmed, replayMs, injected, preRoll, rang)
        }
    }

    /** Stops what is being said, the answer still being written, and every speech connection of the turn. */
    private fun hush() {
        sttNow?.close() // else a barge-in leaves the new turn waiting on the old STT connection (soTimeout 15 s)
        speaker?.cancel()
        assistant.abort() // else the barged-in turn reads the whole answer out before the new one may start
        while (true) (tts.poll() ?: break).close()
    }

    private suspend fun runTurn(id: Int, frames: Channel<ShortArray>, followUp: Boolean = false, tailMs: Int = 0, check: WakeCheck? = null, again: Boolean = false,
                                confirmed: Boolean = false, replayMs: Int = 0, injected: Boolean = false, preRoll: ShortArray? = null,
                                rang: ((StopTarget) -> Boolean)? = null) {
        val t0 = SystemClock.elapsedRealtime()
        val sc = scope ?: return
        // A wake alone, silence or noise never dismiss what rings: only words that say so ([isTimerStop]).
        val timerStop = rang.takeUnless { followUp }
        val timerTurn = timerStop != null
        var stt: EarlyStt? = null
        var said: Utterance? = null
        var handed = false // [frames] went on to the next turn
        fun closeFrames() {
            if (listener === frames) listener = null // a newer turn's channel stays
            frames.close()
        }
        var out = "" // what the turn became, for the check's line (giro 3: set where it is known; "" = cancelled, no line)
        assistant.warm(2) // the bridge connections open while the question is spoken
        try {
            // A child of the turn: stop() closes APM only after the earcon is done with it.
            if (!timerTurn) earcon?.let { e -> CoroutineScope(coroutineContext).launch { runCatching { Speaker(TTS_RATE, apm).run { write(e); finish() } } } }
            // §12bh: with a pre-roll the STT hears the word too, and the tail the VAD drops («Alexa che ore sono» said at once lost
            // «che»); its text counts after the wake word only. Without one (the talk before a spontaneous wake, «Alexa» alone)
            // the question alone ([plain], as before 3045) goes to a second STT: one STT per turn, not two at once (+0.45 s).
            val heard = EarlyStt(sc) { SttStream(config.sttHost, config.sttPort, config.language) }.also { stt = it; sttNow = it; preRoll?.let(it::audio) }
            val plain = if (preRoll != null) ArrayList<ShortArray>() else null
            val ends = if (followUp) Endpointer(maxMs = FOLLOW_UP_MS + 10_000, noSpeechMs = FOLLOW_UP_MS) else if (timerTurn) Endpointer(noSpeechMs = RING_WAIT_MS) else Endpointer()
            // §12be: the earcon comes back through the AEC; not in a follow-up, where a quick «sì» must stay quick
            val earconAt = if (earcon != null && !followUp && !timerTurn) replayMs else -1
            val tail = ArrayList<ShortArray>()
            val utterance = Utterance(vad!!, ends, onPause = heard::pause, onResume = heard::resume, tailMs = tailMs, replayMs = replayMs,
                earconAtMs = earconAt, dropped = { if (plain != null) heard.audio(it); if (timerTurn) tail += it }) { heard.audio(it); plain?.add(it) }
            // Over a ring, «Alexa stop» in one breath leaves «stop» as the word's tail, or in the pre-roll: they are read at once, on their
            // own, while the turn listens on. Only words after the wake word (a «basta» before it is none), and not once more is said («stop… la musica»).
            var tailRead = false
            val tailText = java.util.concurrent.atomic.AtomicReference("")
            fun tailWords() = tailText.get().let { if (preRoll == null) it else afterWakeWord(it).orEmpty() }
            fun tailStops() = !utterance.speechSeen && isTimerStop(tailWords(), tailText.get())
            var listened = 0
            said = utterance
            vad!!.reset()
            try {
                for (f in frames) {
                    if (++micFrames % 3 == 0) _level.value = com.cybertick.voice.audio.level(f)
                    val over = utterance.push(f)
                    if (timerTurn && !tailRead && (tail.isNotEmpty() || preRoll != null && ++listened >= TAIL_SURE_FRAMES && !utterance.speechSeen)) {
                        tailRead = true
                        val audio = listOfNotNull(preRoll) + tail
                        sc.launch(Dispatchers.IO) { runCatching { tailText.set(readOnce("tail", audio)) }.onFailure { e -> Diag.log { "stt tail failed: ${e.javaClass.simpleName}" } } }
                    }
                    if (over || check?.closes == true || tailStops()) break
                }
            } finally {
                if (!timerTurn || again) closeFrames() // else open until the words are known: after «Alexa» alone the next turn goes on from here
                _level.value = 0f
            }
            val t1 = SystemClock.elapsedRealtime()
            if (utterance.tailDroppedMs > 0) Log.i(TAG, "turn: ${utterance.tailDroppedMs} ms of the word's tail dropped")
            if (utterance.tailHeard) Log.i(TAG, "turn: the word's tail had nothing after it, heard as the question")
            if (check?.closes == true) { out = "closed"; Log.i(TAG, "wake check no: turn dropped while listening"); return settle(id, VoiceState.Idle) }
            if (utterance.earconHeard) Log.i(TAG, "turn: a short run in the earcon's window set aside (peak %.1f dBFS), nothing after it".format(java.util.Locale.ROOT, utterance.setAsidePeakDb))
            val tailStop = tailStops()
            val tailOnly = !timerTurn && !utterance.speechSeen && !utterance.earconHeard && plain != null && utterance.tailDroppedMs > 0
            Log.i(TAG, "endpoint: ${if (tailStop) "TailStop" else ends.ended} at ${ends.elapsedMs} ms, speech ${ends.speechFrom}..${ends.speechTo} (${utterance.speechMs} ms), silence ${ends.silence}, tailOnly=$tailOnly replay=$replayMs timer=$timerTurn")
            Diag.log { "turn $id vad chunks <0.2/<0.35/<0.5/<0.9/more: ${ends.bands.joinToString("/")}, sure ${utterance.sureMs} ms, ${utterance.segments} segments, tail ${utterance.tailDroppedMs} ms, peak %.1f dBFS".format(java.util.Locale.ROOT, utterance.peakDb) }
            if (!utterance.speechSeen && !utterance.earconHeard && !tailOnly && !tailStop) {
                out = "silent"
                Log.i(TAG, "turn: nothing heard (ringing $ringing)")
                if (followUp && turnId.get() == id) tools.silence()?.let { return say(it) } // say() takes the turn over
                return settle(id, VoiceState.Idle)
            }
            set(id, VoiceState.Thinking)
            // The first piece's speech connection, opened while the model thinks.
            val first = sc.async(Dispatchers.IO) {
                val c0 = SystemClock.elapsedRealtime()
                runCatching { TtsStream(config.ttsHost, config.ttsPort).also { tts += it } }.getOrNull()
                    .also { Log.i(TAG, "tts connect ${SystemClock.elapsedRealtime() - c0} ms") }
            }
            // Whether the wake word was surely said. Over a ring the models are easier and unchecked: without it a bare «basta» may be the TV's.
            var called = tailStop || followUp || confirmed || !config.preRoll
            val heardText = if (tailStop) tailWords() else try {
                val t = heard.text()
                if (saysWake(t)) called = true
                // A short initial run may be the command. Only accept words AFTER a wake in this recovery path.
                if (timerTurn && preRoll != null && notTheWake(t)) t // «non Alexa stop» whole: after the word it would read as a stop
                else if (tailOnly) afterWakeWord(t).orEmpty()
                else if (plain == null) t else afterWakeWord(t)?.also { Log.i(TAG, "turn: pre-roll ${(preRoll?.size ?: 0) / 16} ms, the text after the wake word") }
                    // no wake word in a short text ("ha timer", "Timer."): it is the question; else (nothing after the word, or a long text with TV words) the question alone
                    // Over a ring always the question alone: the wake word misheard («Алейпса stop») kept a stop from being one, and a word before it is no order.
                    ?: if (!timerTurn && t.isNotBlank() && !WAKE_LEAD.containsMatchIn(t) && t.trim().split(Regex("\\s+")).size <= 4) t else {
                        val p0 = SystemClock.elapsedRealtime()
                        val all = ShortArray(plain.sumOf { it.size }).also { a -> var at = 0; for (c in plain) { c.copyInto(a, at); at += c.size } }
                        (if (all.isEmpty()) "" else readOnce("question", listOf(all)))
                        .ifBlank { if (timerTurn && isWakeWordOnly(t)) t else "" }
                            .also { Log.i(TAG, "turn: no usable wake word in the pre-roll's text, the question alone in ${SystemClock.elapsedRealtime() - p0} ms") }
                    }
            } catch (e: Exception) { first.await()?.close(); throw e }
            if (saysWake(heardText)) called = true // it may be read only in the question alone
            if (check?.enforce == true) { // the check's "no" keeps the words from the bridge; it waits for it at most until the check's deadline
                val w0 = SystemClock.elapsedRealtime()
                awaitCheck(check)
                Log.i(TAG, "wake check waited ${SystemClock.elapsedRealtime() - w0} ms after STT")
                if (check.closes) {
                    out = "closed"
                    Log.i(TAG, "wake check no: turn dropped")
                    first.await()?.close()
                    return settle(id, VoiceState.Idle)
                }
            }
            val t2 = SystemClock.elapsedRealtime()
            // 15 nov 11:33 «Alex» went to ChatGPT: the word again is no question; nor is a held tail heard as the question with no words
            val wakeOnly = noQuestion(heardText, utterance.tailHeard)
            val text = if (wakeOnly) "" else heardText
            synchronized(this) { if (turnId.get() == id) _lastTranscript.value = text }
            if (timerStop != null && isTimerStop(text)) {
                val strong = wakePeak.strong; val bare = !mayStop(text, called)
                val stopped = kotlinx.coroutines.withContext(Dispatchers.Main.immediate) {
                    dispatchTimerStop(text, injected, turnId.get() == id, called, strong, timerStop)
                }
                Log.i(TAG, "timer: explicit=true stopped=$stopped injected=$injected called=$called strong=$strong target=${ringTarget(text)} via=${if (bare) "stop-bare" else "words"}")
                if (stopped && bare) Diag.log { "turn $id stop-bare: no wake word in the words, strong=$strong, speech ${utterance.speechMs} ms" } // to count the false ones
                if (stopped || ringTarget(text) == StopTarget.Any) {
                    first.await()?.close()
                    return settle(id, VoiceState.Idle)
                } // else what it names does not ring: the bridge says so
            }
            val listenOn = wakeOnly && !again // «Alexa» alone
            if (!listenOn) { synchronized(this) { if (turnId.get() == id) notAStop = true }; closeFrames() } // the ring may sound again, until the answer
            if (text.isBlank()) {
                out = if (wakeOnly) "wakeonly" else "empty"
                if (followUp && turnId.get() == id && tools.listenAgain()) {
                    // Speech but no words while a dictation (or a yes/no) waits: say so, then listen again. Silent, it looked
                    // stuck (13 nov: «latte» said five times, nothing heard, no answer, §12av).
                    speak(id, Channel<String>(1).apply { trySend(NOT_HEARD); close() }, first, t1)
                    settle(id, VoiceState.Idle)
                    if (turnId.get() == id && tools.listenAgain()) onWake(followUp = true, injected = injected, expectedId = id)
                    return
                }
                val fb = if (followUp || timerTurn) NotHeard.None else feedback(utterance, confirmed, check, injected)
                Log.i(TAG, "turn empty: speech ${utterance.speechMs} ms (sure ${utterance.sureMs}), ${utterance.segments} segments, peak %.1f dBFS%s -> %s"
                    .format(java.util.Locale.ROOT, utterance.peakDb, if (wakeOnly) ", only the wake word" else "", if (listenOn) "again" else fb))
                when {
                    listenOn -> { // «Alexa. Alexa»: listen for the question once more, with the earcon
                        first.await()?.close()
                        if (!timerTurn) settle(id, VoiceState.Idle)
                        if (turnId.get() == id) {
                            handed = timerTurn
                            onWake(again = true, confirmed = confirmed || check?.verdict == 1 || timerTurn && saysWake(heardText), injected = injected, expectedId = id, carry = frames.takeIf { timerTurn }, ring = timerStop)
                        }
                    }
                    else -> tellNotHeard(id, fb, first, t1, injected)
                }
                return
            }
            if (turnId.get() != id) { first.await()?.close(); return } // cut while the question was being heard: no request, no command
            out = "words"
            var failed: String? = null
            var reply = ""
            val runsBefore = toolRuns
            var firstText = 0L
            coroutineScope {
                // The answer is said as the model writes it: its first clause plays while the rest comes.
                val pieces = Channel<String>(Channel.UNLIMITED)
                val clauses = Clauses { pieces.trySend(it) }
                launch { speak(id, pieces, first, t1) }
                reply = try {
                    kotlinx.coroutines.withContext(TurnRing(text, called) { !injected && turnId.get() == id && rang?.invoke(it) == true }) {
                        assistant.think(text, { r -> if (turnId.get() == id) _route.value = _route.value.then(r) }) {
                            if (firstText == 0L) firstText = SystemClock.elapsedRealtime(); clauses.add(it)
                        }
                    }
                } catch (e: BridgeException) {
                    failed = e.message
                    e.message.orEmpty() // the bridge's own Italian words, fit to be said
                } catch (e: Exception) {
                    hush() // unblocks the speech connections, so this scope can end
                    throw e
                }
                if (firstText == 0L) clauses.add(reply) // not streamed: the whole reply, as one
                clauses.finish()
                pieces.close()
                val t3 = SystemClock.elapsedRealtime()
                _lastReply.value = reply
                val words = if (verbose) ": \"$text\" -> \"$reply\"" else ""
                Log.i(TAG, "turn: listen ${t1 - t0} ms, stt ${t2 - t1} ms, llm ${t3 - t2} ms, first_tok ${if (firstText > 0) firstText - t2 else -1} ms, http ${assistant.timings}, route ${_route.value}$words")
                assistant.timings = ""
            }
            if (noiseAnswer(failed, reply, toolRuns != runsBefore, followUp)) { // §12bd-bridge: its empty answer to a noise text
                out = "noise"
                val fb = if (timerTurn) NotHeard.None else feedback(utterance, confirmed, check, injected)
                Log.i(TAG, "turn noise: speech ${utterance.speechMs} ms (sure ${utterance.sureMs}), ${utterance.segments} segments, peak %.1f dBFS -> %s"
                    .format(java.util.Locale.ROOT, utterance.peakDb, fb))
                return tellNotHeard(id, fb, null, t1, injected)
            }
            settle(id, failed?.let { VoiceState.Error(it) } ?: VoiceState.Idle)
            if (timerTurn && reply.startsWith("Non ho capito")) return
            if (failed == null && turnId.get() == id && (tools.listenAgain() || asksAgain(reply, followUp, confirmed || check == null || check.verdict == 1))) onWake(followUp = true, injected = injected, expectedId = id) // a dictation: the next item, no wake word
        } catch (e: CancellationException) {
            out = "" // a tap or the wake word cut it: no line, it says nothing about the wake
            throw e
        } catch (e: Exception) {
            if (turnId.get() == id) Log.w(TAG, "turn failed", e) // else barged in: its cut connections are no failure
            if (turnId.get() == id) runCatching { Speaker(TTS_RATE, apm).run { write(com.cybertick.voice.audio.Earcons.error()); finish() } } // the hub is unreachable: a local sound, no TTS
            settle(id, VoiceState.Error(e.message ?: e.javaClass.simpleName))
        } finally {
            if (!handed) closeFrames()
            stt?.close()
            if (sttNow === stt) sttNow = null
            // giro 3: out set after the wake-word-only and noise checks; a cancelled or barged-in turn ("" or cut later) writes none
            if (check != null && out.isNotEmpty() && cutId != id) checkEvent(check, out, said?.speechMs ?: 0)
        }
    }

    /**
     * Giro 2, whether an empty turn may be answered aloud: only when someone surely called (a tap, a second-stage yes, or the
     * first-stage check's yes, waited for here), so the TV that woke it is not answered and listened to again.
     */
    private suspend fun feedback(u: Utterance, confirmed: Boolean, check: WakeCheck?, injected: Boolean): NotHeard {
        val voice = notHeard(u.speechMs, u.sureMs, u.segments, u.peakDb, userThere = true)
        if (voice == NotHeard.Spoken && !confirmed) check?.let { awaitCheck(it) }
        val there = confirmed || check?.verdict == 1
        val fb = if (voice == NotHeard.Spoken) notHeard(u.speechMs, u.sureMs, u.segments, u.peakDb, there) else voice
        // one line of numbers per empty turn of 1 s or more, to review the rule on real days (STT-ANALYSIS: most are noise)
        if (voice != NotHeard.None) wakeLogLine("{\"ev\":\"empty\",\"speech\":${u.speechMs},\"sure\":${u.sureMs},\"seg\":${u.segments},\"peak\":%.1f,\"voice\":${if (voice == NotHeard.Spoken) 1 else 0},\"there\":${if (there) 1 else 0},\"out\":\"${fb.name.lowercase()}\"%s}"
            .format(java.util.Locale.ROOT, u.peakDb, if (injected) ",\"inj\":1" else ""))
        return fb
    }

    /** [audio] transcribed at once on a connection of its own; [what] for the diagnostics. Blocking. */
    private fun readOnce(what: String, audio: List<ShortArray>): String {
        val t0 = SystemClock.elapsedRealtime()
        return SttStream(config.sttHost, config.sttPort, config.language).use { s -> audio.forEach { s.audio(it) }; s.finish() }
            .also { val ms = SystemClock.elapsedRealtime() - t0; Diag.log { "stt $what: $ms ms for ${audio.sumOf { a -> a.size } / 16} ms of audio" } }
    }

    private fun wakeLogLine(json: String) {
        val url = wakeLogUrl ?: return
        scope?.launch(Dispatchers.IO) { com.cybertick.voice.wake.Wake2.log(url, assistant.bridgeKey, json) }
    }

    /** §12bd: what a turn with nothing understood shows or says ([notHeard]); [first]: its unused speech connection. */
    private suspend fun tellNotHeard(id: Int, fb: NotHeard, first: Deferred<TtsStream?>?, t1: Long, injected: Boolean) {
        when (fb) {
            NotHeard.Spoken -> { // the user's voice, no words: say so and listen again, without the wake word
                _lastReply.value = NOT_HEARD
                speak(id, Channel<String>(1).apply { trySend(NOT_HEARD); close() }, first, t1)
                settle(id, VoiceState.Idle)
                if (turnId.get() == id) onWake(followUp = true, injected = injected, expectedId = id)
            }
            NotHeard.Shown -> { first?.await()?.close(); settle(id, VoiceState.Error(NOT_UNDERSTOOD)) } // most of these are TV or noise: no voice
            NotHeard.None -> { first?.await()?.close(); settle(id, VoiceState.Idle) }
        }
    }

    /**
     * Says the [pieces] as they come, in order, on one speaker: each is synthesized as soon as it is known
     * (on [first], if connected, for the first), while the ones before it play. Playback starts with the
     * first audio; [endpointAt] (the question's end) is for the latency log.
     */
    private suspend fun speak(id: Int, pieces: Channel<String>, first: Deferred<TtsStream?>?, endpointAt: Long = 0L) = coroutineScope {
        val queued = Channel<Channel<Any>>(Channel.UNLIMITED) // per piece: its rate (Int), then its audio (ShortArray)
        var asked = 0L
        launch(Dispatchers.IO) {
            var pre = first
            for (text in pieces) {
                if (asked == 0L) { asked = SystemClock.elapsedRealtime(); Log.i(TAG, "first_piece ${if (endpointAt > 0) asked - endpointAt else 0} ms after the endpoint") }
                val out = Channel<Any>(Channel.UNLIMITED)
                queued.send(out)
                val stream = pre?.await().also { pre = null } ?: TtsStream(config.ttsHost, config.ttsPort)
                tts += stream
                launch(Dispatchers.IO) {
                    try {
                        stream.synthesize(text, voice, onStart = { out.trySend(it) }, onAudio = { out.trySend(Pcm.toShorts(it)) })
                        out.close()
                    } catch (e: Exception) {
                        out.close(e)
                    } finally {
                        tts.remove(stream)
                        stream.close()
                    }
                }
            }
            pre?.await()?.close() // nothing to say after all
            queued.close()
        }
        var out: Speaker? = null
        var rate = 0
        var samples = 0L
        var playFrom = 0L
        try {
            for (piece in queued) for (x in piece) when (x) {
                is Int -> if (x != rate) {
                    out?.finish()
                    rate = x
                    // shortcut: the echo reference only at 24 kHz (Diego); Piper's 22.05 kHz fallback plays without AEC
                    out = Speaker(x, apm.takeIf { x == TTS_RATE }, speechGain) { if (turnId.get() == id) _level.value = it }.also { speaker = it }
                    if (playFrom == 0L) playFrom = SystemClock.elapsedRealtime()
                    if (!set(id, VoiceState.Speaking)) out.cancel()
                    if (asked > 0 && endpointAt >= 0) {
                        val now = SystemClock.elapsedRealtime()
                        Log.i(TAG, "tts: first audio after ${now - asked} ms")
                        if (endpointAt > 0) {
                            _lastLatencyMs.value = now - endpointAt
                            Log.i(TAG, "latency: endpoint to first audio ${now - endpointAt} ms")
                        }
                        asked = -1 // once a turn
                    }
                }
                is ShortArray -> { out?.write(x); samples += x.size }
            }
            out?.finish()
            if (rate > 0 && playFrom > 0 && turnId.get() == id) Log.i(TAG, "spoke ${samples * 1000L / rate} ms of audio in ${SystemClock.elapsedRealtime() - playFrom} ms")
        } catch (e: Exception) {
            if (e is CancellationException || turnId.get() == id) throw e // otherwise the wake word cut it short: not an error
        } finally {
            out?.close() // after a barge-in finish() never ran: the track is released here
            if (speaker === out) speaker = null
            if (turnId.get() == id) _level.value = 0f
        }
    }

    /** Sets [s] if turn [id] is still the current one. */
    private fun set(id: Int, s: VoiceState): Boolean {
        if (turnId.get() != id) return false
        _state.value = s
        return true
    }

    /** Ends turn [id] in [s]; an error goes back to Idle after a few seconds. */
    private suspend fun settle(id: Int, s: VoiceState) {
        if (!set(id, s) || s !is VoiceState.Error) return
        delay(ERROR_HOLD_MS)
        set(id, VoiceState.Idle)
    }

    private companion object {
        const val TAG = "CyberTickVoice"
        const val TTS_RATE = 24000 // the voice server's Diego
        const val ERROR_HOLD_MS = 3000L
        const val FOLLOW_UP_MS = 8000
        const val NEAR_END_FRAMES = 30 // 300 ms
        // §12bh: 1.5 s before the wake, the whole «Alexa» (the first stage fires 0.1-0.4 s after it ends)
        const val PRE_ROLL_FRAMES = 150
        const val WAKE2_PATH = "/v1/wake2"
        const val WAKE2_CLIP = Mic.RATE * 5 / 2 // 2.5 s
        // send to verdict; later is no. 1 s since §12av (Parakeet's second opinion, ~0.5 s on cyberhub): the question
        // waits in WAKE2_KEEP, at most NEAR_END_FRAMES + 100 frames < 150
        const val WAKE2_MS = 1000
        const val NOT_HEARD = "Non ho capito, ripeti?" // the bridge's own words for a dictation it could not use
        const val NOT_UNDERSTOOD = "Non ho capito" // shown, not said (§12bd)
        const val WAKE_TAIL_MS = 300 // the end of "Alexa" a turn may open on (§12bd: 13 nov 19:44 192 ms, 15 nov 18:50 128 ms)
        const val WAKE2_TAIL_MAX_MS = 640 // the longest tail measured after a second-stage yes: 576 ms (14 nov 17:15)
        const val WAKE_LOG_PATH = "/v1/wakelog"
        const val CHECK_AFTER_FRAMES = 30 // the clip of a checked wake ends 300 ms after it, as a near miss's does
        const val WAKE2_KEEP = 150 // 1.5 s of question kept meanwhile: past it the verdict is late anyway
        // How long a turn over a ring waits for words, the ring mute meanwhile: «stop» was tested up to 5 s after «Alexa» (3062: 10 s, or 3.5 s after the word's tail)
        const val RING_WAIT_MS = 6000
        const val TAIL_SURE_FRAMES = 60 // by 600 ms a tail would have been found (Utterance: 192 ms of lead, 300 of tail, 96 of gap)
    }
}

/**
 * The least ms between two clips sent to the second stage. 3 s for a detection that, refused, is a wake at once; 1 s when refused
 * it is [lost] (a near miss, or the old model under the home one). 6-19 dec (2081 sent, 3 s): of the 31 near misses refused 10 came
 * 1-2.9 s after the one before, as a repeated «Alexa» does; the others within 0.52 s, the same word.
 */
internal fun wake2Gap(lost: Boolean) = if (lost) 1000L else 3000L

internal enum class WakeVerdict { None, Wake, Ask, Quiet, Weak }

/** While a timer or alarm rings: any detection wakes at once (no second stage, no "word too quiet": the ring floods the mic). */
internal fun ringVerdict(ringing: Boolean, v: WakeVerdict) = if (ringing && v != WakeVerdict.None) WakeVerdict.Wake else v

/** The threshold while ringing: [RING_DROP] lower, not under [RING_MIN] (nor above [base] if that is already lower). */
internal fun ringThreshold(base: Float, ringing: Boolean) = if (ringing) minOf(base, maxOf(RING_MIN, base - RING_DROP)) else base
internal const val RING_DROP = 0.2f
internal const val RING_MIN = 0.6f

/**
 * §12az, what a detection at or above the threshold does. [rawMean]: the raw detector's mean, null while the Echo
 * speaks (or with no APM): then it always wakes, the word may cut the answer. [wordPeakDb]: the loudest raw peak of
 * the last second. 13-14 nov: the user's «Alexa» peaked at -29..-47.5 dBFS, the spontaneous wakes of the silent night
 * room at -53..-55 (APM's gain blowing up a faint noise, once the raw +12 dB too): under [MIN_WORD_PEAK_DB], nothing.
 * The APM detector alone (raw under the near miss) asks the second stage first, like a near miss.
 */
internal fun wakeVerdict(byRaw: Boolean, rawMean: Float?, wordPeakDb: Float, best: Float = 1f): WakeVerdict = when {
    rawMean == null -> WakeVerdict.Wake
    wordPeakDb < MIN_WORD_PEAK_DB -> WakeVerdict.Quiet
    !byRaw && rawMean < 0.4f -> WakeVerdict.Ask
    wordPeakDb < WEAK_WORD_DB && best < WEAK_WAKE -> WakeVerdict.Weak
    else -> WakeVerdict.Wake
}

/**
 * Giro 2, goal 2 ("over 0.85 when the word is dubious"): a weak word (under -42 dBFS) needs [WEAK_WAKE] to wake at once; under
 * it the second stage is asked first ([WakeVerdict.Weak]: no earcon unless it says yes, +0.13-0.7 s). On the 9 real «Alexa»
 * of 12-15 nov (bench at +12 dB) every one that reaches 0.85 has its word at -39.7 dBFS or louder (none touched); the talk
 * and TV clips that come closest are weak (0.82 at -46.4, 0.80 at -45.3, 0.77 at -50.8).
 */
internal const val WEAK_WORD_DB = -42f
internal const val WEAK_WAKE = 0.92f

internal const val MIN_WORD_PEAK_DB = -51f // the bridge's WAKE2_MIN_PEAK: same number, same reason

/**
 * §12bi, a home-model wake ([quiet]: the Echo silent; [rawHeard]: the raw mic was fed, so the word's loudness means something):
 * [WakeVerdict.Wake] at once, [WakeVerdict.Quiet] under [MIN_WORD_PEAK_DB] (nothing), [WakeVerdict.Weak] under [WEAK_WORD_DB]
 * or under the sure score [best] < 0.97 (the second stage first). While the Echo speaks always a wake: the word may cut the answer.
 */
internal fun homeVerdict(quiet: Boolean, rawHeard: Boolean, wordPeakDb: Float, best: Float = 1f): WakeVerdict = when {
    !quiet || !rawHeard -> WakeVerdict.Wake
    wordPeakDb < MIN_WORD_PEAK_DB -> WakeVerdict.Quiet
    wordPeakDb < WEAK_WORD_DB -> WakeVerdict.Weak
    best < com.cybertick.voice.wake.HomeShadow.SURE -> WakeVerdict.Weak // under the sure score (home_threshold < 0.97): the second stage first
    else -> WakeVerdict.Wake
}

/** §12bi: under the home model the old one never wakes by itself; what it hears (not too quiet) only asks the second stage. */
internal fun oldUnderHome(v: WakeVerdict) = if (v == WakeVerdict.Quiet || v == WakeVerdict.None) v else WakeVerdict.Ask

/**
 * §12bd, whether a first-stage wake (Echo quiet) is checked by the second stage while the turn listens. Clear-cut, and not
 * checked: both detectors over the threshold, the raw one at 0.95 or more, and a word at -36 dBFS or louder (the user near
 * the Echo; 12 nov 19:52 -29..-36). Anything else may be the TV or a voice in the room (15 nov: 5 such wakes, 3 answered
 * aloud). Every quiet wake is checked; only with `wake_check: true` does a dubious one's no end the turn (giro 2: in the
 * shadow by default, since a wrong no is an earcon and then silence, and the no has never been measured on real wakes).
 */
internal fun wakeDubious(apmMean: Float, rawMean: Float, threshold: Float, wordPeakDb: Float) =
    !(apmMean >= threshold && rawMean >= 0.95f && wordPeakDb >= -36f)

// «Alexa» as the STT writes it: the one list for every rule here (the bridge's is in intents.py).
private const val WAKE_NAMES = "alexa|alex|alessa|alessia|alexia|aleksa|alexi"
private val WAKE_WORDS = Regex("""^\W*(($WAKE_NAMES)\W*)+$""", RegexOption.IGNORE_CASE)

/**
 * §12bh: the pre-roll's transcript after its wake word, when the word comes within its first four words («Alexa, che ore sono»,
 * «poi Alexa stop»); null without one (a spontaneous wake: the talk before it is no question) or with nothing after it.
 */
private val WAKE_LEAD = Regex("""^[\W_]*(?:[\p{L}\p{N}']+[\W_]+){0,3}?(?:(?:ehi|hey|ok|okay)[\W_]+)?(?:(?:$WAKE_NAMES)(?![\p{L}\p{N}'])[\W_]*)+""", RegexOption.IGNORE_CASE)

internal fun afterWakeWord(text: String): String? = WAKE_LEAD.find(text)?.let { text.substring(it.range.last + 1).takeIf { t -> t.isNotBlank() } }

/** What a «stop» said over a ring is about: the timers, the alarm, or whatever rang. */
enum class StopTarget { Any, Timer, Alarm }

/** Null: it names both and not clearly which («lascia la sveglia e il timer»), so nothing may stop. */
internal fun ringTarget(text: String): StopTarget? {
    val t = plainWords(text)
    fun one(s: String): StopTarget? { // the only one [s] names
        val timer = TIMER_WORD.containsMatchIn(s); val alarm = ALARM_WORD.containsMatchIn(s)
        return if (timer == alarm) null else if (timer) StopTarget.Timer else StopTarget.Alarm
    }
    if (!TIMER_WORD.containsMatchIn(t) && !ALARM_WORD.containsMatchIn(t)) return StopTarget.Any
    SPARED.find(t)?.let { m -> // «ferma la sveglia ma lascia il timer», «ferma tutto tranne la sveglia»
        val before = t.substring(0, m.range.first)
        one(before)?.let { return it }
        if (TIMER_WORD.containsMatchIn(before) || !STOP_WORD.containsMatchIn(before)) return null
        return when (one(t.substring(m.range.last + 1))) { StopTarget.Timer -> StopTarget.Alarm; StopTarget.Alarm -> StopTarget.Timer; else -> null }
    }
    one(t)?.let { return it }
    return if (BUT.containsMatchIn(t)) one(t.substringBefore(" ma ")) else StopTarget.Any
}
private val TIMER_WORD = Regex("""\btimer\b""")
private val ALARM_WORD = Regex("""\bsvegli[ae]\b""")
private val SPARED = Regex("""\b(?:tranne|lasci\p{L}*|ma non)\b""")
private val BUT = Regex("""\bma\b""")
private val STOP_WORD = Regex("""\b(?:stop|ferm|spegn|speng|basta|silenz|zitt)""")

/**
 * Whether the wake that opened the turn was a strong one: its mean reached the sure score ([frame]'s argument: the home model's
 * SURE, or [WEAK_WAKE] for the old one) within 300 ms. Not the score it woke at: over a ring that is taken as it crosses 0.6.
 * Synthetic voices, 19 dec: 71 of 77 true «Alexa» are strong, and 31 of 41 false wakes too (27 of them «al lesso»).
 */
internal class WakePeak {
    @Volatile private var left = 0
    @Volatile var strong = false
        private set
    fun start() { strong = false; left = 30 }
    fun frame(sure: Boolean) { if (left > 0) { left--; if (sure) strong = true } }
}

/** Whether [text] surely speaks to the ring: [called] (the wake word is in the words, or a tap or the second stage vouches for it), or it names the timer or the alarm. */
internal fun mayStop(text: String, called: Boolean): Boolean = ringTarget(text).let { it != null && (called || it != StopTarget.Any) }

/**
 * A plain stop. With no wake word in the words (the STT misheard 5 «Alexa» of 18) it still counts: after a [strong] wake for
 * whatever rang, after a weak one for the timers only, so a false wake and the TV's «basta» never end an alarm.
 */
internal fun dispatchTimerStop(text: String, injected: Boolean, current: Boolean, called: Boolean, strong: Boolean, stop: (StopTarget) -> Boolean): Boolean {
    if (!current || injected || !isTimerStop(text)) return false
    return stop(if (mayStop(text, called)) ringTarget(text) ?: return false else if (strong) StopTarget.Any else StopTarget.Timer)
}

/** The model's `stop` tool for the words [text]: whether it ended a ring. */
internal fun toolStop(text: String, called: Boolean, stop: (StopTarget) -> Boolean): Boolean =
    mayStop(text, called) && !keepsRing(text) && ringTarget(text)?.let(stop) == true

/** What the `stop` tool answers; null when nothing rang. Only «stopped …» makes the bridge say "Ok." (replies.py): never with a ring still on. */
internal fun stopResult(stopped: Boolean, ringing: Boolean): String? = when {
    ringing -> if (stopped) "one ring ended, but another timer or alarm is still ringing" else "nothing was stopped: the timer or alarm is still ringing"
    stopped -> "stopped the ringing and anything playing"
    else -> null
}

/** The turn a device tool runs for: its words, and what they may stop. */
internal class TurnRing(val text: String, val called: Boolean, val stop: (StopTarget) -> Boolean) : kotlin.coroutines.AbstractCoroutineContextElement(TurnRing) {
    companion object Key : kotlin.coroutines.CoroutineContext.Key<TurnRing>
}

// The words the bridge also stops on (intents.py _STOP), less those about something else that plays: keep them and RingCommandTest's lists in step.
private val TIMER_STOP = Regex("""(?:stop|stoppa|ferma|fermati|fermalo|basta|silenzio|zitto|spegnilo|spegni|spengi)(?: (?:(?:il )?timer|(?:la )?sveglia))?""")
private val ANY_WAKE = Regex("""\b(?:$WAKE_NAMES)\b""")
private val REPEATED = Regex("""\b((?:\S+ ){0,2}?\S+)(?: \1)+\b""")
private val NOT_THE_WAKE = Regex("""\bnon (?!si (?:ferm|spegn|speng))(?:\S+ )*?(?:$WAKE_NAMES)\b""")
private val NOT_THE_RING = Regex("""\b(?:musica|radio|canzon[ei]|podcast)\b|\bnon (?!si )(?:\S+ )?(?:stop|ferm|spegn|speng|basta|silenz)""")

/** A "non" counts in its own sentence only: «Non lo so. Alexa, stop» is an order. */
private fun sentences(text: String) = text.split('.', '!', '?').map(::plainWords).filter { it.isNotEmpty() }

private fun plainWords(text: String) = text.lowercase().replace(Regex("""[^\p{L}\p{N}]+"""), " ").trim()

/** «Non Alexa, stop», «non ho detto Alexa, stop»: a "non" before the wake word, and what follows it is no order. */
internal fun notTheWake(text: String) = sentences(text).any(NOT_THE_WAKE::containsMatchIn)

/** Whether [text] is a plain order to stop the ring: the wake word, wherever it is, and repeated words do not count. [whole]: what it was taken from ([notTheWake]). */
internal fun isTimerStop(text: String, whole: String = text): Boolean {
    fun stops(t: String) = TIMER_STOP.matches(REPEATED.replace(plainWords(ANY_WAKE.replace(plainWords(t), " ")), "$1"))
    return !notTheWake(whole) && (stops(text) || afterWakeWord(text)?.let(::stops) == true ||
        sentences(text).lastOrNull()?.let { saysWake(it) && stops(it) } == true) // «Alexa, non si ferma. Alexa, stop»
}

internal fun saysWake(text: String) = ANY_WAKE.containsMatchIn(plainWords(text))

/** Words about something else that plays, or against stopping: whoever answers them, the ring goes on. */
internal fun keepsRing(text: String) = notTheWake(text) || sentences(text).any(NOT_THE_RING::containsMatchIn)

/**
 * Why the ring is mute, null when it sounds: while the turn listens and its words are read (so «stop» is heard and ends it with
 * no more ring), and while the Echo speaks. Once the words are no stop ([notAStop]) it sounds again, the answer still to come.
 */
internal fun ringMute(s: VoiceState, notAStop: Boolean): String? = when {
    s == VoiceState.Listening -> "listening"
    s == VoiceState.Speaking -> "speaking"
    s == VoiceState.Thinking && !notAStop -> "reading the words"
    else -> null
}

/** A wake's pre-roll ([take]): not over an answer ([quiet] false), whose own words are in it, unless a ring is on: then «Alexa stop» in one breath needs it. */
internal fun preRollIf(quiet: Boolean, ringing: Boolean, take: () -> ShortArray?): ShortArray? = if (quiet || ringing) take() else null

/** §12bh: the last [count] frames of [ring] that end [before] frames before frame [at] (fewer at the start), as one array. */
internal fun ringTail(ring: Array<ShortArray>, at: Long, before: Int, count: Int): ShortArray? {
    val n = minOf(count.toLong(), at - before, (ring.size - before).toLong()).toInt()
    if (n <= 0) return null
    val f = ring[0].size
    val out = ShortArray(n * f)
    for (k in 0 until n) ring[((at - before - n + k) % ring.size).toInt()].copyInto(out, k * f)
    return out
}

/** §12bd: a transcript that is only the wake word («Alex», «Alexa. Alexa»): no question. */
internal fun isWakeWordOnly(text: String) = WAKE_WORDS.matches(text)

/** Giro 3: the wake word alone, or a held tail heard as the question with no words: listen once more (with the earcon), not a silent end. */
internal fun noQuestion(text: String, tailHeard: Boolean) = isWakeWordOnly(text) || tailHeard && text.isBlank()

internal enum class NotHeard { None, Shown, Spoken }

/**
 * §12bd, what an empty transcript gets. Under 1 s of speech: nothing (sighs, clicks). From 1 s: "Non ho capito" on the
 * screen. Said aloud, and listening again, only when it sounds like the user talking to the Echo: one run of speech, at
 * least 60% of it sure (VAD >= 0.9) and a peak at -15 dBFS or louder. On the live turns of 12-15 nov (the app's VAD on the
 * WAVs, STT-ANALYSIS-1116): the user's commands are 0.57-1.0 sure and peak -15..0, TV and voices 0.0-0.64 and often in
 * pieces; this speaks on 1 of the 1 empty turns with real speech that long and on 0 of the noise ones.
 * Giro 2: and only when [userThere] (a tap, a second-stage yes or the first-stage check's yes): a TV 6 dB louder than the
 * loudest one measured passes the voice test (13 nov 16:22: sure 0.63, peak -20.6), not the wake word check.
 */
internal fun notHeard(speechMs: Int, sureMs: Int, segments: Int, peakDb: Float, userThere: Boolean): NotHeard = when {
    speechMs < 1000 -> NotHeard.None
    userThere && segments == 1 && sureMs >= speechMs * 0.6f && peakDb >= -15f -> NotHeard.Spoken
    else -> NotHeard.Shown
}

/** §12bd-bridge: the bridge's empty answer, no error and no device tool run: the text was noise (a dictation's is its own). */
internal fun noiseAnswer(failed: String?, reply: String, toolsRan: Boolean, followUp: Boolean) =
    failed == null && reply.isBlank() && !toolsRan && !followUp

/** 11 dec: after "Non ho capito" or the timer's "Di quanti minuti?" the mic opens once more, no wake word (like the original Echo); a follow-up never chains. */
internal fun asksAgain(reply: String, followUp: Boolean, sure: Boolean = true) =
    !followUp && ((sure && reply.startsWith("Non ho capito")) || reply.startsWith("Di quanti minuti")) // sure: the wake word was verified (a TV line is not asked twice)

/** Whether the wake word (or a tap) begins a new turn now: while Thinking it cuts the request in flight (a hung bridge could not be cancelled), only Listening ignores it. */
internal fun VoiceState.startsTurn() = this != VoiceState.Listening

/** Whether a tap on the mic, Boxy or the panel (or Back) stops the turn now: Listening, Thinking and Speaking. */
fun VoiceState.cancellable() = this == VoiceState.Listening || this == VoiceState.Thinking || this == VoiceState.Speaking

/** Keeps the process allowed to record while CyberTick is not on top; [VoicePipeline] runs the audio. */
internal class VoiceService : Service() {
    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Assistente vocale", NotificationManager.IMPORTANCE_MIN))
        val n = Notification.Builder(this, CHANNEL)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("In ascolto di \"Alexa\"")
            .setOngoing(true)
            .build()
        startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE)
        return START_NOT_STICKY
    }

    private companion object {
        const val CHANNEL = "cybertick-voice"
    }
}
