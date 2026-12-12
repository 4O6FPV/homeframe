package app.homeframe.tv

import androidx.compose.foundation.focusGroup
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.composed
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged

/**
 * Where focus was on the home screen, so Back from Weather / Settings / All apps / Search
 * lands on the tile you left from instead of the first app (2026-10-27 walkthrough).
 * Home on the remote still goes to the first app.
 */
object HomeFocus {
    private val reqs = HashMap<String, FocusRequester>()
    var last: String? = null
    /** Repo.homePressed value already handled: a newer one means Home was pressed. */
    var homeSeen = -1

    /** The first tile in the app row (what Home goes to); set by AppRow. */
    var firstKey: String? = null
    /** Set by HomeActivity on every D-pad key: focus that moves without one (the system placing
     *  it when the window gains input focus) isn't "where you were". */
    @Volatile var lastKeyAt = 0L
    /**
     * The Home screen's fixed stops, so a press goes to the row it points at rather than to
     * whatever the geometry finds nearest (2026-11-27 walk: Left from the right column landed
     * on the far tab row, Up from a poster skipped the tabs once the preview was up, the left
     * column's buttons were reachable only by a quick double press).
     */
    val quickReq = FocusRequester()
    val heroReq = FocusRequester()
    /** Set by Home while each is on screen (a requester that isn't attached must never be returned). */
    @Volatile var quickShown = false
    @Volatile var heroShown = false
    @Volatile var activeTab: String? = null

    /** The tab row's active tab (Up from the posters, Down from the preview). */
    fun tabTarget(): FocusRequester = activeTab?.let { req("tab:$it") } ?: FocusRequester.Default
    /** What is on the left above the tab row: the preview's buttons, else the room's buttons. */
    @OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
    fun leftTarget(stay: Boolean = true): FocusRequester = when {
        heroShown -> heroReq
        quickShown -> quickReq
        leftShown -> FocusRequester.Default
        // nothing to press on the left (the cards there are read-only): stay, rather than drop to
        // the app row far below (garage TV, Left on the weather went to All apps, 2026-11-27)
        else -> if (stay) FocusRequester.Cancel else FocusRequester.Default
    }
    /** Something else focusable on the left above the tab row (the panel layout's controls). */
    @Volatile var leftShown = false

    /** The tagged element that has the highlight now, whatever accept() says (null: none of them). */
    @Volatile var current: String? = null

    /** The element settle() is placing focus on right now. */
    @Volatile private var expected: String? = null

    /** Another screen is over Home (set by HomeRoot). A press that lands on Home's tiles in the
     *  moment before that screen takes the highlight (music mode opened by the server while the
     *  remote was in use) is not where you were: Back came home to the poster above the tile. */
    @Volatile var covered = false

    fun accept(key: String): Boolean = !covered && (key == expected || System.currentTimeMillis() - lastKeyAt < 1500)

    fun req(key: String) = reqs.getOrPut(key) { FocusRequester() }

    /**
     * Ask for focus and check it actually landed: right after a start or wake, something else
     * (the window taking input focus) can grab it afterwards. Retries for about 2 seconds.
     */
    suspend fun settle(key: String): Boolean {
        expected = key
        try {
            repeat(14) {
                runCatching { req(key).requestFocus() }
                kotlinx.coroutines.delay(150)
                if (current == key) return true
            }
            return false
        } finally { expected = null }
    }

    /** Focus the remembered element if it's on screen; false if it isn't (scrolled away, gone). */
    fun restore(): Boolean {
        val k = last ?: return false
        return runCatching { reqs[k]?.requestFocus() != null }.getOrDefault(false)
    }
}

/** Tag a home-screen element so focus can come back to it. */
fun Modifier.homeFocus(key: String): Modifier = composed {
    val r = remember(key) { HomeFocus.req(key) }
    focusRequester(r).onFocusChanged {
        if (it.isFocused) HomeFocus.current = key else if (HomeFocus.current == key) HomeFocus.current = null
        if (it.isFocused && HomeFocus.accept(key)) { if (HomeFocus.last != key) Sounds.tick(Repo.appContext); HomeFocus.last = key }
    }
}

/**
 * A horizontal row that keeps focus at its ends: Left on the first item / Right on the last
 * does nothing, instead of jumping to whatever is nearest that way (the gear, a chip). On a
 * right-to-left screen the row is mirrored and so are its ends ([Rtl.asLtr]).
 * [up] / [down], when given, say where leaving the row that way goes (a row's own next stop,
 * not whatever happens to be nearest above it); null or [FocusRequester.Default] = nearest.
 * [right] = false lets Right off the last item (Left, mirrored) go to the nearest thing that way.
 */
@OptIn(ExperimentalComposeUiApi::class)
fun Modifier.rowEdges(up: (() -> FocusRequester)? = null, down: (() -> FocusRequester)? = null, right: Boolean = true,
                      enter: (() -> FocusRequester)? = null): Modifier = composed {
    val rtl = isRtl()
    focusProperties {
        if (enter != null) this.enter = { enter() }
        exit = { d -> when (Rtl.asLtr(d, rtl)) {
            FocusDirection.Left -> FocusRequester.Cancel
            FocusDirection.Right -> if (right) FocusRequester.Cancel else FocusRequester.Default
            FocusDirection.Up -> up?.invoke() ?: FocusRequester.Default
            FocusDirection.Down -> down?.invoke() ?: FocusRequester.Default
            else -> FocusRequester.Default
        } }
    }.focusGroup()
}

/**
 * Where the highlight was in one lazy row, so coming back into the row (Up from the apps, Down
 * from the tabs) lands on the tile you left, the way Google TV's rows do (DPAD-5), instead of
 * whichever tile is nearest the way you came: Up from Search and Down again landed on Cameras,
 * Up from All apps went to the row's last poster (2026-11-27 crawl). Only a tile the row is
 * showing right now is returned: a requester that is not attached must never be.
 */
class RowMemory(private val state: androidx.compose.foundation.lazy.LazyListState) {
    private var focusKey: String? = null
    private var itemKey: Any? = null
    /** Call from the item's onFocusChanged when it gains focus. */
    fun saw(itemKey: Any, focusKey: String) { this.itemKey = itemKey; this.focusKey = focusKey }
    fun enter(): FocusRequester {
        val k = focusKey ?: return FocusRequester.Default
        val ik = itemKey
        return if (state.layoutInfo.visibleItemsInfo.any { it.key == ik }) HomeFocus.req(k) else FocusRequester.Default
    }
}

/**
 * A row of tabs, the way Android TV's own tab rows behave. Focus coming in from another row
 * lands on the [active] tab, not on whichever tab is nearest, so passing through the row on
 * the way up or down never changes the selection; Left / Right then move across the tabs
 * (selecting each as a preview) and stop at the ends, like [rowEdges].
 */
@OptIn(ExperimentalComposeUiApi::class)
fun Modifier.tabRow(active: FocusRequester, up: (() -> FocusRequester)? = null): Modifier = this
    .focusProperties { enter = { active } }
    .rowEdges(up = up)

/**
 * Pressed (OK held) = the focused size shrunk a little, on every TV button and card: the press shows
 * on key down, in the next frame, before the screen it opens has been built (RESP-1; opening a
 * screen drew its first change 213-279 ms after OK on the Streamer, 2026-11-27 uiqa).
 */
const val PRESSED = .95f

/**
 * Calls [onHidden] once the on-screen keyboard, after showing while [active], has gone away
 * (Back on the keyboard). The field then stops editing at once and the box takes the highlight,
 * so the next Back leaves the screen: one Back per level (DPAD-7). Without it the music search
 * needed three: the keyboard, then an invisible "still typing" state, then the panel (2026-11-27).
 */
@androidx.compose.runtime.Composable
fun OnKeyboardHidden(active: Boolean, onHidden: suspend () -> Unit) {
    val view = androidx.compose.ui.platform.LocalView.current
    val cb by androidx.compose.runtime.rememberUpdatedState(onHidden)
    androidx.compose.runtime.LaunchedEffect(active) {
        if (!active) return@LaunchedEffect
        var seen = false
        while (true) {
            kotlinx.coroutines.delay(120)
            val shown = androidx.core.view.ViewCompat.getRootWindowInsets(view)
                ?.isVisible(androidx.core.view.WindowInsetsCompat.Type.ime()) == true
            if (shown) seen = true else if (seen) { cb(); return@LaunchedEffect }
        }
    }
}

/**
 * Hides a list row once its top has scrolled above the list's visible top: what is left of it
 * would be a cut strip of titles under the fixed header (Search results under the box,
 * 2026-11-27 crawl). Read in the draw phase from the list's layout; nothing re-lays out. The
 * highlighted row is always brought fully into view, so it is never the one hidden.
 */
fun Modifier.hiddenWhenCut(state: androidx.compose.foundation.lazy.LazyListState, key: Any): Modifier = this.graphicsLayer {
    val info = state.layoutInfo
    val item = info.visibleItemsInfo.firstOrNull { it.key == key }
    alpha = if (item != null && item.offset < info.viewportStartOffset) 0f else 1f
}
