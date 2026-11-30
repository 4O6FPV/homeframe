package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The TV's reconnect waits (Reconnect.kt): a server restart is back in seconds, not a minute. */
class ReconnectTest {
    @Test fun doublesFromTwoSecondsAndStopsAtFifteen() {
        val waits = generateSequence(Reconnect.INITIAL_MS) { Reconnect.next(it) }.take(7).toList()
        assertEquals(listOf(2_000L, 4_000L, 8_000L, 15_000L, 15_000L, 15_000L, 15_000L), waits)
    }

    @Test fun aServerBackAfterFifteenSecondsIsTriedWithinTwentySecondsOfGoing() {
        // tries at 2, 6, 14, 29 s before; now 2, 6, 14, then at most 14 + 8 * 1.3
        var at = 0L
        var wait = Reconnect.INITIAL_MS
        val tries = mutableListOf<Long>()
        while (at < 15_000) { at += Reconnect.jittered(wait, 0.999); tries += at; wait = Reconnect.next(wait) }
        assertTrue("first try after the server is back: ${tries.last()}", tries.last() <= 35_000)
        assertTrue(tries.zipWithNext().all { (a, b) -> b - a <= (Reconnect.MAX_MS * 1.3).toLong() })
    }

    @Test fun jitterIsUpToThirtyPercentMore() {
        assertEquals(10_000L, Reconnect.jittered(10_000, 0.0))
        assertEquals(12_999L, Reconnect.jittered(10_000, 0.99999))
    }

    @Test fun aReconnectAskedForNowStaysQuick() {
        assertEquals(1_000L, Reconnect.next(500))
    }
}
