package app.homeframe.tv

import android.view.KeyEvent
import androidx.compose.ui.focus.FocusDirection
import org.junit.Assert.assertEquals
import org.junit.Test

/** A right-to-left screen (Arabic, Hebrew): the D-pad goes the way it points on the mirrored layout. */
class RtlTest {
    @Test fun leftToRightRightIsNext() {
        assertEquals(1, Rtl.readingStep(KeyEvent.KEYCODE_DPAD_RIGHT, rtl = false))
        assertEquals(-1, Rtl.readingStep(KeyEvent.KEYCODE_DPAD_LEFT, rtl = false))
    }

    @Test fun rightToLeftLeftIsNext() {
        // the row runs from the right: the item to the left of the highlight is the next one
        assertEquals(1, Rtl.readingStep(KeyEvent.KEYCODE_DPAD_LEFT, rtl = true))
        assertEquals(-1, Rtl.readingStep(KeyEvent.KEYCODE_DPAD_RIGHT, rtl = true))
    }

    @Test fun otherKeysAreNoStep() {
        for (rtl in listOf(false, true)) for (k in listOf(KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN,
                KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_BACK, KeyEvent.KEYCODE_MEDIA_NEXT))
            assertEquals("$k rtl=$rtl", 0, Rtl.readingStep(k, rtl))
    }

    @Test fun focusExitsSwapLeftAndRightOnlyWhenMirrored() {
        val all = listOf(FocusDirection.Left, FocusDirection.Right, FocusDirection.Up, FocusDirection.Down,
            FocusDirection.Next, FocusDirection.Previous)
        for (d in all) assertEquals(d, Rtl.asLtr(d, rtl = false))
        assertEquals(FocusDirection.Right, Rtl.asLtr(FocusDirection.Left, rtl = true))
        assertEquals(FocusDirection.Left, Rtl.asLtr(FocusDirection.Right, rtl = true))
        for (d in listOf(FocusDirection.Up, FocusDirection.Down, FocusDirection.Next, FocusDirection.Previous))
            assertEquals(d, Rtl.asLtr(d, rtl = true))
    }

    @Test fun aControlsArrowsStillPointOutward() {
        assertEquals("◀" to "▶", Rtl.arrows(rtl = false))
        // mirrored, the start side is the right: its arrow points right
        assertEquals("▶" to "◀", Rtl.arrows(rtl = true))
    }
}
