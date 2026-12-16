package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.PixelFormat
import android.media.session.MediaController
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import androidx.compose.animation.*
import androidx.compose.animation.core.*
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.key.*
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.LifecycleRegistry
import androidx.lifecycle.setViewTreeLifecycleOwner
import androidx.savedstate.SavedStateRegistry
import androidx.savedstate.SavedStateRegistryController
import androidx.savedstate.SavedStateRegistryOwner
import androidx.savedstate.setViewTreeSavedStateRegistryOwner
import androidx.tv.material3.*
import kotlinx.coroutines.delay

/**
 * The chips this TV holds, and what the remote does to them. A chip's buttons run on the hub
 * (it runs the very service it sent for that chip, audited like the walls'); Back puts the chip
 * away here and tells the hub, which clears one of Home Assistant's alerts everywhere, as a
 * wall's Dismiss does. The key handling itself is ChipLogic (unit-tested).
 */
object Alerts {
    val list = kotlinx.coroutines.flow.MutableStateFlow<List<Alert>>(emptyList())
    /** Remedies on their way, by chip key ("Locking…"), and ones that didn't work. */
    val working = kotlinx.coroutines.flow.MutableStateFlow<Map<String, Working>>(emptyMap())
    /** A doorbell's quick reply on its way to the hub, by chip key: when it was sent. */
    val replying = kotlinx.coroutines.flow.MutableStateFlow<Map<String, Long>>(emptyMap())
    /** What was just said at the door, or why not, by chip key (gone after ChipLogic.SAID_MS). */
    val doorNotes = kotlinx.coroutines.flow.MutableStateFlow<Map<String, DoorNote>>(emptyMap())
    /** Chips put away here (Back) that the hub still has up: a re-send after a reconnect stays away. */
    private val putAway = mutableSetOf<String>()
    private val main = Handler(Looper.getMainLooper())

    fun fromCommand(d: Map<String, Any?>): Alert = ChipLogic.parse(d, access = Repo.bundle.value.access)

    fun show(ctx: Context, a: Alert) {
        if (!Repo.bundle.value.config.alerts) return
        if (!a.resend) putAway.remove(a.key)
        val before = list.value
        list.value = ChipLogic.merge(before, a, putAway)
        if (list.value === before) return
        working.value = working.value - a.key
        CameraPip.door.value = ChipLogic.pipDoor(CameraPip.door.value, a)
        if (a.until != Long.MAX_VALUE) main.postDelayed({ expire() }, a.until - System.currentTimeMillis() + 50)
        if (ChipLogic.popsCamera(a, MediaControl.playing(ctx) != null, Repo.homeVisible.value,
                Repo.bundle.value.config.camera_alert_mode)) {
            CameraPip.show(ctx, a.camera, a)    // the doorbell: the door over the film, and the chip
        }
        if (!Repo.homeVisible.value && !a.resend) AlertOverlay.offer(ctx, a)
        main.postDelayed({ AlertOverlay.refresh(ctx) }, OVERLAY_MS + 300)     // drop it from the overlay
    }

    /**
     * Gone from this TV: the hub cleared it, or it was acted on. The doorbell's camera up
     * picture-in-picture loses its replies with it, unless [keepPip] (Watch live opened it).
     */
    fun clear(ctx: Context, key: String, keepPip: Boolean = false) {
        putAway.remove(key)
        if (!keepPip) CameraPip.door.value = ChipLogic.pipForget(CameraPip.door.value, key)
        list.value = list.value.filter { it.key != key }
        working.value = working.value - key
        replying.value = replying.value - key
        doorNotes.value = doorNotes.value - key
        AlertOverlay.refresh(ctx)
    }

    /** Back (or OK on a chip with nothing else to do): away here, and the hub is told. */
    fun dismiss(ctx: Context, a: Alert) {
        clear(ctx, a.key)
        putAway += a.key
        HubService.instance?.hub?.send(ChipLogic.dismissMessage(a.key))
    }

    private fun expire() {
        val now = System.currentTimeMillis()
        list.value = list.value.filter { it.until > now }
        AlertOverlay.refresh(Repo.appContext)
    }

    /**
     * Press a chip's button: the hub runs it (only the hub's own offer for this chip). With no hub
     * to ask (it is down), straight to Home Assistant as before. A remedy keeps the chip up until
     * the alert clears; anything else (a reminder's Done) is finished here.
     */
    fun run(ctx: Context, a: Alert, index: Int) {
        val act = a.actions.getOrNull(index) ?: return
        val viaHub = HubService.instance?.hub?.send(ChipLogic.actionMessage(a.key, index, act.service)) == true
        if (!viaHub) HubService.instance?.ha?.callService(act.service, ChipLogic.callData(act, Prefs.room))
        if (!act.resolves) { clear(ctx, a.key); return }
        val words = chipWords(ctx)
        val w = Working(ChipLogic.workingLabel(act, words), System.currentTimeMillis())
        working.value = working.value + (a.key to w)
        main.postDelayed({
            // still up and still the same attempt: it didn't work (a jammed lock, HA away)
            if (working.value[a.key] == w && list.value.any { it.key == a.key })
                working.value = working.value + (a.key to w.copy(error = ChipLogic.failed(act, "", words)))
        }, ChipLogic.WORKING_MS)
    }

    /** The hub's answer to a button (alert_result). */
    fun onResult(key: String, ok: Boolean, error: String, index: Int?) {
        if (ok) return
        val act = list.value.firstOrNull { it.key == key }?.actions?.getOrNull(index ?: 0)
        if (list.value.none { it.key == key }) return
        working.value = working.value + (key to Working("", System.currentTimeMillis(),
            ChipLogic.failed(act, error, chipWords(Repo.appContext))))
    }

    /**
     * A doorbell's quick reply (#261): the hub says it at the door's speaker, and tells every
     * screen still showing the ring what was said (onSaid). The chip stays up as it is.
     */
    fun reply(a: Alert, index: Int) {
        val now = System.currentTimeMillis()
        if (!ChipLogic.mayReply(replying.value[a.key], now)) return
        if (HubService.instance?.hub?.send(ChipLogic.replyMessage(a.key, index)) != true) {
            note(a.key, DoorNote(code = "failed")); return
        }
        replying.value = replying.value + (a.key to now)
        main.postDelayed({
            // still the same attempt: the hub never answered
            if (replying.value[a.key] == now) { replying.value = replying.value - a.key; note(a.key, DoorNote(code = "failed")) }
        }, ChipLogic.REPLY_WAIT_MS)
    }

    /** The hub's answer to a quick reply (door_reply_result). */
    fun onReply(key: String, ok: Boolean, code: String) {
        replying.value = replying.value - key
        if (!ok) note(key, DoorNote(code = code.ifEmpty { "failed" }))
    }

    /** Somebody said a quick reply at the door, here or on another screen (door_said). */
    fun onSaid(key: String, text: String) {
        if (text.isNotEmpty()) note(key, DoorNote(said = text))
    }

    private fun note(key: String, n: DoorNote) {
        if (list.value.none { it.key == key } && CameraPip.door.value?.key != key) return
        doorNotes.value = doorNotes.value + (key to n)
        main.postDelayed({ if (doorNotes.value[key] === n) doorNotes.value = doorNotes.value - key }, ChipLogic.SAID_MS)
    }

    /**
     * Open a camera chip: full screen with sound, or picture-in-picture over what's playing,
     * with the doorbell's quick replies when [door] has them.
     */
    fun openCamera(ctx: Context, camera: String, door: Alert? = null) {
        val playing = MediaControl.playing(ctx)
        if (playing != null && !Repo.homeVisible.value && Repo.bundle.value.config.camera_alert_mode == "pip") {
            CameraPip.show(ctx, camera, door)
            return
        }
        playing?.transportControls?.pause()
        ctx.startActivity(Intent(ctx, CamerasActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            .putExtra("camera", camera).putExtra("resume", playing?.packageName))
    }

    /** Over other apps a chip shows briefly (alarms stay while ringing); the home screen keeps them all. */
    const val OVERLAY_MS = 12_000L
    fun onOverlay(a: Alert, now: Long) = a.kind == "alarm" || now - a.shownAt < OVERLAY_MS

    fun glyph(kind: String) = when (kind) {
        "camera" -> "◉"; "package" -> "▣"; "laundry" -> "◎"; "timer" -> "◷"; "reminder" -> "✓"
        "alarm" -> "⏰"; "weather" -> "⚠"; "resume" -> "▶"; "dogs" -> "🐾"; "car" -> "⚡"; "music" -> "♪"
        "lock" -> "🔓"; "garage" -> "⌂"; "door" -> "▯"; "window" -> "◫"; "smoke" -> "⚠"; "leak" -> "💧"
        "cover" -> "▤"; "power" -> "◑"; else -> "●"
    }
}

/** Other apps' media sessions (needs the MediaWatch listener enabled at install); never our own (OwnSession). */
object MediaControl {
    fun sessions(ctx: Context): List<MediaController> = runCatching {
        (ctx.getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager)
            .getActiveSessions(ComponentName(ctx, MediaWatch::class.java)).filter { it.packageName != ctx.packageName }
    }.getOrDefault(emptyList())

    fun playing(ctx: Context) = sessions(ctx).firstOrNull { it.playbackState?.state == PlaybackState.STATE_PLAYING }

    fun resume(ctx: Context, pkg: String?) {
        if (pkg.isNullOrEmpty()) return
        sessions(ctx).firstOrNull { it.packageName == pkg }?.transportControls?.play()
    }
}

/** A chip's own words in the app's language (Android 12 and older: [AppLanguage.wrap]). */
fun chipWords(ctx: Context): ChipWords = AppLanguage.wrap(ctx).let { c ->
    ChipWords(watchLive = c.getString(R.string.chip_watch_live), continuePlex = c.getString(R.string.chip_continue),
        ok = c.getString(R.string.chip_ok), hintDismiss = c.getString(R.string.chip_hint_dismiss),
        hintPress = c.getString(R.string.chip_hint_press), working = c.getString(R.string.chip_working),
        failed = c.getString(R.string.chip_failed), failedWhy = c.getString(R.string.chip_failed_why),
        that = c.getString(R.string.chip_that), someoneAt = c.getString(R.string.door_someone),
        test = c.getString(R.string.door_test), doorbell = c.getString(R.string.door_kind),
        lang = c.resources.configuration.locales[0].language, rtl = Lang.rtl(c.resources.configuration.locales[0]))
}

/** The same, for a composition: its own context is already in the app's language. */
@Composable
fun chipWords(): ChipWords {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val config = androidx.compose.ui.platform.LocalConfiguration.current
    return remember(config) { chipWords(ctx) }
}

/**
 * The chip itself: icon, title, message, camera snapshot, and its buttons. The first button
 * (the remedy: Lock, Close; or Watch live, Continue, a reminder's Done) is under OK; the rest
 * are a D-pad press away; Back puts the chip away. [overlay]: over another app, where keys
 * that aren't for the chip (play/pause, ...) hand the remote back to that app.
 */
@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
@Composable
fun AlertChip(a: Alert, look: Look, modifier: Modifier = Modifier, focusRequester: FocusRequester? = null,
              overlay: Boolean = false, glance: Boolean = false) {
    val ctx = Repo.appContext
    var focused by remember { mutableStateOf(false) }
    val cfg = Repo.bundle.collectAsState().value.config
    val w = Alerts.working.collectAsState().value[a.key]
    val accent = when (a.kind) { "alarm", "weather", "smoke", "leak" -> look.alarm; else -> look.accent }
    val words = chipWords()
    val buttons = ChipLogic.buttons(a, words)
    val shape = RoundedCornerShape(18.dp)
    val rtl = isRtl()
    // A camera's alert shows what it sees, when there is a Frigate connection to ask;
    // without one it is drawn like any other alert, by its glyph.
    val snapshot = if (a.camera.isNotEmpty()) CameraUrls.snapshot(cfg.camera_snapshot_base, a.camera, 360) else null
    Column(
        modifier.width(if (snapshot != null) 560.dp else 480.dp)
            .onFocusChanged { focused = it.hasFocus }
            // Right off a chip's last button stays put: it went up to whatever sat right of it
            // higher on the screen (music mode's chip), not to anything to the right (Left, mirrored)
            .focusProperties { exit = { d -> if (Rtl.asLtr(d, rtl) == androidx.compose.ui.focus.FocusDirection.Right) FocusRequester.Cancel else FocusRequester.Default } }
            .focusGroup()
            .onPreviewKeyEvent { e ->
                when (ChipLogic.route(e.nativeKeyEvent.keyCode)) {
                    // Down puts it away; its Up is swallowed too, so it can't reach the screen
                    // underneath (Back there would close the player or leave the home screen's page).
                    ChipLogic.Route.DISMISS -> {
                        if (e.type == KeyEventType.KeyDown && e.nativeKeyEvent.repeatCount == 0) Alerts.dismiss(ctx, a)
                        true
                    }
                    ChipLogic.Route.RELEASE -> {
                        if (overlay && e.type == KeyEventType.KeyDown) AlertOverlay.release(ctx)
                        false
                    }
                    else -> false
                }
            }
            .graphicsLayer { val s = if (focused) 1.03f else 1f; scaleX = s; scaleY = s }
            .clip(shape).background(if (focused) look.chipFocused else look.chip)
            .border(if (focused) BorderStroke(look.ring(2.dp), accent) else BorderStroke(1.dp, look.ink.copy(alpha = .1f)), shape)
            .padding(16.dp),
    ) {
        if (snapshot != null) {
            // big enough to actually see who it is; refreshes a few times a second
            Snapshot(snapshot, Modifier.fillMaxWidth().aspectRatio(16f / 9f).clip(RoundedCornerShape(12.dp)))
            Spacer(Modifier.height(12.dp))
        }
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (snapshot == null) {
                Box(Modifier.size(52.dp).clip(RoundedCornerShape(50)).background(accent.copy(alpha = .2f)), contentAlignment = Alignment.Center) {
                    T(Alerts.glyph(a.kind), 26, accent)
                }
            }
            Spacer(Modifier.width(16.dp))
            Column(Modifier.weight(1f)) {
                val title = ChipLogic.title(a, words)
                val message = ChipLogic.message(a, words)
                T(title, 22, look.ink, FontWeight.Medium, maxLines = 2)
                if (message.isNotEmpty() && message != title) T(message, 17, look.ink.copy(alpha = .7f), maxLines = 2)
                // [glance]: shown over another Homeframe screen, which keeps the remote: no "OK / Back"
                // hint for keys that act on that screen; it is on Home to act on
                T(if (glance && w?.error.isNullOrEmpty()) stringResource(R.string.chip_on_home) else ChipLogic.hint(a, w, words), 14,
                    if (w?.error?.isNotEmpty() == true) look.attention else look.ink.copy(alpha = if (focused) .75f else .45f),
                    modifier = Modifier.padding(top = 4.dp))
            }
        }
        if (!glance) Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            buttons.forEachIndexed { i, b ->
                val label = if (w != null && w.error.isEmpty() && b.does == ChipButton.Does.ACTION && b.index == 0) w.label else b.label
                HeroButton(label, look, primary = i == 0,
                    modifier = if (i == 0 && focusRequester != null) Modifier.focusRequester(focusRequester) else Modifier) {
                    when (b.does) {
                        ChipButton.Does.ACTION -> Alerts.run(ctx, a, b.index)
                        ChipButton.Does.CAMERA -> { Alerts.clear(ctx, a.key, keepPip = true); Alerts.openCamera(ctx, a.camera, a) }
                        ChipButton.Does.PLEX -> { Alerts.clear(ctx, a.key); a.plex?.let { ResumePrompt.open(ctx, it) } }
                        ChipButton.Does.DISMISS -> Alerts.dismiss(ctx, a)
                        ChipButton.Does.REPLY -> Alerts.reply(a, b.index)
                    }
                }
            }
        }
        // The doorbell's quick replies (#261), for a door with a speaker: under the chip's own
        // buttons, so the one under OK is still the first. Nothing here without replies.
        val replies = if (glance) emptyList() else ChipLogic.replyRows(a)
        if (replies.isNotEmpty()) {
            T(stringResource(R.string.door_reply_label), 14, look.ink.copy(alpha = .55f), modifier = Modifier.padding(top = 14.dp))
            replies.forEach { row ->
                Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    row.forEach { b ->
                        HeroButton(b.label, look, Modifier.weight(1f, fill = false), maxLines = 1) { Alerts.reply(a, b.index) }
                    }
                }
            }
        }
        val note = Alerts.doorNotes.collectAsState().value[a.key]
        if (note != null && !glance) {
            val failed = note.said.isEmpty()
            T(when {
                !failed -> stringResource(R.string.door_said, note.said)
                note.code == "too_soon" -> stringResource(R.string.door_reply_wait)
                note.code == "not_ringing" -> stringResource(R.string.door_reply_over)
                else -> stringResource(R.string.door_reply_failed)
            }, 15, if (failed) look.attention else look.ink.copy(alpha = .8f), maxLines = 2,
                modifier = Modifier.padding(top = 10.dp).semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite })
        }
    }
}

/** Chips stacked top right; the newest on top: the overlay over other apps. */
@Composable
fun AlertStack(look: Look, modifier: Modifier = Modifier, grabFocus: Boolean = false, fresh: Boolean = false,
               glance: Boolean = false) {
    Column(modifier, horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(12.dp)) {
        AlertChipItems(look, grabFocus = grabFocus, fresh = fresh, glance = glance)
    }
}

/**
 * The chips, newest first, as siblings in the caller's layout (the overlay's column, or the home
 * screen's right column, which keeps the ones that fit: FitColumn), with the effects that hand
 * the newest one the remote.
 */
@Composable
fun AlertChipItems(look: Look, grabFocus: Boolean = false, fresh: Boolean = false, home: Boolean = false,
                   glance: Boolean = false) {
    val all by Alerts.list.collectAsState()
    // the overlay's chips age out by the second; Home's list does not need a clock (a 1 s tick here
    // re-laid out Home's right column and redrew the screen once a second, 2026-11-27 atrace)
    val alerts = if (fresh) { val now = rememberTick(1000); all.filter { Alerts.onOverlay(it, now) } } else all
    val first = remember { FocusRequester() }
    // the overlay window takes the remote later than it appears when somebody was mid-press
    val remote by AlertOverlay.hasRemote.collectAsState()
    val fromEnd = if (isRtl()) -1 else 1     // in from the screen's edge: the left, when mirrored
    alerts.reversed().forEachIndexed { i, a ->
        key(a.key) {
            var shown by remember { mutableStateOf(false) }
            LaunchedEffect(Unit) { shown = true }
            // with the device's animations off (ReduceMotion) a chip only appears: no slide
            AnimatedVisibility(shown, enter = if (ReduceMotion.on) fadeIn(tween(ReduceMotion.fade(300)))
                else slideInHorizontally(tween(350, easing = FastOutSlowInEasing)) { fromEnd * it / 2 } + fadeIn(tween(300))) {
                AlertChip(a, look, focusRequester = if (i == 0) first else null, overlay = fresh, glance = glance)
            }
        }
    }
    // the primary button of the newest chip, so OK does the obvious thing
    LaunchedEffect(alerts.size, alerts.lastOrNull()?.key, grabFocus, remote) {
        if (grabFocus && remote && alerts.isNotEmpty() && alerts.last().kind != "music") { delay(400); runCatching { first.requestFocus() } }
    }
    // On the home screen too: a chip that has just arrived (not one re-sent after a reconnect)
    // takes the remote once it has been still, as over other apps. Without this, OK on home
    // opened whichever app tile had focus (office TV, 2026-10-31). When that chip goes, focus
    // goes back to the tile it came from.
    if (home) {
        var grabbed by remember { mutableStateOf<String?>(null) }
        val newest = alerts.lastOrNull()
        LaunchedEffect(newest?.key) {
            val a = newest ?: return@LaunchedEffect
            if (a.resend || !Alerts.onOverlay(a, System.currentTimeMillis())) {
                android.util.Log.i("HomeframeChip", "home: ${a.key} not taking the remote (resend=${a.resend})")
                return@LaunchedEffect
            }
            delay(400) // let the chip's button be laid out and attached
            val until = System.currentTimeMillis() + 15_000
            while (System.currentTimeMillis() < until) {
                val lastKey = maxOf(HomeFocus.lastKeyAt, AlertOverlay.lastRemoteKeyAt)
                // Another screen covers Home (music mode, Settings…): Home's chips must not take the
                // highlight. Asking for it there bounced it into the covering screen's first control,
                // wherever the remote was (a music mode Right walk ended on "Rooms & volume", 2026-11-27)
                if (HomeFocus.covered) {
                    android.util.Log.i("HomeframeChip", "home: ${a.key} not taking the remote (Home is covered)")
                    return@LaunchedEffect
                }
                if (ChipLogic.mayTakeRemote(a.kind, System.currentTimeMillis(), lastKey)) {
                    val took = runCatching { first.requestFocus() }
                    android.util.Log.i("HomeframeChip", "home: ${a.key} takes the remote: ${took.exceptionOrNull() ?: "ok"}")
                    if (took.isSuccess) grabbed = a.key
                    return@LaunchedEffect
                }
                delay(250)
            }
            android.util.Log.i("HomeframeChip", "home: ${a.key} remote never still; left it alone")
        }
        LaunchedEffect(alerts.map { it.key }) {
            val g = grabbed ?: return@LaunchedEffect
            if (alerts.none { it.key == g }) {
                grabbed = null
                if (!HomeFocus.covered && !HomeFocus.restore()) HomeFocus.firstKey?.let { HomeFocus.settle(it) }
            }
        }
    }
}

/** Compose inside an overlay window needs its own lifecycle + saved-state owners. */
class OverlayOwner : SavedStateRegistryOwner {
    private val registry = LifecycleRegistry(this)
    private val saved = SavedStateRegistryController.create(this)
    override val lifecycle: Lifecycle get() = registry
    override val savedStateRegistry: SavedStateRegistry get() = saved.savedStateRegistry
    init { saved.performAttach(); saved.performRestore(null); registry.currentState = Lifecycle.State.RESUMED }
    fun destroy() { registry.currentState = Lifecycle.State.DESTROYED }
}

// in the app's language as it is now (AppLanguage.wrap): before Android 13 the service that makes it
// keeps the language it started with
internal fun overlayView(ctx: Context, owner: OverlayOwner, content: @Composable () -> Unit) = ComposeView(AppLanguage.wrap(ctx)).apply {
    setViewTreeLifecycleOwner(owner as LifecycleOwner)
    setViewTreeSavedStateRegistryOwner(owner)
    // over another app: the media look (white on dark), the theme's accent, face and card
    setContent {
        val b = Repo.bundle.collectAsState().value
        androidx.compose.runtime.CompositionLocalProvider(LocalLook provides rememberLook(b.config, b.world).media) {
            DesignCanvas { MaterialTheme(colorScheme = darkColorScheme()) { content() } }
        }
    }
}

/**
 * Chips over other apps. A new chip takes the remote for 15 seconds (OK acts, Back dismisses,
 * the D-pad reaches its other buttons); after that, or at the first key meant for the app
 * underneath (play/pause, ...), the window stops taking keys and the app gets them back. It
 * waits for a still remote first: a chip arriving mid-seek doesn't eat the next press. A
 * volume chip never takes it.
 */
object AlertOverlay {
    private val main = Handler(Looper.getMainLooper())
    private var view: ComposeView? = null
    private var owner: OverlayOwner? = null
    private var lp: WindowManager.LayoutParams? = null
    /** Whether the chips have the remote now. */
    val hasRemote = kotlinx.coroutines.flow.MutableStateFlow(false)
    /** The last key pressed in any app (KeyService sees them all). */
    @Volatile var lastRemoteKeyAt = 0L

    fun refresh(ctx: Context) = main.post {
        val wm = ctx.getSystemService(WindowManager::class.java)
        val now = System.currentTimeMillis()
        val want = Alerts.list.value.any { Alerts.onOverlay(it, now) } && !Repo.homeVisible.value && Settings.canDrawOverlays(ctx)
        if (!want) { remove(wm); return@post }
        if (view == null) {
            val o = OverlayOwner(); owner = o
            val v = overlayView(ctx, o) {
                val look = LocalLook.current
                // room around the chips so the highlighted one's zoom isn't clipped by the window edge
                Box(Modifier.padding(top = SAFE_Y - 16.dp, end = SAFE_X - 16.dp).padding(16.dp)) { AlertStack(look, grabFocus = true, fresh = true) }
            }
            // added without the remote; offer() hands it over when the remote is still
            val params = WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE,
                PixelFormat.TRANSLUCENT).apply { gravity = windowGravity(ctx, Gravity.TOP or Gravity.END) }
            runCatching { wm.addView(v, params); view = v; lp = params }
        }
    }

    /** A new chip: on screen, and the remote once nobody is mid-press (until its overlay time is up). */
    fun offer(ctx: Context, a: Alert) {
        refresh(ctx)
        main.removeCallbacksAndMessages(TOKEN)
        tryTake(ctx, a)
    }

    private fun tryTake(ctx: Context, a: Alert) {
        val now = System.currentTimeMillis()
        if (a.kind == "music" || !Alerts.onOverlay(a, now) || Alerts.list.value.none { it.key == a.key }) return
        if (!ChipLogic.mayTakeRemote(a.kind, now, lastRemoteKeyAt)) {
            main.postAtTime({ tryTake(ctx, a) }, TOKEN, android.os.SystemClock.uptimeMillis() + 300)
            return
        }
        main.post {
            setFocusable(ctx.getSystemService(WindowManager::class.java), true)
            main.postAtTime({ release(ctx) }, TOKEN, android.os.SystemClock.uptimeMillis() + 15_000)
        }
    }

    /** Back to the app underneath (the chips stay visible until they expire). */
    fun release(ctx: Context) = main.post {
        main.removeCallbacksAndMessages(TOKEN)
        setFocusable(ctx.getSystemService(WindowManager::class.java), false)
    }

    private val TOKEN = Any()

    private fun setFocusable(wm: WindowManager, on: Boolean) {
        val v = view ?: return; val p = lp ?: return
        p.flags = if (on) p.flags and WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE.inv() else p.flags or WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
        runCatching { wm.updateViewLayout(v, p) }
        hasRemote.value = on
    }

    private fun remove(wm: WindowManager) {
        view?.let { runCatching { wm.removeView(it) } }
        owner?.destroy(); view = null; owner = null; lp = null
        hasRemote.value = false
        main.removeCallbacksAndMessages(TOKEN)
    }
}

/**
 * A camera big over whatever is playing (the show keeps going underneath). Back or OK closes.
 * The doorbell's (#240): its quick replies along the bottom, while its chip still has them
 * (the hub takes them back when the ring is over); Down from the picture reaches them.
 */
object CameraPip {
    private val main = Handler(Looper.getMainLooper())
    private var view: ComposeView? = null
    private var owner: OverlayOwner? = null
    /** The doorbell ring this picture is of, while it offers quick replies (ChipLogic.pipDoor). */
    val door = kotlinx.coroutines.flow.MutableStateFlow<Alert?>(null)

    fun show(ctx: Context, camera: String, ring: Alert? = null) = main.post {
        val wm = ctx.getSystemService(WindowManager::class.java)
        close(ctx)
        door.value = ring?.takeIf { it.replies.isNotEmpty() && it.camera == camera }
        val o = OverlayOwner(); owner = o
        val v = overlayView(ctx, o) {
            val cfg = Repo.bundle.collectAsState().value.config
            val focus = remember { FocusRequester() }
            val firstReply = remember { FocusRequester() }
            val held = door.collectAsState().value
            val rows = if (held != null) ChipLogic.replyRows(held) else emptyList()
            var pictureFocused by remember { mutableStateOf(false) }
            Box(Modifier.fillMaxSize().clip(RoundedCornerShape(20.dp)).background(Color.Black)
                .border(2.dp, Color.White.copy(alpha = .25f), RoundedCornerShape(20.dp))
                .onKeyEvent { e ->
                    val k = e.key
                    when {
                        // Back from anywhere in it; OK only on the picture (on a reply, OK says it)
                        k == Key.Back || k == Key.Escape || (pictureFocused && (k == Key.DirectionCenter || k == Key.Enter)) -> {
                            if (e.type == KeyEventType.KeyUp) close(ctx); true
                        }
                        pictureFocused && k == Key.DirectionDown && rows.isNotEmpty() -> {
                            if (e.type == KeyEventType.KeyDown) runCatching { firstReply.requestFocus() }; true
                        }
                        else -> false
                    }
                }) {
                Box(Modifier.fillMaxSize().focusRequester(focus).onFocusChanged { pictureFocused = it.isFocused }
                    .spokenTarget(camName(camera)).focusable()) {
                    key(camera) {
                        var suffix by remember { mutableStateOf("_tv") }
                        val stream = CameraUrls.stream(cfg.camera_stream_base, camera, suffix)
                        if (stream == null) CameraMessage(noCameraConnection(), Modifier.fillMaxSize())
                        else CameraStream(stream, Modifier.fillMaxSize(), audio = true, fit = true,
                            still = CameraUrls.snapshot(cfg.camera_snapshot_base, camera, 720), onFail = { if (suffix == "_tv") suffix = "_main" })
                    }
                }
                Row(Modifier.padding(20.dp), verticalAlignment = Alignment.CenterVertically) {
                    T(camName(camera), 26, Color.White, FontWeight.Medium,
                        Modifier.clip(RoundedCornerShape(50)).background(Color.Black.copy(alpha = .55f)).padding(16.dp, 6.dp))
                }
                if (held != null && rows.isNotEmpty()) {
                    // above the hint, which keeps its corner
                    PipReplies(held, rows, firstReply, focus, Modifier.align(Alignment.BottomStart)
                        .padding(start = 20.dp, end = 20.dp, bottom = 64.dp))
                }
                T(stringResource(if (rows.isNotEmpty()) R.string.door_pip_hint else R.string.hint_ok_back_close), 16,
                    Color.White.copy(alpha = .7f), modifier = Modifier.align(Alignment.BottomEnd).padding(20.dp)
                    .clip(RoundedCornerShape(50)).background(Color.Black.copy(alpha = .55f)).padding(14.dp, 5.dp))
            }
            LaunchedEffect(Unit) { delay(100); runCatching { focus.requestFocus() } }
            // the ring is over (or the chip put away): the replies go, and the remote is back on the picture
            LaunchedEffect(rows.isEmpty()) { if (rows.isEmpty()) runCatching { focus.requestFocus() } }
        }
        val d = maxOf(ctx.resources.displayMetrics.widthPixels, ctx.resources.displayMetrics.heightPixels) / 1920f
        // explicit size: a WRAP_CONTENT overlay came out narrower than the 1280x720 design
        val params = WindowManager.LayoutParams((1280 * d).toInt(), (720 * d).toInt(),
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, 0, PixelFormat.TRANSLUCENT).apply {
            gravity = windowGravity(ctx, Gravity.TOP or Gravity.END)
            x = (SAFE_X.value * d).toInt(); y = (SAFE_Y.value * d).toInt()
        }
        runCatching { wm.addView(v, params); view = v }
        main.postDelayed({ close(ctx) }, 3 * 60_000)    // don't leave it up forever
    }

    fun close(ctx: Context) {
        val wm = ctx.getSystemService(WindowManager::class.java)
        view?.let { runCatching { wm.removeView(it) } }
        owner?.destroy(); view = null; owner = null
        door.value = null
    }
}

/**
 * The doorbell's quick replies on its picture-in-picture camera: "Say at the door", then rows of
 * two, and under them what was just said (or why not), as on the chip. Up from the first row is
 * the picture again.
 */
@Composable
private fun PipReplies(ring: Alert, rows: List<List<ChipButton>>, first: FocusRequester, picture: FocusRequester,
                       modifier: Modifier = Modifier) {
    val look = LocalLook.current
    val note = Alerts.doorNotes.collectAsState().value[ring.key]
    Column(modifier.widthIn(max = 760.dp).clip(RoundedCornerShape(18.dp)).background(Color.Black.copy(alpha = .62f))
        .padding(16.dp, 12.dp).focusGroup()) {
        T(stringResource(R.string.door_reply_label), 15, Color.White.copy(alpha = .75f))
        rows.forEachIndexed { r, row ->
            Row(Modifier.padding(top = 8.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                row.forEachIndexed { i, b ->
                    var m: Modifier = Modifier.weight(1f, fill = false)
                    if (r == 0) m = m.focusProperties { up = picture }
                    if (r == 0 && i == 0) m = m.focusRequester(first)
                    HeroButton(b.label, look, m, maxLines = 1) { Alerts.reply(ring, b.index) }
                }
            }
        }
        if (note != null) {
            val failed = note.said.isEmpty()
            T(when {
                !failed -> stringResource(R.string.door_said, note.said)
                note.code == "too_soon" -> stringResource(R.string.door_reply_wait)
                note.code == "not_ringing" -> stringResource(R.string.door_reply_over)
                else -> stringResource(R.string.door_reply_failed)
            }, 15, if (failed) look.attention else Color.White.copy(alpha = .85f), maxLines = 2,
                modifier = Modifier.padding(top = 10.dp).semantics { liveRegion = androidx.compose.ui.semantics.LiveRegionMode.Polite })
        }
    }
}
