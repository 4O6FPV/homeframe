package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import androidx.compose.animation.core.*
import androidx.compose.foundation.Canvas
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import java.time.OffsetDateTime
import java.time.ZoneId

/** Meteocons (animated, MIT; @meteocons/lottie 0.1.0) for HA's weather conditions, with the
 *  night versions after dark. [night] null = from the sun right now. */
fun meteocon(condition: String, night: Boolean? = null): String {
    val n = night ?: (Repo.state("sun.sun")?.state == "below_horizon")
    return when (condition) {
        "sunny" -> if (n) "clear-night" else "clear-day"; "clear-night" -> "clear-night"
        "partlycloudy" -> if (n) "partly-cloudy-night" else "partly-cloudy-day"
        "cloudy" -> if (n) "overcast-night" else "overcast"
        "fog" -> if (n) "fog-night" else "fog"
        "rainy" -> if (n) "overcast-night-rain" else "rain"
        "pouring" -> if (n) "extreme-night-rain" else "extreme-rain"
        "snowy" -> if (n) "overcast-night-snow" else "snow"
        "snowy-rainy" -> if (n) "overcast-night-sleet" else "sleet"
        "hail" -> "hail"
        "lightning" -> if (n) "thunderstorms-night" else "thunderstorms"
        "lightning-rainy" -> if (n) "thunderstorms-night-rain" else "thunderstorms-rain"
        "windy", "windy-variant" -> "wind"; else -> if (n) "overcast-night" else "cloudy"
    }
}

@Composable
fun WeatherIcon(condition: String, size: Dp, color: Color, animate: Boolean = true, modifier: Modifier = Modifier, night: Boolean? = null) {
    val comp by com.airbnb.lottie.compose.rememberLottieComposition(
        com.airbnb.lottie.compose.LottieCompositionSpec.Asset("meteocons/${meteocon(condition, night)}.json"))
    // The frames are stepped by hand below, so the device's animator scale never reaches them:
    // with its animations off (ReduceMotion) the icon rests on one frame, as the small ones do.
    if (animate && !ReduceMotion.on) {
        // 20 fps, not 60: the Meteocons move slowly, and per-frame Lottie drawing was most
        // of the home screen's garbage (a GC every second on the Streamer, 2026-10-27)
        // It holds still while the remote is in use: each of its frames redraws the whole
        // screen, and at 20 fps those frames kept the Streamer's GPU busy, so a highlight move
        // waited behind them (2026-11-26).
        var p by remember { mutableFloatStateOf(0f) }
        LaunchedEffect(comp) {
            val c = comp ?: return@LaunchedEffect
            val ms = c.duration.toLong().coerceAtLeast(1000)
            // Two loops, then it rests on its first frame (a loop ends where it began, so nothing
            // jumps): an icon looping for as long as the screen is open kept it drawing 20 frames
            // a second at rest (2026-11-27 tvcrawl, Weather: 33 frames in 1.5 s doing nothing).
            var t = 0L
            while (t < 2 * ms) {
                kotlinx.coroutines.delay(50)
                if (RemoteUse.active()) continue
                t += 50; p = (t % ms) / ms.toFloat()
            }
            p = 0f
        }
        com.airbnb.lottie.compose.LottieAnimation(comp, { p }, modifier.size(size))
    }
    else com.airbnb.lottie.compose.LottieAnimation(comp, { .5f }, modifier.size(size))
}

private fun DrawScope.cloud(c: Color, center: Offset, s: Float) {
    val base = c.copy(alpha = .92f)
    drawCircle(base, s * .14f, Offset(center.x - s * .16f, center.y + s * .04f))
    drawCircle(base, s * .2f, Offset(center.x, center.y - s * .04f))
    drawCircle(base, s * .15f, Offset(center.x + s * .17f, center.y + s * .03f))
    drawRoundRect(base, Offset(center.x - s * .3f, center.y + s * .02f), Size(s * .6f, s * .16f),
        androidx.compose.ui.geometry.CornerRadius(s * .08f))
}

private fun parseTime(s: String) = runCatching { OffsetDateTime.parse(s).atZoneSameInstant(ZoneId.systemDefault()) }.getOrNull()

/** The words an official weather alert's line is said in (WeatherAlerts.kt), in this TV's language. */
@Composable
fun weatherAlertWords(): WeatherAlerts.Words = WeatherAlerts.Words(
    severity = mapOf(
        "extreme" to stringResource(R.string.weather_alert_extreme),
        "severe" to stringResource(R.string.weather_alert_severe),
        "moderate" to stringResource(R.string.weather_alert_moderate),
        "minor" to stringResource(R.string.weather_alert_minor),
    ),
    until = stringResource(R.string.weather_alert_until),
    more = stringResource(R.string.weather_alert_more),
)

/** The full forecast: now, the next 12 hours, and the week. Back returns home. */
@Composable
fun WeatherScreen(look: Look) {
    val w by Repo.weather.collectAsState()
    // an official alert in effect (#240): one line under the conditions; none unless this TV shows them
    val bundle by Repo.bundle.collectAsState()
    val official = WeatherAlerts.line(bundle.weather_alerts, weatherAlertWords())
    // its full text, opened from the line with OK and closed with Back (#240)
    var reading by remember { mutableStateOf(false) }
    val ww = w
    val focus = remember { FocusRequester() }
    val alertFocus = remember { FocusRequester() }
    Box(Modifier.fillMaxSize()) {
        // its own dark backing: photo wallpapers made the thin text hard to read
        Column(Modifier.fillMaxSize().background(look.veil(.55f)).padding(horizontal = SAFE_X, vertical = SAFE_Y)
            .focusRequester(focus).focusable()) {
            if (ww?.temp == null) {
                T(stringResource(R.string.weather_unavailable), 28, look.text)
                // an official alert comes from the server, not the forecast: it is said all the same
                if (official != null) {
                    Spacer(Modifier.height(18.dp))
                    WeatherAlertLine(official, bundle.weather_alerts, look, Modifier.focusRequester(alertFocus)) { reading = true }
                }
                return@Column
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                WeatherIcon(ww.condition, 140.dp, look.text)
                Spacer(Modifier.width(28.dp))
                Column {
                    F("${ww.temp.toInt()}°", 104, look.text)
                    T(Weathers.label(ww.condition), 30, look.sub)
                }
                Spacer(Modifier.weight(1f))
                Column(horizontalAlignment = Alignment.End) {
                    ww.today?.let { d -> if (d.high != null && d.low != null) T(stringResource(R.string.weather_high_low, d.high.toInt().toString(), d.low.toInt().toString()), 26, look.text) }
                    ww.feelsLike?.let { T(stringResource(R.string.weather_feels_like, it.toInt().toString()), 22, look.sub) }
                    ww.humidity?.let { T(stringResource(R.string.weather_humidity, it.toInt().toString()), 22, look.sub) }
                    ww.wind?.let { T(stringResource(R.string.weather_wind, it.toInt().toString(), ww.windUnit), 22, look.sub) }
                }
            }
            if (official != null) {
                Spacer(Modifier.height(10.dp))
                WeatherAlertLine(official, bundle.weather_alerts, look, Modifier.focusRequester(alertFocus)) { reading = true }
            }
            Spacer(Modifier.height(if (official != null) 18.dp else 36.dp))
            if (ww.hoursAhead().isNotEmpty()) {
                T(stringResource(R.string.weather_next_hours), 20, look.sub, FontWeight.Medium)
                Spacer(Modifier.height(12.dp))
                Row(Modifier.fillMaxWidth().glass(look).padding(vertical = 18.dp), horizontalArrangement = Arrangement.SpaceEvenly) {
                    for (h in ww.hoursAhead().take(12)) Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        T(parseTime(h.time)?.let(Fmt::hour)?.lowercase() ?: "", 18, look.sub)
                        val hr = parseTime(h.time)?.hour ?: 12
                        WeatherIcon(h.condition, 44.dp, look.text, animate = false, modifier = Modifier.padding(vertical = 6.dp), night = hr < 7 || hr >= 19)
                        T("${h.high?.toInt() ?: "–"}°", 22, look.text)
                        T(if ((h.precip ?: 0) >= 10) "${h.precip}%" else " ", 16, look.rain)
                    }
                }
                Spacer(Modifier.height(28.dp))
            }
            if (ww.days.isNotEmpty()) {
                T(stringResource(R.string.weather_this_week), 20, look.sub, FontWeight.Medium)
                Spacer(Modifier.height(12.dp))
                val lo = ww.days.mapNotNull { it.low }.minOrNull() ?: 0.0
                val hi = ww.days.mapNotNull { it.high }.maxOrNull() ?: 1.0
                Column(Modifier.fillMaxWidth().glass(look).padding(28.dp, 14.dp)) {
                    ww.days.forEachIndexed { i, d ->
                        Row(Modifier.fillMaxWidth().padding(vertical = 5.dp), verticalAlignment = Alignment.CenterVertically) {
                            T(if (i == 0) stringResource(R.string.weather_today) else parseTime(d.time)?.let(Fmt::weekday) ?: "", 22, look.text,
                                modifier = Modifier.width(200.dp))
                            WeatherIcon(d.condition, 36.dp, look.text, animate = false, night = false)
                            T(if ((d.precip ?: 0) >= 10) "${d.precip}%" else "", 18, look.rain, modifier = Modifier.width(90.dp).padding(start = 16.dp))
                            T("${d.low?.toInt() ?: "–"}°", 22, look.sub, modifier = Modifier.width(70.dp))
                            // cold to warm the way the row reads, low beside the low and high beside the high
                            // (the row is mirrored on a right-to-left screen, a canvas draws by the pixel)
                            Canvas(Modifier.weight(1f).height(8.dp)) {
                                scale(if (layoutDirection == LayoutDirection.Rtl) -1f else 1f, 1f) {
                                    val span = (hi - lo).coerceAtLeast(1.0)
                                    val a = (((d.low ?: lo) - lo) / span).toFloat() * size.width
                                    val b = (((d.high ?: hi) - lo) / span).toFloat() * size.width
                                    drawLine(look.ink.copy(alpha = .12f), Offset(0f, size.height / 2), Offset(size.width, size.height / 2), size.height, StrokeCap.Round)
                                    drawLine(Brush.horizontalGradient(listOf(look.rain, look.attention), a, b),
                                        Offset(a, size.height / 2), Offset(b.coerceAtLeast(a + 1), size.height / 2), size.height, StrokeCap.Round)
                                }
                            }
                            T("${d.high?.toInt() ?: "–"}°", 22, look.text, modifier = Modifier.width(80.dp).padding(start = 16.dp))
                        }
                    }
                }
            }
        }
        if (reading) WeatherAlertReader(bundle.weather_alerts, look) { reading = false }
    }
    // the alert's line takes the highlight when it can be opened, so OK reads it at once
    LaunchedEffect(reading, official != null) {
        if (reading) return@LaunchedEffect
        if (official == null || runCatching { alertFocus.requestFocus() }.isFailure) runCatching { focus.requestFocus() }
    }
}
