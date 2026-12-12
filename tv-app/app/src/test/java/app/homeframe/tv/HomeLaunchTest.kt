package app.homeframe.tv

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** How Home is opened (HomeActivity.homeIntentWorks): the Home intent, or the activity by name. */
class HomeLaunchTest {
    @Test fun androidElevenAndLaterAlwaysUseTheHomeIntent() {
        assertTrue(HomeActivity.homeIntentWorks(30, defaultHome = false))
        assertTrue(HomeActivity.homeIntentWorks(35, defaultHome = true))
    }

    @Test fun androidNineAndTenUseItOnlyAsTheDefaultHome() {
        // Fire OS 7: Amazon's launcher is always the home, so Homeframe opens by name
        assertFalse(HomeActivity.homeIntentWorks(28, defaultHome = false))
        assertFalse(HomeActivity.homeIntentWorks(29, defaultHome = false))
        assertTrue(HomeActivity.homeIntentWorks(28, defaultHome = true))
    }
}
