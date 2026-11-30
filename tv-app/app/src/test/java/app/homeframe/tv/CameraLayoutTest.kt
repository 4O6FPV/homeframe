package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class CameraLayoutTest {
    private val gap = 18f
    private val aspect = 16f / 9f

    private fun fits(g: CamGrid, count: Int, w: Float, h: Float) {
        assertTrue("$count: ${g.cols}x${g.rows} holds them", g.cols * g.rows >= count)
        assertTrue("$count: no whole empty row", g.cols * g.rows - count < g.cols)
        assertTrue("$count: fits across", g.cols * g.tileW + (g.cols - 1) * gap <= w)
        assertTrue("$count: fits down", g.rows * g.tileH + (g.rows - 1) * gap <= h)
        assertEquals("$count: 16:9", g.tileW / aspect, g.tileH, 1f)
    }

    /** Every count from 1 to 12, on a 1080p and a 720p screen: never clipped, and no other grid is bigger. */
    @Test fun theGridFitsBothWaysAndIsTheBiggest() {
        for ((w, h) in listOf(1920f to 1080f, 1280f to 720f)) for (n in 1..12) {
            val g = gridFor(n, w, h, gap, aspect)
            fits(g, n, w, h)
            for (cols in 1..n) {
                val rows = (n + cols - 1) / cols
                val other = minOf((w - gap * (cols - 1)) / cols, (h - gap * (rows - 1)) / rows * aspect)
                assertTrue("$n on ${w}x$h: ${cols} columns is not bigger", other <= g.tileW + 1f)
            }
        }
    }

    @Test fun theGridsAtTheUsualCounts() {
        fun shape(n: Int, w: Float, h: Float) = gridFor(n, w, h, gap, aspect).let { "${it.cols}x${it.rows}" }
        val expected = listOf("1x1", "2x1", "2x2", "2x2", "3x2", "3x2", "3x3", "3x3", "3x3", "4x3", "4x3", "4x3")
        assertEquals(expected, (1..12).map { shape(it, 1920f, 1080f) })
        assertEquals(expected, (1..12).map { shape(it, 1280f, 720f) })
        // The space the camera screen really has on its 1920x1080 canvas (below its header).
        assertEquals("3x2", shape(6, 1760f, 888f))
        assertEquals("2x1", shape(2, 1760f, 888f))
    }

    @Test fun nothingToShowIsAnEmptyGrid() {
        assertEquals(0f, gridFor(0, 1920f, 1080f, gap).tileW)
    }

    @Test fun sixTilesAPageAndTheActivityTileLast() {
        val seven = (1..7).map { "cam$it" }
        val pages = camPages(seven)
        assertEquals(listOf(6, 2), pages.map { it.size })
        assertEquals(CamTile.Camera("cam7"), pages[1][0])
        assertEquals(CamTile.Activity, pages[1][1])
        assertEquals(listOf(6), camPages((1..5).map { "c$it" }).map { it.size })
        assertEquals("six cameras fill page 1; the summary turns over", listOf(6, 1), camPages((1..6).map { "c$it" }).map { it.size })
        assertEquals("no cameras: no summary of them", listOf(0), camPages(emptyList()).map { it.size })
    }

    @Test fun theDpadMovesWithinAPageAndOnToTheNext() {
        // Page 0: six tiles 3x2; page 1: two tiles 2x1.
        val sizes = listOf(6, 2)
        val cols = listOf(3, 2)
        fun go(p: Int, i: Int, d: CamMove) = moveFocus(CamSpot(p, i), d, sizes, cols)
        assertEquals(CamSpot(0, 1), go(0, 0, CamMove.RIGHT))
        assertEquals(CamSpot(0, 3), go(0, 0, CamMove.DOWN))
        assertEquals("past the last column: the next page, same row", CamSpot(1, 0), go(0, 2, CamMove.RIGHT))
        assertEquals("a row the next page lacks: its last row", CamSpot(1, 0), go(0, 5, CamMove.RIGHT))
        assertEquals("past the last row: the next page, same column", CamSpot(1, 1), go(0, 4, CamMove.DOWN))
        assertEquals("a column the next page lacks: its last", CamSpot(1, 1), go(0, 5, CamMove.DOWN))
        assertEquals("back past the first column: the previous page's row end", CamSpot(0, 2), go(1, 0, CamMove.LEFT))
        assertEquals("up past the first row: the previous page's last row", CamSpot(0, 4), go(1, 1, CamMove.UP))
    }

    @Test fun theDpadHoldsAtTheEnds() {
        val sizes = listOf(6, 2)
        val cols = listOf(3, 2)
        assertEquals(CamSpot(0, 0), moveFocus(CamSpot(0, 0), CamMove.LEFT, sizes, cols))
        assertEquals(CamSpot(0, 0), moveFocus(CamSpot(0, 0), CamMove.UP, sizes, cols))
        assertEquals(CamSpot(1, 1), moveFocus(CamSpot(1, 1), CamMove.RIGHT, sizes, cols))
        assertEquals(CamSpot(1, 1), moveFocus(CamSpot(1, 1), CamMove.DOWN, sizes, cols))
        // One page: nowhere to turn to.
        assertEquals(CamSpot(0, 4), moveFocus(CamSpot(0, 4), CamMove.DOWN, listOf(5), listOf(3)))
    }

    @Test fun aShorterLastRowTakesFocusToItsLastTile() {
        // Five tiles, 3x2: the second row has two.
        assertEquals(CamSpot(0, 4), moveFocus(CamSpot(0, 2), CamMove.DOWN, listOf(5), listOf(3)))
    }

    @Test fun holdingOkTogglesAFavouriteInTheOrderTheyWereMade() {
        val one = toggleFavorite(emptyList(), "yard")
        val two = toggleFavorite(one, "porch")
        assertEquals(listOf("yard", "porch"), two)
        assertEquals(listOf("porch"), toggleFavorite(two, "yard"))
    }

    @Test fun upFromTheTopRowOfTheFirstPageReachesTheFavouriteButton() {
        val sizes = listOf(6, 2); val cols = listOf(3, 2)
        assertTrue(upLeavesGrid(CamSpot(0, 1), sizes, cols))
        assertTrue(!upLeavesGrid(CamSpot(0, 4), sizes, cols))       // a row above: stays in the grid
        assertTrue(!upLeavesGrid(CamSpot(1, 0), sizes, cols))       // the previous page instead
    }

    @Test fun theFavouriteButtonNamesItsCameraAndWhatItDoes() {
        assertEquals("☆  Add Porch to favourites", favoriteLabel("Porch", false))
        assertEquals("★  Remove Porch from favourites", favoriteLabel("Porch", true))
    }
}
