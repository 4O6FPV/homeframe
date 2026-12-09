package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.*
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.input.key.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlin.math.sin
import kotlin.random.Random

object Morning {
    /** Until when the morning board stays up (0 = not showing). On disk too: the system can kill
     *  the app (an ANR elsewhere on the Shield took it down at 07:03, 2026-10-29) and the restart
     *  came back on the home screen with the brief gone. */
    @Volatile var until = 0L
        set(value) { field = value; runCatching { prefs().edit().putLong("until", value).apply() } }
    fun showing() = until > System.currentTimeMillis()
    /** After a restart: the board is still due if its time has not run out. */
    fun restore() { runCatching { prefs().getLong("until", 0L) }.getOrDefault(0L).takeIf { it > System.currentTimeMillis() }?.let { until = it } }
    // the demo house's brief is kept apart: leaving or entering the demo never brings the other's back
    private fun prefs() = Repo.appContext.getSharedPreferences(if (Demo.active) "morning_demo" else "morning", android.content.Context.MODE_PRIVATE)
    val NOTES = listOf(
        "Have a wonderful day.", "You make this house a home.", "Coffee first, then conquer the day.",
        "{pets} love you very much.", "Today's going to be a good one.", "Proud of you. Go get 'em.",
        "Don't forget to hug each other before you go.", "Small steps still move you forward.",
        "You are loved more than you know.", "Make today a little brighter for someone.")
}

/**
 * A full-screen sky for the current weather; dim, for a dark bedroom. Still: it used to drift its
 * clouds, rain and twinkle at 60 frames a second for the whole night (the night face, all night;
 * MOT-7 allows no drift of a background, and nothing should keep drawing at rest, 2026-11-27).
 * A fresh scatter each time the screen is shown is its only change.
 */
@Composable
fun WeatherBackdrop(condition: String, modifier: Modifier = Modifier) {
    val t = .35f
    val fast = .5f
    val slow = .25f
    val rain = condition in listOf("rainy", "pouring", "lightning-rainy")
    val snow = condition in listOf("snowy", "snowy-rainy", "hail")
    val cloudy = condition in listOf("cloudy", "fog", "partlycloudy", "windy", "windy-variant") || rain || snow
    val clear = condition in listOf("sunny", "partlycloudy")
    val (top, bottom) = when {
        rain || snow -> Color(0xFF1C2532) to Color(0xFF0B1017)
        condition == "clear-night" -> Color(0xFF0B1230) to Color(0xFF05070F)
        cloudy -> Color(0xFF2A3442) to Color(0xFF10151C)
        else -> Color(0xFF2E5C8A) to Color(0xFF0F1E2E)
    }
    val drops = remember { List(140) { Triple(Random.nextFloat(), Random.nextFloat(), .6f + Random.nextFloat() * .8f) } }
    val clouds = remember { List(7) { Triple(Random.nextFloat(), .08f + Random.nextFloat() * .45f, .7f + Random.nextFloat() * .9f) } }
    Canvas(modifier.fillMaxSize()) {
        val w = size.width; val h = size.height
        drawRect(Brush.verticalGradient(listOf(top, bottom)))
        if (clear) {
            val c = Offset(w * .78f, h * .2f)
            val pulse = 1f + .04f * sin(slow * 2 * Math.PI).toFloat()
            drawCircle(Brush.radialGradient(listOf(Color(0x66FFD27A), Color.Transparent), c, h * .45f * pulse), h * .45f * pulse, c)
            drawCircle(Color(0xCCFFE2A8), h * .06f, c)
        }
        if (condition == "clear-night") for ((x, y, s) in drops.take(60)) {
            val a = .3f + .4f * ((sin((slow + x * 7) * 2 * Math.PI).toFloat() + 1) / 2)
            drawCircle(Color.White.copy(alpha = a), 1.5f * s, Offset(x * w, y * h * .6f))
        }
        // soft, feathered cloud banks drifting across (no hard edges)
        if (cloudy) for ((x, y, s) in clouds) {
            val cx = ((x + t * .25f * s) % 1.4f - .2f) * w
            val a = if (rain || snow) .05f else .07f
            for (k in 0 until 5) {
                val r = h * .16f * s * (1f + (k % 3) * .3f)
                val c = Offset(cx + k * h * .11f * s, y * h + ((k * 37) % 5 - 2) * h * .012f)
                drawCircle(Brush.radialGradient(listOf(Color.White.copy(alpha = a), Color.Transparent), c, r), r, c)
            }
        }
        if (rain) for ((x, y, s) in drops) {
            val yy = ((y + fast * s) % 1f) * h
            val xx = x * w - yy * .12f
            drawLine(Color(0x558CC8FF), Offset(xx, yy), Offset(xx - 6f * s, yy + 26f * s), 1.6f * s, StrokeCap.Round)
        }
        if (snow) for ((x, y, s) in drops) {
            val yy = ((y + slow * .4f * s) % 1f) * h
            val xx = x * w + sin((yy / h + x) * 6).toFloat() * 18f
            drawCircle(Color.White.copy(alpha = .55f), 2.4f * s, Offset(xx, yy))
        }
        drawRect(Color.Black.copy(alpha = .35f))          // keep it dim
    }
}

/** Which loop to play for HA's weather condition (clips on the hub; before sunrise, clear = stars). */
fun clipFor(condition: String): String {
    val dark = Repo.state("sun.sun")?.state == "below_horizon"
    return when (condition) {
        "rainy", "pouring", "lightning", "lightning-rainy" -> "rain"
        "snowy", "snowy-rainy", "hail" -> "snow"
        "fog" -> "fog"
        "cloudy" -> "overcast"
        "partlycloudy", "windy", "windy-variant" -> if (dark) "night" else "partly"
        "sunny" -> "sunny"                         // the soft, dark-red sunrise: never a bright blue sky
        "clear-night" -> "night"
        else -> "overcast"
    }
}

/**
 * The brief's background: a muted looping clip for the weather, faded up from black over a
 * minute and capped dim (darker still before 7 AM), so it eases you awake. The drawn sky is
 * the fallback if the clip can't play.
 */
@androidx.annotation.OptIn(androidx.media3.common.util.UnstableApi::class)
@Composable
fun ClipBackdrop(condition: String) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val name = clipFor(condition)
    // the demo house has no clips (nothing is fetched in the demo): the drawn sky
    var failed by remember(name) { mutableStateOf(Demo.active) }
    val fade = remember { Animatable(0f) }
    LaunchedEffect(Unit) { fade.animateTo(1f, tween(60_000, easing = LinearEasing)) }
    val early = java.time.LocalTime.now().hour < 7
    val maxLight = if (early) .38f else .5f
    // a looping clip is motion nobody asked for with the device's animations off (ReduceMotion): the drawn, still sky
    if (failed || ReduceMotion.on) WeatherBackdrop(condition) else {
        val player = remember(name) {
            androidx.media3.exoplayer.ExoPlayer.Builder(ctx).build().apply {
                setMediaItem(androidx.media3.common.MediaItem.fromUri("${Prefs.hubUrl}/clip/$name?t=${Prefs.tvToken}"))
                repeatMode = androidx.media3.common.Player.REPEAT_MODE_ONE
                volume = 0f
                // a backdrop, not sound: no audio track at all, so it opens no audio output that
                // Android (and Home Assistant reading it) would count as playing (#107)
                trackSelectionParameters = trackSelectionParameters.buildUpon()
                    .setTrackTypeDisabled(androidx.media3.common.C.TRACK_TYPE_AUDIO, true).build()
                addListener(object : androidx.media3.common.Player.Listener {
                    override fun onPlayerError(error: androidx.media3.common.PlaybackException) { failed = true }
                })
                playWhenReady = true
                prepare()
            }
        }
        DisposableEffect(player) { onDispose { player.release() } }
        androidx.compose.ui.viewinterop.AndroidView({ androidx.media3.ui.PlayerView(it).apply {
            useController = false
            resizeMode = androidx.media3.ui.AspectRatioFrameLayout.RESIZE_MODE_ZOOM
            this.player = player
        } }, Modifier.fillMaxSize())
    }
    // black veil: starts fully dark, lifts to the cap
    Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = 1f - fade.value * maxLight)))
}

@Composable
fun MorningScreen(look: Look, activity: HomeActivity) {
    val states by Repo.states.collectAsState()
    val w by Repo.weather.collectAsState()
    val events by Repo.events.collectAsState()
    val cfg = Repo.bundle.collectAsState().value.config
    val now = rememberNow()
    val focus = remember { FocusRequester() }
    // a status board, not a slideshow: hold off the screensaver while it's up (HA turns the TV off later)
    val view = androidx.compose.ui.platform.LocalView.current
    DisposableEffect(view) { view.keepScreenOn = true; onDispose { view.keepScreenOn = false } }
    LaunchedEffect(Unit) {
        // How long it will stay up, for the hub's check that the TV went off after it (health.py).
        HubService.instance?.hub?.event("morning_shown",
            Morning.until.takeIf { it > 0 }?.let { ((it - System.currentTimeMillis()) / 60_000).coerceAtLeast(1).toString() }.orEmpty())
        runCatching { focus.requestFocus() }
        while (true) { delay(30_000); if (Morning.until in 1 until System.currentTimeMillis()) { activity.screen.value = "home"; break } }
    }
    // Left on purpose (Back, Home, another screen): it is done for today, a restart must not bring it back.
    DisposableEffect(Unit) { onDispose { if (activity.screen.value != "morning") Morning.until = 0L } }
    val house = cfg.entities
    // The hub's brief for whoever is in this room (Model.kt Brief): their names, else everyone home.
    val brief = Repo.bundle.collectAsState().value.brief
    val home = BriefText.names(brief).ifEmpty { house.homeNames(states) }
    val notes = remember(house.pet_names, cfg.morning_notes) { notesFor(cfg.morning_notes, Morning.NOTES, house.pet_names) }
    val greet = stringResource(when (now.hour) { in 4..11 -> R.string.morning_good_morning; in 12..16 -> R.string.morning_good_afternoon; else -> R.string.morning_good_evening })
    var noteIdx by remember { mutableIntStateOf((System.currentTimeMillis() / 86_400_000L % notes.size).toInt()) }
    LaunchedEffect(Unit) { while (true) { delay(25_000); noteIdx++ } }

    Box(Modifier.fillMaxSize().focusRequester(focus).onKeyEvent { e ->
        if (e.type == KeyEventType.KeyUp) { activity.screen.value = "home"; true } else true     // any button: home screen
    }.focusable()) {
        ClipBackdrop(w?.condition ?: "cloudy")
        Column(Modifier.fillMaxSize().padding(horizontal = SAFE_X + 20.dp, vertical = SAFE_Y + 10.dp)) {
            Row(verticalAlignment = Alignment.Top) {
                Column(Modifier.weight(1f)) {
                    T(if (home.isNotEmpty()) stringResource(R.string.morning_greeting_to, greet) else greet, 64, Color.White.copy(alpha = .92f), FontWeight.Light)
                    if (home.isNotEmpty()) T(BriefText.joinNames(home), 64, Color.White.copy(alpha = .92f), FontWeight.Light)
                    T(Fmt.dayDate(now), 26, Color.White.copy(alpha = .6f), modifier = Modifier.padding(top = 6.dp))
                }
                T(Fmt.clock(now), 110, Color.White.copy(alpha = .85f), FontWeight.Light)
            }
            Spacer(Modifier.weight(1f))
            Row(horizontalArrangement = Arrangement.spacedBy(24.dp)) {
                // weather
                MorningCard(stringResource(R.string.morning_weather), Modifier.weight(1.2f)) {
                    val ww = w
                    if (ww?.temp == null) T("—", 22, Color.White) else {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            WeatherIcon(ww.condition, 64.dp, Color.White)
                            Spacer(Modifier.width(14.dp))
                            Column {
                                T("${ww.temp.toInt()}°  ${Weathers.label(ww.condition)}", 28, Color.White)
                                ww.today?.let { d -> T(highLow(d.high, d.low, d.precip), 18, Color.White.copy(alpha = .65f)) }
                            }
                        }
                        Spacer(Modifier.height(12.dp))
                        Row(horizontalArrangement = Arrangement.spacedBy(18.dp)) {
                            for (hh in ww.hoursAhead().take(6)) Column(horizontalAlignment = Alignment.CenterHorizontally) {
                                T(runCatching { java.time.OffsetDateTime.parse(hh.time).atZoneSameInstant(ZoneId.systemDefault())
                                    .let(Fmt::hour).lowercase() }.getOrDefault(""), 14, Color.White.copy(alpha = .55f))
                                val hr = runCatching { java.time.OffsetDateTime.parse(hh.time).atZoneSameInstant(ZoneId.systemDefault()).hour }.getOrDefault(12)
                                WeatherIcon(hh.condition, 28.dp, Color.White, animate = false, night = hr < 7 || hr >= 19)
                                T("${hh.high?.toInt() ?: "–"}°", 16, Color.White)
                            }
                        }
                    }
                }
                // today
                MorningCard(stringResource(R.string.morning_today), Modifier.weight(1f)) {
                    val hide = cfg.calendar_hide.map { it.lowercase() }
                    val today = LocalDate.now()
                    val todays = BriefText.events(events, brief).filter { e -> hide.none { e.title.lowercase().contains(it) } }
                        .filter { ZonedDateTime.ofInstant(java.time.Instant.ofEpochMilli(it.start), ZoneId.systemDefault()).toLocalDate() == today }
                    // gone once she's left, or half an hour after the time (same rule as the home screen)
                    val leaves = InfoPanel.leaveBys(house, states)
                    for (lb in leaves) T(InfoPanel.leaveText(lb), 20, Color(0xFFFFD27A))
                    // the brief's own: when to leave for their first event with a place, sleep, notes for them
                    // (everyone's in the room, named, a couple of lines each)
                    val briefLines = BriefText.lines(brief)
                    // the house's next trip, as every screen says it
                    BriefText.trip(Repo.bundle.collectAsState().value.trip, brief)?.let { T("✈  $it", 20, Color.White) }
                    for (l in briefLines) {
                        if (l.leave) T(l.text, 20, Color(0xFFFFD27A))
                        else T(l.text, 17, Color.White.copy(alpha = .75f), modifier = Modifier.padding(top = 4.dp))
                    }
                    val briefLeaves = briefLines.filter { it.leave }
                    if (leaves.isNotEmpty()) {
                        // the leave-by already allows for the slower of the drives (Waze, live traffic)
                        val drive = house.travel
                            .mapNotNull { id -> states[id]?.let { it to (it.state.toDoubleOrNull() ?: return@let null) } }.maxByOrNull { it.second }
                        if (drive != null) T("${drive.second.toInt()} min drive with traffic" +
                            ((drive.first.attrs["route"] as? String)?.let { " · via $it" } ?: ""), 16, Color.White.copy(alpha = .6f))
                    }
                    if (todays.isEmpty() && leaves.isEmpty() && briefLeaves.isEmpty()) T(stringResource(R.string.brief_nothing_on), 20, Color.White.copy(alpha = .7f))
                    for (e in todays.take(4)) {
                        val tm = if (e.allDay) stringResource(R.string.brief_all_day) else ZonedDateTime.ofInstant(java.time.Instant.ofEpochMilli(e.start), ZoneId.systemDefault())
                            .let(Fmt::time)
                        val (color, icon) = calStyle(cfg, e.calendar, Color.White)
                        Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(8.dp).clip(androidx.compose.foundation.shape.RoundedCornerShape(50)).background(color))
                            Spacer(Modifier.width(10.dp))
                            T("$tm  ·  ${if (icon.isNotEmpty()) "$icon " else ""}${e.title}", 19, Color.White)
                        }
                    }
                }
                // car + house
                MorningCard(stringResource(R.string.morning_before_you_go), Modifier.weight(1f)) {
                    val car = house.car
                    states[car.range]?.state?.toDoubleOrNull()?.let { mi ->
                        val pct = states[car.level]?.state?.takeIf { it.toDoubleOrNull() != null }
                        val plugged = states[car.cable]?.state == "on"
                        T("${car.name.ifBlank { "Car" }}  ${mi.toInt()} mi" + (pct?.let { " · $it%" } ?: ""), 20, if (mi < 60) Color(0xFFFFC266) else Color.White)
                        if (car.cable.isNotBlank()) T(when {
                            plugged -> "Plugged in"
                            mi < 100 -> "Plug in tonight"
                            else -> "Not plugged in"
                        }, 16, if (!plugged && mi < 100) Color(0xFFFFC266) else Color.White.copy(alpha = .6f))
                    }
                    (states[house.packages]?.state?.toDoubleOrNull() ?: 0.0).takeIf { it >= 1 }?.let {
                        T("${it.toInt()} package${if (it >= 2) "s" else ""} at the door", 19, Color(0xFFFFC266), modifier = Modifier.padding(top = 8.dp))
                    }
                    val door = house.names[house.front_lock] ?: "Front door"
                    states[house.front_lock]?.state?.let { T(if (it == "locked") "$door locked" else "$door $it", 17,
                        Color.White.copy(alpha = .6f), modifier = Modifier.padding(top = 8.dp)) }
                }
            }
            Spacer(Modifier.height(36.dp))
            AnimatedContent(notes[noteIdx.mod(notes.size)], transitionSpec = { fadeIn(tween(1200)) togetherWith fadeOut(tween(1200)) },
                label = "note", modifier = Modifier.align(Alignment.CenterHorizontally)) { n ->
                T("♡  $n", 26, Color.White.copy(alpha = .75f), FontWeight.Light)
            }
            // as the night screen says it: nothing on the brief said how to leave it
            T(stringResource(R.string.morning_any_button), 15, Color.White.copy(alpha = .4f),
                modifier = Modifier.align(Alignment.CenterHorizontally).padding(top = 10.dp))
        }
    }
}

@Composable
private fun MorningCard(title: String, modifier: Modifier, content: @Composable ColumnScope.() -> Unit) {
    Column(modifier.background(Color.Black.copy(alpha = .28f), androidx.compose.foundation.shape.RoundedCornerShape(22.dp)).padding(24.dp, 20.dp)) {
        T(title.uppercase(), 14, Color.White.copy(alpha = .5f), FontWeight.Medium, Modifier.padding(bottom = 12.dp))
        content()
    }
}
