package com.cybertick.voice.llm

import org.junit.Assert.assertEquals
import org.junit.Test

class ClausesTest {
    private fun cut(vararg deltas: String): List<String> {
        val out = ArrayList<String>()
        Clauses { out += it }.apply { deltas.forEach(::add); finish() }
        return out
    }

    @Test fun streamedTextIsCutAtSentencesAndLongClauses() {
        assertEquals(listOf("Sì, puoi congelare il pane fresco:", "avvolgilo bene e consumalo entro tre mesi."),
            cut("Sì", ", puoi congelare", " il pane fresco: avvolgilo", " bene e consumalo entro tre mesi."))
        assertEquals(listOf("Soffriggi cipolla, carota e sedano tritati,", "poi rosola la carne.", "Cuoci due ore."),
            cut("Soffriggi cipolla, carota e sedano tritati, poi", " rosola la carne. Cuoci", " due ore."))
    }

    @Test fun shortBitsAndNumbersStayWhole() {
        assertEquals(listOf("Sì, circa 2.5 chili."), cut("Sì, circa", " 2.5 chili."))
        assertEquals(listOf("È Canberra."), cut("È ", "Canberra."))
    }

    // A reply that comes in one go (the bridge's own) is one piece: the server cuts and prefetches it itself.
    @Test fun oneGoStaysOnePiece() {
        assertEquals(listOf("Domani a Senigallia pioggia. Massima 14 e minima 8 gradi."), cut("Domani a Senigallia pioggia. Massima 14 e minima 8 gradi."))
        assertEquals(emptyList<String>(), cut())
    }
}
