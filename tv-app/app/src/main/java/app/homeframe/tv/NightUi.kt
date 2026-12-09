package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime

/**
 * The night board: the morning brief's evening twin. Goodnight (from any TV, or voice) turns the
 * bedroom TV on to it — tomorrow's weather, plans and alarms, and whether the house is locked up.
 * Any button puts it away and the TV is yours; left alone, it turns the TV off when its time is up,
 * so a screen nobody looked at does not glow all night.
 */
object Night {
    /** Until when the night board stays up (0 = not showing). On disk for the same reason as [Morning.until]. */
    @Volatile var until = 0L
        set(value) { field = value; runCatching { prefs().edit().putLong("until", value).apply() } }
    fun showing() = until > System.currentTimeMillis()
    fun restore() { runCatching { prefs().getLong("until", 0L) }.getOrDefault(0L).takeIf { it > System.currentTimeMillis() }?.let { until = it } }
    private fun prefs() = Repo.appContext.getSharedPreferences("night", android.content.Context.MODE_PRIVATE)
    val NOTES = listOf(
        "Sleep well.", "Today was a good one.", "{pets} are tucked in.",
        "Rest up — tomorrow's yours.", "Lucky to share this house with you.", "Goodnight.",
        "Whatever's left can wait until morning.", "Sweet dreams.")
}

/**
 * The night board's colors: the theme's night stage on its own ground (window "theme", unless
 * its night face is the photo), else today's starry sky with white ink; see Looks.kt.
 */
private class NightInk(look: Look) {
    val themed = look.themed && look.ground != null && look.nightFace != "photo"
    val hi = if (themed) look.text else Color.White.copy(alpha = .85f)
    val body = if (themed) look.text else Color.White
    val soft = if (themed) look.sub else Color.White.copy(alpha = .7f)
    val dim = if (themed) look.sub else Color.White.copy(alpha = .55f)
    val faint = if (themed) look.sub.copy(alpha = look.sub.alpha * .6f) else Color.White.copy(alpha = .35f)
    val label = if (themed) look.sub else Color.White.copy(alpha = .45f)
    val card = if (themed) (look.card ?: look.surface) else Color.Black.copy(alpha = .32f)
    val attention = if (themed) look.attention else Color(0xFFFFC266)
    /** The clock: the theme's display face at its figure weight when themed. */
    val clockSize = if (themed && look.nightFace == "clock") 140 else 100
}

@Composable
fun NightScreen(activity: HomeActivity, look: Look = LocalLook.current) {
    val ink = remember(look) { NightInk(look) }
    val states by Repo.states.collectAsState()
    val w by Repo.weather.collectAsState()
    val events by Repo.events.collectAsState()
    val cfg = Repo.bundle.collectAsState().value.config
    val now = rememberNow()
    val focus = remember { FocusRequester() }
    val view = androidx.compose.ui.platform.LocalView.current
    DisposableEffect(view) { view.keepScreenOn = true; onDispose { view.keepScreenOn = false } }
    LaunchedEffect(Unit) {
        HubService.instance?.hub?.event("night_shown")
        runCatching { focus.requestFocus() }
        // Nobody put it away: the TV goes off (the server's, or the house's own script for it).
        while (true) {
            delay(30_000)
            if (Night.until in 1 until System.currentTimeMillis()) {
                Night.until = 0L
                TvActions.run("button", mapOf("action" to "tv_off"))
                activity.screen.value = "home"
                break
            }
        }
    }
    // Put away (a button, Home, another screen): done for tonight; a restart must not bring it back.
    DisposableEffect(Unit) { onDispose { if (activity.screen.value != "night") Night.until = 0L } }

    val house = cfg.entities
    val home = house.homeNames(states)
    val notes = remember(house.pet_names, cfg.night_notes) { notesFor(cfg.night_notes, Night.NOTES, house.pet_names) }
    val tomorrow = LocalDate.now().plusDays(if (now.hour < 4) 0 else 1)        // after midnight, "tomorrow" is today
    var noteIdx by remember { mutableIntStateOf((System.currentTimeMillis() / 86_400_000L % notes.size).toInt()) }
    LaunchedEffect(Unit) { while (true) { delay(30_000); noteIdx++ } }
    val dim = ink.dim

    Box(Modifier.fillMaxSize().focusRequester(focus).onKeyEvent { e ->
        if (e.type == KeyEventType.KeyUp) { Night.until = 0L; activity.screen.value = "home"; true } else true
    }.focusable()) {
        if (ink.themed) ThemeGround(look) else {
            // Stars, dimmer than the morning's sky: it is for a dark bedroom.
            WeatherBackdrop("clear-night")
            Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = .3f)))
        }
        Column(Modifier.fillMaxSize().padding(horizontal = SAFE_X + 20.dp, vertical = SAFE_Y + 10.dp)) {
            Row(verticalAlignment = Alignment.Top) {
                Column(Modifier.weight(1f)) {
                    T(stringResource(if (home.isNotEmpty()) R.string.night_goodnight_to else R.string.night_goodnight), 60, ink.hi, FontWeight.Light)
                    if (home.isNotEmpty()) T(BriefText.joinNames(home), 60, ink.hi, FontWeight.Light)
                    T(stringResource(R.string.night_tomorrow_is, Fmt.dayDate(tomorrow)), 24, dim, modifier = Modifier.padding(top = 6.dp))
                }
                if (ink.themed) F(Fmt.clock(now), ink.clockSize, ink.soft)
                else T(Fmt.clock(now), 100, Color.White.copy(alpha = .7f), FontWeight.Light)
            }
            Spacer(Modifier.weight(1f))
            Row(horizontalArrangement = Arrangement.spacedBy(24.dp)) {
                NightCard(stringResource(R.string.night_weather), Modifier.weight(1f), ink, look) {
                    val day = w?.days?.getOrNull(if (now.hour < 4) 0 else 1)
                    if (day == null) T("—", 22, ink.body) else Row(verticalAlignment = Alignment.CenterVertically) {
                        WeatherIcon(day.condition, 60.dp, ink.body, animate = false)
                        Spacer(Modifier.width(14.dp))
                        Column {
                            T(Weathers.label(day.condition), 26, ink.body)
                            T(highLow(day.high, day.low, day.precip), 18, dim)
                        }
                    }
                }
                NightCard(stringResource(R.string.night_tomorrow), Modifier.weight(1f), ink, look) {
                    val hide = cfg.calendar_hide.map { it.lowercase() }
                    val plans = events.filter { e -> hide.none { e.title.lowercase().contains(it) } }
                        .filter { ZonedDateTime.ofInstant(Instant.ofEpochMilli(it.start), ZoneId.systemDefault()).toLocalDate() == tomorrow }
                    if (plans.isEmpty()) T(stringResource(R.string.brief_nothing_on), 20, ink.soft)
                    for (e in plans.take(4)) {
                        val tm = if (e.allDay) stringResource(R.string.brief_all_day) else ZonedDateTime.ofInstant(Instant.ofEpochMilli(e.start), ZoneId.systemDefault())
                            .let(Fmt::time)
                        val (color, icon) = calStyle(cfg, e.calendar, ink.body)
                        Row(Modifier.padding(top = 6.dp), verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(8.dp).clip(RoundedCornerShape(50)).background(color))
                            Spacer(Modifier.width(10.dp))
                            T("$tm  ·  ${if (icon.isNotEmpty()) "$icon " else ""}${e.title}", 19, ink.body)
                        }
                    }
                }
                NightCard(stringResource(R.string.night_tonight), Modifier.weight(1f), ink, look) {
                    // Alarms, the house locked up (or what is not), and tomorrow's sunrise: the info panel's own lines.
                    for (line in InfoPanel.lines(listOf("alarms", "doors", "sun"), states, guest = false, cfg = cfg, room = Prefs.room))
                        T("${line.icon}  ${line.text}", 19, if (line.alert) ink.attention else ink.body, modifier = Modifier.padding(top = 4.dp))
                    states[house.car.range]?.state?.toDoubleOrNull()?.let { mi ->
                        val plugged = states[house.car.cable]?.state == "on"
                        val low = mi < 100 && !plugged
                        val plug = if (house.car.cable.isBlank()) "" else " · " + if (plugged) "plugged in" else if (low) "plug in tonight" else "not plugged in"
                        T("⚡  ${house.car.name.ifBlank { "Car" }} ${mi.toInt()} mi$plug",
                            19, if (low) ink.attention else ink.body, modifier = Modifier.padding(top = 4.dp))
                    }
                }
            }
            Spacer(Modifier.height(32.dp))
            AnimatedContent(notes[noteIdx.mod(notes.size)], transitionSpec = { fadeIn(tween(1500)) togetherWith fadeOut(tween(1500)) },
                label = "note", modifier = Modifier.align(Alignment.CenterHorizontally)) { n ->
                T("☾  $n", 24, if (ink.themed) ink.soft else Color.White.copy(alpha = .65f), FontWeight.Light)
            }
            T(stringResource(R.string.night_any_button), 15, ink.faint,
                modifier = Modifier.align(Alignment.CenterHorizontally).padding(top = 10.dp))
        }
    }
}

/** "High 71° · Low 54°", with the chance of rain from 20% up; the morning brief says it the same way. */
@Composable
fun highLow(high: Double?, low: Double?, precip: Int?): String {
    val hi = high?.toInt()?.toString() ?: "–"
    val lo = low?.toInt()?.toString() ?: "–"
    val rain = (precip ?: 0).takeIf { it >= 20 }
    return if (rain != null) stringResource(R.string.brief_high_low_rain, hi, lo, rain.toString()) else stringResource(R.string.brief_high_low, hi, lo)
}

@Composable
private fun NightCard(title: String, modifier: Modifier, ink: NightInk, look: Look, content: @Composable ColumnScope.() -> Unit) {
    val shape = RoundedCornerShape(if (ink.themed) look.r(22) else 22.dp)
    Column(modifier.background(ink.card, shape).padding(24.dp, 20.dp)) {
        T(title.uppercase(), 14, ink.label, FontWeight.Medium, Modifier.padding(bottom = 12.dp))
        content()
    }
}
