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
        .readTimeout(0, TimeUnit.MILLISECONDS).addInterceptor(DemoNet).build()
    private var ws: WebSocket? = null
    /** The in-app hub, while the demo house runs (Demo.kt): the socket's other end, in this process. */
    @Volatile private var demo: DemoHub? = null
    @OptIn(ExperimentalCoroutinesApi::class)
    private val demoThread = Dispatchers.Default.limitedParallelism(1)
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
        if (Demo.active) return demoLoop()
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
            "command" -> {
                val id = obj["id"]?.jsonPrimitive?.content ?: ""
                // Had it already (from Home Assistant, or the server asking again because no answer
                // came): the answer again, so the server is not left guessing.
                if (!Repo.command(Command(id, obj["action"]?.jsonPrimitive?.content ?: "",
                        obj["data"]?.jsonObject?.toPlain() ?: emptyMap()))) HubService.instance?.answerAgain(id)
            }
            "notes_changed" -> ws?.send("""{"type":"get_config"}""")
            "ha_states", "ha_result" -> HubService.instance?.ha?.fromHub(obj)
            // the server's answer to the lists page (Pages.kt HubAsk), in either Home Assistant mode
            "tv_answer" -> HubAsk.answer(obj)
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
            // a doorbell's quick reply (#261): the hub's answer, and what was said at the door
            "door_reply_result" -> scope.launch(Dispatchers.Main) {
                Alerts.onReply(obj["key"]?.jsonPrimitive?.contentOrNull ?: "", obj["ok"]?.jsonPrimitive?.booleanOrNull == true,
                    obj["code"]?.jsonPrimitive?.contentOrNull ?: "")
            }
            "door_said" -> scope.launch(Dispatchers.Main) {
                Alerts.onSaid(obj["key"]?.jsonPrimitive?.contentOrNull ?: "", obj["text"]?.jsonPrimitive?.contentOrNull ?: "")
            }
        }
    }

    fun reconnect() { backoff = 500L; wake.trySend(Unit); ws?.cancel() }

    /**
     * The demo house: no socket, no server. The in-app hub answers what the server would, its
     * messages handled here as the socket's are, one at a time and never inside a send.
     */
    private suspend fun demoLoop() {
        val inbox = kotlinx.coroutines.channels.Channel<String>(kotlinx.coroutines.channels.Channel.UNLIMITED)
        val house = runCatching { Demo.house(ctx) }.getOrElse {
            // an unreadable house: out of the demo rather than a crash at every start
            Log.w(TAG, "demo house unreadable (${it.javaClass.simpleName}): leaving the demo")
            withContext(Dispatchers.Main) { Demo.leave(ctx) }
            return
        }
        val hub = DemoHub(house, guest = runCatching { Prefs.demoGuest }.getOrDefault(false)) { inbox.trySend(it) }
        DemoMusic.reset()
        demo = hub
        // after HubService has its HA client: this loop starts inside HubClient.start()
        yield()
        // the config first, then "connected": Home Assistant's subscription is made from it
        withContext(demoThread) { hub.open() }
        // parsed off the main thread, as a socket's messages are (handle posts its UI work itself)
        withContext(Dispatchers.Default) { handle(inbox.receive()) }
        Repo.hubConnected.value = true
        MusicMode.refresh()
        try {
            withContext(Dispatchers.Default) { for (text in inbox) handle(text) }
        } finally {
            demo = null
            Repo.hubConnected.value = false
        }
    }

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
    fun send(obj: JsonObject): Boolean {
        // off the caller's thread and one at a time, as a socket would: an answer must never
        // arrive inside the call that sent (HubService is still wiring the HA client then)
        demo?.let { hub ->
            scope.launch(demoThread) {
                runCatching { hub.receive(obj) }.onFailure { Log.w(TAG, "demo hub: ${it.javaClass.simpleName}") }
            }
            return true
        }
        return ws?.send(obj.toString()) ?: false
    }

    /** Something worth a line in the hub's health log (screen on/off, morning screen shown). */
    fun event(kind: String, detail: String = "") =
        send(buildJsonObject { put("type", "event"); put("kind", kind); put("detail", detail) })

    fun heartbeat(hello: Boolean = false) {
        val body = buildJsonObject {
            put("type", if (hello) "hello" else "heartbeat")
            put("ip", localIp() ?: "")
            put("version", BuildConfig.VERSION_NAME)
            // This TV answers each command with a command_result (HubService.answer): the server
            // waits for it, and asks again or brings the screen up over ADB when none comes.
            put("acks", true)
            // Which install this is: the server moves a TV still on an older id to this one.
            put("package", BuildConfig.APPLICATION_ID)
            // A Google Play or Amazon Appstore install updates from its store; the server never
            // installs over it (FireOs.distribution).
            put("distribution", FireOs.distribution(ctx))
            // Fire OS, and whether alerts can show over another app: the admin's Device health
            // page says what this TV leaves out (#91).
            put("fire_os", FireOs.isFireOs(ctx))
            put("overlay", FireOs.overlay(ctx))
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
            // The TV's default input method: the hub offers the on-screen keyboard back when it is
            // the phone bridge, which draws none (Keyboard.kt, the admin's TV page)
            put("keyboard", Keyboards.current(ctx) ?: "")
            // the pages the server may open here (#241): "show the calendar on the TV" lands on them
            put("pages", JsonArray(Pages.HAS.map { JsonPrimitive(it) }))
            Repo.activity.value.let { a ->
                put("foreground", listOf(a["app"], a["title"]).filter { !it.isNullOrBlank() }.joinToString(" · "))
            }
            if (hello) put("last_crash", Watchdog.lastCrash(ctx).take(1500))
            // Wi-Fi, storage, temperature and uptime for the admin's Device health page (#123).
            runCatching { Vitals.read(ctx) }.getOrNull()?.putInto(this)
            // Restarts since the app was installed and the last one, as the tablet app says them (#213).
            runCatching { RestartLog.read(ctx) }.getOrNull()?.putInto(this)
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
