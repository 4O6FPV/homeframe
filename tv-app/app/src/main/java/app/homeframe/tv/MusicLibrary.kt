package app.homeframe.tv

import androidx.activity.compose.BackHandler
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.focusProperties
import androidx.compose.foundation.focusGroup
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.*
import coil.compose.AsyncImage
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*

data class MusicItem(val type: String, val uri: String, val name: String, val subtitle: String, val image: String?)

/** Music Assistant through HA (search, library, play) for the TV's music screen. */
object MusicApi {
    private fun ha() = HubService.instance?.ha
    private fun entry() = Repo.bundle.value.config.ma_entry

    private fun parse(o: JsonObject): MusicItem? {
        val uri = o["uri"]?.jsonPrimitive?.contentOrNull ?: return null
        val artists = o["artists"]?.jsonArray?.mapNotNull { it.jsonObject["name"]?.jsonPrimitive?.contentOrNull }.orEmpty()
        val album = o["album"]?.let { runCatching { it.jsonObject["name"]?.jsonPrimitive?.contentOrNull }.getOrNull() }
        val owner = o["owner"]?.jsonPrimitive?.contentOrNull
        return MusicItem(o["media_type"]?.jsonPrimitive?.contentOrNull ?: "track", uri, o["name"]?.jsonPrimitive?.contentOrNull ?: "",
            (listOfNotNull(artists.joinToString(", ").ifEmpty { null }, album, owner)).joinToString(" · "),
            o["image"]?.jsonPrimitive?.contentOrNull)
    }

    suspend fun search(q: String): List<Pair<String, List<MusicItem>>> {
        val r = ha()?.serviceResponse("music_assistant.search", mapOf("config_entry_id" to entry(), "name" to q, "limit" to 12)) ?: return emptyList()
        return listOf("playlists" to "Playlists", "artists" to "Artists", "albums" to "Albums", "tracks" to "Songs", "radio" to "Radio")
            .mapNotNull { (k, label) -> r[k]?.jsonArray?.mapNotNull { parse(it.jsonObject) }?.takeIf { it.isNotEmpty() }?.let { label to it } }
    }

    @Volatile var lastPlaylists: List<MusicItem>? = null

    suspend fun playlists(): List<MusicItem> {
        val r = ha()?.serviceResponse("music_assistant.get_library", mapOf("config_entry_id" to entry(), "media_type" to "playlist",
            "limit" to 60, "order_by" to "last_played")) ?: return emptyList()
        return r["items"]?.jsonArray?.mapNotNull { parse(it.jsonObject) }.orEmpty().also {
            if (it.isNotEmpty()) {
                // the covers too, at the size the pane draws them: Playlists opens with its art in place
                if (it != lastPlaylists) Images.preloadCovers(Repo.appContext, it.mapNotNull { m -> m.image })
                lastPlaylists = it
            }
        }
    }

    /** Nothing to play on (no speaker set, none in the house): nothing is sent. */
    fun play(item: MusicItem, player: String, enqueue: String = "replace") =
        if (player.isBlank()) null else ha()?.callService("music_assistant.play_media", mapOf("entity_id" to player, "media_id" to item.uri,
            "media_type" to item.type, "enqueue" to enqueue))
}

/** Where OK plays: this room's speaker, else whatever is playing, else the music card's first speaker. */
fun defaultSpeaker(cfg: TvConfig, states: Map<String, EntityState>) =
    cfg.music_player.ifEmpty {
        musicLeader(cfg, states)?.id
            ?: cfg.music_players.firstOrNull { id -> states[id]?.let { !isTvAudio(it) } == true }.orEmpty()
    }


@Composable
fun MusicCard(item: MusicItem, look: Look, width: Int = 180, onClick: () -> Unit, onMenu: () -> Unit, modifier: Modifier = Modifier) {
    var focused by remember { mutableStateOf(false) }
    Column(Modifier.width(width.dp)) {
        Surface(onClick = onClick, onLongClick = onMenu,
            modifier = modifier.size(width.dp).onFocusChanged { focused = it.isFocused },
            shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(if (item.type == "artist") 50 else 12)),
            colors = ClickableSurfaceDefaults.colors(containerColor = look.surface, focusedContainerColor = look.surface),
            border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(3.dp), look.accent))),
            scale = ClickableSurfaceDefaults.scale(focusedScale = 1.06f, pressedScale = 1.06f * PRESSED)) {
            if (item.image != null) {
                val ctx = androidx.compose.ui.platform.LocalContext.current
                AsyncImage(remember(item.image) { Images.cover(ctx, item.image) }, item.name, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            }
            else Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { QuickIcon("music", look.sub, 48.dp) }
        }
        T(item.name, 17, if (focused) look.text else look.text.copy(alpha = .85f), FontWeight.Medium, Modifier.padding(top = 8.dp))
        if (item.subtitle.isNotEmpty()) T(item.subtitle, 14, look.sub)
    }
}

/** Long press on a playlist / album / song: where and how to play it. */
@Composable
fun MusicItemMenu(item: MusicItem, look: Look, sessionOnly: Boolean = false, onDismiss: () -> Unit) {
    val states = Repo.states.collectAsState().value
    val cfg = Repo.bundle.collectAsState().value.config
    val here = defaultSpeaker(cfg, states)
    val mode = MusicMode.session.collectAsState().value?.takeIf { it.active }
    val access = Repo.bundle.collectAsState().value.access
    if (!access.full) {
        // a guest's TV (#106, as the walls, #67): a song into music mode's queue, nothing else
        val adds = MusicModeLogic.guestAdds(item.type, access)
        TileMenu(item.name, look, when {
            mode == null -> listOf(MenuItem("Music is not playing right now. Your host can start it.") {})
            adds.isEmpty() -> listOf(MenuItem(if (access.canAdd) "Guests can add songs one at a time" else "Music is not available on this screen") {})
            else -> adds.map { a -> if (a == "next") MenuItem("Play next") { MusicMode.play(item.uri, "next") }
                                    else MenuItem("Add to queue") { MusicMode.play(item.uri, "add") } }
        }, onDismiss = onDismiss)
        return
    }
    if (sessionOnly && mode != null) {
        // from music mode's own search: only into its one queue
        TileMenu(item.name, look, listOf(
            MenuItem("Play now") { MusicMode.play(item.uri, "play") },
            MenuItem("Play next") { MusicMode.play(item.uri, "next") },
            MenuItem("Add to the queue") { MusicMode.play(item.uri, "add") },
        ), onDismiss = onDismiss)
        return
    }
    val items = buildList {
        // music mode is on: into its one queue, every room in it
        if (mode != null) {
            add(MenuItem("Play in music mode") { MusicMode.play(item.uri, "replace") })
            add(MenuItem("Play next in music mode") { MusicMode.play(item.uri, "next") })
            add(MenuItem("Add to the music mode queue") { MusicMode.play(item.uri, "add") })
        }
        add(MenuItem("Play here") { MusicApi.play(item, here) })
        if (item.type == "track" || item.type == "album") {
            add(MenuItem("Play next") { MusicApi.play(item, here, "next") })
            add(MenuItem("Add to the queue") { MusicApi.play(item, here, "add") })
        }
        for (p in cfg.music_players) if (p != here) states[p]?.let { sp ->
            add(MenuItem("Play in ${sp.name.removeSuffix(" Speaker")}") { MusicApi.play(item, p) })
        }
    }
    TileMenu(item.name, look, items, onDismiss = onDismiss)
}

@Composable
fun PlaylistsPane(look: Look) {
    val states by Repo.states.collectAsState()
    val cfg = Repo.bundle.collectAsState().value.config
    // the last list at once (no empty pane while it reloads), refreshed behind it
    var lists by remember { mutableStateOf(MusicApi.lastPlaylists) }
    var menu by remember { mutableStateOf<MusicItem?>(null) }
    val ha by Repo.haConnected.collectAsState()
    LaunchedEffect(ha) { if (ha) lists = MusicApi.playlists() }
    val l = lists
    when {
        !ha && l == null -> T("Home Assistant isn't connected. Playlists come back as soon as it is.", 22, look.sub)
        l == null -> Row(horizontalArrangement = Arrangement.spacedBy(22.dp), modifier = Modifier.padding(12.dp)) {
            repeat(6) { Column { Skeleton(Modifier.size(190.dp)); Spacer(Modifier.height(10.dp)); Skeleton(Modifier.width(140.dp).height(18.dp), 6) } }
        }
        l.isEmpty() -> T("No playlists in Music Assistant yet", 22, look.sub)
        else -> LazyVerticalGrid(GridCells.Adaptive(190.dp), horizontalArrangement = Arrangement.spacedBy(22.dp),
            verticalArrangement = Arrangement.spacedBy(26.dp), contentPadding = PaddingValues(12.dp)) {
            items(l.distinctBy { it.uri }, key = { it.uri }) { item ->
                // OK asks where and how (play / next / queue), the same menu as holding OK: nothing hides behind a long press
                MusicCard(item, look, onClick = { menu = item }, onMenu = { menu = item })
            }
        }
    }
    menu?.let { MusicItemMenu(it, look) { menu = null } }
}

/**
 * Search. The box is a button: the D-pad passes over it (it never holds focus or opens the
 * keyboard by itself); OK opens the TV's keyboard (with its mic); the keyboard's search key,
 * Back, Up or Down end typing. [musicMode]: OK on a result asks play now / next / add to the
 * music mode queue. [start]: the box's focus handle, for whoever opens this.
 */
@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
@Composable
fun SearchPane(look: Look, musicMode: Boolean = false, start: FocusRequester? = null) {
    val states by Repo.states.collectAsState()
    val cfg = Repo.bundle.collectAsState().value.config
    val scope = rememberCoroutineScope()
    var query by remember { mutableStateOf("") }
    var results by remember { mutableStateOf<List<Pair<String, List<MusicItem>>>?>(null) }
    var busy by remember { mutableStateOf(false) }
    var menu by remember { mutableStateOf<MusicItem?>(null) }
    val field = remember { FocusRequester() }
    val box = start ?: remember { FocusRequester() }
    var editing by remember { mutableStateOf(false) }
    var boxFocused by remember { mutableStateOf(false) }
    // after typing: focus back on the box, then on along [then] (Up/Down that ended it)
    var after by remember { mutableStateOf<Pair<Int, FocusDirection?>?>(null) }
    val focusManager = LocalFocusManager.current
    // Focus always moves straight from the box to the field and back (both are on screen while typing):
    // a focused thing simply vanishing let the Music screen's tabs take focus, which closed this pane.
    fun stop(then: FocusDirection? = null) {
        runCatching { box.requestFocus() }
        editing = false; after = (after?.first ?: 0) + 1 to then
    }
    val firstResult = remember { FocusRequester() }
    val resultsState = androidx.compose.foundation.lazy.rememberLazyListState()
    var toResults by remember { mutableStateOf(false) }
    // the keyboard's search key: the results take the highlight once they are there (never the tabs meanwhile)
    fun go() { if (query.isBlank()) return; busy = true; toResults = true; scope.launch { results = MusicApi.search(query.trim()); busy = false } }
    // Voice search (VoiceSearch): the room's speaker listens once on the mic button (or the
    // remote's Search key); the words go in the box and search. Only where this room has one.
    val voiceOn = cfg.voice_search
    var listening by remember { mutableStateOf<kotlinx.coroutines.Job?>(null) }
    var voiceNote by remember { mutableStateOf("") }
    fun listen() {
        listening?.let { it.cancel(); VoiceSearch.cancel(); listening = null; voiceNote = "Stopped listening"; return }
        voiceNote = "Listening… say a song, artist or album  ·  OK to stop"
        listening = scope.launch {
            val heard = VoiceSearch.listen()
            listening = null
            when (heard) {
                is VoiceSearch.Heard.Words -> { voiceNote = ""; query = heard.text; go() }
                is VoiceSearch.Heard.Failed -> voiceNote = heard.message
                VoiceSearch.Heard.Stopped -> voiceNote = "Stopped listening"
            }
        }
    }
    if (voiceOn) {
        DisposableEffect(Unit) { VoiceSearch.panesOpen++; onDispose { VoiceSearch.panesOpen--; if (listening != null) VoiceSearch.cancel() } }
        LaunchedEffect(Unit) { VoiceSearch.keyPresses.collect { listen() } }
    }
    BackHandler(enabled = listening != null) { listen() }
    // Up/Down never leave this pane by themselves: with no results below, Down from the box stays put
    // instead of landing on the Music screen's tabs (which would switch the pane away)
    Column(Modifier.focusProperties {
        exit = { d -> if (d == FocusDirection.Up || d == FocusDirection.Down) FocusRequester.Cancel else FocusRequester.Default }
    }.focusGroup()) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.weight(1f)) {
            Surface(onClick = { editing = true }, modifier = Modifier.fillMaxWidth().focusRequester(box).onFocusChanged { boxFocused = it.hasFocus },
                shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(14.dp)),
                colors = ClickableSurfaceDefaults.colors(containerColor = if (boxFocused) look.ink else look.ink.copy(alpha = .08f),
                    contentColor = if (boxFocused) look.onInk else look.text,
                    focusedContainerColor = look.ink, focusedContentColor = look.onInk),
                border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(3.dp), look.accent))),
                scale = ClickableSurfaceDefaults.scale(focusedScale = 1.01f, pressedScale = 1.01f * PRESSED)) {
                Row(Modifier.padding(20.dp, 14.dp), verticalAlignment = Alignment.CenterVertically) {
                    // short enough for music mode's narrow pane (the long one was cut off mid-word there)
                    Text(query.ifEmpty { "Search music" }, Modifier.weight(1f), maxLines = 1,
                        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                        style = TextStyle(fontSize = 26.sp, fontFamily = LocalLook.current.font), color = if (query.isEmpty()) LocalContentColor.current.copy(alpha = .65f) else LocalContentColor.current)
                    Text("OK  type", style = TextStyle(fontSize = 16.sp, fontFamily = LocalLook.current.font), color = LocalContentColor.current.copy(alpha = .65f))
                }
            }
            // The TV's own keyboard (with its mic button) opens while this has focus; drawn over the box
            if (editing) BasicTextField(query, { query = it }, singleLine = true,
                textStyle = TextStyle(color = look.text, fontSize = 26.sp, fontFamily = LocalLook.current.font),
                cursorBrush = SolidColor(look.accent),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { go(); stop() }),
                modifier = Modifier.fillMaxWidth().focusRequester(field)
                    .onPreviewKeyEvent { e ->
                        // Up / Down always leave the box (it never traps the D-pad)
                        val dir = when (e.key) { Key.DirectionUp -> FocusDirection.Up; Key.DirectionDown -> FocusDirection.Down; else -> return@onPreviewKeyEvent false }
                        if (e.type == KeyEventType.KeyDown) stop(dir)
                        true
                    }
                    .clip(RoundedCornerShape(14.dp)).background(if (look.themed) look.cardFocused else Color(0xFF2A2E36)).padding(20.dp, 14.dp),
                decorationBox = { inner -> Box { if (query.isEmpty()) T("Type or use the mic…", 26, look.sub); inner() } })
        }
            if (voiceOn) {
                Spacer(Modifier.width(14.dp))
                MicButton(listening != null, look) { listen() }
            }
        }
        if (voiceNote.isNotEmpty()) T(voiceNote, 18, if (listening != null) look.accentText else look.sub, modifier = Modifier.padding(top = 10.dp))
        Spacer(Modifier.height(20.dp))
        val r = results
        when {
            busy -> PosterSkeletons(6, 150)
            r == null -> T(when {
                               musicMode && !MusicMode.access().full -> "OK on the box to type. OK on a song to add it to the queue."
                               musicMode && voiceOn -> "OK on the box to type, or the 🎤 to ask the speaker. OK on a result: play now, next, or add to the queue."
                               musicMode -> "OK on the box to type (or the keyboard's mic). OK on a result: play now, next, or add to the queue."
                               voiceOn -> "OK on the box to type, or the 🎤 to ask the speaker in this room."
                               else -> "OK on the box to type, or use the mic on the keyboard."
                           }, 18, look.sub, maxLines = 2)
            r.isEmpty() -> T("Nothing found for “$query”", 20, look.sub)
            // a row scrolled half under the box is hidden rather than shown cut (hiddenWhenCut, as Search does)
            else -> LazyColumn(state = resultsState, verticalArrangement = Arrangement.spacedBy(22.dp)) {
                items(r, key = { it.first }) { (label, list) ->
                    val firstRow = label == r.first().first
                    Column(Modifier.hiddenWhenCut(resultsState, label)) {
                        T(label.uppercase(), 15, look.sub, FontWeight.Medium, Modifier.padding(bottom = 10.dp))
                        LazyRow(horizontalArrangement = Arrangement.spacedBy(20.dp), contentPadding = PaddingValues(6.dp)) {
                            val shown = list.distinctBy { it.uri }
                            items(shown.size) { i ->
                                val item = shown[i]
                                MusicCard(item, look, width = 160, onClick = { menu = item }, onMenu = { menu = item },
                                    modifier = if (firstRow && i == 0) Modifier.focusRequester(firstResult) else Modifier)
                            }
                        }
                    }
                }
            }
        }
    }
    BackHandler(enabled = editing) { stop() }
    OnKeyboardHidden(editing) { if (editing) stop() }
    LaunchedEffect(editing) { if (editing) { kotlinx.coroutines.delay(30); runCatching { field.requestFocus() } } }
    LaunchedEffect(after) {
        val (_, then) = after ?: return@LaunchedEffect
        kotlinx.coroutines.delay(60)
        if (then != null) { kotlinx.coroutines.delay(60); focusManager.moveFocus(then) }
    }
    LaunchedEffect(results, busy) {
        if (toResults && !busy && !results.isNullOrEmpty()) { kotlinx.coroutines.delay(120); runCatching { firstResult.requestFocus() }; toResults = false }
        else if (toResults && !busy) toResults = false
    }
    menu?.let { MusicItemMenu(it, look, sessionOnly = musicMode) { menu = null } }
}

/** The music search's mic: OK asks the room's speaker to listen; OK again stops it. */
@Composable
private fun MicButton(listening: Boolean, look: Look, onClick: () -> Unit) {
    var focused by remember { mutableStateOf(false) }
    Surface(onClick = onClick, modifier = Modifier.onFocusChanged { focused = it.hasFocus }
            .spokenButton(spoken(if (listening) "■  Stop" else "🎤  Ask")),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(14.dp)),
        colors = ClickableSurfaceDefaults.colors(
            containerColor = if (listening) look.accent else look.ink.copy(alpha = .08f),
            contentColor = if (listening) look.onAccent else look.text,
            focusedContainerColor = if (listening) look.accent else look.ink, focusedContentColor = if (listening) look.onAccent else look.onInk),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(3.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f, pressedScale = 1.04f * PRESSED)) {
        Text(if (listening) "■  Stop" else "🎤  Ask", Modifier.padding(22.dp, 14.dp),
            style = TextStyle(fontSize = 24.sp, fontFamily = LocalLook.current.font, fontWeight = FontWeight.Medium))
    }
}
