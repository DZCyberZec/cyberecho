package it.cyberzec.cybertick

import android.content.BroadcastReceiver
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.Process
import android.os.SystemClock
import android.util.Log
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.intOrNull
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.Request
import java.util.concurrent.TimeUnit

/**
 * A5: commands queued on cucina-app (commands.py, contract in cybertickos/ACCESSO-DOPO-FLASH.md). They arrive in the
 * heartbeat reply and on a long poll (GET /api/v1/commands?wait=25), both behind this device's bearer token, and each is
 * confirmed with POST /api/v1/commands/<id>/ack {status: done|failed, detail}. Only the names in [run] exist.
 * Idempotent: a command id is recorded (on disk) before it runs, so a redelivery, even after the reboot it caused, is only
 * acknowledged again. An ack the server did not take (its reply lost, the server away) is kept in [Unacked] and sent again
 * with every later poll or heartbeat reply until the server answers it: a command that ran must not end up expired or failed there.
 */
class RemoteCommands(private val app: App) {
    @Serializable data class Cmd(val id: String, val name: String, val args: JsonObject = JsonObject(emptyMap()))
    @Serializable private data class Batch(val commands: List<JsonObject> = emptyList())

    private val prefs = app.getSharedPreferences("commands", Context.MODE_PRIVATE)
    private val lock = Mutex()
    private val sent = app.getSharedPreferences("commands_unacked", Context.MODE_PRIVATE)
    private val unacked = Unacked({ sent.getString("ids", "")!!.split('\n').filter { it.isNotEmpty() } }, { sent.edit().putString("ids", it.joinToString("\n")).commit() })

    /** Long poll forever; the heartbeat reply is the slower second path. */
    suspend fun loop() {
        while (true) {
            val hub = app.hub
            if (!hub.configured) { delay(30_000); continue }
            val t0 = SystemClock.elapsedRealtime()
            val got = runCatching {
                val api = Api(hub.server, hub.token, longPoll)
                val url = hub.server.trim().trimEnd('/').toHttpUrl().newBuilder().addPathSegments("api/v1/commands").addQueryParameter("wait", "25").build()
                parse(withContext(Dispatchers.IO) { api.call(api.auth(Request.Builder().url(url)).build()) }).also { handle(it) }.size
            }.onFailure { Log.i(TAG, "poll: ${it.javaClass.simpleName} ${it.message}") }.getOrNull()
            when {
                got == null -> delay(30_000) // server down or an old server without commands: no busy loop
                got == 0 && SystemClock.elapsedRealtime() - t0 < 5_000 -> delay(25_000) // a server (or proxy) that does not hold the poll
            }
        }
    }

    /** The heartbeat reply's "commands", if any. */
    suspend fun fromHeartbeat(reply: String) {
        runCatching { handle(parse(reply)) }
    }

    suspend fun handle(list: List<Cmd>) = lock.withLock {
        for (c in list) {
            done(c.id)?.let { ack(c.id, it.first, it.second); continue }
            // the app or the device goes away: record and confirm first (a reboot only if it can happen, else it fails below)
            if (c.name in AFTER_ACK && (c.name != "reboot" || DeviceOwner.active(app))) {
                record(c.id, "done", c.name); ack(c.id, "done", c.name)
                run(c); continue
            }
            val (st, detail) = runCatching { run(c) }.fold({ "done" to it }, { "failed" to (it.message ?: it.javaClass.simpleName) })
            record(c.id, st, detail); ack(c.id, st, detail)
        }
        // every poll and heartbeat reply, even an empty one, proves the server is back: confirm what it has not taken yet
        withContext(Dispatchers.IO) { unacked.resend(list.map { it.id }.toSet()) { id -> done(id)?.let { ack(id, it.first, it.second) } ?: true } }
    }

    /** Executes one command and returns a short detail; throws on refusal. */
    private suspend fun run(c: Cmd): String {
        Log.i(TAG, "command ${c.id} ${c.name} ${c.args}")
        val a = c.args
        fun bool(k: String) = (a[k] as? JsonPrimitive)?.booleanOrNull ?: error("$k: true|false")
        return when (c.name) {
            "restart_app" -> { restart(app); "restarting" }
            "reboot" -> { delay(1500); if (!DeviceOwner.reboot(app)) error("not device owner"); "rebooting" }
            // From the Home Assistant app: silence a ringing alarm/timer, or ring again in `min` minutes.
            "ring_stop" -> {
                val al = app.alarms.engine.stop(); val tm = app.timers.ringing.value != null
                app.timers.stopRinging()
                if (al || tm) "stopped" else "nothing ringing"
            }
            "ring_snooze" -> {
                val min = (a["min"] as? JsonPrimitive)?.intOrNull?.takeIf { it in 1..60 } ?: error("min 1..60")
                val tm = app.timers.ringing.value
                when {
                    app.alarms.engine.ringing.value != null -> { app.alarms.engine.snooze(min); "alarm snoozed $min min" }
                    tm != null -> { app.timers.extend(tm.id, min * 60_000L); "timer again in $min min" }
                    else -> "nothing ringing"
                }
            }
            "screen" -> echo("screen", if (bool("on")) "on" else "off")
            "adb" -> echo("adb", "wifi", if (bool("on")) "on" else "off")
            "brightness" -> {
                val p = a["pct"] as? JsonPrimitive ?: error("pct")
                if (p.content == "auto") app.settings.update { it.copy(brightnessAuto = true) }
                else { val pct = p.intOrNull?.takeIf { it in 1..100 } ?: error("pct 1..100|auto"); app.settings.update { it.copy(brightnessAuto = false, brightness = pct / 100f) } }
                "brightness ${p.content}"
            }
            "open" -> {
                val page = (a["page"] as? JsonPrimitive)?.content?.takeIf { PAGE.matches(it) } ?: error("page")
                // the DUMP-guarded alias accepts us (same uid): reuse MainActivity's own screen routing
                app.startActivity(Intent().setClassName(app, "${app.packageName}.Provision").putExtra("screen", page).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                "open $page"
            }
            // the kitchen camera (HANDOFF §12bb): refused as "closed" while privacy is on; see CameraShare
            "camera_photo" -> {
                val req = (a["req"] as? JsonPrimitive)?.content?.takeIf { REQ.matches(it) } ?: error("req")
                if (privacy()) error("closed")
                val jpeg = withContext(Dispatchers.IO) { CameraShare.photo(app) }
                withContext(Dispatchers.IO) { app.hub.api().postJpeg("api/v1/camera/frame", req, jpeg) }
                "photo ${jpeg.size} B"
            }
            "camera_live" -> if (!bool("on")) CameraShare.stopLive() else {
                if (!CameraShare.liveRunning && privacy()) error("closed")
                CameraShare.live(app, app.hub.server.trim().toHttpUrl().host)
            }
            else -> error("unknown command")
        }
    }

    /** Privacy on (the chip cuts camera and microphones); unknown counts as off: the camera then fails to open on its own. */
    private suspend fun privacy() = runCatching { echo("privacy") }.getOrNull()?.trim()?.startsWith("on") == true

    /** echo_service's broadcast (needs WRITE_SECURE_SETTINGS, granted by provisioning); its reply text, or throws. */
    private suspend fun echo(vararg words: String): String {
        val reply = CompletableDeferred<Pair<Int, String?>>()
        val i = Intent("me.jxl.echo.service.COMMAND").setComponent(ComponentName("me.jxl.echo.service", "me.jxl.echo.service.Commands"))
            .putExtra("argc", words.size).apply { words.forEachIndexed { k, w -> putExtra("arg$k", w) } }
        app.sendOrderedBroadcast(i, null, object : BroadcastReceiver() {
            override fun onReceive(c: Context, x: Intent) { reply.complete(resultCode to resultData) }
        }, Handler(Looper.getMainLooper()), NO_ANSWER, null, null)
        val (code, text) = withTimeoutOrNull(20_000) { reply.await() } ?: error("EchoService timeout")
        if (code == NO_ANSWER) error("EchoService not available (WRITE_SECURE_SETTINGS?)")
        if (code != 0) error("echo_service ${words.joinToString(" ")}: ${text?.take(100)}")
        return text?.take(100) ?: "ok"
    }

    /** True once the server has answered (a 404 too: it no longer knows the id, nothing is left to confirm). */
    private suspend fun ack(id: String, status: String, detail: String): Boolean = withContext(Dispatchers.IO) {
        val hub = app.hub
        runCatching { hub.api().post("api/v1/commands/$id/ack", json.encodeToString(JsonObject.serializer(), JsonObject(mapOf("status" to JsonPrimitive(status), "detail" to JsonPrimitive(detail.take(200)))))) }
            .onFailure { Log.i(TAG, "ack $id: ${it.message}") }
            .fold({ true }, { it.message?.startsWith("HTTP 404") == true })
            .also { if (it) unacked.clear(id) } // else: sent again by [Unacked.resend], or answered from done() on a redelivery
    }

    private fun done(id: String): Pair<String, String>? = prefs.getString(id, null)?.split('|')?.let { it[0] to it.getOrElse(1) { "" } }

    private suspend fun record(id: String, status: String, detail: String) = withContext(Dispatchers.IO) { // disk (commit) off the main thread
        val keep = prefs.all.entries.sortedBy { (it.value as? String)?.substringAfterLast('|')?.toLongOrNull() ?: 0 }.map { it.key }
        prefs.edit().apply { keep.dropLast(KEEP).forEach(::remove) }.putString(id, "$status|${detail.replace('|', '/')}|${System.currentTimeMillis()}").commit()
        unacked.mark(id) // before the ack: a death in between still leaves it to be confirmed
    }

    companion object {
        /**
         * A clean restart (no crash, so no "keeps stopping" dialog): the process exits and [KeepAlive] brings it back in front
         * (its alarm, here set to the soonest Android allows, ~5 s; often sooner by the service restart).
         */
        fun restart(ctx: Context) {
            KeepAlive.arm(ctx, 0)
            Handler(Looper.getMainLooper()).postDelayed({ Process.killProcess(Process.myPid()) }, 500)
        }

        /**
         * The reply's commands, one by one: a malformed one becomes an unknown command (acknowledged as failed, so the server
         * stops sending it) instead of failing the whole batch, the good ones with it, on every poll until they expire.
         */
        fun parse(reply: String): List<Cmd> = json.decodeFromString<Batch>(reply).commands.mapNotNull { o ->
            runCatching { json.decodeFromJsonElement(Cmd.serializer(), o) }.getOrElse {
                (o["id"] as? JsonPrimitive)?.takeIf { it.isString }?.let { Cmd(it.content, "malformed") }
            }
        }

        private const val TAG = "CyberTickCmd"
        private const val NO_ANSWER = Int.MIN_VALUE
        private const val KEEP = 49
        private val AFTER_ACK = setOf("restart_app", "reboot")
        private val PAGE = Regex("^[a-z][a-z0-9_-]{0,31}$")
        private val REQ = Regex("^[0-9a-f]{12}$")
        private val longPoll = Api.client.newBuilder().readTimeout(40, TimeUnit.SECONDS).callTimeout(45, TimeUnit.SECONDS).build()
    }
}

/** Ids of executed commands the server has not confirmed yet, oldest first and at most [keep] (the done list on disk holds their status), kept through [load] / [save]. */
internal class Unacked(private val load: () -> List<String>, private val save: (List<String>) -> Unit, private val keep: Int = 20) {
    fun ids(): List<String> = load()
    fun mark(id: String) = save((load() - id + id).takeLast(keep))
    fun clear(id: String) = save(load() - id)

    /** Offers each pending id (but not [skip]) to [send]; it is dropped once [send] says the server took it, and the first refusal stops the round (server away). */
    suspend fun resend(skip: Set<String>, send: suspend (String) -> Boolean) {
        for (id in load()) if (id !in skip) { if (send(id)) clear(id) else break }
    }
}
