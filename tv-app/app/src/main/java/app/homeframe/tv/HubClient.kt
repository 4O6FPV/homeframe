package app.homeframe.tv

import android.content.Context
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.os.Build
import android.util.Log
import kotlinx.coroutines.*
import kotlinx.serialization.json.*
import okhttp3.*
import java.net.Inet4Address
import java.util.concurrent.TimeUnit

/**
 * The TV's persistent connection to the hub (pub/sub). The TV connects out, so
 * its IP can change freely: it reconnects from wherever it is and reports the
 * new address in its heartbeat.
 */
class HubClient(private val ctx: Context, private val scope: CoroutineScope) {
    private val http = OkHttpClient.Builder().pingInterval(20, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS).build()
    private var ws: WebSocket? = null
    private var backoff = 2_000L
    // Ends the wait between tries early: a new token or address (ProvisionActivity) is
    // tried at once, not after up to a minute of backoff from earlier refusals.
    private val wake = kotlinx.coroutines.channels.Channel<Unit>(kotlinx.coroutines.channels.Channel.CONFLATED)
    // When the server last answered, and when the TV last looked for it on
    // the network (Discovery.kt): looking starts after two minutes without it.
    private var lastConnected = System.currentTimeMillis()
    private var lastSearch = 0L

    fun start() {
        scope.launch { connectLoop() }
        scope.launch {
            while (isActive) { delay(30_000); heartbeat() }
        }
    }

    private suspend fun connectLoop() {
        while (scope.isActive) {
            val done = CompletableDeferred<Unit>()
            val url = Prefs.hubUrl.replaceFirst("http", "ws") + "/api/tv/ws"
            val req = Request.Builder().url(url).header("x-device-token", Prefs.tvToken).build()
            ws = http.newWebSocket(req, object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    Repo.hubConnected.value = true
                    lastConnected = System.currentTimeMillis()
                    backoff = 2_000L
                    scope.launch { heartbeat(hello = true); sendApps() }
                    MusicMode.refresh()            // music mode's session as it is now (pushes follow)
                }
                override fun onMessage(webSocket: WebSocket, text: String) { if (webSocket === ws) handle(text) }
                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(1000, null) }
                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { done.complete(Unit) }
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    // 403: the server doesn't know this TV's token (it alerts that the TV hasn't
                    // checked in); the TV keeps trying, backing off, until it is provisioned again.
                    if (response?.code == 403) Log.w(TAG, "hub refused this TV's token (403): provision it again from the admin")
                    else Log.w(TAG, "hub connection: ${t.message}")
                    done.complete(Unit)
                }
            })
            try { done.await() } finally {
                // the service is going (or a new one replaces it): a socket left open kept
                // feeding the next instance's HA client (2026-10-28)
                if (!scope.isActive) { ws?.close(1000, "stop"); ws = null; Repo.hubConnected.value = false }
            }
            Repo.hubConnected.value = false
            maybeFindServer()
            withTimeoutOrNull(Reconnect.jittered(backoff)) { wake.receive() }
            backoff = Reconnect.next(backoff)
        }
    }

    private fun handle(text: String) {
        val obj = runCatching { json.parseToJsonElement(text).jsonObject }.getOrNull() ?: return
        // music mode's state, open and close (docs/MUSIC-MODE.md)
        if (MusicMode.onMessage(ctx, obj)) return
        when (obj["type"]?.jsonPrimitive?.content) {
            "config" -> Repo.setBundle(text)
            "command" -> Repo.command(Command(
                obj["id"]?.jsonPrimitive?.content ?: "", obj["action"]?.jsonPrimitive?.content ?: "",
                obj["data"]?.jsonObject?.toPlain() ?: emptyMap()))
            "notes_changed" -> ws?.send("""{"type":"get_config"}""")
            "ha_states", "ha_result" -> HubService.instance?.ha?.fromHub(obj)
            // the server's answer to a TvActions request; its sleep timer; another TV's activity
            "action_result" -> scope.launch(Dispatchers.Main) {
                TvActions.onResult(obj["action"]?.jsonPrimitive?.contentOrNull ?: "",
                    obj["ok"]?.jsonPrimitive?.booleanOrNull == true, obj["error"]?.jsonPrimitive?.contentOrNull ?: "")
            }
            "sleep_timer" -> Repo.sleepEnds.value = ((obj["ends_at"]?.jsonPrimitive?.doubleOrNull ?: 0.0) * 1000).toLong()
            "tv_activity" -> runCatching { json.decodeFromJsonElement(OtherTv.serializer(), obj) }.getOrNull()
                ?.takeIf { it.tv.isNotEmpty() }?.let { Repo.otherTvs.value = Repo.otherTvs.value + (it.tv to it) }
            // the hub's answer to a chip's button (it ran the service for us)
            "alert_result" -> scope.launch(Dispatchers.Main) {
                Alerts.onResult(obj["key"]?.jsonPrimitive?.content ?: "", obj["ok"]?.jsonPrimitive?.booleanOrNull == true,
                    obj["error"]?.jsonPrimitive?.contentOrNull ?: "", obj["index"]?.jsonPrimitive?.intOrNull)
            }
        }
    }

    fun reconnect() { backoff = 500L; wake.trySend(Unit); ws?.cancel() }

    /** Two minutes without the server: look for it on the network, at most every five. */
    private suspend fun maybeFindServer() {
        val now = System.currentTimeMillis()
        if (now - lastConnected < 120_000 || now - lastSearch < 300_000) return
        lastSearch = now
        val found = Discovery.find(ctx, Prefs.discoverySecret) ?: return
        if (found != Prefs.hubUrl) {
            Log.i(TAG, "found the server at $found (was ${Prefs.hubUrl})")
            Prefs.hubUrl = found
            backoff = 500L
        }
    }

    /** False when there is no open socket to send on. */
    fun send(obj: JsonObject): Boolean = ws?.send(obj.toString()) ?: false

    /** Something worth a line in the hub's health log (screen on/off, morning screen shown). */
    fun event(kind: String, detail: String = "") =
        send(buildJsonObject { put("type", "event"); put("kind", kind); put("detail", detail) })

    fun heartbeat(hello: Boolean = false) {
        val body = buildJsonObject {
            put("type", if (hello) "hello" else "heartbeat")
            put("ip", localIp() ?: "")
            put("version", BuildConfig.VERSION_NAME)
            // Which install this is: the server moves a TV still on an older id to this one.
            put("package", BuildConfig.APPLICATION_ID)
            // A Google Play install updates from Play; the server never installs over it.
            put("distribution", BuildConfig.DISTRIBUTION)
            put("home_visible", Repo.homeVisible.value)
            put("screensaver_active", Repo.screensaverActive.value)
            // On the morning screen: the hub holds an update back and judges the morning by it.
            put("morning", Morning.showing())
            // Whether the screen is on, said every time rather than inferred from the
            // last screen_on/off event: an event lost across an app update left the
            // hub calling a sleeping box "On" (2026-10-28).
            put("awake", (ctx.getSystemService(android.content.Context.POWER_SERVICE) as android.os.PowerManager).isInteractive)
            put("wallpaper", Repo.wallpaperRef.value ?: "")
            put("ha_connected", Repo.haConnected.value)
            put("ha_via", HubService.instance?.ha?.via ?: "")
            put("android", Build.VERSION.RELEASE)
            put("model", Build.MODEL)
            put("crashes", Watchdog.recentCrashes(ctx))
            put("adb_keeper", AdbKeeper.allowed(ctx))
            put("safe_mode", Watchdog.safeMode(ctx))
            Repo.activity.value.let { a ->
                put("foreground", listOf(a["app"], a["title"]).filter { !it.isNullOrBlank() }.joinToString(" · "))
            }
            if (hello) put("last_crash", Watchdog.lastCrash(ctx).take(1500))
        }
        ws?.send(body.toString())
    }

    private fun sendApps() {
        val apps = Apps.list(ctx).map { buildJsonObject { put("package", it.pkg); put("label", it.label) } }
        ws?.send(buildJsonObject { put("type", "apps"); put("apps", JsonArray(apps)) }.toString())
    }

    private fun localIp(): String? {
        val cm = ctx.getSystemService(ConnectivityManager::class.java) ?: return null
        val lp: LinkProperties = cm.getLinkProperties(cm.activeNetwork) ?: return null
        return lp.linkAddresses.map { it.address }.firstOrNull { it is Inet4Address }?.hostAddress
    }

    companion object { const val TAG = "HubClient" }
}

fun JsonObject.toPlain(): Map<String, Any?> = mapValues { (_, v) -> v.toPlain() }
fun JsonElement.toPlain(): Any? = when (this) {
    is JsonNull -> null
    is JsonPrimitive -> if (isString) content else booleanOrNull ?: longOrNull ?: doubleOrNull ?: content
    is JsonObject -> toPlain()
    is JsonArray -> map { it.toPlain() }
}
