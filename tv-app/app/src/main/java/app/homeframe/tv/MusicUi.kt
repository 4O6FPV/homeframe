package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.foundation.focusGroup
import androidx.compose.ui.focus.focusProperties
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.tv.material3.*
import coil.compose.AsyncImage
import kotlinx.coroutines.delay
import java.time.OffsetDateTime

private fun ha() = HubService.instance?.ha

/** What the music card and the full screen show: the playing (or paused) Music Assistant player. */
fun musicLeader(cfg: TvConfig, states: Map<String, EntityState>): EntityState? {
    val players = cfg.music_players.mapNotNull { states[it] }.filter { !isTvAudio(it) }
    return players.firstOrNull { it.state == "playing" } ?: players.firstOrNull { it.state == "paused" && it.attrs["media_title"] != null }
}

/** Speakers grouped with [leader] (Music Assistant's group_members includes the leader itself). */
fun groupOf(leader: EntityState): List<String> =
    (leader.attrs["group_members"] as? List<*>)?.mapNotNull { it as? String }.orEmpty().ifEmpty { listOf(leader.id) }

// through the server (TvActions: media_player.join / unjoin, or the house's own grouping script)
fun joinHere(leader: EntityState, speaker: String) =
    TvActions.run("music_group", mapOf("action" to "join", "leader" to leader.id, "speaker" to speaker))

fun unjoin(speaker: String) =
    TvActions.run("music_group", mapOf("action" to "unjoin", "leader" to "", "speaker" to speaker))


/** The music screen: Now playing / Playlists / Search down the left, the chosen one on the right. */
@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
@Composable
fun MusicScreen(look: Look, activity: HomeActivity) {
    var tab by remember { mutableStateOf("now") }
    // the pane follows the highlight a beat later, so the highlight itself moves at once (a pane swap is a heavy frame)
    var focusTab by remember { mutableStateOf("now") }
    LaunchedEffect(focusTab) { kotlinx.coroutines.delay(140); tab = focusTab }
    // playlists fetched while Now playing shows, so the Playlists pane never opens empty
    LaunchedEffect(Unit) { if (MusicApi.lastPlaylists == null) runCatching { MusicApi.playlists() } }
    var startMenu by remember { mutableStateOf(false) }
    val firstTab = remember { FocusRequester() }
    val tabReqs = remember { HashMap<String, FocusRequester>() }
    val session by MusicMode.session.collectAsState()
    if (startMenu) {
        // this TV's room when the server has told us the rooms (it does while off too), and everywhere
        val mine = MusicModeLogic.myRoom(session, MusicMode.tvId())
        TileMenu(stringResource(R.string.music_start_mode), look, listOfNotNull(
            mine?.takeIf { it.available }?.let { r -> MenuItem(stringResource(R.string.music_here, r.name)) { MusicMode.start(r.id); activity.screen.value = "music_mode" } },
            MenuItem(stringResource(R.string.music_everywhere)) { MusicMode.start(null); activity.screen.value = "music_mode" },
            MenuItem(stringResource(R.string.music_cancel)) {},
        )) { startMenu = false }
    }
    Row(Modifier.fillMaxSize().background(look.veil(.72f))) {
        // Left from the pane comes back to the tab showing, never to whichever tab is nearest (Left
        // from the playlists' top row landed on Now playing, which swapped the pane away, 2026-11-27)
        Column(Modifier.width(260.dp).fillMaxHeight().background(if (look.themed) look.glassFill else Color.Black.copy(alpha = .35f))
            .focusProperties { enter = { tabReqs[tab] ?: FocusRequester.Default } }.focusGroup()
            .padding(start = SAFE_X - 40.dp, top = SAFE_Y, end = 16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)) {
            T(stringResource(R.string.music_title), 34, look.text, FontWeight.Light, Modifier.padding(start = 12.dp, bottom = 18.dp))
            // Search last (as on the wall screens): Up/Down always walk the whole list, and its
            // box never takes the highlight by itself (SearchPane)
            val modeOn = MusicMode.session.collectAsState().value?.active == true
            // a guest's TV (#106): what plays, music mode's own screen while it is on, and Add songs
            val access = Repo.bundle.collectAsState().value.access
            for ((id, label) in listOfNotNull("now" to stringResource(R.string.music_tab_now), if (access.full) "lists" to stringResource(R.string.music_tab_playlists) else null,
                    if (modeOn) "mode" to stringResource(R.string.music_tab_mode) else if (access.full) "mode" to stringResource(R.string.music_tab_start_mode) else null,
                    if (access.full) "search" to stringResource(R.string.music_tab_search) else if (access.canAdd) "search" to stringResource(R.string.music_tab_add) else null)) {
                Surface(onClick = { if (id == "mode") { if (modeOn) activity.screen.value = "music_mode" else startMenu = true } else tab = id },
                    modifier = Modifier.fillMaxWidth().then(if (id == "now") Modifier.focusRequester(firstTab) else Modifier)
                        .focusRequester(tabReqs.getOrPut(id) { FocusRequester() })
                        .then(if (id == "mode") Modifier.spokenButton(spoken(label)) else Modifier.spokenTab(tab == id))
                        .onFocusChanged { if (it.isFocused && id != "mode") focusTab = id },
                    shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
                    colors = ClickableSurfaceDefaults.colors(containerColor = if (tab == id) look.text.copy(alpha = .16f) else if (id == "mode") look.text.copy(alpha = .08f) else Color.Transparent,
                        focusedContainerColor = look.text.copy(alpha = .9f), contentColor = look.text, focusedContentColor = look.onInk),
                    scale = ClickableSurfaceDefaults.scale(focusedScale = 1.03f, pressedScale = 1.03f * PRESSED)) {
                    Text(label, Modifier.padding(16.dp, 12.dp), fontFamily = LocalLook.current.font, fontWeight = FontWeight.Medium,
                        fontSize = androidx.compose.ui.unit.TextUnit(20f, androidx.compose.ui.unit.TextUnitType.Sp))
                }
            }
        }
        Box(Modifier.weight(1f).fillMaxHeight().padding(start = 32.dp, end = SAFE_X, top = SAFE_Y, bottom = SAFE_Y)) {
            // Now playing and Playlists stay composed once shown (KeptPanes): composing the
            // playlist grid took ~150 ms of the main thread on every switch to it, and a press
            // in that window waited (2026-11-26). Search is light and starts fresh each time.
            if (tab == "search") SearchPane(look)
            else KeptPanes(tab, warm = listOf("lists")) { t -> if (t == "lists") PlaylistsPane(look) else NowPlayingPane(look, activity) }
        }
    }
    LaunchedEffect(Unit) { kotlinx.coroutines.delay(150); runCatching { firstTab.requestFocus() } }
}

/** Now playing: big art, progress, transport, volume, and every speaker in or out of the group. */
@Composable
fun NowPlayingPane(look: Look, activity: HomeActivity) {
    val states by Repo.states.collectAsState()
    val cfg = Repo.bundle.collectAsState().value.config
    val p = musicLeader(cfg, states)
    val first = remember { FocusRequester() }
    val mode = MusicMode.session.collectAsState().value?.takeIf { it.active }
    val access = Repo.bundle.collectAsState().value.access
    Box(Modifier.fillMaxSize()) {
        // music mode holds the speakers: its own screen is where they are run (grouping them here would fight it)
        if (mode != null) {
            Column(Modifier.align(Alignment.CenterStart)) {
                T(stringResource(R.string.music_mode_on), 40, look.text, FontWeight.Light)
                Spacer(Modifier.height(10.dp))
                T(listOfNotNull(mode.now_playing?.title?.ifEmpty { null }, mode.now_playing?.artist?.ifEmpty { null }).joinToString("  ·  ")
                    .ifEmpty { stringResource(R.string.music_nothing_yet) }, 24, look.sub)
                T(stringResource(R.string.music_playing_in, mode.rooms.filter { it.inSession }.joinToString(" + ") { it.name }), 20, look.sub, modifier = Modifier.padding(top = 6.dp))
                Spacer(Modifier.height(28.dp))
                HeroButton(stringResource(R.string.music_open_mode), look, primary = true) { activity.screen.value = "music_mode" }
                Spacer(Modifier.height(14.dp))
                T(stringResource(if (access.full) R.string.music_mode_there_full else R.string.music_mode_there_guest), 16, look.sub)
            }
            return@Box
        }
        if (p == null) {
            Column(Modifier.align(Alignment.Center), horizontalAlignment = Alignment.CenterHorizontally) {
                T(stringResource(R.string.music_nothing_on_speakers), 32, look.text, FontWeight.Light)
                Spacer(Modifier.height(20.dp))
                T(stringResource(if (access.full) R.string.music_pick_something else R.string.music_host_can_start), 20, look.sub)
            }
            return@Box
        }
        val pic = p.attrs["entity_picture"] as? String
        Row(Modifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(460.dp).clip(RoundedCornerShape(20.dp)).background(look.surface)) {
                if (pic != null) AsyncImage(if (pic.startsWith("http")) pic else Prefs.haUrl + pic, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            }
            Spacer(Modifier.width(48.dp))
            Column(Modifier.weight(1f)) {
                T(stringResource(R.string.music_now_playing_in, groupOf(p).mapNotNull { states[it]?.name?.removeSuffix(" Speaker") }.joinToString(" + ")), 16, look.sub, FontWeight.Medium)
                Spacer(Modifier.height(10.dp))
                T(p.attrs["media_title"] as? String ?: "", 52, look.text, FontWeight.Light, maxLines = 2)
                T(listOfNotNull(p.attrs["media_artist"] as? String, p.attrs["media_album_name"] as? String).joinToString("  ·  "), 24, look.sub, maxLines = 1)
                SpeakerProgress(p, look)
                // a guest's TV (#106): what plays, without the controls it may not use
                if (!access.full) {
                    Spacer(Modifier.height(24.dp))
                    T(stringResource(if (access.canAdd) R.string.music_guest_can_add else R.string.music_not_available), 20, look.sub)
                    return@Column
                }
                Spacer(Modifier.height(24.dp))
                fun svc(s: String, extra: Map<String, Any?> = emptyMap()) = ha()?.callService(s, mapOf("entity_id" to p.id) + extra)
                Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    // previous / play / next stay left to right on a mirrored screen (transport, see Rtl.kt)
                    LeftToRight {
                        Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                            BigButton("⏮", look) { svc("media_player.media_previous_track") }
                            BigButton(if (p.state == "playing") "⏸" else "▶", look, Modifier.focusRequester(first), primary = true) { svc("media_player.media_play_pause") }
                            BigButton("⏭", look) { svc("media_player.media_next_track") }
                        }
                    }
                    Spacer(Modifier.width(24.dp))
                    BigButton("−", look) { svc("media_player.volume_down") }
                    T("${((p.attrs["volume_level"] as? Number)?.toDouble()?.times(100))?.toInt() ?: "–"}%", 20, look.sub)
                    BigButton("+", look) { svc("media_player.volume_up") }
                    Spacer(Modifier.width(24.dp))
                    val shuffle = p.attrs["shuffle"] == true
                    BigButton("⤮", look, highlight = shuffle) { svc("media_player.shuffle_set", mapOf("shuffle" to !shuffle)) }
                }
                Spacer(Modifier.height(36.dp))
                T(stringResource(R.string.music_speakers), 14, look.sub, FontWeight.Medium)
                Spacer(Modifier.height(10.dp))
                val group = groupOf(p)
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    for (id in cfg.music_players) {
                        val sp = states[id] ?: continue
                        val inGroup = id in group
                        val leader = id == p.id
                        Surface(onClick = { if (!leader) { if (inGroup) unjoin(id) else joinHere(p, id) } },
                            shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(14.dp)),
                            colors = ClickableSurfaceDefaults.colors(
                                containerColor = if (inGroup) look.text.copy(alpha = .22f) else look.ink.copy(alpha = .08f),
                                focusedContainerColor = look.text.copy(alpha = .9f), contentColor = look.text, focusedContentColor = look.onInk),
                            border = ClickableSurfaceDefaults.border(border = Border(BorderStroke(1.dp, if (inGroup) look.text.copy(alpha = .5f) else Color.Transparent))),
                            scale = ClickableSurfaceDefaults.scale(focusedScale = 1.05f, pressedScale = 1.05f * PRESSED)) {
                            Column(Modifier.padding(18.dp, 12.dp)) {
                                Text(sp.name.removeSuffix(" Speaker"), fontFamily = LocalLook.current.font, fontWeight = FontWeight.Medium,
                                    fontSize = androidx.compose.ui.unit.TextUnit(19f, androidx.compose.ui.unit.TextUnitType.Sp))
                                Text(stringResource(when { leader -> R.string.music_speaker_playing; inGroup -> R.string.music_speaker_joined; else -> R.string.music_speaker_join }), fontFamily = LocalLook.current.font,
                                    fontSize = androidx.compose.ui.unit.TextUnit(14f, androidx.compose.ui.unit.TextUnitType.Sp))
                            }
                        }
                    }
                }
                if (cfg.music_player.isNotEmpty() && cfg.music_player != p.id) {
                    Spacer(Modifier.height(16.dp))
                    HeroButton(stringResource(R.string.music_move_here), look) {
                        TvActions.run("music_here", mapOf("source" to p.id, "target" to cfg.music_player))
                    }
                }
                Spacer(Modifier.height(18.dp))
                T(stringResource(R.string.hint_back_close), 14, look.sub)
            }
        }
    }
}

/**
 * The speaker's progress line and times. Its own scope: the 1 s tick recomposes only this, not
 * the whole Now playing pane (art, transport, the speaker chips) once a second under the remote.
 */
@Composable
private fun SpeakerProgress(p: EntityState, look: Look) {
    val now = rememberTick(1000)
    Column {
        // live position: HA sends position + when it was measured
        val dur = (p.attrs["media_duration"] as? Number)?.toLong()
        val pos0 = (p.attrs["media_position"] as? Number)?.toDouble()
        val at = (p.attrs["media_position_updated_at"] as? String)?.let { runCatching { OffsetDateTime.parse(it).toInstant().toEpochMilli() }.getOrNull() }
        if (dur != null && dur > 0 && pos0 != null) {
            val pos = (pos0 + if (p.state == "playing" && at != null) (now - at) / 1000.0 else 0.0).toLong().coerceIn(0, dur)
            Spacer(Modifier.height(28.dp))
            Box(Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(50)).background(look.ink.copy(alpha = .15f))) {
                // scaled in the draw phase (MOT-1): a fraction width re-measured the line every second
                Box(Modifier.fillMaxSize().graphicsLayer {
                    scaleX = (pos.toFloat() / dur).coerceIn(0f, 1f)
                    transformOrigin = androidx.compose.ui.graphics.TransformOrigin(0f, .5f)
                }.background(look.text))
            }
            // the line fills from the left in every language (transport), so its times keep their sides
            LeftToRight {
                Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
                    T(mmss(pos), 16, look.sub); Spacer(Modifier.weight(1f)); T("-" + mmss(dur - pos), 16, look.sub)
                }
            }
        }
    }
}

@Composable
private fun BigButton(label: String, look: Look, modifier: Modifier = Modifier, primary: Boolean = false, highlight: Boolean = false, onClick: () -> Unit) {
    Surface(onClick = onClick, modifier = modifier.spokenButton(spoken(label), on = highlight.takeIf { it }), shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
        colors = ClickableSurfaceDefaults.colors(
            // primary is bigger, not white: a white Play button looked focused all the time
            containerColor = when { primary -> look.text.copy(alpha = .22f); highlight -> look.text.copy(alpha = .3f); else -> look.ink.copy(alpha = .1f) },
            focusedContainerColor = look.accent, contentColor = look.text, focusedContentColor = look.onAccent),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.1f, pressedScale = 1.1f * PRESSED)) {
        Box(Modifier.size(if (primary) 84.dp else 64.dp), contentAlignment = Alignment.Center) {
            Text(label, fontFamily = LocalLook.current.font, fontSize = androidx.compose.ui.unit.TextUnit(if (primary) 34f else 26f, androidx.compose.ui.unit.TextUnitType.Sp))
        }
    }
}


/**
 * Panes that stay composed after their first showing: all are measured (cheap unless they
 * changed), only [current] is placed. An unplaced pane draws nothing and can't take the
 * highlight (focus search only considers placed nodes), so switching back is one layout pass.
 * [warm]: panes composed ahead, one at a time while the remote is idle, so even a first switch
 * finds its pane ready.
 */
@Composable
fun KeptPanes(current: String, warm: List<String> = emptyList(), content: @Composable (String) -> Unit) {
    val shown = remember { mutableStateListOf<String>() }
    if (current !in shown) shown.add(current)
    LaunchedEffect(warm) {
        for (k in warm) {
            kotlinx.coroutines.delay(400)
            while (RemoteUse.active()) kotlinx.coroutines.delay(400)
            if (k !in shown) shown.add(k)
        }
    }
    androidx.compose.ui.layout.Layout(content = {
        shown.forEach { k -> key(k) { Box { content(k) } } }
    }) { measurables, constraints ->
        val placeables = measurables.map { it.measure(constraints) }
        val p = placeables.getOrNull(shown.indexOf(current))
        // as big as the pane showing (a pane that fills its space, fills it)
        layout(p?.width ?: constraints.minWidth, p?.height ?: constraints.minHeight) { p?.place(0, 0) }
    }
}
