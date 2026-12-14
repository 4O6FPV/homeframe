package app.homeframe.tv

import android.content.Context
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.view.animation.DecelerateInterpolator
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.compose.ui.graphics.toArgb
import coil.imageLoader
import coil.request.ImageRequest

/**
 * The slideshow used by the screensaver (SlideshowDreamService) and by
 * "start the slideshow" (SlideshowActivity). Plain Views: DreamService has no
 * Compose lifecycle. Two ImageViews cross-fade, or slide when the admin chose
 * Slide ([PhotoChange]); time, date and weather in a corner that moves every
 * few minutes against burn-in. Which
 * picture comes next is [PhotoRound]'s (the house's photo rules, #240).
 */
class SlideshowView(ctx: Context) : FrameLayout(ctx) {
    private val a = ImageView(ctx).apply { scaleType = ImageView.ScaleType.CENTER_CROP }
    private val b = ImageView(ctx).apply { scaleType = ImageView.ScaleType.CENTER_CROP; alpha = 0f }
    private val time = TextView(ctx)
    private val sub = TextView(ctx)
    private val box = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }
    /** "On this day · 2022" over Immich memories, opposite the clock. */
    private val caption = TextView(ctx)
    private val handler = Handler(Looper.getMainLooper())
    private val scrim = View(ctx).apply {
        background = GradientDrawable(GradientDrawable.Orientation.BOTTOM_TOP, intArrayOf(0x99000000.toInt(), 0x00000000))
    }
    private var index = (Math.random() * 1000).toInt()
    /** Which picture comes next, by the house's photo rules (#240); what it showed is read at [start]. */
    private var round = PhotoRound()
    private var front = a
    private var corner = 0

    private fun dp(v: Float) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, resources.displayMetrics)

    init {
        setBackgroundColor(Color.BLACK)
        addView(a, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
        addView(b, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
        addView(scrim, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.MATCH_PARENT))
        val inter300 = resources.getFont(R.font.inter_300)
        time.apply { textSize = 84f; setTextColor(0xE6FFFFFF.toInt()); typeface = inter300 }
        sub.apply { textSize = 24f; setTextColor(0xA6FFFFFF.toInt()); typeface = resources.getFont(R.font.inter_400) }
        // A soft shadow under the words, as the walls' clock has: the scrim is only at the
        // bottom, and the clock moves to every corner, over a white drawing or a bright sky too.
        time.setShadowLayer(dp(14f), 0f, dp(2f), 0x8C000000.toInt())
        sub.setShadowLayer(dp(8f), 0f, dp(1f), 0xA6000000.toInt())
        box.addView(time); box.addView(sub)
        addView(box, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.START).apply {
            setMargins(dp(48f).toInt(), dp(40f).toInt(), dp(48f).toInt(), dp(40f).toInt())
        })
        caption.apply {
            textSize = 20f; setTextColor(0xD9FFFFFF.toInt()); typeface = resources.getFont(R.font.inter_400); alpha = 0f
            background = GradientDrawable().apply { cornerRadius = dp(40f); setColor(0x66000000) }
            setPadding(dp(18f).toInt(), dp(6f).toInt(), dp(18f).toInt(), dp(6f).toInt())
        }
        addView(caption, LayoutParams(LayoutParams.WRAP_CONTENT, LayoutParams.WRAP_CONTENT, Gravity.TOP or Gravity.END).apply {
            setMargins(dp(48f).toInt(), dp(40f).toInt(), dp(48f).toInt(), dp(40f).toInt())
        })
    }

    /** Burn-in: fade the clock out, move it to the next corner, fade it back in. It never drifts:
     *  content changes, nothing visibly nudges (2026-11-26). */
    private fun moveClock() {
        box.animate().alpha(0f).setDuration(1200).withEndAction {
            corner = (corner + 1) % 4
            val v = if (corner < 2) Gravity.BOTTOM else Gravity.TOP
            val h = if (corner % 2 == 0) Gravity.START else Gravity.END
            (box.layoutParams as LayoutParams).gravity = v or h
            box.gravity = h
            (caption.layoutParams as LayoutParams).gravity = (if (v == Gravity.TOP) Gravity.BOTTOM else Gravity.TOP) or
                (if (h == Gravity.START) Gravity.END else Gravity.START)
            box.translationX = 0f; box.translationY = 0f
            box.requestLayout(); caption.requestLayout()
            box.animate().alpha(1f).setDuration(1500).start()
        }.start()
    }

    private val tick = object : Runnable {
        override fun run() {
            // the TV's language and clock (Dates.kt), not US English's (#95)
            val now = java.time.LocalDateTime.now()
            time.text = Fmt.clock(now)
            val w = Repo.weather.value
            val cfg = Repo.bundle.value.config.screensaver
            sub.text = buildString {
                append(Fmt.dayDate(now))
                if (cfg.show_weather && w?.temp != null) append("  ·  ${w.temp.toInt()}° ${Weathers.label(w.condition)}")
            }
            handler.postDelayed(this, 15_000)
        }
    }

    private val next = object : Runnable {
        override fun run() {
            val refs = Repo.bundle.value.screensaver
            val cfg = Repo.bundle.value.config.screensaver
            if (cfg.effect == "clock") {
                a.alpha = 0f; b.alpha = 0f
            } else if (refs.isNotEmpty()) {
                val show = Repo.bundle.value.screensaver_show
                val ref = round.next(refs, show) ?: refs[0]
                index++
                if (show.no_repeats) SeenPhotos.save(context, round.remembered)
                // a child's drawing is shown to its edges, never cropped to the glass
                val whole = ref in show.whole
                val back = if (front === a) b else a
                // the caption in this TV's language where the hub sent what it says (#240), else its English line
                val bundle = Repo.bundle.value
                val cap = bundle.screensaver_caption_parts[ref]?.let { Captions.text(it, captionWords(context), Fmt.locale()) }
                    ?: bundle.screensaver_captions[ref]
                context.imageLoader.enqueue(ImageRequest.Builder(context).data(imageUrl(ref)).target(
                    onSuccess = { d ->
                        back.scaleType = if (whole) ImageView.ScaleType.FIT_CENTER else ImageView.ScaleType.CENTER_CROP
                        back.setImageDrawable(d)
                        back.scaleX = 1.0f; back.scaleY = 1.0f
                        back.animate().cancel(); front.animate().cancel()
                        // the admin's transition (PhotoChange, #240): a slide, or a cross-fade.
                        // "crossfade_pan" is a plain cross-fade: photos never pan or zoom
                        val leaving = front
                        if (PhotoChange.of(cfg.effect, ReduceMotion.on) == PhotoChange.SLIDE && width > 0) {
                            // in from the side the TV reads from, pushing the last one off
                            val w = width.toFloat() * (if (layoutDirection == View.LAYOUT_DIRECTION_RTL) -1 else 1)
                            val ease = DecelerateInterpolator(1.5f)
                            back.alpha = 1f; back.translationX = w
                            back.animate().translationX(0f).setInterpolator(ease).setDuration(PhotoChange.SLIDE_MS).start()
                            leaving.animate().translationX(-w).setInterpolator(ease).setDuration(PhotoChange.SLIDE_MS)
                                .withEndAction { leaving.alpha = 0f; leaving.translationX = 0f }.start()
                        } else {
                            back.translationX = 0f; leaving.translationX = 0f
                            back.animate().alpha(1f).setDuration(PhotoChange.FADE_MS).start()
                            leaving.animate().alpha(0f).setDuration(PhotoChange.FADE_MS).start()
                        }
                        front = back
                        if (cap != null) { caption.text = cap; caption.animate().alpha(1f).setDuration(1200).start() }
                        else caption.animate().alpha(0f).setDuration(800).start()
                    }).build())
            }
            // Burn-in: move the clock to another corner every 5 minutes.
            if (index % (300 / cfg.interval_seconds.coerceAtLeast(5)).coerceAtLeast(1) == 0) moveClock()
            handler.postDelayed(this, cfg.interval_seconds.coerceAtLeast(5) * 1000L)
        }
    }

    /**
     * The theme's resting stage (Looks.kt): its faces for the clock (the display face at the
     * figure weight) and the lines; and with no photo under them (the "clock" effect, or no
     * pictures), the theme's resting ground and ink on a theme of its own ground. Over photos
     * the ink stays white on the scrim. No theme: exactly as before.
     */
    private fun wearTheme() {
        val world = Repo.bundle.value.world ?: return
        if (world.stages.isEmpty()) return
        fun face(id: String, w: Int) = Faces.res(id, w)?.let { runCatching { resources.getFont(it) }.getOrNull() }
        face(world.fonts.display.ifEmpty { world.fonts.body }, world.fonts.display_weight)?.let { time.typeface = it }
        face(world.fonts.body, 400)?.let { sub.typeface = it; caption.typeface = it }
        val noPhoto = Repo.bundle.value.config.screensaver.effect == "clock" || Repo.bundle.value.screensaver.isEmpty()
        val rest = world.stages["resting"] ?: return
        if (world.window != "theme" || !noPhoto || (world.axes["rest_face"] ?: "clock") == "photo") return
        val ground = ThemeColor.parse(rest.bg) ?: return
        val ink = ThemeColor.parse(rest.ink) ?: return
        val dim = ThemeColor.parse(rest.dim) ?: ink.copy(alpha = .7f)
        setBackgroundColor(ground.toArgb())
        scrim.visibility = View.GONE
        time.setTextColor(ink.toArgb()); sub.setTextColor(dim.toArgb())
        // no photo under the words: the theme's own ground, and no shadow under its ink
        time.setShadowLayer(0f, 0f, 0f, 0); sub.setShadowLayer(0f, 0f, 0f, 0)
    }

    fun start() {
        runCatching { wearTheme() }
        round = PhotoRound(if (Repo.bundle.value.screensaver_show.no_repeats) SeenPhotos.load(context) else emptyList())
        handler.post(tick); handler.post(next)
    }
    fun stop() { handler.removeCallbacksAndMessages(null) }
}

/** The words a slideshow caption is said in (Captions.kt), in the app's language. */
fun captionWords(ctx: android.content.Context): Captions.Words {
    val r = ctx.resources
    return Captions.Words(
        thisDay = r.getString(R.string.caption_this_day), near = r.getString(R.string.caption_near),
        lastYear = r.getString(R.string.caption_last_year),
        yearsAgo = { n -> r.getQuantityString(R.plurals.caption_years_ago, n, Captions.number(n, Fmt.locale())) },
        week = r.getString(R.string.caption_week), birthday = r.getString(R.string.caption_birthday),
        drawing = r.getString(R.string.caption_drawing),
    )
}
