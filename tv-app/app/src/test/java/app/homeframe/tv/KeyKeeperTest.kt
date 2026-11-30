package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The remote's key service is re-listed only when it is ours, enabled, and not connected. */
class KeyKeeperTest {
    private val ours = "app.homeframe.tv/app.homeframe.tv.KeyService"

    @Test fun connectedIsLeftAlone() = assertNull(KeyKeeper.relisted(ours, ours, connected = true))
    @Test fun notEnabledHereIsNeverTurnedOn() = assertNull(KeyKeeper.relisted("other/.Svc", ours, connected = false))
    @Test fun nothingSetIsLeftAlone() = assertNull(KeyKeeper.relisted(null, ours, connected = false))
    @Test fun deadServiceIsRelistedKeepingOthers() =
        assertEquals("other/.Svc:$ours", KeyKeeper.relisted("$ours:other/.Svc", ours, connected = false))
}
