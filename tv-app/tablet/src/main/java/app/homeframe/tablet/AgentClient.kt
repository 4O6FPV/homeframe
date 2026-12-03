package app.homeframe.tablet

import android.util.Log
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import okhttp3.HttpUrl.Companion.toHttpUrl
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicLong
import kotlin.coroutines.coroutineContext

/**
 * HTTP and the directive socket, the Pi agent's client (agent/hadash_agent/server.py)
 * in OkHttp. The credential is the panel's device token in `X-Panel-Token`, exactly
 * as the Pi sends it. Neither the token nor a URL carrying it is ever logged.
 */
class AgentClient(
    private val token: () -> String,
    var baseUrl: String,
    /**
     * The cookies to send to a URL, or null: the personal app passes its board's, so a
     * proxy sign-in (Authelia) made in the board also covers its checks away from home.
     */
    private val cookies: ((String) -> String?)? = null,
    connectSeconds: Long = 10,
) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(connectSeconds, TimeUnit.SECONDS).readTimeout(15, TimeUnit.SECONDS)
        .callTimeout(20, TimeUnit.SECONDS).build()

    /** Consecutive failures, for discovery's threshold; any answer resets it. */
    @Volatile var unreachableStreak = 0; private set
    /** A 401/403: the token was revoked, or an adopted address is not our server. */
    @Volatile var rejected = false; private set
    /** The last answer was a proxy's sign-in page, not the server ([SignInWall]). */
    @Volatile var signInWall = false; private set

    private fun request(path: String): Request.Builder {
        val url = baseUrl.trimEnd('/') + path
        val b = Request.Builder().url(url).header("X-Panel-Token", token())
        cookies?.let { jar -> runCatching { jar(url) }.getOrNull()?.takeIf { it.isNotBlank() }?.let { b.header("Cookie", it) } }
        return b
    }

    private suspend fun call(req: Request): JsonObject? = withContext(Dispatchers.IO) {
        try {
            http.newCall(req).execute().use { r -> handle(r) }
        } catch (e: Exception) {
            unreachableStreak++
            ServerReach.failed()
            Log.w(TAG, "server unreachable (${e.javaClass.simpleName}), streak $unreachableStreak")
            null
        }
    }

    private fun handle(r: Response): JsonObject? {
        val asked = runCatching { baseUrl.toHttpUrl().host }.getOrDefault(r.request.url.host)
        signInWall = SignInWall.detect(r.code, r.header("Content-Type"), asked, r.request.url.host)
        if (signInWall) {
            // Reached, but a proxy wants a sign-in first: not a revoked token.
            unreachableStreak++
            Log.w(TAG, "a sign-in page answered instead of the server (${r.code})")
            return null
        }
        if (r.code == 401 || r.code == 403) {
            rejected = true; unreachableStreak++
            ServerReach.failed()
            Log.e(TAG, "server rejected the panel token (${r.code}); re-provision this tablet from the admin")
            return null
        }
        unreachableStreak = 0; rejected = false
        // A proxy's 502/503 is a server that is not there, as far as an alarm is concerned.
        if (r.code >= 500) ServerReach.failed() else ServerReach.ok()
        if (!r.isSuccessful) { Log.w(TAG, "request failed: ${r.code}"); return null }
        return runCatching { json.parseToJsonElement(r.body?.string().orEmpty()).jsonObject }.getOrNull()
    }

    suspend fun fetchConfig(): JsonObject? = call(request("/api/agent/config").get().build())

    suspend fun report(body: JsonObject): JsonObject? =
        call(request("/api/agent/report").post(body.toString().toRequestBody(JSON)).build())

    /** The motion sensor changed (`POST /api/agent/motion`): Home Assistant hears it now, not next heartbeat. */
    suspend fun reportMotion(on: Boolean, source: String?): JsonObject? {
        val body = buildJsonObject {
            put("motion", on)
            source?.let { put("source", it) }
        }
        return call(request("/api/agent/motion").post(body.toString().toRequestBody(JSON)).build())
    }

    /**
     * Snooze or Dismiss from the native alarm ring (`POST /api/agent/alarms/{id}/{kind}`).
     * The status code, or null when the server could not be reached; the caller's queue
     * decides what is worth retrying ([AlarmQueue.settled]). [pressedAt] is when it was
     * pressed (epoch ms): a snooze pressed offline and sent later rings again counted from
     * the press, not from when the server heard of it.
     */
    suspend fun alarmAction(id: String, kind: String, pressedAt: Long? = null): Int? = withContext(Dispatchers.IO) {
        runCatching {
            val url = baseUrl.trimEnd('/').toHttpUrl().newBuilder()
                .addPathSegments("api/agent/alarms").addPathSegment(id).addPathSegment(kind).build()
            val req = Request.Builder().url(url).header("X-Panel-Token", token()).post((pressedAt?.let { """{"at":$it}""" } ?: "{}").toRequestBody(JSON)).build()
            http.newCall(req).execute().use { it.code }
        }.getOrNull().also { code -> if (code != null && code < 500) ServerReach.ok() else ServerReach.failed() }
    }

    // --- the personal app (#90, Personal.kt) ------------------------------------

    /** `GET /api/agent/personal`: its use, its person, the messages for it, their next event. */
    suspend fun personal(): JsonObject? = call(request("/api/agent/personal").get().build())

    /**
     * `POST /api/messages/{id}/seen`: a message opened from its notification is seen, gone
     * from every screen. The CSRF check is a double submit (a cookie and a header that
     * match); a client that is not a browser makes up the pair itself.
     */
    suspend fun messageSeen(id: String): Int? = withContext(Dispatchers.IO) {
        runCatching {
            val nonce = java.util.UUID.randomUUID().toString().replace("-", "")
            val b = request("/api/messages/$id/seen").post("{}".toRequestBody(JSON)).header("X-CSRF-Token", nonce)
            val jar = b.build().header("Cookie")
            b.header("Cookie", listOfNotNull(jar, "hadash_csrf=$nonce").joinToString("; "))
            http.newCall(b.build()).execute().use { it.code }
        }.getOrNull()
    }

    /** `POST /api/agent/use`: the status (409: nobody chosen for it yet) and the answer. */
    suspend fun setUse(use: String): Pair<Int?, JsonObject?> = raw(request("/api/agent/use")
        .post(buildJsonObject { put("use", use) }.toString().toRequestBody(JSON)).build())

    /** `GET /api/agent/tile`: the scenes and scripts the quick-settings tile may run. */
    suspend fun tileChoices(): JsonObject? = call(request("/api/agent/tile").get().build())

    /** `POST /api/agent/tile`: run its scene or script; the status and the answer. */
    suspend fun runTile(entityId: String): Pair<Int?, JsonObject?> = raw(request("/api/agent/tile")
        .post(buildJsonObject { put("entity_id", entityId) }.toString().toRequestBody(JSON)).build())

    /** A call whose refusal is worth saying (its status and `detail`), not only null. */
    private suspend fun raw(req: Request): Pair<Int?, JsonObject?> = withContext(Dispatchers.IO) {
        runCatching {
            http.newCall(req).execute().use { r ->
                r.code to runCatching { json.parseToJsonElement(r.body?.string().orEmpty()).jsonObject }.getOrNull()
            }
        }.getOrElse { null to null }
    }

    /** The glass for the admin's remote view; the server takes JPEG only (api/agent.py). */
    suspend fun uploadScreenshot(jpeg: ByteArray): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            http.newCall(request("/api/agent/screenshot").post(jpeg.toRequestBody(JPEG)).build())
                .execute().use { it.isSuccessful }
        }.getOrDefault(false)
    }

    /**
     * One socket session: returns when it ends. Liveness is application-level, as the
     * Pi's: our own `ping` every [pingMs], and a session with no application frame for
     * three of those is treated as dead whatever the transport says.
     */
    suspend fun listen(onDirective: (Directive) -> Unit, onOpen: () -> Unit, pingMs: Long = 20_000) {
        val done = CompletableDeferred<Unit>()
        val lastApp = AtomicLong(System.currentTimeMillis())
        val ws = http.newWebSocket(
            Request.Builder().url(Urls.websocket(baseUrl)).header("X-Panel-Token", token()).build(),
            object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) { lastApp.set(System.currentTimeMillis()); ServerReach.ok(); onOpen() }
                override fun onMessage(webSocket: WebSocket, text: String) {
                    lastApp.set(System.currentTimeMillis())
                    when (val d = Directive.parse(text)) {
                        null -> {}
                        Directive.Ping -> webSocket.send("""{"type":"pong"}""")
                        is Directive.Ignored -> if (d.type !in setOf("hello", "pong")) Log.d(TAG, "ignored directive ${d.type}")
                        else -> onDirective(d)
                    }
                }
                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(1000, null); done.complete(Unit) }
                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { done.complete(Unit) }
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    if (response?.code == 401 || response?.code == 403) rejected = true
                    done.complete(Unit)
                }
            })
        try {
            while (coroutineContext.isActive && !done.isCompleted) {
                if (withTimeoutOrNull(pingMs) { done.await() } != null) break
                if (System.currentTimeMillis() - lastApp.get() > pingMs * 3) { Log.w(TAG, "directive socket stale; reconnecting"); break }
                ws.send("""{"type":"ping"}""")
            }
        } finally {
            ws.cancel()
        }
    }

    companion object {
        private const val TAG = "HfAgent"
        private val JSON = "application/json".toMediaType()
        private val JPEG = "image/jpeg".toMediaType()
    }
}

/**
 * When the server last answered and last failed to, process-wide (every [AgentClient]
 * reports here), so an alarm that comes due knows at once whether the page can ring
 * it ([AlarmPolicy.recentlyUp]).
 */
object ServerReach {
    @Volatile var lastOk = 0L; private set
    @Volatile var lastFail = 0L; private set

    fun ok() { lastOk = System.currentTimeMillis() }
    fun failed() { lastFail = System.currentTimeMillis() }
    fun recentlyUp(now: Long = System.currentTimeMillis()): Boolean = AlarmPolicy.recentlyUp(lastOk, lastFail, now)
}
