package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import android.content.Context
import android.graphics.PixelFormat
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.WindowManager
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.key.*
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.tv.material3.*
import kotlinx.coroutines.delay

/** Sleep timer menu in the corner, over any app (opened by the room's sleep button). */
object SleepMenu {
    private val main = Handler(Looper.getMainLooper())
    private var view: ComposeView? = null
    private var owner: OverlayOwner? = null

    fun toggle(ctx: Context) = main.post { if (view != null) close(ctx) else show(ctx) }

    private fun set(minutes: Int) {
        TvActions.run("sleep", mapOf("minutes" to minutes))
        val at = Fmt.time(java.time.LocalTime.now().plusMinutes(minutes.toLong()))
        Repo.command(Command("", "show_alert", mapOf("key" to "sleep", "kind" to "timer", "seconds" to 5,
            "title" to if (minutes > 0) "Sleep timer set" else "Sleep timer canceled",
            "message" to if (minutes > 0) "TV turns off at $at" else "")))
    }

    private fun show(ctx: Context) {
        val wm = ctx.getSystemService(WindowManager::class.java)
        val o = OverlayOwner(); owner = o
        val v = overlayView(ctx, o) {
                val look = LocalLook.current          // the media look (overlayView)
                val ends by Repo.sleepEnds.collectAsState()
                val left = sleepLeft(ends, rememberTick())
                val first = remember { FocusRequester() }
                Column(Modifier.width(420.dp).clip(RoundedCornerShape(20.dp)).background(look.sheet(Color(0xF2141820))).padding(22.dp)
                    .onPreviewKeyEvent { e -> if (e.type == KeyEventType.KeyUp && (e.key == Key.Back || e.key == Key.Escape)) { close(ctx); true } else false }) {
                    T(stringResource(R.string.sleep_title), 26, look.text, FontWeight.Medium)
                    T(if (left != null) stringResource(R.string.sleep_off_in, mmss(left)) else stringResource(R.string.sleep_off_after), 17, look.sub, modifier = Modifier.padding(bottom = 10.dp))
                    // what's playing ends in N minutes: offer that first ("End of this episode")
                    val endsIn = remember { remainingMinutes(ctx) }
                    if (endsIn != null) SleepRow(stringResource(if (endsIn.second) R.string.sleep_end_episode else R.string.sleep_end_movie, endsIn.first.toString()), look,
                        Modifier.focusRequester(first)) { set(endsIn.first + 1); close(ctx) }
                    val opts = listOf(15, 30, 45, 60, 90, 120)
                    opts.forEachIndexed { i, m ->
                        SleepRow(if (m < 60) stringResource(R.string.sleep_minutes, m.toString()) else if (m == 60) stringResource(R.string.sleep_one_hour)
                            else if (m % 60 > 0) stringResource(R.string.sleep_hours_minutes, (m / 60).toString(), (m % 60).toString()) else stringResource(R.string.sleep_hours, (m / 60).toString()), look,
                            if (i == 1 && endsIn == null) Modifier.focusRequester(first) else Modifier) { set(m); close(ctx) }
                    }
                    if (left != null) SleepRow(stringResource(R.string.sleep_cancel), look) { set(0); close(ctx) }
                    T(stringResource(R.string.hint_back_close), 14, look.sub, modifier = Modifier.padding(top = 8.dp))
                }
                LaunchedEffect(Unit) { delay(80); runCatching { first.requestFocus() } }
        }
        val d = maxOf(ctx.resources.displayMetrics.widthPixels, ctx.resources.displayMetrics.heightPixels) / 1920f
        val lp = WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, 0, PixelFormat.TRANSLUCENT).apply {
            gravity = windowGravity(ctx, Gravity.TOP or Gravity.END); x = (SAFE_X.value * d).toInt(); y = (SAFE_Y.value * d).toInt()
        }
        runCatching { wm.addView(v, lp); view = v }
        main.postDelayed({ close(ctx) }, 20_000)
    }

    /** Minutes left in what's playing (and whether it looks like an episode), from its media session. */
    private fun remainingMinutes(ctx: Context): Pair<Int, Boolean>? {
        val s = MediaControl.playing(ctx) ?: MediaControl.sessions(ctx).firstOrNull() ?: return null
        val dur = s.metadata?.getLong(android.media.MediaMetadata.METADATA_KEY_DURATION) ?: return null
        val st = s.playbackState ?: return null
        // position is as of the last update; add the time since if it's playing
        val pos = st.position + if (st.state == android.media.session.PlaybackState.STATE_PLAYING)
            ((android.os.SystemClock.elapsedRealtime() - st.lastPositionUpdateTime) * st.playbackSpeed).toLong() else 0L
        val left = ((dur - pos) / 60_000).toInt()
        if (dur <= 0 || left < 2 || left > 240) return null
        return left to (dur < 75 * 60_000)
    }

    fun close(ctx: Context) {
        main.removeCallbacksAndMessages(null)
        view?.let { runCatching { ctx.getSystemService(WindowManager::class.java).removeView(it) } }
        owner?.destroy(); view = null; owner = null
    }
}

@Composable
private fun SleepRow(label: String, look: Look, modifier: Modifier = Modifier, onClick: () -> Unit) {
    Surface(onClick = onClick, modifier = modifier.fillMaxWidth().padding(vertical = 2.dp).spokenButton(),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
        colors = ClickableSurfaceDefaults.colors(containerColor = Color.Transparent, focusedContainerColor = look.ink.copy(alpha = .16f)),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
        T(label, 21, look.text, modifier = Modifier.padding(16.dp, 10.dp))
    }
}
