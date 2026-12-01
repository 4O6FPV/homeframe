package app.homeframe.tv

import android.content.Intent
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.ui.focus.focusProperties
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
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.*
import coil.compose.AsyncImage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import org.json.JSONObject

/** One search across Plex, music and YouTube. The mic button uses the room's voice satellite. */
object Search {
    /** A query that arrived by voice (the brain sends "search" with the words). */
    val pending = MutableStateFlow("")
    private val prefs get() = Repo.appContext.getSharedPreferences("search", android.content.Context.MODE_PRIVATE)

    fun recent(): List<String> = prefs.getString("recent", "").orEmpty().split('\n').filter { it.isNotBlank() }
    fun remember(q: String) {
        if (Demo.active) return   // the demo's searches stay out of the TV's own history
        val list = (listOf(q) + recent().filterNot { it.equals(q, true) }).take(8)
        prefs.edit().putString("recent", list.joinToString("\n")).apply()
    }
    fun clearRecent() = prefs.edit().remove("recent").apply()
    private val http = OkHttpClient.Builder().addInterceptor(DemoNet).build()

    /** Plex results through the house's own search script (hook tv_plex_search), which sends
     *  them to the hub as feed search-<id> (PlexSource; HA's /local/homeframe/search/<id>.json
     *  before); none without it. */
    suspend fun plex(q: String): List<Map<String, Any?>> {
        if (!TvActions.available(Repo.bundle.value.config, "plex_search")) return emptyList()
        val id = java.util.UUID.randomUUID().toString().replace("-", "").take(16)
        if (!TvActions.run("plex_search", mapOf("query" to q, "id" to id))) return emptyList()
        repeat(24) {
            delay(500)
            val body = withContext(Dispatchers.IO) {
                PlexSource.feed(http, "search-$id", "/local/homeframe/search/$id.json")
            } ?: return@repeat
            val a = JSONObject(body).optJSONArray("results") ?: return emptyList()
            return (0 until a.length()).map { i ->
                val o = a.getJSONObject(i); o.keys().asSequence().associateWith { k -> o.get(k).takeIf { it != JSONObject.NULL } }
            }
        }
        return emptyList()
    }
}

@Composable
fun SearchScreen(look: Look, activity: HomeActivity) {
    val ctx = LocalContext.current
    val scope = rememberCoroutineScope()
    val states by Repo.states.collectAsState()
    val cfg = Repo.bundle.collectAsState().value.config
    val machine = states[cfg.entities.plex_new]?.attrs?.get("machine_id") as? String
    var query by remember { mutableStateOf("") }
    var plex by remember { mutableStateOf<List<Map<String, Any?>>?>(null) }
    var music by remember { mutableStateOf<List<Pair<String, List<MusicItem>>>?>(null) }
    var searched by remember { mutableStateOf("") }
    // "Ask the speaker": the room's satellite listens once, bounded by the server (VoiceSearch,
    // /api/voice/listen: ends at the first pause, 4 s on silence, 8 s at most). It used to run the
    // house's listen script, a full voice-assistant listen that ran ~18 s on silence and searched
    // for whatever the speech-to-text made of the room (2026-11-27).
    var listening by remember { mutableStateOf<kotlinx.coroutines.Job?>(null) }
    var voiceNote by remember { mutableStateOf("") }
    val field = remember { FocusRequester() }
    val box = remember { FocusRequester() }
    var fieldFocused by remember { mutableStateOf(false) }
    var boxFocused by remember { mutableStateOf(false) }
    var refocus by remember { mutableIntStateOf(0) }
    // the keyboard only comes up once you press OK on the box: opening Search used to
    // throw it over half the screen straight away
    var typing by remember { mutableStateOf(false) }
    var recent by remember { mutableStateOf(Search.recent()) }
    // Down from the full-width box goes to the first recent search, not the one nearest its middle
    val firstRecent = remember { FocusRequester() }
    // What the speaker heard is kept in Recent only once it found something: a mishearing (or
    // the speech-to-text's "We'll be right back" on a silent room) stayed there for good (2026-11-27).
    fun go(q: String, voice: Boolean = false) {
        val t = q.trim(); if (t.isEmpty()) return
        query = t; searched = t; plex = null; music = null; typing = false
        if (!voice) { Search.remember(t); recent = Search.recent() }
        val p = scope.launch { plex = Search.plex(t) }
        val m = scope.launch { music = MusicApi.search(t) }
        if (voice) scope.launch {
            p.join(); m.join()
            if (searched == t && (!plex.isNullOrEmpty() || music.orEmpty().any { it.second.isNotEmpty() })) { Search.remember(t); recent = Search.recent() }
        }
    }
    val pending by Search.pending.collectAsState()
    var byVoice by remember { mutableStateOf(false) }
    val resultsFocus = remember { FocusRequester() }
    LaunchedEffect(pending) { if (pending.isNotEmpty()) { byVoice = true; go(pending, voice = true); Search.pending.value = "" } }
    fun listen() {
        listening?.let { it.cancel(); VoiceSearch.cancel(); listening = null; voiceNote = "Stopped listening"; return }
        voiceNote = "Listening… say a title, an artist or a song  ·  OK to stop"
        listening = scope.launch {
            val heard = VoiceSearch.listen()
            listening = null
            when (heard) {
                is VoiceSearch.Heard.Words -> { voiceNote = ""; byVoice = true; go(heard.text, voice = true) }
                is VoiceSearch.Heard.Failed -> voiceNote = heard.message
                VoiceSearch.Heard.Stopped -> voiceNote = "Stopped listening"
            }
        }
    }
    if (cfg.voice_search) {
        DisposableEffect(Unit) { VoiceSearch.panesOpen++; onDispose { VoiceSearch.panesOpen--; if (listening != null) VoiceSearch.cancel() } }
        LaunchedEffect(Unit) { VoiceSearch.keyPresses.collect { listen() } }
    }
    androidx.activity.compose.BackHandler(enabled = listening != null) { listen() }

    Column(Modifier.fillMaxSize().background(look.veil(.7f)).padding(horizontal = SAFE_X, vertical = SAFE_Y)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            // DPAD-3: focused, the box turns white with dark text, a 3 dp accent ring and a little
            // growth (it was a 2 dp outline on a barely lighter grey: hard to see from the sofa)
            // The box is always there and the field is drawn over it while typing (as the music search does):
            // the highlight can always go back to the box (DPAD-7: Back on the keyboard, then Back leaves)
            Box(Modifier.weight(1f)) {
            Surface(onClick = { typing = true }, modifier = Modifier.fillMaxWidth().focusRequester(box).onFocusChanged { boxFocused = it.isFocused }
                .focusProperties { down = if (searched.isEmpty() && recent.isNotEmpty()) firstRecent else FocusRequester.Default },
                shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(16.dp)),
                colors = ClickableSurfaceDefaults.colors(containerColor = look.ink.copy(alpha = .08f), contentColor = look.text,
                    focusedContainerColor = look.ink, focusedContentColor = look.onInk),
                border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(3.dp), look.accent))),
                scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
                Text(query.ifEmpty { "Search movies, shows, music…" }, Modifier.padding(22.dp, 16.dp).graphicsLayer { alpha = if (typing) 0f else 1f }, maxLines = 1,
                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
                    style = TextStyle(fontSize = 28.sp, fontFamily = LocalLook.current.font),
                    color = if (query.isEmpty()) LocalContentColor.current.copy(alpha = .65f) else LocalContentColor.current)
            }
            if (typing) BasicTextField(query, { query = it }, singleLine = true,
                textStyle = TextStyle(color = look.text, fontSize = 28.sp, fontFamily = LocalLook.current.font),
                cursorBrush = SolidColor(look.accent),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                keyboardActions = KeyboardActions(onSearch = { go(query) }),
                modifier = Modifier.fillMaxWidth().focusRequester(field).onFocusChanged {
                    val was = fieldFocused; fieldFocused = it.isFocused
                    // the keyboard closed and took the highlight off the field with it (Compose moves it on,
                    // to the recent searches): back to the box. A D-pad press that left it is left alone.
                    if (was && !it.isFocused && typing) { typing = false; if (System.currentTimeMillis() - HomeFocus.lastKeyAt > 400) refocus++ }
                }
                    .clip(RoundedCornerShape(16.dp)).background(if (look.themed) (if (fieldFocused) look.cardFocused else look.glassFill)
                        else if (fieldFocused) Color(0xFF2F333B) else Color(0xFF22252B))
                    .then(if (fieldFocused) Modifier.border(look.ring(3.dp), look.accent, RoundedCornerShape(16.dp)) else Modifier)
                    .padding(22.dp, 16.dp),
                decorationBox = { inner -> Box { if (query.isEmpty()) T("Search movies, shows, music…", 28, look.sub); inner() } })
            }
            // no mic on the remotes: the room's voice satellite listens instead (config.voice_search)
            if (cfg.voice_search) {
                Spacer(Modifier.width(16.dp))
                HeroButton(if (listening != null) "■  Stop listening" else "🎤  Ask the speaker", look, primary = listening != null) { listen() }
            }
        }
        if (voiceNote.isNotEmpty()) T(voiceNote, 20, if (listening != null) look.accentText else look.sub, modifier = Modifier.padding(top = 12.dp))
        Spacer(Modifier.height(24.dp))
        if (searched.isEmpty()) {
            T("Press OK on the box to type, or ask the speaker in this room.", 20, look.sub)
            if (recent.isNotEmpty()) {
                Spacer(Modifier.height(28.dp))
                Section("Recent", look) {
                    // its ends hold (Right off "Clear" went up to the speaker button)
                    LazyRow(Modifier.rowEdges(), horizontalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(4.dp)) {
                        itemsIndexed(recent) { i, r -> HeroButton(r, look, if (i == 0) Modifier.focusRequester(firstRecent) else Modifier) { go(r) } }
                        // the one way to get rid of a search you don't want offered again
                        item { HeroButton("Clear", look) { Search.clearRecent(); recent = emptyList(); runCatching { box.requestFocus() } } }
                    }
                }
            }
            return@Column
        }
        // a row scrolled half under the box is hidden rather than shown as a cut strip (hiddenWhenCut)
        val results = androidx.compose.foundation.lazy.rememberLazyListState()
        LazyColumn(state = results, verticalArrangement = Arrangement.spacedBy(26.dp)) {
            item(key = "plex") {
                Section("In Plex", look, Modifier.hiddenWhenCut(results, "plex")) {
                    val p = plex
                    when {
                        p == null -> PosterSkeletons()
                        p.isEmpty() -> T("Nothing in Plex for “$searched”", 18, look.sub)
                        else -> LazyRow(Modifier.rowEdges(), horizontalArrangement = Arrangement.spacedBy(16.dp), contentPadding = PaddingValues(6.dp)) {
                            items(p.distinctBy { it["rating_key"] }) { it ->
                                PosterTile(it, look) { if (machine != null) Apps.openPlex(ctx, machine, plexKey(it["rating_key"]), expectTitle(it)) }
                            }
                        }
                    }
                }
            }
            item(key = "yt") {
                Section("YouTube", look, Modifier.hiddenWhenCut(results, "yt")) {
                    HeroButton("Search YouTube for “$searched”", look, modifier = Modifier.focusRequester(resultsFocus)) {
                        if (Demo.active) { Demo.wouldNow("YouTube would open on “$searched”"); return@HeroButton }
                        val yt = Intent(Intent.ACTION_SEARCH).setPackage("com.google.android.youtube.tv").putExtra("query", searched)
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                        runCatching { ctx.startActivity(yt) }
                    }
                }
            }
            val m = music
            if (m == null) item(key = "m") { Section("Music", look) { PosterSkeletons(6, 150) } }
            else m.take(3).forEach { (label, list) ->
                item(key = "m-$label") {
                    Section("Music · $label", look, Modifier.hiddenWhenCut(results, "m-$label")) {
                        LazyRow(Modifier.rowEdges(), horizontalArrangement = Arrangement.spacedBy(18.dp), contentPadding = PaddingValues(6.dp)) {
                            items(list.distinctBy { it.uri }.take(10)) { item ->
                                MusicCard(item, look, width = 150, onClick = { MusicApi.play(item, defaultSpeaker(cfg, states)) }, onMenu = {})
                            }
                        }
                    }
                }
            }
        }
    }
    // typed: focus the box (keyboard); spoken: focus the results, no keyboard
    LaunchedEffect(byVoice, searched) {
        delay(150)
        if (searched.isNotEmpty()) runCatching { resultsFocus.requestFocus() } else runCatching { box.requestFocus() }
    }
    LaunchedEffect(typing) { if (typing) { delay(100); runCatching { field.requestFocus() } } }
    // the field goes and the box comes back in its place: the highlight goes with it (the first
    // request can land before the box is attached, and the recent searches took it, 2026-11-27)
    OnKeyboardHidden(typing) { if (typing) { typing = false; refocus++ } }
    LaunchedEffect(refocus) {
        if (refocus == 0) return@LaunchedEffect
        repeat(10) { kotlinx.coroutines.android.awaitFrame(); if (boxFocused) return@LaunchedEffect; runCatching { box.requestFocus() } }
    }
}

@Composable
private fun Section(title: String, look: Look, modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    Column(modifier) {
        T(title.uppercase(), 15, look.sub, FontWeight.Medium, Modifier.padding(bottom = 10.dp))
        content()
    }
}

@Composable
fun PosterTile(it: Map<String, Any?>, look: Look, onClick: () -> Unit) {
    var focused by remember { mutableStateOf(false) }
    Column(Modifier.width(130.dp)) {
        Card(onClick = onClick, modifier = Modifier.width(130.dp).aspectRatio(2f / 3f).onFocusChanged { focused = it.isFocused },
            shape = CardDefaults.shape(RoundedCornerShape(10.dp)), scale = CardDefaults.scale(focusedScale = 1.08f, pressedScale = 1.08f * PRESSED),
            border = CardDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
            colors = CardDefaults.colors(containerColor = look.surface)) {
            (it["poster"] as? String)?.takeIf { p -> p.isNotEmpty() }?.let { p ->
                AsyncImage(plexPic(p), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            }
        }
        T(it["title"] as? String ?: "", 15, if (focused) look.text else look.sub, FontWeight.Medium, Modifier.padding(top = 6.dp))
        (it["episode"] as? String)?.let { ep -> T("Next: $ep", 13, look.sub) }
    }
}
