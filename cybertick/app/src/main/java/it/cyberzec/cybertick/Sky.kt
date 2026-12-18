package it.cyberzec.cybertick

import java.time.Instant
import java.time.ZoneId
import kotlin.math.PI
import kotlin.math.pow
import kotlin.math.sin

/** Port of cucina-app server.py sky logic (phase, kind, palette) plus the parameters the GPU sky needs. */
object Sky {
    private fun c(hex: String) = (0xFF000000 or hex.removePrefix("#").toLong(16)).toInt()
    private fun p(a: String, b: String, d: String) = intArrayOf(c(a), c(b), c(d))

    private val PALETTES = mapOf(
        "dawn/clear" to p("#1E3F66", "#3D6C99", "#C88A5E"),
        "dawn/cloudy" to p("#2A3646", "#465468", "#7A6A62"),
        "day/clear" to p("#0E3F6E", "#1F67A0", "#4B92C4"),
        "day/cloudy" to p("#2A3A4A", "#3E5163", "#5B6C7C"),
        "dusk/clear" to p("#1A1B38", "#3A2440", "#6A3328"),
        "dusk/cloudy" to p("#22233A", "#3A3046", "#5A3A38"),
        "night/clear" to p("#05080F", "#0A1022", "#121A30"),
        "night/cloudy" to p("#0A0E18", "#121828", "#1A2234"),
        "night/rain" to p("#0B1018", "#111A26", "#18243A"),
    )
    private val DAY_RAIN = p("#151E2A", "#1E2C3C", "#273A4E") // dawn, day and dusk share it

    val PHASES = listOf("dawn", "day", "dusk", "night")
    val KINDS = listOf("clear", "cloudy", "rain", "snow")

    /** All times in epoch seconds. */
    fun phase(now: Long, sunrise: Long, sunset: Long) = when {
        now >= sunrise - 1800 && now < sunrise + 7200 -> "dawn"
        now >= sunset - 3600 && now < sunset + 1800 -> "dusk"
        now >= sunrise + 7200 && now < sunset - 3600 -> "day"
        else -> "night"
    }

    /** WMO weather code -> clear / cloudy / rain (drizzle, rain, showers, thunderstorm). */
    fun kind(code: Int?) = when {
        code == null -> "cloudy"
        code <= 2 -> "clear"
        code in 51..67 || code in 80..82 || code >= 95 -> "rain"
        else -> "cloudy"
    }

    fun colors(phase: String, kind: String): IntArray =
        PALETTES["$phase/${if (kind == "snow") "cloudy" else kind}"] ?: DAY_RAIN

    /** server.py fallback until the first forecast: 07:00 / 17:00 local. */
    fun fallbackSun(now: Long, zone: ZoneId): Pair<Long, Long> {
        val day = Instant.ofEpochSecond(now).atZone(zone).toLocalDate()
        return day.atTime(7, 0).atZone(zone).toEpochSecond() to day.atTime(17, 0).atZone(zone).toEpochSecond()
    }

    /** Where the sun is on its day arc: 0 at sunrise, 1 at sunset, outside [0,1] at night. */
    fun sunT(now: Long, sunrise: Long, sunset: Long) = (now - sunrise).toFloat() / (sunset - sunrise).coerceAtLeast(1)

    /** Everything the shader draws, derived from real time + weather. [force] = "phase/kind" debug override. */
    fun params(now: Long, weather: Weather?, zone: ZoneId, force: String? = null): SkyParams {
        val (rise, set) = weather?.takeIf { it.sunrise > 0 }?.let { it.sunrise to it.sunset } ?: fallbackSun(now, zone)
        var phase = phase(now, rise, set)
        var kind = if (weather?.icon == "snow") "snow" else kind(weather?.code)
        var t = sunT(now, rise, set)
        force?.split("/")?.let { f ->
            f.getOrNull(0)?.takeIf { it in PHASES }?.let { phase = it; t = mapOf("dawn" to 0.08f, "day" to 0.5f, "dusk" to 0.92f).getOrDefault(it, -1f) }
            f.getOrNull(1)?.takeIf { it in KINDS }?.let { kind = it }
        }
        val night = phase == "night"
        val u = t.coerceIn(0f, 1f)
        return SkyParams(
            phase = phase, kind = kind, sunT = t,
            colors = colors(phase, kind),
            sunX = 0.08f + 0.84f * u,
            sunY = 0.78f - 0.62f * sin(PI * u).toFloat(),
            sun = when {
                night || kind == "rain" -> 0f
                kind == "clear" -> if (phase == "dusk") 0.75f else 1f
                else -> 0.3f
            },
            clouds = when (kind) { "clear" -> 0.3f; "cloudy" -> 0.7f; else -> 0.85f } + if (weather?.icon == "fog") 0.15f else 0f,
            rain = if (kind == "rain") (if (weather?.icon == "storm") 1.3f else 1f) else 0f,
            snow = if (kind == "snow") 1f else 0f,
            stars = if (!night) 0f else if (kind == "clear") 1f else 0.25f,
            daylight = when (phase) { "day" -> 1f; "night" -> 0f; else -> 0.55f },
        )
    }
}

/** Extra glass opacity (0..0.2) a tile needs on this sky: mean palette luminance plus a white-cloud term, so bright cloudy days lift and dark skies don't. */
fun SkyParams.tileLift(): Float {
    val lum = colors.map { c -> ((c shr 16 and 255) / 255.0).pow(2.2) * 0.2126 + ((c shr 8 and 255) / 255.0).pow(2.2) * 0.7152 + ((c and 255) / 255.0).pow(2.2) * 0.0722 }.average()
    return (((lum + 0.1 * clouds * daylight - 0.06) / 0.1).coerceIn(0.0, 1.0) * 0.2).toFloat()
}

data class SkyParams(
    val phase: String, val kind: String, val colors: IntArray,
    /** 0 at sunrise .. 1 at sunset; outside that range it is night. */
    val sunT: Float,
    val sunX: Float, val sunY: Float, val sun: Float,
    val clouds: Float, val rain: Float, val snow: Float, val stars: Float, val daylight: Float,
) {
    /** Flat float layout the renderer cross-fades: 9 colour channels + 8 scalars. */
    fun toFloats(): FloatArray {
        val f = FloatArray(17)
        colors.forEachIndexed { i, c ->
            f[i * 3] = (c shr 16 and 255) / 255f; f[i * 3 + 1] = (c shr 8 and 255) / 255f; f[i * 3 + 2] = (c and 255) / 255f
        }
        floatArrayOf(sunX, sunY, sun, clouds, rain, snow, stars, daylight).copyInto(f, 9)
        return f
    }
}
