package app.homeframe.tablet

import android.content.Context
import android.database.ContentObserver
import android.os.Handler
import android.os.Looper
import android.provider.Settings

/**
 * The device's "Remove animations" (Settings, Accessibility), which Android keeps as an
 * animator duration scale of 0 (#133): the one place this app asks whether to hold still.
 * (Motion.kt is something else: the camera's motion sensor.)
 *
 * The View animators (ViewPropertyAnimator, ValueAnimator, a ripple) already multiply
 * their durations by that scale, so at 0 they end in their first frame whatever they
 * were given; the board in the WebView hears of it from Chromium, as
 * `prefers-reduced-motion: reduce`. What neither knows is what the app times by hand or
 * hands to the system as a window animation, and that is what asks here:
 *  - something that moves, slides or grows takes [movement]: nothing when reduced;
 *  - a fade takes [fade]: kept, but no longer than [FADE_MS], when reduced. A fade moves
 *    nothing across the glass, and one that is cut dead reads as a glitch on a slow
 *    WebView start; a short one is still calm. (Run through a framework animator it ends
 *    at once at a scale of 0 all the same, which is as good: the cap is for a fade timed
 *    by hand.)
 *
 * [reduced], [movement] and [fade] are pure, for the unit test.
 */
object ReduceMotion {
    /** The longest a fade runs while animations are off. */
    const val FADE_MS = 150L

    /** Whether an animator duration scale means "no animations": 0 (or less, or not a number at all). */
    fun reduced(animatorScale: Float): Boolean = animatorScale.isNaN() || animatorScale <= 0f

    /** [ms] for something that moves, slides or grows: nothing when [reduced]. */
    fun movement(ms: Long, reduced: Boolean): Long = if (reduced) 0L else ms

    /** [ms] for a fade: kept, but never longer than [FADE_MS], when [reduced]. */
    fun fade(ms: Long, reduced: Boolean): Long = if (reduced) minOf(ms, FADE_MS) else ms

    /** The device's animator duration scale; 1 when it has never been set. */
    fun scale(ctx: Context): Float =
        runCatching { Settings.Global.getFloat(ctx.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) }.getOrDefault(1f)

    /** Whether the device asks for no animations, now. */
    fun on(ctx: Context): Boolean = reduced(scale(ctx))

    /**
     * [changed] (on the main thread) each time the setting changes, with what it is now,
     * for a screen that stays up while it could. Close what comes back when the screen goes.
     */
    fun observe(ctx: Context, changed: (Boolean) -> Unit): AutoCloseable {
        val app = ctx.applicationContext
        val observer = object : ContentObserver(Handler(Looper.getMainLooper())) {
            override fun onChange(selfChange: Boolean) { changed(on(app)) }
        }
        runCatching {
            app.contentResolver.registerContentObserver(Settings.Global.getUriFor(Settings.Global.ANIMATOR_DURATION_SCALE), false, observer)
        }
        return AutoCloseable { runCatching { app.contentResolver.unregisterContentObserver(observer) } }
    }
}
