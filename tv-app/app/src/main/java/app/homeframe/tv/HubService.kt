package app.homeframe.tv

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import android.util.Log
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.flow.first
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.coroutines.launch

/**
 * Holds the hub and HA connections for as long as the TV is on, and carries out
 * commands that need to act while another app is in front (open an app, go
 * home, cameras, screensaver, message banners).
 */
class HubService : LifecycleService() {
    // The TV's language before Android 13, which has no per-app language (Language.kt)
    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLanguage.wrap(base))

    lateinit var ha: HaClient
        private set
    var hub: HubClient? = null
        private set
    private var started = false

    // Declare foreground first thing: Android kills the app if a service started with
    // startForegroundService hasn't done so within seconds, and a busy main thread at
    // startup made that happen 3x (2026-10-27).
    private fun goForeground() {
        val n = connectionNotification(this)
        // the typed call is for 14+, where the manifest's specialUse type is checked against it
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) startForeground(1, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        else startForeground(1, n)
    }

    override fun onCreate() {
        super.onCreate()
        goForeground()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        goForeground()
        if (started && intent?.action == RECONNECT) { hub?.reconnect(); ha.reconnect() }
        if (!started && Prefs.provisioned) {
            started = true
            instance = this
            val hub = HubClient(this, lifecycleScope).also { it.start(); this.hub = it }
            ha = HaClient(lifecycleScope).also { it.start() }
            lifecycleScope.launch { Repo.commands.collect { run(it) } }
            lifecycleScope.launch {
                // The screensaver starts after the TV's own idle timeout; follow the hub's setting
                // where Android lets us (WRITE_SETTINGS is granted at deploy; VERIFY per box).
                Repo.bundle.collect { b ->
                    val ms = b.config.screensaver.timeout_minutes * 60_000
                    // the demo house leaves the TV's own settings alone
                    if (!Demo.active && android.provider.Settings.System.canWrite(this@HubService)) runCatching {
                        android.provider.Settings.System.putInt(contentResolver, android.provider.Settings.System.SCREEN_OFF_TIMEOUT, ms)
                    }
                }
            }
            lifecycleScope.launch {
                // Tell the hub promptly when what's on screen changes; chips move between the
                // home screen and the over-other-apps overlay.
                Repo.homeVisible.collect { hub.heartbeat(); AlertOverlay.refresh(this@HubService) }
            }
            lifecycleScope.launch { TvActivity.reportLoop(this@HubService) }
            // screen on/off: a line in the hub's health log, and "Continue X?" when it comes on
            registerReceiver(object : android.content.BroadcastReceiver() {
                override fun onReceive(c: android.content.Context, i: Intent) {
                    val on = i.action == Intent.ACTION_SCREEN_ON
                    this@HubService.hub?.event(if (on) "screen_on" else "screen_off")
                    this@HubService.hub?.heartbeat()
                    if (on) ResumePrompt.onScreenOn(this@HubService, lifecycleScope)
                }
            }, android.content.IntentFilter().apply { addAction(Intent.ACTION_SCREEN_ON); addAction(Intent.ACTION_SCREEN_OFF) })
            // the demo house is never kept as the house's last known state, and has no server
            // that needs ADB kept on
            if (!Demo.active) lifecycleScope.launch { HaCache.saveLoop(this@HubService) }
            if (!Demo.active) lifecycleScope.launch(kotlinx.coroutines.Dispatchers.IO) {
                // network ADB for the hub, kept reachable (Wi-Fi drops can close it too)
                while (true) { AdbKeeper.ensure(this@HubService); kotlinx.coroutines.delay(5 * 60_000L) }
            }
            lifecycleScope.launch(kotlinx.coroutines.Dispatchers.IO) {
                // the remote's key service, bound again if Android left it for dead; the first look
                // waits for the system to bind it by itself after a start
                while (true) { kotlinx.coroutines.delay(20_000L); KeyKeeper.ensure(this@HubService); kotlinx.coroutines.delay(5 * 60_000L) }
            }
            lifecycleScope.launch(kotlinx.coroutines.Dispatchers.IO) {
                // Home back on screen if this process died under it (crash, force-stop, update);
                // a moment's wait lets Android restore an activity of ours by itself first.
                kotlinx.coroutines.delay(1500)
                Comeback.check(this@HubService)
            }
        }
        return START_STICKY
    }

    private fun run(c: Command) {
        val home = Repo.homeVisible.value
        val now = System.currentTimeMillis()
        // The user-active gate (plan Phase 4; ScreenCommands): a command that would take the
        // screen away from something playing waits, unless it is forced or somebody asked for it
        // (an app, a camera, an alert). The morning screen is the exception when nobody has
        // touched the remote for half an hour: a video left on overnight is paused for it
        // (2026-12-02: YouTube left playing from 22:01 held the 06:00 brief back, unseen).
        val playing = if (c.action in ScreenCommands.YANKS) MediaControl.playing(this) else null
        val lastKey = maxOf(AlertOverlay.lastRemoteKeyAt, HomeFocus.lastKeyAt)
        var pausedNote = ""
        when (ScreenCommands.gate(c.action, c.data, playing != null, lastKey, now)) {
            ScreenCommands.Gate.HOLD -> {
                val why = ScreenCommands.heldWhy(playing?.packageName.orEmpty(), lastKey, now)
                hub?.event("command_held", "${c.action}: $why")
                answer(c, "held", why)
                return
            }
            ScreenCommands.Gate.PAUSE_THEN_RUN -> {
                val pkg = playing?.packageName.orEmpty()
                runCatching { playing?.transportControls?.pause() }
                hub?.event("command_paused", "${c.action}: paused $pkg, nobody had used the remote")
                pausedNote = "paused $pkg"
            }
            ScreenCommands.Gate.RUN -> Unit
        }
        try {
            act(c, home)
        } catch (e: Exception) {
            // Android refusing a start, mostly (a background start, an app gone): said, not swallowed
            Log.w(TAG, "command ${c.action} failed: ${e.javaClass.simpleName}")
            answer(c, if (ScreenCommands.expectedActivity(c.action) != null) "not_shown" else "failed",
                "${e.javaClass.simpleName}: ${e.message.orEmpty()}".take(200))
            return
        }
        val expected = ScreenCommands.expectedActivity(c.action)
        when {
            expected != null -> verifyShown(c, expected, pausedNote)
            c.action == "show_alert" -> if (home || android.provider.Settings.canDrawOverlays(this)) answer(c, "shown")
                else answer(c, "failed", "no permission to draw over other apps")
            else -> answer(c, "done")
        }
    }

    /**
     * "shown" once [expected] (one of ours) is in front, "not_shown" if it is not within a few
     * seconds: the server then brings it up over ADB (backend tv/acks.py), which Android always
     * lets the shell do.
     */
    private fun verifyShown(c: Command, expected: String, note: String) = lifecycleScope.launch {
        val shown = kotlinx.coroutines.withTimeoutOrNull(ScreenCommands.SHOWN_WITHIN_MS) {
            Front.resumed.first { it == expected }
        } != null
        val awake = (getSystemService(POWER_SERVICE) as android.os.PowerManager).isInteractive
        if (shown) answer(c, "shown", note)
        // asleep: only the home screen's own screens light it (HomeActivity.wake); the rest wait for it
        else if (!awake && ScreenCommands.screenFor(c.action) == null) answer(c, "done", "screen off")
        else answer(c, "not_shown", listOf(note, "in front: ${Repo.activity.value["app"].orEmpty().ifEmpty { "unknown" }}")
            .filter { it.isNotEmpty() }.joinToString("; "))
    }

    private val answers = object : LinkedHashMap<String, JsonObject>() {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, JsonObject>?) = size > 50
    }

    /** What became of a command, for the server's log (and its retry / fallback). */
    fun answer(c: Command, result: String, detail: String = "") {
        if (c.id.isEmpty()) return            // the TV's own (a key, a button): nobody waits for these
        val msg = buildJsonObject {
            put("type", "command_result"); put("id", c.id); put("action", c.action)
            put("result", result); put("detail", detail.take(300))
        }
        synchronized(answers) { answers[c.id] = msg }
        hub?.send(msg)
    }

    /** The same command again (the server asked twice, or Home Assistant had it first): the answer again. */
    fun answerAgain(id: String) {
        synchronized(answers) { answers[id] }?.let { hub?.send(it) }
    }

    private fun act(c: Command, home: Boolean) {
        when (c.action) {
            "open_app" -> (c.data["package"] as? String)?.let { Apps.launch(this, it) }
            "go_home" -> startActivity(HomeActivity.open(this))
            "show_cameras", "show_camera" -> startActivity(Intent(this, CamerasActivity::class.java)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).putExtra("camera", c.data["camera"] as? String))
            // Starting the system dream from an app isn't reliable across boxes; the same
            // slideshow runs as an activity instead (any key ends it).
            "start_screensaver" -> startActivity(Intent(this, SlideshowActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            "show_message" -> if (!home) Overlay.show(this, Repo.message.value)
            "show_alert" -> Alerts.show(this, Alerts.fromCommand(c.data))
            "announce" -> Announce.show(this, (c.data["text"] ?: c.data["message"])?.toString().orEmpty(), c.data["title"]?.toString().orEmpty(),
                (c.data["seconds"] as? Number)?.toLong() ?: c.data["seconds"]?.toString()?.toLongOrNull() ?: 60L,
                c.data["chime"] != false && c.data["chime"] != "false")
            "play_plex" -> (c.data["rating_key"] as? String)?.let { rk ->
                val machine = c.data["machine_id"] as? String ?: Repo.state(Repo.bundle.value.config.entities.plex_new)?.attrs?.get("machine_id") as? String
                if (machine != null) Apps.openPlex(this, machine, rk, c.data["title"] as? String ?: "")
            }
            // screens inside Homeframe: bring it forward on that screen
            "show_weather", "search", "show_morning", "show_night", "show_calendar", "show_lists" -> {
                if (c.action == "search") Search.pending.value = (c.data["query"] as? String).orEmpty()
                // the calendar and lists pages (#241, Pages.kt): which list was asked for
                if (c.action == "show_lists") Lists.ask(c.data["list"]?.toString())
                if (c.action == "show_morning") Morning.until = System.currentTimeMillis() + ((c.data["minutes"] as? Number)?.toLong() ?: 120L) * 60_000
                // Tomorrow, after Goodnight: up for half an hour unless put away; then the TV goes off.
                if (c.action == "show_night") Night.until = System.currentTimeMillis() + ((c.data["minutes"] as? Number)?.toLong() ?: 30L) * 60_000
                startActivity(HomeActivity.open(this, ScreenCommands.screenFor(c.action)))
            }
            // music mode as a command from elsewhere (Home Assistant); the server's own come in HubClient
            "music_mode_open" -> MusicMode.open(this)
            "music_mode_close" -> MusicMode.close(this, if (c.data["restore"] == "off") "off" else "home")
            "clear_alert" -> (c.data["key"] as? String)?.let { Alerts.clear(this, it) }
            // A message just arrived on this TV (backend messages/chime.py): a soft chime, no card.
            "chime" -> Sounds.chime(this, Sounds.SOFT)
            "restart_app" -> {
                RestartLog.asked(this)
                android.os.Process.killProcess(android.os.Process.myPid())
            }
            "reload_config" -> Unit          // the hub pushes config itself; kept for HA scripts
        }
    }

    override fun onDestroy() {
        instance = null
        super.onDestroy()
    }

    companion object {
        var instance: HubService? = null
            private set
        const val TAG = "HubService"
        /** New hub/HA address or tokens (provisioning): drop the sockets, connect again. */
        const val RECONNECT = "app.homeframe.tv.RECONNECT"
    }
}

/** The connection's own notification channel: seen in the TV's notification panel, silent. */
private const val CHANNEL = "connection"

/**
 * The foreground service's notification (#88): Android shows it while Homeframe holds the
 * connection, so it says what that is. The first channel ("hub") was IMPORTANCE_MIN, which
 * the TV's notification panel and a phone's shade leave out; a channel's importance cannot be
 * raised once made, so this is a new one and the old one goes.
 */
fun connectionNotification(ctx: Context): Notification {
    val nm = ctx.getSystemService(NotificationManager::class.java)
    // (refused while a foreground service still shows it: then it goes on a later start)
    runCatching { nm.deleteNotificationChannel("hub") }
    nm.createNotificationChannel(NotificationChannel(CHANNEL, ctx.getString(R.string.notify_channel), NotificationManager.IMPORTANCE_LOW).apply {
        description = ctx.getString(R.string.notify_channel_desc)
        setShowBadge(false)
    })
    val open = ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)
        ?: Intent(ctx, HomeActivity::class.java)
    val tap = PendingIntent.getActivity(ctx, 0, open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)
    val text = ctx.getString(if (Demo.active) R.string.notify_demo else R.string.notify_connected)
    return Notification.Builder(ctx, CHANNEL)
        .setContentTitle("Homeframe")
        .setContentText(text)
        .setSmallIcon(R.drawable.ic_notification)
        .setCategory(Notification.CATEGORY_SERVICE)
        .setContentIntent(tap)
        .setOngoing(true)
        .setShowWhen(false)
        // Android TV's notification panel lists only what is marked for TV: Notification.TvExtender
        // is a system API, but it only reads this extras bundle (flags 1 = FLAG_AVAILABLE_ON_TV);
        // suppressShowOverApps: listed in the panel, never shown over what is playing
        .addExtras(android.os.Bundle().apply {
            putBundle("android.tv.EXTENSIONS", android.os.Bundle().apply {
                putInt("flags", 1); putString("channel_id", CHANNEL); putBoolean("suppressShowOverApps", true)
            })
        })
        .build()
}
