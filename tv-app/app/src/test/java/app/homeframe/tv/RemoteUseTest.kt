package app.homeframe.tv

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RemoteUseTest {
    @Test fun theRemoteIsInUseForAMomentAfterAKey() {
        val now = 1_000_000L
        HomeFocus.lastKeyAt = now - 100
        assertTrue(RemoteUse.active(now))
        HomeFocus.lastKeyAt = now - RemoteUse.PAUSE_MS - 1
        assertFalse(RemoteUse.active(now))
    }
}
