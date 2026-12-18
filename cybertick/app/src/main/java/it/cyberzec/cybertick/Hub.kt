package it.cyberzec.cybertick

import android.content.Context
import android.content.SharedPreferences
import android.util.Log
import androidx.core.content.edit
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject

/** Device state: credentials, profile, last backend state, online flag, optimistic toggles. */
class Hub(private val ctx: Context, private val scope: CoroutineScope) {
    private val secure: SharedPreferences = try { secure() } catch (e: Exception) {
        Log.w(TAG, "secure prefs unreadable, resetting", e) // keystore loss: re-provisioning beats a crash loop
        ctx.deleteSharedPreferences(SECURE); secure()
    }
    private val cache = ctx.getSharedPreferences("cache", Context.MODE_PRIVATE)

    val server get() = secure.getString("server", "") ?: ""
    val token get() = secure.getString("token", "") ?: ""
    val configured get() = server.isNotBlank() && token.isNotBlank()
    /** [configured] for the UI to observe: the Provision intent configures a running app, and onboarding must close then. */
    val isConfigured = MutableStateFlow(configured)
    /** Guards Impostazioni › Server; its hash lives in the encrypted prefs. */
    val pin = PinLock({ secure.getString(it, null) }, { k, v -> secure.edit { if (v == null) remove(k) else putString(k, v) } })

    private val defaultRaw = ctx.assets.open("default_profile.json").bufferedReader().readText()
    val defaultProfile: Profile = json.decodeFromString(defaultRaw)
    val profile = MutableStateFlow(cache.getString("profile", null)?.let { runCatching { json.decodeFromString<Profile>(it) }.getOrNull() } ?: defaultProfile)
    /** Last good state survives restarts and outages; the UI only adds an offline dot. */
    val state = MutableStateFlow(cache.getString("state", null)?.let { runCatching { json.decodeFromString<State>(it) }.getOrNull() })
    /** The same state and profile as raw JSON: feature pages read their own keys here instead of growing Model.kt. */
    val stateJson = MutableStateFlow(cache.getString("state", null)?.let(::obj))
    val profileJson = MutableStateFlow(cache.getString("profile", null)?.let(::obj) ?: obj(defaultRaw)!!)
    val online = MutableStateFlow(false)
    val pending = MutableStateFlow<Map<String, Pending>>(emptyMap())
    /** Debug override "phase/kind" (e.g. "night/clear"), set by the Provision intent. */
    val forceSky = MutableStateFlow<String?>(null)
    /** Wall-clock ms of the last good /api/v1/state, and how long it took. */
    val lastSync = MutableStateFlow(0L)
    val lastRttMs = MutableStateFlow(-1L)
    /** The bridge key, from /api/v1/voice-secret, kept only in the encrypted prefs. */
    val voiceKey = MutableStateFlow(secure.getString("voice_key", "") ?: "")
    private var profileFetched = false

    data class Pending(val on: Boolean, val until: Long)

    /** A blank [token] keeps the current one (Impostazioni never shows it, so it never sends it back). */
    fun saveServer(server: String, token: String) {
        val s = server.trim()
        val tok = token.trim().ifEmpty { this.token }
        require(s.startsWith("http://") || s.startsWith("https://")) { "URL non valido" }
        Api(s, token) // validates the URL
        secure.edit { putString("server", s); putString("token", tok); remove("voice_key") }
        isConfigured.value = configured
        voiceKey.value = ""
        profileFetched = false
        scope.launch { refresh() }
    }

    suspend fun pollForever() { while (true) { refresh(); delay(5_000) } }

    suspend fun refresh() = withContext(Dispatchers.IO) {
        if (!configured) { online.value = false; return@withContext }
        val api = Api(server, token)
        try {
            val t0 = android.os.SystemClock.elapsedRealtime()
            val raw = api.stateRaw()
            lastRttMs.value = android.os.SystemClock.elapsedRealtime() - t0
            lastSync.value = System.currentTimeMillis()
            val s = json.decodeFromString<State>(raw)
            state.value = s
            stateJson.value = obj(raw)
            cache.edit { putString("state", raw) }
            online.value = true
            val now = System.currentTimeMillis()
            pending.update { p -> p.filter { (id, x) -> x.until > now && s.lights.find(id)?.on != x.on } }
            if (!profileFetched || s.profileVersion != profile.value.version) fetchProfile(api)
            if (profile.value.voice != null && voiceKey.value.isEmpty()) fetchVoiceKey(api)?.let { voiceKey.value = it }
        } catch (e: Exception) {
            Log.i(TAG, "state: ${e.javaClass.simpleName} ${e.message}")
            online.value = false
        }
    }

    private fun fetchProfile(api: Api) = try {
        val raw = api.profileRaw()
        profile.value = json.decodeFromString(raw)
        obj(raw)?.let { profileJson.value = it }
        cache.edit { putString("profile", raw) }
        profileFetched = true
    } catch (e: Exception) {
        Log.w(TAG, "profile: ${e.message}") // keep the cached/bundled one
    }

    /** Fetches and stores the bridge key (not [voiceKey]: the caller sets it); null on failure. Blocking. */
    fun fetchVoiceKey(api: Api? = null): String? = try {
        (api ?: api()).voiceSecret().takeIf { it.isNotEmpty() }?.also { k -> secure.edit { putString("voice_key", k) } }
    } catch (e: Exception) {
        Log.w(TAG, "voice key: ${e.javaClass.simpleName}") // never the key itself
        null
    }

    /** A client for feature pages' own endpoints; blocking, call it on Dispatchers.IO. */
    fun api() = Api(server, token)

    fun isOn(l: Light): Boolean = pending.value[l.id]?.takeIf { it.until > System.currentTimeMillis() }?.on ?: l.on

    fun toggle(l: Light) {
        if (!l.available || !configured) return
        val want = !isOn(l)
        pending.update { it + (l.id to Pending(want, System.currentTimeMillis() + 6_000)) }
        scope.launch {
            val ok = withContext(Dispatchers.IO) { runCatching { Api(server, token).toggle(l.id) }.isSuccess }
            if (!ok) pending.update { it - l.id }
            delay(700); refresh()
        }
    }

    /** Quick lights come from the profile (backend-managed); without one, from the state's own quick list. */
    fun quickLights(p: Profile, s: State?): List<Light> {
        val ls = s?.lights ?: return emptyList()
        if (p.quickLights.isEmpty()) return ls.quick
        return p.quickLights.map { q -> ls.find(q.id)?.let { it.copy(name = q.name ?: it.name) } ?: Light(q.id, q.name ?: q.id, available = false) }
    }

    private fun secure() = EncryptedSharedPreferences.create(
        ctx, SECURE, MasterKey.Builder(ctx).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build(),
        EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV, EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
    )

    companion object {
        private fun obj(raw: String): JsonObject? = runCatching { json.parseToJsonElement(raw).jsonObject }.getOrNull()
        private const val TAG = "Hub"
        private const val SECURE = "secure"
    }
}
