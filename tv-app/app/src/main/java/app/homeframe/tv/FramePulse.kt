package app.homeframe.tv

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay

/**
 * QA builds only (`assembleDirectQa`, BuildConfig.FRAME_PULSE): a 2-unit dot in a corner that changes
 * shade every 50 ms, too small and faint to see or to register in tools/uiqa's 96x54 frame diff.
 *
 * Why: `screenrecord` stamps a frame when its encoder hands it out, and the TV's encoder hands
 * a frame out only once later frames push it through. An app that draws nothing between presses
 * (as Homeframe now does) then records every change late, by up to the next press (2026-11-26:
 * a Back that drew in 30 ms recorded at 3.9 s). The pulse keeps frames flowing, like the photo
 * drift used to; it makes the measurements slightly pessimistic, never optimistic.
 */
@Composable
fun FramePulse(modifier: Modifier) {
    var on by remember { mutableStateOf(false) }
    LaunchedEffect(Unit) { while (true) { delay(50); on = !on } }
    Box(modifier.size(2.dp).background(Color.White.copy(alpha = if (on) .03f else .05f)))
}
