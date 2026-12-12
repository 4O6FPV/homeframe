package app.homeframe.tv

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * Homeframe's own icon set: one-colour marks drawn in the theme's text color, so a row of
 * apps reads as one family instead of nine competing logos. Apps not listed here fall back
 * to the adaptive-icon glyph, then to a monogram.
 */
object AppMarks {
    private val drawn: Map<String, DrawScope.(Color) -> Unit> = mapOf(
        "com.google.android.youtube.tv" to { c -> youtube(c) },
        "com.google.android.youtube.tvunplugged" to { c -> youtubeTv(c) },
        "com.google.android.youtube.tvmusic" to { c -> ytMusic(c) },
        "tv.twitch.android.app" to { c -> twitch(c) },
        "com.android.vending" to { c -> playTriangle(c) },
        "com.google.android.play.games" to { c -> playTriangle(c) },
        "com.android.tv.settings" to { c -> gear(c) },
        "com.google.android.apps.photos" to { c -> photo(c) },
        "com.google.android.apps.tv.photos" to { c -> photo(c) },
        "com.plexapp.android" to { c -> plex(c) },
        "com.silicondust.view" to { c -> antenna(c) },
        "com.spotify.tv.android" to { c -> spotify(c) },
        "cameras" to { c -> camera(c) },
        "all_apps" to { c -> grid(c) },
        "search" to { c -> magnifier(c) },
        "settings" to { c -> gear(c) },
        // the home screen's way into the calendar and lists pages (#241)
        "calendar" to { c -> calendar(c) },
        "lists" to { c -> checklist(c) },
    )
    private val words = mapOf(
        "com.apple.atve.androidtv.appletv" to "tv",
        "com.netflix.ninja" to "N",
        "com.disney.disneyplus" to "D+",
        "com.hulu.livingroomplus" to "hulu",
        "com.wbd.stream" to "max",
        "com.hbo.hbonow" to "max",
        "com.amazon.amazonvideo.livingroom" to "prime",
        "com.google.android.apps.tv.launcherx" to "G",
        "com.espn.score_center" to "ESPN",
        "com.fox.foxone" to "FOX",
        "com.tubitv" to "tubi",
        "com.peacocktv.peacockandroid" to "peacock",
        "com.cbs.ott" to "P+",
        "com.pbs.video" to "PBS",
    )

    fun has(pkg: String) = pkg in drawn || pkg in words

    @Composable
    fun Mark(pkg: String, color: Color, size: Dp, modifier: Modifier = Modifier, label: String? = null) {
        val d = drawn[pkg]
        if (d != null) { Canvas(modifier.size(size)) { d(color) }; return }
        // unknown apps: the first letter of the app's name (ESPN -> "E", not the package's "S")
        val w = words[pkg] ?: (label?.firstOrNull { it.isLetterOrDigit() } ?: pkg.substringAfterLast('.').first()).uppercase()
        Box(modifier.height(size).widthIn(min = size, max = size * 2.4f).wrapContentWidth(unbounded = true), contentAlignment = Alignment.Center) {
            val px = when (w.length) { 1 -> 44; 2 -> 38; 3 -> 34; else -> 30 } * size.value / 48f
            T(w, px.toInt(), color, FontWeight.Medium)
        }
    }

    private fun DrawScope.stroke(w: Float = size.minDimension * .075f) = Stroke(w, cap = StrokeCap.Round, join = StrokeJoin.Round)

    private fun DrawScope.youtube(c: Color) {
        val s = size.minDimension
        drawRoundRect(c, Offset(s * .06f, s * .2f), Size(s * .88f, s * .6f), CornerRadius(s * .16f), style = stroke())
        drawPath(Path().apply { moveTo(s * .42f, s * .36f); lineTo(s * .64f, s * .5f); lineTo(s * .42f, s * .64f); close() }, c)
    }

    private fun DrawScope.youtubeTv(c: Color) {
        val s = size.minDimension
        drawRoundRect(c, Offset(s * .06f, s * .16f), Size(s * .88f, s * .56f), CornerRadius(s * .14f), style = stroke())
        drawPath(Path().apply { moveTo(s * .42f, s * .3f); lineTo(s * .62f, s * .44f); lineTo(s * .42f, s * .58f); close() }, c)
        drawLine(c, Offset(s * .32f, s * .86f), Offset(s * .68f, s * .86f), s * .075f, StrokeCap.Round)
    }

    private fun DrawScope.ytMusic(c: Color) {
        val s = size.minDimension
        drawCircle(c, s * .42f, Offset(s / 2, s / 2), style = stroke())
        drawCircle(c, s * .24f, Offset(s / 2, s / 2), style = stroke(s * .05f))
        drawPath(Path().apply { moveTo(s * .44f, s * .4f); lineTo(s * .6f, s * .5f); lineTo(s * .44f, s * .6f); close() }, c)
    }

    private fun DrawScope.twitch(c: Color) {
        val s = size.minDimension
        drawPath(Path().apply {
            moveTo(s * .2f, s * .12f); lineTo(s * .84f, s * .12f); lineTo(s * .84f, s * .56f); lineTo(s * .64f, s * .76f)
            lineTo(s * .46f, s * .76f); lineTo(s * .32f, s * .9f); lineTo(s * .32f, s * .76f); lineTo(s * .2f, s * .76f); close()
        }, c, style = stroke())
        drawLine(c, Offset(s * .46f, s * .3f), Offset(s * .46f, s * .5f), s * .075f, StrokeCap.Round)
        drawLine(c, Offset(s * .64f, s * .3f), Offset(s * .64f, s * .5f), s * .075f, StrokeCap.Round)
    }

    private fun DrawScope.playTriangle(c: Color) {
        val s = size.minDimension
        drawPath(Path().apply { moveTo(s * .26f, s * .14f); lineTo(s * .82f, s * .5f); lineTo(s * .26f, s * .86f); close() }, c, style = stroke())
    }

    private fun DrawScope.photo(c: Color) {
        val s = size.minDimension
        drawRoundRect(c, Offset(s * .1f, s * .18f), Size(s * .8f, s * .64f), CornerRadius(s * .1f), style = stroke())
        drawPath(Path().apply { moveTo(s * .18f, s * .74f); lineTo(s * .4f, s * .48f); lineTo(s * .56f, s * .64f); lineTo(s * .66f, s * .54f); lineTo(s * .82f, s * .74f) }, c, style = stroke())
        drawCircle(c, s * .06f, Offset(s * .66f, s * .34f))
    }

    private fun DrawScope.plex(c: Color) {
        val s = size.minDimension
        drawPath(Path().apply {
            moveTo(s * .3f, s * .14f); lineTo(s * .52f, s * .14f); lineTo(s * .74f, s * .5f)
            lineTo(s * .52f, s * .86f); lineTo(s * .3f, s * .86f); lineTo(s * .52f, s * .5f); close()
        }, c)
    }

    private fun DrawScope.antenna(c: Color) {
        val s = size.minDimension
        val st = stroke()
        drawLine(c, Offset(s * .5f, s * .42f), Offset(s * .5f, s * .9f), st.width, StrokeCap.Round)
        drawCircle(c, s * .07f, Offset(s * .5f, s * .38f))
        for ((r, a) in listOf(.18f to 1f, .32f to .7f)) {
            drawArc(c.copy(alpha = c.alpha * a), 140f, 80f, false, Offset(s * .5f - s * r, s * .38f - s * r), Size(s * r * 2, s * r * 2), style = st)
            drawArc(c.copy(alpha = c.alpha * a), -40f, 80f, false, Offset(s * .5f - s * r, s * .38f - s * r), Size(s * r * 2, s * r * 2), style = st)
        }
    }

    private fun DrawScope.spotify(c: Color) {
        val s = size.minDimension
        drawCircle(c, s * .44f, Offset(s / 2, s / 2), style = stroke())
        val st = stroke(s * .07f)
        for ((y, w) in listOf(.38f to .52f, .52f to .42f, .65f to .32f)) {
            val p = Path().apply {
                moveTo(s * (.5f - w / 2), s * y)
                quadraticTo(s * .5f, s * (y - .08f), s * (.5f + w / 2), s * (y + .02f))
            }
            drawPath(p, c, style = st)
        }
    }

    private fun DrawScope.camera(c: Color) {
        val s = size.minDimension
        drawRoundRect(c, Offset(s * .08f, s * .28f), Size(s * .6f, s * .44f), CornerRadius(s * .1f), style = stroke())
        drawPath(Path().apply { moveTo(s * .72f, s * .42f); lineTo(s * .92f, s * .3f); lineTo(s * .92f, s * .7f); lineTo(s * .72f, s * .58f); close() }, c, style = stroke())
        drawCircle(c, s * .07f, Offset(s * .38f, s * .5f))
    }

    private fun DrawScope.magnifier(c: Color) {
        val s = size.minDimension
        drawCircle(c, s * .26f, Offset(s * .42f, s * .42f), style = stroke())
        drawLine(c, Offset(s * .61f, s * .61f), Offset(s * .84f, s * .84f), s * .09f, StrokeCap.Round)
    }

    private fun DrawScope.grid(c: Color) {
        val s = size.minDimension
        for (i in 0..2) for (j in 0..2) drawCircle(c, s * .065f, Offset(s * (.26f + i * .24f), s * (.26f + j * .24f)))
    }

    private fun DrawScope.gear(c: Color) {
        val s = size.minDimension
        drawCircle(c, s * .3f, Offset(s / 2, s / 2), style = stroke())
        drawCircle(c, s * .1f, Offset(s / 2, s / 2), style = stroke())
        for (k in 0 until 8) {
            val a = Math.toRadians(k * 45.0)
            val o = Offset(s / 2 + (s * .36f) * Math.cos(a).toFloat(), s / 2 + (s * .36f) * Math.sin(a).toFloat())
            val i = Offset(s / 2 + (s * .44f) * Math.cos(a).toFloat(), s / 2 + (s * .44f) * Math.sin(a).toFloat())
            drawLine(c, o, i, s * .1f, StrokeCap.Round)
        }
    }

    private fun DrawScope.calendar(c: Color) {
        val s = size.minDimension
        drawRoundRect(c, Offset(s * .14f, s * .2f), Size(s * .72f, s * .64f), CornerRadius(s * .1f), style = stroke())
        drawLine(c, Offset(s * .14f, s * .38f), Offset(s * .86f, s * .38f), s * .075f)
        drawLine(c, Offset(s * .32f, s * .12f), Offset(s * .32f, s * .26f), s * .075f, StrokeCap.Round)
        drawLine(c, Offset(s * .68f, s * .12f), Offset(s * .68f, s * .26f), s * .075f, StrokeCap.Round)
        for (row in 0..1) for (col in 0..2) drawCircle(c, s * .045f, Offset(s * (.32f + col * .18f), s * (.52f + row * .16f)))
    }

    private fun DrawScope.checklist(c: Color) {
        val s = size.minDimension
        for (k in 0..2) {
            val y = s * (.26f + k * .24f)
            drawRoundRect(c, Offset(s * .14f, y - s * .07f), Size(s * .14f, s * .14f), CornerRadius(s * .03f), style = stroke(s * .06f))
            drawLine(c, Offset(s * .4f, y), Offset(s * .86f, y), s * .075f, StrokeCap.Round)
        }
    }
}
