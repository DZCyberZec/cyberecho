package com.cybertick.voice

import org.junit.Assert.assertEquals
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.launch
import org.junit.Test

class VoicePipelineTest {
    // A ring floods the mic: lower thresholds (never under 0.6, exact restore), every detection wakes, no second stage.
    @Test fun aRingMakesTheWakeWordEasierAndSkipsTheSecondStage() {
        assertEquals(0.85f - 0.2f, ringThreshold(0.85f, true), 1e-6f)
        assertEquals(0.77f, ringThreshold(0.97f, true), 1e-6f)
        assertEquals(0.6f, ringThreshold(0.7f, true), 1e-6f)
        assertEquals(0.5f, ringThreshold(0.5f, true), 1e-6f) // already under the floor: not raised
        assertEquals(0.93f, ringThreshold(0.93f, false), 0f) // restored exactly
        for (v in listOf(WakeVerdict.Quiet, WakeVerdict.Ask, WakeVerdict.Weak, WakeVerdict.Wake)) assertEquals(WakeVerdict.Wake, ringVerdict(true, v))
        assertEquals(WakeVerdict.None, ringVerdict(true, WakeVerdict.None))
        assertEquals(WakeVerdict.Quiet, ringVerdict(false, WakeVerdict.Quiet))
        assertEquals(WakeVerdict.Ask, ringVerdict(false, WakeVerdict.Ask))
    }

    // A hung bridge keeps the turn "Thinking": the wake word must be able to cut it (it only used to be ignored while Listening or Thinking).
    @Test fun theWakeWordCutsAThinkingTurnButNotAListeningOne() {
        assertEquals(
            listOf(true, false, true, true, true),
            listOf(VoiceState.Idle, VoiceState.Listening, VoiceState.Thinking, VoiceState.Speaking, VoiceState.Error("x")).map { it.startsTurn() },
        )
    }

    // §12az, the real wakes of 13-14 nov: the night's spontaneous ones are dropped, the user's «Alexa» still wakes.
    @Test fun quietWakesAreDroppedAndApmAloneAsksTheSecondStage() {
        assertEquals(WakeVerdict.Quiet, wakeVerdict(byRaw = true, rawMean = 0.91f, wordPeakDb = -53.8f)) // 14 nov 23:11
        assertEquals(WakeVerdict.Quiet, wakeVerdict(byRaw = false, rawMean = 0.03f, wordPeakDb = -55.3f)) // 23:21
        assertEquals(WakeVerdict.Wake, wakeVerdict(byRaw = true, rawMean = 0.93f, wordPeakDb = -36f)) // 12 nov 19:52, 5 of 5
        assertEquals(WakeVerdict.Wake, wakeVerdict(byRaw = true, rawMean = 0.95f, wordPeakDb = -47.5f)) // the quietest real word, a sure score
        assertEquals(WakeVerdict.Ask, wakeVerdict(byRaw = false, rawMean = 0.2f, wordPeakDb = -40f))
        assertEquals(WakeVerdict.Wake, wakeVerdict(byRaw = false, rawMean = 0.6f, wordPeakDb = -40f)) // raw near too
        assertEquals(WakeVerdict.Wake, wakeVerdict(byRaw = false, rawMean = null, wordPeakDb = -70f)) // Echo speaking: barge-in
    }

    // §12bi, wake_model "home": the user's 10 «Alexa» of 23 nov 13:14-13:20 (word -16..-32 dBFS) wake at once; the night's
    // quiet noise (-55 dBFS) wakes nothing; a weak word asks the second stage first; while the Echo speaks it always cuts in.
    @Test fun theHomeModelWakesOnAClearWordAndChecksOnlyTheBorderlineOnes() {
        assertEquals(WakeVerdict.Wake, homeVerdict(quiet = true, rawHeard = true, wordPeakDb = -16.4f)) // 13:14:25
        assertEquals(WakeVerdict.Wake, homeVerdict(quiet = true, rawHeard = true, wordPeakDb = -31.6f)) // 13:14:53, the quietest
        assertEquals(WakeVerdict.Weak, homeVerdict(quiet = true, rawHeard = true, wordPeakDb = -46f))
        assertEquals(WakeVerdict.Quiet, homeVerdict(quiet = true, rawHeard = true, wordPeakDb = -55.5f)) // like 22 nov 22:20
        assertEquals(WakeVerdict.Wake, homeVerdict(quiet = false, rawHeard = false, wordPeakDb = -70f)) // barge-in
        // home_threshold 0.80: 13:33:03 (0.82, -27 dBFS) and 13:20:01 (0.91) ask the second stage first; 0.98 at once
        assertEquals(WakeVerdict.Weak, homeVerdict(quiet = true, rawHeard = true, wordPeakDb = -27f, best = 0.82f))
        assertEquals(WakeVerdict.Weak, homeVerdict(quiet = true, rawHeard = true, wordPeakDb = -25.4f, best = 0.909f))
        assertEquals(WakeVerdict.Wake, homeVerdict(quiet = true, rawHeard = true, wordPeakDb = -25.4f, best = 0.98f))
        assertEquals(WakeVerdict.Wake, homeVerdict(quiet = false, rawHeard = false, wordPeakDb = -25f, best = 0.82f)) // barge-in
        // the old model under it never wakes by itself: its detections only ask the second stage, quiet ones still nothing
        assertEquals(listOf(WakeVerdict.Ask, WakeVerdict.Ask, WakeVerdict.Ask, WakeVerdict.Quiet, WakeVerdict.None),
            listOf(WakeVerdict.Wake, WakeVerdict.Weak, WakeVerdict.Ask, WakeVerdict.Quiet, WakeVerdict.None).map(::oldUnderHome))
    }

    // Giro 2, goal 2: a weak word under 0.92 asks the second stage first; the 3 real «Alexa» that reach 0.85 (bench +12 dB) still wake at once.
    @Test fun aWeakWordUnderASureScoreAsksTheSecondStageFirst() {
        assertEquals(WakeVerdict.Wake, wakeVerdict(byRaw = true, rawMean = 0.899f, wordPeakDb = -39.7f, best = 0.899f)) // 13 nov 19:23
        assertEquals(WakeVerdict.Wake, wakeVerdict(byRaw = true, rawMean = 0.938f, wordPeakDb = -32.8f, best = 0.938f)) // 14 nov 11:32
        assertEquals(WakeVerdict.Wake, wakeVerdict(byRaw = true, rawMean = 0.968f, wordPeakDb = -36.4f, best = 0.968f)) // 15 nov 11:33
        assertEquals(WakeVerdict.Weak, wakeVerdict(byRaw = true, rawMean = 0.86f, wordPeakDb = -46.4f, best = 0.86f)) // like 13 nov 13:19 talk (0.82)
        assertEquals(WakeVerdict.Weak, wakeVerdict(byRaw = true, rawMean = 0.87f, wordPeakDb = -50.8f, best = 0.87f))
        assertEquals(WakeVerdict.Wake, wakeVerdict(byRaw = true, rawMean = 0.93f, wordPeakDb = -46f, best = 0.93f))
        assertEquals(WakeVerdict.Quiet, wakeVerdict(byRaw = true, rawMean = 0.86f, wordPeakDb = -52f, best = 0.86f))
    }

    // §12bh: the pre-roll's STT hears «Alexa» too; its text counts only after the word, which must come within its first words
    // (else it is the talk before a spontaneous wake, and the plain STT's text is used). 16-22 nov replays: «Alexa, accendi cucina»
    // (plain STT: empty), «Alexa Alexa, imposta un timer» (plain: «Alex, imposta…»), «Adesso basta» (no word: plain, empty).
    @Test fun thePreRollsTextCountsOnlyAfterTheWakeWord() {
        assertEquals("che ore sono?", afterWakeWord("Alexa, che ore sono?"))
        assertEquals("accendi cucina", afterWakeWord("Alexa, accendi cucina"))
        assertEquals("imposta un timer di cinque minuti", afterWakeWord("Alexa Alexa, imposta un timer di cinque minuti"))
        assertEquals("stop", afterWakeWord("poi Alexa stop"))
        assertEquals("perché piove?", afterWakeWord("Ehi Alexa, perché piove?"))
        assertEquals("chiama Alessia", afterWakeWord("Alexa chiama Alessia"))
        assertEquals("posta quattro minuti", afterWakeWord("Alex posta quattro minuti"))
        assertEquals(null, afterWakeWord("Adesso basta")) // a spontaneous wake: the talk before it
        assertEquals(null, afterWakeWord("Alessandro, allora cosa tende")) // a name is no wake word
        assertEquals(null, afterWakeWord("uno due tre quattro Alexa stop")) // too far in: not the word that woke it
        assertEquals(null, afterWakeWord("Alexa")) // the word alone: the plain text decides, as before
        assertEquals(null, afterWakeWord("Alexa. Alexa"))
        assertEquals(null, afterWakeWord(""))
    }

    // §12bh: the pre-roll is the frames before the wake (or before a near miss's kept frames), oldest first, fewer at the start.
    @Test fun thePreRollIsTheFramesBeforeTheWake() {
        val ring = Array(5) { ShortArray(2) }
        for (n in 0 until 7) ring[n % 5].fill(n.toShort())
        assertEquals(listOf<Short>(4, 4, 5, 5, 6, 6), ringTail(ring, at = 7, before = 0, count = 3)!!.toList())
        assertEquals(listOf<Short>(2, 2, 3, 3, 4, 4), ringTail(ring, at = 7, before = 2, count = 3)!!.toList())
        assertEquals(listOf<Short>(2, 2, 3, 3, 4, 4, 5, 5, 6, 6), ringTail(ring, at = 7, before = 0, count = 9)!!.toList()) // the ring's size at most
        assertEquals(listOf<Short>(0, 0, 1, 1), ringTail(Array(5) { i -> ShortArray(2) { i.toShort() } }, at = 2, before = 0, count = 3)!!.toList())
        assertEquals(null, ringTail(ring, at = 0, before = 0, count = 3))
    }

    // §12bd: only the wake word is no question; a command with it is.
    @Test fun onlyTheWakeWordIsNoQuestion() {
        listOf("Alex", "Alexa.", "Alexa. Alexa", "alessia?", " Alexia ").forEach { assertEquals(it, true, isWakeWordOnly(it)) }
        listOf("Alexa stop", "Alessia ha chiamato", "", "che ore sono").forEach { assertEquals(it, false, isWakeWordOnly(it)) }
        // giro 3: a held tail heard as the question with no words listens once more, like «Alex»; an empty turn without it does not
        assertEquals(true, noQuestion("", tailHeard = true))
        assertEquals(false, noQuestion("", tailHeard = false))
        assertEquals(false, noQuestion("stop", tailHeard = true))
        assertEquals(true, noQuestion("Alex", tailHeard = false))
    }

    // §12bd, numbers of the 12-15 nov empty turns (app VAD on the WAVs): the user's voice is said, TV and noise only shown;
    // giro 2: said only when someone surely called (tap, second-stage yes, check yes), so a TV 6 dB louder is still only shown.
    @Test fun emptyTurnsAreToldOnlyWhenItSoundsLikeTheUser() {
        assertEquals(NotHeard.None, notHeard(speechMs = 928, sureMs = 800, segments = 1, peakDb = -23.4f, userThere = true)) // under 1 s
        assertEquals(NotHeard.Spoken, notHeard(speechMs = 1984, sureMs = 1344, segments = 1, peakDb = -10.5f, userThere = true)) // 15 nov 18:50, real speech
        assertEquals(NotHeard.Shown, notHeard(speechMs = 1984, sureMs = 1344, segments = 1, peakDb = -10.5f, userThere = false)) // same, no one confirmed
        assertEquals(NotHeard.Shown, notHeard(speechMs = 1376, sureMs = 864, segments = 1, peakDb = -20.6f, userThere = true)) // 13 nov 16:22, TV
        // giro 3 (tester): 12 nov 19:19, very likely TV/noise (large-v3 «Grazie.», nsp 0.75), passes the voice test: only userThere stops it
        assertEquals(NotHeard.Spoken, notHeard(speechMs = 2464, sureMs = 1856, segments = 1, peakDb = -11.4f, userThere = true))
        assertEquals(NotHeard.Shown, notHeard(speechMs = 2464, sureMs = 1856, segments = 1, peakDb = -11.4f, userThere = false))
        assertEquals(NotHeard.Shown, notHeard(speechMs = 1376, sureMs = 864, segments = 1, peakDb = -14.6f, userThere = false)) // that TV +6 dB
        assertEquals(NotHeard.Shown, notHeard(speechMs = 1824, sureMs = 64, segments = 1, peakDb = 0f, userThere = true)) // 13 nov 19:25, noise
        assertEquals(NotHeard.Shown, notHeard(speechMs = 4544, sureMs = 1920, segments = 2, peakDb = -7.4f, userThere = true)) // 14 nov 11:00, voices
    }

    // §12bd-bridge: an empty answer with no error, no tool run and no dictation is the bridge's "noise" (then notHeard decides).
    @Test
    fun theMicOpensOnceMoreAfterAQuestionOrAMiss() {
        assertEquals(true, asksAgain("Non ho capito.", followUp = false))
        assertEquals(true, asksAgain("Di quanti minuti?", followUp = false))
        assertEquals(false, asksAgain("Non ho capito.", followUp = true)) // no chain: a TV could keep it going
        assertEquals(false, asksAgain("Avviato un timer di 5 minuti.", followUp = false))
        assertEquals(false, asksAgain("Non ho capito.", followUp = false, sure = false)) // an unverified wake (a TV line) is not asked twice
        assertEquals(true, asksAgain("Di quanti minuti?", followUp = false, sure = false))
    }

    @Test fun theBridgesEmptyAnswerIsNoiseOnlyWithoutToolsOrErrors() {
        assertEquals(true, noiseAnswer(failed = null, reply = "", toolsRan = false, followUp = false))
        assertEquals(true, noiseAnswer(failed = null, reply = "  ", toolsRan = false, followUp = false))
        assertEquals(false, noiseAnswer(failed = null, reply = "", toolsRan = true, followUp = false)) // a light read, said nothing
        assertEquals(false, noiseAnswer(failed = "Il server non risponde", reply = "", toolsRan = false, followUp = false))
        assertEquals(false, noiseAnswer(failed = null, reply = "Sono le 3", toolsRan = false, followUp = false))
        assertEquals(false, noiseAnswer(failed = null, reply = "", toolsRan = false, followUp = true)) // a dictation's own
    }

    // §12bd: only a loud, sure, double wake is not dubious (giro 2: all are checked, only a dubious one's no may end the turn, and only with wake_check).
    @Test fun unclearFirstStageWakesAreChecked() {
        assertEquals(false, wakeDubious(apmMean = 0.9f, rawMean = 0.97f, threshold = 0.85f, wordPeakDb = -30f))
        assertEquals(true, wakeDubious(apmMean = 0.5f, rawMean = 0.93f, threshold = 0.85f, wordPeakDb = -33f))
        assertEquals(true, wakeDubious(apmMean = 0.9f, rawMean = 0.97f, threshold = 0.85f, wordPeakDb = -45f))
        assertEquals(true, wakeDubious(apmMean = 0.87f, rawMean = 0.2f, threshold = 0.85f, wordPeakDb = -30f))
    }

    // Tap to stop: Listening, Thinking and Speaking are cancelled (to Idle, never to Error); Idle and an Error's hold are left alone.
    @Test fun aTapStopsAnActiveTurnQuietly() {
        assertEquals(
            listOf(false, true, true, true, false),
            listOf(VoiceState.Idle, VoiceState.Listening, VoiceState.Thinking, VoiceState.Speaking, VoiceState.Error("x")).map { it.cancellable() },
        )
    }

    // After a cancel while Listening the turn job is dead before it reaches STT and the bridge: no request is sent (pattern of runTurn).
    @Test fun cancelWhileListeningSendsNoRequest() = kotlinx.coroutines.runBlocking {
        val frames = kotlinx.coroutines.channels.Channel<ShortArray>(kotlinx.coroutines.channels.Channel.UNLIMITED)
        var sent = 0
        val turn = launch(kotlinx.coroutines.Dispatchers.Default) {
            for (f in frames) { /* the VAD loop: waiting for speech */ }
            sent++ // the request to STT / the bridge comes only after the question ends
        }
        turn.cancelAndJoin()
        assertEquals(0, sent)
    }
}
