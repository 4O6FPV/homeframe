package app.homeframe.tv

import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.media.session.PlaybackState
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody

/**
 * What this TV is doing: home, screensaver, or the app in front and whether it's playing.
 * Sent to the server whenever it changes, and every 10 minutes regardless; the server passes
 * it to Home Assistant (the homeframe_tv_activity event, the integration's Activity sensor)
 * and to the other TVs. A house that set up its own webhook for it gets it posted there too.
 */
object TvActivity {
    private val http = OkHttpClient.Builder().addInterceptor(DemoNet).build()
    private var foreground = ""
    private var scannedTo = 0L
    private var lastPos = -1L
    private var posChangedAt = 0L

    /**
     * The app in front, from usage events (incremental; the GET_USAGE_STATS appop is granted at install).
     *
     * The query ends a year ahead, not now: a box whose clock was once wrong keeps its current usage
     * interval stamped in the future (the garage Streamer's began "7/10/2027"), and Android leaves the
     * in-memory interval out of any query ending before it begins, so every query came back empty and
     * the Cast receiver was never seen in front of music mode (2026-11-26). Events are still only
     * the ones that happened: nothing is stamped after now on a box with a right clock.
     */
    private fun foregroundApp(ctx: Context): String {
        val usm = ctx.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
        val now = System.currentTimeMillis()
        val ev = usm.queryEvents(if (scannedTo == 0L) now - 6 * 3600_000L else scannedTo, now + 366 * 24 * 3600_000L)
        val e = UsageEvents.Event()
        while (ev.hasNextEvent()) {
            ev.getNextEvent(e)
            if (e.eventType == UsageEvents.Event.ACTIVITY_RESUMED) foreground = e.packageName
        }
        scannedTo = now
        return foreground
    }

    /** Whether the TV is on and on this input: "on", "off" or "" (can't tell). The TV's
     *  HDMI hot-plug is the truth, kept by Android as the sticky HDMI_AUDIO_PLUG broadcast
     *  (0 while the TV is off or on another input) and current even while this box sleeps.
     *  (The display mode is no use: the Shield stays at 4K with the TV off.) HA's morning
     *  brief reads it to press the TV's power only when the screen is dark: Harmony's one
     *  power button is a toggle, and it had the TV down as on after the Shield had switched
     *  it off (2026-10-28). */
    fun displayState(ctx: Context): String {
        val filter = android.content.IntentFilter(android.media.AudioManager.ACTION_HDMI_AUDIO_PLUG)
        val sticky = runCatching {
            if (android.os.Build.VERSION.SDK_INT >= 33) ctx.registerReceiver(null, filter, Context.RECEIVER_EXPORTED)
            else ctx.registerReceiver(null, filter)
        }.getOrNull()
        return when (sticky?.getIntExtra(android.media.AudioManager.EXTRA_AUDIO_PLUG_STATE, -1)) {
            1 -> "on"; 0 -> "off"; else -> ""
        }
    }

    suspend fun reportLoop(ctx: Context) {
        var last = ""
        var lastSent = 0L
        var lastHook = ""
        var lastHookSent = 0L
        while (true) {
            delay(1500)                     // quick enough for the movie-lights automation
            val sessions = MediaControl.sessions(ctx)
            // Usage events can still say nothing (a box that refuses them): then the app in front
            // is ours while Home is resumed, else the Cast receiver while it holds a media session.
            val app = MusicModeLogic.foregroundGuess(runCatching { foregroundApp(ctx) }.getOrDefault(""),
                Repo.homeVisible.value, ctx.packageName, sessions.any { it.packageName in MusicModeLogic.CAST_RECEIVERS })
            MusicMode.onForeground(ctx, app)          // the Cast receiver over music mode: take the screen back
            val session = sessions.let { s -> s.firstOrNull { it.packageName == app } ?: s.firstOrNull { it.playbackState?.state == PlaybackState.STATE_PLAYING } }
            // A true pause vs skipping: scrubbing in Plex/YouTube reports "paused" while the position
            // jumps around. "paused" only once the position has held still for 6 s; until then
            // it's "seeking" (movie lights ignore that).
            val ps = session?.playbackState
            val pos = ps?.position ?: -1L
            val now0 = System.currentTimeMillis()
            if (pos != lastPos) { lastPos = pos; posChangedAt = now0 }
            val media = if (ps == null) "" else when (ps.state) {
                PlaybackState.STATE_PLAYING, PlaybackState.STATE_BUFFERING -> "playing"
                PlaybackState.STATE_PAUSED -> if (now0 - posChangedAt < 6_000) "seeking" else "paused"
                PlaybackState.STATE_FAST_FORWARDING, PlaybackState.STATE_REWINDING,
                PlaybackState.STATE_SKIPPING_TO_NEXT, PlaybackState.STATE_SKIPPING_TO_PREVIOUS -> "seeking"
                else -> "idle"
            }
            val home = Repo.homeVisible.value
            val state = when {
                Repo.screensaverActive.value -> "screensaver"
                home || app == ctx.packageName -> "home"
                media == "playing" || media == "seeking" -> "playing"     // a skip isn't a pause
                media == "paused" -> "paused"
                else -> "idle"
            }
            val meta = session?.metadata
            Repo.activity.value = mapOf("state" to state, "app" to (if (app.isEmpty()) "" else Apps.label(ctx, app)),
                "title" to (meta?.description?.title?.toString() ?: ""))
            val report = buildJsonObject {
                put("room", Prefs.room); put("state", state); put("app", app)
                put("app_name", if (app.isEmpty()) "" else Apps.label(ctx, app))
                put("title", meta?.description?.title?.toString() ?: "")
                put("subtitle", meta?.description?.subtitle?.toString() ?: "")
                put("media_state", media); put("home_visible", JsonPrimitive(home))
                put("display", displayState(ctx))
                put("awake", JsonPrimitive((ctx.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager).isInteractive))
            }
            val body = report.toString()
            val now = System.currentTimeMillis()
            if (body != last || now - lastSent >= 10 * 60_000) {
                val sent = HubService.instance?.hub?.send(JsonObject(report + ("type" to JsonPrimitive("activity")))) == true
                if (sent) { last = body; lastSent = now }
            }
            // the house's own webhook, if it has one (Setup → Network → TVs)
            val hook = Repo.bundle.value.config.activity_webhook
            if (hook.isEmpty() || Prefs.haUrl.isEmpty()) continue
            if (body == lastHook && now - lastHookSent < 10 * 60_000) continue
            val ok = withContext(Dispatchers.IO) {
                runCatching {
                    http.newCall(Request.Builder().url("${Prefs.haUrl}/api/webhook/$hook")
                        .post(body.toRequestBody("application/json".toMediaType())).build()).execute().use { it.isSuccessful }
                }.getOrDefault(false)
            }
            if (ok) { lastHook = body; lastHookSent = now }
        }
    }
}
