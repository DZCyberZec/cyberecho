package it.cyberzec.cybertick

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId
import java.time.ZonedDateTime

class VoiceToolsTest {
    private val rome = ZoneId.of("Europe/Rome")

    @Test fun registryRunsFeatureToolsAndRefusesClashes() = kotlinx.coroutines.runBlocking {
        val r = ToolRegistry()
        r.register(com.cybertick.voice.toolSpec("add_to_shopping_list", "Add an item.")) { a -> "added ${a["item"]}" }
        assertEquals(listOf("add_to_shopping_list"), r.specs.map { it["function"].toString().substringAfter("\"name\":\"").substringBefore('"') })
        assertEquals("added \"latte\"", r.run("add_to_shopping_list", json.parseToJsonElement("""{"item":"latte"}""") as kotlinx.serialization.json.JsonObject))
        assertNull(r.run("play_radio", kotlinx.serialization.json.JsonObject(emptyMap())))
        assertThrows(IllegalArgumentException::class.java) { r.register(com.cybertick.voice.toolSpec("weather", "dup")) { "" } }
        assertThrows(IllegalArgumentException::class.java) { r.register(com.cybertick.voice.toolSpec("add_to_shopping_list", "dup")) { "" } }
        Unit
    }

    @Test fun aToolCanBeOfferedOnlySometimes() {
        val r = ToolRegistry()
        var cooking = false
        r.register(com.cybertick.voice.toolSpec("recipe_step", "Next step."), offered = { cooking }) { "ok" }
        assertTrue(r.specs.isEmpty()) // no recipe open: "avanti" is not offered as a cooking step
        cooking = true
        assertEquals(1, r.specs.size)
    }

    @Test fun cancelTimersAsksInsteadOfCancelingEverything() {
        fun t(id: String, l: String) = Timer(id, l, 60_000, 0)
        val gone = ArrayList<String>()
        val cancel = { id: String -> gone.add(id); true }
        val two = listOf(t("1", "Uova"), t("2", "Pasta"))
        assertTrue(AppTools.cancelTimers(two, "", false, cancel).startsWith("which timer?")); assertTrue(gone.isEmpty())
        assertEquals("canceled 2 timers", AppTools.cancelTimers(two, "", true, cancel)); gone.clear()
        assertEquals("canceled one timer", AppTools.cancelTimers(listOf(t("1", "Uova")), "", false, cancel)); gone.clear()
        assertTrue(AppTools.cancelTimers(listOf(t("3", "Pasta")), "uova", false, cancel).startsWith("no timer matched")); assertTrue(gone.isEmpty())
        assertEquals("canceled one timer", AppTools.cancelTimers(two, "UOVA", false, cancel)); assertEquals(listOf("1"), gone)
    }

    @Test fun wordsAsTools() {
        assertEquals("1 minute", words(60)); assertEquals("5 minutes", words(300)); assertEquals("40 seconds", words(40))
        assertEquals("1 hour 5 minutes", words(3900)); assertEquals("2 minutes 10 seconds", words(130)); assertEquals("0 seconds", words(0))
        assertEquals("\"pa\\\"sta\"", quote("pa\"sta"))
    }

    @Test fun weatherInTheBridgeShape() {
        val noon = ZonedDateTime.of(2026, 11, 11, 12, 0, 0, 0, rome).toInstant().toEpochMilli() // a Wednesday
        val s = State(weather = Weather(temp = 14, code = 3, icon = "cloud", max = 15, min = 9, tomorrow = Tomorrow(icon = "rain", max = 13, min = 8, pop = 80)),
            sun = Sun(sunrise = noon / 1000 - 5 * 3600, sunset = noon / 1000 + 5 * 3600))
        val text = weatherText(s, noon, rome)
        assertEquals("now: Cloudy, 14°; today: Cloudy, high 15, low 9; Thursday: Rainy, high 13, low 8, 80% chance of rain or snow", text)
        // ehigpt-bridge replies.py: now / day patterns
        val day = Regex("""(\w+): ([A-Za-z ]+), high (-?\d+), low (-?\d+)(?:, (\d+)% chance of rain or snow)?""")
        val parts = text.split("; ")
        assertTrue(Regex("""now: ([A-Za-z ]+), (-?\d+)°""").matches(parts[0]))
        parts.drop(1).forEach { assertTrue(it, day.matches(it)) }
        val night = weatherText(s.copy(weather = s.weather!!.copy(code = 0, icon = "sun")), noon + 8 * 3600_000, rome)
        assertTrue(night, night.startsWith("now: Clear, 14°; today: Sunny"))
        assertThrows(IllegalStateException::class.java) { weatherText(State(), noon, rome) }
    }

    @Test fun daysAndClockAsTechO5() {
        assertEquals(Days.ONCE, Days.parse("")); assertEquals(Days.ONCE, Days.parse("tomorrow"))
        assertEquals(Days.EVERY, Days.parse("daily")); assertEquals(Days.WEEKDAYS, Days.parse("weekdays"))
        assertEquals((1 shl 1) or (1 shl 3) or (1 shl 5), Days.parse("mon,wed,fri"))
        assertEquals("every day", Days.label(Days.EVERY)); assertEquals("once", Days.label(0)); assertEquals("Mon Wed Fri", Days.label(Days.parse("mon wed fri")))
        assertThrows(IllegalArgumentException::class.java) { Days.parse("someday") }
        assertEquals(7 to 30, alarmClock("7:30")); assertEquals(14 to 0, alarmClock("2")); assertEquals(18 to 30, alarmClock("6:30 pm"))
        assertEquals(0 to 15, alarmClock("12:15 a.m.")); assertEquals(12 to 0, alarmClock("12")); assertEquals(18 to 30, alarmClock("18:30"))
        assertThrows(IllegalArgumentException::class.java) { alarmClock("25:00") }
        assertThrows(IllegalArgumentException::class.java) { alarmClock("13 pm") }
    }

    @Test fun alarmsRingRepeatAndSnooze() {
        var now = ZonedDateTime.of(2026, 11, 11, 7, 0, 0, 0, rome).toInstant().toEpochMilli() // Wednesday 07:00
        var saved = emptyList<Alarm>()
        val e = AlarmEngine(emptyList(), { now }, { rome }) { saved = it }
        val once = e.set(7, 30, Days.ONCE, "")
        val weekend = e.set(7, 15, Days.WEEKENDS, "caffè")
        assertEquals(now + 30 * 60_000, once.nextAt)
        assertEquals(ZonedDateTime.of(2026, 11, 14, 7, 15, 0, 0, rome).toInstant().toEpochMilli(), weekend.nextAt) // Saturday
        assertEquals(once.id, e.next()?.id)
        assertNull(e.tick(300_000))
        now += 30 * 60_000
        assertEquals(once.id, e.tick(300_000)?.id)
        assertFalse(saved.first { it.id == once.id }.on) // a once alarm stays listed, off
        e.snooze(9)
        assertNull(e.ringing.value)
        assertEquals(2, e.list().size) // the snooze is not listed
        now += 9 * 60_000
        assertEquals("", e.tick(300_000)?.label)
        assertEquals(2, e.alarms.value.size) // the snooze is gone once it rang
        now += 6 * 60_000
        assertNull(e.tick(300_000)) // auto-stop after the ring time
        assertTrue(e.delete(weekend.id)); assertFalse(e.delete(weekend.id))
        // restart: a repeating alarm missed for hours moves to its next day, not rung late
        val daily = Alarm("d", 6, 0, Days.EVERY)
        val r = AlarmEngine(listOf(daily), { now }, { rome }) {}
        assertNull(r.tick(300_000))
        assertEquals(ZonedDateTime.of(2026, 11, 12, 6, 0, 0, 0, rome).toInstant().toEpochMilli(), r.alarms.value[0].nextAt)
    }

    @Test fun windowsWrapMidnight() {
        assertTrue(inWindow(23 * 60, "22:00", "07:00")); assertTrue(inWindow(60, "22:00", "07:00"))
        assertFalse(inWindow(12 * 60, "22:00", "07:00")); assertTrue(inWindow(12 * 60, "08:00", "20:00"))
        assertFalse(inWindow(0, "bad", "07:00"))
        assertTrue(Settings(quiet = true).quietAt(23 * 60)); assertFalse(Settings(quiet = false).quietAt(23 * 60))
    }

    @Test fun backendProfileShape() {
        // what cucina-app's /api/v1/profile sends (device file + the app's keys)
        val p = json.decodeFromString<Profile>("""{"id": "emulatore", "name": "Emulatore", "brand": {"name": "Cielo vivo"},
            "version": "ccedf30858e2d981", "profile_version": "ccedf30858e2d981", "logo_text": "CyberTick", "colors": {"accent": "#B6E04B"},
            "timezone": "Europe/Rome", "quick_lights": [{"id": "light.tavolo", "name": "Tavolo"}], "night": {"start": "23:00", "end": "06:00"},
            "voice": {"stt_host": "192.168.1.70", "stt_port": 10300, "tts_host": "192.168.1.70", "tts_port": 10200,
                      "llm_url": "http://192.168.1.70:8088/v1/chat/completions", "wake_threshold": 0.93, "voice": "it_IT-diego", "place": "Senigallia, Italy"}}""")
        assertEquals("ccedf30858e2d981", p.version)
        assertEquals("Senigallia, Italy", p.voice?.place)
        assertEquals(10300, p.voice?.sttPort)
        assertEquals("http://192.168.1.70:8888", p.voice?.searchUrl) // absent from the file: the home SearXNG
        assertEquals("", json.decodeFromString<VoiceProfile>("""{"search_url": ""}""").searchUrl) // "" turns web_search off
        assertEquals("06:00", p.night?.end)
    }

    @Test fun voiceStaysOffAfterThreeStartsThatDiedUntilANewVersion() {
        var disk: String? = null
        fun guard(v: Int) = StartGuard({ disk }, { disk = it }, v)
        assertTrue(guard(2).begin()); guard(2).healthy() // ran a minute
        assertTrue(guard(2).begin()) // died (one: a reboot, say)
        assertTrue(guard(2).begin()) // died again
        assertTrue(guard(2).begin()) // and again
        assertFalse(guard(2).begin()) // a crash loop: off
        assertFalse(guard(2).begin())
        assertTrue(guard(3).begin()) // the fix arrives as a new version
    }
}
