package app.homeframe.tablet

import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.double
import kotlinx.serialization.json.int
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PresenceTest {
    private fun obj(s: String): JsonObject = json.parseToJsonElement(s).jsonObject

    @Test fun config_is_off_until_the_server_says_and_keeps_fps_in_range() {
        assertEquals(PresenceConfig(false, 1.0), AgentConfig().presence)
        val on = AgentConfig().merge(obj("""{"presence": {"enabled": true, "fps": 2}}""")).presence
        assertEquals(PresenceConfig(true, 2.0), on)
        assertEquals(500L, on.intervalMs)
        assertEquals(1.0, PresenceConfig.from(obj("""{"enabled": true, "fps": 60}""")).fps, 0.0)
        assertEquals(1.0, PresenceConfig.from(obj("""{"enabled": true, "fps": 0}""")).fps, 0.0)
        assertEquals(0.5, PresenceConfig.from(obj("""{"enabled": true, "fps": "0.5"}""")).fps, 0.0)
        assertFalse(PresenceConfig.from(obj("""{"enabled": "yes"}""")).enabled)
        // A reply without presence keeps what the config said.
        assertEquals(on, AgentConfig(presence = on).merge(obj("""{"heartbeat_seconds": 30}""")).presence)
        assertEquals(PresenceConfig(false, 1.0), AgentConfig(presence = on).merge(obj("""{"presence": {"enabled": false}}""")).presence)
    }

    @Test fun it_looks_only_in_front_allowed_enabled_and_cool() {
        val on = PresenceConfig(enabled = true)
        assertTrue(PresencePolicy.run(on, foreground = true, hasPermission = true, hot = false))
        assertFalse(PresencePolicy.run(PresenceConfig(), true, true, false))
        assertFalse(PresencePolicy.run(on, foreground = false, hasPermission = true, hot = false))
        assertFalse(PresencePolicy.run(on, foreground = true, hasPermission = false, hot = false))
        assertFalse(PresencePolicy.run(on, foreground = true, hasPermission = true, hot = true))
    }

    @Test fun people_and_dogs_count_at_half_a_score_or_more() {
        val found = listOf("person" to 0.9f, "person" to 0.5f, "person" to 0.49f, "dog" to 0.7f, "cat" to 0.95f, "Dog" to 0.6f)
        assertEquals(2 to 2, PresenceCount.count(found))
        assertEquals(0 to 0, PresenceCount.count(emptyList()))
    }

    @Test fun the_window_keeps_the_most_seen_in_ten_seconds() {
        val w = PresenceWindow(windowMs = 10_000, minGapMs = 5_000)
        assertNull("nothing looked at yet", w.report(0, 1.0))
        w.frame(2, 1, 0.4, 0, 1_000_000)
        w.frame(1, 0, 0.3, 1_000, 1_001_000)
        w.frame(1, 0, 0.3, 2_000, 1_002_000)
        var r = w.report(2_000, 1.0)!!
        assertEquals(2, r.people)
        assertEquals(1, r.dogs)
        assertEquals(0.3, r.light!!, 0.0)
        assertEquals(1_002_000L, r.at)
        assertEquals(1.0, r.fps, 1e-9)
        // Past ten seconds the two-person frame has left the window.
        w.frame(1, 0, 0.3, 10_500, 1_010_500)
        r = w.report(10_500, 1.0)!!
        assertEquals(1, r.people)
        assertEquals(0, r.dogs)
        // A camera that stopped is not an empty room: no report at all.
        assertNull(w.report(21_000, 1.0))
        w.reset()
        assertNull(w.report(10_500, 1.0))
    }

    @Test fun a_change_is_told_early_but_not_more_than_every_few_seconds() {
        val w = PresenceWindow(windowMs = 10_000, minGapMs = 5_000)
        assertFalse("the first counts wait for the heartbeat", w.frame(0, 0, null, 0, 0))
        assertFalse("the same counts", w.frame(0, 0, null, 6_000, 0))
        assertTrue("somebody came in", w.frame(1, 0, null, 7_000, 0))
        assertFalse("a dog, but within the gap", w.frame(1, 1, null, 8_000, 0))
        assertFalse(w.frame(1, 1, null, 11_000, 0))
        assertTrue("the held-back change, after the gap", w.frame(1, 1, null, 12_000, 0))
        assertFalse(w.frame(1, 1, null, 13_000, 0))
        // Everyone left: the window empties ten seconds after the last sighting.
        for (t in 14_000L..23_000L step 1_000) assertFalse(w.frame(0, 0, null, t, 0))
        assertTrue(w.frame(0, 0, null, 24_000, 0))
    }

    @Test fun the_report_is_the_contract_shape() {
        val j = PresenceReport(people = 1, dogs = 2, light = 0.12345, at = 1_700_000_000_000, fps = 0.98765).toJson()
        assertEquals(setOf("people", "dogs", "light", "at", "fps"), j.keys)
        assertEquals(1, j["people"]!!.jsonPrimitive.int)
        assertEquals(2, j["dogs"]!!.jsonPrimitive.int)
        assertEquals(0.123, j["light"]!!.jsonPrimitive.double, 0.0)
        assertEquals(1_700_000_000_000, j["at"]!!.jsonPrimitive.long)
        assertEquals(0.99, j["fps"]!!.jsonPrimitive.double, 0.0)
        assertEquals(JsonNull, PresenceReport(0, 0, null, 1, 1.0).toJson()["light"])
    }

    @Test fun the_device_report_carries_presence_only_while_looking() {
        val base = DeviceState(
            screenState = "on", brightness = 50, agentVersion = "t", memoryMb = null, touched = false,
            pagePainting = null, powerOk = true, battery = null, plugged = null, batteryTempC = null,
            batteryHealth = null, lockdown = LockdownMode.NONE, appForeground = true,
        )
        assertFalse(base.toJson().containsKey("presence"))
        val p = base.copy(presence = PresenceReport(1, 0, 0.5, 5, 1.0)).toJson()["presence"]!!.jsonObject
        assertEquals(JsonPrimitive(1), p["people"])
        assertFalse(base.toJson().containsKey("presence_paused"))
        // Resting in the dark: unknown, said as a reason, never as counts of 0.
        val paused = base.copy(presencePaused = DarkPause.REASON).toJson()
        assertEquals(JsonPrimitive("dark"), paused["presence_paused"])
        assertFalse(paused.containsKey("presence"))
        // Counts win: the two never go out together.
        val both = base.copy(presence = PresenceReport(0, 0, 0.5, 5, 1.0), presencePaused = DarkPause.REASON).toJson()
        assertTrue(both.containsKey("presence"))
        assertFalse(both.containsKey("presence_paused"))
    }

    @Test fun it_pauses_after_a_minute_dark_with_the_screen_asleep() {
        val d = DarkPause(darkLux = 5.0, litLux = 15.0, pauseAfterMs = 60_000)
        assertFalse(d.update(1.0, screenAwake = false, atMs = 0))
        assertFalse("not a minute yet", d.update(1.0, false, 59_999))
        assertTrue(d.update(0.5, false, 60_000))
        assertTrue("stays paused", d.update(0.0, false, 600_000))
    }

    @Test fun light_or_the_screen_waking_resumes_at_once() {
        val d = DarkPause(5.0, 15.0, 60_000)
        d.update(0.0, false, 0); assertTrue(d.update(0.0, false, 60_000))
        assertFalse("screen awake", d.update(0.0, screenAwake = true, atMs = 61_000))
        // Asleep again: the minute starts over.
        assertFalse(d.update(0.0, false, 62_000))
        assertFalse(d.update(0.0, false, 121_999))
        assertTrue(d.update(0.0, false, 122_000))
        assertFalse("a lamp on", d.update(40.0, false, 123_000))
    }

    @Test fun between_the_thresholds_it_holds_and_never_flaps() {
        val d = DarkPause(5.0, 15.0, 60_000)
        d.update(2.0, false, 0); assertTrue(d.update(2.0, false, 60_000))
        assertTrue("dim, not lit: still paused", d.update(10.0, false, 61_000))
        assertFalse("lit", d.update(15.0, false, 62_000))
        assertFalse("dim, not dark: still counting", d.update(10.0, false, 200_000))
        // Dimming into the band resets the dark minute: it must be dark for a whole minute.
        d.update(1.0, false, 300_000)
        d.update(8.0, false, 330_000)
        assertFalse(d.update(1.0, false, 361_000))
        assertTrue(d.update(1.0, false, 421_000))
    }

    @Test fun no_light_reading_never_pauses() {
        val d = DarkPause(5.0, 15.0, 60_000)
        assertFalse(d.update(null, false, 0))
        assertFalse(d.update(null, false, 10 * 60_000))
        d.update(0.0, false, 0); d.update(0.0, false, 60_000)
        assertFalse("the reading went away: count as before", d.update(null, false, 61_000))
    }

    @Test fun a_frame_becomes_a_small_upright_picture_and_its_darkness() {
        // 8x4 frame, row stride 10, chroma interleaved (pixel stride 2) as most tablets give.
        val w = 8; val h = 4; val ys = 10; val uvs = 10
        val y = ByteArray(ys * h) { 0 }
        for (row in 0 until h) for (col in 0 until w) y[row * ys + col] = (if (col < 4) 235 else 16).toByte()
        val u = ByteArray(uvs * 2) { 128.toByte() }
        val v = ByteArray(uvs * 2) { 128.toByte() }
        val flat = PresenceFrame.rgb(y, ys, u, v, uvs, 2, w, h, rotation = 0, maxSide = 8)!!
        assertEquals(8, flat.width)
        assertEquals(4, flat.height)
        assertEquals(0xffffffff.toInt(), flat.pixels[0]) // white on the left
        assertEquals(0xff000000.toInt(), flat.pixels[7]) // black on the right
        assertEquals((235 + 16) / 2.0 / 255.0, flat.luma, 1e-9)
        // Turned a quarter clockwise: the left (white) half is now the top.
        val turned = PresenceFrame.rgb(y, ys, u, v, uvs, 2, w, h, rotation = 90, maxSide = 8)!!
        assertEquals(4, turned.width)
        assertEquals(8, turned.height)
        assertEquals(0xffffffff.toInt(), turned.pixels[0])
        assertEquals(0xff000000.toInt(), turned.pixels[7 * 4])
        // Shrunk by a whole step.
        val small = PresenceFrame.rgb(y, ys, u, v, uvs, 2, w, h, rotation = 0, maxSide = 4)!!
        assertEquals(4 to 2, small.width to small.height)
        // Short buffers are no answer rather than a crash.
        assertNull(PresenceFrame.rgb(ByteArray(5), ys, u, v, uvs, 2, w, h, 0))
        assertNull(PresenceFrame.rgb(y, ys, ByteArray(1), v, uvs, 2, w, h, 0))
    }

    @Test fun colours_convert_as_bt601() {
        assertEquals(0xff000000.toInt(), PresenceFrame.argb(16, 0, 0))
        assertEquals(0xffffffff.toInt(), PresenceFrame.argb(235, 0, 0))
        val red = PresenceFrame.argb(81, -38, 112) // BT.601 red
        assertTrue((red shr 16 and 0xff) > 240)
        assertTrue((red shr 8 and 0xff) < 15)
        assertNotNull(red)
    }
}
