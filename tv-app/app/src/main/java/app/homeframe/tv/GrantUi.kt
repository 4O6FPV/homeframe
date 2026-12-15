package app.homeframe.tv

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import java.time.Instant

/*
 * How long a temporary grant to this TV lasts (#150, GrantLogic.kt): a calm chip per grant on
 * the home screen, "TV and music · 42 min left", and the same words under a quick control a
 * grant added. Not focusable: it is information, not a button. Counted on the TV's own clock
 * (rememberNow ticks every few seconds), so it goes at the grant's end without the server.
 */

/** What a grant gives, in the TV's words. */
@Composable
fun grantWhat(grant: AccessGrant): String = when (grant.capability) {
    "things" -> GrantLogic.thingNames(grant).joinToString(", ").ifBlank { stringResource(R.string.grant_what_other) }
    "lights" -> stringResource(R.string.grant_what_lights)
    "switches" -> stringResource(R.string.grant_what_switches)
    "fans" -> stringResource(R.string.grant_what_fans)
    "covers" -> stringResource(R.string.grant_what_covers)
    "climate" -> stringResource(R.string.grant_what_climate)
    "media" -> stringResource(R.string.grant_what_media)
    "lists" -> stringResource(R.string.grant_what_lists)
    "calendars" -> stringResource(R.string.grant_what_calendars)
    "vacuums" -> stringResource(R.string.grant_what_vacuums)
    "cameras" -> stringResource(R.string.grant_what_cameras)
    "music" -> stringResource(R.string.grant_what_music)
    else -> stringResource(R.string.grant_what_other)
}

/** "42 min left", or "until 9:00 PM" past two hours. */
@Composable
fun grantLeftWords(left: GrantLeft): String = left.minutes?.let { stringResource(R.string.grant_minutes_left, it) }
    ?: stringResource(R.string.grant_until, Fmt.time(Instant.ofEpochMilli(left.untilMs).atZone(java.time.ZoneId.systemDefault())))

/** The home screen's line of live grants; nothing at all while none lasts. */
@Composable
fun GrantChips(look: Look, modifier: Modifier = Modifier) {
    val granted = Repo.bundle.collectAsState().value.access.granted
    if (granted.isEmpty()) return
    val nowMs = rememberNow().toInstant().toEpochMilli()
    val live = GrantLogic.live(granted, nowMs).take(3)
    if (live.isEmpty()) return
    Row(modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        for (grant in live) {
            val left = GrantLogic.left(grant, nowMs) ?: continue
            Row(Modifier.glass(look, 50).padding(14.dp, 6.dp), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(8.dp).clip(RoundedCornerShape(50)).background(look.accent))
                Spacer(Modifier.width(8.dp))
                T(stringResource(R.string.grant_chip, grantWhat(grant), grantLeftWords(left)), 16, look.sub,
                    modifier = Modifier.widthIn(max = 420.dp))
            }
        }
    }
}

/** Under a quick control a grant added: how long it stays. Nothing for the TV's own controls. */
@Composable
fun GrantLeftLine(entityId: String, look: Look) {
    val granted = Repo.bundle.collectAsState().value.access.granted
    if (granted.isEmpty()) return
    val nowMs = rememberNow().toInstant().toEpochMilli()
    val grant = GrantLogic.forThing(granted, entityId, nowMs) ?: return
    val left = GrantLogic.left(grant, nowMs) ?: return
    T(grantLeftWords(left), 14, look.accentText)
}
