package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import android.widget.Toast
import androidx.compose.animation.Crossfade
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.input.key.type
import androidx.compose.ui.input.key.key
import androidx.compose.ui.input.key.nativeKeyCode
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.foundation.focusable
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.tv.material3.*
import coil.compose.AsyncImage
import kotlinx.coroutines.delay
import java.time.Duration
import java.time.OffsetDateTime

private fun ha() = HubService.instance?.ha

/** Seconds left on an active HA timer, or null. */
fun timerLeft(s: EntityState?, now: Long): Long? {
    if (s?.state != "active") return null
    val ends = (s.attrs["finishes_at"] as? String)?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() } ?: return null
    return Duration.between(java.time.Instant.ofEpochMilli(now), ends.toInstant()).seconds.coerceAtLeast(0)
}

/** Seconds left on a sleep timer that ends at [endsMs] (epoch ms), or null when none is running. */
fun sleepLeft(endsMs: Long, now: Long): Long? = if (endsMs > now) (endsMs - now) / 1000 else null

fun mmss(sec: Long) = if (sec >= 3600) "${sec / 3600}h ${(sec % 3600) / 60}m" else "%d:%02d".format(sec / 60, sec % 60)

@Composable
fun rememberTick(ms: Long = 1000): Long {
    var t by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(ms) { while (true) { delay(ms); t = System.currentTimeMillis() } }
    return t
}

/** Small line icons for the one-press buttons, drawn in the theme color. */
@Composable
fun QuickIcon(kind: String, color: Color, size: Dp = 24.dp) {
    Canvas(Modifier.size(size)) {
        val s = this.size.minDimension
        val st = Stroke(s * .09f, cap = StrokeCap.Round)
        when (kind) {
            "moon" -> { drawCircle(color, s * .34f, Offset(s * .48f, s * .5f), style = st)
                drawCircle(Color(0x00000000), 0f, Offset.Zero)
                drawArc(color, 300f, 180f, false, Offset(s * .3f, s * .12f), Size(s * .6f, s * .6f), style = st) }
            "bulb" -> { drawCircle(color, s * .26f, Offset(s / 2, s * .4f), style = st)
                drawLine(color, Offset(s * .4f, s * .78f), Offset(s * .6f, s * .78f), st.width, StrokeCap.Round)
                drawLine(color, Offset(s * .42f, s * .9f), Offset(s * .58f, s * .9f), st.width, StrokeCap.Round) }
            "timer" -> { drawCircle(color, s * .36f, Offset(s / 2, s * .55f), style = st)
                drawLine(color, Offset(s / 2, s * .55f), Offset(s / 2, s * .35f), st.width, StrokeCap.Round)
                drawLine(color, Offset(s * .4f, s * .08f), Offset(s * .6f, s * .08f), st.width, StrokeCap.Round) }
            "paw" -> { drawCircle(color, s * .18f, Offset(s / 2, s * .66f))
                for ((x, y) in listOf(.22f to .4f, .4f to .24f, .6f to .24f, .78f to .4f)) drawCircle(color, s * .09f, Offset(s * x, s * y)) }
            "lock" -> { drawRoundRect(color, Offset(s * .2f, s * .45f), Size(s * .6f, s * .45f), CornerRadius(s * .08f), style = st)
                drawArc(color, 180f, 180f, false, Offset(s * .32f, s * .14f), Size(s * .36f, s * .6f), style = st) }
            "film" -> { drawRoundRect(color, Offset(s * .12f, s * .22f), Size(s * .76f, s * .56f), CornerRadius(s * .08f), style = st)
                drawPath(Path().apply { moveTo(s * .44f, s * .38f); lineTo(s * .62f, s * .5f); lineTo(s * .44f, s * .62f); close() }, color) }
            "music" -> { drawCircle(color, s * .12f, Offset(s * .3f, s * .76f)); drawCircle(color, s * .12f, Offset(s * .72f, s * .66f))
                drawLine(color, Offset(s * .4f, s * .74f), Offset(s * .4f, s * .2f), st.width, StrokeCap.Round)
                drawLine(color, Offset(s * .82f, s * .64f), Offset(s * .82f, s * .12f), st.width, StrokeCap.Round)
                drawLine(color, Offset(s * .4f, s * .2f), Offset(s * .82f, s * .12f), st.width, StrokeCap.Round) }
            "game" -> { drawRoundRect(color, Offset(s * .1f, s * .3f), Size(s * .8f, s * .42f), CornerRadius(s * .2f), style = st)
                drawLine(color, Offset(s * .3f, s * .42f), Offset(s * .3f, s * .6f), st.width, StrokeCap.Round)
                drawLine(color, Offset(s * .21f, s * .51f), Offset(s * .39f, s * .51f), st.width, StrokeCap.Round)
                drawCircle(color, s * .05f, Offset(s * .68f, s * .5f)) }
            "garage" -> { drawPath(Path().apply { moveTo(s * .1f, s * .4f); lineTo(s * .5f, s * .12f); lineTo(s * .9f, s * .4f) }, color, style = st)
                for (y in listOf(.52f, .66f, .8f)) drawLine(color, Offset(s * .25f, s * y), Offset(s * .75f, s * y), st.width, StrokeCap.Round) }
            else -> drawCircle(color, s * .2f, Offset(s / 2, s / 2))
        }
    }
}

/**
 * The room's one-press buttons. Some change while something is pending: the bedtime
 * countdown (started on any TV) and the lights-off timer show time left and cancel.
 */
@OptIn(androidx.compose.ui.ExperimentalComposeUiApi::class)
@Composable
fun QuickActions(cfg: TvConfig, look: Look, states: Map<String, EntityState>, modifier: Modifier = Modifier, openMusic: () -> Unit = {}) {
    if (cfg.quick_actions.isEmpty()) return
    val ctx = LocalContext.current
    // Seconds only while one of the row's countdowns is running: an every-second tick on an idle
    // Home recomposed the row (and redrew the screen) once a second for nothing (2026-11-27 atrace)
    val room = Prefs.room
    val roomTimer = cfg.entities.roomTimer(room).orEmpty()
    val counting = listOf(cfg.entities.bedtime.timer, cfg.entities.bedtime.lights_off_timer, roomTimer)
        .any { it.isNotBlank() && states[it]?.state == "active" }
    val now = rememberTick(if (counting) 1_000 else 30_000)
    var confirm by remember { mutableStateOf<String?>(null) }
    var done by remember { mutableStateOf<String?>(null) }
    // what a press just did, said on the button ("Lights off"): the room's lights are not on screen
    var doneText by remember { mutableStateOf<String?>(null) }
    var lightsOpen by remember { mutableStateOf(false) }
    var longAt by remember { mutableLongStateOf(0L) }
    LaunchedEffect(confirm) { if (confirm != null) { delay(4000); confirm = null } }
    LaunchedEffect(done) { if (done != null) { delay(2500); done = null; doneText = null } }
    if (lightsOpen) LightsMenu(look, states) { lightsOpen = false }
    // Right off the last button goes on to the right column (the only way across from this side);
    // Left off the first stays put
    // coming back up from the tabs lands on the button you left (RowMemory), else the first.
    // Up stays: above are the clock and read-only cards; the geometry went up and across to the
    // thermostat chip in the right column, and Down from there to a Plex tab (office crawl, 2026-11-28)
    val rowState = androidx.compose.foundation.lazy.rememberLazyListState()
    val mem = remember(rowState) { RowMemory(rowState) }
    // Down goes to the tab row's active tab, as Up from the posters does: from a button far right
    // the geometry skipped the tabs for a poster, and Up from it then landed on a tab (living
    // room crawl, 2026-11-28)
    androidx.compose.foundation.lazy.LazyRow(modifier.rowEdges(right = false, up = { androidx.compose.ui.focus.FocusRequester.Cancel },
        down = { HomeFocus.tabTarget() }, enter = { mem.enter() }), state = rowState,
        horizontalArrangement = Arrangement.spacedBy(12.dp), contentPadding = PaddingValues(vertical = 8.dp, horizontal = 4.dp)) {
        // the demo house's way out, on Home where a reviewer looks first (Demo.kt)
        val actions = if (Demo.labelled) cfg.quick_actions + QuickAction("Leave demo", Demo.LEAVE_ACTION, "") else cfg.quick_actions
        val shown = actions.filter { buttonVisible(it.action, states, now, cfg.entities, Repo.bundle.value.access) || done == it.action }
        // keyed by action and place: a remembered key never names a different button
        items(shown.size, key = { "${shown[it].action}#$it" }) { i ->
            val qa = shown[i]
            val bedLeft = timerLeft(states[cfg.entities.bedtime.timer], now)
            val lightsLeft = timerLeft(states[cfg.entities.bedtime.lights_off_timer], now)
            val tLeft = timerLeft(states[roomTimer], now)
            val (label, action, active) = when {
                qa.action == "bedtime" && bedLeft != null -> Triple("Bedtime in ${mmss(bedLeft)}  ·  Cancel", "bedtime_cancel", true)
                qa.action == "bedroom_lights_off_30" && lightsLeft != null -> Triple("Lights off in ${mmss(lightsLeft)}  ·  Cancel", "lights_off_cancel", true)
                qa.action == "timer_10" && tLeft != null -> Triple("Timer ${mmss(tLeft)}", "timer_10", true)
                confirm == qa.action -> Triple("Press again: ${qa.label.lowercase()}", qa.action, true)
                done == qa.action -> Triple("✓  ${doneText ?: qa.label}", qa.action, false)
                qa.action == "dogs_fed" -> Triple("Feed ${cfg.entities.pet_names.ifBlank { "the pets" }}", qa.action, true)
                else -> Triple(qa.label, qa.action, false)
            }
            // the Lights button glows warm while any of the room's lights are on
            val lit = qa.action == "lights_toggle" && roomLights().any { states[it]?.state == "on" }
            val bg by androidx.compose.animation.animateColorAsState(when {
                active -> look.accent.copy(alpha = .28f); lit -> look.lampGlow.copy(alpha = .22f); else -> look.shade(.30f)
            }, tween(600), label = "chip")
            Surface(onClick = {
                // the TV Surface still sends a click when a long press ends: ignore it
                if (System.currentTimeMillis() - longAt < 1500) return@Surface
                if (action == Demo.LEAVE_ACTION) { Demo.leave(ctx); return@Surface }
                // Goodnight that runs at once here (config.goodnight_now; elsewhere it counts down): confirm first.
                if (action == "bedtime" && cfg.goodnight_now && confirm != "bedtime") { confirm = "bedtime"; return@Surface }
                // Lights: a menu of this room's lights, not a blind toggle (2026-10-27: the room
                // group only switched one strip, so a press looked like it did nothing)
                if (action == "lights_toggle" && roomLights().isNotEmpty()) {
                    doneText = if (lightsShortPress(states)) "Lights on" else "Lights off"; done = qa.action; return@Surface
                }
                // Music: resume this room's speaker if it has something queued, else open the music screen
                if (action == "music_resume" && states[cfg.music_player]?.attrs?.get("media_title") == null) { openMusic(); return@Surface }
                confirm = null
                TvActions.run("button", mapOf("action" to action))
                done = qa.action
                if (action == "bedtime" && !cfg.goodnight_now)
                    Toast.makeText(ctx, "Goodnight in 2 minutes. Press again to cancel.", Toast.LENGTH_LONG).show()
            },
                modifier = Modifier.homeFocus("qa:${qa.action}").onFocusChanged { if (it.isFocused) mem.saw("${qa.action}#$i", "qa:${qa.action}") },
                onLongClick = {
                    if (qa.action == "lights_toggle" && roomLights().isNotEmpty()) { longAt = System.currentTimeMillis(); lightsOpen = true }
                    if (qa.action == "music_resume") { longAt = System.currentTimeMillis(); openMusic() }
                },
                shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
                colors = ClickableSurfaceDefaults.colors(
                    containerColor = bg,
                    // highlighted, the Lights button is lamp-colored while the room's lights are on (#88:
                    // the glow alone sat under the highlight, so a press seemed to do nothing)
                    focusedContainerColor = if (lit) look.lamp else look.text.copy(alpha = .9f), contentColor = look.text, focusedContentColor = look.onInk),
                border = ClickableSurfaceDefaults.border(border = Border(BorderStroke(1.dp, look.text.copy(alpha = .10f)))),
                scale = ClickableSurfaceDefaults.scale(focusedScale = 1.06f, pressedScale = 1.06f * PRESSED)) {
                Row(Modifier.padding(18.dp, 10.dp), verticalAlignment = Alignment.CenterVertically) {
                    val ink = LocalContentColor.current
                    QuickIcon(qa.icon, if (lit && ink != look.onInk) look.lamp else ink, 22.dp)
                    Spacer(Modifier.width(10.dp))
                    Text(label, fontFamily = LocalLook.current.font, fontWeight = FontWeight.Medium,
                        fontSize = androidx.compose.ui.unit.TextUnit(18f, androidx.compose.ui.unit.TextUnitType.Sp))
                }
            }
        }
    }
}

private class KeptPlayer { var p: EntityState? = null; var at = 0L }

/** Music Assistant, whatever is playing in the house: art, controls, and "play it here". */
@Composable
fun NowPlaying(cfg: TvConfig, look: Look, states: Map<String, EntityState>, onExpand: () -> Unit = {}) {
    // Between two songs the speakers report no title (or regroup) for a moment: the card is kept
    // through that gap. It used to vanish and come back, taking the highlight off its buttons
    // (it landed on the thermostat chip, office TV 2026-11-27).
    val seen = musicLeader(cfg, states)?.takeIf { it.attrs["media_title"] is String }
    val kept = remember { KeptPlayer() }       // not state: remembering it must not recompose
    val nowMs = System.currentTimeMillis()
    if (seen != null) { kept.p = seen; kept.at = nowMs }
    val p = seen ?: kept.p?.takeIf { nowMs - kept.at < 15_000 } ?: return
    val title = p.attrs["media_title"] as? String ?: return
    // paused for more than 30 min (e.g. left overnight): not "now playing" any more
    val now = rememberTick(60_000) / 1000.0
    if (p.state != "playing" && p.changed > 0 && now - p.changed > 1800) return
    val artist = p.attrs["media_artist"] as? String ?: ""
    val pic = p.attrs["entity_picture"] as? String
    val playing = p.state == "playing"
    fun svc(s: String, extra: Map<String, Any?> = emptyMap()) = ha()?.callService(s, mapOf("entity_id" to p.id) + extra)
    val session by MusicMode.session.collectAsState()
    val s = session?.takeIf { it.active }
    val rooms = MusicModeLogic.cardRooms(s, groupOf(p).mapNotNull { states[it]?.name?.removeSuffix(" Speaker") })
    Column(Modifier.width(500.dp).glass(look).padding(20.dp, 16.dp)) {
        // following somebody says so wherever the session is named (the walls' dock chip)
        val followed = s?.follow?.takeIf { it.on }?.person?.name?.takeIf { it.isNotBlank() }
        CardTitle(if (followed != null) stringResource(R.string.room_now_following, followed, rooms.joinToString(" + "))
            else stringResource(R.string.room_now_playing, rooms.joinToString(" + ")), look)
        // the song itself: OK opens the full music screen
        Surface(onClick = onExpand, modifier = Modifier.fillMaxWidth().homeFocus("np"),
            shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
            colors = ClickableSurfaceDefaults.colors(containerColor = Color.Transparent, focusedContainerColor = look.ink.copy(alpha = .18f)),
            border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
            scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
        Row(Modifier.padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(72.dp).clip(RoundedCornerShape(10.dp)).background(look.surface)) {
                if (pic != null) AsyncImage(if (pic.startsWith("http")) pic else Prefs.haUrl + pic, null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            }
            Spacer(Modifier.width(14.dp))
            Column(Modifier.weight(1f)) {
                T(title, 20, look.text, FontWeight.Medium)
                if (artist.isNotEmpty()) T(artist, 16, look.sub)
            }
        }
        }
        // a guest's TV (#106): the song, without the controls it may not use
        if (!Repo.bundle.collectAsState().value.access.full) return@Column
        Spacer(Modifier.height(12.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            MiniButton("⏮", look) { svc("media_player.media_previous_track") }
            MiniButton(if (playing) "⏸" else "▶", look) { svc("media_player.media_play_pause") }
            MiniButton("⏭", look) { svc("media_player.media_next_track") }
            MiniButton("−", look) { svc("media_player.volume_down") }
            MiniButton("+", look) { svc("media_player.volume_up") }
        }
        // where it plays: a row of its own, so the longer words fit the card (FIT-1)
        Row(Modifier.padding(top = 10.dp), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            val here = cfg.music_player
            val mine = s?.let { MusicModeLogic.myRoom(it, MusicMode.tvId()) }
            if (s != null && mine != null) {
                // music mode is on: this room in or out of its session, as on the music mode screen
                if (mine.available) MiniButton(stringResource(if (mine.inSession) R.string.room_stop_here else R.string.room_play_here_too), look) { MusicMode.toggleRoom(mine) }
            } else if (here.isNotEmpty() && here != p.id) {
                // the words say what happens (UI-STANDARDS CMP-5): the music moves to this room, or
                // it carries on there and this room joins
                MiniButton(stringResource(R.string.room_move_music), look) {
                    TvActions.run("music_here", mapOf("source" to p.id, "target" to here))
                }
                if (here in groupOf(p)) MiniButton(stringResource(R.string.room_stop_here), look) { unjoin(here) } else MiniButton(stringResource(R.string.room_play_here_too), look, onLongClick = onExpand) { joinHere(p, here) }
            } else if (here.isNotEmpty() && here == p.id && groupOf(p).size > 1) {
                // this room is the one playing, grouped with others: let it drop out
                MiniButton(stringResource(R.string.room_stop_here), look) { unjoin(here) }
            }
        }
    }
}

fun isTvAudio(p: EntityState) = (p.attrs["media_title"] as? String)?.trim()?.lowercase() in setOf("tv audio", "tv", "line-in", "line in") ||
    (p.attrs["source"] as? String)?.lowercase()?.let { it == "tv" || it.contains("hdmi") } == true

@Composable
fun MiniButton(label: String, look: Look, onLongClick: (() -> Unit)? = null, onClick: () -> Unit) {
    Surface(onClick = onClick, onLongClick = onLongClick, modifier = Modifier.spokenButton(spoken(label)), shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
        colors = ClickableSurfaceDefaults.colors(containerColor = look.ink.copy(alpha = .10f), focusedContainerColor = look.text.copy(alpha = .9f),
            contentColor = look.text, focusedContentColor = look.onInk),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.1f, pressedScale = 1.1f * PRESSED)) {
        Text(label, Modifier.padding(horizontal = if (label.length > 2) 14.dp else 12.dp, vertical = 6.dp), fontFamily = LocalLook.current.font, maxLines = 1, softWrap = false,
            fontSize = androidx.compose.ui.unit.TextUnit(17f, androidx.compose.ui.unit.TextUnitType.Sp))
    }
}

/** Thermostat at a glance; select it for warmer / cooler / on-off. */
@Composable
fun ClimateChip(cfg: TvConfig, look: Look, states: Map<String, EntityState>) {
    val c = states[cfg.climate_entity] ?: return
    if (c.state == "unavailable") return
    var open by remember { mutableStateOf(false) }
    val cur = (c.attrs["current_temperature"] as? Number)?.toDouble()
    val set = (c.attrs["temperature"] as? Number)?.toDouble()
    // numbers glide to a new value instead of jumping
    val curA by androidx.compose.animation.core.animateFloatAsState((cur ?: 0.0).toFloat(), tween(900), label = "cur")
    val setA by androidx.compose.animation.core.animateFloatAsState((set ?: 0.0).toFloat(), tween(900), label = "set")
    val action = (c.attrs["hvac_action"] as? String)?.replace('_', ' ') ?: c.state
    val name = c.name.replace(" Thermostat", "")
    // a Kid or Guest TV that may not change the heating (#66): the reading, not a menu
    val may = Repo.bundle.collectAsState().value.access.maySwitch(c.id)
    Surface(onClick = { open = true }, enabled = may, modifier = Modifier.homeFocus("climate"), shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
        colors = ClickableSurfaceDefaults.colors(containerColor = look.glassFill, focusedContainerColor = look.text.copy(alpha = .9f),
            contentColor = look.sub, focusedContentColor = look.onInk),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.06f, pressedScale = 1.06f * PRESSED)) {
        Text(buildString {
            append(name); if (cur != null) append("  ${Math.round(curA)}°")
            if (c.state != "off" && set != null) append(" → ${Math.round(setA)}°")
            append("  ·  $action")
        }, Modifier.padding(14.dp, 6.dp), fontFamily = LocalLook.current.font, fontSize = androidx.compose.ui.unit.TextUnit(16f, androidx.compose.ui.unit.TextUnitType.Sp))
    }
    if (open && may) {
        val modes = (c.attrs["hvac_modes"] as? List<*>)?.map { it.toString() }.orEmpty()
        val items = buildList {
            if (set != null && c.state != "off") {
                add(MenuItem(stringResource(R.string.climate_warmer, (set.toInt() + 1).toString())) { ha()?.callService("climate.set_temperature", mapOf("entity_id" to c.id, "temperature" to set + 1)) })
                add(MenuItem(stringResource(R.string.climate_cooler, (set.toInt() - 1).toString())) { ha()?.callService("climate.set_temperature", mapOf("entity_id" to c.id, "temperature" to set - 1)) })
            }
            // Heat/cool (Ecobee's Auto): no single set point, a range; both ends move together
            // and Home Assistant takes them in one call.
            val low = (c.attrs["target_temp_low"] as? Number)?.toDouble()
            val high = (c.attrs["target_temp_high"] as? Number)?.toDouble()
            if (set == null && low != null && high != null && c.state != "off") {
                add(MenuItem(stringResource(R.string.climate_warmer_range, (low.toInt() + 1).toString(), (high.toInt() + 1).toString())) { ha()?.callService("climate.set_temperature", mapOf("entity_id" to c.id, "target_temp_low" to low + 1, "target_temp_high" to high + 1)) })
                add(MenuItem(stringResource(R.string.climate_cooler_range, (low.toInt() - 1).toString(), (high.toInt() - 1).toString())) { ha()?.callService("climate.set_temperature", mapOf("entity_id" to c.id, "target_temp_low" to low - 1, "target_temp_high" to high - 1)) })
            }
            if (c.state != "off" && "off" in modes) add(MenuItem(stringResource(R.string.climate_turn_off)) { ha()?.callService("climate.set_hvac_mode", mapOf("entity_id" to c.id, "hvac_mode" to "off")) })
            if (c.state == "off") modes.filter { it != "off" }.forEach { m ->
                add(MenuItem(stringResource(R.string.climate_turn_on, m.replace('_', ' '))) { ha()?.callService("climate.set_hvac_mode", mapOf("entity_id" to c.id, "hvac_mode" to m)) })
            }
        }
        TileMenu("$name  ${cur?.toInt() ?: "–"}°", look, items) { open = false }
    }
}


/** The room's lights with live state; stays open so several can be switched. Back closes. */
@Composable
fun LightsMenu(look: Look, states: Map<String, EntityState>, onDismiss: () -> Unit) {
    val ids = roomLights()
    val lights = ids.mapNotNull { states[it] }
    val anyOn = lights.any { it.state == "on" }
    val first = remember { androidx.compose.ui.focus.FocusRequester() }
    androidx.compose.ui.window.Dialog(onDismissRequest = onDismiss) { DesignCanvas {
        Column(Modifier.width(520.dp).clip(RoundedCornerShape(look.r(20))).background(look.sheet(Color(0xF2141820))).padding(24.dp)) {
            T(stringResource(R.string.lights_title, Prefs.room.replace('_', ' ').replaceFirstChar { it.uppercase() }), 26, look.text, FontWeight.Medium,
                Modifier.padding(bottom = 12.dp))
            LightRow(stringResource(if (anyOn) R.string.lights_all_off else R.string.lights_all_on), "", look, Modifier.focusRequester(first)) {
                ha()?.callService(if (anyOn) "light.turn_off" else "light.turn_on", mapOf("entity_id" to ids))
            }
            Spacer(Modifier.height(6.dp))
            for (l in lights) {
                val on = l.state == "on"
                val pct = (l.attrs["brightness"] as? Number)?.let { (it.toDouble() / 2.55).toInt() }
                val dims = on && l.attrs.containsKey("brightness")
                LightRow(l.name, when { l.state == "unavailable" -> stringResource(R.string.light_unavailable); dims || (on && pct == null) -> stringResource(R.string.light_on); on -> stringResource(R.string.light_on_percent, pct.toString()); else -> stringResource(R.string.light_off) }, look,
                    highlight = on) { ha()?.callService("light.toggle", mapOf("entity_id" to l.id)) }
                if (dims) BrightnessSlider(l, pct ?: 50, look)
            }
            T(stringResource(R.string.hint_back_close), 14, look.sub, modifier = Modifier.padding(top = 12.dp))
        }
    } }
    LaunchedEffect(Unit) { runCatching { first.requestFocus() } }
}

@Composable
private fun LightRow(label: String, value: String, look: Look, modifier: Modifier = Modifier, highlight: Boolean = false, onClick: () -> Unit) {
    Surface(onClick = onClick, modifier = modifier.fillMaxWidth().padding(vertical = 3.dp).spokenChoice(label, value),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
        colors = ClickableSurfaceDefaults.colors(containerColor = Color.Transparent, focusedContainerColor = look.ink.copy(alpha = .14f)),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
        Row(Modifier.padding(16.dp, 12.dp), verticalAlignment = Alignment.CenterVertically) {
            if (value.isNotEmpty()) {
                Box(Modifier.size(10.dp).clip(RoundedCornerShape(50)).background(if (highlight) look.lamp else look.ink.copy(alpha = .25f)))
                Spacer(Modifier.width(14.dp))
            }
            T(label, 22, look.text, modifier = Modifier.weight(1f))
            if (value.isNotEmpty()) T(value, 18, look.sub)
        }
    }
}


/**
 * Lights button, short press: anything on -> everything in the room fades off (3 s) and the
 * TV remembers what was on; all off -> those lights come back (HA restores each one's last
 * brightness/colour), or the room's main light if nothing is remembered. Long press = menu.
 */
/** Lights off when any are on, else the ones last on; true when it turned them on. */
fun lightsShortPress(states: Map<String, EntityState>): Boolean {
    val ids = roomLights()
    val on = ids.filter { states[it]?.state == "on" }
    val prefs = Repo.appContext.getSharedPreferences("lights", android.content.Context.MODE_PRIVATE)
    // the demo house remembers under its own key, never over a real room's
    val key = "last_on_" + (if (Demo.active) "demo_" else "") + Prefs.room
    if (on.isNotEmpty()) {
        prefs.edit().putString(key, on.joinToString(",")).apply()
        ha()?.callService("light.turn_off", mapOf("entity_id" to ids, "transition" to 3))
        return false
    } else {
        val last = prefs.getString(key, "").orEmpty().split(',').filter { it in ids }
        ha()?.callService("light.turn_on", mapOf("entity_id" to last.ifEmpty { ids.take(1) }, "transition" to 1))
        return true
    }
}


/**
 * Brightness for one light: OK on it to adjust (◀ ▶ lit), then Left / Right in 10% steps, sent once
 * you stop pressing; OK, Back, Up or Down finish. The arrows alone never change a light (DPAD-9:
 * moving through the menu with Left / Right used to dim the lamp it passed, 2026-11-27).
 */
@Composable
private fun BrightnessSlider(l: EntityState, actual: Int, look: Look) {
    var value by remember(l.id) { mutableIntStateOf(actual) }
    var pending by remember { mutableStateOf(false) }
    var focused by remember { mutableStateOf(false) }
    var adjusting by remember { mutableStateOf(false) }
    LaunchedEffect(actual) { if (!pending) value = actual }          // follow HA unless we're mid-change
    // The bar fills from the start side (the right, on a right-to-left screen): the arrow toward
    // its far end brightens, so Left does on a mirrored screen.
    val rtl = isRtl()
    val (startArrow, endArrow) = Rtl.arrows(rtl)
    LaunchedEffect(value, pending) {
        if (!pending) return@LaunchedEffect
        delay(400)
        ha()?.callService("light.turn_on", mapOf("entity_id" to l.id, "brightness_pct" to value, "transition" to 0.5))
        delay(1500); pending = false
    }
    Row(Modifier.fillMaxWidth().padding(start = 40.dp, end = 16.dp, bottom = 6.dp)
        .clip(RoundedCornerShape(10.dp)).background(if (focused) look.ink.copy(alpha = .12f) else Color.Transparent)
        .onFocusChanged { focused = it.isFocused; if (!it.isFocused) adjusting = false }
        .onPreviewKeyEvent { e ->
            val down = e.type == androidx.compose.ui.input.key.KeyEventType.KeyDown
            when (e.key) {
                androidx.compose.ui.input.key.Key.DirectionCenter, androidx.compose.ui.input.key.Key.Enter,
                androidx.compose.ui.input.key.Key.NumPadEnter -> { if (!down) adjusting = !adjusting; true }
                androidx.compose.ui.input.key.Key.DirectionLeft, androidx.compose.ui.input.key.Key.DirectionRight -> {
                    if (adjusting && down) { value = (value + 10 * Rtl.readingStep(e.key.nativeKeyCode, rtl)).coerceIn(1, 100); pending = true }
                    adjusting
                }
                androidx.compose.ui.input.key.Key.Back -> { val was = adjusting; if (was && !down) adjusting = false; was }
                androidx.compose.ui.input.key.Key.DirectionUp, androidx.compose.ui.input.key.Key.DirectionDown -> { adjusting = false; false }
                else -> false
            }
        }
        .spokenLevel(androidx.compose.ui.res.stringResource(R.string.a11y_brightness, l.name), value) { v -> value = v.coerceIn(1, 100); pending = true }
        .focusable().padding(12.dp, 8.dp), verticalAlignment = Alignment.CenterVertically) {
        T(if (adjusting) startArrow else "", 14, look.accentText, modifier = Modifier.width(18.dp))
        Box(Modifier.weight(1f).height(8.dp).clip(RoundedCornerShape(50)).background(look.ink.copy(alpha = .15f))) {
            Box(Modifier.fillMaxHeight().fillMaxWidth(value / 100f).clip(RoundedCornerShape(50))
                .background(if (focused) look.lamp else look.lamp.copy(alpha = .6f)))
        }
        T(if (adjusting) endArrow else "", 14, look.accentText, modifier = Modifier.width(26.dp).padding(start = 8.dp))
        T("$value%", 16, if (focused) look.text else look.sub, modifier = Modifier.width(52.dp))
    }
}


/**
 * Buttons that only make sense sometimes: Lock up while the door is unlocked, Close garage
 * while it's open, and "Feed the pets" during a meal window until they've been fed
 * (breakfast 5:00-12:00, dinner 16:00-24:00; fed = entities.pets_fed since it began). A button
 * whose entity the house has not set (config.entities) does not show.
 */
fun buttonVisible(action: String, states: Map<String, EntityState>, now: Long, e: HouseEntities,
                  access: MusicAccess = MusicAccess()): Boolean = when (action) {
    // a Kid or Guest TV (#66): the doors are status only (the server leaves these off its config too)
    "lock_up" -> access.maySwitch(e.front_lock) && e.front_lock.isNotBlank() && states[e.front_lock]?.state.let { it == null || it != "locked" }
    "garage_close" -> access.maySwitch(e.garage_door) && e.garage_door.isNotBlank() && states[e.garage_door]?.state.let { it == null || it == "open" || it == "opening" }
    // evening buttons: from 7 PM to 3 AM, or while their countdown is running (so it can be canceled)
    "bedtime" -> eveningNow(now) || states[e.bedtime.timer]?.state == "active"
    "bedroom_lights_off_30" -> eveningNow(now) || states[e.bedtime.lights_off_timer]?.state == "active"
    "dogs_fed" -> e.pets_fed.isNotBlank() && run {
        val t = java.time.ZonedDateTime.ofInstant(java.time.Instant.ofEpochMilli(now), java.time.ZoneId.systemDefault())
        val start = when (t.hour) { in 5..11 -> t.withHour(5); in 16..23 -> t.withHour(16); else -> null }
            ?.withMinute(0)?.withSecond(0)?.toEpochSecond()
        val fed = (states[e.pets_fed]?.attrs?.get("timestamp") as? Number)?.toLong() ?: 0L
        start != null && fed < start
    }
    else -> true
}

private fun eveningNow(now: Long): Boolean =
    java.time.Instant.ofEpochMilli(now).atZone(java.time.ZoneId.systemDefault()).hour.let { it >= 19 || it < 3 }
