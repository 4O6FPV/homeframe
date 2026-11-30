package app.homeframe.tv

import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The house's actions go to the server; only the house's own scripts are named, and only by the hub. */
class TvActionsTest {
    @Test fun anActionIsOneSocketMessage() {
        val m = TvActions.message("a1", "button", mapOf("action" to "lights_toggle"))
        assertEquals("tv_action", m["type"]!!.jsonPrimitive.content)
        assertEquals("button", m["action"]!!.jsonPrimitive.content)
        assertEquals("lights_toggle", m["data"]!!.jsonObject["action"]!!.jsonPrimitive.content)
        val sleep = TvActions.message("a2", "sleep", mapOf("minutes" to 30))
        assertEquals(30, sleep["data"]!!.jsonObject["minutes"]!!.jsonPrimitive.content.toInt())
    }

    @Test fun voiceAndPlexNeedTheHousesScript() {
        val stock = json.decodeFromString<Bundle>("{}").config
        assertTrue(TvActions.available(stock, "button"))
        assertTrue(TvActions.available(stock, "sleep"))
        assertFalse(TvActions.available(stock, "listen"))
        assertFalse(TvActions.available(stock, "plex_search"))
        val hooked = json.decodeFromString<Bundle>("""{"config":{"hooks":{"tv_listen":"script.ask"}}}""").config
        assertTrue(TvActions.available(hooked, "listen"))
        assertFalse(TvActions.available(hooked, "plex_action"))
    }

    @Test fun aHousesScriptGetsTheRoomAsTheOldScriptsDid() {
        assertEquals(mapOf("action" to "tv_off", "room" to "den"),
            TvActions.hookData("button", mapOf("action" to "tv_off"), "den"))
        assertEquals(mapOf("minutes" to "30", "room" to "den"), TvActions.hookData("sleep", mapOf("minutes" to 30), "den"))
        assertEquals(mapOf("source" to "a", "target" to "b"), TvActions.hookData("music_here", mapOf("source" to "a", "target" to "b"), "den"))
    }

    @Test fun theSleepTimerAndTheOtherTvsComeFromTheServer() {
        val b = json.decodeFromString<Bundle>("""{"sleep_timer_ends":1700000000.5,
            "tv_activity":[{"tv":"bed","room":"bedroom","state":"paused","title":"Severance","extra":1}]}""")
        assertEquals(1_700_000_000_500L, (b.sleep_timer_ends * 1000).toLong())
        assertEquals(90L, sleepLeft(100_000L, 10_000L))
        assertNull(sleepLeft(0L, 10_000L))
        assertEquals("bedroom", ResumePrompt.whereItWasOn("severance", b.tv_activity, "office"))
        assertNull("not this room's own", ResumePrompt.whereItWasOn("Severance", b.tv_activity, "bedroom"))
        assertNull(ResumePrompt.whereItWasOn("", b.tv_activity, "office"))
    }
}
