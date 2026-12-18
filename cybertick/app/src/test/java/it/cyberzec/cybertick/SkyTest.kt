package it.cyberzec.cybertick

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId

class SkyTest {
    private val rise = 1_794_376_920L // 07:02 Rome, 2026-11-11
    private val set = 1_794_411_960L  // 16:46

    @Test fun phaseBoundariesMatchServer() {
        assertEquals("night", Sky.phase(rise - 1801, rise, set))
        assertEquals("dawn", Sky.phase(rise - 1800, rise, set))
        assertEquals("dawn", Sky.phase(rise + 7199, rise, set))
        assertEquals("day", Sky.phase(rise + 7200, rise, set))
        assertEquals("day", Sky.phase(set - 3601, rise, set))
        assertEquals("dusk", Sky.phase(set - 3600, rise, set))
        assertEquals("dusk", Sky.phase(set + 1799, rise, set))
        assertEquals("night", Sky.phase(set + 1800, rise, set))
    }

    @Test fun kindFromWmoCode() {
        assertEquals("cloudy", Sky.kind(null))
        listOf(0, 1, 2).forEach { assertEquals("clear", Sky.kind(it)) }
        listOf(3, 45, 48, 71, 75, 85).forEach { assertEquals("cloudy", Sky.kind(it)) }
        listOf(51, 61, 67, 80, 82, 95, 99).forEach { assertEquals("rain", Sky.kind(it)) }
    }

    @Test fun paletteTableAndRainFallback() {
        assertEquals(0xFF0E3F6E.toInt(), Sky.colors("day", "clear")[0])
        assertEquals(0xFF0B1018.toInt(), Sky.colors("night", "rain")[0])
        assertEquals(0xFF151E2A.toInt(), Sky.colors("dusk", "rain")[0]) // dawn/day/dusk rain share DAY_RAIN
        assertEquals(Sky.colors("day", "cloudy").toList(), Sky.colors("day", "snow").toList())
    }

    @Test fun fallbackSunIsSevenToFiveLocal() {
        val (r, s) = Sky.fallbackSun(1_794_398_700L, ZoneId.of("Europe/Rome"))
        assertEquals(1_794_376_800L, r) // 07:00
        assertEquals(1_794_412_800L, s) // 17:00
    }

    @Test fun paramsFollowWeatherAndTime() {
        val zone = ZoneId.of("Europe/Rome")
        val noon = Sky.params((rise + set) / 2, Weather(code = 0, icon = "sun", sunrise = rise, sunset = set), zone)
        assertEquals("day", noon.phase)
        assertEquals(0.5f, noon.sunT, 0.01f)
        assertTrue(noon.sun > 0.9f && noon.stars == 0f && noon.rain == 0f)
        assertTrue("sun at the top of its arc", noon.sunY < 0.2f)

        val wetNight = Sky.params(set + 4 * 3600, Weather(code = 63, icon = "rain", sunrise = rise, sunset = set), zone)
        assertEquals("night", wetNight.phase); assertEquals("rain", wetNight.kind)
        assertTrue(wetNight.rain == 1f && wetNight.sun == 0f)

        val snow = Sky.params((rise + set) / 2, Weather(code = 73, icon = "snow", sunrise = rise, sunset = set), zone)
        assertEquals("snow", snow.kind); assertEquals(1f, snow.snow)
    }

    @Test fun debugOverrideWins() {
        val p = Sky.params(rise + 20_000, null, ZoneId.of("Europe/Rome"), force = "night/clear")
        assertEquals("night", p.phase); assertEquals(1f, p.stars)
        val bad = Sky.params(rise + 20_000, Weather(code = 0, sunrise = rise, sunset = set), ZoneId.of("Europe/Rome"), force = "noon/purple")
        assertEquals("day", bad.phase); assertEquals("clear", bad.kind) // unknown values are ignored
    }

    @Test fun floatsLayoutForShader() {
        val f = Sky.params(rise + 20_000, null, ZoneId.of("Europe/Rome"), "day/clear").toFloats()
        assertEquals(17, f.size)
        assertEquals(0x0E / 255f, f[0], 1e-6f)
    }

    @Test fun tileLiftFollowsBrightness() {
        val z = ZoneId.of("Europe/Rome")
        fun lift(f: String) = Sky.params(rise + 20_000, null, z, f).tileLift()
        assertTrue(lift("day/cloudy") > 0.15f); assertTrue(lift("day/clear") > 0.15f)
        assertEquals(0f, lift("night/clear")); assertEquals(0f, lift("dusk/clear")) // dark skies keep the approved glass
        assertTrue(lift("day/cloudy") <= 0.2f)
    }
}
