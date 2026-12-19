package it.cyberzec.cybertick

import com.cybertick.voice.Diag
import okhttp3.ConnectionPool
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

/** Backend contract v1. Blocking calls: run them on Dispatchers.IO. */
class Api(server: String, private val token: String, private val http: OkHttpClient = client) {
    private val base = server.trim().trimEnd('/').toHttpUrl()

    fun stateRaw(): String = call(get("api/v1/state"))
    fun state(): State = json.decodeFromString(stateRaw())
    fun profileRaw(): String = call(get("api/v1/profile"))
    fun profile(): Profile = json.decodeFromString(profileRaw())

    /** The voice bridge's bearer key; only for devices whose profile has a voice section. */
    fun voiceSecret(): String = json.decodeFromString<kotlinx.serialization.json.JsonObject>(call(get("api/v1/voice-secret")))["llm_key"]
        .let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content.orEmpty() }

    fun toggle(entityId: String) {
        val url = base.newBuilder().addPathSegments("api/v1/lights").addPathSegment(entityId).addPathSegment("toggle").build()
        call(auth(Request.Builder().url(url)).post("{}".toRequestBody()).build())
    }

    /** POST a JSON [body] to [path] (e.g. "api/v1/shopping/items"), returning the response body. */
    fun post(path: String, body: String = "{}"): String =
        call(auth(Request.Builder().url(url(path))).post(body.toRequestBody(JSON)).build())

    /** The kitchen photo (camera_photo, HANDOFF §12bb): POST [jpeg] to [path]?req=[req]. */
    fun postJpeg(path: String, req: String, jpeg: ByteArray): String =
        call(auth(Request.Builder().url(base.newBuilder().addPathSegments(path).addQueryParameter("req", req).build())).post(jpeg.toRequestBody(JPEG)).build())

    /** GET [path] as raw bytes (camera snapshots, radar tiles). */
    fun bytes(path: String): ByteArray = http.newCall(get(path)).execute().use { r ->
        refused(r)
        if (!r.isSuccessful) throw IOException("HTTP ${r.code} ${r.request.url.encodedPath}")
        r.body?.bytes() ?: ByteArray(0)
    }

    private fun url(path: String) = base.newBuilder().addPathSegments(path).build()
    internal fun get(path: String) = auth(Request.Builder().url(url(path))).build()
    internal fun auth(b: Request.Builder) = b.header("Authorization", "Bearer $token")

    // A POST may already have been acted on (shopping, scenes, acks) when the connection fails: never replay it behind the caller's
    // back; the callers that must deliver (the Spesa queue, the command acks) replay it themselves. GETs keep OkHttp's retry.
    // Without the retry a POST must never ride a pooled connection: cucina-app answers HTTP/1.0 and closes after every reply,
    // OkHttp pools it anyway, and the next POST on it fails ("unexpected end of stream"). So POSTs get a pool that keeps none.
    private val postHttp by lazy { http.newBuilder().retryOnConnectionFailure(false).connectionPool(ConnectionPool(0, 1, TimeUnit.SECONDS)).build() }
    private fun client(req: Request) = if (req.method == "GET") http else postHttp

    internal fun call(req: Request): String = client(req).newCall(req).execute().use { r ->
        refused(r)
        if (!r.isSuccessful) throw IOException("HTTP ${r.code} ${req.url.encodedPath}")
        r.body?.string() ?: ""
    }

    /** Which call the server refused for its token (diagnostics). */
    private fun refused(r: okhttp3.Response) { if (r.code == 401) Diag.log { "http 401 ${r.request.method} ${r.request.url.encodedPath} (device token)" } }

    companion object {
        private val JSON = "application/json".toMediaType()
        private val JPEG = "image/jpeg".toMediaType()
        val client: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(4, TimeUnit.SECONDS).readTimeout(6, TimeUnit.SECONDS).callTimeout(8, TimeUnit.SECONDS)
            .build()
    }
}
