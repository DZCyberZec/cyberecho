package it.cyberzec.cybertick

import android.app.ActivityManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.net.Inet4Address
import java.net.NetworkInterface

/** Starts the fleet side: device-owner policies, keep-alive, OTA, heartbeat, remote commands. Called once from App.onCreate. */
fun App.startFleet() {
    DeviceOwner.apply(this)
    KeepAlive.start(this)
    scope.launch { KeepAlive.guard(this@startFleet) }
    val ota = Ota(this)
    val commands = RemoteCommands(this)
    scope.launch { ota.loop() }
    scope.launch { commands.loop() }
    scope.launch { Heartbeat(this@startFleet, ota, commands).loop() }
}

/** A3: POST /api/v1/heartbeat every 60 s; keys and types as cucina-app's HB_TYPES (contract in ACCESSO-DOPO-FLASH.md). */
class Heartbeat(private val app: App, private val ota: Ota, private val commands: RemoteCommands) {
    suspend fun loop() {
        while (true) {
            if (app.hub.configured) runCatching {
                val reply = withContext(Dispatchers.IO) { app.hub.api().post("api/v1/heartbeat", json.encodeToString(JsonObject.serializer(), body())) }
                commands.fromHeartbeat(reply)
            }.onFailure { Log.i("CyberTickHb", "heartbeat: ${it.javaClass.simpleName} ${it.message}") }
            delay(60_000)
        }
    }

    fun body(): JsonObject {
        val am = app.getSystemService(ActivityManager::class.java)
        val mem = ActivityManager.MemoryInfo().also(am::getMemoryInfo)
        val me = ActivityManager.RunningAppProcessInfo().also(ActivityManager::getMyMemoryState)
        @Suppress("DEPRECATION") val wifi = app.getSystemService(WifiManager::class.java).connectionInfo
        val m = mutableMapOf<String, JsonPrimitive>(
            "app_version" to JsonPrimitive(BuildConfig.VERSION_NAME),
            "version_code" to JsonPrimitive(Version.code),
            "uptime" to JsonPrimitive(SystemClock.elapsedRealtime() / 1000),
            "screen_on" to JsonPrimitive(app.getSystemService(PowerManager::class.java).isInteractive),
            "brightness" to JsonPrimitive(brightnessPct()), // percent actually shown (HA's light level)
            "foreground" to JsonPrimitive(if (me.importance <= ActivityManager.RunningAppProcessInfo.IMPORTANCE_FOREGROUND) app.packageName else "other"),
            "free_mem_mb" to JsonPrimitive((mem.availMem shr 20).toInt()),
            "ota" to JsonPrimitive(ota.status.ifEmpty { "-" }),
        )
        wifiIp()?.let { m["ip"] = JsonPrimitive(it) }
        wifi?.rssi?.takeIf { it > -127 && it < 0 }?.let { m["wifi_rssi"] = JsonPrimitive(it) }
        tailscaleIp()?.let { m["tailscale_ip"] = JsonPrimitive(it) }
        CrashReporter.last(app)?.let { m["last_crash"] = JsonPrimitive(it) }
        return JsonObject(m)
    }

    private fun brightnessPct(): Int = shown.takeIf { it >= 0 }?.let { (it * 100).toInt() }
        ?: (android.provider.Settings.System.getInt(app.contentResolver, android.provider.Settings.System.SCREEN_BRIGHTNESS, 128) * 100 / 255)
            .coerceIn(0, 100) // the server drops a brightness outside 0-100, and some panels' maximum is above 255

    companion object {
        /** The window brightness MainActivity set (0..1, -1 = the system's), read by the heartbeat. */
        @Volatile var shown = -1f
    }

    private fun wifiIp(): String? {
        val cm = app.getSystemService(ConnectivityManager::class.java)
        @Suppress("DEPRECATION") val net = cm.allNetworks.firstOrNull { cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true }
            ?: cm.activeNetwork
        return net?.let { cm.getLinkProperties(it) }?.linkAddresses?.firstOrNull { it.address is Inet4Address }?.address?.hostAddress
    }

    /** The tailnet address (100.64.0.0/10) on tun0 (Tailscale app) or tailscale0. */
    private fun tailscaleIp(): String? = runCatching {
        NetworkInterface.getNetworkInterfaces().toList().flatMap { it.inetAddresses.toList() }.filterIsInstance<Inet4Address>()
            .firstOrNull { val b = it.address; (b[0].toInt() and 0xff) == 100 && (b[1].toInt() and 0xc0) == 64 }?.hostAddress
    }.getOrNull()
}
