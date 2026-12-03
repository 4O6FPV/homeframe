package app.homeframe.tv

import android.content.Context
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** Everything the screens draw from. Fed by HubClient (config) and HaClient (live state). */
object Repo {
    lateinit var appContext: Context
        private set

    private val _bundle = MutableStateFlow(Bundle())
    val bundle = _bundle.asStateFlow()
    val states = MutableStateFlow<Map<String, EntityState>>(emptyMap())
    val weather = MutableStateFlow<Weather?>(null)
    val events = MutableStateFlow<List<CalEvent>>(emptyList())
    val hubConnected = MutableStateFlow(false)
    val haConnected = MutableStateFlow(false)
    val message = MutableStateFlow<Message?>(null)
    val homeVisible = MutableStateFlow(false)
    val screensaverActive = MutableStateFlow(false)
    val wallpaperRef = MutableStateFlow<String?>(null)
    /** Bumped when Home is pressed while already home: focus goes back to the first app. */
    val homePressed = MutableStateFlow(0)
    /** Bumped when the home window gets input focus (after waking, starting, an overlay closing). */
    val windowFocused = MutableStateFlow(0)
    /** What's on: app name, title, state (from TvActivity), for the hub's TV list. */
    val activity = MutableStateFlow<Map<String, String>>(emptyMap())
    /** When this TV's sleep timer runs out (epoch ms; 0: none), from the server. */
    val sleepEnds = MutableStateFlow(0L)
    /** What the other TVs are doing, by TV id, from the server. */
    val otherTvs = MutableStateFlow<Map<String, OtherTv>>(emptyMap())
    /** A screen the home activity should show next (survives the activity starting up late). */

    private val _commands = MutableSharedFlow<Command>(extraBufferCapacity = 16)
    val commands = _commands.asSharedFlow()
    private val recentIds = ArrayDeque<String>()

    fun init(ctx: Context) {
        appContext = ctx.applicationContext
        val cached = Prefs.cachedBundle
        if (cached.isNotEmpty()) decodeBundle(cached)?.let { _bundle.value = it; AppLanguage.apply(appContext, it.language) }
        // last known house state until HA answers (off the main thread); the demo house has its own
        if (!Prefs.demo) Thread { HaCache.load(appContext) }.start()
    }

    fun setBundle(raw: String) {
        val b = decodeBundle(raw) ?: return
        _bundle.value = b
        sleepEnds.value = (b.sleep_timer_ends * 1000).toLong()
        otherTvs.value = b.tv_activity.associateBy { it.tv }
        Prefs.cachedBundle = raw
        followServer(raw)
        // its language as the app's own (Language.kt, #95): a change recreates the screens in it
        AppLanguage.apply(appContext, b.language)
    }

    /**
     * The server says where it is now and which secret a server found on the
     * network must prove. Only ever read from a bundle that arrived over this
     * TV's authenticated connection, so a change of address (or of name) in
     * the admin reaches the TV without anyone setting it up again.
     */
    private fun followServer(raw: String) {
        val top = runCatching { json.parseToJsonElement(raw).jsonObject }.getOrNull() ?: return
        val hub = top["hub_url"]?.jsonPrimitive?.contentOrNull?.trimEnd('/').orEmpty()
        val secret = top["discovery_secret"]?.jsonPrimitive?.contentOrNull.orEmpty()
        if (secret.isNotEmpty() && secret != Prefs.discoverySecret) Prefs.discoverySecret = secret
        if (!Prefs.demo && hub.startsWith("http") && hub != Prefs.hubUrl) {
            android.util.Log.i("Repo", "server moved: ${Prefs.hubUrl} -> $hub")
            Prefs.hubUrl = hub
            HubService.instance?.hub?.reconnect()
        }
    }

    /** Commands can arrive from the hub and from HA; each id runs once. False: already had it. */
    fun command(c: Command): Boolean {
        synchronized(recentIds) {
            if (c.id.isNotEmpty() && c.id in recentIds) return false
            if (c.id.isNotEmpty()) { recentIds.addLast(c.id); if (recentIds.size > 50) recentIds.removeFirst() }
        }
        if (c.action == "show_message") {
            val secs = (c.data["seconds"] as? Number)?.toLong() ?: 12L
            message.value = Message((c.data["title"] as? String) ?: "", (c.data["message"] as? String) ?: "",
                System.currentTimeMillis() + secs * 1000)
        }
        _commands.tryEmit(c)
        return true
    }

    fun state(id: String): EntityState? = states.value[id]

    /**
     * A change made on the TV (favorites, layout, theme, ...): shown at once, then sent
     * to the hub, which saves it and echoes the merged config back.
     */
    fun patchConfig(patch: kotlinx.serialization.json.JsonObject) {
        val cur = json.encodeToJsonElement(TvConfig.serializer(), _bundle.value.config).jsonObject
        val merged = kotlinx.serialization.json.JsonObject(cur + patch.mapValues { (k, v) ->
            val base = cur[k]
            if (v is kotlinx.serialization.json.JsonObject && base is kotlinx.serialization.json.JsonObject)
                kotlinx.serialization.json.JsonObject(base + v) else v
        })
        val cfg = runCatching { json.decodeFromJsonElement(TvConfig.serializer(), merged) }.getOrNull() ?: return
        _bundle.value = _bundle.value.copy(config = cfg)
        HubService.instance?.hub?.send(kotlinx.serialization.json.buildJsonObject {
            put("type", kotlinx.serialization.json.JsonPrimitive("config_patch")); put("patch", patch)
        })
    }
}
