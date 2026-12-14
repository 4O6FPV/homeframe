package app.homeframe.tv

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.gestures.animateScrollBy
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.input.key.KeyEventType
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.input.key.type
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.tv.material3.Border
import androidx.tv.material3.ClickableSurfaceDefaults
import androidx.tv.material3.Surface
import kotlinx.coroutines.launch

/**
 * An official weather alert's line on the weather screen (#240), as a button: OK opens the
 * full text ([WeatherAlertReader]). Without any text to open it is the plain line it was.
 */
@Composable
fun WeatherAlertLine(line: String, alerts: List<WeatherAlert>, look: Look, modifier: Modifier = Modifier, onOpen: () -> Unit) {
    if (alerts.none(WeatherAlerts::hasText)) {
        T("⚠  $line", 22, look.attention, modifier = modifier)
        return
    }
    Surface(onClick = onOpen, modifier = modifier.spokenButton("$line. ${stringResource(R.string.weather_alert_read)}"),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(14.dp)),
        colors = ClickableSurfaceDefaults.colors(containerColor = look.attention.copy(alpha = .12f),
            focusedContainerColor = look.attention.copy(alpha = .24f), contentColor = look.attention,
            focusedContentColor = look.text),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.attention))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
        Row(Modifier.padding(18.dp, 10.dp), verticalAlignment = Alignment.CenterVertically) {
            T("⚠  $line", 22, look.attention)
            Spacer(Modifier.width(18.dp))
            T(stringResource(R.string.weather_alert_read), 18, look.sub)
        }
    }
}

/**
 * The full text of the alerts in effect, readable from the sofa: large type, one column no wider
 * than a comfortable line, the service's own words. Up and Down scroll, Left and Right go to the
 * next alert when there are more, Back closes ([onClose]).
 */
@Composable
fun WeatherAlertReader(alerts: List<WeatherAlert>, look: Look, onClose: () -> Unit) {
    val live = remember(alerts) { WeatherAlerts.inEffect(alerts) }
    if (live.isEmpty()) { LaunchedEffect(Unit) { onClose() }; return }
    var at by remember { mutableIntStateOf(0) }
    val i = at.coerceIn(0, live.size - 1)
    val a = live[i]
    val words = weatherAlertWords()
    val from = stringResource(R.string.weather_alert_from)
    val scroll = rememberScrollState()
    val scope = rememberCoroutineScope()
    val focus = remember { FocusRequester() }
    val rtl = LocalLayoutDirection.current == LayoutDirection.Rtl
    BackHandler { onClose() }
    LaunchedEffect(i) { scroll.scrollTo(0) }
    Box(Modifier.fillMaxSize().background(look.veil(1f))
        .focusRequester(focus).focusable()
        .onPreviewKeyEvent { e ->
            if (e.type != KeyEventType.KeyDown) return@onPreviewKeyEvent false
            val step = 260f
            when (e.key) {
                Key.DirectionDown -> { scope.launch { scroll.animateScrollBy(step) }; true }
                Key.DirectionUp -> { scope.launch { scroll.animateScrollBy(-step) }; true }
                // the next alert is the one the reading direction goes on to
                Key.DirectionRight, Key.DirectionLeft -> {
                    val forward = (e.key == Key.DirectionRight) != rtl
                    at = (i + if (forward) 1 else -1).mod(live.size); true
                }
                else -> false
            }
        }) {
        Column(Modifier.fillMaxHeight().widthIn(max = 1180.dp).align(Alignment.TopCenter)
            .padding(horizontal = SAFE_X, vertical = SAFE_Y)) {
            if (live.size > 1) T(stringResource(R.string.weather_alert_count, i + 1, live.size), 20, look.sub)
            Row(verticalAlignment = Alignment.CenterVertically) {
                val loud = a.severity in setOf("severe", "extreme")
                Box(Modifier.size(14.dp).clip(RoundedCornerShape(50)).background(if (loud) look.attention else look.sub))
                Spacer(Modifier.width(16.dp))
                Said(a.event.ifBlank { a.headline }, 40, look, FontWeight.SemiBold, maxLines = 2)
            }
            val about = WeatherAlerts.about(a, words, from)
            if (about.isNotBlank()) T(about, 22, look.attention, modifier = Modifier.padding(top = 6.dp), maxLines = 2)
            Spacer(Modifier.height(18.dp))
            Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(scroll)) {
                if (a.headline.isNotBlank() && a.headline != a.event) {
                    Said(a.headline, 26, look, FontWeight.Medium, maxLines = 4, modifier = Modifier.padding(bottom = 16.dp))
                }
                for (p in WeatherAlerts.paragraphs(a.description)) {
                    Said(p, 24, look, modifier = Modifier.padding(bottom = 14.dp))
                }
                val todo = WeatherAlerts.paragraphs(a.instruction)
                if (todo.isNotEmpty()) {
                    T(stringResource(R.string.weather_alert_what_to_do), 26, look.attention, FontWeight.SemiBold,
                        modifier = Modifier.padding(top = 8.dp, bottom = 10.dp))
                    for (p in todo) Said(p, 24, look, modifier = Modifier.padding(bottom = 14.dp))
                }
                if (!WeatherAlerts.hasText(a)) T(stringResource(R.string.weather_alert_no_text), 22, look.sub, maxLines = 3)
                Spacer(Modifier.height(40.dp))
            }
            Spacer(Modifier.height(12.dp))
            T(stringResource(if (live.size > 1) R.string.weather_alert_keys_more else R.string.weather_alert_keys), 18, look.sub)
        }
    }
    LaunchedEffect(Unit) { runCatching { focus.requestFocus() } }
}

/**
 * The weather service's own words, in the direction they are written whatever the TV's
 * language: an English alert on an Arabic TV reads left to right, its full stops at its end
 * ([WeatherAlerts.directed], and the paragraph's direction taken from its text).
 */
@Composable
private fun Said(text: String, size: Int, look: Look, weight: FontWeight = FontWeight.Normal,
                 modifier: Modifier = Modifier, maxLines: Int = Int.MAX_VALUE) =
    androidx.tv.material3.Text(WeatherAlerts.directed(text), modifier.fillMaxWidth(), maxLines = maxLines,
        overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis,
        style = androidx.compose.ui.text.TextStyle(fontFamily = LocalLook.current.font, fontSize = size.sp,
            fontWeight = weight, color = look.text, textDirection = androidx.compose.ui.text.style.TextDirection.Content))
