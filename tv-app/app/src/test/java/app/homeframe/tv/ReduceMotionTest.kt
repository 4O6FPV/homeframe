package app.homeframe.tv

import androidx.compose.ui.graphics.Color
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The device's "Remove animations" (ReduceMotion.kt, #133): what counts as off, and what each kind of motion becomes. */
class ReduceMotionTest {
    @After fun reset() = ReduceMotion.set(false)

    @Test fun onlyAScaleOfZeroIsReduced() {
        assertTrue(ReduceMotion.reduced(0f))
        assertFalse(ReduceMotion.reduced(1f))
        // Developer options' half and five times speed are a pace, not a wish for stillness
        assertFalse(ReduceMotion.reduced(.5f))
        assertFalse(ReduceMotion.reduced(5f))
        // nonsense reads as off: never run an animation on a value nobody could have chosen
        assertTrue(ReduceMotion.reduced(-1f))
        assertTrue(ReduceMotion.reduced(Float.NaN))
    }

    @Test fun movementIsInstantAndFadesStayShort() {
        assertEquals(400, ReduceMotion.movement(400, reduced = false))
        assertEquals(0, ReduceMotion.movement(400, reduced = true))
        assertEquals(1200, ReduceMotion.fade(1200, reduced = false))
        assertEquals(ReduceMotion.FADE_MS, ReduceMotion.fade(1200, reduced = true))
        // a fade already shorter than the cap keeps its length
        assertEquals(80, ReduceMotion.fade(80, reduced = true))
    }

    @Test fun theDefaultsFollowTheDevice() {
        assertFalse(ReduceMotion.on)
        assertEquals(350, ReduceMotion.movement(350))
        ReduceMotion.set(true)
        assertTrue(ReduceMotion.on)
        assertEquals(0, ReduceMotion.movement(350))
        assertEquals(ReduceMotion.FADE_MS, ReduceMotion.fade(350))
    }

    @Test fun aStillLookNeitherLiftsNorTakesTime() {
        val base = legacyLook("night", "#FFFFFF") { null }
        val media = base.copy(accent = Color.Red)
        val look = base.copy(motion = .6f, lift = true, mediaLook = media.copy(motion = .6f))
        assertEquals(240, look.ms(400))
        val still = look.still()
        assertFalse(still.lift)
        assertEquals(0, still.ms(400))
        // the look over media (cameras, music mode, the overlays) holds still too, and stays itself
        assertFalse(still.media.lift)
        assertEquals(0, still.media.ms(400))
        assertEquals(Color.Red, still.media.accent)
        // nothing else about the look moves
        assertEquals(look.copy(lift = false, motion = 0f, mediaLook = still.media), still)
    }
}
