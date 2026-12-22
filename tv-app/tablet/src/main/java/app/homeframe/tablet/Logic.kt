package app.homeframe.tablet

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.net.URI
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/** URLs. The kiosk URL carries the panel token: build it here, never log it. */
object Urls {
    /** `/panel?token=…`, the way the Pi agent homes its kiosk (agent kiosk.py `ensure_kiosk_home`). */
    fun kiosk(server: String, path: String, token: String): String {
        val sep = if ('?' in path) '&' else '?'
        return "${server.trimEnd('/')}$path${sep}token=${URLEncoder.encode(token, "UTF-8")}"
    }

    /** A navigate target made absolute against the server, as the Pi's `_absolute`. */
    fun absolute(server: String, url: String): String = when {
        url.startsWith("http://") || url.startsWith("https://") -> url
        url.startsWith("/") -> server.trimEnd('/') + url
        else -> url
    }

    /** One intercom call's audio socket (backend api/intercom.py). */
    fun intercom(server: String, callId: String): String =
        server.trimEnd('/').replaceFirst("https://", "wss://").replaceFirst("http://", "ws://") +
            "/api/intercom/ws?call=" + URLEncoder.encode(callId, "UTF-8")

    /** One call's picture socket, for the app to send its camera's on (`send=1`: it is shown none). */
    fun intercomVideo(server: String, callId: String): String =
        server.trimEnd('/').replaceFirst("https://", "wss://").replaceFirst("http://", "ws://") +
            "/api/intercom/video?call=" + URLEncoder.encode(callId, "UTF-8") + "&send=1"

    /** Where a walkie-talkie message goes. */
    fun intercomClip(server: String, callId: String): String =
        "${server.trimEnd('/')}/api/intercom/calls/${URLEncoder.encode(callId, "UTF-8")}/clip"

    fun websocket(server: String): String =
        server.trimEnd('/').replaceFirst("https://", "wss://").replaceFirst("http://", "ws://") + "/api/agent/ws"

    /** A URL with its query (where the token rides) cut off, for the log. */
    fun bare(url: String): String = url.substringBefore('?')

    /** Only http(s) on the server itself is "home"; anything else the page opens is not the kiosk's business. */
    fun onServer(server: String, url: String?): Boolean = url != null && url.startsWith(server.trimEnd('/'))
}

/**
 * The identity proof (agent discovery.py `_prove`, backend core/discovery.py `proof`):
 * HMAC-SHA256(secret, nonce + "\n" + the Host header the request carried).
 */
object Proof {
    fun expected(secret: String, nonce: String, host: String): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(secret.toByteArray(), "HmacSHA256"))
        return mac.doFinal("$nonce\n$host".toByteArray()).joinToString("") { "%02x".format(it) }
    }

    fun verify(secret: String, nonce: String, host: String, given: String?): Boolean =
        !given.isNullOrEmpty() && secret.isNotEmpty() &&
            MessageDigest.isEqual(given.toByteArray(), expected(secret, nonce, host).toByteArray())

    fun newNonce(): String = ByteArray(16).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }

    /**
     * The Host header OkHttp sends for [baseUrl]: the port only when it is not the
     * scheme's default. The server signs that header, so this is what we must sign over.
     */
    fun hostHeader(baseUrl: String): String {
        val u = URI(baseUrl)
        val default = if (u.scheme == "https") 443 else 80
        val host = if (u.host.contains(':')) "[${u.host}]" else u.host
        return if (u.port == -1 || u.port == default) host else "$host:${u.port}"
    }

    /** A candidate from an NSD answer: the server's main port (the one the Pi agents use). */
    fun baseUrl(host: String, port: Int): String = if (host.contains(':')) "http://[$host]:$port" else "http://$host:$port"
}

/**
 * Reconnect delay: [initialMs] doubling to [maxMs]; reset by a connection that worked.
 *
 * [jitter] (0 to 1) takes up to that share off each wait, at random: a house of tablets
 * that lost the server together (a deploy, the router restarting) then do not all knock
 * again in the same second when it comes back. Jitter only ever shortens a wait, so the
 * cap stays a cap and the first retry is never later than [initialMs]. [random] gives
 * 0..1 (injected by the tests).
 */
class Backoff(
    private val initialMs: Long = 2_000,
    private val maxMs: Long = 60_000,
    private val jitter: Double = 0.0,
    private val random: () -> Double = { kotlin.random.Random.nextDouble() },
) {
    private var current = initialMs
    fun next(): Long {
        val base = current
        current = (current * 2).coerceAtMost(maxMs)
        if (jitter <= 0.0) return base
        val cut = (base * jitter.coerceAtMost(1.0) * random().coerceIn(0.0, 1.0)).toLong()
        return (base - cut).coerceAtLeast(1)
    }
    fun reset() { current = initialMs }

    companion object {
        /** The share a reconnect may come early by: enough to spread a house of tablets out. */
        const val JITTER = 0.25
    }
}

/**
 * A page that stopped drawing while it should be showing (the glass check, `page_painting`,
 * false heartbeat after heartbeat): a renderer that answers scripts but never paints, a
 * compositor stuck after a GPU hiccup. [HangWatch] only sees a renderer that stops
 * answering; this sees the board frozen on the wall. [misses] failed checks in a row,
 * spread over at least [minSpanMs] (a burst of early reports must not count as minutes),
 * and the page is loaded again; after [reloads] reloads that did not help, the renderer
 * is ended and the WebView made anew. Each round that ends in a new WebView doubles the
 * wait before the next (to about half an hour), so a tablet whose GPU is gone for good is
 * not reloaded every minute all night. A check that paints resets all of it.
 *
 * Only while the screen is meant to be awake ([meantAwake]): asleep, black, a resting
 * face, behind another app or on the offline face, no frame is owed, and nothing acts.
 */
class FrozenPage(
    private val misses: Int = 3,
    private val minSpanMs: Long = 60_000,
    private val reloads: Int = 2,
) {
    enum class Act { NONE, RELOAD, RECREATE }

    private var missed = 0
    private var firstMissAt = 0L
    private var reloaded = 0
    private var rounds = 0

    /** One glass check at [nowMs] (elapsed time): what to do about it. [painting] null: not checked. */
    fun probe(painting: Boolean?, meantAwake: Boolean, nowMs: Long): Act {
        if (!meantAwake || painting == null) { missed = 0; return Act.NONE }
        if (painting) { missed = 0; reloaded = 0; rounds = 0; return Act.NONE }
        if (missed == 0) firstMissAt = nowMs
        missed++
        val span = minSpanMs shl rounds.coerceAtMost(MAX_DOUBLINGS)
        if (missed < misses || nowMs - firstMissAt < span) return Act.NONE
        missed = 0
        if (reloaded < reloads) { reloaded++; return Act.RELOAD }
        reloaded = 0
        rounds++
        return Act.RECREATE
    }

    companion object {
        /** 1 min doubled five times: about half an hour between rounds at most. */
        private const val MAX_DOUBLINGS = 5

        /**
         * Whether the page owes a frame: the kiosk in front, the display on, the screen
         * awake (not off, not a resting face the page may draw sparingly), and the page
         * itself loaded (not the offline face, not a WebView waiting to be made again).
         */
        fun meantAwake(foreground: Boolean, interactive: Boolean, powered: Boolean, applied: String, pageDown: Boolean): Boolean =
            foreground && interactive && powered && applied == ScreenController.AWAKE && !pageDown
    }
}

/**
 * How often a dead renderer is made again. Each death is normally a new WebView at once;
 * past [limit] deaths inside [windowMs] the renderer is dying faster than it is worth
 * (a page that crashes it on load, memory gone), and each new WebView waits a growing
 * while (the offline face shows meanwhile) instead of a storm of recreations that keeps
 * the tablet too busy to do anything else. [died] says how long to wait: 0 is now.
 */
class RecreateGate(
    private val limit: Int = 5,
    private val windowMs: Long = 10 * 60_000L,
    private val backoff: Backoff = Backoff(30_000, 5 * 60_000L),
) {
    private val deaths = ArrayDeque<Long>()

    fun died(nowMs: Long): Long {
        deaths.addLast(nowMs)
        while (deaths.isNotEmpty() && nowMs - deaths.first() > windowMs) deaths.removeFirst()
        if (deaths.size > limit) return backoff.next()
        backoff.reset()
        return 0
    }
}

/**
 * The restarts the report counts (`restarts` in the heartbeat), each a running total
 * since the app was installed: the app's process starting ([APP]), the WebView's
 * renderer gone and made again ([RENDERER]), a renderer ended for not answering
 * ([HANG], [HangWatch]) and a page reloaded or remade for not drawing ([FROZEN],
 * [FrozenPage]). Crashes stay their own count (`crashes`, [CrashLog]).
 */
object RestartKind {
    const val APP = "app"
    const val RENDERER = "renderer"
    const val HANG = "hang"
    const val FROZEN = "frozen"
    val ALL = listOf(APP, RENDERER, HANG, FROZEN)

    /** A restart's reason as the report carries it. */
    const val MAX_REASON = 200

    /**
     * ApplicationExitInfo.REASON_* (stable ints, API 30 and later) as words: why the
     * process before this one ended, the reason of an [APP] restart.
     */
    fun exitReason(code: Int): String = when (code) {
        1 -> "exited"
        2 -> "signaled"
        3 -> "low memory"
        4 -> "crash"
        5 -> "native crash"
        6 -> "not responding"
        7 -> "failed to start"
        8 -> "permission changed"
        9 -> "too many resources"
        10 -> "stopped by the user"
        11 -> "stopped by the user"
        12 -> "a dependency died"
        13 -> "killed by the system"
        14 -> "frozen by the system"
        15 -> "package state changed"
        16 -> "updated"
        else -> "unknown"
    }
}

/** The last restart: its [kind] ([RestartKind]), a short [reason], and when ([at], epoch seconds). */
data class LastRestart(val kind: String, val reason: String, val at: Long) {
    fun toJson(): JsonObject = buildJsonObject {
        put("kind", kind)
        put("reason", reason.take(RestartKind.MAX_REASON))
        put("at", at)
    }
}

/**
 * The kiosk back in front after the app crashed, on a tablet that is not locked down
 * (locked down, the watchdog brings it back anyway: [Policy.reclaimFront]). Only when it
 * was in front as the process died ([frontAtMs], epoch ms, 0 when it was not), only
 * within [WINDOW_MS] of that (a crash yesterday is not a reason to take the screen
 * today), only with the display on (the screen bookkeeping starts awake in a new
 * process: at night that would light the room), never as someone's personal app, and
 * at most [MAX_PER_HOUR] times an hour, so a kiosk that crashes as it opens does not
 * pull itself back in front of a person trying to get away from it.
 */
object Comeback {
    const val WINDOW_MS = 10 * 60_000L
    const val MAX_PER_HOUR = 3
    const val HOUR_MS = 60 * 60_000L

    fun bringBack(
        frontAtMs: Long,
        nowMs: Long,
        recentComebacks: List<Long>,
        provisioned: Boolean,
        personal: Boolean,
        mode: LockdownMode,
        interactive: Boolean,
    ): Boolean =
        frontAtMs > 0 && nowMs - frontAtMs in 0..WINDOW_MS &&
            provisioned && !personal && mode == LockdownMode.NONE && interactive &&
            recentComebacks.count { nowMs - it in 0 until HOUR_MS } < MAX_PER_HOUR
}

/**
 * The offline face (the main frame failed to load: the server, Home Assistant's
 * proxy or the Wi-Fi away): the tablet's own clock and its next alarm from the rings
 * set natively ([AlarmScheduler]), which ring whether the server answers or not.
 */
object OfflineFace {
    /** The next ring still ahead of [nowMs], or null. */
    fun nextAlarm(rings: List<AlarmRing>, nowMs: Long): AlarmRing? = rings.filter { it.at > nowMs }.minByOrNull { it.at }

    /** Whether the alarm line names the day too: a ring a day or more away. "Alarm 6:30 AM" otherwise. */
    fun withDay(atMs: Long, nowMs: Long): Boolean = atMs - nowMs >= DAY_MS

    private const val DAY_MS = 24 * 60 * 60_000L
}

/**
 * A page that stopped answering (a renderer stuck in a script loop or starved of
 * memory): the WebView reports it about every 5 s while it lasts. Past [limitMs]
 * of it, the renderer is ended and the page loaded again (onRenderProcessGone),
 * instead of a frozen board on the wall until somebody pulls the plug. The desk
 * Pi 3 once hung 8-17 s on a loop (UI sign-off): a tablet never came back by itself.
 */
class HangWatch(private val limitMs: Long = 20_000, private val gapMs: Long = 12_000) {
    private var since: Long? = null
    private var last: Long? = null
    /**
     * An unresponsive report at [nowMs] (uptime: deep sleep does not count): true
     * when it is time to end the renderer. Reports come about every 5 s while one
     * hang lasts; a longer gap is another episode, so two short stalls minutes
     * apart (a heavy page each time, or one either side of a sleep) never add up.
     */
    fun unresponsive(nowMs: Long): Boolean {
        val prev = last
        last = nowMs
        if (since == null || prev == null || nowMs - prev > gapMs) since = nowMs
        return nowMs - since!! >= limitMs
    }
    fun responsive() { since = null; last = null }
}

/** The three lockdown levels the report names (docs/TABLET-APP.md, Lockdown). */
enum class LockdownMode(val wire: String) { DEVICE_OWNER("device_owner"), HOME_APP("home_app"), NONE("none") }

object Policy {
    /**
     * Whether Chrome DevTools may inspect the board's WebView. Off in a release build unless
     * the server turned it on for this tablet over ADB (ProvisionActivity `--es webview_debug
     * on`, which only the ADB shell can start): the frame probes measure through it. A debug
     * build has it on.
     */
    fun webViewDebugging(debugBuild: Boolean, enabledOverAdb: Boolean): Boolean = debugBuild || enabledOverAdb

    fun lockdown(isDeviceOwner: Boolean, isHome: Boolean): LockdownMode = when {
        isDeviceOwner -> LockdownMode.DEVICE_OWNER
        isHome -> LockdownMode.HOME_APP
        else -> LockdownMode.NONE
    }

    /**
     * Whether Homeframe is the tablet's home app (#87). The home role says so wherever
     * Android has it (API 29 and later). Else the default HOME activity, which is only
     * true with the `<queries>` HOME entry: without it, package visibility (API 30) hides
     * every other launcher and the lookup always found Homeframe.
     */
    fun isHome(roleAvailable: Boolean, roleHeld: Boolean, defaultHomePackage: String?, ownPackage: String): Boolean =
        if (roleAvailable) roleHeld else defaultHomePackage == ownPackage

    /**
     * Whether the watchdog brings the kiosk back to the front. Never without lockdown:
     * a tablet where we are not the home app belongs to whoever is using it. Never during
     * the maintenance window the hidden exit opens. And not over a system prompt for its
     * first [SYSTEM_PROMPT_GRACE_MS]: ADB's "Allow wireless debugging?" went under the
     * kiosk within ten seconds and nobody could answer it (2026-10-31). Past the grace a
     * prompt left open is somebody wandering in Settings, and the wall comes back.
     */
    fun reclaimFront(
        mode: LockdownMode,
        foreground: Boolean,
        provisioned: Boolean,
        maintenance: Boolean,
        frontPackage: String? = null,
        frontForMs: Long = 0,
    ): Boolean =
        mode != LockdownMode.NONE && provisioned && !foreground && !maintenance &&
            !(frontPackage in SYSTEM_PROMPTS && frontForMs < SYSTEM_PROMPT_GRACE_MS)

    /** Where Android's own prompts live: ADB authorization, permissions, Wi-Fi. */
    val SYSTEM_PROMPTS = setOf(
        "com.android.systemui",
        "com.android.settings",
        "com.android.permissioncontroller",
        "com.google.android.permissioncontroller",
        "com.samsung.android.permissioncontroller",
    )
    const val SYSTEM_PROMPT_GRACE_MS = 5L * 60 * 1000

    /**
     * `power_ok`: whether "off" really turns the display off. As device owner at once
     * (lockNow). Otherwise "off" is a black window with keep-screen-on cleared, and the
     * tablet's own screen timeout switches the display off a few minutes later: real,
     * if the timeout is one a night schedule can rely on (a timeout of hours, or none,
     * leaves the backlight lit behind black all night).
     */
    fun powerOk(mode: LockdownMode, screenOffTimeoutMs: Long?): Boolean =
        mode == LockdownMode.DEVICE_OWNER ||
            (screenOffTimeoutMs != null && screenOffTimeoutMs in 1..MAX_OFF_TIMEOUT_MS)

    /** The longest screen timeout still counted as the display going off: 30 minutes. */
    const val MAX_OFF_TIMEOUT_MS = 30L * 60 * 1000

    /** A remote tap's CSS pixels as view pixels, at the WebView's scale (density × zoom). */
    fun cssToView(x: Double, y: Double, scale: Float): Pair<Float, Float> = Pair((x * scale).toFloat(), (y * scale).toFloat())
}

/**
 * The hidden exit: [count] taps inside the top-left [cornerPx] square within [windowMs].
 * A tap anywhere else starts the count over, so ordinary use of the corner tile never trips it.
 * The glass's own top left, whichever way the language reads: a place somebody was told
 * about, not part of the layout, so it does not move for right-to-left.
 */
class ExitTapDetector(private val count: Int = 5, private val windowMs: Long = 3_000) {
    private val taps = ArrayDeque<Long>()

    fun onTap(x: Float, y: Float, atMs: Long, cornerPx: Float): Boolean {
        if (x > cornerPx || y > cornerPx || x < 0 || y < 0) { taps.clear(); return false }
        taps.addLast(atMs)
        while (taps.isNotEmpty() && atMs - taps.first() > windowMs) taps.removeFirst()
        if (taps.size >= count) { taps.clear(); return true }
        return false
    }
}

/** What `/api/agent/config` (and the report reply) tells a tablet. Absent keys change nothing. */
data class AgentConfig(
    val kioskPath: String = "/panel",
    val heartbeatSeconds: Int = 30,
    /** The PIN the hidden exit asks for; null disables the exit. */
    val exitPin: String? = null,
    /** The security-camera stream; null until the server has said (only its config does). */
    val camera: CameraConfig? = null,
    /** Face wake, burn-in care and auto brightness ([DisplayCare]); all on until the server says. */
    val display: DisplayCare = DisplayCare(),
    /** The rings due on this panel (the native alarm fallback); null until the server has said. */
    val alarms: AlarmsConfig? = null,
    /** People and dogs on the front camera ([PresenceConfig]); off until the server says. */
    val presence: PresenceConfig = PresenceConfig(),
    /** What it plays through the night ([SleepPlayer]); null until the server has said. */
    val sleepSound: SleepSoundConfig? = null,
    /**
     * The Home Assistant voice satellite ([VoiceConfig]); null until the server says,
     * and a server from before voice never does ([VoiceConfig.effective]).
     */
    val voice: VoiceConfig? = null,
    /** Each kind of sound's level ([SoundLevels], [MediaVolume.follow]); null until the server says. */
    val volume: SoundLevels? = null,
    /** A room's screen or someone's own app ([UsePolicy], #90); null from a server that does not say. */
    val use: String? = null,
    /** The tablet as a speaker ([app.homeframe.tablet.speaker.SpeakerConfig], #85); null until the server says. */
    val speaker: app.homeframe.tablet.speaker.SpeakerConfig? = null,
    /** The tablet as a Home Assistant Bluetooth proxy (#241, `bluetooth_proxy.enabled`); off until the server says. */
    val bluetoothProxy: Boolean = false,
) {
    fun merge(o: JsonObject): AgentConfig = copy(
        kioskPath = o.str("kiosk_path")?.takeIf { it.startsWith("/") } ?: kioskPath,
        heartbeatSeconds = o.int("heartbeat_seconds")?.takeIf { it in 5..3600 } ?: heartbeatSeconds,
        exitPin = (o.str("exit_pin") ?: o.obj("tablet")?.str("exit_pin"))?.takeIf { it.isNotBlank() } ?: exitPin,
        camera = o.obj("camera")?.let { CameraConfig.from(it) } ?: camera,
        display = o.obj("display")?.let { DisplayCare.from(it) } ?: display,
        alarms = o.obj("alarms")?.let { AlarmsConfig.from(it) } ?: alarms,
        presence = o.obj("presence")?.let { PresenceConfig.from(it) } ?: presence,
        sleepSound = o.obj("sleep_sound")?.let { SleepSoundConfig.from(it) } ?: sleepSound,
        voice = o.obj("voice")?.let { VoiceConfig.from(it) } ?: voice,
        volume = o.obj("volume")?.let { SoundLevels.from(it) } ?: volume,
        use = UsePolicy.parse(o.str("use")) ?: use,
        speaker = o.obj("speaker")?.let { app.homeframe.tablet.speaker.SpeakerConfig.from(it) } ?: speaker,
        bluetoothProxy = o.obj("bluetooth_proxy")?.let { it.bool("enabled") ?: false } ?: bluetoothProxy,
    )

    /** Never the exit PIN or the camera's URL. */
    override fun toString(): String =
        "AgentConfig(kioskPath=$kioskPath, heartbeatSeconds=$heartbeatSeconds, exitPin=${if (exitPin == null) "none" else "set"}, camera=$camera, display=$display, alarms=$alarms, presence=$presence, voice=$voice, volume=$volume, speaker=${speaker?.enabled}, bluetoothProxy=$bluetoothProxy)"
}

/** A crash's stack trace, cut to what a heartbeat carries. */
object CrashText {
    const val MAX = 3000
    fun trim(trace: String): String = trace.take(MAX)
}

/** Everything a report says, gathered by the service; [toJson] is the wire shape. */
data class DeviceState(
    val screenState: String,
    val brightness: Int,
    val agentVersion: String,
    val memoryMb: Double?,
    val touched: Boolean,
    val pagePainting: Boolean?,
    val powerOk: Boolean,
    val battery: Int?,
    val plugged: Boolean?,
    val batteryTempC: Double?,
    val batteryHealth: String?,
    val lockdown: LockdownMode,
    val appForeground: Boolean,
    /** The camera stream, when the server has configured one: pushing now, and why not. */
    val cameraStreaming: Boolean? = null,
    val cameraError: String? = null,
    /** Charging or full: plugged in and not charging is a charge limit holding (or a charger failing). */
    val charging: Boolean? = null,
    /** Face wake: `off`, `idle`, `watching`, `watching_stream`, or why it cannot look (FaceWakePolicy.state). */
    val faceWake: String? = null,
    /** The room's light (smoothed), when the tablet has a light sensor and the kiosk is in front. */
    val lightLux: Double? = null,
    /** What auto brightness put on the glass, under the server's `brightness`. */
    val glassBrightness: Int? = null,
    /** The media stream's level, 0..100 ([MediaVolume]): replies, sleep sounds, the page. */
    val mediaVolume: Int? = null,
    /** The call stream's level, 0..100: a live intercom call ([MediaVolume.callStarting]). */
    val callVolume: Int? = null,
    /** Motion off the camera's frames, null while none are read; and whose frames ([MotionPolicy.source]). */
    val motion: Boolean? = null,
    val motionSource: String? = null,
    /** The app can hold an intercom call: it has the microphone permission (Intercom.kt). */
    val intercom: Boolean? = null,
    /** The app can show the front camera in a call, and the tablet has one (CallCamera.kt). */
    val intercomCamera: Boolean? = null,
    /** People and dogs counted on the tablet; null (absent) while presence is not looking. */
    val presence: PresenceReport? = null,
    /**
     * Why presence is on but resting ([DarkPause.REASON]): the counts are unknown, not
     * zero. Sent instead of [presence], never beside it.
     */
    val presencePaused: String? = null,
    /** The voice satellite, while it is on ([VoiceReport]). */
    val voice: VoiceReport? = null,
    /** The tablet as a speaker, while it is on ([app.homeframe.tablet.speaker.SpeakerReport]). */
    val speaker: app.homeframe.tablet.speaker.SpeakerReport? = null,
    /** The Bluetooth proxy, while it is on: `scanning`, or why not (voice/BluetoothProxy.kt `BleScanState`). */
    val bluetoothProxy: String? = null,
    /** Crashes since the app was installed ([CrashLog]). */
    val crashes: Int? = null,
    /** The last crash's stack trace: sent only when [crashes] moved since the last report. */
    val lastCrash: String? = null,
    /** How this app was installed: `play` updates from Google Play, never over ADB. */
    val distribution: String? = null,
    /** Wi-Fi, storage and uptime for the admin's Device health page ([Vitals], #123). */
    val vitals: Vitals? = null,
    /** Restarts since the app was installed, by kind ([RestartKind]); only kinds that happened. */
    val restarts: Map<String, Int>? = null,
    /** The last of them ([RestartLog]). */
    val lastRestart: LastRestart? = null,
    /** The proximity sensor reads near; null without one, or while the kiosk is behind something. */
    val proximity: Boolean? = null,
) {
    fun toJson(): JsonObject = buildJsonObject {
        put("screen_state", screenState)
        put("brightness", brightness.coerceIn(0, 100))
        put("agent_version", agentVersion.take(32))
        memoryMb?.let { put("memory_mb", Math.round(it * 10) / 10.0) }
        put("touched", touched)
        pagePainting?.let { put("page_painting", it) }
        put("power_ok", powerOk)
        put("platform", "android")
        battery?.let { put("battery", it.coerceIn(0, 100)) }
        plugged?.let { put("plugged", it) }
        charging?.let { put("charging", it) }
        batteryTempC?.let { put("battery_temp_c", Math.round(it * 10) / 10.0) }
        batteryHealth?.let { put("battery_health", it) }
        put("lockdown", lockdown.wire)
        put("app_foreground", appForeground)
        cameraStreaming?.let { put("camera_streaming", it) }
        if (cameraStreaming != null) put("camera_error", cameraError?.take(120))
        faceWake?.let { put("face_wake", it.take(64)) }
        lightLux?.let { put("light_lux", Math.round(it.coerceIn(0.0, 100_000.0) * 10) / 10.0) }
        glassBrightness?.let { put("glass_brightness", it.coerceIn(0, 100)) }
        proximity?.let { put("proximity", it) }
        mediaVolume?.let { put("media_volume", it.coerceIn(0, 100)) }
        callVolume?.let { put("call_volume", it.coerceIn(0, 100)) }
        intercom?.let { put("intercom", it) }
        intercomCamera?.let { put("intercom_camera", it) }
        motion?.let { put("motion", it) }
        motionSource?.let { put("motion_source", it) }
        presence?.let { put("presence", it.toJson()) }
        if (presence == null) presencePaused?.let { put("presence_paused", it.take(32)) }
        voice?.let { put("voice", it.toJson()) }
        speaker?.let { put("speaker", it.toJson()) }
        bluetoothProxy?.let { put("bluetooth_proxy", it.take(32)) }
        crashes?.let { put("crashes", it.coerceAtLeast(0)) }
        lastCrash?.takeIf { it.isNotBlank() }?.let { put("last_crash", CrashText.trim(it)) }
        distribution?.let { put("distribution", it) }
        vitals?.putInto(this)
        restarts?.let { counts ->
            val known = RestartKind.ALL.mapNotNull { k -> counts[k]?.takeIf { it > 0 }?.let { k to it } }
            if (known.isNotEmpty()) put("restarts", buildJsonObject { known.forEach { (k, n) -> put(k, n) } })
        }
        lastRestart?.takeIf { it.kind in RestartKind.ALL && it.at > 0 }?.let { put("last_restart", it.toJson()) }
    }

    companion object {
        /** BatteryManager.BATTERY_HEALTH_* as words (the constants are stable ints). */
        fun healthName(code: Int): String = when (code) {
            2 -> "good"; 3 -> "overheat"; 4 -> "dead"; 5 -> "over_voltage"
            6 -> "unspecified_failure"; 7 -> "cold"; else -> "unknown"
        }

        /** EXTRA_LEVEL / EXTRA_SCALE as a percent; null when the sticky broadcast had none. */
        fun percent(level: Int, scale: Int): Int? = if (level < 0 || scale <= 0) null else (level * 100 / scale)

        /** BatteryManager.BATTERY_STATUS_*: charging (2) or full (5) is charging; null when unknown (1 or none). */
        fun charging(status: Int): Boolean? = when (status) {
            2, 5 -> true; 3, 4 -> false; else -> null
        }
    }
}

/**
 * Movement from the accelerometer: a jolt is a change in the acceleration vector of
 * more than [threshold] m/s² between samples (gravity cancels out; a tablet on the
 * wall reads a steady vector until somebody touches or bumps it). [cooldownMs]
 * keeps one bump from being a burst of wake events.
 */
class MovementDetector(private val threshold: Float = 1.5f, private val cooldownMs: Long = 3_000) {
    private var last: FloatArray? = null
    private var lastFired = Long.MIN_VALUE / 2

    fun sample(x: Float, y: Float, z: Float, atMs: Long): Boolean {
        val prev = last
        last = floatArrayOf(x, y, z)
        if (prev == null) return false
        val dx = x - prev[0]; val dy = y - prev[1]; val dz = z - prev[2]
        val delta = kotlin.math.sqrt(dx * dx + dy * dy + dz * dz)
        if (delta < threshold || atMs - lastFired < cooldownMs) return false
        lastFired = atMs
        return true
    }
}

/**
 * Proximity for the server (binary_sensor.<tablet>_proximity): a reading is said once it
 * has held for [holdMs], so a sensor that flickers at its threshold is one change and
 * not twenty posts. The first reading is said at once; one that goes back to what was
 * last said before it has held is never said at all.
 */
class NearDebounce(private val holdMs: Long = 500) {
    /** What the server was last told; null until the first reading (and after [reset]). */
    var said: Boolean? = null; private set
    private var pending: Boolean? = null
    private var pendingSince = 0L

    /** A reading at [atMs]. The value to say now, or null: nothing new, or wait for [settle]. */
    fun sample(near: Boolean, atMs: Long): Boolean? {
        if (said == null) {
            said = near
            pending = null
            return near
        }
        if (near == said) {
            pending = null
            return null
        }
        if (pending != near) {
            pending = near
            pendingSince = atMs
        }
        return null
    }

    /** How long until the waiting reading has held; null with none waiting. */
    fun dueIn(atMs: Long): Long? = pending?.let { (pendingSince + holdMs - atMs).coerceAtLeast(0) }

    /** The waiting reading, now that it has held: the value to say, or null when it is not time. */
    fun settle(atMs: Long): Boolean? {
        val held = pending ?: return null
        if (atMs - pendingSince < holdMs) return null
        pending = null
        said = held
        return held
    }

    /** The sensor is not read any more: the next reading is a first one. */
    fun reset() {
        said = null
        pending = null
    }
}

/** Proximity: a wake on the far→near edge only, so a hand held over the sensor is one event. */
class ProximityEdge(private val cooldownMs: Long = 3_000) {
    /** Something is close now, as of the last sample (binary_sensor.<tablet>_proximity). */
    var near = false; private set
    private var lastFired = Long.MIN_VALUE / 2

    fun sample(distance: Float, maxRange: Float, atMs: Long): Boolean {
        val nowNear = distance < maxRange && distance < 5f
        val edge = nowNear && !near
        near = nowNear
        if (!edge || atMs - lastFired < cooldownMs) return false
        lastFired = atMs
        return true
    }
}
