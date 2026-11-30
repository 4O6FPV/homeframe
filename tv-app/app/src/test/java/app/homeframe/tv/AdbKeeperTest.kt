package app.homeframe.tv

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AdbKeeperTest {
    @Test fun leavesTheSettingAloneWhileNetworkAdbAnswers() =
        // the garage case: 5555 open, wireless debugging off, untrusted Wi-Fi -> no prompt
        assertFalse(AdbKeeper.shouldEnable(keep = true, allowed = true, enabled = false, portOpen = true, boot = 7, triedBoot = -2))

    @Test fun switchesItOnOnceABootWhenTheHubIsCutOff() {
        assertTrue(AdbKeeper.shouldEnable(keep = true, allowed = true, enabled = false, portOpen = false, boot = 7, triedBoot = 6))
        // already tried this boot: Android asked once (or refused); never ask again every 5 minutes
        assertFalse(AdbKeeper.shouldEnable(keep = true, allowed = true, enabled = false, portOpen = false, boot = 7, triedBoot = 7))
    }

    @Test fun onlyWhereTheHubAskedAndCan() {
        assertFalse(AdbKeeper.shouldEnable(keep = false, allowed = true, enabled = false, portOpen = false, boot = 7, triedBoot = 6))
        assertFalse(AdbKeeper.shouldEnable(keep = true, allowed = false, enabled = false, portOpen = false, boot = 7, triedBoot = 6))
        assertFalse(AdbKeeper.shouldEnable(keep = true, allowed = true, enabled = true, portOpen = false, boot = 7, triedBoot = 6))
    }
}
