package app.homeframe.tv

import androidx.compose.ui.unit.Constraints
import org.junit.Assert.assertEquals
import org.junit.Test

/** The home screen's right column: alert chips keep their room; the music cards step aside. */
class FitOrderTest {
    // children: music mode chip 48, now playing 210, chip A 150, chip B 150; chips first
    private val heights = listOf(48, 210, 150, 150)
    private val order = listOf(2, 3, 0, 1)

    @Test fun everythingFitsEverythingShows() =
        assertEquals(setOf(0, 1, 2, 3), FitOrder.keep(heights, order, max = 48 + 210 + 300 + 36, gap = 12))

    @Test fun theNowPlayingCardStepsAsideForTwoChips() =
        assertEquals(setOf(0, 2, 3), FitOrder.keep(heights, order, max = 410, gap = 12))

    @Test fun aChipThatDoesNotFitWholeIsNotSqueezedIn() =
        assertEquals(setOf(2), FitOrder.keep(heights, order, max = 200, gap = 12))

    @Test fun theMostImportantIsAlwaysPlacedEvenWhenTooTall() =
        assertEquals(setOf(2), FitOrder.keep(listOf(48, 210, 480), listOf(2, 0, 1), max = 300, gap = 12))

    @Test fun emptyChildrenTakeNoRoom() =
        assertEquals(setOf(1, 2), FitOrder.keep(listOf(0, 210, 150), listOf(2, 0, 1), max = 372, gap = 12))

    @Test fun unboundedKeepsAll() =
        assertEquals(setOf(0, 1), FitOrder.keep(listOf(10, 20), listOf(1, 0), max = Constraints.Infinity, gap = 12))
}
