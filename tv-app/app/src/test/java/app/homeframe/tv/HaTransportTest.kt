package app.homeframe.tv

import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A Kid or Guest TV reaches Home Assistant only through the server (#113). */
class HaTransportTest {
    private fun result(text: String) = json.parseToJsonElement(text).jsonObject

    @Test fun aRestrictedTvAlwaysGoesThroughTheHubEvenWithTheHubGone() {
        assertTrue(HaTransport.proxy("direct", directAllowed = false, haUrl = "http://ha:8123", haToken = "t", hubUsable = true))
        assertTrue(HaTransport.proxy("direct", directAllowed = false, haUrl = "http://ha:8123", haToken = "t", hubUsable = false))
        assertTrue(HaTransport.proxy("proxy", directAllowed = false, haUrl = "http://ha:8123", haToken = "t", hubUsable = false))
    }

    @Test fun anUnrestrictedTvKeepsTheAdminsChoiceAndItsFallback() {
        assertFalse(HaTransport.proxy("direct", directAllowed = true, haUrl = "http://ha:8123", haToken = "t", hubUsable = true))
        assertTrue(HaTransport.proxy("proxy", directAllowed = true, haUrl = "http://ha:8123", haToken = "t", hubUsable = true))
        // the hub gone for a minute: direct until it is back
        assertFalse(HaTransport.proxy("proxy", directAllowed = true, haUrl = "http://ha:8123", haToken = "t", hubUsable = false))
    }

    @Test fun noAddressOrNoTokenIsNoDirectWay() {
        assertTrue(HaTransport.proxy("direct", directAllowed = true, haUrl = "", haToken = "t", hubUsable = true))
        assertTrue(HaTransport.proxy("direct", directAllowed = true, haUrl = "http://ha:8123", haToken = "", hubUsable = true))
    }

    @Test fun aRestrictedTvErasesItsToken() {
        assertFalse(HaTransport.keepsToken(directAllowed = false))
        assertTrue(HaTransport.keepsToken(directAllowed = true))
    }

    @Test fun theConfigSaysWhetherDirectIsAllowedAndAnOlderHubAllowsIt() {
        val kid = json.decodeFromString<Bundle>("""{"config": {"ha_transport": "proxy", "ha_direct": false}}""")
        assertFalse(kid.config.ha_direct)
        assertEquals("proxy", kid.config.ha_transport)
        val old = json.decodeFromString<Bundle>("""{"config": {"ha_transport": "direct"}}""")
        assertTrue(old.config.ha_direct)
    }

    @Test fun aRefusalByTheServersCheckIsSaidAndOtherFailuresAreNot() {
        assertEquals("Ask an adult", HaTransport.refusal(result(
            """{"type": "ha_result", "id": 3, "ok": false, "error": "Ask an adult", "code": "not_permitted", "reason": "ask_adult"}""")))
        assertEquals("Not available on this screen", HaTransport.refusal(result(
            """{"ok": false, "error": "", "code": "not_permitted"}""")))
        // Home Assistant away, or a call that went through
        assertNull(HaTransport.refusal(result("""{"ok": false, "error": "timed out"}""")))
        assertNull(HaTransport.refusal(result("""{"ok": true}""")))
    }
}
