package it.cyberzec.cybertick.ui

import com.cybertick.voice.Route
import com.cybertick.voice.VoiceState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BoxyTest {
    @Test fun voiceStatesPickTheFace() {
        assertEquals(BoxyMood.Listening, boxyMood(VoiceState.Listening, null, false))
        assertEquals(BoxyMood.Thinking, boxyMood(VoiceState.Thinking, VoiceState.Listening, false))
        assertEquals(BoxyMood.Talking, boxyMood(VoiceState.Speaking, VoiceState.Thinking, true))
        assertEquals(BoxyMood.Error, boxyMood(VoiceState.Error("timeout"), null, false))
    }

    @Test fun afterTheTurn() {
        assertEquals(BoxyMood.Happy, boxyMood(VoiceState.Idle, VoiceState.Speaking, false))
        assertEquals(BoxyMood.Error, boxyMood(VoiceState.Idle, VoiceState.Error("x"), false))
        assertEquals(BoxyMood.Idle, boxyMood(VoiceState.Idle, VoiceState.Listening, false)) // nothing heard
        assertEquals(BoxyMood.Idle, boxyMood(VoiceState.Idle, null, false))
        assertEquals(BoxyMood.Sleeping, boxyMood(VoiceState.Idle, null, true))
        assertEquals(BoxyMood.Happy, boxyMood(VoiceState.Idle, VoiceState.Speaking, true)) // a night answer still ends happy
    }

    // §12p: a badge only for ChatGPT or a web search, and only while Boxy thinks or talks; local or unknown (older bridge): none.
    @Test fun theRouteBadgeShowsWhereTheAnswerComesFrom() {
        val th = VoiceState.Thinking; val sp = VoiceState.Speaking
        assertEquals(listOf(null, null, "ChatGPT", "Cerco su internet…"), Route.entries.map { routeLabel(it, th) })
        assertEquals(listOf(null, null, "ChatGPT", "Da internet"), Route.entries.map { routeLabel(it, sp) })
        for (p in listOf(VoiceState.Idle, VoiceState.Listening, VoiceState.Error("x"))) assertEquals(null, routeLabel(Route.Gpt, p))
    }

    @Test fun answersSplitIntoPages() {
        assertEquals(listOf("Avviato un timer di 5 minuti."), replyPages("Avviato un timer di 5 minuti."))
        val long = "Domani a Senigallia pioverà quasi tutto il giorno, con un massimo di venti gradi. " +
            "Il vento girerà da nord nel pomeriggio e la sera sarà più fresca, intorno ai dodici gradi. Porta l'ombrello."
        val pages = replyPages(long)
        assertTrue(pages.size >= 2)
        assertTrue(pages.all { it.length <= 120 })
        assertEquals(long, pages.joinToString(" "))
        assertTrue(pages[0].endsWith(".")) // breaks at a sentence end
        assertEquals(listOf(""), replyPages(""))
    }
}
