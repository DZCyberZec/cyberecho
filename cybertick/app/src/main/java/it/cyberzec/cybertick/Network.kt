package it.cyberzec.cybertick

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiManager
import android.os.SystemClock
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.withContext
import java.net.Inet4Address
import java.net.InetSocketAddress
import java.net.Socket
import java.net.URI

/** What the Rete page shows; null fields read "—". */
data class NetInfo(
    val ssid: String?, val rssi: Int?, val bars: Int?, val band: String?, val linkMbps: Int?,
    val ip: String?, val gateway: String?, val dns: String?, val mac: String?, val tailscale: String? = null,
    val internet: Boolean, val serverMs: Long?, val sttMs: Long?, val ttsMs: Long?, val bridgeMs: Long?,
)

/** Reads the Wi-Fi link and times the servers: GET /api/v1/state, TCP connect to the voice ports. Run off the main thread. */
suspend fun readNetwork(ctx: Context, hub: Hub): NetInfo = withContext(Dispatchers.IO) {
    val wm = ctx.applicationContext.getSystemService(WifiManager::class.java)
    val cm = ctx.getSystemService(ConnectivityManager::class.java)
    @Suppress("DEPRECATION") val wi = wm.connectionInfo // Android 11: the only call that gives SSID, RSSI and link speed to an app
    val located = ctx.checkSelfPermission(Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
    // With Tailscale up the active network is its VPN (100.x, no gateway): the page is about the Wi-Fi link, the VPN is a line of its own
    @Suppress("DEPRECATION") val all = cm.allNetworks.toList()
    fun has(n: android.net.Network, t: Int) = cm.getNetworkCapabilities(n)?.hasTransport(t) == true
    val net = all.firstOrNull { has(it, NetworkCapabilities.TRANSPORT_WIFI) && !has(it, NetworkCapabilities.TRANSPORT_VPN) } ?: cm.activeNetwork
    val lp = net?.let { cm.getLinkProperties(it) }
    val caps = net?.let { cm.getNetworkCapabilities(it) }
    val wifi = caps?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true
    val tailscale = all.firstOrNull { has(it, NetworkCapabilities.TRANSPORT_VPN) }?.let { cm.getLinkProperties(it) }
        ?.linkAddresses?.firstOrNull { it.address is Inet4Address }?.address?.hostAddress
    val v = hub.profile.value.voice
    val bridge = runCatching { URI(v?.llmUrl ?: "") }.getOrNull()
    coroutineScope {
        val server = async { if (!hub.configured) null else runCatching { timed { Api(hub.server, hub.token).stateRaw() } }.getOrNull() }
        val stt = async { v?.let { tcp(it.sttHost, it.sttPort) } }
        val tts = async { v?.let { tcp(it.ttsHost.ifBlank { it.sttHost }, it.ttsPort) } }
        val br = async { bridge?.host?.let { tcp(it, if (bridge.port > 0) bridge.port else 80) } }
        NetInfo(
            ssid = wi?.ssid?.trim('"')?.takeIf { wifi && located && it != WifiManager.UNKNOWN_SSID.trim('<', '>') && it != "<unknown ssid>" && it.isNotBlank() },
            rssi = wi?.rssi?.takeIf { wifi && it > -127 },
            bars = wi?.rssi?.takeIf { wifi && it > -127 }?.let { wm.calculateSignalLevel(it) * 4 / wm.maxSignalLevel.coerceAtLeast(1) },
            band = wi?.frequency?.takeIf { wifi && it > 0 }?.let { f -> "${if (f > 5900) "6" else if (f > 4900) "5" else "2,4"} GHz · canale ${channel(f)}" },
            linkMbps = wi?.linkSpeed?.takeIf { wifi && it > 0 },
            ip = lp?.linkAddresses?.firstOrNull { it.address is Inet4Address }?.address?.hostAddress,
            gateway = lp?.routes?.filter { it.isDefaultRoute && it.gateway != null }?.let { r -> r.firstOrNull { it.gateway is Inet4Address } ?: r.firstOrNull() }?.gateway?.hostAddress,
            dns = lp?.dnsServers?.let { d -> d.filterIsInstance<Inet4Address>().ifEmpty { d } }?.joinToString(", ") { it.hostAddress ?: "" }?.ifBlank { null }, // IPv4 first: the link-local fe80:: one pushed the label off the row
            mac = wi?.macAddress?.takeIf { wifi && it != "02:00:00:00:00:00" }, // Android hides it from apps: "nascosto"
            tailscale = tailscale,
            internet = caps?.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED) == true,
            serverMs = server.await(), sttMs = stt.await(), ttsMs = tts.await(), bridgeMs = br.await(),
        )
    }
}

private inline fun timed(f: () -> Unit): Long { val t = SystemClock.elapsedRealtime(); f(); return SystemClock.elapsedRealtime() - t }

private fun tcp(host: String, port: Int): Long? = if (host.isBlank()) null else runCatching {
    Socket().use { s -> timed { s.connect(InetSocketAddress(host, port), 2000) } }
}.getOrNull()

private fun channel(f: Int) = when {
    f == 2484 -> 14
    f in 2412..2472 -> (f - 2407) / 5
    f in 5955..7115 -> (f - 5950) / 5
    else -> (f - 5000) / 5
}
