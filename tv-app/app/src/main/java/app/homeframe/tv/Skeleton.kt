package app.homeframe.tv

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp

/**
 * A placeholder that gently shimmers while something loads, instead of an empty gap.
 * The sweep is read in the draw phase only, so it costs no recomposition.
 */
@Composable
fun Skeleton(modifier: Modifier, radius: Int = 12) {
    val ink = LocalLook.current.ink
    // The device's animations off (ReduceMotion): the plain placeholder, no sweep
    if (ReduceMotion.on) { Box(modifier.clip(RoundedCornerShape(radius.dp)).drawBehind { drawRect(ink.copy(alpha = .06f)) }); return }
    val inf = rememberInfiniteTransition(label = "skeleton")
    val x by inf.animateFloat(-1f, 2f, infiniteRepeatable(tween(1500, easing = LinearEasing), RepeatMode.Restart), label = "x")
    Box(modifier.clip(RoundedCornerShape(radius.dp)).drawBehind {
        drawRect(ink.copy(alpha = .06f))
        val w = size.width
        drawRect(Brush.linearGradient(listOf(Color.Transparent, ink.copy(alpha = .09f), Color.Transparent),
            start = Offset(w * x - w * .6f, 0f), end = Offset(w * x + w * .6f, size.height)))
    })
}

/** A row of poster-shaped placeholders (search results, a list that's still loading). */
@Composable
fun PosterSkeletons(count: Int = 7, width: Int = 130) {
    Row(horizontalArrangement = Arrangement.spacedBy(16.dp), modifier = Modifier.padding(6.dp)) {
        repeat(count) { Skeleton(Modifier.width(width.dp).height((width * 1.5f).dp), 10) }
    }
}
