package it.cyberzec.cybertick

import android.app.AlarmManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.IBinder
import android.os.SystemClock
import android.util.Log
import kotlinx.coroutines.delay
import java.io.File

/**
 * Brings the kiosk back after ANY death of the process (kill, low memory, native crash, restart_app): Android then resumes
 * whatever task was behind ours (Tailscale, Settings) and starts HOME only when there is none. Two ways back, both landing in
 * [onStartCommand]; as device owner we may start our activity from the background:
 * - START_STICKY: Android restarts this service (null intent) a second after a death, but backs off ×4 per death (minutes soon);
 * - [guard], a dead man's alarm re-armed every 3 s while we live: it goes off at most 8 s after a death, whatever the backoff.
 * Paused like the watchdog by /data/local/tmp/cybertick.nowatch (tools/echo.sh rescue / resume).
 */
class KeepAlive : Service() {
    override fun onBind(i: Intent?): IBinder? = null

    override fun onStartCommand(i: Intent?, flags: Int, startId: Int): Int {
        if ((i == null || i.getBooleanExtra(REVIVE, false)) && !File(PAUSE).exists()) {
            Log.i(TAG, "revived (${if (i == null) "service restart" else "alarm"}): kiosk back in front")
            startActivity(Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        return START_STICKY
    }

    companion object {
        private const val TAG = "CyberTick"
        private const val PAUSE = "/data/local/tmp/cybertick.nowatch"
        private const val REVIVE = "revive"

        fun start(ctx: Context) = runCatching { ctx.startService(Intent(ctx, KeepAlive::class.java)) }
            .onFailure { Log.w(TAG, "keep-alive: ${it.message}") } // a background start Android refuses: the alarm still works

        /** While the process lives the alarm never goes off: each turn pushes it 8 s ahead. */
        suspend fun guard(ctx: Context) { while (true) { arm(ctx, 8_000); delay(3_000) } }

        /** (Re)sets the one revive alarm [ms] from now (Android makes it at least 5 s). */
        fun arm(ctx: Context, ms: Long) {
            val pi = PendingIntent.getService(ctx, 0, Intent(ctx, KeepAlive::class.java).putExtra(REVIVE, true), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            val am = ctx.getSystemService(AlarmManager::class.java); val at = SystemClock.elapsedRealtime() + ms
            runCatching { am.setExact(AlarmManager.ELAPSED_REALTIME, at, pi) }.onFailure { am.set(AlarmManager.ELAPSED_REALTIME, at, pi) } // Android 12+ may deny exact alarms
        }
    }
}
