package app.homeframe.tablet

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FireOsTest {
    @Test fun aFireTabletIsKnownByItsMaker() {
        assertTrue(FireOsLogic.fireOs("Amazon", fireTvFeature = false))
        assertTrue(FireOsLogic.fireOs("amazon", fireTvFeature = false))
        assertTrue(FireOsLogic.fireOs("TCL", fireTvFeature = true))
        assertFalse(FireOsLogic.fireOs("samsung", fireTvFeature = false))
        assertFalse(FireOsLogic.fireOs(null, fireTvFeature = false))
    }

    @Test fun anAppstoreInstallIsAmazonWhateverWasUploaded() {
        assertEquals("amazon", FireOsLogic.distribution("play", "com.amazon.venezia"))
        assertEquals("amazon", FireOsLogic.distribution("direct", "com.amazon.venezia"))
    }

    @Test fun anyOtherInstallIsAsBuilt() {
        assertEquals("play", FireOsLogic.distribution("play", "com.android.vending"))
        assertEquals("direct", FireOsLogic.distribution("direct", null))
        assertEquals("direct", FireOsLogic.distribution("direct", "com.android.shell"))
    }
}
