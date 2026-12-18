package it.cyberzec.cybertick.ui

import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.json
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.IOException
import java.net.ConnectException
import java.net.SocketTimeoutException
import java.time.ZoneId

/** WP C: Meteo, radar, Home tweaks and onboarding helpers. */
class InfoShellTest {
    private val rome = ZoneId.of("Europe/Rome")
    private fun obj(s: String) = json.parseToJsonElement(s) as JsonObject

    @Test fun weatherDetailInTheSpecShape() {
        val d = json.decodeFromString<WeatherDetail>("""{"days":[{"date":"2026-11-11","dow":"mer","icon":"rain","desc":"Pioggia","max":15,"min":9,"pop":80,"rain_mm":6.2,"uv":2,"wind":24}],
            "hours":[{"t":0,"h":"14","temp":13,"feels":11,"pop":60,"mm":0.4,"icon":"rain","night":false}],
            "sun":{"rise":0,"set":0},"air":{"aqi":32,"label":"Discreta","pm25":8,"pm10":14,"o3":61,"pollen":{"graminacee":3}},
            "credit":"Meteo: Open-Meteo.com (CC BY 4.0)"}""")
        assertEquals(6.2, d.days[0].rainMm!!, 1e-9)
        assertEquals(11, d.hours[0].feels)
        assertEquals(3.0, d.air!!.pollen["graminacee"]!!, 1e-9)
        assertNull(json.decodeFromString<WeatherDetail>("""{"days":[],"hours":[],"air":null}""").air) // air down: only its card hides
        assertEquals(listOf(R.string.w_pollen_low, R.string.w_pollen_mid, R.string.w_pollen_high), listOf(9.9, 10.0, 50.0).map(::pollenLevel))
    }

    @Test fun sunArcAndWeekScale() {
        val rise = 1_000_000L; val set = rise + 35_040 // 9 h 44 min
        assertEquals("9 h 44 min", dayLength(rise, set))
        assertEquals(0.5f to true, arcFraction(rise + 17_520, rise, set))
        assertFalse(arcFraction(set + 60, rise, set).second)
        assertEquals(0f, arcFraction(set, rise, set).first, 1e-6f) // the moon starts on the left at sunset
        assertTrue(arcFraction(rise - 60, rise, set).first > 0.99f) // and is about to set before sunrise
        assertEquals(-1 to 15, weekRange(listOf(WDay(max = 15, min = 9), WDay(max = 4, min = -1))))
        assertEquals(5 to 6, weekRange(listOf(WDay(max = 5, min = 5))))
    }

    @Test fun radarTilesAroundHome() {
        val g = gridFor(43.716, 13.209, 7) // Senigallia: tile x 68.7, y 46.7 at zoom 7
        assertEquals(67, g.x0); assertEquals(45, g.y0)
        assertTrue(g.homeX in 256f..512f && g.homeY in 256f..512f)
        assertEquals("https://t/v2/p/256/7/68/46/2/1_1.png", tileUrl("https://t/v2/p/256/{z}/{x}/{y}/2/1_1.png", 7, 68, 46))
        assertEquals("b/7/46/0.jpeg", tileUrl("b/{z}/{y}/{x}.jpeg", 7, 128, 46)) // x wraps, base keeps {y}/{x}
        val card = cropOrigin(g, 480f, 212f)
        assertEquals(g.homeX - 240f, card.x, 1e-3f) // centred on home
        val full = cropOrigin(g, 1024f, 640f)
        assertEquals(0f, full.x, 0f) // fullscreen: the whole block, clamped
        assertTrue(full.y in 0f..128f)
        val frames = listOf(RadarFrame(1794418200), RadarFrame(1794418800), RadarFrame(1794420600, nowcast = true))
        assertEquals("18:30", frameLabel(frames, 0, rome))
        assertEquals("+30 min", frameLabel(frames, 2, rome))
    }

    @Test fun homeReadsShoppingAndAlertsWhenPresent() {
        assertNull(shoppingOpen(null)); assertNull(shoppingOpen(obj("""{"shopping":"x"}""")))
        assertEquals(3, shoppingOpen(obj("""{"shopping":{"open":3}}""")))
        assertEquals(emptyList<HomeAlert>(), alertsOf(obj("""{"weather":{}}""")))
        val a = alertsOf(obj("""{"alerts":[{"id":"input_boolean.lavatrice","text":"Lavatrice finita","level":"info","since":1794398000},
            {"id":"binary_sensor.porta","text":"Porta d'ingresso aperta","level":"warn","since":1794398100.5}, 7]}"""))
        assertEquals(listOf("binary_sensor.porta", "input_boolean.lavatrice"), a.map { it.id }) // warn first
        assertEquals(1794398100L, a[0].since)
    }

    @Test fun navAtMostSixAndScreensEnabled() {
        assertEquals(listOf("luci", "telecamere", "ricette", "spesa", "scene", "impostazioni"),
            navItems(listOf("home", "energia", "luci", "telecamere", "ricette", "spesa", "timer", "meteo", "scene", "radio", "impostazioni")))
        assertEquals(listOf("luci", "impostazioni"), navItems(listOf("home", "luci", "impostazioni")))
        assertEquals(listOf("impostazioni"), navItems(emptyList()))
        assertEquals(listOf("luci", "spesa", "scene", "impostazioni"), navItems(listOf("luci", "spesa", "impostazioni", "scene"))) // last even when ≤ 6
        val ev = listOf("rise", "set")
        assertEquals(ev, sunOrder(3_000, 25_000, 60_000, ev)) // before dawn
        assertEquals(ev.reversed(), sunOrder(40_000, 25_000, 60_000, ev)) // daylight: sunset next
        assertEquals(ev, sunOrder(80_000, 25_000, 60_000, ev)) // evening: (tomorrow's) sunrise next
        assertTrue(screenEnabled("telecamere", listOf("telecamere")))
        assertTrue(screenEnabled("home", emptyList())); assertTrue(screenEnabled("impostazioni", emptyList()))
        assertFalse(screenEnabled("telecamere", listOf("luci"))); assertFalse(screenEnabled("garage", listOf("garage")))
    }

    @Test fun onboardingMessages() {
        assertNull(connectError(null))
        assertEquals(R.string.onb_bad_token, connectError(IOException("HTTP 401 /api/v1/profile")))
        assertEquals(R.string.onb_unreachable, connectError(SocketTimeoutException("timeout")))
        assertEquals(R.string.onb_unreachable, connectError(ConnectException("refused")))
        assertEquals(R.string.onb_server_error, connectError(IOException("HTTP 500 /api/v1/profile")))
        assertEquals(R.string.onb_bad_url, connectError(IllegalArgumentException("bad url")))
    }
}
