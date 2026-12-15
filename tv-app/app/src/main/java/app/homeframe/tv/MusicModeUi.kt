package app.homeframe.tv

import android.view.KeyEvent
import androidx.activity.compose.BackHandler
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.focusGroup
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.ExperimentalComposeUiApi
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.layout.boundsInRoot
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.*
import coil.compose.AsyncImage
import coil.request.ImageRequest
import kotlinx.coroutines.delay

/**
 * The music mode screen (docs/MUSIC-MODE.md): the house's one queue, full screen over the
 * album art, every control on screen and reachable with the D-pad.
 *
 * The remote (focus map in [MusicModeLogic.stageRows]):
 *  - The D-pad only ever moves the highlight; OK presses what is highlighted. It never skips,
 *    seeks or changes volume by itself.
 *  - Top row: previous, play/pause (focus starts here), next, shuffle, repeat, volume. The
 *    volume control changes only after OK (then Left/Right; OK or Back to finish).
 *  - Bottom row: join / leave this TV's room, Rooms & volume, Follow (when the house has music
 *    that follows a person on), Queue, Search, End music mode. Rooms, Follow, Queue and Search
 *    open a panel on the right; Back closes it, back on its button.
 *  - Back on the stage leaves the screen (the music keeps playing). Menu opens Rooms.
 *  - Media keys play/pause/skip and the volume keys set the house level (KeyService) anywhere.
 *
 * Burn-in care without any visible movement: after [MusicModeLogic.AMBIENT_AFTER_MS] without a
 * key it cross-fades into the ambient view (MusicAmbient), whose composition changes place by a
 * slow cross-fade; any key brings this screen back, the highlight where it was. Progress ticks only redraw the progress line; numbers are
 * tabular in fixed boxes so nothing re-measures.
 */
@Composable
fun MusicModeScreen(look: Look, activity: HomeActivity) {
    val s by MusicMode.session.collectAsState()
    val tvId = Repo.bundle.collectAsState().value.tv.id
    // what this TV may do with the music (#106): a guest's stage is what plays, the queue and Add songs
    val access = Repo.bundle.collectAsState().value.access
    val slow = rememberTick(15_000)                      // the ambient view's coarse clock
    var lastKey by remember { mutableLongStateOf(System.currentTimeMillis()) }
    var panel by remember { mutableStateOf<String?>(null) }
    var confirmEnd by remember { mutableStateOf(false) }
    var adjusting by remember { mutableStateOf(false) }      // the stage's volume control
    var focused by remember { mutableStateOf<String?>(null) }
    var keyed by remember { mutableStateOf(false) }          // a D-pad key has moved the highlight here
    val reqs = remember { HashMap<String, FocusRequester>() }
    fun req(id: String) = reqs.getOrPut(id) { FocusRequester() }
    var returnTo by remember { mutableStateOf<String?>(null) }
    // the stage controls' laid-out centers (Up/Down go to the nearest across) and the last
    // vertical move (from, to, direction), which the opposite key undoes
    val centers = remember { HashMap<String, Float>() }
    var undo by remember { mutableStateOf<Triple<String, String, MusicModeLogic.Dir>?>(null) }
    val np = s?.now_playing
    val playing = np?.state == "playing"

    DisposableEffect(Unit) {
        MusicMode.screenShowing.value = true
        MusicMode.dismissed = false
        onDispose {
            MusicMode.screenShowing.value = false
            // Back (or anything else that took the screen away) with the music still on
            if (activity.screen.value != "music_mode" && MusicMode.active()) MusicMode.dismissed = true
        }
    }
    LaunchedEffect(Unit) { MusicMode.refresh() }
    // the session ended under it: home, after a moment to see why
    LaunchedEffect(s?.active) { if (s?.active == false) { delay(2_500); if (activity.screen.value == "music_mode") activity.screen.value = "home" } }
    // the TV stays on while it plays (the ambient view is the burn-in care); paused, the screensaver may come
    val view = LocalView.current
    DisposableEffect(playing) { view.keepScreenOn = playing; onDispose { view.keepScreenOn = false } }
    // Back: out of adjusting, then out of a panel (onto its button), then (the activity) home
    BackHandler(enabled = panel != null && !confirmEnd) { returnTo = panel; panel = null }
    // focus: play/pause at the start and when the window gets input focus again (woken, back from the Cast receiver)
    val windowFocused by Repo.windowFocused.collectAsState()
    LaunchedEffect(windowFocused, s?.active) {
        // `focused` is only "where you were" once a key has moved it: before that it is wherever the
        // screen's container dropped the highlight first (the bottom row's "Leave", 2026-11-27), and
        // a first OK there took this room out of the music
        if (panel == null && s?.active == true) { delay(80); runCatching { req((if (keyed) focused else null) ?: MusicModeLogic.stageStart(access)).requestFocus() } }
    }
    LaunchedEffect(returnTo) { returnTo?.let { delay(60); runCatching { req(it).requestFocus() }; returnTo = null } }

    // the ambient view: minutes without a key, music on, nothing open over the stage
    val ambient = s?.active == true && panel == null && !confirmEnd && MusicModeLogic.isAmbient(lastKey, slow)
    var pose by remember { mutableIntStateOf(0) }
    LaunchedEffect(ambient) { if (ambient) while (true) { delay(MusicModeLogic.AMBIENT_SWAP_MS); pose++ } }
    LaunchedEffect(np?.uri) { if (ambient) pose++ }                     // a new track: a new place too
    val cover = MusicModeLogic.coverUrl(Prefs.hubUrl, np?.image)
    val rows = MusicModeLogic.stageRows(s, tvId, access)
    val rtl = isRtl()

    // the key that woke the ambient view: its key-up is swallowed too (an OK must not press anything)
    var wokeKey by remember { mutableIntStateOf(-1) }
    Box(Modifier.fillMaxSize().background(Color.Black).onPreviewKeyEvent { e ->
        if (ambient && e.type == KeyEventType.KeyDown && e.nativeKeyEvent.keyCode !in MEDIA_AND_VOLUME_KEYS) wokeKey = e.nativeKeyEvent.keyCode
        val k = e.nativeKeyEvent
        val down = e.type == KeyEventType.KeyDown
        val first = down && k.repeatCount == 0
        if (down) lastKey = System.currentTimeMillis()
        // Ambient: a key only brings the full screen back (the highlight where it was). The media
        // and volume keys still do what they say as well.
        val mediaOrVolume = k.keyCode in MEDIA_AND_VOLUME_KEYS
        if (ambient && !mediaOrVolume) return@onPreviewKeyEvent true
        if (!down && k.keyCode == wokeKey) { wokeKey = -1; return@onPreviewKeyEvent true }
        // a guest's TV (#106): the media and volume keys stay the TV's own, and Menu opens no Rooms
        if (!access.full && (mediaOrVolume || k.keyCode in MENU_KEYS)) return@onPreviewKeyEvent false
        when (k.keyCode) {
            // the media keys, anywhere on this screen
            KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE -> { if (first) MusicMode.transport("toggle"); true }
            KeyEvent.KEYCODE_MEDIA_PLAY -> { if (first) MusicMode.transport("play"); true }
            KeyEvent.KEYCODE_MEDIA_PAUSE -> { if (first) MusicMode.transport("pause"); true }
            KeyEvent.KEYCODE_MEDIA_NEXT, KeyEvent.KEYCODE_MEDIA_SKIP_FORWARD, KeyEvent.KEYCODE_MEDIA_PREVIOUS,
            KeyEvent.KEYCODE_MEDIA_SKIP_BACKWARD -> { MusicModeLogic.trackKey(k.keyCode)?.let { if (first) MusicMode.transport(it) }; true }
            // the volume keys only reach here when the key service isn't on to take them first
            KeyEvent.KEYCODE_VOLUME_UP, KeyEvent.KEYCODE_VOLUME_DOWN -> {
                if (!MusicMode.routesVolume()) false
                else { if (down) MusicMode.volumeKey(k.keyCode == KeyEvent.KEYCODE_VOLUME_UP, k.repeatCount); true }
            }
            // CHANNEL / PAGE / ⏩ ⏪: the whole session's level (they only reach here without the key service)
            KeyEvent.KEYCODE_CHANNEL_UP, KeyEvent.KEYCODE_CHANNEL_DOWN, KeyEvent.KEYCODE_PAGE_UP, KeyEvent.KEYCODE_PAGE_DOWN,
            KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, KeyEvent.KEYCODE_MEDIA_REWIND -> {
                val ffRew = Repo.bundle.value.config.music_ff_rew
                val track = MusicModeLogic.trackKey(k.keyCode, ffRew)
                if (track != null) { if (first) MusicMode.transport(track); true }
                else if (!MusicMode.routesVolume()) false
                else { if (down) MusicMode.wholeHomeKey(MusicModeLogic.channelKey(k.keyCode, ffRew) == true, k.repeatCount); true }
            }
            in MENU_KEYS -> {
                if (first && s?.active == true && !confirmEnd) { panel = "rooms" }; true
            }
            // the stage's D-pad goes by the focus map (a panel's lists use plain focus search)
            KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT -> {
                if (panel != null || confirmEnd || s?.active != true) false
                else if (adjusting && focused == "volume" && (k.keyCode == KeyEvent.KEYCODE_DPAD_LEFT || k.keyCode == KeyEvent.KEYCODE_DPAD_RIGHT)) false
                else {
                    if (down) {
                        keyed = true
                        val dir = when (k.keyCode) {
                            KeyEvent.KEYCODE_DPAD_UP -> MusicModeLogic.Dir.UP; KeyEvent.KEYCODE_DPAD_DOWN -> MusicModeLogic.Dir.DOWN
                            KeyEvent.KEYCODE_DPAD_LEFT -> MusicModeLogic.Dir.LEFT; else -> MusicModeLogic.Dir.RIGHT
                        }
                        val vertical = dir == MusicModeLogic.Dir.UP || dir == MusicModeLogic.Dir.DOWN
                        // Down right after an Up (or Up after a Down) goes back where it came from
                        val back = undo?.takeIf { vertical && it.second == focused && it.third != dir }?.first
                        val to = MusicModeLogic.moveFocus(rows, focused, dir, centers, back, rtl)
                        // one line per stage move, so a gate run that lands somewhere odd can be read back (tools/tvcrawl)
                        android.util.Log.i("HFStage", "${dir.name} ${focused} -> $to" + (back?.let { " (undo)" } ?: "") +
                            if (centers.size < rows.sumOf { it.size }) " (no layout yet)" else "")
                        undo = if (vertical && to != focused && focused != null) Triple(focused!!, to, dir) else null
                        if (to != focused) runCatching { req(to).requestFocus() }
                    }
                    true
                }
            }
            else -> false
        }
    }) {
        MusicModeBackdrop(cover)
        Box(Modifier.fillMaxSize().padding(horizontal = SAFE_X, vertical = SAFE_Y)) {
            val cur = s
            if (cur == null || !cur.active) {
                Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
                    T(if (cur == null) "Looking for music mode…" else "Music mode has ended", 40, look.text, FontWeight.Light)
                    Spacer(Modifier.height(16.dp))
                    T("Back  home", 20, look.sub)
                }
            } else {
                val ctl = Ctl(look, panel == null, ::req, centers) { id, f ->
                    if (f && focused != id) android.util.Log.i("HFStage", "focus $id")
                    if (f) focused = id else if (focused == id && id == "volume") adjusting = false
                }
                MusicModeStage(cur, look, cover, tvId, access, ctl, adjusting, focused, panelOpen = panel != null, hidden = ambient,
                    onAdjust = { adjusting = it }, onPanel = { panel = it }, onEnd = { confirmEnd = true })
            }
        }
        val cur = s
        if (panel != null && cur != null && cur.active) {
            Box(Modifier.align(Alignment.CenterEnd).fillMaxHeight().width(860.dp).background(Color(0xFF0E1116))
                .padding(start = 40.dp, end = SAFE_X, top = SAFE_Y, bottom = SAFE_Y)) {
                when (panel) {
                    "rooms" -> if (access.full) RoomsPanel(cur, tvId, look)
                    "follow" -> if (access.full) FollowPanel(cur, look)
                    "queue" -> QueuePanel(cur, look, access)
                    "search" -> SearchPanel(look, access)
                }
            }
        }
    }
    androidx.compose.animation.AnimatedVisibility(ambient, enter = androidx.compose.animation.fadeIn(tween(2_000)),
        exit = androidx.compose.animation.fadeOut(tween(250))) {
        val cur = s
        if (cur != null) MusicAmbient(cur, cover, look, pose)
    }
    if (confirmEnd) TileMenu("End music mode? The music stops in every room.", look,
        listOf(MenuItem("Keep playing") {}, MenuItem("End music mode") { panel = null; MusicMode.end() }), focus = 0) {
        confirmEnd = false; returnTo = "end"
    }
}

/** One stage control's wiring: its focus handle, whether it may take focus, and focus reporting. */
private class Ctl(val look: Look, val canFocus: Boolean, val req: (String) -> FocusRequester, val centers: MutableMap<String, Float>,
                  val onFocus: (String, Boolean) -> Unit)

@Composable
private fun Ctl.mod(id: String): Modifier = Modifier.focusRequester(req(id)).focusProperties { canFocus = this@mod.canFocus }
    .onFocusChanged { onFocus(id, it.isFocused) }
    .onGloballyPositioned { centers[id] = it.boundsInRoot().center.x }

/** Numbers that never change width as they count (tabular figures). */
private fun tabular(size: Int, color: Color, weight: FontWeight = FontWeight.Normal, align: TextAlign = TextAlign.Start) =
    TextStyle(fontFamily = Inter, fontSize = size.sp, fontWeight = weight, color = color, fontFeatureSettings = "tnum", textAlign = align)

/** The art again, blown up and blurred (Android 12+; older boxes get it from a tiny copy stretched out). */
@Composable
private fun MusicModeBackdrop(cover: String?) {
    if (cover == null) return
    val ctx = LocalContext.current
    val req = remember(cover) { ImageRequest.Builder(ctx).data(cover).size(64).build() }
    AsyncImage(req, null, Modifier.fillMaxSize().graphicsLayer { scaleX = 1.2f; scaleY = 1.2f }.blur(60.dp), contentScale = ContentScale.Crop)
    Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = .55f)))
    Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = .6f)))))
}

@Composable
private fun MusicModeStage(s: MusicSession, look: Look, cover: String?, tvId: String, access: MusicAccess, ctl: Ctl, adjusting: Boolean, focused: String?, hidden: Boolean,
                           panelOpen: Boolean, onAdjust: (Boolean) -> Unit, onPanel: (String) -> Unit, onEnd: () -> Unit) {
    val np = s.now_playing ?: MusicNowPlaying()
    Column(Modifier.fillMaxSize()) {
        Row(Modifier.fillMaxWidth().weight(1f), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(520.dp).clip(RoundedCornerShape(24.dp)).background(look.surface), contentAlignment = Alignment.Center) {
                if (cover != null) AsyncImage(cover, np.album.ifEmpty { null }, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                else QuickIcon("music", look.sub, 120.dp)
            }
            Spacer(Modifier.width(64.dp))
            Column(Modifier.weight(1f)) {
                val playingIn = s.rooms.filter { it.inSession }.joinToString(" + ") { it.name }
                // who the music follows, when it does: said where the rooms are
                val following = s.follow?.takeIf { it.on }?.person?.name?.let { stringResource(R.string.music_follow_on, it) }
                T("MUSIC MODE" + (if (playingIn.isNotEmpty()) "  ·  $playingIn" else "") + (following?.let { "  ·  $it" } ?: ""),
                    18, look.sub, FontWeight.Medium)
                Spacer(Modifier.height(12.dp))
                T(np.title.ifEmpty { if (np.state == "idle") "Nothing playing yet" else "" }, 56, look.text, FontWeight.Light, maxLines = 2)
                T(np.artist, 30, look.text.copy(alpha = .85f), modifier = Modifier.padding(top = 6.dp))
                T(np.album, 22, look.sub, modifier = Modifier.padding(top = 4.dp))
                Spacer(Modifier.height(28.dp))
                MusicProgress(np, look, still = hidden)
                Spacer(Modifier.height(28.dp))
                // row 0: transport and the house volume (previous / play / next stay left to right
                // on a mirrored screen, like the progress line above them); none on a guest's TV (#106)
                if (access.full) Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    LeftToRight {
                        Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                            StageButton("⏮", look, ctl.mod("prev"), round = true) { MusicMode.transport("previous") }
                            StageButton(if (np.state == "playing") "❚❚" else "▶", look, ctl.mod("toggle"), round = true, big = true) { MusicMode.transport("toggle") }
                            StageButton("⏭", look, ctl.mod("next"), round = true) { MusicMode.transport("next") }
                        }
                    }
                    Spacer(Modifier.width(10.dp))
                    StageButton(if (s.shuffle) "Shuffle · On" else "Shuffle · Off", look, ctl.mod("shuffle"), on = s.shuffle) { MusicMode.shuffle(!s.shuffle) }
                    StageButton(MusicModeLogic.repeatLabel(s.repeat).replace("Repeat ", "Repeat · ").replace("· off", "· Off").replace("· all", "· All").replace("· one", "· One"),
                        look, ctl.mod("repeat"), on = s.repeat != "off") { MusicMode.repeat(MusicModeLogic.nextRepeat(s.repeat)) }
                    Spacer(Modifier.width(10.dp))
                    VolumeControl("Volume", s.volume, MusicModeLogic.allMuted(s), adjusting, look, ctl.mod("volume"),
                        onAdjust = onAdjust, onStep = { MusicMode.stepVolume(it) })
                }
                run {   // always laid out: a panel opening must not move anything behind it
                    val next = MusicModeLogic.upNext(s, 3)
                    if (next.isNotEmpty()) {
                        Spacer(Modifier.height(30.dp))
                        T("UP NEXT", 15, look.sub, FontWeight.Medium)
                        Spacer(Modifier.height(8.dp))
                        for (item in next) QueueLine(item, size = 44, color = look.text)
                    }
                }
            }
        }
        Spacer(Modifier.height(20.dp))
        // row 1: this room, the panels, end; a guest's TV: the queue and Add songs (#106)
        if (!access.full) Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
            StageButton("Queue", look, ctl.mod("queue")) { onPanel("queue") }
            if (access.canAdd) StageButton("Add songs", look, ctl.mod("search")) { onPanel("search") }
        } else Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
            val mine = MusicModeLogic.myRoom(s, tvId)
            MusicModeLogic.thisRoomLabel(s, tvId)?.let { label ->
                StageButton(label, look, ctl.mod("this_room"), on = mine?.inSession == true) { mine?.takeIf { it.available }?.let { MusicMode.toggleRoom(it) } }
            }
            StageButton("Rooms & volume", look, ctl.mod("rooms")) { onPanel("rooms") }
            if (MusicModeLogic.showsFollow(s, access)) {
                val f = s.follow!!
                StageButton(if (f.on) stringResource(R.string.music_follow_on, f.person?.name.orEmpty()) else stringResource(R.string.music_follow_open),
                    look, ctl.mod("follow"), on = f.on) { onPanel("follow") }
            }
            StageButton("Queue", look, ctl.mod("queue")) { onPanel("queue") }
            StageButton("Search", look, ctl.mod("search")) { onPanel("search") }
            StageButton("End music mode", look, ctl.mod("end")) { onEnd() }
        }
        Spacer(Modifier.height(14.dp))
        // what the keys do right now, in one fixed line
        T(when {
            panelOpen -> ""
            focused == "volume" && adjusting -> "◀ ▶  change the volume   ·   OK or Back  done"
            focused == "volume" -> "OK  change the volume   ·   the volume keys work too"
            access.canAdd -> "Guest · you can add songs   ·   OK  select   ·   Back  home"
            !access.full -> "OK  see the queue   ·   Back  home"
            else -> "OK  select   ·   Back  home (the music keeps playing)   ·   media keys work anywhere"
        }, 16, look.sub)
    }
}

/**
 * The progress line: the only part that moves. One timeline per track on the
 * server's clock ([MusicClock]), replaced only when a push says something new;
 * the line is a layer scaled on X every frame (draw phase only: no
 * recomposition, no layout), the times recompose once a second. Before, the
 * line was re-laid out once a second (1 Hz steps, measured by uiqa
 * tv-music-progress, 2026-11-26) on the box's own clock.
 */
@Composable
private fun MusicProgress(np: MusicNowPlaying, look: Look, still: Boolean = false) {
    if (np.duration <= 0) { Spacer(Modifier.height(36.dp)); return }
    var timeline by remember { mutableStateOf<Timeline?>(null) }
    val offered = MusicMode.clock.timeline(np)
    val kept = MusicClock.accept(timeline, offered)
    if (kept !== timeline) SideEffect { timeline = kept }
    val tl = kept ?: return
    val ratio = remember { mutableFloatStateOf(0f) }
    var second by remember { mutableLongStateOf(-1L) }
    var widthPx by remember { mutableIntStateOf(0) }
    // under the ambient view the stage's line is out of sight: it stands still (the ambient view's
    // own line ticks), or the screen kept drawing at rest (2026-11-27 tvcrawl: 10 frames / 1.5 s)
    LaunchedEffect(tl, widthPx, still) {
        if (still) return@LaunchedEffect
        // One step per pixel of the line (or per second for the times), not every frame: drawing at
        // 60 frames a second for a line that moves a few pixels a second kept the screen busy at
        // rest (2026-11-27 gate, gfxinfo at rest). A 4-minute song over ~2200 px is ~110 ms a step.
        val stepMs = if (widthPx > 0) (tl.duration * 1000 / widthPx).toLong().coerceIn(50L, 1000L) else 250L
        while (true) {
            val pos = tl.positionAt(System.currentTimeMillis())
            ratio.floatValue = (pos / tl.duration).toFloat().coerceIn(0f, 1f)
            second = pos.toLong()
            if (!tl.playing) break
            delay(stepMs)
        }
    }
    val pos = second.coerceAtLeast(0L)
    Box(Modifier.fillMaxWidth().height(6.dp).onSizeChanged { widthPx = it.width }.clip(RoundedCornerShape(50)).background(Color.White.copy(alpha = .15f))) {
        Box(Modifier.fillMaxSize().graphicsLayer {
            scaleX = ratio.floatValue
            transformOrigin = androidx.compose.ui.graphics.TransformOrigin(0f, 0.5f)
        }.background(look.text))
    }
    // the line fills from the left in every language (a track plays left to right, as its
    // transport does), so the times under it keep their sides too
    LeftToRight {
        Row(Modifier.fillMaxWidth().padding(top = 8.dp)) {
            Text(mmss(pos), Modifier.width(110.dp), style = tabular(18, look.sub), maxLines = 1)
            Spacer(Modifier.weight(1f))
            Text("-" + mmss((np.duration - pos).toLong().coerceAtLeast(0L)), Modifier.width(110.dp), style = tabular(18, look.sub, align = TextAlign.End), maxLines = 1)
        }
    }
}

/** A stage / panel button: a plain fill, white with dark text when highlighted (unmistakable from across a room). */
@Composable
private fun StageButton(label: String, look: Look, modifier: Modifier = Modifier, round: Boolean = false, big: Boolean = false, on: Boolean = false,
                        enabled: Boolean = true, onLongClick: (() -> Unit)? = null, onClick: () -> Unit) {
    Surface(onClick = onClick, onLongClick = onLongClick, enabled = enabled, modifier = modifier.spokenButton(spoken(label), on = on.takeIf { it }),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(if (round) 50 else 16)),
        colors = ClickableSurfaceDefaults.colors(
            containerColor = if (on) look.text.copy(alpha = .26f) else Color.White.copy(alpha = .10f),
            focusedContainerColor = Color.White, contentColor = look.text, focusedContentColor = Color.Black,
            disabledContainerColor = Color.White.copy(alpha = .04f), disabledContentColor = look.sub),
        border = ClickableSurfaceDefaults.border(
            border = Border(BorderStroke(1.dp, if (on) look.text.copy(alpha = .55f) else Color.Transparent)),
            focusedBorder = Border(BorderStroke(look.ring(3.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.06f, pressedScale = 1.06f * PRESSED)) {
        val pad = if (round) Modifier.size(if (big) 84.dp else 66.dp) else Modifier.height(66.dp).padding(horizontal = 24.dp)
        Box(pad, contentAlignment = Alignment.Center) {
            Text(label, style = TextStyle(fontFamily = LocalLook.current.font, fontSize = (if (round) (if (big) 30 else 24) else 20).sp, fontWeight = FontWeight.Medium),
                maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

/**
 * A volume you can see and reach: OK starts changing it (Left/Right), OK or Back finishes;
 * Up/Down always move on ([MusicModeLogic.volumeKey]). Fixed width, tabular digits.
 */
@Composable
private fun VolumeControl(label: String, level: Int?, muted: Boolean, adjusting: Boolean, look: Look, modifier: Modifier = Modifier,
                          onAdjust: (Boolean) -> Unit, onStep: (Boolean) -> Unit) {
    // A level, not transport: it mirrors on a right-to-left screen. The fill grows from the start
    // side and the arrow toward its far end turns it up (Left, when mirrored).
    val rtl = isRtl()
    val (startArrow, endArrow) = Rtl.arrows(rtl)
    Surface(onClick = {}, modifier = modifier.spokenLevel(label, level, state = if (muted) "muted" else null)
        .onFocusChanged { if (!it.isFocused && adjusting) onAdjust(false) }.onPreviewKeyEvent { e ->
        val k = e.nativeKeyEvent
        val key = when (k.keyCode) {
            KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER -> "ok"
            KeyEvent.KEYCODE_BACK -> "back"
            KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT -> if (Rtl.readingStep(k.keyCode, rtl) > 0) "right" else "left"
            KeyEvent.KEYCODE_DPAD_UP -> "up"; KeyEvent.KEYCODE_DPAD_DOWN -> "down"
            else -> return@onPreviewKeyEvent false
        }
        val down = e.type == KeyEventType.KeyDown
        when (MusicModeLogic.volumeKey(adjusting, key)) {
            MusicModeLogic.VolumeKey.ENTER -> { if (!down && k.repeatCount == 0) onAdjust(true); true }
            MusicModeLogic.VolumeKey.LEAVE -> { if (!down) onAdjust(false); true }
            MusicModeLogic.VolumeKey.STEP_UP -> { if (down) onStep(true); true }
            MusicModeLogic.VolumeKey.STEP_DOWN -> { if (down) onStep(false); true }
            MusicModeLogic.VolumeKey.PASS -> false
        }
    },
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(16.dp)),
        // Adjusting looks like nothing else on the screen: a dark blue control with the level as a
        // filled track and "Adjusting · OK to finish" (with a white accent it used to be the same white
        // as plain focus, told apart only by its ◀ ▶, 2026-11-27 crawl)
        colors = ClickableSurfaceDefaults.colors(
            containerColor = Color.White.copy(alpha = .10f), contentColor = look.text,
            focusedContainerColor = if (adjusting) ADJUSTING else Color.White, focusedContentColor = if (adjusting) Color.White else Color.Black),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(3.dp, if (adjusting) Color.White else look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.06f, pressedScale = 1.06f * PRESSED)) {
        // two lines of words while adjusting: at the largest text sizes they need more than the 66 the buttons have
        val tall = 66.dp * maxOf(1f, androidx.compose.ui.platform.LocalDensity.current.fontScale / 1.4f)
        Box(Modifier.height(tall).width(250.dp)) {
            if (adjusting) {
                val f = ((if (muted) 0 else level ?: 0) / 100f).coerceIn(0f, 1f)
                Box(Modifier.fillMaxSize().graphicsLayer { scaleX = f; transformOrigin = androidx.compose.ui.graphics.TransformOrigin(if (rtl) 1f else 0f, .5f) }
                    .background(Color(0xFF4F7BD9)))
                Column(Modifier.fillMaxSize().padding(horizontal = 18.dp), verticalArrangement = Arrangement.Center) {
                    Text("Adjusting  ·  OK to finish", style = TextStyle(fontFamily = LocalLook.current.font, fontSize = 13.sp, fontWeight = FontWeight.Medium),
                        maxLines = 1, overflow = TextOverflow.Ellipsis, color = Color.White.copy(alpha = .85f))
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(startArrow, style = TextStyle(fontFamily = LocalLook.current.font, fontSize = 18.sp, fontWeight = FontWeight.Medium), maxLines = 1)
                        Spacer(Modifier.weight(1f))
                        Text(if (muted) "muted" else level?.let { "$it%" } ?: "–",
                            style = tabular(22, Color.Unspecified, FontWeight.Medium, TextAlign.Center), maxLines = 1)
                        Spacer(Modifier.weight(1f))
                        Text(endArrow, style = TextStyle(fontFamily = LocalLook.current.font, fontSize = 18.sp, fontWeight = FontWeight.Medium), maxLines = 1)
                    }
                }
            } else Row(Modifier.fillMaxSize().padding(horizontal = 20.dp), verticalAlignment = Alignment.CenterVertically) {
                Text(label, style = TextStyle(fontFamily = LocalLook.current.font, fontSize = 20.sp, fontWeight = FontWeight.Medium), maxLines = 1)
                Spacer(Modifier.weight(1f))
                Text(if (muted) "muted" else level?.let { "$it%" } ?: "–", Modifier.width(80.dp),
                    style = tabular(22, Color.Unspecified, FontWeight.Medium, TextAlign.End), maxLines = 1)
            }
        }
    }
}

@Composable
private fun QueueLine(item: MusicQueueItem, size: Int, color: Color, note: String? = null) {
    Row(Modifier.padding(vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(size.dp).clip(RoundedCornerShape(8.dp)).background(Color.White.copy(alpha = .12f))) {
            MusicModeLogic.coverUrl(Prefs.hubUrl, item.image)?.let { AsyncImage(it, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        }
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            T(item.title, 20, color)
            T(listOfNotNull(item.artist.ifEmpty { null }, note).joinToString("  ·  "), 16, color.copy(alpha = .7f))
        }
    }
}

/** A panel's frame: its title, the Back line, and focus kept inside it (nothing leaks to the stage behind). */
@OptIn(ExperimentalComposeUiApi::class)
@Composable
private fun PanelFrame(title: String, look: Look, hint: String, content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize().focusProperties { exit = { FocusRequester.Cancel } }.focusGroup()) {
        Row(verticalAlignment = Alignment.Bottom) {
            T(title, 34, look.text, FontWeight.Light)
            Spacer(Modifier.weight(1f))
            T(hint, 15, look.sub)
        }
        Spacer(Modifier.height(20.dp))
        content()
    }
}

/** Every room: in or out (OK), and its volume (OK, then Left/Right). This TV's room first. */
@Composable
private fun RoomsPanel(s: MusicSession, tvId: String, look: Look) {
    val first = remember { FocusRequester() }
    var adjusting by remember { mutableStateOf<String?>(null) }
    val rooms = s.rooms.sortedByDescending { it.tv != null && it.tv == tvId }
    PanelFrame("Rooms & volume", look, if (adjusting != null) "◀ ▶  volume  ·  OK / Back  done" else "OK  select  ·  Back  close") {
        LazyColumn(verticalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(vertical = 8.dp, horizontal = 8.dp)) {
            item(key = "_all") {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    // 290 (was 330): the row ran past the panel and "Mute all" was squeezed to "Mute…"
                    Column(Modifier.width(290.dp)) {
                        T("Every room", 22, look.text, FontWeight.Medium); T("Moves them together", 15, look.sub)
                    }
                    VolumeControl("All", s.volume, MusicModeLogic.allMuted(s), adjusting == "_all", look, Modifier.focusRequester(first),
                        onAdjust = { adjusting = if (it) "_all" else null }, onStep = { MusicMode.stepVolume(it) })
                    val muted = MusicModeLogic.allMuted(s)
                    StageButton(if (muted) "Unmute all" else "Mute all", look, Modifier.width(150.dp), on = muted) { MusicMode.mute(!muted) }
                }
            }
            items(rooms.size, key = { rooms[it].id }) { i ->
                val r = rooms[i]
                val mine = r.tv != null && r.tv == tvId
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    RoomChip(r, mine, look, Modifier.width(290.dp)) { MusicMode.toggleRoom(r) }
                    if (r.inSession) {
                        VolumeControl("Volume", r.volume, r.muted, adjusting == r.id, look,
                            onAdjust = { adjusting = if (it) r.id else null }, onStep = { MusicMode.stepRoomVolume(r.id, it) })
                        StageButton(if (r.muted) "Unmute" else "Mute", look, Modifier.width(150.dp), on = r.muted) { MusicMode.mute(!r.muted, r.id) }
                    }
                }
            }
        }
    }
    LaunchedEffect(Unit) { delay(120); runCatching { first.requestFocus() } }
}

@Composable
private fun RoomChip(r: MusicRoom, mine: Boolean, look: Look, modifier: Modifier, onClick: () -> Unit) {
    Surface(onClick = onClick, enabled = r.available, modifier = modifier.focusProperties { canFocus = r.available },
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(16.dp)),
        colors = ClickableSurfaceDefaults.colors(
            containerColor = if (r.inSession) look.text.copy(alpha = .22f) else Color.White.copy(alpha = .08f),
            focusedContainerColor = Color.White, contentColor = look.text, focusedContentColor = Color.Black,
            disabledContainerColor = Color.White.copy(alpha = .03f), disabledContentColor = look.sub.copy(alpha = .6f)),
        border = ClickableSurfaceDefaults.border(
            border = Border(BorderStroke(1.dp, if (r.inSession) look.text.copy(alpha = .5f) else Color.Transparent)),
            focusedBorder = Border(BorderStroke(look.ring(3.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f, pressedScale = 1.04f * PRESSED)) {
        Column(Modifier.padding(20.dp, 10.dp)) {
            Text((if (r.inSession) "♪  " else "") + r.name + if (mine) "  (this TV)" else "", style = TextStyle(fontFamily = LocalLook.current.font, fontSize = 21.sp, fontWeight = FontWeight.Medium),
                maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(when {
                !r.available -> "Unavailable"
                r.inSession -> "Playing  ·  OK to remove" + if (r.audio == "tv") "  ·  TV sound" else ""
                else -> "Not in  ·  OK to add" + if (r.audio == "tv") "  ·  TV sound" else ""
            }, style = TextStyle(fontFamily = LocalLook.current.font, fontSize = 15.sp), maxLines = 1)
        }
    }
}

/**
 * Music that follows a person (docs/help/music-follow.md), as the walls show it: off, a button
 * per person the house can place ("Follow Alex"); on, who it follows and where it plays, why it
 * stayed where it is, Resume after it paused for someone who left, Stop following, and the last
 * moves. Every button is a plain list: Up/Down between them, OK presses, Back closes.
 */
@Composable
private fun FollowPanel(s: MusicSession, look: Look) {
    val f = s.follow
    val first = remember { FocusRequester() }
    val actions = MusicModeLogic.followActions(f)
    PanelFrame(stringResource(R.string.music_follow_title), look, stringResource(R.string.music_follow_keys)) {
        if (f == null) return@PanelFrame
        if (f.on) {
            T(stringResource(R.string.music_follow_on, f.person?.name.orEmpty()), 28, look.text, FontWeight.Medium)
            MusicModeLogic.followRoomName(s)?.let { T(stringResource(R.string.music_playing_in, it), 20, look.sub, modifier = Modifier.padding(top = 4.dp)) }
        }
        for (line in MusicModeLogic.followLines(f)) T(followWords(line), 20, look.text, modifier = Modifier.padding(top = 10.dp), maxLines = 3)
        if (!f.on && MusicModeLogic.followable(f).isEmpty()) T(stringResource(R.string.music_follow_none), 20, look.sub, maxLines = 3)
        Spacer(Modifier.height(20.dp))
        Column(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.padding(horizontal = 8.dp)) {
            actions.forEachIndexed { i, a ->
                val mod = if (i == 0) Modifier.focusRequester(first) else Modifier
                when {
                    a == "resume" -> StageButton(stringResource(R.string.music_follow_resume), look, mod, on = true) { MusicMode.resumeFollow() }
                    a == "stop" -> StageButton(stringResource(R.string.music_follow_stop), look, mod) { MusicMode.setFollow(false) }
                    else -> {
                        val person = f.people.firstOrNull { it.id == a.removePrefix("start:") } ?: return@forEachIndexed
                        StageButton(stringResource(R.string.music_follow_start, person.name), look, mod) { MusicMode.setFollow(true, person.id) }
                    }
                }
            }
        }
        val moves = MusicModeLogic.followMoves(f)
        if (moves.isNotEmpty()) {
            Spacer(Modifier.height(28.dp))
            T(stringResource(R.string.music_follow_log), 15, look.sub, FontWeight.Medium)
            for (m in moves) T(if (m.from != null) stringResource(R.string.music_follow_move, m.who, m.from, m.to)
                else stringResource(R.string.music_follow_move_first, m.who, m.to), 18, look.text, modifier = Modifier.padding(top = 6.dp))
        }
    }
    // on opening, and when the buttons change under the highlight (Stop pressed: the Follow buttons come back)
    LaunchedEffect(actions) { delay(120); runCatching { first.requestFocus() } }
}

/** One [FollowLine] in this TV's language. */
@Composable
private fun followWords(line: FollowLine): String = when (line.kind) {
    "paused_lost" -> stringResource(R.string.music_follow_paused_lost, line.name)
    "paused_away" -> stringResource(R.string.music_follow_paused_away, line.name)
    "back" -> stringResource(R.string.music_follow_back, line.name)
    "waiting_away" -> stringResource(R.string.music_follow_waiting_away, line.name)
    "waiting_lost" -> stringResource(R.string.music_follow_waiting_lost, line.name)
    "left" -> stringResource(R.string.music_follow_left, line.name, line.room)
    "kept_no_speaker" -> stringResource(R.string.music_follow_kept_no_speaker, line.room)
    "kept_asleep" -> stringResource(R.string.music_follow_kept_asleep, line.room)
    "kept_busy" -> stringResource(R.string.music_follow_kept_busy, line.room)
    "kept_not_allowed" -> stringResource(R.string.music_follow_kept_not_allowed, line.name, line.room)
    "kept_night" -> stringResource(R.string.music_follow_kept_night, line.room)
    "kept_excluded" -> stringResource(R.string.music_follow_kept_excluded, line.room)
    "still_in" -> stringResource(R.string.music_follow_still_in, line.room)
    else -> ""
}

/** The queue: OK (or hold OK) on a song for play now / next / move / remove. */
@Composable
private fun QueuePanel(s: MusicSession, look: Look, access: MusicAccess = MusicAccess()) {
    val items = s.queue.items
    val cur = s.queue.index ?: -1
    val state = rememberLazyListState(initialFirstVisibleItemIndex = (cur - 1).coerceAtLeast(0))
    val reqs = remember { HashMap<String, FocusRequester>() }
    fun req(id: String) = reqs.getOrPut(id) { FocusRequester() }
    var menu by remember { mutableStateOf<Int?>(null) }
    var refocus by remember { mutableStateOf<String?>(null) }
    var confirmClear by remember { mutableStateOf(false) }
    val clearReq = remember { FocusRequester() }
    PanelFrame("Queue", look, if (access.full) "OK  options  ·  Back  close" else "Back  close") {
        if (s.queue.total > items.size) T("Showing ${items.size} of ${s.queue.total}", 15, look.sub, modifier = Modifier.padding(bottom = 8.dp))
        LazyColumn(state = state, verticalArrangement = Arrangement.spacedBy(6.dp), contentPadding = PaddingValues(8.dp), modifier = Modifier.weight(1f)) {
            itemsIndexed(items, key = { _, it -> it.id }) { i, item ->
                val now = i == cur
                // a guest's TV only looks (#106): the queue's options are the hosts'
                Surface(onClick = { if (access.full) menu = i }, onLongClick = { if (access.full) menu = i },
                    modifier = Modifier.fillMaxWidth().focusRequester(req(item.id)),
                    shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(14.dp)),
                    colors = ClickableSurfaceDefaults.colors(
                        containerColor = if (now) look.text.copy(alpha = .18f) else Color.Transparent, contentColor = if (i < cur) look.sub else look.text,
                        focusedContainerColor = Color.White, focusedContentColor = Color.Black),
                    border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(3.dp), look.accent))),
                    scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
                    Box(Modifier.padding(horizontal = 12.dp)) {
                        QueueLine(item, size = 52, color = LocalContentColor.current, note = if (now) "Playing now" else if (i < cur) "Played" else null)
                    }
                }
            }
            if (access.full) item(key = "_clear") {
                Spacer(Modifier.height(10.dp))
                StageButton("Clear the queue", look, Modifier.focusRequester(clearReq)) { confirmClear = true }
            }
            else if (items.isEmpty()) item(key = "_empty") {
                T(if (access.canAdd) "Nothing queued yet. Add songs to start one." else "Nothing queued yet.", 20, look.sub)
            }
        }
    }
    LaunchedEffect(Unit) {
        delay(150)
        val target = items.getOrNull(cur + 1) ?: items.getOrNull(cur) ?: items.firstOrNull()
        runCatching { if (target != null) req(target.id).requestFocus() else clearReq.requestFocus() }
    }
    LaunchedEffect(refocus, items) { refocus?.let { id -> delay(120); runCatching { req(id).requestFocus() }; refocus = null } }
    menu?.let { i ->
        val item = items.getOrNull(i)
        val acts = MusicModeLogic.queueActions(s, i, access)
        if (item == null) { menu = null; return@let }
        val list = if (acts.isEmpty()) listOf(MenuItem("Keep playing") {})
        else acts.map { a ->
            MenuItem(MusicModeLogic.queueActionLabel(a)) {
                when (a) {
                    "play" -> { MusicMode.queue("play_index", item.id); refocus = item.id }
                    "remove" -> {
                        MusicMode.queue("remove", item.id)
                        refocus = (items.getOrNull(i + 1) ?: items.getOrNull(i - 1))?.id
                    }
                    else -> { MusicModeLogic.moveTarget(s, i, a)?.let { MusicMode.queue("move", item.id, it) }; refocus = item.id }
                }
            }
        }
        TileMenu(item.title + if (item.artist.isNotEmpty()) "  ·  ${item.artist}" else "", look, list) {
            menu = null; if (refocus == null) refocus = item.id
        }
    }
    if (confirmClear) TileMenu("Clear the queue? The song playing now stays.", look,
        listOf(MenuItem("Keep the queue") {}, MenuItem("Clear the queue") { MusicMode.queue("clear") }), focus = 0) { confirmClear = false }
}

/** Search into the session: OK on a result for play now / next / add to the queue. */
@Composable
private fun SearchPanel(look: Look, access: MusicAccess = MusicAccess()) {
    val start = remember { FocusRequester() }
    PanelFrame(if (access.full) "Search" else "Add songs", look, if (access.full) "OK  type / options  ·  Back  close" else "OK  type / add  ·  Back  close") {
        SearchPane(look, musicMode = true, start = start)
    }
    LaunchedEffect(Unit) { delay(120); runCatching { start.requestFocus() } }
}

/** On the home screen while music mode is on: OK opens it again. */
@Composable
fun MusicModeChip(look: Look, onOpen: () -> Unit) {
    val s by MusicMode.session.collectAsState()
    val cur = s?.takeIf { it.active } ?: return
    val title = cur.now_playing?.title.orEmpty()
    Surface(onClick = onOpen, modifier = Modifier.padding(bottom = 12.dp).widthIn(max = 500.dp).homeFocus("music_mode"),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
        colors = ClickableSurfaceDefaults.colors(containerColor = look.glassFill, focusedContainerColor = look.text.copy(alpha = .9f),
            contentColor = look.text, focusedContentColor = look.onInk),
        border = ClickableSurfaceDefaults.border(border = Border(BorderStroke(1.dp, look.glassEdge)), focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f, pressedScale = 1.04f * PRESSED)) {
        // following somebody says so, as the walls' dock chip does ("Music mode · following Sam")
        val followed = cur.follow?.takeIf { it.on }?.person?.name?.takeIf { it.isNotBlank() }
        val lead = if (followed != null) stringResource(R.string.music_mode_following, followed) else stringResource(R.string.music_mode_on)
        Text("♪  $lead" + if (title.isNotEmpty()) "  ·  $title" else "", Modifier.padding(20.dp, 10.dp), fontFamily = LocalLook.current.font,
            fontWeight = FontWeight.Medium, maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
            fontSize = androidx.compose.ui.unit.TextUnit(18f, androidx.compose.ui.unit.TextUnitType.Sp))
    }
}


/** A volume control while OK has it changing: its own color, nothing else uses it. */
private val ADJUSTING = Color(0xFF1C2B4A)

private val MENU_KEYS = setOf(KeyEvent.KEYCODE_MENU, KeyEvent.KEYCODE_INFO, KeyEvent.KEYCODE_GUIDE, KeyEvent.KEYCODE_SETTINGS)

private val MEDIA_AND_VOLUME_KEYS = setOf(KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_MEDIA_PLAY, KeyEvent.KEYCODE_MEDIA_PAUSE,
    KeyEvent.KEYCODE_MEDIA_NEXT, KeyEvent.KEYCODE_MEDIA_PREVIOUS, KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, KeyEvent.KEYCODE_MEDIA_REWIND,
    KeyEvent.KEYCODE_MEDIA_SKIP_FORWARD, KeyEvent.KEYCODE_MEDIA_SKIP_BACKWARD, KeyEvent.KEYCODE_VOLUME_UP, KeyEvent.KEYCODE_VOLUME_DOWN,
    KeyEvent.KEYCODE_CHANNEL_UP, KeyEvent.KEYCODE_CHANNEL_DOWN, KeyEvent.KEYCODE_PAGE_UP, KeyEvent.KEYCODE_PAGE_DOWN,
    KeyEvent.KEYCODE_VOLUME_MUTE)

/** What one ambient frame shows; a new one (a new place or a new track) cross-fades in. */
private data class AmbientFrame(val pose: Int, val np: MusicNowPlaying, val cover: String?, val position: String?)

/**
 * The ambient view (burn-in care, as the big TV platforms do it): dark and dimmed, large art,
 * the title and artist, a thin progress line and the place in the queue. Nothing in it moves:
 * every [MusicModeLogic.AMBIENT_SWAP_MS] and on each new track the whole composition is
 * replaced by one on the other side, with a slow cross-fade. Only the progress line ticks.
 */
@Composable
private fun MusicAmbient(s: MusicSession, cover: String?, look: Look, pose: Int) {
    val np = s.now_playing ?: MusicNowPlaying()
    val frame = AmbientFrame(pose, np.copy(position = 0.0, position_at = 0.0, state = ""), cover, MusicModeLogic.queuePosition(s))
    Box(Modifier.fillMaxSize().background(Color.Black)) {
        androidx.compose.animation.Crossfade(frame, animationSpec = tween(2_500), label = "ambient") { f ->
            val p = MusicModeLogic.ambientPose(f.pose)
            Box(Modifier.fillMaxSize().padding(horizontal = SAFE_X * 2, vertical = SAFE_Y * 2)) {
                Row(Modifier.align(androidx.compose.ui.BiasAlignment(0f, p.vertical)).fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically) {
                    val art: @Composable () -> Unit = {
                        Box(Modifier.size(440.dp).clip(RoundedCornerShape(20.dp)).background(look.surface).alpha(.82f),
                            contentAlignment = Alignment.Center) {
                            if (f.cover != null) AsyncImage(f.cover, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
                            else QuickIcon("music", look.sub, 120.dp)
                        }
                    }
                    val text: @Composable () -> Unit = {
                        Column(Modifier.width(720.dp), horizontalAlignment = if (p.artLeft) Alignment.Start else Alignment.End) {
                            val align = if (p.artLeft) TextAlign.Start else TextAlign.End
                            Text(f.np.title.ifEmpty { "Music mode" }, style = TextStyle(fontFamily = LocalLook.current.font, fontSize = 52.sp,
                                fontWeight = FontWeight.Light, color = Color.White.copy(alpha = .72f), textAlign = align),
                                maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            Text(f.np.artist, Modifier.padding(top = 8.dp), style = TextStyle(fontFamily = LocalLook.current.font, fontSize = 28.sp,
                                color = Color.White.copy(alpha = .55f), textAlign = align), maxLines = 1,
                                overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            Spacer(Modifier.height(28.dp))
                            AmbientProgress(Modifier.width(420.dp))
                            if (f.position != null) Text(f.position, Modifier.padding(top = 12.dp),
                                style = tabular(18, Color.White.copy(alpha = .45f), align = align), maxLines = 1)
                        }
                    }
                    if (p.artLeft) { art(); Spacer(Modifier.width(72.dp)); text() }
                    else { Spacer(Modifier.weight(1f)); text(); Spacer(Modifier.width(72.dp)); art() }
                }
            }
        }
    }
}

/** The ambient view's thin progress line: live from the session, the only thing that changes. */
@Composable
private fun AmbientProgress(modifier: Modifier) {
    val s by MusicMode.session.collectAsState()
    val np = s?.now_playing ?: return
    if (np.duration <= 0) return
    val now = rememberTick(if (np.state == "playing") 1_000 else 60_000)
    val f = (MusicModeLogic.livePosition(np, now) / np.duration).toFloat().coerceIn(0f, 1f)
    Box(modifier.height(3.dp).clip(RoundedCornerShape(50)).background(Color.White.copy(alpha = .12f))) {
        // scaled in the draw phase (MOT-1): a fraction width re-measured the line every second.
        // From the left in every language, like the stage's progress line (track progress is
        // transport, which doesn't mirror).
        Box(Modifier.fillMaxSize().graphicsLayer { scaleX = f; transformOrigin = androidx.compose.ui.graphics.TransformOrigin(0f, .5f) }
            .background(Color.White.copy(alpha = .5f)))
    }
}
