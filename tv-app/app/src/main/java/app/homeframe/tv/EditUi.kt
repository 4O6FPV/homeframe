package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.animateScrollBy
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.*
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.tv.material3.*
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

// -- saving edits made on the TV -------------------------------------------------------
private fun saveFavorites(list: List<Favorite>) = Repo.patchConfig(buildJsonObject {
    put("favorites", JsonArray(list.map { f -> buildJsonObject { put("package", f.`package`); put("icon", f.icon) } }))
})
private fun saveHidden(list: List<String>) = Repo.patchConfig(buildJsonObject {
    put("hidden_apps", JsonArray(list.map { JsonPrimitive(it) }))
})

data class MenuItem(val label: String, val action: () -> Unit)

/**
 * A small focusable menu (long-press OK or Menu on a tile). Back closes it. [focus] is the item
 * the highlight starts on: a confirmation starts on its "Cancel", so what it confirms takes a
 * deliberate move and OK, never a stray second press.
 */
@Composable
fun TileMenu(title: String, look: Look, items: List<MenuItem>, focus: Int = 0, onDismiss: () -> Unit) {
    val start = remember { FocusRequester() }
    val initial = focus.coerceIn(0, (items.size - 1).coerceAtLeast(0))
    // A dialog is its own window: re-apply the 1920x1080 design scale inside it.
    Dialog(onDismissRequest = onDismiss) { DesignCanvas {
        Column(Modifier.widthIn(min = 420.dp, max = 640.dp).clip(RoundedCornerShape(look.r(20))).background(look.sheet(Color(0xF2141820))).padding(24.dp)) {
            T(title, 26, look.text, FontWeight.Medium, Modifier.padding(bottom = 12.dp), maxLines = 2)
            items.forEachIndexed { i, it ->
                // A full-width item is highlighted by its fill, not by growing: scaled up it
                // ran past the dialog's edges.
                Surface(onClick = { onDismiss(); it.action() },
                    modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp).then(if (i == initial) Modifier.focusRequester(start) else Modifier),
                    shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
                    scale = ClickableSurfaceDefaults.scale(focusedScale = 1f, pressedScale = 1f * PRESSED),
                    colors = ClickableSurfaceDefaults.colors(containerColor = Color.Transparent, focusedContainerColor = look.ink.copy(alpha = .14f))) {
                    T(it.label, 22, look.text, modifier = Modifier.padding(16.dp, 12.dp))
                }
            }
        }
    } }
    LaunchedEffect(Unit) { runCatching { start.requestFocus() } }
}

private fun appInfo(ctx: android.content.Context, pkg: String) = runCatching {
    ctx.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$pkg")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
}

private val ICON_STYLES = listOf("glyph" to R.string.icon_themed, "banner" to R.string.icon_banner, "custom" to R.string.icon_custom)

/**
 * The favorites row, Google-launcher style: long-press OK (or Menu) on an app for
 * Move / Remove / Icon style / App info. Move mode: left/right slides the tile,
 * OK or Back puts it down (and saves).
 */
@Composable
fun AppRow(cfg: TvConfig, look: Look, activity: HomeActivity, first: FocusRequester, arr: TvArrangement = TvArrangement()) {
    val ctx = LocalContext.current
    val bundle by Repo.bundle.collectAsState()
    var favs by remember(cfg.favorites) { mutableStateOf(cfg.favorites.filter { Apps.isInstalled(ctx, it.`package`) }) }
    var moving by remember { mutableStateOf<String?>(null) }
    // Saving a move re-renders the row (the hub echoes the new order): put the highlight
    // back on the tile that moved, or it lands on the first app.
    var justMoved by remember { mutableStateOf<String?>(null) }
    var menuFor by remember { mutableStateOf<Favorite?>(null) }
    // One focus handle per app (not per position), so focus follows a tile as it moves.
    val requesters = remember { mutableMapOf<String, FocusRequester>() }
    fun req(pkg: String) = requesters.getOrPut(pkg) { FocusRequester() }
    val listState = rememberLazyListState()
    val mem = remember(listState) { RowMemory(listState) }
    fun Modifier.kept(item: String, key: String) = onFocusChanged { if (it.isFocused) mem.saw(item, key) }

    fun persist() {
        // keep favorites that aren't installed on this TV (other TVs may have them) in their places
        val installed = favs.map { it.`package` }.toSet()
        val rest = cfg.favorites.filter { it.`package` !in installed }
        saveFavorites(favs + rest)
    }

    val rtl = isRtl()
    LazyRow(state = listState, horizontalArrangement = Arrangement.spacedBy(arr.rowGap.dp), contentPadding = PaddingValues(vertical = 12.dp, horizontal = SAFE_X),
        modifier = Modifier.rowEdges(enter = { mem.enter() }).onPreviewKeyEvent { e ->
            val m = moving ?: return@onPreviewKeyEvent false
            val i = favs.indexOfFirst { it.`package` == m }
            val finish = e.key in listOf(Key.DirectionCenter, Key.Enter, Key.Back, Key.Escape)
            // Finish on key-UP and swallow it: finishing on key-down let the key-up click
            // (launch) the highlighted app.
            if (finish) { if (e.type == KeyEventType.KeyUp) { justMoved = m; moving = null; persist() }; return@onPreviewKeyEvent true }
            if (e.type != KeyEventType.KeyDown) return@onPreviewKeyEvent true
            // the tile goes the way the arrow points: on a right-to-left screen the row is
            // mirrored, so Left moves it later in the list
            val to = i + Rtl.readingStep(e.key.nativeKeyCode, rtl)
            if (to != i && to in favs.indices) { favs = favs.toMutableList().apply { add(to, removeAt(i)) }; runCatching { req(m).requestFocus() } }
            true
        }) {
        itemsIndexed(favs, key = { _, f -> f.`package` }) { i, f ->
            if (i == 0) HomeFocus.firstKey = "app:${f.`package`}"
            var fm = Modifier.focusRequester(req(f.`package`)).homeFocus("app:${f.`package`}").kept(f.`package`, "app:${f.`package`}")
            if (i == 0) fm = fm.focusRequester(first)
            AppTile(f.`package`, f.icon, look, bundle.custom_icons, fm.onKeyEvent { e ->
                if (e.key == Key.Menu && moving == null) { if (e.type == KeyEventType.KeyUp) menuFor = f; true } else false
            }, moving = moving == f.`package`, arr = arr, onLongClick = { if (moving == null) menuFor = f }) {
                if (moving == null) Apps.launch(ctx, f.`package`)
            }
        }
        if (cfg.cameras.isNotEmpty()) item(key = "_cameras") {
            TextTile(stringResource(R.string.apps_cameras), "cameras", look, (if (favs.isEmpty()) Modifier.focusRequester(first) else Modifier).homeFocus("app:cameras").kept("_cameras", "app:cameras"), arr) {
                Repo.command(Command("", "show_cameras", emptyMap()))
            }
        }
        item(key = "_search") { TextTile(stringResource(R.string.apps_search), "search", look, Modifier.homeFocus("app:search").kept("_search", "app:search"), arr) { activity.screen.value = "search" } }
        item(key = "_all") { TextTile(stringResource(R.string.apps_all), "all_apps", look, Modifier.homeFocus("app:all").kept("_all", "app:all"), arr) { activity.screen.value = "apps" } }
    }
    LaunchedEffect(justMoved, cfg.favorites) {
        val m = justMoved ?: return@LaunchedEffect
        delay(200)
        if (favs.any { it.`package` == m }) runCatching { req(m).requestFocus() }
    }
    if (moving != null) T(stringResource(R.string.apps_move_hint), 18, look.sub, modifier = Modifier.padding(start = SAFE_X, top = 4.dp))

    menuFor?.let { f ->
        val label = Apps.list(ctx).firstOrNull { it.pkg == f.`package` }?.label ?: f.`package`
        val nextStyle = ICON_STYLES[(ICON_STYLES.indexOfFirst { it.first == f.icon } + 1).mod(ICON_STYLES.size)]
        TileMenu(label, look, listOf(
            MenuItem(stringResource(R.string.apps_move)) { moving = f.`package` },
            MenuItem(stringResource(R.string.apps_remove_from_home)) { favs = favs.filter { it != f }; persist() },
            MenuItem(stringResource(R.string.apps_icon_change, stringResource(ICON_STYLES.first { it.first == f.icon }.second), stringResource(nextStyle.second))) {
                favs = favs.map { if (it == f) it.copy(icon = nextStyle.first) else it }; persist()
            },
            MenuItem(stringResource(R.string.apps_info)) { appInfo(ctx, f.`package`) },
        )) { menuFor = null }
    }
}

/** Every app. Long-press (or Menu): Add to home / Remove from home, Hide / Unhide, App info. */
@Composable
fun AllApps(look: Look, activity: HomeActivity) {
    val ctx = LocalContext.current
    val bundle by Repo.bundle.collectAsState()
    val cfg = bundle.config
    var showHidden by remember { mutableStateOf(false) }
    val all = remember { Apps.list(ctx) }
    val apps = all.filter { showHidden || it.pkg !in cfg.hidden_apps }
    var menuFor by remember { mutableStateOf<AppInfo?>(null) }
    val first = remember { FocusRequester() }
    Column(Modifier.fillMaxSize().background(look.veil(.6f)).padding(SAFE_X, SAFE_Y)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            T(stringResource(R.string.apps_all), 32, look.text, FontWeight.Light)
            Spacer(Modifier.weight(1f))
            T(stringResource(R.string.apps_hold_ok), 18, look.sub)
            Spacer(Modifier.width(18.dp))
            if (cfg.hidden_apps.isNotEmpty()) Surface(onClick = { showHidden = !showHidden },
                shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
                colors = ClickableSurfaceDefaults.colors(containerColor = look.surface, focusedContainerColor = look.surface.copy(alpha = .4f))) {
                T(if (showHidden) stringResource(R.string.apps_hide_hidden) else stringResource(R.string.apps_show_hidden, cfg.hidden_apps.size.toString()), 18, look.text, modifier = Modifier.padding(14.dp, 6.dp))
            }
        }
        Spacer(Modifier.height(16.dp))
        LazyVerticalGrid(GridCells.Adaptive(TILE_W), horizontalArrangement = Arrangement.spacedBy(18.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp), contentPadding = PaddingValues(8.dp)) {
            items(apps, key = { it.pkg }) { a ->
                val onHome = cfg.favorites.any { it.`package` == a.pkg }
                Column {
                    AppTile(a.pkg, "glyph", look, emptyList(),
                        (if (a == apps.first()) Modifier.focusRequester(first) else Modifier).onKeyEvent { e ->
                            if (e.key == Key.Menu) { if (e.type == KeyEventType.KeyUp) menuFor = a; true } else false
                        }, onLongClick = { menuFor = a }) { Apps.launch(ctx, a.pkg) }
                    val tags = listOfNotNull(stringResource(R.string.apps_on_home).takeIf { onHome }, stringResource(R.string.apps_hidden).takeIf { a.pkg in cfg.hidden_apps })
                    if (tags.isNotEmpty()) T(tags.joinToString(" · "), 14, look.sub, modifier = Modifier.padding(top = 6.dp, start = 4.dp))
                }
            }
        }
    }
    LaunchedEffect(Unit) { runCatching { first.requestFocus() } }

    menuFor?.let { a ->
        val onHome = cfg.favorites.any { it.`package` == a.pkg }
        val hidden = a.pkg in cfg.hidden_apps
        TileMenu(a.label, look, listOf(
            if (onHome) MenuItem(stringResource(R.string.apps_remove_from_home)) { saveFavorites(cfg.favorites.filter { it.`package` != a.pkg }) }
            else MenuItem(stringResource(R.string.apps_add_to_home)) { saveFavorites(cfg.favorites + Favorite(a.pkg, "banner")) },
            if (hidden) MenuItem(stringResource(R.string.apps_unhide)) { saveHidden(cfg.hidden_apps - a.pkg) }
            else MenuItem(stringResource(R.string.apps_hide)) { saveHidden(cfg.hidden_apps + a.pkg) },
            MenuItem(stringResource(R.string.apps_info)) { appInfo(ctx, a.pkg) },
        )) { menuFor = null }
    }
}

/**
 * One setting row, saved to the hub. The arrows only move (DPAD-9: walking down the list with a
 * thumb on the D-pad changed the theme, 2026-11-27). On / Off: OK switches it. More choices: OK
 * puts the row into an adjusting state (◀ value ▶ lit), Left / Right step through the choices, and
 * OK, Back, Up or Down leave it, the same as music mode's volume.
 */
@Composable
private fun ChoiceRow(label: String, value: String, look: Look, modifier: Modifier = Modifier, onPrev: () -> Unit, onNext: () -> Unit) {
    val toggle = value == stringResource(R.string.settings_on) || value == stringResource(R.string.settings_off)
    var adjusting by remember { mutableStateOf(false) }
    val rtl = isRtl()
    Surface(onClick = { if (toggle) onNext() else adjusting = !adjusting },
        // said as the setting and its value, not the arrows drawn around it
        modifier = modifier.fillMaxWidth().padding(vertical = 3.dp).spokenChoice(label, value).onFocusChanged { if (!it.isFocused) adjusting = false }
            .onPreviewKeyEvent { e ->
                if (!adjusting) return@onPreviewKeyEvent false
                val down = e.type == KeyEventType.KeyDown
                when (e.key) {
                    // the next choice in reading order: Left on a right-to-left screen
                    Key.DirectionLeft, Key.DirectionRight -> { if (down) { if (Rtl.readingStep(e.key.nativeKeyCode, rtl) > 0) onNext() else onPrev() }; true }
                    Key.Back -> { if (!down) adjusting = false; true }
                    Key.DirectionUp, Key.DirectionDown -> { adjusting = false; false }
                    else -> false
                }
            },
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
        colors = ClickableSurfaceDefaults.colors(containerColor = Color.Transparent, focusedContainerColor = look.surface.copy(alpha = .35f)),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
        Row(Modifier.padding(20.dp, 14.dp), verticalAlignment = Alignment.CenterVertically) {
            T(label, 22, look.text)
            Spacer(Modifier.weight(1f))
            when {
                adjusting -> T("◀  $value  ▶", 22, look.accentText, FontWeight.Medium)
                toggle -> T(value, 22, look.sub)
                else -> T(if (rtl) "‹  $value" else "$value  ›", 22, look.sub)
            }
        }
    }
}

@Composable
private fun ActionRow(label: String, look: Look, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Surface(onClick = onClick, modifier = modifier.fillMaxWidth().padding(vertical = 3.dp).spokenButton(),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
        colors = ClickableSurfaceDefaults.colors(containerColor = Color.Transparent, focusedContainerColor = look.surface.copy(alpha = .35f)),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
        T(label, 22, look.text, modifier = Modifier.padding(20.dp, 14.dp))
    }
}

private fun <T> cycle(list: List<T>, cur: T, step: Int): T = list[(list.indexOf(cur).coerceAtLeast(0) + step).mod(list.size)]

/**
 * Settings → Open-source licenses: what this APK ships and under which licenses, from
 * assets/licences.json (Licences.kt). One focus target: Up/Down scroll a page at a time,
 * Back returns to Settings.
 */
@Composable
fun LicencesScreen(look: Look, activity: HomeActivity) {
    val ctx = LocalContext.current
    val title = stringResource(R.string.licences_title)
    val unreadable = stringResource(R.string.licences_unreadable)
    val rows = remember {
        runCatching { ctx.assets.open(Licences.ASSET).bufferedReader().use { Licences.rows(it.readText()) } }
            .getOrElse { listOf(Licences.Row(Licences.Kind.TITLE, title), Licences.Row(Licences.Kind.BODY, unreadable)) }
    }
    val list = rememberLazyListState()
    val scope = rememberCoroutineScope()
    val focus = remember { FocusRequester() }
    androidx.activity.compose.BackHandler { activity.screen.value = "settings" }
    Box(Modifier.fillMaxSize().background(look.veil(.6f)).padding(SAFE_X, SAFE_Y)) {
        LazyColumn(state = list, modifier = Modifier.fillMaxSize().glass(look).focusRequester(focus)
            .onPreviewKeyEvent { e ->
                val step = when (e.key) { Key.DirectionDown -> 1; Key.DirectionUp -> -1; else -> 0 }
                if (step == 0) return@onPreviewKeyEvent false
                if (e.type == KeyEventType.KeyDown) scope.launch { list.animateScrollBy(step * 420f) }
                true
            }.focusable(), contentPadding = PaddingValues(horizontal = 28.dp, vertical = 20.dp)) {
            items(rows.size) { i ->
                val r = rows[i]
                when (r.kind) {
                    Licences.Kind.TITLE -> T(r.text, 32, look.text, FontWeight.Light, Modifier.padding(bottom = 10.dp))
                    Licences.Kind.HEADING -> T(r.text, 24, look.text, FontWeight.Medium, Modifier.padding(top = 22.dp, bottom = 6.dp))
                    Licences.Kind.ITEM -> Column(Modifier.padding(vertical = 4.dp)) {
                        T(r.text, 18, look.text, maxLines = 2)
                        T(r.sub, 15, look.sub, maxLines = 3)
                    }
                    Licences.Kind.BODY -> T(r.text, 16, look.sub, modifier = Modifier.padding(vertical = 5.dp), maxLines = 60)
                }
            }
        }
    }
    LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
}

/** The TV's own settings: the everyday ones, without needing the hub on a phone. */
@Composable
fun SettingsScreen(look: Look, activity: HomeActivity) {
    val hub by Repo.hubConnected.collectAsState()
    val ha by Repo.haConnected.collectAsState()
    val bundle by Repo.bundle.collectAsState()
    val c = bundle.config
    val first = remember { FocusRequester() }
    val layouts = listOf("frame", "panel", "minimal")
    val themes = listOf("night", "frost", "warm", "mono")
    val rotations = listOf(0, 15, 30, 60, 180)
    val defaultInfo = listOf("alerts", "now_playing", "timers", "packages", "laundry", "dogs", "doors", "leave_by", "sun")
    fun patch(build: kotlinx.serialization.json.JsonObjectBuilder.() -> Unit) = Repo.patchConfig(buildJsonObject(build))

    // dark backing: photo wallpapers made these rows hard to read
    Row(Modifier.fillMaxSize().background(look.veil(.6f)).padding(SAFE_X, SAFE_Y)) {
        // one glass panel behind every row (separate translucent rows striped the photo)
        LazyColumn(Modifier.weight(1f).padding(end = 32.dp).glass(look), contentPadding = PaddingValues(horizontal = 16.dp, vertical = 12.dp)) {
            item { T(stringResource(R.string.settings_title), 32, look.text, FontWeight.Light, Modifier.padding(bottom = 14.dp)) }
            // the demo house (Demo.kt): the way out, first, whatever the screenshots' build hides
            if (Demo.active) item { ActionRow(stringResource(if (Prefs.realSetUp) R.string.settings_leave_demo_home else R.string.settings_leave_demo_setup), look, Modifier.focusRequester(first)) { Demo.leave(activity) } }
            item {
                ChoiceRow(stringResource(R.string.settings_layout), c.layout.replaceFirstChar { it.uppercase() }, look, if (Demo.active) Modifier else Modifier.focusRequester(first),
                    { patch { put("layout", cycle(layouts, c.layout, -1)) } }, { patch { put("layout", cycle(layouts, c.layout, 1)) } })
            }
            item {
                ChoiceRow(stringResource(R.string.settings_theme), c.theme.replaceFirstChar { it.uppercase() }, look,
                    onPrev = { patch { put("theme", cycle(themes, c.theme, -1)) } }, onNext = { patch { put("theme", cycle(themes, c.theme, 1)) } })
            }
            item {
                // text size for watching from across the room: scales the text, not the layout
                val sizes = listOf(1.0f to stringResource(R.string.settings_size_normal), 1.12f to stringResource(R.string.settings_size_large), 1.24f to stringResource(R.string.settings_size_larger))
                val cur = sizes.minByOrNull { kotlin.math.abs(it.first - c.text_scale) }!!
                ChoiceRow(stringResource(R.string.settings_text_size), cur.second, look,
                    onPrev = { patch { put("text_scale", cycle(sizes, cur, -1).first) } }, onNext = { patch { put("text_scale", cycle(sizes, cur, 1).first) } })
            }
            item {
                val r = c.wallpaper.rotate_minutes
                val every = if (r == 0) stringResource(R.string.settings_never) else if (r < 60) stringResource(R.string.settings_every_min, r.toString()) else stringResource(R.string.settings_every_h, (r / 60).toString())
                ChoiceRow(stringResource(R.string.settings_background), every, look,
                    onPrev = { patch { put("wallpaper", buildJsonObject { put("rotate_minutes", cycle(rotations, r, -1)) }) } },
                    onNext = { patch { put("wallpaper", buildJsonObject { put("rotate_minutes", cycle(rotations, r, 1)) }) } })
            }
            item { ActionRow(stringResource(R.string.settings_next_background), look) { Repo.command(Command("", "next_wallpaper", emptyMap())) } }
            // The screensaver is the TV's profile, shared with other screens and set in the
            // admin (Setup → Screensavers); the hub ignores a TV's own edit of it (2026-10-29).
            item { ActionRow(stringResource(R.string.settings_screensaver, c.screensaver.timeout_minutes.toString()), look) {} }
            item { ActionRow(stringResource(R.string.settings_slideshow), look) { Repo.command(Command("", "start_screensaver", emptyMap())) } }
            item {
                ChoiceRow(stringResource(R.string.settings_new_in_plex), stringResource(if (c.new_in_plex) R.string.settings_on else R.string.settings_off), look,
                    onPrev = { patch { put("new_in_plex", !c.new_in_plex) } }, onNext = { patch { put("new_in_plex", !c.new_in_plex) } })
            }
            item {
                ChoiceRow(stringResource(R.string.settings_coming_soon), stringResource(if (c.coming_soon) R.string.settings_on else R.string.settings_off), look,
                    onPrev = { patch { put("coming_soon", !c.coming_soon) } }, onNext = { patch { put("coming_soon", !c.coming_soon) } })
            }
            item {
                val on = c.info_panel.isNotEmpty()
                ChoiceRow(stringResource(R.string.settings_house_info), stringResource(if (on) R.string.settings_on else R.string.settings_off), look,
                    onPrev = { patch { put("info_panel", JsonArray((if (on) emptyList() else defaultInfo).map { JsonPrimitive(it) })) } },
                    onNext = { patch { put("info_panel", JsonArray((if (on) emptyList() else defaultInfo).map { JsonPrimitive(it) })) } })
            }
            item {
                ChoiceRow(stringResource(R.string.settings_bedtime), stringResource(if (c.bedtime.enabled) R.string.settings_on else R.string.settings_off), look,
                    onPrev = { patch { put("bedtime", buildJsonObject { put("enabled", !c.bedtime.enabled) }) } },
                    onNext = { patch { put("bedtime", buildJsonObject { put("enabled", !c.bedtime.enabled) }) } })
            }
            item {
                ChoiceRow(stringResource(R.string.settings_alerts), stringResource(if (c.alerts) R.string.settings_on else R.string.settings_off), look,
                    onPrev = { patch { put("alerts", !c.alerts) } }, onNext = { patch { put("alerts", !c.alerts) } })
            }
            item {
                val modes = listOf("pip", "pause")
                ChoiceRow(stringResource(R.string.settings_camera_alert), stringResource(if (c.camera_alert_mode == "pause") R.string.settings_camera_alert_pause else R.string.settings_camera_alert_pip), look,
                    onPrev = { patch { put("camera_alert_mode", cycle(modes, c.camera_alert_mode, -1)) } },
                    onNext = { patch { put("camera_alert_mode", cycle(modes, c.camera_alert_mode, 1)) } })
            }
            item {
                ChoiceRow(stringResource(R.string.settings_notes), stringResource(if (c.notes) R.string.settings_on else R.string.settings_off), look,
                    onPrev = { patch { put("notes", !c.notes) } }, onNext = { patch { put("notes", !c.notes) } })
            }
            // "Display over other apps" (OverlayAccess.kt): what it is for, and the TV's page for it
            item {
                val ctx = LocalContext.current
                val allowed = remember(Repo.windowFocused.collectAsState().value) { OverlayAccess.granted(ctx) }
                ActionRow(stringResource(when {
                    allowed -> R.string.settings_overlay_allowed
                    !OverlayAccess.inBuild -> R.string.settings_overlay_not_in_build
                    else -> R.string.settings_overlay_not_allowed
                }), look) {
                    OverlayAccess.returnTo = "settings"; activity.screen.value = "overlay"
                }
            }
            item { ActionRow(stringResource(R.string.settings_all_apps), look) { activity.screen.value = "apps" } }
            // only while Google's launcher is enabled (it's disabled once Homeframe is the default)
            if (Apps.stockHome(activity) != null) item { ActionRow(stringResource(R.string.settings_stock_home), look) { activity.openStockHome() } }
            // Escape hatch that needs no hub or ADB (e.g. after a reboot turned network ADB off):
            // the stock launcher's app page, where "Enable" brings Google TV's home back.
            item { ActionRow(stringResource(R.string.settings_restore_stock), look) { activity.openStockLauncherPage() } }
            item { ActionRow(stringResource(R.string.settings_android), look) { activity.openAndroidSettings() } }
            item { ActionRow(stringResource(R.string.licences_title), look) { activity.screen.value = "licences" } }
            item { ActionRow(stringResource(R.string.settings_back), look) { activity.screen.value = "home" } }
        }
        Column(Modifier.width(420.dp)) {
            Spacer(Modifier.height(60.dp))
            T(bundle.tv.name.ifEmpty { Prefs.room }, 26, look.text)
            T(stringResource(if (hub) R.string.settings_hub_connected else R.string.settings_hub_offline), 20, look.sub)
            T(stringResource(if (ha) R.string.settings_ha_connected else R.string.settings_ha_offline), 20, look.sub)
            T("Homeframe ${BuildConfig.VERSION_NAME}", 20, look.sub)
            Spacer(Modifier.height(16.dp))
            T(stringResource(R.string.settings_admin_note), 18, look.sub, maxLines = 4)
            T(stringResource(R.string.settings_saved_note), 18, look.sub, maxLines = 2)
        }
    }
    LaunchedEffect(Unit) { runCatching { first.requestFocus() } }
}
