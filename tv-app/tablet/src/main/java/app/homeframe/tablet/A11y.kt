package app.homeframe.tablet

import android.util.TypedValue
import android.view.View
import android.view.accessibility.AccessibilityNodeInfo
import android.widget.Button
import android.widget.TextView

/**
 * What the native screens share for a screen reader and for large text (#133): the
 * setup screens, the alarm, the sheets and the personal app's settings are plain Views
 * built in code, so the few things a layout file would say are said here once.
 */

/**
 * The text size the device asks for (Settings, Display, Font size: 1 is the default, 1.3
 * the largest on most devices, 2 on Android 14 and later), and what gives way to it.
 * Pure, for the unit test.
 */
object LargeText {
    /** Past this, buttons no longer fit side by side on a phone and a widget sheds its caption. */
    const val LARGE_ABOVE = 1.3f
    /** The most a display figure (a big clock, the pairing code) grows: it is large already. */
    const val DISPLAY_CAP = 1.3f

    /** Whether [fontScale] is past what a row of buttons or a small widget still holds. */
    fun large(fontScale: Float): Boolean = fontScale > LARGE_ABOVE

    /**
     * A display figure's size in pixels: [scaledPx] is what the device makes of its sp,
     * [unscaledPx] the same number at the default text size. It follows the device up to
     * [DISPLAY_CAP] and no further: a 96sp clock at twice the size is wider than a phone.
     */
    fun display(scaledPx: Float, unscaledPx: Float): Float = minOf(scaledPx, unscaledPx * DISPLAY_CAP)
}

/** [sp] as a display figure ([LargeText.display]): a large clock or code that must stay on one line. */
internal fun TextView.setDisplaySize(sp: Float) {
    val metrics = resources.displayMetrics
    val scaled = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, sp, metrics)
    setTextSize(TypedValue.COMPLEX_UNIT_PX, LargeText.display(scaled, sp * metrics.density))
}

/**
 * A view that is tapped but is not a Button (a photo to choose): TalkBack says "button"
 * after its name, as it does for a real one.
 */
internal fun View.spokenAsButton() {
    setAccessibilityDelegate(object : View.AccessibilityDelegate() {
        override fun onInitializeAccessibilityNodeInfo(host: View, info: AccessibilityNodeInfo) {
            super.onInitializeAccessibilityNodeInfo(host, info)
            info.className = Button::class.java.name
        }
    })
}

/** A screen's or a section's title: TalkBack's headings navigation stops on it. */
internal fun <T : View> T.asHeading(): T = apply { isAccessibilityHeading = true }

/**
 * Words that change while they are on screen (a pairing error, "Reconnecting…"): TalkBack
 * says the new ones when it has nothing else to say, without the focus moving.
 */
internal fun <T : View> T.spokenWhenChanged(): T = apply { accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE }
