package app.homeframe.tablet

import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import java.util.concurrent.atomic.AtomicBoolean

/** What the kiosk activity can do, for the service. All calls on the main thread. */
interface KioskHost {
    fun blackout(on: Boolean)
    /** The server's level; with [rampMs] the glass walks to it over that long. */
    fun setBrightness(percent: Int, rampMs: Int = 0)
    fun navigate(url: String)
    fun reload()
    fun goHome()
    /** A JPEG of the window, or null. */
    fun capture(done: (ByteArray?) -> Unit)
    fun tap(x: Double, y: Double)
    /** Whether the page has drawn a frame since the last probe. */
    fun probePainting(done: (Boolean) -> Unit)
    /** No page to check: the offline face is up, or the WebView waits to be made again. */
    fun pageDown(): Boolean
    /** A page that stopped drawing ([FrozenPage]): load it again, or with [recreate] end its renderer. */
    fun recoverFrozen(recreate: Boolean)
    /** `window.__homeframeAlarmRinging` as evaluateJavascript returns it (JSON), or null ([AlarmPolicy.pageRinging]). */
    fun alarmRinging(done: (String?) -> Unit)
    /** `window.__homeframeAlarmSnoozed` as evaluateJavascript returns it, or null ([AlarmPolicy.pageSnoozes]). */
    fun alarmSnoozes(done: (String?) -> Unit)
    /** Runs a script in the page (the voice satellite's `homeframe-voice` events); nothing without a page. */
    fun runScript(js: String)
    /**
     * Ask the person for the camera permission, for a call that shows the camera
     * ([CallCamera]); [done] hears whether the app has it now.
     */
    fun askCamera(done: (Boolean) -> Unit)
    /** The admin made this a room's screen or someone's own app (#90, [UsePolicy]). */
    fun useChanged(use: String)
}

/**
 * The process-wide state the service and the kiosk share: the screen bookkeeping, the
 * served config, the touch flag, and the kiosk while it exists. Actions from directives
 * and from local touches go through [perform], on the main thread.
 */
object Panel {
    val screen = ScreenController { Prefs.serverUrl }
    @Volatile var config = AgentConfig()
    /** A touch since the last report that reached the server. */
    val touched = AtomicBoolean(false)
    @Volatile var host: KioskHost? = null
    @Volatile var foreground = false
    /** Screenshots go out through the service, which owns the client. */
    @Volatile var onScreenshot: ((ByteArray) -> Unit)? = null
    /** The room's light and what auto brightness shows, as the kiosk last had them; for the report. */
    @Volatile var lightLux: Double? = null
    @Volatile var glassBrightness: Int? = null
    /** The proximity sensor reads near, as the kiosk last had it; null without one, or behind another app. */
    @Volatile var proximityNear: Boolean? = null
    /** [proximityNear] changed: the service tells the server at once (binary_sensor.<tablet>_proximity). */
    @Volatile var onProximity: ((Boolean) -> Unit)? = null
    /** The camera is too hot for anything ([CameraPolicy.hot], the service's): presence waits too. */
    @Volatile var cameraHot = false
    /** Presence would look but rests in the dark ([DarkPause]), as the kiosk last decided; for the report. */
    @Volatile var presencePaused = false

    private val main = Handler(Looper.getMainLooper())

    fun kioskUrl(): String = Urls.kiosk(Prefs.serverUrl, config.kioskPath, Prefs.panelToken)

    fun exitPin(): String? = config.exitPin ?: Prefs.exitPin.takeIf { it.isNotBlank() }

    /** A person touched the glass. */
    fun localTouch(ctx: Context) {
        touched.set(true)
        perform(ctx, screen.onTouch())
    }

    fun perform(ctx: Context, actions: List<Action>) {
        if (actions.isEmpty()) return
        val app = ctx.applicationContext
        main.post { actions.forEach { run(app, it) } }
    }

    private fun run(ctx: Context, a: Action) {
        val h = host
        when (a) {
            Action.PowerOn -> {
                wake(ctx)
                h?.blackout(false)
                h?.setBrightness(screen.brightness)
            }
            Action.PowerOff -> {
                h?.blackout(true)
                // A real off as device owner; otherwise the black window and zero
                // brightness are the off, and the screen times out as normal.
                Lockdown.lockNow(ctx)
            }
            is Action.SetBrightness -> if (screen.powered) h?.setBrightness(a.percent, a.rampMs)
            is Action.SetVolume -> when {
                a.levels != null -> MediaVolume.follow(ctx, a.levels, force = true)
                a.percent != null -> MediaVolume.set(ctx, a.percent)
            }
            is Action.Navigate -> h?.navigate(a.url)
            Action.Reload -> h?.reload()
            Action.Screenshot -> h?.capture { jpeg -> if (jpeg != null) onScreenshot?.invoke(jpeg) }
            is Action.Tap -> h?.tap(a.x, a.y)
            Action.Pong -> {}
        }
    }

    /**
     * An alarm rings on the page: the glass on and the kiosk in front, whatever the server
     * last asked, so the ring is seen on a sleeping tablet too (#86).
     */
    fun wakeForAlarm(ctx: Context) {
        val app = ctx.applicationContext
        perform(app, screen.onAlarm())
        main.post { wake(app) }
    }

    /** Light the screen and put the kiosk in front of it. */
    @Suppress("DEPRECATION") // SCREEN_BRIGHT_WAKE_LOCK: still the way to switch a display on from a service
    fun wake(ctx: Context) {
        val pm = ctx.getSystemService(PowerManager::class.java)
        if (pm != null && !pm.isInteractive) {
            pm.newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "homeframe:wake")
                .acquire(5_000)
        }
        if (!foreground) bringToFront(ctx)
    }

    fun bringToFront(ctx: Context) {
        // The kiosk is singleTask in the same task: bringing it forward would close the
        // native alarm screen above it while the alarm still rings.
        if (AlarmRinging.active) return
        runCatching {
            ctx.startActivity(
                Intent(ctx, KioskActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT),
            )
        }
    }
}
