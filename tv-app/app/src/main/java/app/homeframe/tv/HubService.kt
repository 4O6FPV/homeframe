package app.homeframe.tv

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import androidx.lifecycle.LifecycleService
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch

/**
 * Holds the hub and HA connections for as long as the TV is on, and carries out
 * commands that need to act while another app is in front (open an app, go
 * home, cameras, screensaver, message banners).
 */
class HubService : LifecycleService() {
    lateinit var ha: HaClient
        private set
    var hub: HubClient? = null
        private set
    private var started = false

    // Declare foreground first thing: Android kills the app if a service started with
    // startForegroundService hasn't done so within seconds, and a busy main thread at
    // startup made that happen 3x (2026-10-27).
    private fun goForeground() {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("hub", "Homeframe connection", NotificationManager.IMPORTANCE_MIN))
        val n = Notification.Builder(this, "hub").setContentTitle("Homeframe").setSmallIcon(R.drawable.ic_notification).build()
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
        // The user-active gate (plan Phase 4): a command that would take the screen
        // away from something playing waits for the next one, unless it is forced or
        // somebody asked for it (an app, a camera, an alert). Automations are the
        // usual sender of these; the person on the sofa is not.
        if (c.action in YANKS && c.data["force"] != true && c.data["force"] != "true") {
            val playing = MediaControl.playing(this)
            if (playing != null) {
                hub?.event("command_held", "${c.action}: ${playing.packageName} is playing")
                return
            }
        }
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
            "show_weather", "search", "show_morning", "show_night" -> {
                if (c.action == "search") Search.pending.value = (c.data["query"] as? String).orEmpty()
                if (c.action == "show_morning") Morning.until = System.currentTimeMillis() + ((c.data["minutes"] as? Number)?.toLong() ?: 120L) * 60_000
                // Tomorrow, after Goodnight: up for half an hour unless put away; then the TV goes off.
                if (c.action == "show_night") Night.until = System.currentTimeMillis() + ((c.data["minutes"] as? Number)?.toLong() ?: 30L) * 60_000
                startActivity(HomeActivity.open(this, when (c.action) {
                    "show_weather" -> "weather"; "search" -> "search"; "show_night" -> "night"; else -> "morning" }))
            }
            // music mode as a command from elsewhere (Home Assistant); the server's own come in HubClient
            "music_mode_open" -> MusicMode.open(this)
            "music_mode_close" -> MusicMode.close(this, if (c.data["restore"] == "off") "off" else "home")
            "clear_alert" -> (c.data["key"] as? String)?.let { Alerts.clear(this, it) }
            "restart_app" -> android.os.Process.killProcess(android.os.Process.myPid())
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
        /** Commands that take the screen over; held while something plays. */
        private val YANKS = setOf("go_home", "show_morning", "show_night", "show_weather", "start_screensaver")
                /** New hub/HA address or tokens (provisioning): drop the sockets, connect again. */
        const val RECONNECT = "app.homeframe.tv.RECONNECT"
    }
}
