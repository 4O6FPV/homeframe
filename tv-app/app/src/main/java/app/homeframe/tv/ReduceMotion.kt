package app.homeframe.tv

import android.content.Context
import android.database.ContentObserver
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/**
 * The device's "Remove animations" (Settings, Accessibility), which Android keeps as an
 * animator duration scale of 0 (#133): the one place the app asks whether to hold still.
 *
 * Compose and the View animators already multiply their durations by that scale, so with it
 * at 0 every tween, cross-fade and spring ends in its first frame. What they cannot know is
 * what this app moves by hand or lets run forever, and that is what reads [on]:
 *  - the weather icons (Lottie frames stepped from a coroutine) rest on one frame,
 *  - the morning's looping sky clip gives way to the drawn, still sky,
 *  - a pulse or a shimmer that repeats (the live dot, the loading placeholders) is drawn
 *    still, at its resting value, not wherever its last keyframe happens to be,
 *  - entrances that slide, lift or grow (a screen coming in, an alert chip, the film preview,
 *    an announcement) only appear: [Look.still] and the `on` checks beside each of them.
 *
 * [on] is Compose state: a composable that reads it recomposes when the setting changes, and
 * plain code (the slideshow's Views) can read it too. [watch] keeps it in step for the life of
 * the process.
 */
object ReduceMotion {
    /** True while the device asks for no animations. */
    var on by mutableStateOf(false)
        private set

    /** Whether an animator duration scale means "no animations": 0 (or less, or not a number at all). */
    fun reduced(animatorScale: Float): Boolean = animatorScale.isNaN() || animatorScale <= 0f

    /** [ms] for something that moves, slides or grows: nothing when [reduced]. */
    fun movement(ms: Int, reduced: Boolean = on): Int = if (reduced) 0 else ms

    /** [ms] for a fade: kept, but never longer than [FADE_MS], when [reduced]. */
    fun fade(ms: Int, reduced: Boolean = on): Int = if (reduced) minOf(ms, FADE_MS) else ms

    /** The longest a fade runs while animations are off. */
    const val FADE_MS = 150

    /** The device's animator duration scale; 1 when it has never been set. */
    fun scale(ctx: Context): Float =
        runCatching { Settings.Global.getFloat(ctx.contentResolver, Settings.Global.ANIMATOR_DURATION_SCALE, 1f) }.getOrDefault(1f)

    private var watching = false

    /** Reads the setting now and on every change (called once, from the application). */
    fun watch(ctx: Context) {
        val app = ctx.applicationContext
        on = reduced(scale(app))
        if (watching) return
        watching = true
        runCatching {
            app.contentResolver.registerContentObserver(Settings.Global.getUriFor(Settings.Global.ANIMATOR_DURATION_SCALE), false,
                object : ContentObserver(Handler(Looper.getMainLooper())) {
                    override fun onChange(selfChange: Boolean) { on = reduced(scale(app)) }
                })
        }
    }

    /** For tests: as if the device's setting were [reduced]. */
    internal fun set(reduced: Boolean) { on = reduced }
}
