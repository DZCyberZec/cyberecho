package it.cyberzec.cybertick

import android.content.Context
import java.time.Instant
import java.time.temporal.ChronoUnit

/**
 * A6: keeps the last uncaught crash as "Class at file:line, time" (never the message: it can hold user text) and the
 * heartbeat sends it. Also counts recent crashes so the OTA can tell a crash loop after an update.
 */
object CrashReporter {
    private const val PREFS = "crash"

    fun install(ctx: Context) {
        val prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching {
                val now = System.currentTimeMillis()
                val recent = prefs.getString("recent", "").orEmpty().split(',').mapNotNull { it.toLongOrNull() }.filter { now - it < 10 * 60_000 }
                // commit, not apply: the process dies right after
                prefs.edit().putString("last", summary(e, now)).putString("recent", (recent + now).joinToString(","))
                    .putInt("version", Version.code).commit()
            }
            previous?.uncaughtException(t, e)
        }
    }

    /** A crash the handler above cannot see (native): [what] instead of a class and line. */
    fun note(ctx: Context, what: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putString("last", "$what, v${Version.code}, ${Instant.now().truncatedTo(ChronoUnit.SECONDS)}").apply()
    }

    fun last(ctx: Context): String? = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString("last", null)

    /** Crashes of this version in the last 10 minutes. */
    fun recent(ctx: Context): Int {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (p.getInt("version", -1) != Version.code) return 0
        val now = System.currentTimeMillis()
        return p.getString("recent", "").orEmpty().split(',').mapNotNull { it.toLongOrNull() }.count { now - it < 10 * 60_000 }
    }

    /** Root cause class and the first frame in our code (else the first frame): no message, no user data. */
    fun summary(e: Throwable, at: Long): String {
        var root = e
        while (root.cause != null && root.cause !== root) root = root.cause!!
        val frames = root.stackTrace.ifEmpty { e.stackTrace }
        val f = frames.firstOrNull { it.className.startsWith("it.cyberzec.") || it.className.startsWith("com.cybertick.") } ?: frames.firstOrNull()
        val where = f?.let { "${it.className.substringAfterLast('.')}.${it.methodName}(${it.fileName}:${it.lineNumber})" } ?: "?"
        return "${root.javaClass.name} at $where, v${Version.code}, ${Instant.ofEpochMilli(at).truncatedTo(ChronoUnit.SECONDS)}".take(300)
    }
}
