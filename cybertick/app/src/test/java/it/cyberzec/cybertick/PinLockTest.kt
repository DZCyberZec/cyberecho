package it.cyberzec.cybertick

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class PinLockTest {
    private val store = HashMap<String, String>()
    private var now = 1_000_000L
    private val pin = PinLock({ store[it] }, { k, v -> if (v == null) store.remove(k) else store[k] = v }, { now })

    @Test fun setThenCheck() {
        assertFalse(pin.isSet)
        assertFalse(pin.check("1234"))
        pin.set("1234")
        assertTrue(pin.isSet)
        assertTrue(pin.check("1234"))
        assertFalse(pin.check("1235"))
        assertFalse(pin.check("12345"))
    }

    @Test fun onlyASaltedHashIsStored() {
        pin.set("482916")
        val saved = store.getValue(PinLock.KEY)
        assertFalse("482916" in saved)
        val other = HashMap<String, String>()
        PinLock({ other[it] }, { k, v -> other[k] = v!! }).set("482916")
        assertNotEquals(saved, other.getValue(PinLock.KEY)) // random salt
    }

    @Test fun formatIsFourToSixDigits() {
        listOf("123", "1234567", "12a4", "", "12 34").forEach { assertThrows(IllegalArgumentException::class.java) { pin.set(it) } }
        listOf("1234", "00000", "987654").forEach { assertTrue(it, PinLock.valid(it)) }
    }

    @Test fun fiveWrongTriesLockFor30s() {
        pin.set("2468")
        repeat(PinLock.MAX_FAILS) { assertFalse(pin.check("0000")) }
        assertEquals(PinLock.LOCK_MS, pin.waitMs())
        assertFalse(pin.check("2468")) // even the right one, while locked
        now += PinLock.LOCK_MS
        assertEquals(0L, pin.waitMs())
        assertTrue(pin.check("2468"))
    }

    @Test fun resetForgetsIt() {
        pin.set("1357"); pin.reset()
        assertFalse(pin.isSet)
        assertFalse(PinLock.KEY in store)
    }
}
