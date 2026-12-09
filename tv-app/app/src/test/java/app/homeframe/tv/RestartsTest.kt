package app.homeframe.tv

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Test

/** The TV's restarts in its heartbeat (#213): the tablet app's shape, for Device health. */
class RestartsTest {
    @Test fun a_heartbeat_carries_the_total_and_the_last_restart() {
        val r = buildJsonObject { Restarts(app = 7, lastReason = "after crash", lastAt = 1_780_000_000L).putInto(this) }
        assertEquals(JsonPrimitive(7), (r["restarts"] as JsonObject)["app"])
        val last = r["last_restart"] as JsonObject
        assertEquals(JsonPrimitive("app"), last["kind"])
        assertEquals(JsonPrimitive("after crash"), last["reason"])
        assertEquals(JsonPrimitive(1_780_000_000L), last["at"])
    }

    @Test fun nothing_counted_says_nothing() {
        val r = buildJsonObject { Restarts(app = 0).putInto(this) }
        assertFalse(r.containsKey("restarts"))
        assertFalse(r.containsKey("last_restart"))
    }

    @Test fun a_total_without_a_time_leaves_the_last_restart_out() {
        val r = buildJsonObject { Restarts(app = 2, lastReason = "after updated").putInto(this) }
        assertEquals(JsonPrimitive(2), (r["restarts"] as JsonObject)["app"])
        assertFalse(r.containsKey("last_restart"))
    }

    @Test fun a_long_reason_is_cut() {
        val r = buildJsonObject { Restarts(1, "y".repeat(500), 5).putInto(this) }
        assertEquals(Restarts.MAX_REASON, ((r["last_restart"] as JsonObject)["reason"] as JsonPrimitive).content.length)
    }

    @Test fun the_reason_says_why_the_process_before_ended() {
        assertEquals("first start", Restarts.reason(null, null))
        assertEquals("after crash", Restarts.reason(4, null))
        assertEquals("after low memory", Restarts.reason(3, "  "))
        assertEquals("after updated: package replaced", Restarts.reason(16, " package replaced "))
        assertEquals("after unknown", Restarts.reason(99, null))
        assertEquals(Restarts.MAX_REASON, Restarts.reason(4, "x".repeat(400)).length)
    }
}
