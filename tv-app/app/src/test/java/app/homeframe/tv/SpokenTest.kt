package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** What a screen reader says for the buttons drawn as glyphs (Spoken.kt, #133). */
class SpokenTest {
    @Test fun transportGlyphsHaveNames() {
        assertEquals(Glyph.PREVIOUS, Spoken.glyph("⏮"))
        assertEquals(Glyph.NEXT, Spoken.glyph("⏭"))
        assertEquals(Glyph.PLAY, Spoken.glyph("▶"))
        assertEquals(Glyph.PAUSE, Spoken.glyph("⏸"))
        assertEquals(Glyph.PAUSE, Spoken.glyph("❚❚"))
        assertEquals(Glyph.SHUFFLE, Spoken.glyph("⤮"))
    }

    @Test fun plusAndMinusAreTheVolume() {
        assertEquals(Glyph.VOLUME_UP, Spoken.glyph("+"))
        assertEquals(Glyph.VOLUME_DOWN, Spoken.glyph("−"))
        assertEquals(Glyph.VOLUME_DOWN, Spoken.glyph("-"))
    }

    @Test fun theKeyboardsBackspace() = assertEquals(Glyph.DELETE, Spoken.glyph(DpadKeys.DELETE))

    @Test fun wordsAreNoGlyph() {
        for (label in listOf("Queue", "Search", "Shuffle · On", "A", "7", "", DpadKeys.SPACE, DpadKeys.CLEAR))
            assertNull(label, Spoken.glyph(label))
    }

    @Test fun aLeadingGlyphIsDropped() {
        assertEquals("Play", Spoken.words("▶  Play"))
        assertEquals("Resume  ·  12m left", Spoken.words("▶  Resume  ·  12m left"))
        assertEquals("Stop listening", Spoken.words("■  Stop listening"))
        assertEquals("Ask the speaker", Spoken.words("🎤  Ask the speaker"))
        assertEquals("Music mode", Spoken.words("♪  Music mode"))
    }

    @Test fun plainWordsAreLeftToTheirOwnText() {
        assertNull(Spoken.words("Open music mode"))
        assertNull(Spoken.words("Kitchen · 192.0.2.10:8520"))
        // punctuation is part of a sentence, not a glyph
        assertNull(Spoken.words("“Dune”"))
        assertNull(Spoken.words("(this TV)"))
        // nothing to say in place of a bare glyph: Spoken.glyph names those
        assertNull(Spoken.words("⏮"))
        assertNull(Spoken.words(""))
    }
}
