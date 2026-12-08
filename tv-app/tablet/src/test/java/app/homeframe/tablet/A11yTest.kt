package app.homeframe.tablet

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Large text and a screen reader on the native screens (#133, A11y.kt). */
class A11yTest {
    @Test fun `buttons stack and widgets shed their caption only past the largest ordinary text size`() {
        assertFalse(LargeText.large(.85f))
        assertFalse(LargeText.large(1f))
        assertFalse(LargeText.large(1.15f))
        // 1.3 is the largest step on most devices: a row of buttons still holds there.
        assertFalse(LargeText.large(1.3f))
        assertTrue(LargeText.large(1.5f))
        assertTrue(LargeText.large(2f))
    }

    @Test fun `a display figure follows the text size up to its cap and no further`() {
        // A 96sp clock on a density-2 screen: 192 px at the default size.
        assertEquals(192f, LargeText.display(192f, 192f), .01f)
        // Smaller text than the default is followed too.
        assertEquals(163.2f, LargeText.display(163.2f, 192f), .01f)
        assertEquals(192f * 1.3f, LargeText.display(192f * 1.3f, 192f), .01f)
        // Twice the size is held at the cap: wider than that leaves a phone's screen.
        assertEquals(192f * LargeText.DISPLAY_CAP, LargeText.display(384f, 192f), .01f)
        // Android 14's own curve may already ask for less than the cap: then its figure stands.
        assertEquals(210f, LargeText.display(210f, 192f), .01f)
    }

    @Test fun `the pairing code is spoken a character at a time`() {
        assertEquals("1 2 3 4 5 6", PairLogic.spoken("123456"))
        assertEquals("1 2 3 4 5 6", PairLogic.spoken("123 456"))
        assertEquals("", PairLogic.spoken(""))
    }
}
