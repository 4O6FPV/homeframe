package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class FireOsTest {
    @Test fun aFireTvIsKnownByItsFeatureOrItsMaker() {
        assertTrue(FireOsLogic.fireOs("Amazon", fireTvFeature = true))
        // a Fire TV set by another maker: the feature alone
        assertTrue(FireOsLogic.fireOs("TCL", fireTvFeature = true))
        assertTrue(FireOsLogic.fireOs("amazon", fireTvFeature = false))
        assertFalse(FireOsLogic.fireOs("NVIDIA", fireTvFeature = false))
        assertFalse(FireOsLogic.fireOs(null, fireTvFeature = false))
    }

    @Test fun anAppstoreInstallIsAmazonWhateverWasUploaded() {
        assertEquals("amazon", FireOsLogic.distribution("play", "com.amazon.venezia"))
        assertEquals("amazon", FireOsLogic.distribution("direct", "com.amazon.venezia"))
    }

    @Test fun anyOtherInstallIsAsBuilt() {
        assertEquals("play", FireOsLogic.distribution("play", "com.android.vending"))
        assertEquals("direct", FireOsLogic.distribution("direct", null))
        // sideloaded onto a Fire TV over ADB: still the server's to update
        assertEquals("direct", FireOsLogic.distribution("direct", "com.android.shell"))
    }
}
