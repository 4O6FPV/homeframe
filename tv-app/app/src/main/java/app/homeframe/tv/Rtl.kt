package app.homeframe.tv

import android.content.Context
import android.view.Gravity
import android.view.KeyEvent
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.focus.FocusDirection
import androidx.compose.ui.platform.LocalLayoutDirection
import androidx.compose.ui.unit.LayoutDirection

/**
 * Right-to-left screens (an Arabic or Hebrew TV). Compose mirrors the layout and its own focus
 * search follows the D-pad on screen, so most of the app needs nothing. What does: code that
 * reads Left / Right itself (a list index, a level, a focus exit), and the overlay windows,
 * which the window manager places by the physical edge whatever the language.
 *
 * Left alone on purpose: media transport (previous / play / next and the track's progress
 * line read left to right in every language, as Material's bidirectionality guidance has it),
 * clocks, camera pictures, numbers.
 */
object Rtl {
    /**
     * A D-pad press as a step in reading order: +1 toward the next item (Right, or Left on a
     * right-to-left screen, where the row runs the other way), -1 back, 0 for any other key.
     * For lists, levels and choices that the code moves through itself.
     */
    fun readingStep(keyCode: Int, rtl: Boolean): Int = when (keyCode) {
        KeyEvent.KEYCODE_DPAD_RIGHT -> if (rtl) -1 else 1
        KeyEvent.KEYCODE_DPAD_LEFT -> if (rtl) 1 else -1
        else -> 0
    }

    /**
     * [d] as it would be on a left-to-right screen: on a mirrored one, Left heads for a row's
     * end, so it comes back as Right (and Right as Left). Focus exits are written for the
     * left-to-right layout and read the direction through this.
     */
    fun asLtr(d: FocusDirection, rtl: Boolean): FocusDirection = when {
        !rtl -> d
        d == FocusDirection.Left -> FocusDirection.Right
        d == FocusDirection.Right -> FocusDirection.Left
        else -> d
    }

    /** The arrow on a control's start side and on its end side (◀ ▶, swapped when mirrored), so they still point outward. */
    fun arrows(rtl: Boolean): Pair<String, String> = if (rtl) "▶" to "◀" else "◀" to "▶"
}

/** Whether this part of the screen is laid out right to left. */
@Composable
fun isRtl(): Boolean = LocalLayoutDirection.current == LayoutDirection.Rtl

/** Lays [content] out left to right whatever the language (media transport, see [Rtl]). */
@Composable
fun LeftToRight(content: @Composable () -> Unit) =
    CompositionLocalProvider(LocalLayoutDirection provides LayoutDirection.Ltr, content = content)

/**
 * An overlay window's gravity with START / END resolved for the screen's language: the window
 * manager takes them as plain LEFT / RIGHT, so a top-end banner stayed on the right of an
 * Arabic screen while its content (padded on its end side) mirrored. In the app's language as it
 * is now (AppLanguage.wrap), not the one the service placing it started with.
 */
fun windowGravity(ctx: Context, gravity: Int): Int =
    Gravity.getAbsoluteGravity(gravity, AppLanguage.wrap(ctx).resources.configuration.layoutDirection)
