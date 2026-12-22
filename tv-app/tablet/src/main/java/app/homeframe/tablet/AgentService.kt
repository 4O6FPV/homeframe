package app.homeframe.tablet

import android.app.ActivityManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import androidx.lifecycle.LifecycleService
import app.homeframe.tablet.speaker.Speaker
import app.homeframe.tablet.speaker.SpeakerConfig
import app.homeframe.tablet.speaker.SpeakerFocus
import app.homeframe.tablet.voice.VoiceSatellite
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull

/**
 * The tablet's agent: the Pi agent's job (agent/hadash_agent/service.py) for a WebView.
 * Holds the directive socket, sends the report every `heartbeat_seconds`, follows the
 * server if its address changes, and keeps the kiosk in front when the tablet is locked
 * down. A foreground service, so Android leaves it running.
 */
class AgentService : LifecycleService() {
    private lateinit var client: AgentClient
    private var socketJob: Job? = null
    private var lastDiscovery = 0L
    private lateinit var notification: Notification
    private lateinit var streamer: CameraStreamer
    private val cameraPolicy = CameraPolicy()
    /** The server's word on whether the house is empty, for a camera in `away`. */
    private val presence = HousePresence()
    /** Wakes the camera loop early: a new config, a charger change. */
    private val cameraWake = Channel<Unit>(Channel.CONFLATED)
    /** Wakes the report loop early: presence counts changed (PresenceWindow rate-limits it). */
    private val reportWake = Channel<Unit>(Channel.CONFLATED)
    /** Wakes the socket loop out of its backoff: a network came back. */
    private val socketWake = Channel<Unit>(Channel.CONFLATED)
    /** The default network, watched while the service runs ([watchNetwork]). */
    private var netWatch: ConnectivityManager.NetworkCallback? = null
    /** The page frozen on the glass ([FrozenPage]), judged at each heartbeat's glass check. */
    private val frozen = FrozenPage()
    /** Holding the camera / microphone foreground-service types (needed to use them off screen). */
    private var fgCamera = false
    private var fgMic = false
    /** Why the camera is not streaming when it should: the policy's reason or the service's. */
    @Volatile private var cameraBlocked: String? = null
    /** The policy wants the camera running (so a streamer's own error is worth reporting). */
    @Volatile private var cameraWanted = false
    /** The crash count whose trace was last sent: a trace rides one report, not all of them. */
    @Volatile private var sentCrashes = -1

    override fun onCreate() {
        super.onCreate()
        CrashLog.install(this)
        goForeground()
        Prefs.init(this)
        // Once per process: the report's `restarts.app`, with why the last one ended.
        RestartLog.processStarted(this)
        comeBackAfterCrash()
        FaceSense.init(this)
        client = AgentClient({ Prefs.panelToken }, Prefs.serverUrl)
        Panel.config = Panel.config.copy(kioskPath = Prefs.kioskPath)
        Panel.onScreenshot = { jpeg ->
            lifecycleScope.launch { Log.i(TAG, "screenshot ${jpeg.size} B, sent=${client.uploadScreenshot(jpeg)}") }
        }
        Lockdown.applyDeviceOwnerPolicy(this)
        // The alarms as last served, set again: a force-stop or an update may have
        // cleared them from AlarmManager, and the server may not answer for a while.
        Panel.config = Panel.config.copy(alarms = AlarmScheduler.stored(this))
        AlarmScheduler.sync(this, everything = true)
        streamer = CameraStreamer(this)
        // A call that shows the camera takes it from the stream, and gives it back.
        CallCamera.streamHold = { on ->
            streamer.hold(on)
            if (!on) cameraWake.trySend(Unit)
        }
        // Motion off the camera's frames: each change to the server at once (it is
        // debounced on the face thread), for binary_sensor.<tablet>_motion.
        FaceSense.onMotion = { on ->
            lifecycleScope.launch { client.reportMotion(on, FaceSense.motionReport().second) }
        }
        // The proximity sensor went near or far: to the server at once, as motion is.
        Panel.onProximity = { near -> lifecycleScope.launch { client.reportProximity(near) } }
        // People and dogs changed: the next report now rather than at the heartbeat.
        PresenceSense.onChange = { reportWake.trySend(Unit) }
        // The satellite turned on or off, or its microphone was muted: the types change.
        VoiceSatellite.onMicChange = { cameraWake.trySend(Unit) }
        lifecycleScope.launch { reportLoop() }
        lifecycleScope.launch { watchdogLoop() }
        lifecycleScope.launch { cameraLoop() }
        socketJob = lifecycleScope.launch { socketLoop() }
        watchNetwork()
    }

    /**
     * The Wi-Fi back (or any network): the directive socket tries now instead of at the
     * end of its backoff, and a report goes out now, so the server sees the tablet as
     * soon as it can. The network current at registration is reported at once: not news.
     */
    private fun watchNetwork() {
        if (netWatch != null) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val initial = cm.activeNetwork
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                if (network == initial) return
                socketWake.trySend(Unit)
                reportWake.trySend(Unit)
            }
        }
        runCatching { cm.registerDefaultNetworkCallback(cb) }.onSuccess { netWatch = cb }
    }

    /**
     * The app crashed with the kiosk in front, on a tablet that is not locked down (where
     * the watchdog does it): the kiosk back in front as Android starts us again
     * ([Comeback]). Locked down or not, nothing happens without that crash.
     */
    private fun comeBackAfterCrash() {
        val frontAt = CrashLog.takeFrontAt(this)
        if (frontAt == 0L) return
        val now = System.currentTimeMillis()
        val interactive = getSystemService(PowerManager::class.java)?.isInteractive == true
        val back = Comeback.bringBack(
            frontAt, now, RestartLog.comebacks(this, now), Prefs.provisioned,
            Prefs.use == UsePolicy.PERSONAL, Lockdown.mode(this), interactive,
        )
        if (!back || Panel.foreground) return
        Log.i(TAG, "the app crashed with the kiosk in front; bringing it back")
        RestartLog.cameBack(this, now)
        Panel.bringToFront(this)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        super.onStartCommand(intent, flags, startId)
        if (intent?.action == RECONNECT) {
            // Re-provisioned: new address or token. The socket loop reads both afresh.
            client.baseUrl = Prefs.serverUrl
            socketJob?.cancel()
            socketJob = lifecycleScope.launch { socketLoop() }
            lifecycleScope.launch { sync() }
        }
        return START_STICKY
    }

    override fun onDestroy() {
        FaceSense.onMotion = null
        Panel.onProximity = null
        PresenceSense.onChange = null
        VoiceSatellite.onMicChange = null
        netWatch?.let { cb -> runCatching { getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(cb) } }
        netWatch = null
        VoiceSatellite.stop()
        Speaker.stop()
        FaceSense.motionSensor(false)
        CallCamera.streamHold = null
        if (::streamer.isInitialized) streamer.stop()
        super.onDestroy()
    }

    private fun goForeground() {
        notification = connectionNotification(this)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            startForeground(1, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(1, notification)
        }
    }

    /**
     * The foreground-service types beside `specialUse`: `camera` and `microphone`.
     * Android lets a service use the camera or the microphone with the screen off or
     * the app behind only while it holds that type, and grants a type only while the
     * app may use it (normally: the kiosk is, or just was, in front). False when
     * Android refused; the loop tries again.
     */
    private fun foreground(camera: Boolean, mic: Boolean): Boolean {
        if (camera == fgCamera && mic == fgMic) return true
        return try {
            val types = (if (camera) ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA else 0) or
                (if (mic) ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE else 0)
            when {
                Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE ->
                    startForeground(1, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE or types)
                types != 0 && Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q -> startForeground(1, notification, types)
                else -> startForeground(1, notification)
            }
            fgCamera = camera
            fgMic = mic
            true
        } catch (e: Exception) {
            Log.w(TAG, "foreground type refused (camera=$camera, mic=$mic: ${e.javaClass.simpleName})")
            false
        }
    }

    /**
     * Both types if Android allows, else whichever it does: a refused microphone must
     * not cost the camera its stream, nor the other way round. Returns (camera, mic) held.
     */
    private fun foregroundFor(camera: Boolean, mic: Boolean): Pair<Boolean, Boolean> = when {
        foreground(camera, mic) -> Pair(true, mic)
        mic && foreground(camera, false) -> Pair(true, false)
        camera && foreground(false, mic) -> Pair(false, mic)
        else -> Pair(fgCamera || !camera, fgMic && mic)
    }

    /**
     * The security camera (docs/TABLET-APP.md): every ten seconds, or sooner when the
     * config or the household changes, [CameraPolicy] says whether it should run, and the
     * streamer is started or stopped to match. The screen does not matter; the mode, the
     * household (in `away`), heat and the charger do. When it does not stream, the motion
     * sensor setting may open the camera for motion alone ([MotionPolicy]).
     */
    private suspend fun cameraLoop() {
        while (lifecycleScope.coroutineContext.isActive) {
            val cfg = Panel.config.camera
            val battery = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            val plugged = battery?.let { it.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0 }
            val temp = battery?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Int.MIN_VALUE)?.takeIf { it != Int.MIN_VALUE }?.let { it / 10.0 }
            val permitted = CameraStreamer.permitted(this)
            val decision = cameraPolicy.decide(cfg, plugged, temp, permitted, presence.empty(SystemClock.elapsedRealtime()))
            val motionOwn = !decision.stream && MotionPolicy.ownCamera(cfg, plugged, cameraPolicy.hot, permitted)
            cameraWanted = decision.stream
            Panel.cameraHot = cameraPolicy.hot
            // A call's camera stops for heat too ([CallCameraPlan]).
            CallCamera.refresh()
            // The voice satellite's microphone needs its own type off screen.
            val micWanted = VoiceSatellite.wantsMic(this@AgentService)
            if (decision.stream && cfg != null) {
                val (cameraHeld, micHeld) = foregroundFor(true, micWanted)
                VoiceSatellite.micAllowed(micHeld)
                if (cameraHeld) {
                    withContext(Dispatchers.IO) { streamer.want(cfg) }
                    // Not started while a call shows the camera; started at its end.
                    cameraBlocked = if (streamer.held) "paused for a call" else null
                } else {
                    cameraBlocked = "camera not allowed in the background"
                }
            } else {
                withContext(Dispatchers.IO) { streamer.stop() }
                // The motion sensor's own camera needs the camera type off screen too.
                VoiceSatellite.micAllowed(foregroundFor(motionOwn, micWanted).second)
                cameraBlocked = decision.reason
            }
            FaceSense.motionSensor(motionOwn)
            withTimeoutOrNull(10_000) { cameraWake.receive() }
        }
    }

    /**
     * The board's snoozes the server has not heard of (it was away), set as the tablet's
     * own alarms so they ring with the screen asleep too (#86). Every heartbeat, server
     * or not.
     */
    private suspend fun readPageSnoozes() = withContext(Dispatchers.Main) {
        val host = Panel.host ?: return@withContext
        val served = Panel.config.alarms?.upcoming ?: AlarmScheduler.stored(this@AgentService)?.upcoming.orEmpty()
        host.alarmSnoozes { answer ->
            AlarmPolicy.pageSnoozes(answer, served)?.let { AlarmScheduler.pageSnoozes(this@AgentService, it) }
        }
    }

    /** The alarms the server last said ring here. */
    private var ringingHere = emptySet<String>()

    /**
     * An alarm the server says rings here that it did not say before wakes the glass:
     * the page rings it, and a sleeping screen would hide it (#86). The alarm's own
     * time (AlarmDue) does this too; this covers a ring that came another way.
     */
    private fun heardRinging(ringing: List<String>?) {
        if (ringing == null) return
        // One answered here while the server was away is not woken for: the press is on its way.
        val fresh = AlarmPolicy.newlyRinging(ringingHere, ringing) - AlarmActions.queuedIds()
        if (fresh.isNotEmpty() && !AlarmRinging.active) {
            Log.i(TAG, "the server says an alarm rings here; waking the screen for it")
            Panel.wakeForAlarm(this)
        }
        ringingHere = ringing.toSet()
    }

    /** The server said whether the house is empty (config, heartbeat reply or directive). */
    private fun heardPresence(houseEmpty: Boolean?) {
        presence.heard(houseEmpty, SystemClock.elapsedRealtime())
        cameraWake.trySend(Unit)
    }

    /** `GET /api/agent/config`; a new kiosk path sends the page home. */
    private suspend fun sync(): Boolean {
        val cfg = client.fetchConfig() ?: return false
        val before = Panel.config.kioskPath
        Panel.config = Panel.config.merge(cfg)
        Panel.config.alarms?.let { AlarmScheduler.served(this, it) }
        SleepPlayer.follow(this, Panel.config.sleepSound)
        // The levels before the alarm's raise: a raise is undone only where it was left.
        Panel.config.volume?.let { MediaVolume.follow(this, it, force = false) }
        MediaVolume.alarmRinging(this, Panel.config.alarms?.ringing?.isNotEmpty() == true)
        heardRinging(Panel.config.alarms?.ringing)
        val speaker = SpeakerConfig.effective(Panel.config.speaker, Prefs.speakerTrial)
        VoiceSatellite.follow(this, VoiceConfig.effective(Panel.config.voice, Prefs.voiceTrial), speaker = speaker?.enabled == true,
            bluetoothProxy = Panel.config.bluetoothProxy)
        Speaker.follow(this, speaker)
        cfg.obj("camera")?.takeIf { it.containsKey("house_empty") }?.let { presence.heard(it.bool("house_empty"), SystemClock.elapsedRealtime()) }
        cameraWake.trySend(Unit)
        Prefs.kioskPath = Panel.config.kioskPath
        if (Panel.config.kioskPath != before) withContext(Dispatchers.Main) { Panel.host?.goHome() }
        Panel.config.use?.let { heardUse(it) }
        return true
    }

    /**
     * The admin made this someone's personal app (#90): the kiosk hands over and this
     * service stops. With no kiosk up to do it, the choice is kept and the next start
     * (an open from the launcher, a boot) is the personal app's.
     */
    private suspend fun heardUse(use: String) {
        if (use != UsePolicy.PERSONAL || Prefs.use == UsePolicy.PERSONAL) return
        Log.i(TAG, "made someone's personal app by the admin")
        withContext(Dispatchers.Main) {
            val host = Panel.host
            if (host != null) host.useChanged(use) else Personal.becomePersonal(this@AgentService)
            stopSelf()
        }
    }

    private suspend fun socketLoop() {
        // Jittered and capped at half a minute: a server back from a restart hears from
        // every tablet soon, but not all in the same second.
        val backoff = Backoff(2_000, SOCKET_MAX_MS, Backoff.JITTER)
        while (lifecycleScope.coroutineContext.isActive) {
            if (Prefs.provisioned) {
                client.listen(
                    onDirective = { d ->
                        when (d) {
                            Directive.Reconfigure -> lifecycleScope.launch { sync() }
                            is Directive.CameraPresence -> heardPresence(d.houseEmpty)
                            is Directive.IntercomCall -> {
                                Intercom.follow(this, d.call, client.baseUrl, Prefs.panelToken)
                                CallCamera.follow(this, d.call, client.baseUrl, Prefs.panelToken)
                            }
                            is Directive.Use -> lifecycleScope.launch { heardUse(d.use) }
                            is Directive.SpeakerDuck -> SpeakerFocus.duckFor(d.seconds * 1_000L)
                            // The house's alarms changed (set, ringing, answered): the next report now, so
                            // this tablet's own rings and its screen follow at once, not at the heartbeat.
                            is Directive.Ignored -> if (d.type == "alarms") reportWake.trySend(Unit)
                            else -> Panel.perform(this, Panel.screen.handle(d))
                        }
                    },
                    onOpen = { backoff.reset(); Log.i(TAG, "directive socket open") },
                )
            }
            // A network that came back while the socket was up is old news.
            socketWake.tryReceive()
            if (withTimeoutOrNull(backoff.next()) { socketWake.receive() } != null) {
                Log.i(TAG, "network back; reconnecting the directive socket now")
                backoff.reset()
            }
        }
    }

    private suspend fun reportLoop() {
        var synced = false
        var syncedAt = 0L
        while (lifecycleScope.coroutineContext.isActive) {
            AdbKeeper.ensure(this)
            if (Prefs.provisioned) {
                // Again every few minutes: a camera change pushed while the socket was down.
                if (!synced || System.currentTimeMillis() - syncedAt > CONFIG_REFRESH_MS) {
                    synced = sync()
                    if (synced) syncedAt = System.currentTimeMillis()
                }
                reportWake.tryReceive() // this report carries whatever woke it
                val touched = Panel.touched.getAndSet(false)
                val reply = client.report(state(touched).toJson())
                if (reply != null) {
                    Panel.config = Panel.config.merge(reply)
                    Panel.config.alarms?.let { AlarmScheduler.served(this, it) }
                    SleepPlayer.follow(this, Panel.config.sleepSound)
                    MediaVolume.alarmRinging(this, Panel.config.alarms?.ringing?.isNotEmpty() == true)
                    heardRinging(Panel.config.alarms?.ringing)
                    // The server is back: Snooze/Dismiss pressed while it was not.
                    if (AlarmActions.pending()) lifecycleScope.launch { AlarmActions.drain(client) }
                    // Repeated every heartbeat for a camera in `away`, so it never goes stale.
                    reply.obj("camera_presence")?.let { heardPresence(it.bool("house_empty")) }
                } else if (touched) {
                    // The server never heard it; keep it for the next report, as the Pi does.
                    Panel.touched.set(true)
                }
                followServer()
                readPageSnoozes()
            }
            withTimeoutOrNull(Panel.config.heartbeatSeconds * 1_000L) { reportWake.receive() }
        }
    }

    /**
     * Discovery, as the Pi agent: an adopted address that rejects our token is not our
     * server, so go back to the provisioned one; five failures in a row and we look
     * for a server that can prove it is this install's (at most every two minutes).
     */
    private suspend fun followServer() {
        if (client.rejected && Prefs.homeUrl.isNotEmpty() && Prefs.serverUrl != Prefs.homeUrl) {
            Log.w(TAG, "adopted address rejected the panel token; back to the provisioned one")
            moveTo(Prefs.homeUrl)
            return
        }
        val now = System.currentTimeMillis()
        if (client.unreachableStreak < UNREACHABLE_BEFORE_DISCOVERY || now - lastDiscovery < 120_000) return
        lastDiscovery = now
        val found = Discovery.find(this, Prefs.discoverySecret, Prefs.serverUrl) ?: return
        Log.w(TAG, "server found at a new address; following it")
        moveTo(found)
    }

    private suspend fun moveTo(url: String) {
        Prefs.serverUrl = url
        client.baseUrl = url
        socketJob?.cancel()
        socketJob = lifecycleScope.launch { socketLoop() }
        withContext(Dispatchers.Main) { Panel.host?.goHome() }
    }

    /** Brings the kiosk back if something else took the front, only when locked down. */
    // The app the watchdog last saw in front, and since when (Policy.reclaimFront).
    private var frontPackage: String? = null
    private var frontSince = 0L

    private suspend fun watchdogLoop() {
        val pm = getSystemService(PowerManager::class.java)
        while (lifecycleScope.coroutineContext.isActive) {
            delay(10_000)
            val mode = Lockdown.mode(this)
            val front = if (Panel.foreground) null else Foreground.app(this)
            if (front?.packageName != frontPackage) { frontPackage = front?.packageName; frontSince = SystemClock.elapsedRealtime() }
            val frontFor = SystemClock.elapsedRealtime() - frontSince
            if (Policy.reclaimFront(mode, Panel.foreground, Prefs.provisioned, Prefs.inMaintenance, frontPackage, frontFor) &&
                Panel.screen.powered && pm.isInteractive && !AlarmRinging.active
            ) {
                Log.i(TAG, "kiosk not in front (${mode.wire}, ${frontPackage ?: "unknown"}); bringing it back")
                Panel.bringToFront(this)
            }
        }
    }

    private suspend fun state(touched: Boolean): DeviceState {
        val battery = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val mode = Lockdown.mode(this)
        val foreground = Panel.foreground
        val painting = if (foreground && Panel.screen.powered) probePainting() else null
        watchFrozen(painting)
        val motion = FaceSense.motionReport()
        val crashCount = CrashLog.count(this)
        return DeviceState(
            screenState = Panel.screen.reportedState(),
            brightness = if (Panel.screen.powered) Panel.screen.brightness else 0,
            agentVersion = BuildConfig.VERSION_NAME,
            distribution = FireOs.distribution(this),
            memoryMb = memoryMb(),
            touched = touched,
            pagePainting = painting,
            powerOk = Policy.powerOk(mode, screenOffTimeoutMs()),
            battery = battery?.let { DeviceState.percent(it.getIntExtra(BatteryManager.EXTRA_LEVEL, -1), it.getIntExtra(BatteryManager.EXTRA_SCALE, -1)) },
            plugged = battery?.let { it.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0 },
            charging = battery?.let { DeviceState.charging(it.getIntExtra(BatteryManager.EXTRA_STATUS, -1)) },
            batteryTempC = battery?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Int.MIN_VALUE)?.takeIf { it != Int.MIN_VALUE }?.let { it / 10.0 },
            batteryHealth = battery?.let { DeviceState.healthName(it.getIntExtra(BatteryManager.EXTRA_HEALTH, 1)) },
            lockdown = mode,
            appForeground = foreground,
            cameraStreaming = Panel.config.camera?.let { streamer.streaming },
            cameraError = when {
                streamer.streaming -> null
                cameraBlocked != null -> cameraBlocked
                cameraWanted -> streamer.error ?: "starting"
                else -> null
            },
            faceWake = FaceSense.reportState(Panel.config.display.faceWake),
            motion = motion.first,
            motionSource = motion.second,
            presence = PresenceSense.report(FaceSense.presenceRunning),
            presencePaused = if (foreground && Panel.presencePaused && Panel.config.presence.enabled) DarkPause.REASON else null,
            voice = VoiceSatellite.report(this),
            speaker = Speaker.report(),
            bluetoothProxy = VoiceSatellite.bluetoothReport(),
            crashes = crashCount,
            lastCrash = if (crashCount != sentCrashes) CrashLog.last(this).also { sentCrashes = crashCount } else null,
            lightLux = if (foreground) Panel.lightLux else null,
            proximity = if (foreground) Panel.proximityNear else null,
            glassBrightness = if (Panel.screen.powered && foreground) Panel.glassBrightness else null,
            mediaVolume = MediaVolume.percent(this),
            callVolume = MediaVolume.callPercent(this),
            intercom = VoiceSatellite.permitted(this),
            intercomCamera = CallCamera.available(this),
            vitals = Vitals.read(this),
            restarts = RestartLog.counts(this),
            lastRestart = RestartLog.last(this),
        )
    }

    /** The glass check's answer to [FrozenPage]: a page that stopped drawing is reloaded, then remade. */
    private suspend fun watchFrozen(painting: Boolean?) {
        val interactive = getSystemService(PowerManager::class.java)?.isInteractive ?: true
        withContext(Dispatchers.Main) {
            val host = Panel.host
            val awake = FrozenPage.meantAwake(
                Panel.foreground, interactive, Panel.screen.powered, Panel.screen.applied, host == null || host.pageDown(),
            )
            when (frozen.probe(painting, awake, SystemClock.elapsedRealtime())) {
                FrozenPage.Act.NONE -> {}
                FrozenPage.Act.RELOAD -> host?.recoverFrozen(recreate = false)
                FrozenPage.Act.RECREATE -> host?.recoverFrozen(recreate = true)
            }
        }
    }

    /** The page answered a frame request within the deadline; a hung renderer never answers. */
    private suspend fun probePainting(): Boolean? {
        val answer = CompletableDeferred<Boolean>()
        withContext(Dispatchers.Main) {
            val host = Panel.host ?: return@withContext answer.complete(false)
            host.probePainting { answer.complete(it) }
        }
        return withTimeoutOrNull(5_000) { answer.await() } ?: false
    }

    /** The tablet's own screen timeout (Settings → Display), or null if it cannot be read. */
    private fun screenOffTimeoutMs(): Long? =
        runCatching { Settings.System.getLong(contentResolver, Settings.System.SCREEN_OFF_TIMEOUT) }.getOrNull()

    private fun memoryMb(): Double? = runCatching {
        val am = getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        am.getProcessMemoryInfo(intArrayOf(android.os.Process.myPid()))[0].totalPss / 1024.0
    }.getOrNull()

    companion object {
        private const val TAG = "HfAgent"
        const val RECONNECT = "app.homeframe.tablet.RECONNECT"
        /** Consecutive failures before looking for a moved server (agent discovery.py). */
        const val UNREACHABLE_BEFORE_DISCOVERY = 5
        const val CONFIG_REFRESH_MS = 5 * 60_000L
        /** The directive socket's longest wait between tries. */
        const val SOCKET_MAX_MS = 30_000L
    }
}

/** The connection's own notification channel: in the shade, silent. */
private const val CHANNEL = "connection"

/**
 * The foreground service's notification (#88): Android shows it while Homeframe holds the
 * connection, so it says what that is. The first channel ("agent") was IMPORTANCE_MIN, which
 * Android 16's shade folds into "1 app is active"; a channel's importance cannot be raised
 * once made, so this is a new one and the old one goes.
 */
fun connectionNotification(ctx: Context): Notification {
    val nm = ctx.getSystemService(NotificationManager::class.java)
    // (refused while a foreground service still shows it: then it goes on a later start)
    runCatching { nm.deleteNotificationChannel("agent") }
    nm.createNotificationChannel(NotificationChannel(CHANNEL, "Connection to your home", NotificationManager.IMPORTANCE_LOW).apply {
        description = "Shown while Homeframe is connected to your Homeframe server."
        setShowBadge(false)
    })
    val open = ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)
        ?: Intent(ctx, KioskActivity::class.java)
    val tap = PendingIntent.getActivity(ctx, 0, open.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), PendingIntent.FLAG_IMMUTABLE)
    return Notification.Builder(ctx, CHANNEL)
        .setContentTitle("Homeframe")
        .setContentText("Homeframe is connected to your home")
        .setSmallIcon(R.drawable.ic_notification)
        .setCategory(Notification.CATEGORY_SERVICE)
        .setContentIntent(tap)
        .setOngoing(true)
        .setShowWhen(false)
        .build()
}
