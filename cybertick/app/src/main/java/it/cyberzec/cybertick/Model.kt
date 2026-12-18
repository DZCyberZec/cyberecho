package it.cyberzec.cybertick

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject

/** Lenient: the backend may add keys or send nulls; the screen must keep working on older/newer servers. */
val json = Json { ignoreUnknownKeys = true; coerceInputValues = true; explicitNulls = false; isLenient = true }

// ---------------------------------------------------------------- GET /api/v1/state (same keys as cucina-app /api/state)

@Serializable
data class State(
    val now: Long = 0,
    val location: String = "",
    val weather: Weather? = null,
    val sun: Sun? = null,
    @SerialName("ha_ok") val haOk: Boolean = true,
    val lights: Lights = Lights(),
    val energy: Energy = Energy(),
    /** The backend's profile hash; a change means the profile must be fetched again. */
    @SerialName("profile_version") val profileVersion: String = "",
)

@Serializable
data class Weather(
    val temp: Int = 0,
    val code: Int? = null,
    val desc: String = "",
    val icon: String = "cloud",
    val max: Int = 0,
    val min: Int = 0,
    @SerialName("rain_until") val rainUntil: String? = null,
    val hourly: List<Hour> = emptyList(),
    val tomorrow: Tomorrow? = null,
    val sunrise: Long = 0,
    val sunset: Long = 0,
)

@Serializable
data class Hour(val h: String = "", val temp: Int = 0, val icon: String = "cloud", val rain: Boolean = false, val night: Boolean = false)

@Serializable
data class Tomorrow(val desc: String = "", val icon: String = "cloud", val max: Int = 0, val min: Int = 0, val pop: Int? = null)

@Serializable
data class Sun(
    val sunrise: Long = 0,
    val sunset: Long = 0,
    @SerialName("sunrise_txt") val sunriseTxt: String = "",
    @SerialName("sunset_txt") val sunsetTxt: String = "",
)

@Serializable
data class Light(val id: String, val name: String = id, val on: Boolean = false, val available: Boolean = true)

@Serializable
data class Lights(val quick: List<Light> = emptyList(), val lights: List<Light> = emptyList(), val plugs: List<Light> = emptyList()) {
    fun find(id: String) = (lights + plugs + quick).firstOrNull { it.id == id }
}

/** Powers in kW (grid > 0 = import, battery > 0 = charging), energies in kWh, as computed by the backend. */
@Serializable
data class Energy(
    val configured: Boolean = false,
    @SerialName("pv_power") val pvPower: Double? = null,
    @SerialName("pv1_power") val pv1Power: Double? = null,
    @SerialName("pv2_power") val pv2Power: Double? = null,
    @SerialName("load_power") val loadPower: Double? = null,
    @SerialName("grid_power") val gridPower: Double? = null,
    @SerialName("battery_power") val batteryPower: Double? = null,
    @SerialName("battery_soc") val batterySoc: Double? = null,
    @SerialName("pv_today") val pvToday: Double? = null,
    @SerialName("load_today") val loadToday: Double? = null,
    @SerialName("export_today") val exportToday: Double? = null,
    @SerialName("import_today") val importToday: Double? = null,
    @SerialName("forecast_tomorrow") val forecastTomorrow: Double? = null,
    @SerialName("self_sufficiency") val selfSufficiency: Int? = null,
    val savings: Double? = null,
    @SerialName("battery_full_at") val batteryFullAt: Double? = null,
)

// ---------------------------------------------------------------- GET /api/v1/profile

@Serializable
data class Profile(
    val version: String = "",
    val id: String = "default",
    val name: String = "CyberTick",
    @SerialName("logo_text") val logoText: String = "CyberTick",
    val colors: Brand = Brand(),
    val timezone: String = "Europe/Rome",
    @SerialName("quick_lights") val quickLights: List<QuickLight> = emptyList(),
    val energy: EnergyProfile = EnergyProfile(),
    /** Bottom-nav order; "energia" also gates the home energy tile. Unknown ids are ignored. */
    val screens: List<String> = listOf("luci", "telecamere", "ricette", "spesa", "impostazioni"),
    /** Voice servers; null: the device has no voice assistant. The bridge key comes only from /api/v1/voice-secret. */
    val voice: VoiceProfile? = null,
    /** The device file's night window; the default of the Schermo night mode. */
    val night: NightWindow? = null,
    /** Defaults for [Settings] (same keys); what the person sets on the device wins. */
    val settings: JsonObject = JsonObject(emptyMap()),
)

@Serializable
data class VoiceProfile(
    @SerialName("stt_host") val sttHost: String = "",
    @SerialName("stt_port") val sttPort: Int = 10300,
    @SerialName("tts_host") val ttsHost: String = "",
    @SerialName("tts_port") val ttsPort: Int = 10200,
    @SerialName("llm_url") val llmUrl: String = "",
    @SerialName("wake_threshold") val wakeThreshold: Float = 0.93f,
    val voice: String = "it_IT-diego",
    val place: String = "",
    /** The home SearXNG the device's `web_search` asks; "" turns the tool off. */
    @SerialName("search_url") val searchUrl: String = "http://192.168.1.70:8888",
    /** §12bd, reversible from the device file: "recognition" (default) or "mic"; the raw wake gain in dB; the first-stage check. */
    @SerialName("mic_source") val micSource: String = "recognition",
    @SerialName("raw_gain_db") val rawGainDb: Float = 12f,
    @SerialName("wake_check") val wakeCheck: Boolean = false, // giro 2: the check's no only counted (shadow) until real numbers
    @SerialName("weak_gate") val weakGate: Boolean = false, // giro 3: off until the wake log shows weak:1 lines and Parakeet hears «Alex»
    @SerialName("wake2_min") val wake2Min: Float = 0.25f, // §12be: lowest near miss sent to the second stage (3042: 0.45)
    @SerialName("check_first") val checkFirst: Boolean = true, // §12be: a dubious wake asks the second stage before the earcon
    @SerialName("home_shadow") val homeShadow: Boolean = false, // §12bg: the home model in the shadow (log lines only)
    @SerialName("wake_model") val wakeModel: String = "old", // §12bi: "home" = alexa_home_v1 wakes, the old one only feeds the second stage
    @SerialName("home_threshold") val homeThreshold: Float = 0.97f, // §12bi: under 0.97 a home wake asks the second stage first
    @SerialName("pre_roll") val preRoll: Boolean = true, // §12bh: the 1.5 s before the wake to a second STT («Alexa che ore sono» at once)
)

@Serializable
data class NightWindow(val start: String = "23:00", val end: String = "06:00")

@Serializable
data class Brand(
    val bg: String = "#080E10",
    val accent: String = "#C5F56C",
    val accent2: String = "#2FD6A6",
    val text: String = "#F1F4EE",
)

@Serializable
data class QuickLight(val id: String, val name: String? = null)

/** Entity mapping is applied by the backend (it computes `state.energy`); kept here so the device shows what it is wired to. */
@Serializable
data class EnergyProfile(
    val enabled: Boolean = true,
    val entities: Map<String, String?> = emptyMap(),
    @SerialName("battery_capacity_kwh") val batteryCapacityKwh: Double? = null,
    @SerialName("price_eur_kwh") val priceEurKwh: Double? = null,
)
