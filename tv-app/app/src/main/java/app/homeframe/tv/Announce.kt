package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import android.content.Context
import android.graphics.PixelFormat
import android.media.AudioAttributes
import android.media.SoundPool
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.Gravity
import android.view.WindowManager
import androidx.compose.animation.core.*
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.tv.material3.Text
import kotlinx.coroutines.delay

/**
 * "Dinner's ready": a big card in the middle of the screen with a soft chime, over whatever
 * is on (home screen or another app), on every TV at once. It never takes the remote and
 * clears itself. Sent by the hub (TVs → Announce), HA (script.homeframe_announce) or voice.
 */
object Announce {
    private val main = Handler(Looper.getMainLooper())
    private var view: ComposeView? = null
    private var owner: OverlayOwner? = null
    private data class Card(val title: String, val text: String, val start: Long, val ends: Long)
    private val current = mutableStateOf<Card?>(null)

    fun show(ctx: Context, text: String, title: String, seconds: Long, chime: Boolean) = main.post {
        if (text.isBlank()) return@post
        val start = System.currentTimeMillis()
        current.value = Card(title, text, start, start + seconds * 1000)
        if (chime) Sounds.chime(ctx)
        main.removeCallbacksAndMessages(null)
        main.postDelayed({ close(ctx) }, seconds * 1000 + 600)
        if (view != null || !Settings.canDrawOverlays(ctx)) return@post
        val wm = ctx.getSystemService(WindowManager::class.java)
        val o = OverlayOwner(); owner = o
        val v = overlayView(ctx, o) { AnnounceCard() }
        val lp = WindowManager.LayoutParams(WindowManager.LayoutParams.MATCH_PARENT, WindowManager.LayoutParams.MATCH_PARENT,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
            PixelFormat.TRANSLUCENT).apply { gravity = Gravity.CENTER }
        runCatching { wm.addView(v, lp); view = v; owner = o }
    }

    fun close(ctx: Context) {
        current.value = null
        // let the card fade out before the window goes
        main.postDelayed({
            view?.let { runCatching { ctx.getSystemService(WindowManager::class.java).removeView(it) } }
            owner?.destroy(); view = null; owner = null
        }, 450)
    }

    @Composable
    private fun AnnounceCard() {
        val c = current.value
        var last by remember { mutableStateOf(c) }
        if (c != null) last = c
        val show = remember { MutableTransitionState(false) }
        show.targetState = c != null
        val t = rememberTransition(show, label = "announce")
        val a by t.animateFloat({ tween(if (show.targetState) 420 else 380, easing = FastOutSlowInEasing) }, label = "a") { if (it) 1f else 0f }
        val (title, text, start, ends) = last ?: return
        val look = LocalLook.current          // the media look (overlayView)
        val now = rememberTick(250)
        Box(Modifier.fillMaxSize().background(Color.Black.copy(alpha = .35f * a)), contentAlignment = Alignment.Center) {
            val grow = !ReduceMotion.on      // the device's animations off: the card only fades, it does not grow
            Column(Modifier.graphicsLayer { alpha = a; scaleX = if (grow) .94f + .06f * a else 1f; scaleY = scaleX }
                .widthIn(min = 640.dp, max = 1100.dp).clip(RoundedCornerShape(28.dp)).background(look.sheet(Color(0xF0121620)))
                .border(1.dp, Color.White.copy(alpha = .12f), RoundedCornerShape(28.dp)).padding(56.dp, 44.dp),
                horizontalAlignment = Alignment.CenterHorizontally) {
                T(title.ifBlank { stringResource(R.string.announce_title) }.uppercase(), 18, look.accent.copy(alpha = .9f), FontWeight.Medium)
                Spacer(Modifier.height(14.dp))
                Text(text, style = androidx.compose.ui.text.TextStyle(fontFamily = look.font, fontWeight = FontWeight.Light,
                    fontSize = androidx.compose.ui.unit.TextUnit(64f, androidx.compose.ui.unit.TextUnitType.Sp), color = Color.White,
                    textAlign = TextAlign.Center), maxLines = 3)
                Spacer(Modifier.height(26.dp))
                // time left, as a thin line that shrinks
                val left = ((ends - now).toFloat() / (ends - start).coerceAtLeast(1)).coerceIn(0f, 1f)
                Box(Modifier.width(320.dp).height(3.dp).clip(RoundedCornerShape(50)).background(Color.White.copy(alpha = .12f))) {
                    Box(Modifier.fillMaxHeight().fillMaxWidth(left).background(look.accent.copy(alpha = .7f)))
                }
            }
        }
    }
}

/** The chime and the optional quiet clicks. Played as media, so they follow the TV's volume. */
object Sounds {
    private var pool: SoundPool? = null
    private var chimeId = 0
    private var tickId = 0
    private var last = 0L

    private fun ensure(ctx: Context): SoundPool = pool ?: SoundPool.Builder().setMaxStreams(2)
        .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()).build().also {
            pool = it
            chimeId = it.load(ctx, R.raw.chime, 1)
            tickId = it.load(ctx, R.raw.tick, 1)
        }

    /** A message's chime: softer than an announcement's, which has a card to go with it. */
    const val SOFT = .4f

    fun chime(ctx: Context, level: Float = .7f) {
        val p = ensure(ctx)
        // the first load is asynchronous: retry once it's ready
        if (p.play(chimeId, level, level, 1, 0, 1f) == 0) Handler(Looper.getMainLooper()).postDelayed({ p.play(chimeId, level, level, 1, 0, 1f) }, 300)
    }

    /** A barely-there click on focus moves, only when the TV's "sounds" option is on. */
    fun tick(ctx: Context) {
        if (!Repo.bundle.value.config.sounds) return
        val now = System.currentTimeMillis()
        if (now - last < 60) return            // holding a direction: don't machine-gun
        last = now
        ensure(ctx).play(tickId, .35f, .35f, 0, 0, 1f)
    }
}
