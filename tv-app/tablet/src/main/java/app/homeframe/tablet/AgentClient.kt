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
import okhttp3.RequestBody.Companion.asRequestBody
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

    /** The proximity sensor went near or far (`POST /api/agent/proximity`), as [reportMotion] does for motion. */
    suspend fun reportProximity(near: Boolean): JsonObject? {
        val body = buildJsonObject { put("near", near) }
        return call(request("/api/agent/proximity").post(body.toString().toRequestBody(JSON)).build())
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

    /**
     * `GET /api/agent/personal`: its use, its person, the messages for it, their next
     * event; and, for the widgets placed ([widgets]: "chores", "household"), their data.
     */
    suspend fun personal(widgets: List<String> = emptyList()): JsonObject? = call(request(
        "/api/agent/personal" + if (widgets.isEmpty()) "" else "?widgets=" + widgets.joinToString(",")).get().build())

    // --- quick add, share and the offline queue (#127, Quick.kt) ---------------------

    /** `GET /api/agent/personal/quick`: what Quick add and Share offer, and the defaults. */
    suspend fun quickChoices(): JsonObject? = call(request("/api/agent/personal/quick").get().build())

    /** `POST /api/agent/personal/do`: one action; the status (null: no answer) and the answer. */
    suspend fun act(body: JsonObject): Pair<Int?, JsonObject?> =
        raw(request("/api/agent/personal/do").post(body.toString().toRequestBody(JSON)).build())

    /**
     * `POST /api/agent/personal/share`: a photo or a PDF to the household inbox (`to`
     * "inbox") or onto a screen now ("show"), multipart, from a copy in the app's files.
     */
    suspend fun share(file: java.io.File, mime: String, name: String, fields: Map<String, String>): Pair<Int?, JsonObject?> {
        val form = okhttp3.MultipartBody.Builder().setType(okhttp3.MultipartBody.FORM)
        fields.forEach { (k, v) -> form.addFormDataPart(k, v) }
        val fileName = name.filter { it.isLetterOrDigit() || it in " ._-" }.take(120)
            .ifBlank { if (ShareKind.of(mime) == ShareKind.PDF) "shared.pdf" else "shared" }
        form.addFormDataPart("file", fileName, file.asRequestBody(mime.toMediaType()))
        return raw(request("/api/agent/personal/share").post(form.build()).build(), longCall = true)
    }

    /** Words shared from another app (#127): to the household inbox, as a form without a file. */
    suspend fun shareText(fields: Map<String, String>): Pair<Int?, JsonObject?> {
        val form = okhttp3.MultipartBody.Builder().setType(okhttp3.MultipartBody.FORM)
        fields.forEach { (k, v) -> form.addFormDataPart(k, v) }
        return raw(request("/api/agent/personal/share").post(form.build()).build())
    }

    // --- a photo from the library, onto a screen (#122, PickPhotoActivity) -----------

    /** `GET /api/agent/personal/photos`: the albums to pick from. */
    suspend fun photoAlbums(): Pair<Int?, JsonObject?> = raw(request("/api/agent/personal/photos").get().build())

    /** `GET /api/agent/personal/photos/{album}`: a page of its photos, newest first. */
    suspend fun albumPhotos(album: String, offset: Int): Pair<Int?, JsonObject?> {
        val path = LibraryPhotos.albumPath(album, offset) ?: return 404 to null
        return raw(request(path).get().build())
    }

    /** A small picture's bytes, by its path on the server (api/wallpapers.py); null when it will not come. */
    suspend fun picture(path: String): ByteArray? = withContext(Dispatchers.IO) {
        runCatching {
            http.newCall(request(path).get().build()).execute().use { r -> if (r.isSuccessful) r.body?.bytes() else null }
        }.getOrNull()
    }

    /** `POST /api/agent/personal/show`: that photo on a screen now. */
    suspend fun showPhoto(body: JsonObject): Pair<Int?, JsonObject?> =
        raw(request("/api/agent/personal/show").post(body.toString().toRequestBody(JSON)).build())

    /** `GET /api/agent/personal/inbox`: the household inbox's proposals for this person (#52). */
    suspend fun inbox(): JsonObject? = call(request("/api/agent/personal/inbox").get().build())

    /** `POST /api/agent/personal/inbox/{id}/proposals/{pid}`: approve (with edits) or reject one. */
    suspend fun decide(itemId: String, proposalId: String, body: JsonObject): Pair<Int?, JsonObject?> =
        raw(request("/api/agent/personal/inbox/$itemId/proposals/$proposalId")
            .post(body.toString().toRequestBody(JSON)).build())

    /** `POST /api/agent/personal/inbox/telegram-code`: the same for Telegram (#136). */
    suspend fun telegramCode(): Pair<Int?, JsonObject?> =
        raw(request("/api/agent/personal/inbox/telegram-code").post("{}".toRequestBody(JSON)).build())

    /** `POST /api/agent/personal/inbox/signal-code`: a one-time code that links this person's Signal (#136). */
    suspend fun signalCode(): Pair<Int?, JsonObject?> =
        raw(request("/api/agent/personal/inbox/signal-code").post("{}".toRequestBody(JSON)).build())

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
    private suspend fun raw(req: Request, longCall: Boolean = false): Pair<Int?, JsonObject?> = withContext(Dispatchers.IO) {
        // A file of 25 MB over a phone's upload takes longer than a poll may.
        val client = if (longCall) http.newBuilder().callTimeout(3, TimeUnit.MINUTES).writeTimeout(2, TimeUnit.MINUTES).build() else http
        runCatching {
            client.newCall(req).execute().use { r ->
                if (SignInWall.detect(r.code, r.header("Content-Type"), runCatching { baseUrl.toHttpUrl().host }.getOrDefault(r.request.url.host), r.request.url.host)) {
                    // A proxy's sign-in page, not the server: no answer yet, try again later.
                    signInWall = true
                    return@use Pair<Int?, JsonObject?>(null, null)
                }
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
