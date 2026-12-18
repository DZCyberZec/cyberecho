package it.cyberzec.cybertick.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class HitTest {
    // The alarm day chips are 80 tall: their tap area is 88 (Hit88), and wider or taller controls keep their own size.
    @Test fun tapBoxIsNeverBelow88() {
        assertEquals(97 to 88, hitSize(97, 80, 88))
        assertEquals(88 to 88, hitSize(50, 50, 88))
        assertEquals(300 to 120, hitSize(300, 120, 88))
    }
}
