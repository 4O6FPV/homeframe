package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Which picture the slideshow shows next (PhotoRound.kt, #240): as always, in the server's order, and with no repeats. */
class PhotoRoundTest {
    private val refs = listOf("u/a", "u/b", "u/c", "u/d")
    private fun walk(round: PhotoRound, show: SaverShow, times: Int, from: List<String> = refs) = List(times) { round.next(from, show) }

    @Test fun withNoRuleItWalksTheListFromAPlaceOfItsOwn() {
        val round = PhotoRound(pick = { 2 })
        assertEquals(listOf("u/c", "u/d", "u/a", "u/b", "u/c"), walk(round, SaverShow(), 5))
        assertTrue(round.remembered.isEmpty())
        assertNull(PhotoRound().next(emptyList()))
    }

    @Test fun theServersOrderStartsAtTheTop() {
        assertEquals(listOf("u/a", "u/b", "u/c", "u/d", "u/a"), walk(PhotoRound(pick = { 3 }), SaverShow(ordered = true), 5))
    }

    @Test fun noPictureComesBackUntilEachHasHadItsTurn() {
        val show = SaverShow(no_repeats = true)
        val round = PhotoRound(pick = { 0 })
        val first = walk(round, show, 4)
        assertEquals(refs.toSet(), first.toSet())
        assertEquals(4, first.distinct().size)
        // the round is over: every one is offered again
        assertEquals("u/a", round.next(refs, show))
        assertEquals(listOf("u/a"), round.remembered)
    }

    @Test fun itCarriesOnWhereTheLastStartLeftOff() {
        val show = SaverShow(no_repeats = true, ordered = true)
        val before = PhotoRound()
        walk(before, show, 2)
        val kept = SeenPhotos.decode(SeenPhotos.encode(before.remembered))
        assertEquals(listOf("u/a", "u/b"), kept)
        // as after a restart: what it showed is read back, and the next is the first it has not
        assertEquals(listOf("u/c", "u/d", "u/a"), walk(PhotoRound(kept), show, 3))
        assertTrue(SeenPhotos.decode(null).isEmpty())
        assertEquals(SeenPhotos.MOST, SeenPhotos.decode(SeenPhotos.encode(List(SeenPhotos.MOST + 5) { "u/$it" })).size)
    }

    @Test fun aPictureTakenOutOfTheAlbumsIsForgotten() {
        val show = SaverShow(no_repeats = true, ordered = true)
        val round = PhotoRound(listOf("u/gone", "u/a"))
        assertEquals("u/b", round.next(refs, show))
        assertFalse("u/gone" in round.remembered)
    }

    @Test fun theDrawingsHaveARoundOfTheirOwn() {
        val list = listOf("u/p1", "u/p2", "u/draw") + (3..8).map { "u/p$it" }
        val show = SaverShow(no_repeats = true, ordered = true, whole = listOf("u/draw"))
        val round = PhotoRound()
        // shown in its place, then again after four more photos while photos are still waiting
        assertEquals(listOf("u/p1", "u/p2", "u/draw", "u/p3", "u/p4", "u/p5", "u/p6", "u/draw", "u/p7", "u/p8"), walk(round, show, 10, list))
        // every one has had its turn: the next round, from the top
        assertEquals(listOf("u/p1", "u/p2", "u/draw"), walk(round, show, 3, list))
        // only drawings: an ordinary round of them
        val only = SaverShow(no_repeats = true, ordered = true, whole = listOf("u/x", "u/y"))
        assertEquals(listOf("u/x", "u/y", "u/x"), walk(PhotoRound(), only, 3, listOf("u/x", "u/y")))
    }

    @Test fun theBundleSaysHowToWalkItAndAnOlderServerSaysNothing() {
        val said = decodeBundle("""{"screensaver":["u/a"],"screensaver_show":{"no_repeats":true,"ordered":true,"whole":["u/a"]}}""")!!
        assertEquals(SaverShow(no_repeats = true, ordered = true, whole = listOf("u/a")), said.screensaver_show)
        assertEquals(SaverShow(), decodeBundle("""{"screensaver":["u/a"]}""")!!.screensaver_show)
    }

    @Test fun theAdminsTransitionIsTheSlideshows() {
        assertEquals(PhotoChange.SLIDE, PhotoChange.of("slide", reduced = false))
        assertEquals(PhotoChange.FADE, PhotoChange.of("crossfade", reduced = false))
        // "with a slow pan" fades: nothing on a TV pans by itself
        assertEquals(PhotoChange.FADE, PhotoChange.of("crossfade_pan", reduced = false))
        assertEquals(PhotoChange.FADE, PhotoChange.of(null, reduced = false))
        // the device's animations off: a slide is a fade
        assertEquals(PhotoChange.FADE, PhotoChange.of("slide", reduced = true))
        // and the bundle carries it to the TV
        val said = decodeBundle("""{"screensaver":["u/a"],"config":{"screensaver":{"effect":"slide"}}}""")!!
        assertEquals("slide", said.config.screensaver.effect)
    }
}
