package it.cyberzec.cybertick

import it.cyberzec.cybertick.ui.fmtTimer
import it.cyberzec.cybertick.ui.kW
import it.cyberzec.cybertick.ui.kWh
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File
import java.io.IOException

class ApiJsonTest {
    private fun res(n: String) = javaClass.classLoader!!.getResource(n)!!.readText()
    private val server = MockWebServer().apply { start() }

    @After fun stop() = server.shutdown()

    @Test fun parsesCucinaStateShape() {
        val s = json.decodeFromString<State>(res("state.json"))
        assertEquals("Senigallia", s.location)
        assertEquals("3", s.profileVersion)
        val w = s.weather!!
        assertEquals(14, w.temp); assertEquals(6, w.hourly.size); assertTrue(w.hourly[4].rain)
        assertEquals(20, w.tomorrow!!.pop)
        assertEquals("07:02", s.sun!!.sunriseTxt)
        assertEquals(6, s.lights.lights.size); assertEquals(2, s.lights.plugs.size)
        assertFalse(s.lights.find("light.ingresso")!!.available)
        assertTrue(s.energy.configured); assertEquals(64.0, s.energy.batterySoc!!, 0.0); assertEquals(86, s.energy.selfSufficiency)
    }

    @Test fun toleratesMissingNullAndUnknown() {
        val s = json.decodeFromString<State>("""{"weather": null, "energy": {"configured": false}, "new_key": [1], "lights": {"quick": []}}""")
        assertNull(s.weather); assertFalse(s.energy.configured); assertEquals("", s.profileVersion)
        val p = json.decodeFromString<Profile>("""{"version": 2, "colors": {"accent": "#FF0000"}, "quick_lights": [{"id": "light.x"}]}""")
        assertEquals("#FF0000", p.colors.accent); assertEquals("#080E10", p.colors.bg); assertNull(p.quickLights[0].name)
    }

    @Test fun profilesParse() {
        val p = json.decodeFromString<Profile>(res("profile.json"))
        assertEquals("3", p.version); assertEquals(3, p.quickLights.size); assertEquals("sensor.solis_pv_power", p.energy.entities["pv_power"])
        val bundled = json.decodeFromString<Profile>(File("src/main/assets/default_profile.json").readText())
        assertTrue("energia" in bundled.screens); assertTrue(bundled.quickLights.isEmpty()) // no home entities baked into the app
    }

    @Test fun stateAndProfileSendBearerToken() {
        server.enqueue(MockResponse().setBody(res("state.json")))
        server.enqueue(MockResponse().setBody(res("profile.json")))
        val api = Api(server.url("/base/").toString(), "tok123")
        assertEquals("3", api.state().profileVersion)
        assertEquals("cucina-senigallia", api.profile().id)
        server.takeRequest().let { assertEquals("/base/api/v1/state", it.path); assertEquals("Bearer tok123", it.getHeader("Authorization")) }
        server.takeRequest().let { assertEquals("/base/api/v1/profile", it.path) }
    }

    @Test fun toggleEncodesEntityAndFailsLoudly() {
        server.enqueue(MockResponse().setBody("""{"ok": true}"""))
        server.enqueue(MockResponse().setResponseCode(401))
        val api = Api(server.url("/").toString(), "t")
        api.toggle("light.cucina")
        server.takeRequest().let { assertEquals("POST", it.method); assertEquals("/api/v1/lights/light.cucina/toggle", it.path) }
        assertThrows(IOException::class.java) { api.toggle("light/../x") }
        assertEquals("/api/v1/lights/light%2F..%2Fx/toggle", server.takeRequest().path) // no path traversal
    }

    @Test fun postSendsJsonAndBytesReadsRaw() {
        server.enqueue(MockResponse().setBody("""{"id": 7}"""))
        server.enqueue(MockResponse().setBody(okio.Buffer().write(byteArrayOf(-1, -40, -1, 0))))
        server.enqueue(MockResponse().setResponseCode(502))
        val api = Api(server.url("/").toString(), "t")
        assertEquals("""{"id": 7}""", api.post("api/v1/shopping/items", """{"name": "latte"}"""))
        server.takeRequest().let {
            assertEquals("POST", it.method); assertEquals("/api/v1/shopping/items", it.path); assertEquals("Bearer t", it.getHeader("Authorization"))
            assertTrue(it.getHeader("Content-Type")!!.startsWith("application/json")); assertEquals("""{"name": "latte"}""", it.body.readUtf8())
        }
        assertTrue(byteArrayOf(-1, -40, -1, 0).contentEquals(api.bytes("api/v1/cameras/bombe/snapshot")))
        server.takeRequest().let { assertEquals("GET", it.method); assertEquals("Bearer t", it.getHeader("Authorization")) }
        assertThrows(IOException::class.java) { api.bytes("api/v1/cameras/x/snapshot") } // HA down: 502, never an empty image
    }

    @Test fun italianFormatting() {
        assertEquals("2,4 kW", kW(2.4)); assertEquals("900 W", kW(0.9)); assertEquals("—", kW(null))
        assertEquals("11,3 kWh", kWh(11.3))
        assertEquals("07:32", fmtTimer(452_000)); assertEquals("00:01", fmtTimer(1)); assertEquals("1:00:00", fmtTimer(3_600_000))
    }
}
