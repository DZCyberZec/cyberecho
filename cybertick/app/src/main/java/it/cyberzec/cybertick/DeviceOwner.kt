package it.cyberzec.cybertick

import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.Bundle
import android.provider.Settings
import android.util.Log

/**
 * A4: what CyberTick does as device owner (`dpm set-device-owner it.cyberzec.cybertick/.AdminReceiver`).
 * Every call is a no-op without device-owner status, so the same APK runs on a plain emulator.
 * Leaving kiosk never needs a wipe: `adb shell am start -n it.cyberzec.cybertick/.Provision --ez release_owner true`.
 */
object DeviceOwner {
    private const val TAG = "DeviceOwner"
    const val TAILSCALE = "com.tailscale.ipn"
    /** shortcut: LineageOS's Launcher3 only; another ROM's launcher (other package) would stay and need adding here. */
    const val STOCK_HOME = "com.android.launcher3"

    private fun dpm(ctx: Context) = ctx.getSystemService(DevicePolicyManager::class.java)
    private fun admin(ctx: Context) = ComponentName(ctx, AdminReceiver::class.java)
    fun active(ctx: Context) = dpm(ctx).isDeviceOwnerApp(ctx.packageName)

    /** Idempotent, on every start: HOME pinned to us, screen never sleeps on its own, no keyguard, Tailscale always on. */
    fun apply(ctx: Context) {
        if (!active(ctx)) return
        val d = dpm(ctx); val a = admin(ctx)
        step("home") {
            val home = IntentFilter(Intent.ACTION_MAIN).apply { addCategory(Intent.CATEGORY_HOME); addCategory(Intent.CATEGORY_DEFAULT) }
            d.addPersistentPreferredActivity(a, home, ComponentName(ctx, MainActivity::class.java))
        }
        // The stock launcher's activity stays in the home task behind ours: after our process dies Android resumes it instead
        // of starting HOME. Hidden, it is gone and Android starts us again. Back with release() or `adb shell pm unhide <pkg>`.
        step("stock launcher") { d.setApplicationHidden(a, STOCK_HOME, true) }
        val o = originals(ctx); val cr = ctx.contentResolver
        step("stay awake") { // AC|USB|wireless
            o.keep(STAY, Settings.Global.getString(cr, STAY), STAY_ON); d.setGlobalSetting(a, STAY, STAY_ON)
        }
        step("screen timeout") {
            o.keep(TIMEOUT, Settings.System.getString(cr, TIMEOUT), NEVER); d.setSystemSetting(a, TIMEOUT, NEVER)
        }
        step("keyguard") { d.setKeyguardDisabled(a, true) }
        if (installed(ctx, TAILSCALE)) {
            step("vpn") { d.setAlwaysOnVpnPackage(a, TAILSCALE, false) } // false: no lockdown, the LAN stays reachable without the VPN
            step("tailscale policy") { tailscale(ctx, null, null) }
        }
    }

    /**
     * Tailscale's system policies (tailscale.com/kb/1315/mdm-keys, Android ≥ 1.74 for AuthKey, ≥ 1.80 for Hostname).
     * [authKey] null keeps the one already set; a one-off key is spent at the first login.
     */
    fun tailscale(ctx: Context, authKey: String?, hostname: String?) {
        if (!active(ctx)) return
        val d = dpm(ctx); val a = admin(ctx)
        val b = Bundle(d.getApplicationRestrictions(a, TAILSCALE))
        authKey?.let { b.putString("AuthKey", it) }
        b.putString("Hostname", hostname ?: b.getString("Hostname") ?: "cucina")
        b.putBoolean("ForceEnabled", true) // deprecated in 1.84 for AlwaysOn.Enabled: set both
        b.putBoolean("AlwaysOn.Enabled", true)
        d.setApplicationRestrictions(a, TAILSCALE, b)
    }

    /** DevicePolicyManager.reboot; false when we are not the owner. */
    fun reboot(ctx: Context): Boolean = active(ctx).also { if (it) dpm(ctx).reboot(admin(ctx)) }

    /** Cooperative exit: undo our policies and give up device ownership (then a new signature or a rollback needs no wipe). */
    @Suppress("DEPRECATION")
    fun release(ctx: Context): Boolean {
        if (!active(ctx)) return false
        val d = dpm(ctx); val a = admin(ctx)
        step("home") { d.clearPackagePersistentPreferredActivities(a, ctx.packageName) }
        step("stock launcher") { d.setApplicationHidden(a, STOCK_HOME, false) } // first: without us HOME needs it
        step("keyguard") { d.setKeyguardDisabled(a, false) }
        val o = originals(ctx) // the screen timeout and stay-awake back to what they were before apply(), while we still may set them
        step("stay awake") { d.setGlobalSetting(a, STAY, o.back(STAY, "0")) }
        step("screen timeout") { d.setSystemSetting(a, TIMEOUT, o.back(TIMEOUT, "60000")) }
        ctx.getSharedPreferences("device_owner", Context.MODE_PRIVATE).edit().clear().commit() // the next apply() keeps what it finds then
        step("vpn") { d.setAlwaysOnVpnPackage(a, null, false) }
        step("tailscale policy") { d.setApplicationRestrictions(a, TAILSCALE, Bundle()) }
        d.clearDeviceOwnerApp(ctx.packageName) // deprecated but the only self-release on Android 11; must not be skipped
        Log.i(TAG, "device owner released")
        return !active(ctx)
    }

    private fun originals(ctx: Context) = ctx.getSharedPreferences("device_owner", Context.MODE_PRIVATE).let { p ->
        Originals({ p.getString(it, null) }, { k, v -> p.edit().putString(k, v).commit() })
    }

    private const val STAY = Settings.Global.STAY_ON_WHILE_PLUGGED_IN
    private const val STAY_ON = "7"
    private const val TIMEOUT = Settings.System.SCREEN_OFF_TIMEOUT
    private val NEVER = Int.MAX_VALUE.toString()

    private fun installed(ctx: Context, pkg: String) = runCatching { ctx.packageManager.getPackageInfo(pkg, 0) }.isSuccess

    private inline fun step(what: String, f: () -> Unit) = runCatching(f).onFailure { Log.w(TAG, "$what: ${it.javaClass.simpleName} ${it.message}") }
}

/** A setting's value from before [DeviceOwner.apply] first changed it, kept on disk so a later apply never saves our own value as the original. */
internal class Originals(private val get: (String) -> String?, private val put: (String, String) -> Unit) {
    /** Remembers [now] for [key] unless one is kept already or [now] is [ours] (an older build set it: the original is unknown). */
    fun keep(key: String, now: String?, ours: String) { if (get(key) == null) put(key, if (now == ours) NONE else now ?: NONE) }

    /** What to put back: the kept original, or [fallback] when there is none. */
    fun back(key: String, fallback: String): String = get(key)?.takeIf { it != NONE } ?: fallback

    private companion object { const val NONE = "-" }
}
