package app.homeframe.tablet

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The device's "Remove animations" (#133, ReduceMotion.kt): what counts as off, and what each kind of motion becomes. */
class ReduceMotionTest {
    @Test fun `only an animator scale of zero asks for no animations`() {
        assertTrue(ReduceMotion.reduced(0f))
        assertFalse(ReduceMotion.reduced(1f))
        // Developer options' half and ten times speed are a pace, not a wish for stillness.
        assertFalse(ReduceMotion.reduced(.5f))
        assertFalse(ReduceMotion.reduced(10f))
        // Nonsense reads as off: never animate on a value nobody could have chosen.
        assertTrue(ReduceMotion.reduced(-1f))
        assertTrue(ReduceMotion.reduced(Float.NaN))
    }

    @Test fun `what moves is instant when reduced, and as asked otherwise`() {
        assertEquals(300L, ReduceMotion.movement(300, reduced = false))
        assertEquals(0L, ReduceMotion.movement(300, reduced = true))
        assertEquals(0L, ReduceMotion.movement(0, reduced = false))
    }

    @Test fun `a fade stays, but short, when reduced`() {
        assertEquals(250L, ReduceMotion.fade(250, reduced = false))
        assertEquals(ReduceMotion.FADE_MS, ReduceMotion.fade(250, reduced = true))
        assertEquals(1_200L, ReduceMotion.fade(1_200, reduced = false))
        assertEquals(ReduceMotion.FADE_MS, ReduceMotion.fade(1_200, reduced = true))
        // One already shorter than the cap keeps its length either way.
        assertEquals(80L, ReduceMotion.fade(80, reduced = true))
        assertEquals(80L, ReduceMotion.fade(80, reduced = false))
    }
}
