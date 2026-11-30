package app.homeframe.tv

import app.homeframe.tv.Comeback.Resumed
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ComebackTest {
    private val own = "app.homeframe.tv"
    private val died = 1_000_000L

    private fun back(events: List<Resumed>, now: Long = died + 3_000, ownInFront: Boolean = false, safe: Boolean = false, diedAt: Long? = died) =
        Comeback.shouldReturnHome(own, diedAt, now, events, ownInFront, safe)

    @Test fun homeframeInFrontWhenItDiedComesBack() {
        // YouTube was under Home; Android surfaced it a moment after the death
        assertTrue(back(listOf(Resumed("com.google.android.youtube.tv", died - 60_000), Resumed(own, died - 30_000), Resumed("com.google.android.youtube.tv", died + 400))))
    }

    @Test fun nothingInFrontCountsAsHome() = assertTrue(back(emptyList()))

    @Test fun stockLauncherCountsAsHome() =
        assertTrue(back(listOf(Resumed("com.google.android.apps.tv.launcherx", died - 5_000))))

    @Test fun anAppSomebodyChoseIsLeftAlone() =
        assertFalse(back(listOf(Resumed(own, died - 60_000), Resumed("com.netflix.ninja", died - 10_000))))

    @Test fun anAppOpenedAfterTheDeathIsLeftAlone() =
        assertFalse(back(listOf(Resumed(own, died - 60_000), Resumed("com.plexapp.android", died + 40_000)), now = died + 60_000))

    @Test fun systemPromptsDoNotCount() =
        assertTrue(back(listOf(Resumed(own, died - 60_000), Resumed("com.android.systemui", died - 1_000), Resumed("com.android.systemui", died + 20_000)), now = died + 30_000))

    @Test fun notWhenHomeIsAlreadyBackOrCrashLooping() {
        assertFalse(back(emptyList(), ownInFront = true))
        assertFalse(back(emptyList(), safe = true))
    }

    @Test fun notLongAfterTheDeathNorWithoutARecord() {
        assertFalse(back(emptyList(), now = died + Comeback.STALE_MS + 1))
        assertFalse(back(emptyList(), diedAt = null))
    }
}
