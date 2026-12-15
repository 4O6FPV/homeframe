package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.*
import androidx.compose.animation.slideInVertically
import androidx.compose.foundation.border
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.animation.Crossfade
import androidx.compose.animation.togetherWith
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.zIndex
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.focus.focusProperties
import androidx.compose.foundation.focusGroup
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.*
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.*
import coil.compose.AsyncImage
import coil.imageLoader
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.LocalDate
import java.time.LocalTime
import java.time.ZoneId
import java.time.ZonedDateTime

// Look, lookFor and Inter: Looks.kt (the screens' themes)

@Composable
fun T(text: String, size: Int, color: Color, weight: FontWeight = FontWeight.Normal, modifier: Modifier = Modifier, maxLines: Int = 1) =
    Text(text, modifier, style = TextStyle(fontFamily = LocalLook.current.font, fontSize = size.sp, fontWeight = weight, color = color),
        maxLines = maxLines, overflow = TextOverflow.Ellipsis)

/** A figure (the clock, a temperature): the theme's display face at its weight; Inter Light without a theme. */
@Composable
fun F(text: String, size: Int, color: Color, modifier: Modifier = Modifier) = LocalLook.current.let { l ->
    Text(text, modifier, style = TextStyle(fontFamily = l.display, fontSize = size.sp, fontWeight = l.figureWeight, color = color),
        maxLines = 1, overflow = TextOverflow.Ellipsis)
}

/** The look the TV wears now: its theme (the bundle's `world`) at the sun's stage, else its own. */
@Composable
fun rememberLook(cfg: TvConfig, world: World?): Look {
    // Collected as Compose state and narrowed: the look recomposes when the sun crosses, not on every entity.
    val states = Repo.states.collectAsState()
    val evening by remember { derivedStateOf { states.value["sun.sun"]?.state == "below_horizon" } }
    // In the TV's bedtime window the theme's night stage (the walls' night), else the sun's.
    // The clock ticks in a state composition never reads: only the answer recomposes Home.
    val clock = remember { mutableStateOf(java.time.LocalTime.now()) }
    LaunchedEffect(Unit) { while (true) { delay(30_000); clock.value = java.time.LocalTime.now() } }
    val night by remember(cfg) { derivedStateOf { inBedtime(cfg, clock.value, states.value[cfg.sleep_entity]?.state) } }
    val stage = if (night) "night" else if (evening) "evening" else "day"
    // "Remove animations" on the device (ReduceMotion): the same look, holding still
    val still = ReduceMotion.on
    return remember(cfg.theme, cfg.accent, world, stage, still) { lookFor(cfg, world, stage).let { if (still) it.still() else it } }
}

/** On the theme's own ground, Home over a film's backdrop wears the media look (white on its scrims). */
@Composable
private fun overArt(worn: Look): Look {
    val key by PlexDetails.focused.collectAsState()
    val all by PlexDetails.all.collectAsState()
    return if (key?.let { all[it]?.art }?.isNotEmpty() == true) worn.media else worn
}

/** window "theme": the theme's paper, and its soft field where the theme has one (one static paint). */
@Composable
fun ThemeGround(look: Look) {
    Box(Modifier.fillMaxSize().background(look.ground ?: Color.Black))
    look.field?.let { f ->
        Box(Modifier.fillMaxSize().background(Brush.radialGradient(listOf(f, Color.Transparent),
            center = androidx.compose.ui.geometry.Offset(0f, 0f), radius = 1400f)))
    }
}

/**
 * Lay everything out on a 1920x1080 design canvas, whatever the box reports: the
 * Google TV Streamer gives apps 960x540 dp (xhdpi at 1080p), Shields differ. One
 * density that maps 1920 design units onto the real width keeps all TVs identical.
 */
@Composable
fun DesignCanvas(content: @Composable () -> Unit) {
    val metrics = LocalContext.current.resources.displayMetrics
    // fontScale = the TV's "Text size" (layout stays on the 1920x1080 grid; text lines ellipsize if they must)
    // times the text size the device asks for (TextScale, #133)
    val scale = TextScale.of(Repo.bundle.collectAsState().value.config.text_scale, LocalLook.current.typeScale,
        androidx.compose.ui.platform.LocalConfiguration.current.fontScale)
    val density = androidx.compose.ui.unit.Density(maxOf(metrics.widthPixels, metrics.heightPixels) / 1920f, scale)
    CompositionLocalProvider(androidx.compose.ui.platform.LocalDensity provides density) { content() }
}

@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
@Composable
fun HomeRoot(activity: HomeActivity) {
    val bundle by Repo.bundle.collectAsState()
    val cfg = bundle.config
    val worn = rememberLook(cfg, bundle.world)
    val look = if (worn.themed) overArt(worn) else worn
    // The night board wears the theme's night stage whatever the hour it is called up.
    val still = ReduceMotion.on
    val nightLook = remember(cfg.theme, cfg.accent, bundle.world, still) { lookFor(cfg, bundle.world, "night").let { if (still) it.still() else it } }
    CompositionLocalProvider(LocalLook provides look) {
    DesignCanvas {
    MaterialTheme(colorScheme = darkColorScheme()) {
        Box(Modifier.fillMaxSize().background(Color(0xFF0B0E14))) {     // matches the start-up window (res/drawable/boot.xml)
            // The photo and its scrims are drawn once into their own layer and reused: every
            // frame used to blend five full-screen fills, ~26 ms of the Streamer's GPU, before
            // the frame's actual change (a highlight moving). Redrawn only when the photo
            // changes or dims.
            Box(Modifier.fillMaxSize().graphicsLayer { compositingStrategy = CompositingStrategy.Offscreen }) {
                // window "theme": the theme's own ground; its evening stage is the dusk
                if (worn.ground != null) ThemeGround(worn) else {
                Wallpaper(bundle)
                Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Color.Transparent, Color.Black.copy(alpha = look.scrim)), startY = 300f)))
                Box(Modifier.fillMaxSize().background(Brush.horizontalGradient(listOf(Color.Black.copy(alpha = look.scrim * .8f), Color.Transparent), endX = 1100f)))
                if (look.warm) Box(Modifier.fillMaxSize().background(Color(0x22FF8A00)))
                // evenings: the photo eases a little darker after sunset, so the room isn't lit by the TV
                val dusk = Repo.states.collectAsState().value["sun.sun"]?.state == "below_horizon" && cfg.wallpaper.evening_dim
                val duskA by animateFloatAsState(if (dusk) .18f else 0f, tween(4000), label = "dusk")
                if (duskA > 0f) Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = duskA)))
                }
            }
            val screen = activity.screen.value
            val onHome = screen == "home"
            SideEffect { HomeFocus.covered = !onHome }
            if (onHome) PlexBackdrop()
            // read so a pairing (or an ADB provision) brings the home screen in at once
            PairState.changed.intValue
            if (!Prefs.provisioned) {
                PairScreen(look)
                return@Box
            }
            // Just paired, and alerts can't show over other apps: say so once (OverlayAccess.kt, #88)
            val pairedCtx = LocalContext.current
            LaunchedEffect(PairState.changed.intValue) {
                activity.askNotifications()
                if (OverlayAccess.takePrompt(pairedCtx)) activity.screen.value = "overlay"
            }
            // the demo house says so on every screen (Demo.kt); Leave demo is on Home and in Settings
            if (Demo.labelled) DemoBadge(look, Modifier.align(Alignment.TopCenter).zIndex(2f))
            // No config yet (a first start, the demo house starting over): a calm "starting"
            // instead of an empty dark screen while the app's first seconds pass (#88)
            val noConfig = remember(bundle) { bundle == Bundle() }
            StartingUp(onHome && noConfig, look)
            // Home is never torn down: every other screen is drawn over it, and Home only fades.
            // Rebuilding it on Back took ~700 ms of composition and measuring before its first
            // frame, then replayed its staggered entrance (2026-11-26: Back to Home 866-1068 ms).
            val overlay = remember { FocusRequester() }
            val overlayHasFocus = remember { mutableStateOf(false) }
            // Back: Home is there at once under the screen that fades away over it (the first frame after
            // the press already shows it through); leaving, Home fades under the screen coming in
            val homeA by animateFloatAsState(if (onHome) 1f else 0f, if (onHome) snap() else tween(look.ms(160)), label = "home")
            Box(Modifier.fillMaxSize().graphicsLayer { alpha = homeA }
                // hidden under another screen it never keeps or takes the highlight
                .onFocusChanged { if (!onHome && it.hasFocus) runCatching { overlay.requestFocus() } }) {
                HomeScreen(cfg, look, activity, visible = onHome)
            }
            // other screens settle in from slightly larger, and leave by fading over Home
            // Back: the screen on top drops to 60 % in the very frame after the press (Home already
            // shows through), then fades out; an animation alone only starts a frame later, faintly
            androidx.compose.animation.AnimatedContent(screen.takeIf { it != "home" }, Modifier.graphicsLayer { alpha = if (onHome) .6f else 1f },
                label = "screen", transitionSpec = {
                (fadeIn(tween(look.ms(320), delayMillis = look.ms(60))) + androidx.compose.animation.scaleIn(tween(look.ms(380), easing = FastOutSlowInEasing),
                    initialScale = if (look.lift) 1.03f else 1f)) togetherWith fadeOut(tween(look.ms(150), easing = LinearOutSlowInEasing))
            }) { s ->
                if (s == null) return@AnimatedContent
                // The arrows stay inside the screen on top: Home underneath is still laid out, and
                // a press at an edge would otherwise land on its hidden tiles.
                Box(Modifier.fillMaxSize().focusRequester(overlay).onFocusChanged { overlayHasFocus.value = it.hasFocus }.focusProperties {
                    exit = { d -> if (d == FocusDirection.Left || d == FocusDirection.Right || d == FocusDirection.Up || d == FocusDirection.Down)
                        FocusRequester.Cancel else FocusRequester.Default }
                }.focusGroup()) {
                    when (s) {
                        "apps" -> AllApps(look, activity)
                        "settings" -> SettingsScreen(look, activity)
                        "licences" -> LicencesScreen(look, activity)
                        "overlay" -> OverlayScreen(look, activity)
                        "weather" -> WeatherScreen(look)
                        "calendar" -> CalendarScreen(look)
                        "lists" -> ListsScreen(look)
                        "music" -> MusicScreen(look, activity)
                        "music_mode" -> MusicModeScreen(look.media, activity)
                        "search" -> SearchScreen(look, activity)
                        "morning" -> MorningScreen(look.media, activity)
                        "night" -> NightScreen(activity, nightLook)
                    }
                }
            }
            // a screen that places its own highlight a beat later still has it inside from the start
            // (not over one it already placed: the calendar's This week went back to Earlier, #241)
            LaunchedEffect(onHome) { if (!onHome) { kotlinx.coroutines.android.awaitFrame(); if (!overlayHasFocus.value) runCatching { overlay.requestFocus() } } }
            // Woken (or back from another window) on a screen other than Home: the window comes back
            // with no highlight anywhere and the first press only finds one (Settings after the TV
            // slept, office 2026-11-27). Put it back inside the screen when nothing there has it.
            val windowFocused by Repo.windowFocused.collectAsState()
            LaunchedEffect(windowFocused) {
                if (onHome) return@LaunchedEffect
                delay(150)
                if (!overlayHasFocus.value) runCatching { overlay.requestFocus() }
            }
            // Over another screen (Settings, Search, music mode…) Home's chip column is hidden: a
            // chip arriving then, or the volume chip of a key pressed there, was never seen
            // (2026-11-28 crawl: a test alert under Settings, music mode's volume keys). New chips
            // show here for their overlay time, top right; they never take the highlight (the
            // covering screen keeps it, its arrows fenced in), and Home has them all on return.
            val chips by Alerts.list.collectAsState()
            if (!onHome && chips.isNotEmpty())
                Box(Modifier.align(Alignment.TopEnd).padding(top = SAFE_Y - 16.dp, end = SAFE_X - 16.dp).padding(16.dp)) {
                    AlertStack(look, grabFocus = false, fresh = true, glance = true)
                }
            MessageBanner(look, Modifier.align(Alignment.TopCenter).padding(top = SAFE_Y))
            BedtimeDim(cfg)
            if (BuildConfig.FRAME_PULSE) FramePulse(Modifier.align(Alignment.BottomEnd))
        }
    }
    }
    }
}

@Composable
fun Wallpaper(bundle: Bundle) {
    // after sunset, the evening album if there is one
    val night = Repo.states.collectAsState().value["sun.sun"]?.state == "below_horizon"
    val refs = if (night && bundle.wallpapers_evening.isNotEmpty()) bundle.wallpapers_evening else bundle.wallpapers
    var index by remember { mutableIntStateOf(Prefs.wallpaperIndex) }
    LaunchedEffect(refs, bundle.config.wallpaper.rotate_minutes) {
        val mins = bundle.config.wallpaper.rotate_minutes
        while (mins > 0 && refs.size > 1) { delay(mins * 60_000L); index++ }
    }
    LaunchedEffect(Unit) {
        Repo.commands.collect { c ->
            when (c.action) {
                "next_wallpaper" -> index++
                "set_wallpaper" -> (c.data["ref"] as? String)?.let { r -> refs.indexOf(r).takeIf { it >= 0 }?.let { index = it } }
            }
        }
    }
    val ref = refs.getOrNull(if (refs.isEmpty()) 0 else index.mod(refs.size))
    LaunchedEffect(ref) { Prefs.wallpaperIndex = index; Repo.wallpaperRef.value = ref }
    // Load the next picture invisibly and switch only once it's in: a failed load (hub or
    // Wi-Fi down) keeps the previous background instead of going black, and is retried
    // after 10 s and whenever the hub connection comes back (2026-10-27).
    var good by remember { mutableStateOf<String?>(null) }
    var attempt by remember { mutableIntStateOf(0) }
    val hubUp by Repo.hubConnected.collectAsState()
    LaunchedEffect(hubUp) { if (hubUp) attempt++ }
    if (ref != null && ref != good) key(ref, attempt) {
        AsyncImage(imageUrl(ref), null, Modifier.fillMaxSize().alpha(0f), contentScale = ContentScale.Crop,
            onSuccess = { good = ref },
            onError = { android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({ attempt++ }, 10_000) })
    }
    // The photo stands still: no pan, zoom or drift (2026-11-26: the slow Ken Burns was
    // noticeable and unwanted). Burn-in care is the rotation itself: a new photo, cross-faded.
    Crossfade(good, animationSpec = tween(1200), label = "wall") { r ->
        if (r != null) AsyncImage(imageUrl(r), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
    }
}

/**
 * The remote is in use: a key within the last [PAUSE_MS]. Background work that would redraw
 * the screen (the weather icon's loop, composing panes ahead) waits for a quiet moment, so a
 * press never shares the GPU or the main thread with it (2026-11-26).
 */
object RemoteUse {
    const val PAUSE_MS = 2_500L
    fun active(now: Long = System.currentTimeMillis()) = now - HomeFocus.lastKeyAt < PAUSE_MS
}

@Composable
fun rememberNow(): ZonedDateTime {
    var now by remember { mutableStateOf(ZonedDateTime.now()) }
    LaunchedEffect(Unit) { while (true) { now = ZonedDateTime.now(); delay(5_000) } }
    return now
}

/** TV title-safe area: 4% / 4.5% in from the edges so nothing sits under the bezel or overscan. */
val SAFE_X = 80.dp
val SAFE_Y = 48.dp

/** The home screen's backing for anything over the photo that the photo's own scrims don't
 *  reach (the cards, the chips, the weather): text stays legible over a bright picture. At .30
 *  white text over a white tent in the photo was 2:1 ("Main Floor 71°", "Garage Door · closed",
 *  office TV 2026-11-27); .55 keeps it at 4.5:1 or better over pure white (TXT-1). */
val Look.glassFill get() = card ?: Color.Black.copy(alpha = if (warm) .5f else .55f)
val Look.glassEdge get() = edge ?: text.copy(alpha = .08f)

/** [radius] at the theme's scale; a pill (40 and up) stays a pill. */
fun Modifier.glass(look: Look, radius: Int = 20) = (if (radius >= 40) radius.dp else look.r(radius)).let { r ->
    this.clip(RoundedCornerShape(r)).background(look.glassFill).border(1.dp, look.glassEdge, RoundedCornerShape(r))
}

/** Fades and lifts its content in, [order] steps after the screen appears. */
@Composable
fun Enter(order: Int, content: @Composable () -> Unit) {
    var shown by remember { mutableStateOf(false) }
    val look = LocalLook.current
    LaunchedEffect(Unit) { delay(look.ms(60).toLong() * order); shown = true }
    val a by animateFloatAsState(if (shown) 1f else 0f, tween(look.ms(450), easing = FastOutSlowInEasing), label = "enter")
    Box(Modifier.graphicsLayer { alpha = a; translationY = if (look.lift) (1f - a) * 24.dp.toPx() else 0f }) { content() }
}

@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
@Composable
fun HomeScreen(cfg: TvConfig, look: Look, activity: HomeActivity, visible: Boolean = true) {
    val states by Repo.states.collectAsState()
    val guest = states[cfg.entities.guest_mode]?.state == "on" && cfg.guest_hide_personal
    // what this TV's profile may use (#66): the Lists button only where it may read them (#241)
    val access = Repo.bundle.collectAsState().value.access
    var appsOpen by remember(cfg.layout) { mutableStateOf(cfg.layout != "minimal") }
    val firstApp = remember { FocusRequester() }

    val hero by PlexDetails.focused.collectAsState()
    val details by PlexDetails.all.collectAsState()
    // the preview stays while focus is on the posters or the preview's own buttons; anywhere else closes it
    var heroFocus by remember { mutableStateOf(false) }
    var rowFocus by remember { mutableStateOf(false) }
    LaunchedEffect(heroFocus, rowFocus) { if (!heroFocus && !rowFocus) { delay(150); if (!heroFocus && !rowFocus) PlexDetails.clear() } }
    val machine = states[cfg.entities.plex_new]?.attrs?.get("machine_id") as? String ?: ""
    // The theme's TV layout arranges Frame; Panel and Minimal keep their own (Looks.kt TvArrangement).
    val arr = remember(look.layout, cfg.layout) { TvArrangement.of(look.layout, cfg.layout) }
    DisposableEffect(Unit) { onDispose { PlexDetails.clear() } }
    // the focus exits below are written for the left-to-right layout; mirrored, Left and Right swap
    val rtl = isRtl()
    Column(Modifier.fillMaxSize().padding(vertical = SAFE_Y)) {
        Row(Modifier.fillMaxWidth().weight(1f).padding(horizontal = SAFE_X)) {
            val showHero = hero != null && details.containsKey(hero)
            if (showHero) {
                // the preview's buttons: Down goes to the tab row under them, Up and Left go nowhere
                // (nothing is there; Up used to jump across to the right column)
                Box(Modifier.weight(1f).fillMaxHeight().onFocusChanged { heroFocus = it.hasFocus }.focusRequester(HomeFocus.heroReq)
                    .focusProperties { exit = { d -> when (Rtl.asLtr(d, rtl)) {
                        FocusDirection.Down -> HomeFocus.tabTarget()
                        FocusDirection.Up, FocusDirection.Left -> FocusRequester.Cancel
                        else -> FocusRequester.Default
                    } } }.focusGroup(), contentAlignment = Alignment.BottomStart) { PlexHero(look, machine) }
            } else if (cfg.layout == "minimal") {
                Spacer(Modifier.weight(1f))
                Column(Modifier.align(Alignment.CenterVertically), horizontalAlignment = Alignment.CenterHorizontally) {
                    Enter(0) { Clock(look, big = true) }
                    Spacer(Modifier.height(12.dp))
                    Enter(1) { WeatherCard(look, compact = true) { activity.screen.value = "weather" } }
                    Spacer(Modifier.height(12.dp))
                    Enter(2) { MusicModeChip(look) { activity.screen.value = "music_mode" } }
                    // a temporary grant to this TV (#150): how long it has left
                    Enter(3) { GrantChips(look) }
                }
                Spacer(Modifier.weight(1f))
            } else {
                Column(Modifier.weight(1f)) {
                    Enter(0) { Clock(look, big = arr.bigClock, centred = false) }
                    Spacer(Modifier.height(arr.gap.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy((arr.gapSmall + 6).dp)) {
                        if (!guest) Enter(2) { UpNext(look) }
                        Enter(3) { AtHome(cfg, look, states, guest, max = arr.people) }
                    }
                    Spacer(Modifier.height(arr.gapSmall.dp))
                    Enter(5) { QuickActions(cfg, look, states, Modifier.focusRequester(HomeFocus.quickReq)) { activity.screen.value = "music" } }
                    // a temporary grant to this TV (#150): how long it has left, by what it gives
                    Enter(5) { GrantChips(look) }
                    if (cfg.layout == "panel" && cfg.quick_controls.isNotEmpty()) Enter(4) { QuickControls(cfg, look, states) }
                }
            }
            SideEffect {
                HomeFocus.heroShown = showHero
                HomeFocus.quickShown = !showHero && cfg.layout != "minimal" && cfg.quick_actions.isNotEmpty()
                HomeFocus.leftShown = !showHero && cfg.layout == "panel" && cfg.quick_controls.isNotEmpty()
            }
            if (cfg.layout != "minimal" || showHero) {
                // Left out of this column goes to the left column's buttons (or the preview's), not
                // to whatever the geometry finds nearest (it found the tab row, far below). Down out
                // of its foot goes to the tab row under it: from an alert chip's button the geometry
                // went up and left to the room's buttons (2026-11-27).
                Column(Modifier.focusProperties { exit = { d -> when (Rtl.asLtr(d, rtl)) {
                    FocusDirection.Left -> HomeFocus.leftTarget()
                    FocusDirection.Down -> HomeFocus.tabTarget()
                    else -> FocusRequester.Default
                } } }
                    .focusGroup(), horizontalAlignment = Alignment.End) {
                    if (showHero) Enter(0) { F(Fmt.clock(rememberNow()), 44, look.text,
                        Modifier.padding(end = 16.dp)) }
                    Enter(1) {
                        Row(verticalAlignment = Alignment.Top) {
                            // Left: nothing to press beside it, so it stays (it went down and across to the
                            // thermostat chip, a diagonal jump, 2026-11-27 crawl); the panel layout's controls
                            // on the left are still reached the usual way. `start`: Right, when mirrored.
                            WeatherCard(look, compact = false, Modifier.homeFocus("weather").focusProperties {
                                start = if (HomeFocus.leftShown) FocusRequester.Default else FocusRequester.Cancel
                            }) { activity.screen.value = "weather" }
                            // the calendar and lists pages (#241): only where there is something to show
                            if (cfg.calendars.isNotEmpty() && !guest) {
                                Spacer(Modifier.width(12.dp))
                                MarkButton("calendar", stringResource(R.string.calendar_title), look, Modifier.homeFocus("calendar")) { activity.screen.value = "calendar" }
                            }
                            if (access.lists && !guest) {
                                Spacer(Modifier.width(12.dp))
                                MarkButton("lists", stringResource(R.string.lists_title), look, Modifier.homeFocus("lists")) { Lists.ask(null); activity.screen.value = "lists" }
                            }
                            Spacer(Modifier.width(12.dp))
                            GearButton(look, Modifier.homeFocus("gear")) { activity.screen.value = "settings" }
                        }
                    }
                    Spacer(Modifier.height(14.dp))
                    Enter(2) { Row(verticalAlignment = Alignment.CenterVertically) { ClimateChip(cfg, look, states); Spacer(Modifier.width(10.dp)); Chips(cfg, look, states) } }
                    if (cfg.notes && !guest) Enter(3) { Column(horizontalAlignment = Alignment.End) { Notes(look) } }
                    // music sits on the right: three cards on the left would run into this column
                    Spacer(Modifier.height(14.dp))
                    // The foot of the column: what's playing, then the alert chips (newest first).
                    // When they don't all fit, the chips keep their room and the music card, then
                    // music mode's chip, step aside until they're gone (a squeezed chip had its
                    // button's label clipped away).
                    FitColumn(order = { n -> (2 until n).toList() + listOf(0, 1) }, gap = 12.dp) {
                        Enter(4) { MusicModeChip(look) { activity.screen.value = "music_mode" } }
                        Enter(4) { NowPlaying(cfg, look, states) { activity.screen.value = "music" } }
                        AlertChipItems(look, home = true)
                    }
                }
            }
        }

        Spacer(Modifier.height(16.dp))
        if (cfg.layout == "minimal" && !appsOpen) {
            Button(onClick = { appsOpen = true }, modifier = Modifier.padding(start = SAFE_X).focusRequester(firstApp)) { T(stringResource(R.string.home_apps), 20, Color.Black) }
        }
        // the rows rise in; with the device's animations off they only appear (ReduceMotion)
        AnimatedVisibility(appsOpen, enter = if (ReduceMotion.on) fadeIn(tween(ReduceMotion.fade(300))) else fadeIn(tween(300)) + slideInVertically(tween(400)) { it / 4 },
            exit = fadeOut(tween(150))) {
            Column {
                if (cfg.new_in_plex && !guest) Enter(4) { Box(Modifier.onFocusChanged { rowFocus = it.hasFocus }) { NewInPlex(look, states) } }
                Enter(5) {
                    Box(Modifier.onFocusChanged { if (it.hasFocus) PlexDetails.clear() }) { AppRow(cfg, look, activity, firstApp, arr) }
                }
            }
        }
    }
    val homePressed by Repo.homePressed.collectAsState()
    val windowFocused by Repo.windowFocused.collectAsState()
    // Home stays composed under the other screens (HomeRoot): the preview closes when it's covered,
    // and coming back puts the highlight straight back where it was, in the first frame.
    // the Music screen's playlists and their covers, fetched while Home sits idle
    val haUp by Repo.haConnected.collectAsState()
    LaunchedEffect(haUp, cfg.ma_entry) {
        if (haUp && cfg.ma_entry.isNotBlank() && MusicApi.lastPlaylists == null) { delay(5_000); runCatching { MusicApi.playlists() } }
    }
    // "Covered" is noted in the apply phase, not in an effect: OK and Back a few ms apart covered
    // and uncovered Home within two frames, the effect that noted it was canceled before it ran,
    // nothing put the highlight back, and it ended on the thermostat chip (2026-11-27 tvcrawl burst).
    val covered = remember { booleanArrayOf(false) }
    SideEffect { if (!visible) covered[0] = true }
    LaunchedEffect(visible) {
        if (!visible) { PlexDetails.clear(); return@LaunchedEffect }
        if (!covered[0]) return@LaunchedEffect          // first start: the effect below places it
        covered[0] = false
        // settle, not a single request: the screen leaving can still hold the highlight for a frame
        val k = HomeFocus.last
        if (k == null || !HomeFocus.settle(k)) HomeFocus.firstKey?.let { HomeFocus.settle(it) } ?: runCatching { firstApp.requestFocus() }
    }
    LaunchedEffect(appsOpen, homePressed, windowFocused) {
        if (!visible) return@LaunchedEffect
        delay(120)
        // Home on the remote -> first app; back from another screen -> where you were
        val pressed = homePressed != HomeFocus.homeSeen
        HomeFocus.homeSeen = homePressed
        val target = if (pressed) null else HomeFocus.last
        if (target == null || !HomeFocus.settle(target)) HomeFocus.firstKey?.let { HomeFocus.settle(it) }
            ?: runCatching { firstApp.requestFocus() }
    }
}

@Composable
fun Clock(look: Look, big: Boolean, centred: Boolean = big) {
    val now = rememberNow()
    Column(horizontalAlignment = if (centred) Alignment.CenterHorizontally else Alignment.Start) {
        F(Fmt.clock(now), if (big) 168 else 120, look.text,
            modifier = Modifier.offset(x = if (centred) 0.dp else (-6).dp))
        T(Fmt.dayDate(now), if (big) 32 else 28, look.sub, modifier = Modifier.offset(y = (-6).dp))
    }
}

/** Current weather; select it for the full forecast. */
@Composable
fun WeatherCard(look: Look, compact: Boolean, modifier: Modifier = Modifier, onClick: () -> Unit) {
    val w by Repo.weather.collectAsState()
    val ha by Repo.haConnected.collectAsState()
    val ww = w
    // The top right has none of the photo's scrims (they darken the left and the foot), so the
    // weather sits on the same glass as the cards and chips, focused or not.
    Surface(onClick = onClick, modifier = modifier, shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(look.r(20))),
        colors = ClickableSurfaceDefaults.colors(containerColor = look.glassFill, focusedContainerColor = look.cardFocused),
        border = ClickableSurfaceDefaults.border(border = Border(BorderStroke(1.dp, look.glassEdge), shape = RoundedCornerShape(look.r(20))),
            focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent), shape = RoundedCornerShape(look.r(20)))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f, pressedScale = 1.04f * PRESSED)) {
        Row(Modifier.padding(16.dp, 10.dp), verticalAlignment = Alignment.CenterVertically) {
            // "offline" only once it has lasted: a TV starting up (the demo house's first seconds,
            // #88) is connecting, not offline
            val haLost = lastedOff(ha)
            if (ww?.temp == null) { T(stringResource(if (!haLost) R.string.home_weather_loading else R.string.home_ha_offline), 20, look.sub); return@Row }
            val cachedAt by HaCache.savedAt.collectAsState()
            // still on Home: nothing there moves by itself (the Weather screen's icon animates)
            WeatherIcon(ww.condition, if (compact) 56.dp else 72.dp, look.text, animate = false)
            Spacer(Modifier.width(14.dp))
            Column {
                F("${ww.temp.toInt()}°", if (compact) 40 else 52, look.text)
                T(buildString {
                    append(Weathers.label(ww.condition))
                    ww.today?.let { d -> if (d.high != null && d.low != null) append("  ·  ${d.high.toInt()}° / ${d.low.toInt()}°") }
                    ww.today?.precip?.takeIf { it >= 30 }?.let { append("  ·  $it% rain") }
                }, 18, look.sub, modifier = Modifier.offset(y = (-4).dp))
                val hubUp by Repo.hubConnected.collectAsState()
                // Only once it has lasted (Reconnect.OFFLINE_GRACE_MS): a deploy's restart
                // is back before anybody needs telling.
                val hubGone = lastedOff(hubUp)
                val haGone = haLost
                if (hubGone) T(stringResource(R.string.home_hub_offline), 15, look.attention)
                if (haGone) T(if (cachedAt > 0) stringResource(R.string.home_ha_offline_as_of, java.time.Instant.ofEpochMilli(cachedAt)
                    .atZone(ZoneId.systemDefault()).let(Fmt::time)) else stringResource(R.string.home_ha_offline), 15, look.attention)
            }
        }
    }
}

/** True once [up] has been false for [Reconnect.OFFLINE_GRACE_MS]; false again the moment it is back. */
@Composable
fun lastedOff(up: Boolean): Boolean {
    var gone by remember { mutableStateOf(false) }
    LaunchedEffect(up) {
        gone = false
        if (!up) { kotlinx.coroutines.delay(Reconnect.OFFLINE_GRACE_MS); gone = true }
    }
    return gone
}

@Composable
fun GearButton(look: Look, modifier: Modifier = Modifier, onClick: () -> Unit) =
    MarkButton("settings", stringResource(R.string.a11y_settings), look, modifier, onClick)

/** A round button with one of [AppMarks]' marks and no words, named for a screen reader (Settings,
 *  the calendar and lists pages, beside the weather). */
@Composable
fun MarkButton(mark: String, name: String, look: Look, modifier: Modifier = Modifier, onClick: () -> Unit) {
    // beside the weather, on the same glass; a mark with no words: named for a screen reader
    Surface(onClick = onClick, modifier = modifier.spokenButton(name), shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
        colors = ClickableSurfaceDefaults.colors(containerColor = look.glassFill, focusedContainerColor = look.cardFocused),
        border = ClickableSurfaceDefaults.border(border = Border(BorderStroke(1.dp, look.glassEdge), shape = RoundedCornerShape(50)),
            focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent), shape = RoundedCornerShape(50))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.1f, pressedScale = 1.1f * PRESSED)) {
        AppMarks.Mark(mark, look.sub, 30.dp, Modifier.padding(12.dp))
    }
}

@Composable
fun CardTitle(text: String, look: Look) = T(text.uppercase(), 14, look.sub.copy(alpha = .8f), FontWeight.Medium,
    Modifier.padding(bottom = 10.dp))

@Composable
fun UpNext(look: Look) {
    val all by Repo.events.collectAsState()
    val bundle = Repo.bundle.collectAsState().value
    val hide = bundle.config.calendar_hide.map { it.lowercase() }.filter { it.isNotBlank() }
    val nowMs = rememberTick(60_000)
    val cfg = bundle.config
    val names = cfg.calendar_names
    // The house's next trip leads the card: the trip as a whole, never its flights (the server's trips/).
    val trip = BriefText.trip(bundle.trip, bundle.brief)
    // timed events drop off half an hour after they start (the calendar only refreshes now and then)
    val events = all.filter { e -> hide.none { e.title.lowercase().contains(it) } && (e.allDay || e.start > nowMs - 30 * 60_000) }
    if (events.isEmpty() && trip == null) return
    val today = LocalDate.now()
    Column(Modifier.width(380.dp).glass(look).padding(22.dp, 18.dp)) {
        CardTitle(stringResource(R.string.home_up_next), look)
        if (trip != null) Row(Modifier.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.width(4.dp).height(40.dp).clip(RoundedCornerShape(2.dp)).background(look.accent))
            Spacer(Modifier.width(14.dp))
            T("✈  $trip", 21, look.text, FontWeight.Medium, maxLines = 1)
        }
        for (e in events.take(if (trip != null) 2 else 3)) {
            val t = ZonedDateTime.ofInstant(java.time.Instant.ofEpochMilli(e.start), ZoneId.systemDefault())
            val day = when (t.toLocalDate()) { today -> stringResource(R.string.home_today); today.plusDays(1) -> stringResource(R.string.home_tomorrow); else -> Fmt.weekday(t) }
            Row(Modifier.padding(vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                val (color, icon) = calStyle(cfg, e.calendar, look.accent)
                Box(Modifier.width(4.dp).height(40.dp).clip(RoundedCornerShape(2.dp)).background(color.copy(alpha = .9f)))
                Spacer(Modifier.width(14.dp))
                Column {
                    val whose = names["calendar." + e.calendar]
                    T((if (icon.isNotEmpty()) "$icon  " else "") +
                        (e.title.lowercase().replaceFirstChar { it.uppercase() }.takeIf { e.title == e.title.uppercase() } ?: e.title) +
                        (whose?.takeIf { it.isNotBlank() }?.let { "  ·  $it" } ?: ""), 21, look.text)
                    T(if (!e.allDay && e.start <= nowMs) stringResource(R.string.home_now) else if (e.allDay) stringResource(R.string.home_day_all_day, day) else stringResource(R.string.home_day_time, day, Fmt.time(t)),
                        16, if (!e.allDay && e.start <= nowMs) look.accentText else look.sub)
                }
            }
        }
    }
}

/** Live house status: what's playing, dogs, packages, laundry, timers, doors, sunset. */
@Composable
fun AtHome(cfg: TvConfig, look: Look, states: Map<String, EntityState>, guest: Boolean, max: Int) {
    val w by Repo.weather.collectAsState()
    // tomorrow's weather is evening information
    val tomorrow = w?.days?.getOrNull(1)?.takeIf { "tomorrow" in cfg.info_panel && LocalTime.now().hour >= 16 }?.let { d ->
        InfoPanel.Line("Tomorrow ${d.high?.toInt() ?: "–"}° / ${d.low?.toInt() ?: "–"}°  ${Weathers.label(d.condition).lowercase()}" +
            ((d.precip ?: 0).takeIf { it >= 30 }?.let { ", $it% rain" } ?: ""), icon = "☁")
    }
    rememberTick(60_000)        // lines depend on the time too (leave-by, sun, dog meals), not just on HA
    // dry now, rain likely in the next 3 hours: say roughly when
    val rainSoon = w?.takeIf { "alerts" in cfg.info_panel && it.condition !in listOf("rainy", "pouring", "lightning-rainy", "snowy-rainy") }
        ?.hoursAhead()?.take(3)?.firstOrNull { (it.precip ?: 0) >= 60 }?.let { h ->
            val at = runCatching { java.time.OffsetDateTime.parse(h.time).atZoneSameInstant(ZoneId.systemDefault()) }.getOrNull()
            InfoPanel.Line("Rain likely around ${at?.let(Fmt::hour)?.lowercase() ?: "soon"}", icon = "☂")
        }
    // an official weather alert in effect (#240), first; none unless this TV's editor turned them on
    val alerts = Repo.bundle.collectAsState().value.weather_alerts
    val words = weatherAlertWords()
    val official = alerts.takeIf { "alerts" in cfg.info_panel }?.let { WeatherAlerts.line(it, words) }
        ?.let { InfoPanel.Line(it, alert = WeatherAlerts.loud(alerts), icon = "!") }
    // trash day (#136), the evening before and on the day; only when this TV's editor ticked it
    val trash = InfoPanel.trash(Repo.bundle.collectAsState().value.trash, cfg.info_panel)
    val lines = (listOfNotNull(official, trash, rainSoon) + InfoPanel.lines(cfg.info_panel, states, guest, cfg, Prefs.room) + listOfNotNull(tomorrow)).take(max)
    if (lines.isEmpty()) return
    Column(Modifier.width(380.dp).glass(look).padding(22.dp, 18.dp)) {
        CardTitle(stringResource(R.string.home_at_home), look)
        for (l in lines) Row(Modifier.padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
            T(l.icon, 18, if (l.alert) look.attention else look.sub, modifier = Modifier.width(30.dp))
            T(l.text, 19, if (l.alert) look.attention else look.text)
        }
    }
}

@Composable
fun QuickControls(cfg: TvConfig, look: Look, states: Map<String, EntityState>) {
    Spacer(Modifier.height(20.dp))
    val access = Repo.bundle.collectAsState().value.access
    LazyRow(horizontalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(4.dp)) {
        items(cfg.quick_controls) { id ->
            val s = states[id]
            val on = s?.state in listOf("on", "open", "playing", "unlocked")
            // a Kid or Guest TV (#66): a lock or a door it may not switch is its status, not a button
            val may = access.maySwitch(id)
            Surface(onClick = { HubService.instance?.ha?.press(id) }, enabled = may,
                shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(16.dp)),
                colors = ClickableSurfaceDefaults.colors(containerColor = look.surface.copy(alpha = if (on) .3f else .1f),
                    focusedContainerColor = look.surface.copy(alpha = .4f)),
                border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
                scale = ClickableSurfaceDefaults.scale(focusedScale = 1.06f, pressedScale = 1.06f * PRESSED)) {
                Column(Modifier.padding(14.dp, 10.dp)) {
                    T(s?.name ?: id.substringAfter('.'), 18, look.text)
                    T(s?.state?.replace('_', ' ') ?: "", 16, look.sub)
                    // one a grant added (#150): how long it stays
                    GrantLeftLine(id, look)
                }
            }
        }
    }
}

@Composable
fun Chips(cfg: TvConfig, look: Look, states: Map<String, EntityState>) {
    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        for (id in cfg.sensor_chips) {
            val s = states[id] ?: continue
            val bad = s.state in listOf("unlocked", "open", "on")
            val name = s.name.replace(" Lock", "").replace("Garage Door Garage Door", "Garage Door")
            Row(Modifier.glass(look, 50).padding(14.dp, 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(8.dp).clip(RoundedCornerShape(50)).background(if (bad) look.attention else look.ok))
                Spacer(Modifier.width(8.dp))
                T("$name · ${s.state}", 16, if (bad) look.attention else look.sub)
            }
        }
    }
}

@Composable
fun Notes(look: Look) {
    val bundle by Repo.bundle.collectAsState()
    for (n in bundle.notes.take(2)) {
        T("✎  ${n.text}", 19, look.text, maxLines = 2,
            modifier = Modifier.padding(top = 12.dp).widthIn(max = 480.dp).glass(look, 14).padding(16.dp, 10.dp))
    }
}

@Suppress("UNCHECKED_CAST")
@Composable
fun NewInPlex(look: Look, states: Map<String, EntityState>) {
    val ha by Repo.haConnected.collectAsState()
    val plexNew = Repo.bundle.collectAsState().value.config.entities.plex_new
    val s = states[plexNew]
    if (s == null || s.state in listOf("unavailable", "unknown")) {
        // say so rather than leave a hole where the posters were
        if (ha && plexNew.isNotBlank()) T(stringResource(R.string.home_plex_silent), 16, look.sub, modifier = Modifier.padding(start = SAFE_X, bottom = 8.dp))
        return
    }
    val newItems = (s.attrs["items"] as? List<Map<String, Any?>>).orEmpty()
    val machine = s.attrs["machine_id"] as? String ?: return
    val rows by PlexRows.rows.collectAsState()
    LaunchedEffect(s.attrs["updated"]) { PlexRows.load() }
    val bundle = Repo.bundle.collectAsState().value
    // Remembered: rebuilt on every recomposition (a focus change above recomposes this), the seasonal
    // and Coming soon items were new map instances each time, and every poster of every kept row
    // recomposed in the frame that should have moved the highlight (~55 ms, 2026-11-26).
    val tabs = remember(newItems, rows, bundle.seasonal, bundle.coming_soon, bundle.config.coming_soon) { buildList {
        if (newItems.isNotEmpty()) add("New" to newItems)
        // a season's Plex titles, then its classics to request (Requests.kt)
        bundle.seasonal.forEach { r -> if (r.items.isNotEmpty()) add(r.title to r.asPlexItems()) }
        if (rows.continueWatching.isNotEmpty()) add("Continue" to rows.continueWatching)
        if (rows.thisWeek.isNotEmpty()) add("This week" to rows.thisWeek)
        if (rows.watchlist.isNotEmpty()) add("Watchlist" to rows.watchlist)
        if (rows.leaving.isNotEmpty()) add("Leaving soon" to rows.leaving)
        if (rows.downloads.isNotEmpty()) add("Downloading" to rows.downloads)
        // requested in Overseerr and on its way; the hub sends it only to a TV that has it on
        if (bundle.config.coming_soon && bundle.coming_soon.isNotEmpty()) add("Coming soon" to bundle.coming_soon.map { it.asPlexItem() })
    } }
    if (tabs.isEmpty()) return
    var tab by remember { mutableStateOf(tabs.first().first) }
    val current = tabs.firstOrNull { it.first == tab } ?: tabs.first()
    // every tab's posters, so switching tabs draws a row that is already decoded
    LaunchedEffect(newItems, rows, bundle.seasonal, bundle.coming_soon) { PlexRows.preload(tabs.flatMap { it.second }) }
    val tabItems = remember(tabs) { tabs.toMap() }
    val names = remember(tabs) { tabs.map { it.first } }
    Column { NewInPlexRow(look, s, tabItems, machine, names, current.first) { tab = it } }
}

@Suppress("UNCHECKED_CAST")
@Composable
private fun NewInPlexRow(look: Look, s: EntityState, tabItems: Map<String, List<Map<String, Any?>>>, machine: String,
                         tabs: List<String>, tab: String, onTab: (String) -> Unit) {
    val items = tabItems[tab].orEmpty()
    val ctx = LocalContext.current
    val detailsPath = s.attrs["details"] as? String
    LaunchedEffect(detailsPath, s.attrs["updated"]) { detailsPath?.let { PlexDetails.load(it) } }
    val dayAgo = System.currentTimeMillis() / 1000.0 - 86400
    val fresh = items.count { ((it["added"] as? Number)?.toDouble() ?: 0.0) > dayAgo }
    var menuFor by remember { mutableStateOf<Map<String, Any?>?>(null) }
    // OK on a request tile: "Request <title>?" (OK requests, Back doesn't)
    var askFor by remember { mutableStateOf<Map<String, Any?>?>(null) }
    val requested by Requests.local.collectAsState()
    val scope = rememberCoroutineScope()
    // a soft wash of the highlighted poster's color behind the tabs and the row
    var washFrom by remember { mutableStateOf<String?>(null) }
    var washColor by remember { mutableStateOf(Color.Transparent) }
    LaunchedEffect(washFrom) { washFrom?.let { washColor = posterTint(ctx, it) ?: washColor } ?: run { washColor = Color.Transparent } }
    val wash by androidx.compose.animation.animateColorAsState(washColor, tween(700), label = "wash")
    Column(Modifier.fillMaxWidth().background(Brush.verticalGradient(listOf(Color.Transparent, wash.copy(alpha = wash.alpha * .30f),
        wash.copy(alpha = wash.alpha * .50f))))) {
    // one row, several lists: highlight a name to switch (keeps the photo visible). Coming in
    // from above or below lands on the list showing, so passing through switches nothing.
    Row(Modifier.padding(start = SAFE_X - 8.dp, bottom = 2.dp).tabRow(HomeFocus.req("tab:$tab"), up = { HomeFocus.leftTarget(stay = false) }), verticalAlignment = Alignment.CenterVertically) {
        tabs.forEach { name ->
            val label = when (name) {
                // the lists Homeframe names itself; a season's row keeps the name the server gave it
                "New" -> stringResource(R.string.plex_tab_new); "Continue" -> stringResource(R.string.plex_tab_continue)
                "This week" -> stringResource(R.string.plex_tab_this_week); "Watchlist" -> stringResource(R.string.plex_tab_watchlist)
                "Leaving soon" -> stringResource(R.string.plex_tab_leaving); "Downloading" -> stringResource(R.string.plex_tab_downloading)
                "Coming soon" -> stringResource(R.string.plex_tab_coming_soon); else -> name
            }
            Surface(onClick = { onTab(name) }, modifier = Modifier.homeFocus("tab:$name").spokenTab(name == tab).onFocusChanged { if (it.isFocused) onTab(name) },
                shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
                colors = ClickableSurfaceDefaults.colors(containerColor = Color.Transparent, focusedContainerColor = look.text.copy(alpha = .9f),
                    contentColor = if (name == tab) look.text else look.sub, focusedContentColor = look.onInk),
                scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f, pressedScale = 1.04f * PRESSED)) {
                Text(label, Modifier.padding(10.dp, 4.dp), fontFamily = look.font, fontWeight = if (name == tab) FontWeight.Medium else FontWeight.Normal,
                    fontSize = androidx.compose.ui.unit.TextUnit(20f, androidx.compose.ui.unit.TextUnitType.Sp))
            }
        }
        if (tab == "New" && fresh > 0) T(stringResource(R.string.plex_new_today, fresh.toString()), 14, look.onAccent, FontWeight.Medium,
            Modifier.padding(start = 8.dp).clip(RoundedCornerShape(50)).background(look.accent).padding(10.dp, 2.dp))
    }
    // One row, the current tab's. (Keeping every tab's row composed, KeptPanes, made each highlight
    // move anywhere on Home ~60 ms slower on the Streamer: tried and measured 2026-11-26.)
    // The highlight moves to the new tab in its own frame and the row follows in the next: composing
    // a row of posters took ~100 ms of the Streamer's main thread, all before the highlight showed
    // (2026-11-27 atrace: tab switch 106-198 ms key to frame). Holding Right across the tabs now
    // composes only the row it stops on.
    var t by remember { mutableStateOf(tab) }
    LaunchedEffect(tab) { if (t != tab) { kotlinx.coroutines.android.awaitFrame(); t = tab } }
    // Up from any poster goes to the tab row (once the preview was up, Up used to skip the tabs)
    SideEffect { HomeFocus.activeTab = tab }
    DisposableEffect(Unit) { onDispose { HomeFocus.activeTab = null } }
    val rowState = androidx.compose.foundation.lazy.rememberLazyListState()
    val mem = remember(rowState) { RowMemory(rowState) }
    LazyRow(Modifier.fillMaxWidth().height(196.dp).rowEdges(up = { HomeFocus.tabTarget() }, enter = { mem.enter() }), state = rowState,
        horizontalArrangement = Arrangement.spacedBy(14.dp),
        contentPadding = PaddingValues(vertical = 12.dp, horizontal = SAFE_X), verticalAlignment = Alignment.CenterVertically) {
        items(tabItems[t].orEmpty().distinctBy { Requests.tileKey(it) }, key = { Requests.tileKey(it) }) { it ->
            val rk = plexKey(it["rating_key"])
            val ask = Requests.state(it, requested)
            val askLabel = Requests.label(ask)
            val progress = (it["progress"] as? Number)?.toFloat()
            val playable = rk.isNotEmpty()
            val isNew = ((it["added"] as? Number)?.toDouble() ?: 0.0) > dayAgo - 2 * 86400   // added in the last 3 days
            val poster = (it["poster"] as? String)?.takeIf { p -> p.isNotEmpty() }
            var lit by remember { mutableStateOf(false) }
            val stillDownloading = stringResource(R.string.plex_still_downloading)
            val notYet = stringResource(R.string.plex_not_yet)
            // the art eases in a little while it's highlighted: depth without moving the card
            // (short: a 5 s ease kept the screen redrawing every frame while the next press waited)
            // (the card's own ring and lift say which is highlighted; with the device's animations off the art stays put)
            val zoom by animateFloatAsState(if (lit && !ReduceMotion.on) 1.05f else 1f, tween(if (lit) 400 else 250, easing = LinearOutSlowInEasing), label = "zoom")
            Card(onClick = {
                    if (playable) Apps.openPlex(ctx, machine, rk, expectTitle(it))
                    else if (ask == Requests.REQUESTABLE) askFor = it
                    else android.widget.Toast.makeText(ctx, askLabel ?: if (it.containsKey("eta")) stillDownloading else notYet, android.widget.Toast.LENGTH_SHORT).show()
                },
                onLongClick = { if (playable) menuFor = it },
                modifier = Modifier.width(112.dp).aspectRatio(2f / 3f).homeFocus("poster:$t:${Requests.tileKey(it)}")
                    .onFocusChanged { f ->
                        lit = f.isFocused
                        if (f.isFocused) mem.saw(Requests.tileKey(it), "poster:$t:${Requests.tileKey(it)}")
                        if (f.isFocused) washFrom = poster else if (washFrom == poster) washFrom = null
                        if (playable) { if (f.isFocused) PlexDetails.hover(rk) else PlexDetails.unhover(rk) }
                    }
                    .onKeyEvent { e -> if (e.key == Key.Menu) { if (e.type == KeyEventType.KeyUp) menuFor = it; true } else false },
                shape = CardDefaults.shape(RoundedCornerShape(10.dp)),
                scale = CardDefaults.scale(focusedScale = 1.1f, pressedScale = 1.1f * PRESSED),
                border = CardDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
                colors = CardDefaults.colors(containerColor = look.surface)) {
                Box(Modifier.fillMaxSize()) {
                    // A title without artwork (none, can't be fetched, still coming) is a designed
                    // card, never an empty box: the title set like a poster's, the year under it;
                    // the art fades in over it.
                    var art by remember(poster) { mutableStateOf(if (poster == null) ART_NONE else ART_LOADING) }
                    if (art != ART_SHOWN) NoArtPoster(it["title"] as? String ?: "", (it["year"] as? Number)?.toInt(), look)
                    poster?.let { p ->
                        val req = remember(p) { Images.poster(ctx, plexPic(p)) }
                        AsyncImage(req, it["title"] as? String, Modifier.fillMaxSize().graphicsLayer { scaleX = zoom; scaleY = zoom },
                            contentScale = ContentScale.Crop, onSuccess = { art = ART_SHOWN }, onError = { art = ART_NONE })
                    }
                    // What a title not in Plex is waiting on, as a band along the poster's foot:
                    // a poster's title is mostly at its top, and a label there covered it.
                    if (!playable) {
                        val requestable = ask == Requests.REQUESTABLE
                        Box(Modifier.align(Alignment.BottomCenter).padding(bottom = if (progress != null) 5.dp else 0.dp).fillMaxWidth()
                            .background(if (requestable) look.accent else Color.Black.copy(alpha = .7f)).padding(vertical = 3.dp),
                            contentAlignment = Alignment.Center) {
                            T(if (requestable) stringResource(R.string.plex_request) else askLabel ?: if (it.containsKey("eta")) stringResource(R.string.plex_tab_downloading) else notYet,
                                12, if (requestable) Color.Black else Color.White, FontWeight.Medium)
                        }
                    }
                    if (isNew && progress == null) T("NEW", 11, Color.Black, FontWeight.Medium,
                        Modifier.align(Alignment.BottomEnd).padding(6.dp).clip(RoundedCornerShape(4.dp)).background(look.accent).padding(5.dp, 1.dp))
                    (it["episode"] as? String)?.let { ep ->
                        T(ep, 13, Color.White, FontWeight.Medium,
                            Modifier.align(Alignment.BottomStart).padding(6.dp, 6.dp, 6.dp, if (progress != null) 12.dp else 6.dp)
                                .clip(RoundedCornerShape(6.dp)).background(Color.Black.copy(alpha = .65f)).padding(6.dp, 1.dp))
                    }
                    if (progress != null) Box(Modifier.align(Alignment.BottomStart).fillMaxWidth().height(5.dp).background(Color.Black.copy(alpha = .6f))) {
                        Box(Modifier.fillMaxHeight().fillMaxWidth(progress.coerceIn(.03f, 1f)).background(look.accent))
                    }
                }
            }
        }
    }
    }
    menuFor?.let { m -> PlexMenu(m, machine, look) { menuFor = null } }
    askFor?.let { m ->
        val title = listOfNotNull(m["title"] as? String, (m["year"] as? Number)?.let { "(${it.toInt()})" }).joinToString(" ")
        val id = Requests.tmdbId(m)
        val requestedTitle = stringResource(R.string.plex_requested, title)
        val requestFailed = stringResource(R.string.plex_request_failed)
        // Starts on Cancel: requesting is a move and OK, so a double press of OK on the tile
        // doesn't request a film.
        TileMenu(stringResource(R.string.plex_request_title, title), look, listOf(MenuItem(stringResource(R.string.plex_request)) {
            if (id != null) scope.launch {
                val done = Requests.send(id)
                android.widget.Toast.makeText(ctx, if (done != null) requestedTitle else requestFailed,
                    android.widget.Toast.LENGTH_SHORT).show()
            }
        }, MenuItem(stringResource(R.string.plex_cancel)) {}), focus = 1) { askFor = null }
    }
    Spacer(Modifier.height(10.dp))
}

private const val ART_LOADING = 0
private const val ART_SHOWN = 1
private const val ART_NONE = 2

/** A poster tile's face when there is no artwork: a quiet gradient, the title, the year. */
@Composable
private fun NoArtPoster(title: String, year: Int?, look: Look) {
    Column(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(look.accent.copy(alpha = .30f), Color.Black.copy(alpha = .55f))))
        .padding(8.dp, 12.dp)) {
        Box(Modifier.width(18.dp).height(3.dp).clip(RoundedCornerShape(2.dp)).background(look.accent))
        Spacer(Modifier.height(10.dp))
        T(title, 15, look.text, FontWeight.Medium, maxLines = 4)
        if (year != null) T(year.toString(), 13, look.sub, modifier = Modifier.padding(top = 4.dp))
    }
}

val TILE_W = 132.dp   // 12 tiles + gaps fit inside the title-safe width
val TILE_H = 104.dp

/** One size for every tile so the row reads as a set. "glyph" (default) = the app's mark tinted
 *  to the theme + its name; "banner" = the app's own artwork; "custom" = an icon uploaded in the hub. */
@Composable
fun AppTile(pkg: String, style: String, look: Look, custom: List<String>, modifier: Modifier = Modifier,
            moving: Boolean = false, arr: TvArrangement = TvArrangement(), onLongClick: (() -> Unit)? = null, onClick: () -> Unit) {
    val ctx = LocalContext.current
    var focused by remember { mutableStateOf(false) }
    Card(onClick = onClick, onLongClick = onLongClick,
        modifier = modifier.size(TILE_W * arr.tileScale, TILE_H * arr.tileScale).onFocusChanged { focused = it.isFocused },
        shape = CardDefaults.shape(RoundedCornerShape(14.dp)), scale = CardDefaults.scale(focusedScale = if (moving) 1.14f else arr.tileLift),
        border = CardDefaults.border(border = Border(BorderStroke(1.dp, look.text.copy(alpha = .10f))),
            focusedBorder = Border(BorderStroke(look.ring(if (moving) 4.dp else arr.tileRing.dp), look.accent))),
        colors = CardDefaults.colors(containerColor = look.surface, focusedContainerColor = look.text.copy(alpha = .26f))) {
        val banner = if (style == "banner") Apps.banner(ctx, pkg) else null
        if (banner != null) {
            // named, so the tile has a label like the others (tvcrawl read the garage's banner tiles as blank)
            Image(banner.asImageBitmap(), Apps.label(ctx, pkg), Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            return@Card
        }
        Column(Modifier.fillMaxSize().padding(top = 14.dp, bottom = 10.dp), horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.SpaceBetween) {
            val mark = Modifier.size(48.dp)
            when {
                style == "custom" && pkg in custom ->
                    AsyncImage("${Prefs.hubUrl}/icon/$pkg", null, mark, contentScale = ContentScale.Fit)
                AppMarks.has(pkg) -> AppMarks.Mark(pkg, look.text, 48.dp, label = Apps.label(ctx, pkg))
                else -> Apps.glyph(ctx, pkg, look.text.toArgb())?.let {
                    Image(it.asImageBitmap(), null, mark, contentScale = ContentScale.Fit)
                } ?: AppMarks.Mark(pkg, look.text, 48.dp, label = Apps.label(ctx, pkg))
            }
            T(Apps.label(ctx, pkg), 15, if (focused) look.text else look.sub, FontWeight.Medium,
                Modifier.padding(horizontal = 8.dp))
        }
    }
}

@Composable
fun TextTile(label: String, mark: String, look: Look, modifier: Modifier = Modifier, arr: TvArrangement = TvArrangement(), onClick: () -> Unit) {
    var focused by remember { mutableStateOf(false) }
    Card(onClick = onClick, modifier = modifier.size(TILE_W * arr.tileScale, TILE_H * arr.tileScale).onFocusChanged { focused = it.isFocused },
        shape = CardDefaults.shape(RoundedCornerShape(14.dp)), scale = CardDefaults.scale(focusedScale = arr.tileLift, pressedScale = arr.tileLift * PRESSED),
        border = CardDefaults.border(border = Border(BorderStroke(1.dp, look.text.copy(alpha = .10f))),
            focusedBorder = Border(BorderStroke(look.ring(arr.tileRing.dp), look.accent))),
        colors = CardDefaults.colors(containerColor = look.surface, focusedContainerColor = look.text.copy(alpha = .26f))) {
        Column(Modifier.fillMaxSize().padding(top = 10.dp, bottom = 10.dp), verticalArrangement = Arrangement.SpaceBetween,
            horizontalAlignment = Alignment.CenterHorizontally) {
            AppMarks.Mark(mark, look.text, 48.dp, Modifier.padding(top = 4.dp))
            T(label, 15, if (focused) look.text else look.sub, FontWeight.Medium)
        }
    }
}

@Composable
fun MessageBanner(look: Look, modifier: Modifier) {
    val m by Repo.message.collectAsState()
    val mm = m
    var visible by remember(mm) { mutableStateOf(mm != null && mm.until > System.currentTimeMillis()) }
    LaunchedEffect(mm) { if (mm != null) { delay((mm.until - System.currentTimeMillis()).coerceAtLeast(0)); visible = false } }
    AnimatedVisibility(visible && mm != null, modifier, enter = fadeIn(tween(200)), exit = fadeOut(tween(250))) {
        Column(Modifier.widthIn(max = 640.dp).clip(RoundedCornerShape(16.dp)).background(look.chip).padding(28.dp, 18.dp)) {
            if (!mm?.title.isNullOrEmpty()) T(mm!!.title, 22, look.sub)
            T(mm?.text ?: "", 28, look.text, maxLines = 4)
        }
    }
}

/**
 * Bedtime mode: dim everything when the house is going to sleep. The house's own
 * sleep state decides (its sleep entity, Setup → Look → Night, drowsy/asleep: the one
 * night owner the wall panels follow too); the configured clock window is the fallback
 * when the house has not said, or has no sleep entity.
 */
fun inBedtime(cfg: TvConfig, now: LocalTime, sleep: String?): Boolean {
    if (!cfg.bedtime.enabled) return false
    val after = runCatching { LocalTime.parse(cfg.bedtime.after) }.getOrDefault(LocalTime.of(22, 0))
    val until = runCatching { LocalTime.parse(cfg.bedtime.until) }.getOrDefault(LocalTime.of(6, 0))
    val byClock = if (after > until) now >= after || now < until else now in after..until
    return when {
        sleep != null && (sleep in cfg.asleep_states || sleep in cfg.drowsy_states) -> true
        sleep == null || sleep in listOf("", "unknown", "unavailable") -> byClock
        else -> byClock && sleep != "awake"
    }
}

@Composable
fun BedtimeDim(cfg: TvConfig) {
    if (!cfg.bedtime.enabled) return
    val now = rememberNow().toLocalTime()
    val sleep = Repo.states.collectAsState().value[cfg.sleep_entity]?.state
    val inWindow = inBedtime(cfg, now, sleep)
    // eases in over a couple of seconds rather than snapping at 10:00
    val a by animateFloatAsState(if (inWindow) 1f else 0f, tween(2500), label = "bedtime")
    if (a > 0f) {
        Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = .40f * a)))
        // wind-down: a warm amber wash, like a lamp instead of a screen
        if (cfg.bedtime.warm) Box(Modifier.fillMaxSize().background(Color(0xFFFF8A2A).copy(alpha = .10f * a)))
    }
}

/** A Plex row's poster: a path the publisher named (on the hub, or Home Assistant's old files),
 *  or a full hub URL (the seasonal rows). See PlexSource. */
fun plexPic(p: String) = PlexSource.url(p)

fun plexKey(v: Any?) = (v as? Number)?.toLong()?.toString() ?: (v?.toString() ?: "")

/** What Plex's media session will call this item: the episode title for episodes. */
fun expectTitle(it: Map<String, Any?>) = (it["episode_title"] as? String)?.takeIf { it.isNotEmpty() } ?: (it["title"] as? String ?: "")

/** Long-press / Menu on a poster. */
@Composable
fun PlexMenu(it: Map<String, Any?>, machine: String, look: Look, onDismiss: () -> Unit) {
    val ctx = LocalContext.current
    val rk = plexKey(it["rating_key"])
    val left = (it["left_min"] as? Number)?.toInt()
    val title = listOfNotNull(it["title"] as? String, it["episode"] as? String).joinToString("  ·  ")
    fun act(action: String, key: String = rk, done: String) {
        TvActions.run("plex_action", mapOf("rating_key" to key, "action" to action))
        android.widget.Toast.makeText(ctx, done, android.widget.Toast.LENGTH_SHORT).show()
    }
    val markedWatched = stringResource(R.string.plex_marked_watched)
    val markedUnwatched = stringResource(R.string.plex_marked_unwatched)
    val hiddenFromNew = stringResource(R.string.plex_hidden_from_new)
    val items = buildList {
        add(MenuItem(if (left != null) stringResource(R.string.plex_resume_left, left.toString()) else stringResource(R.string.plex_play)) { Apps.openPlex(ctx, machine, rk, expectTitle(it)) })
        PlexDetails.all.value[rk]?.let { d -> add(MenuItem(stringResource(R.string.plex_watch_trailer)) { PlexDetails.trailer(ctx, d) }) }
        // watched / hide go through the house's own Plex script (hook tv_plex_action)
        if (TvActions.available(Repo.bundle.value.config, "plex_action")) {
            add(MenuItem(stringResource(R.string.plex_mark_watched)) { act("watched", done = markedWatched) })
            if (left != null) add(MenuItem(stringResource(R.string.plex_mark_unwatched)) { act("unwatched", done = markedUnwatched) })
            add(MenuItem(stringResource(R.string.plex_hide_from_new)) {
                act("hide", plexKey(it["show_rating_key"] ?: it["rating_key"]), hiddenFromNew)
            })
        }
        add(MenuItem(stringResource(R.string.plex_open)) { Apps.launch(ctx, Apps.PLEX) })
    }
    TileMenu(title, look, items, onDismiss = onDismiss)
}


/** The average color of a poster (an 8x8 decode), saturated a touch for the row's wash. */
suspend fun posterTint(ctx: android.content.Context, path: String): Color? = runCatching {
    val r = coil.request.ImageRequest.Builder(ctx).data(plexPic(path)).size(8).allowHardware(false).build()
    val bmp = (ctx.imageLoader.execute(r).drawable as? android.graphics.drawable.BitmapDrawable)?.bitmap ?: return null
    var rr = 0L; var gg = 0L; var bb = 0L; var n = 0
    for (x in 0 until bmp.width) for (y in 0 until bmp.height) {
        val c = bmp.getPixel(x, y); rr += (c shr 16) and 255; gg += (c shr 8) and 255; bb += c and 255; n++
    }
    if (n == 0) return null
    val hsv = FloatArray(3)
    android.graphics.Color.RGBToHSV((rr / n).toInt(), (gg / n).toInt(), (bb / n).toInt(), hsv)
    hsv[1] = (hsv[1] * 1.3f).coerceAtMost(.85f); hsv[2] = hsv[2].coerceIn(.35f, .75f)
    Color(android.graphics.Color.HSVToColor(hsv))
}.getOrNull()

/** "Demo house", top center over every screen while the demo runs: not something to press. */
@Composable
fun DemoBadge(look: Look, modifier: Modifier = Modifier) {
    Row(modifier.padding(top = 18.dp).clip(RoundedCornerShape(50)).background(Color.Black.copy(alpha = .55f))
        .padding(horizontal = 18.dp, vertical = 7.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(9.dp).clip(RoundedCornerShape(50)).background(look.accent))
        Spacer(Modifier.width(10.dp))
        T(stringResource(R.string.home_demo_label), 17, Color.White.copy(alpha = .92f), FontWeight.Medium)
    }
}

/** The mark and one line, center screen, until the TV's config has arrived; fades away after. */
@Composable
private fun StartingUp(waiting: Boolean, look: Look) {
    val a by animateFloatAsState(if (waiting) 1f else 0f, tween(if (waiting) 0 else 400), label = "starting")
    if (a == 0f) return
    Column(Modifier.fillMaxSize().graphicsLayer { alpha = a }, verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.CenterHorizontally) {
        androidx.compose.foundation.Image(androidx.compose.ui.res.painterResource(R.drawable.ic_launcher_foreground), null,
            Modifier.size(144.dp))
        T(stringResource(if (Demo.active) R.string.home_opening_demo else R.string.home_connecting), 24, look.sub)
    }
}
