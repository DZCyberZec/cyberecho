package it.cyberzec.cybertick

import com.cybertick.voice.StopTarget
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.util.Log
import androidx.core.content.edit
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.serialization.Serializable
import java.time.Instant
import java.time.ZoneId
import java.util.UUID

/**
 * An alarm as TECHO5 keeps one: [days] is a bit set, bit 0 Sunday .. bit 6 Saturday, 0 = once.
 * [at] > 0 marks a snooze (a one-off at that epoch ms, hidden from the lists). [nextAt] is the next ring, 0 when off.
 */
@Serializable
data class Alarm(
    val id: String, val hour: Int, val minute: Int, val days: Int = 0, val label: String = "",
    val on: Boolean = true, val at: Long = 0, val nextAt: Long = 0,
) {
    val snooze get() = at > 0
    val hhmm get() = "%02d:%02d".format(hour, minute)
}

/** TECHO5's config.ParseDays / DaysLabel. */
object Days {
    const val ONCE = 0
    const val EVERY = 0x7f
    const val WEEKDAYS = 0x3e
    const val WEEKENDS = 0x41
    private val EN = listOf("sun", "mon", "tue", "wed", "thu", "fri", "sat")
    private val IT = listOf("dom", "lun", "mar", "mer", "gio", "ven", "sab")

    fun parse(s: String): Int = when (val v = s.trim().lowercase()) {
        "", "once", "today", "tomorrow" -> ONCE // tools.go: "today"/"tomorrow" are the next time it comes round
        "daily", "every day", "everyday" -> EVERY
        "weekdays" -> WEEKDAYS
        "weekends" -> WEEKENDS
        else -> v.split(',', ' ').filter { it.isNotBlank() }.fold(0) { acc, part ->
            val i = EN.indexOfFirst { part.startsWith(it) }
            require(i >= 0) { "alarms: \"$part\" is not a day" }
            acc or (1 shl i)
        }
    }

    fun label(d: Int): String = when (d and EVERY) {
        ONCE -> "once"; EVERY -> "every day"; WEEKDAYS -> "weekdays"; WEEKENDS -> "weekends"
        else -> EN.indices.filter { d and (1 shl it) != 0 }.joinToString(" ") { EN[it].replaceFirstChar(Char::uppercase) }
    }

    fun italian(d: Int): String = when (d and EVERY) {
        ONCE -> "una volta"; EVERY -> "ogni giorno"; WEEKDAYS -> "feriali"; WEEKENDS -> "fine settimana"
        else -> IT.indices.filter { d and (1 shl it) != 0 }.joinToString(" ") { IT[it] }
    }
}

/** What the ring overlay and the notification call an alarm. */
fun ringTitle(a: Alarm) = a.label.ifEmpty { "Sveglia ${a.hhmm}" }

/** The alarm that has just started ringing (not the one already announced as [prevId]), else null. */
fun newRing(prevId: String?, now: Alarm?): Alarm? = now?.takeIf { it.id != prevId }

/** What a ring notification says: (key, title, text). None while MainActivity is in front (its overlay is the ring) or nothing rings. */
fun ringNote(a: Alarm?, t: Timer?, foreground: Boolean): Triple<String, String, String>? = when {
    foreground -> null
    a != null -> Triple(a.id, ringTitle(a), a.hhmm)
    t != null -> Triple(t.id, t.label.ifEmpty { "Timer" }, "Timer scaduto")
    else -> null
}

/** True while MainActivity is resumed (set there). */
object Foreground { @Volatile var on = false }

/** A ring in progress, kept so a process that dies while ringing resumes it. */
@Serializable
data class RingState(val alarm: Alarm, val since: Long)

/**
 * A ringing alarm must be seen even when another app is in front or the screen is off: a full-screen-intent
 * notification (the system turns the screen on and opens MainActivity, whose RingOverlay shows Ferma/Posticipa).
 */
class RingNotifier(private val ctx: Context) {
    private val nm = ctx.getSystemService(NotificationManager::class.java)

    init { nm.cancel(ID) } // one left by a process that died while ringing

    fun show(title: String, text: String) {
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "Sveglie", NotificationManager.IMPORTANCE_HIGH).apply { setSound(null, null) }) // the Ringer plays the sound
        val pi = PendingIntent.getActivity(ctx, 8, Intent(ctx, MainActivity::class.java).setAction(AlarmController.ACTION_ALARM)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        nm.notify(ID, Notification.Builder(ctx, CHANNEL).setSmallIcon(android.R.drawable.ic_lock_idle_alarm)
            .setContentTitle(title).setContentText(text).setCategory(Notification.CATEGORY_ALARM)
            .setOngoing(true).setContentIntent(pi).setFullScreenIntent(pi, true).build())
    }

    fun clear() = nm.cancel(ID)

    private companion object { const val CHANNEL = "alarm_ring"; const val ID = 7 }
}

/** tools.go alarmClock: without am/pm, 1..3 is the afternoon; 12 is noon. */
fun alarmClock(s: String): Pair<Int, Int> {
    var v = s.lowercase().filterNot { it.isWhitespace() }.replace("a.m.", "am").replace("p.m.", "pm")
    val pm = v.endsWith("pm"); val am = v.endsWith("am")
    v = v.removeSuffix("pm").removeSuffix("am")
    val parts = v.split(":", limit = 2)
    val h = parts[0].toIntOrNull(); val m = (parts.getOrNull(1) ?: "0").toIntOrNull()
    require(h != null && m != null && h in 0..23 && m in 0..59) { "\"$s\" is not a time of day" }
    require(!((am || pm) && (h < 1 || h > 12))) { "\"$s\" is not a time of day" }
    val hour = when {
        pm && h < 12 -> h + 12
        am && h == 12 -> 0
        !am && !pm && h in 1..3 -> h + 12
        else -> h
    }
    return hour to m
}

/** Pure alarm logic: persistence is a callback, time and zone are injected. */
class AlarmEngine(
    initial: List<Alarm>, private val clock: () -> Long, private val zone: () -> ZoneId,
    restored: RingState? = null, maxRingMs: Long = 5 * 60_000L, private val saveRing: (RingState?) -> Unit = {},
    private val save: (List<Alarm>) -> Unit,
) {
    // a once alarm missed while the process was dead beyond the grace is gone, not moved to tomorrow
    private val all = MutableStateFlow(initial.map { a ->
        val after = clock() - GRACE_MS
        if (!a.snooze && a.days == Days.ONCE && a.nextAt in 1..after) a.copy(on = false, nextAt = 0) else rearm(a, after)
    })
    private val live = restored?.takeIf { clock() - it.since < maxRingMs }
    private val ring = MutableStateFlow(live?.alarm)
    private var ringSince = live?.since ?: 0L
    val alarms: StateFlow<List<Alarm>> = all
    val ringing: StateFlow<Alarm?> = ring

    /** The ones a person sets (snoozes are not listed), by time of day. */
    fun list() = all.value.filterNot { it.snooze }.sortedBy { it.hour * 60 + it.minute }

    fun set(hour: Int, minute: Int, days: Int, label: String): Alarm {
        val a = rearm(Alarm(UUID.randomUUID().toString().take(8), hour, minute, days and Days.EVERY, label.trim().take(40)), clock())
        put(all.value + a)
        return a
    }

    fun delete(id: String): Boolean {
        val before = all.value
        put(before.filterNot { it.id == id })
        if (ring.value?.id == id) setRing(null)
        return before.size != all.value.size
    }

    /** Edits an alarm in place and re-arms it (on); false when [id] is gone. */
    fun update(id: String, hour: Int, minute: Int, days: Int, label: String): Boolean {
        require(hour in 0..23 && minute in 0..59) { "ora non valida" }
        if (all.value.none { it.id == id }) return false
        put(all.value.map { if (it.id == id) rearm(it.copy(hour = hour, minute = minute, days = days and Days.EVERY, label = label.trim().take(40), on = true), clock()) else it })
        return true
    }

    fun setOn(id: String, on: Boolean) = put(all.value.map { if (it.id == id) rearm(it.copy(on = on), clock()) else it })

    /** The soonest ring, for AlarmManager. */
    fun next(): Alarm? = all.value.filter { it.on && it.nextAt > 0 }.minByOrNull { it.nextAt }

    /** Rings what is due; stops a ring left going for [maxRingMs]. Returns what rings. */
    fun tick(maxRingMs: Long): Alarm? {
        val now = clock()
        ring.value?.let { if (now - ringSince > maxRingMs) setRing(null) }
        val due = all.value.firstOrNull { it.on && it.nextAt in 1..now }
        if (due != null) {
            setRing(due, now)
            // a once alarm stays listed, off; a snooze is gone; a repeating one moves to its next day
            put(all.value.mapNotNull { a ->
                when {
                    a.id != due.id -> a
                    a.snooze -> null
                    a.days == Days.ONCE -> a.copy(on = false, nextAt = 0)
                    else -> rearm(a, now + 60_000)
                }
            })
        }
        return ring.value
    }

    fun stop(): Boolean = (ring.value != null).also { setRing(null) }

    /** Stops the ring and rings again in [minutes]. */
    fun snooze(minutes: Int) {
        val r = ring.value ?: return
        setRing(null)
        val at = clock() + minutes.coerceIn(1, 60) * 60_000L
        val t = Instant.ofEpochMilli(at).atZone(zone())
        put(all.value + Alarm("z" + UUID.randomUUID().toString().take(7), t.hour, t.minute, Days.ONCE, r.label, at = at, nextAt = at))
    }

    private fun put(list: List<Alarm>) { all.value = list; save(list) }

    private fun setRing(a: Alarm?, since: Long = 0) { ring.value = a; ringSince = since; saveRing(a?.let { RingState(it, since) }) }

    /** Recomputes every nextAt (time zone or clock changed). */
    fun rearmAll() { val n = all.value.map { rearm(it, clock()) }; if (n != all.value) put(n) }

    /** [a] with nextAt = its first ring after [after]; missed rings (process dead longer than the grace) are skipped. */
    private fun rearm(a: Alarm, after: Long): Alarm {
        if (!a.on) return a.copy(nextAt = 0)
        if (a.snooze) return if (a.at > after) a.copy(nextAt = a.at) else a.copy(on = false, nextAt = 0)
        val z = zone()
        val from = Instant.ofEpochMilli(after).atZone(z)
        for (i in 0..7) {
            val c = from.toLocalDate().plusDays(i.toLong()).atTime(a.hour, a.minute).atZone(z)
            val bit = 1 shl (c.dayOfWeek.value % 7) // java: Mon=1..Sun=7 -> Sun=0
            if (c.toInstant().toEpochMilli() > after && (a.days == Days.ONCE || a.days and bit != 0)) return a.copy(nextAt = c.toInstant().toEpochMilli())
        }
        return a.copy(nextAt = 0)
    }

    companion object {
        /** On restart, an alarm missed by up to this long still rings. */
        const val GRACE_MS = 10 * 60_000L
    }
}

/**
 * «Stop» said over a ring: ends what rang when the wake word was heard (the alarm [a], the timers [ts]), or only what it names
 * ([target]), and nothing else. False when none of that rings any more.
 */
internal fun stopRing(alarms: AlarmEngine, timers: TimerEngine, a: Alarm?, ts: List<Timer>, target: StopTarget): Boolean {
    val alarm = target != StopTarget.Timer && a != null && alarms.ringing.value?.id == a.id && alarms.stop()
    val timer = target != StopTarget.Alarm && ts.count { t -> timers.list().any { it.id == t.id && it.endsAt == t.endsAt } && timers.cancel(t.id) } > 0
    return alarm || timer
}

/** [AlarmEngine] on the device: persisted, and armed with AlarmManager.setAlarmClock so it rings with the process dead. */
class AlarmController(private val ctx: Context, zone: () -> ZoneId, maxRingMs: Long = 5 * 60_000L) {
    private val prefs = ctx.getSharedPreferences("alarms", Context.MODE_PRIVATE)
    val engine = AlarmEngine(
        runCatching { json.decodeFromString<List<Alarm>>(prefs.getString("list", "[]")!!) }.getOrDefault(emptyList()),
        System::currentTimeMillis, zone,
        runCatching { json.decodeFromString<RingState>(prefs.getString("ring", null)!!) }.getOrNull(), maxRingMs,
        { r -> prefs.edit { if (r == null) remove("ring") else putString("ring", json.encodeToString(r)) } },
    ) { prefs.edit { putString("list", json.encodeToString(it)) }; schedule(it) }

    init { schedule(engine.alarms.value) }

    private fun schedule(list: List<Alarm>) {
        val am = ctx.getSystemService(AlarmManager::class.java)
        val pi = PendingIntent.getActivity(ctx, 7, Intent(ctx, MainActivity::class.java).setAction(ACTION_ALARM)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val next = list.filter { it.on && it.nextAt > 0 }.minOfOrNull { it.nextAt }
        try {
            if (next == null) am.cancel(pi) else am.setAlarmClock(AlarmManager.AlarmClockInfo(next, pi), pi)
        } catch (e: SecurityException) {
            Log.w("Alarms", "exact alarm not allowed: rings only while CyberTick runs", e) // Android 12+ without SCHEDULE_EXACT_ALARM
        }
    }

    companion object {
        const val ACTION_ALARM = "it.cyberzec.cybertick.ALARM"
    }
}
