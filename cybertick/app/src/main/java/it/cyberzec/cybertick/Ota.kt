package it.cyberzec.cybertick

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.Request
import java.io.File
import java.io.IOException
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/**
 * A2: self-update from cucina-app. GET /api/v1/app/latest; when its version_code is newer, download /api/v1/app/download,
 * check sha256, package name, version code and that the signer is the installed one, then install it silently with a
 * PackageInstaller session (device owner only). The result goes in the heartbeat ("ota").
 *
 * One APK per ABI (splits, version code = abi * 1000 + base): the server sends the one that fits [Build.SUPPORTED_ABIS].
 *
 * Rollback: Android installs atomically (a failed install leaves the running version), and never downgrades a release app.
 * A bad version is undone by publishing the previous code with a higher version_code; a crash loop shows up as
 * last_crash/ota in the heartbeat, and the next OTA check runs right at start, before any page is drawn.
 */
class Ota(private val app: App) {
    @Serializable data class Latest(@kotlinx.serialization.SerialName("version_code") val versionCode: Long, val sha256: String, val url: String = "/api/v1/app/download")

    private val prefs = app.getSharedPreferences("ota", Context.MODE_PRIVATE)
    val status: String get() = prefs.getString("status", "").orEmpty()
    private fun report(s: String) { Log.i(TAG, s); prefs.edit().putString("status", s).apply() }

    suspend fun loop() {
        settle()
        while (true) {
            while (!app.hub.configured) delay(30_000)
            val ok = runCatching { check() }.onFailure { report("error ${it.javaClass.simpleName}: ${it.message?.take(80)}") }
                .getOrNull()?.startsWith("failed") == false
            delay(if (ok) EVERY_MS else RETRY_MS) // a failed check or install is retried sooner
        }
    }

    /** After a self-update the process was killed mid-install: tell whether the version we wanted is the one running. */
    private fun settle() {
        val want = prefs.getLong("installing", 0)
        if (want == 0L) return
        report(if (Version.code.toLong() >= want) "installed $want" else "failed $want: still ${Version.code}")
        prefs.edit().remove("installing").apply()
    }

    suspend fun check(): String = withContext(Dispatchers.IO) {
        val hub = app.hub
        if (!hub.configured) return@withContext "not configured"
        val api = hub.api()
        // the server picks the APK of the first of our ABIs it has (a 64-bit-only device gets the arm64 one); an old server ignores the query
        val ask = api.get("api/v1/app/latest").let { it.newBuilder().url(it.url.newBuilder().addQueryParameter("abi", abis()).build()).build() }
        val latest = json.decodeFromString<Latest>(api.call(ask))
        val mine = Version.code.toLong()
        if (latest.versionCode <= mine) return@withContext "up to date $mine".also(::report)
        if (!DeviceOwner.active(app)) return@withContext "needs device owner for ${latest.versionCode}".also(::report)
        if (latest.sha256 == prefs.getString("rejected", null)) return@withContext status // same refused APK: no new download every retry
        val apk = File(app.cacheDir, "ota.apk")
        try {
            download(hub.server, api, latest, apk)
            runCatching { verify(apk, latest) }.onFailure { prefs.edit().putString("rejected", latest.sha256).apply(); throw it }
            // Right before the install, not before the download (minutes on a slow link): never restart under a ringing timer or a voice turn.
            while (busy()) delay(60_000)
            report("installing ${latest.versionCode}")
            prefs.edit().putLong("installing", latest.versionCode).commit()
            install(apk)
            "installing ${latest.versionCode}"
        } catch (e: Exception) {
            prefs.edit().remove("installing").apply()
            "failed ${latest.versionCode}: ${e.message?.take(100)}".also(::report)
        } finally {
            apk.delete()
        }
    }

    private fun busy() = app.timers.ringing.value != null || app.alarms.engine.ringing.value != null || app.voice.busy.value

    private fun download(server: String, api: Api, latest: Latest, out: File) {
        val url = server.trim().trimEnd('/').toHttpUrl().resolve(latest.url) ?: throw IOException("bad url")
        val base = server.trim().toHttpUrl()
        require(url.host == base.host && url.scheme == base.scheme && url.port == base.port) { "download host differs from the server" } // the token goes only to our server
        val md = MessageDigest.getInstance("SHA-256")
        http.newCall(api.auth(Request.Builder().url(url)).build()).execute().use { r ->
            if (!r.isSuccessful) throw IOException("HTTP ${r.code}")
            val body = r.body ?: throw IOException("empty")
            val len = body.contentLength()
            if (len > MAX_BYTES) throw IOException("too big")
            if (len > 0 && app.cacheDir.usableSpace < len * 3) throw IOException("no space")
            var n = 0L
            body.byteStream().use { inp -> out.outputStream().use { o ->
                val buf = ByteArray(1 shl 16)
                while (true) {
                    val k = inp.read(buf); if (k < 0) break
                    n += k; if (n > MAX_BYTES) throw IOException("too big")
                    md.update(buf, 0, k); o.write(buf, 0, k)
                }
            } }
        }
        val got = md.digest().joinToString("") { "%02x".format(it) }
        if (!got.equals(latest.sha256, ignoreCase = true)) throw IOException("sha256 mismatch")
    }

    /** Same package, the advertised version, and signed by the certificate we are signed with. */
    @Suppress("DEPRECATION")
    private fun verify(apk: File, latest: Latest) {
        val pm = app.packageManager
        val info = pm.getPackageArchiveInfo(apk.path, PackageManager.GET_SIGNING_CERTIFICATES) ?: throw IOException("not an apk")
        if (info.packageName != app.packageName) throw IOException("package ${info.packageName}")
        if (info.longVersionCode != latest.versionCode) throw IOException("apk is ${info.longVersionCode}, server said ${latest.versionCode}")
        val theirs = signers(info.signingInfo?.apkContentsSigners?.map { it.toByteArray() })
        val ours = signers(pm.getPackageInfo(app.packageName, PackageManager.GET_SIGNING_CERTIFICATES).signingInfo?.apkContentsSigners?.map { it.toByteArray() })
        if (theirs.isEmpty() || theirs != ours) throw IOException("signer ${theirs.firstOrNull()?.take(16)} is not ours")
    }

    private fun install(apk: File) {
        val pi = app.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(app.packageName); setSize(apk.length())
        }
        val id = pi.createSession(params)
        pi.openSession(id).use { s ->
            s.openWrite("cybertick.apk", 0, apk.length()).use { o -> apk.inputStream().use { it.copyTo(o) }; s.fsync(o) }
            val done = PendingIntent.getBroadcast(app, id, Intent(app, OtaReceiver::class.java), PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE)
            s.commit(done.intentSender) // as device owner: no dialog; Android kills us when the new version is in
        }
    }

    companion object {
        private const val TAG = "CyberTickOta"
        const val EVERY_MS = 6 * 3600_000L
        private const val RETRY_MS = 30 * 60_000L
        private const val MAX_BYTES = 300L shl 20
        fun abis() = android.os.Build.SUPPORTED_ABIS.joinToString(",")
        private val http = Api.client.newBuilder().readTimeout(60, TimeUnit.SECONDS).callTimeout(15, TimeUnit.MINUTES).build()

        fun signers(certs: List<ByteArray>?): Set<String> = certs.orEmpty().map { c ->
            MessageDigest.getInstance("SHA-256").digest(c).joinToString("") { "%02x".format(it) }
        }.toSet()
    }
}

/** Session results (a failure arrives here; success usually kills us first) and MY_PACKAGE_REPLACED, which brings the kiosk back. */
class OtaReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        if (i.action == Intent.ACTION_MY_PACKAGE_REPLACED) {
            ctx.startActivity(Intent(ctx, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) // device owner: allowed from background
            return
        }
        val st = i.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)
        if (st == PackageInstaller.STATUS_SUCCESS) return
        val msg = i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE).orEmpty().take(100)
        val p = ctx.getSharedPreferences("ota", Context.MODE_PRIVATE)
        p.edit().putString("status", "failed ${p.getLong("installing", 0)}: status $st $msg").remove("installing").apply()
        Log.w("CyberTickOta", "install status $st $msg")
    }
}
